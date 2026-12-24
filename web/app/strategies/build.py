"""Strateji derleyicisi (ADR-042): sinyaller, karne ve ileriye dönük kayıt ayrı bir süreçte.

Site isteğinde hesap yapılmaz. Bu modül senkrondan sonra alt süreç olarak ve Coolify'ın
zamanlanmış görevinde (``python -m app.strategies calistir``) çalışır; sonuçları küçük
``strat_*.parquet`` tablolarına ve ``strat_meta.json`` dosyasına atomik olarak yazar. Kendi
DuckDB bağlantısını sınırlı bellek ve tek iş parçacığıyla açar; iki derleme aynı anda çalışmaz.
Girdi dosyaları değişmediyse motor yeniden çalışmaz, yalnızca Claude isabet önbelleği tazelenir.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .. import config
from . import diagnose, engine, paper, report
from . import registry as R

log = logging.getLogger(__name__)

VERSION = 3  # yöntem ya da çıktı biçimi değişince artar: eski çıktı yeniden kurulur
META = "strat_meta.json"
AI_ACC = "strat_ai_acc.json"
LOCK = ".strateji.lock"
LOG = "strateji.log"
TABLES = (
    "strat_latest",
    "strat_karne",
    "strat_curves",
    "strat_curve_periods",
    "strat_stock",
    "strat_paper_karne",
    "strat_paper_stock",
)
# haber_llm'in son veri günündeki sinyalleri (kartlar için). Motor çıktısı değildir: her derlemede
# ve haber puanı geldiğinde (app.news_llm) yeniden yazılır, TABLES'ta yoktur.
NEWS = "strat_news"
MEMORY = os.environ.get("STRATEGY_DUCKDB_MEMORY", "320MB")
THREADS = int(os.environ.get("STRATEGY_DUCKDB_THREADS", "1") or 1)
# Alt süreçte sitenin kendi bağlantısı (eğriler, Claude isabeti) küçük tutulur
CHILD_SITE_MEMORY = os.environ.get("STRATEGY_SITE_MEMORY", "160MB")
# Claude isabetinin dayandığı dosyalar: değişince önbellek yeniden kurulur
AI_INPUTS = (
    "ai_signals.jsonl",
    "us_prices.parquet",
    "bist_prices.parquet",
    "sp500_daily.parquet",
    "bist_ew.parquet",
    "us_ew.parquet",
    "cpi.parquet",
    "usdtry.parquet",
)


# ------------------------------------------------------------------ dosya yardımcıları
def _atomic(path: Path, write) -> None:  # type: ignore[no-untyped-def]
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    try:
        write(tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_table(path: Path, rows: list[dict[str, Any]]) -> None:
    table = pa.Table.from_pylist(rows) if rows else pa.table({"_bos": pa.array([], pa.int8())})
    _atomic(path, lambda p: pq.write_table(table, p, compression="zstd"))


def write_json(path: Path, data: Any) -> None:
    text = json.dumps(data, ensure_ascii=False, default=_json_default, indent=1)
    _atomic(path, lambda p: p.write_text(text, encoding="utf-8"))


def _json_default(x: Any) -> Any:
    if isinstance(x, datetime | date):
        return x.isoformat()
    if isinstance(x, tuple | set):
        return list(x)
    raise TypeError(type(x).__name__)


def read_meta(data_dir: Path | None = None) -> dict[str, Any]:
    p = (data_dir or config.DATA_DIR) / META
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _stat_key(data_dir: Path, names: list[str]) -> str:
    h = hashlib.sha256()
    for name in sorted(names):
        try:
            st = (data_dir / name).stat()
            h.update(f"{name}:{st.st_size}:{st.st_mtime_ns};".encode())
        except OSError:
            h.update(f"{name}:-;".encode())
    return h.hexdigest()[:16]


def fingerprint(data_dir: Path, step: int) -> str:
    """Girdi parquet dosyaları, portföy, adım ve sürüm: aynıysa motor yeniden çalışmaz."""
    names = [p.name for p in data_dir.glob("*.parquet") if not p.name.startswith("strat_")] + [
        "portfolio.json"
    ]
    return f"v{VERSION}-s{step}-f{int(R.FUNDAMENTALS)}-{_stat_key(data_dir, names)}"


def ai_key(data_dir: Path) -> str:
    """Açık pazarlar da anahtardadır: pazar kapatılınca önbellekteki eski tablo hemen düşer."""
    return f"{','.join(config.AI_MARKETS)}|{_stat_key(data_dir, list(AI_INPUTS))}"


@contextmanager
def _lock(data_dir: Path) -> Iterator[bool]:
    data_dir.mkdir(parents=True, exist_ok=True)
    with open(data_dir / LOCK, "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


# ------------------------------------------------------------------ girdiler (site modülleriyle)
def _site_inputs() -> dict[str, Any]:
    """Risksiz TL faizi, TÜFE ve kur eğrileri (sitenin eğri kodu), portföydeki hisseler."""
    from .. import curves, db, portfolio

    if os.environ.get("STRATEGY_CHILD"):
        # Alt süreçte sitenin bağlantısı ayrı geçici dizine taşar (site süreciyle çakışmasın)
        tmp = config.DATA_DIR / ".duckdb_tmp_strateji_site"
        tmp.mkdir(parents=True, exist_ok=True)
        db.reload()
        db._conn.execute(f"SET temp_directory = '{tmp.as_posix()}'")  # noqa: SLF001
    rf_curve = curves.class_curve("faiz")
    rf = list(zip(rf_curve.dates, rf_curve.values, strict=True)) if rf_curve else None
    held: dict[str, set[str]] = {}
    try:
        p = portfolio.path()
        if p.exists():
            pf = portfolio.from_payload(json.loads(p.read_text()))
            for h in pf.holdings:
                held.setdefault(h.market, set()).add(h.symbol)
    except (OSError, ValueError):
        log.warning("portföy okunamadı; ileriye dönük kayıt yalnızca evrenle")
    return {"rf": rf, "cpi": curves.cpi(), "usd": curves.usd(), "portfolio": held}


def latest_rows(con) -> list[dict[str, Any]]:  # type: ignore[no-untyped-def]
    """Her hisse ve strateji için son veri gününün sinyali (evren dışı hisseler dahil)."""
    return paper._rows(
        con,
        """
        SELECT s AS strategy, market, k AS symbol, d AS date, signal, score, x2, xd,
               in_uni AS in_universe
        FROM sig WHERE is_latest AND signal IS NOT NULL
        ORDER BY 1, 2, 3
        """,
    )


def _karne_rows(ev: dict[str, Any]) -> list[dict[str, Any]]:
    keep = (
        "strategy",
        "market",
        "h",
        "side",
        "period",
        "n",
        "hit",
        "avg",
        "avg_gross",
        "first",
        "last",
        "dates",
        "mean_x",
        "t",
        "p",
        "sharpe",
        "mdd",
        "dsr",
        "sr0",
        "turnover",
        "trades_py",
        "stock_rows",
    )
    return [{k: r.get(k) for k in keep} for r in ev["karne"]]


# ------------------------------------------------------------------ derleme
def build(
    data_dir: Path | None = None,
    *,
    step: int | None = None,
    force: bool = False,
    now: datetime | None = None,
    extra: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Sinyalleri, karneyi ve ileriye dönük kaydı kurar. Özet (meta) döner."""
    data_dir = data_dir or config.DATA_DIR
    step = max(int(step or R.STEP_DAYS), 1)
    with _lock(data_dir) as ok:
        if not ok:
            return {"skipped": "başka bir derleme sürüyor"}
        out: dict[str, Any] = {}
        fp = fingerprint(data_dir, step)
        old = read_meta(data_dir)
        fresh = (
            not force
            and old.get("fingerprint") == fp
            and not old.get("error")
            and all((data_dir / f"{t}.parquet").exists() for t in TABLES)
        )
        if fresh:
            out = {**old, "skipped": "girdi değişmedi"}
        else:
            out = _build(data_dir, step, fp, now, extra)
        try:
            refresh_news(data_dir)
        except Exception:
            log.exception("haber sinyali tablosu kurulamadı")
        try:
            refresh_ai_accuracy(data_dir)
        except Exception:
            log.exception("Claude isabet önbelleği kurulamadı")
        return out


def _build(
    data_dir: Path,
    step: int,
    fp: str,
    now: datetime | None,
    extra: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    t0 = time.monotonic()
    timings: dict[str, float] = {}
    meta: dict[str, Any] = {
        "version": VERSION,
        "fingerprint": fp,
        "step": step,
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "fundamentals": R.FUNDAMENTALS,
        "holdout": R.HOLDOUT,
        "start": R.START,
        "horizons": list(R.HORIZONS),
        "primary_h": R.PRIMARY_H,
    }

    def lap(name: str) -> None:
        timings[name] = round(time.monotonic() - t0 - sum(timings.values()), 2)

    try:
        inputs = _site_inputs()
        lap("girdiler")
        con = engine.connect(data_dir, MEMORY, THREADS)
        runs = engine.run_all(con, step, inputs["rf"])
        markets = [r.k for r in runs]
        meta["markets"] = markets
        meta["available"] = {r.k: r.available for r in runs}
        lap("sinyaller")
        ev = report.evaluate(con, markets, step)
        meta["coverage"] = diagnose.coverage(con, markets, ev)
        lap("karne")
        cur = report.curves(con, step)
        periods = report.curve_periods(cur, ev.get("latest", {}), inputs["cpi"], inputs["usd"])
        stock = report.stock_table(con, step)
        lap("hisse")
        latest = latest_rows(con)
        if extra is None:
            extra = _news_extra(con, data_dir, latest, inputs["portfolio"])
        recorded = paper.record(con, data_dir, inputs["portfolio"], extra=extra, now=now, step=step)
        scored = paper.score(con, data_dir)
        lap("kayit")
        con.close()
        write_table(data_dir / "strat_latest.parquet", latest)
        write_table(data_dir / "strat_karne.parquet", _karne_rows(ev))
        write_table(data_dir / "strat_curves.parquet", cur)
        write_table(data_dir / "strat_curve_periods.parquet", periods)
        write_table(data_dir / "strat_stock.parquet", stock)
        write_table(data_dir / "strat_paper_karne.parquet", scored["karne"])
        write_table(data_dir / "strat_paper_stock.parquet", scored["stock"])
        lap("yazma")
        meta.update(
            {
                "latest": ev.get("latest", {}),
                "status": [
                    {"strategy": s, "market": m, "status": st}
                    for (s, m), st in sorted(ev.get("status", {}).items())
                ],
                "trials": ev.get("trials", 0),
                "sr_var": ev.get("sr_var"),
                "pbo": ev.get("pbo", {}),
                "paper": {"recorded": recorded, "logged": scored["logged"]},
                "signals": len(latest),
                "error": None,
            }
        )
    except Exception as exc:
        log.exception("strateji derlemesi başarısız")
        meta["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    meta["seconds"] = round(time.monotonic() - t0, 1)
    meta["timings"] = timings
    meta["built_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    write_json(data_dir / META, meta)
    return meta


# ------------------------------------------------------------------ haber puanı (haber_llm)
def trading_days(data_dir: Path, markets: list[str], since: date) -> dict[str, list[date]]:
    """Pazarların işlem günleri: motorun takvimiyle aynı kaynak (ölçüt sepetinin günleri)."""
    out: dict[str, list[date]] = {}
    con = duckdb.connect()
    try:
        for m in markets:
            if m not in R.MARKETS:
                continue
            p = data_dir / f"{R.MARKETS[m].bench}.parquet"
            if not p.exists():
                continue
            out[m] = [
                r[0]
                for r in con.execute(
                    f"SELECT DISTINCT CAST(date AS DATE) FROM read_parquet('{p.as_posix()}') "
                    "WHERE idx > 0 AND CAST(date AS DATE) >= ? ORDER BY 1",
                    [since],
                ).fetchall()
            ]
    finally:
        con.close()
    return out


def news_rows(
    data_dir: Path,
    latest: dict[str, date],
    universe: set[tuple[str, str]] | None = None,
    portfolio: dict[str, set[str]] | None = None,
    detail: bool = False,
) -> list[dict[str, Any]]:
    """Son veri günü için haber_llm satırları (``app.news_llm.paper_rows``)."""
    from .. import news_llm

    days = {m: d for m, d in latest.items() if isinstance(d, date)}
    if not days or not (data_dir / news_llm.SCORES).exists():
        return []
    cals = trading_days(data_dir, list(days), min(days.values()) - timedelta(days=40))
    return news_llm.paper_rows(
        data_dir, days, cals, universe=universe, portfolio=portfolio, detail=detail
    )


def _news_extra(
    con,  # type: ignore[no-untyped-def]
    data_dir: Path,
    latest: list[dict[str, Any]],
    portfolio: dict[str, set[str]],
) -> list[dict[str, Any]]:
    """İleriye dönük kayda eklenecek haber_llm satırları; hata derlemeyi bozmaz."""
    try:
        days = dict(
            con.execute("SELECT market, max(d) FROM sig WHERE is_latest GROUP BY 1").fetchall()
        )
        universe = {(r["market"], r["symbol"]) for r in latest if r.get("in_universe")}
        return news_rows(data_dir, days, universe, portfolio)
    except Exception:
        log.exception("haber sinyalleri kayda eklenemedi")
        return []


def refresh_news(data_dir: Path | None = None) -> int:
    """``strat_news.parquet``: son derlemenin veri günündeki haber_llm sinyalleri, gerekçe ve
    haber günüyle (hisse ve portföy kartı). Puan dosyası yoksa ve tablo da yoksa yazılmaz."""
    data_dir = data_dir or config.DATA_DIR
    path = data_dir / f"{NEWS}.parquet"
    latest: dict[str, date] = {}
    for m, d in (read_meta(data_dir).get("latest") or {}).items():
        try:
            latest[m] = date.fromisoformat(str(d)[:10])
        except ValueError:
            continue
    universe: set[tuple[str, str]] = set()
    lp = data_dir / "strat_latest.parquet"
    if lp.exists():
        t = pq.read_table(lp)
        if {"market", "symbol", "in_universe"} <= set(t.column_names):
            universe = {
                (r["market"], r["symbol"])
                for r in t.select(["market", "symbol", "in_universe"]).to_pylist()
                if r["in_universe"]
            }
    rows = news_rows(data_dir, latest, universe, detail=True)
    if rows or path.exists():
        write_table(path, rows)
    return len(rows)


# ------------------------------------------------------------------ Claude isabeti önbelleği
def refresh_ai_accuracy(data_dir: Path | None = None, force: bool = False) -> bool:
    """``ai_signals.accuracy()`` sonucunu (hisse başına fiyat taraması, yavaş) dosyaya yazar."""
    data_dir = data_dir or config.DATA_DIR
    key = ai_key(data_dir)
    path = data_dir / AI_ACC
    if not force and path.exists():
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("key") == key:
                return False
        except (OSError, ValueError):
            pass
    from .. import ai_signals

    t0 = time.monotonic()
    acc = ai_signals.accuracy()
    write_json(
        path,
        {
            "key": key,
            "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "seconds": round(time.monotonic() - t0, 2),
            "acc": acc,
        },
    )
    return True


# ------------------------------------------------------------------ alt süreç
def spawn(force: bool = False) -> subprocess.Popen | None:
    """Derleyiciyi ayrı süreçte başlatır (beklemez). Kilit tutuluyorsa çocuk hemen çıkar."""
    data_dir = config.DATA_DIR
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "DUCKDB_MEMORY": CHILD_SITE_MEMORY, "STRATEGY_CHILD": "1"}
        args = [sys.executable, "-m", "app.strategies", "calistir"]
        if force:
            args.append("--zorla")
        logf = open(data_dir / LOG, "ab")  # noqa: SIM115 (çocuk süreç devralır)
        try:
            return subprocess.Popen(
                args,
                cwd=Path(__file__).resolve().parents[2],
                env=env,
                stdout=logf,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
        finally:
            logf.close()
    except OSError:
        log.exception("strateji derleyicisi başlatılamadı")
        return None


def stale(data_dir: Path | None = None) -> bool:
    data_dir = data_dir or config.DATA_DIR
    meta = read_meta(data_dir)
    return (
        meta.get("version") != VERSION
        or meta.get("fingerprint") != fingerprint(data_dir, R.STEP_DAYS)
        or not all((data_dir / f"{t}.parquet").exists() for t in TABLES)
    )
