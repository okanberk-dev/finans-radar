"""İleriye dönük kayıt (paper trading, ADR-042): gerçek dış-örneklem testi.

Her yeni veri gününde, evrendeki ve portföydeki hisselerin bütün strateji sinyalleri
``{DATA_DIR}/strategy_paper/{pazar}/{gün}.parquet`` dosyasına kayıt zamanıyla **bir kez** yazılır;
dosya varsa üzerine yazılmaz. Kayıt, işlemin yapılacağı günün (sinyal gününden sonraki ilk işlem
günü) kapanışından önce yazılmamışsa canlı karneye girmez. Ufuk (5/15/21 işlem günü) dolunca
geçmiş testle aynı yöntemle (bir gün gecikme, ölçüte göre fazla getiri, değişen sinyale 2 ×
maliyet) puanlanır. Günlük kayıtlar haftanın ve ayın son işlem gününe süzülerek haftalık ve aylık
karne de çıkar.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from . import registry as R

log = logging.getLogger(__name__)

FOLDER = "strategy_paper"
SCHEMA = pa.schema(
    [
        ("strategy", pa.string()),
        ("market", pa.string()),
        ("date", pa.date32()),
        ("symbol", pa.string()),
        ("signal", pa.string()),
        ("score", pa.float64()),
        ("in_universe", pa.bool_()),
        ("portfolio", pa.bool_()),
        ("logged_at", pa.timestamp("us", tz="UTC")),
        ("step", pa.int32()),
    ]
)
FREQS = ("gunluk", "haftalik", "aylik")
FREQ_LABELS = {"gunluk": "Günlük", "haftalik": "Haftalık", "aylik": "Aylık"}


def folder(data_dir: Path) -> Path:
    return data_dir / FOLDER


def path_for(data_dir: Path, market: str, day: date) -> Path:
    return folder(data_dir) / market / f"{day.isoformat()}.parquet"


def write_once(path: Path, table: pa.Table) -> bool:
    """Dosyayı yalnızca yoksa yazar (bağlantı ile atomik; var olan kayıt değişmez)."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".tmp{os.getpid()}")
    pq.write_table(table, tmp, compression="zstd")
    try:
        os.link(tmp, path)
    except FileExistsError:
        return False
    finally:
        tmp.unlink(missing_ok=True)
    os.chmod(path, 0o444)
    return True


def record(
    con: duckdb.DuckDBPyConnection,
    data_dir: Path,
    portfolio: dict[str, set[str]] | None = None,
    extra: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
    step: int = R.STEP_DAYS,
) -> dict[str, str]:
    """Son veri gününün sinyallerini (evren + portföy) kaydeder. Pazar -> durum."""
    now = now or datetime.now(UTC)
    portfolio = portfolio or {}
    out = {}
    for market, day in con.execute(
        "SELECT market, max(d) FROM sig WHERE is_latest GROUP BY 1"
    ).fetchall():
        path = path_for(data_dir, market, day)
        if path.exists():
            out[market] = f"{day} zaten kayıtlı"
            continue
        mine = sorted(portfolio.get(market, set()))
        rows = con.execute(
            """
            SELECT s, market, d, k, signal, score, in_uni, list_contains(?, k) AS pf
            FROM sig WHERE is_latest AND market = ? AND (in_uni OR list_contains(?, k))
            ORDER BY s, k
            """,
            [mine, market, mine],
        ).fetchall()
        recs = [
            {
                "strategy": s,
                "market": m,
                "date": d,
                "symbol": k,
                "signal": sg,
                "score": sc,
                "in_universe": bool(u),
                "portfolio": bool(pf),
                "logged_at": now,
                "step": step,
            }
            for s, m, d, k, sg, sc, u, pf in rows
        ]
        recs += [
            {**r, "logged_at": now, "step": step}
            for r in (extra or [])
            if r["market"] == market and r["date"] == day
        ]
        if not recs:
            continue
        ok = write_once(path, pa.Table.from_pylist(recs, schema=SCHEMA))
        out[market] = f"{day}: {len(recs)} sinyal kaydedildi" if ok else f"{day} zaten kayıtlı"
    return out


def _entry_close_utc(day: date, market: R.Market) -> datetime:
    local = datetime(day.year, day.month, day.day, market.close_hour, tzinfo=ZoneInfo(market.tz))
    return local.astimezone(UTC)


# BIST'in sabit tarihli resmî tatilleri (ay, gün). Dini bayramlar her yıl kayar, kodda yok:
# tahmin en kötü durumda bir bayram gününü işlem günü sayar, yani son tarihi erken koyar
# (kayıt "geç" görünür, karneye haksız yere girmez). Gerçek gün veriye gelince yeniden hesaplanır.
BIST_FIXED_HOLIDAYS = {(1, 1), (4, 23), (5, 1), (5, 19), (7, 15), (8, 30), (10, 29)}


def is_session(market: str, day: date) -> bool:
    """Takvim tahmini: ABD'de NYSE tatilleri kodda (realtime), BIST'te hafta içi ve sabit tatiller."""
    if market == "abd":
        from .. import realtime

        return realtime.is_trading_day(day)
    return day.weekday() < 5 and (day.month, day.day) not in BIST_FIXED_HOLIDAYS


def next_session(market: str, day: date, n: int = 1) -> date:
    """`day`'den sonraki n. işlem günü (takvim tahmini)."""
    d = day
    while n > 0:
        d += timedelta(days=1)
        if is_session(market, d):
            n -= 1
    return d


def entry_due(market: str, day: date, known_entry: date | None) -> datetime:
    """Kaydın yazılmış olması gereken son an: işlem gününün (sinyal gününden sonraki ilk işlem
    günü) kapanışı, UTC.

    İşlem günü fiyat verisinde henüz yoksa (veri günü ilerlemeden yazılan kayıt) takvimden
    tahmin edilir. Eskiden bu durumda son tarih boş kalıyor ve kayıt geç yazılmış olsa da
    "bekliyor" sayılıyordu (2026-12-21: 17.12 verisi 21.12'de yazıldı, 'late: 0' göründü).
    """
    entry = known_entry or next_session(market, day, R.LAG)
    return _entry_close_utc(entry, R.MARKETS[market])


def score(con: duckdb.DuckDBPyConnection, data_dir: Path) -> dict[str, list[dict[str, Any]]]:
    """Kayıtlı sinyalleri puanlar: karne (strateji × pazar × frekans × ufuk × yön) ve hisse
    başına özet. Kayıt yoksa boş döner."""
    files = sorted(folder(data_dir).glob("*/*.parquet"))
    if not files:
        return {"karne": [], "logged": [], "stock": []}
    glob = (folder(data_dir) / "*" / "*.parquet").as_posix()
    con.execute(
        f"CREATE OR REPLACE TABLE paper AS SELECT * FROM read_parquet('{glob}', union_by_name = true)"
    )
    markets = [m for (m,) in con.execute("SELECT DISTINCT market FROM paper").fetchall()]
    parts = []
    for m in markets:
        mk = R.MARKETS.get(m)
        if (
            mk is None
            or not con.execute(
                "SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [f"cal_{m}"]
            ).fetchone()[0]
        ):
            continue
        # Giriş günü ve kapanış saati (UTC): kayıt bundan önce yazılmış olmalı
        entries = con.execute(
            f"""
            SELECT DISTINCT p.date, c1.d FROM paper p
            JOIN cal_{m} c0 ON c0.d = p.date LEFT JOIN cal_{m} c1 ON c1.i = c0.i + {R.LAG}
            WHERE p.market = '{m}'
            """
        ).fetchall()
        con.execute(f"CREATE OR REPLACE TABLE due_{m} (d DATE, due TIMESTAMPTZ)")
        rows = [(d, entry_due(m, d, e)) for d, e in entries]
        if rows:
            con.executemany(f"INSERT INTO due_{m} VALUES (?, ?)", rows)
        # Yalnızca kayıtlı hisselerin kayıt başlangıcından sonraki fiyatları (küçük tablo)
        con.execute(
            f"""
            CREATE OR REPLACE TABLE ppx_{m} AS
            SELECT x.k, x.d, x.p FROM px_{m} x
            WHERE x.d >= (SELECT min(date) FROM paper WHERE market = '{m}')
              AND x.k IN (SELECT DISTINCT symbol FROM paper WHERE market = '{m}')
            """
        )
        exits = [("in", R.LAG)] + [(str(h), R.LAG + h) for h in R.HORIZONS]
        sel = ", ".join(f"c{n}.d AS d_{n}, c{n}.b AS b_{n}" for n, _ in exits)
        joins = " ".join(f"LEFT JOIN cal_{m} c{n} ON c{n}.i = c0.i + {o}" for n, o in exits)
        # Çıkış günü işlem yoksa ilk yeniden işlem günü (bir yıl içinde), yoksa son fiyat
        px_sel = ["xin.p AS p_in"]
        px_join = [f"LEFT JOIN ppx_{m} xin ON xin.k = e.symbol AND xin.d = e.d_in"]
        for h in R.HORIZONS:
            px_sel.append(
                f"CASE WHEN e.d_{h} IS NULL THEN NULL WHEN a{h}.d IS NOT NULL "
                f"AND a{h}.d <= e.d_{h} + 365 THEN a{h}.p ELSE z{h}.p END AS p_{h}"
            )
            px_join.append(
                f"ASOF LEFT JOIN ppx_{m} a{h} ON a{h}.k = e.symbol AND e.d_{h} <= a{h}.d "
                f"ASOF LEFT JOIN ppx_{m} z{h} ON z{h}.k = e.symbol AND e.d_{h} >= z{h}.d"
            )
        parts.append(
            f"""
            SELECT e.*, {", ".join(px_sel)}
            FROM (
              SELECT p.*, du.due, {sel},
                     date_trunc('week', p.date) AS wk, date_trunc('month', p.date) AS mo
              FROM paper p JOIN cal_{m} c0 ON c0.d = p.date
              LEFT JOIN due_{m} du ON du.d = p.date
              {joins}
              WHERE p.market = '{m}'
            ) e
            {" ".join(px_join)}
            """
        )
    if not parts:
        return {"karne": [], "logged": [], "stock": []}
    con.execute("CREATE OR REPLACE TABLE pscored AS " + " UNION ALL ".join(parts))
    # Haftalık ve aylık: haftanın / ayın son kayıtlı günü
    con.execute(
        """
        CREATE OR REPLACE TABLE pfreq AS
        WITH last AS (
          SELECT market, date,
                 date = max(date) OVER (PARTITION BY market, wk) AS wk_last,
                 date = max(date) OVER (PARTITION BY market, mo) AS mo_last
          FROM (SELECT DISTINCT market, wk, mo, date FROM pscored)
        )
        SELECT s.*, f.freq FROM pscored s
        JOIN last l ON l.market = s.market AND l.date = s.date
        JOIN (VALUES ('gunluk'), ('haftalik'), ('aylik')) f(freq)
          ON f.freq = 'gunluk' OR (f.freq = 'haftalik' AND l.wk_last)
          OR (f.freq = 'aylik' AND l.mo_last)
        """
    )
    cost = " ".join(f"WHEN '{k}' THEN {m.cost}" for k, m in R.MARKETS.items())
    hs = []
    for h in R.HORIZONS:
        hs.append(
            f"""
            SELECT strategy, market, freq, symbol, date, signal, in_universe, portfolio, valid,
                   is_new, {h} AS h,
                   CASE WHEN p_in > 0 AND p_{h} > 0 AND b_{h} > 0 THEN
                     CASE signal WHEN 'AL' THEN 1 ELSE -1 END
                     * ((p_{h} / p_in) / (b_{h} / b_in) - 1)
                     - CASE WHEN is_new THEN 2 * (CASE market {cost} ELSE 0.002 END) ELSE 0 END
                   END AS g
            FROM pn WHERE d_{h} IS NOT NULL AND signal IN ('AL', 'SAT')
            """
        )
    con.execute(
        f"""
        CREATE OR REPLACE TABLE pg AS
        WITH pn AS (
          SELECT *, coalesce(logged_at < due, false) AS valid,
                 NOT coalesce(lag(signal) OVER w = signal, false) AS is_new
          FROM pfreq
          WINDOW w AS (PARTITION BY strategy, market, symbol, freq ORDER BY date)
        )
        {" UNION ALL ".join(hs)}
        """
    )
    karne = _rows(
        con,
        """
        SELECT strategy, market, freq, h, coalesce(signal, 'ALL') AS side,
               count(*) FILTER (WHERE g IS NOT NULL) AS n,
               avg(CASE WHEN g > 0 THEN 1.0 ELSE 0.0 END) FILTER (WHERE g IS NOT NULL) AS hit,
               avg(g) AS avg, count(*) FILTER (WHERE g IS NULL) AS pending
        FROM pg WHERE valid AND in_universe
        GROUP BY GROUPING SETS ((strategy, market, freq, h, signal), (strategy, market, freq, h))
        """,
    )
    pending = _rows(
        con,
        """
        SELECT p.strategy, p.market, count(*) AS logged, min(p.date) AS first, max(p.date) AS last,
               count(*) FILTER (WHERE p.due IS NOT NULL AND p.logged_at >= p.due) AS late,
               count(*) FILTER (WHERE p.d_in IS NULL) AS waiting
        FROM pscored p WHERE p.in_universe GROUP BY 1, 2
        """,
    )
    stock = _rows(
        con,
        f"""
        SELECT strategy, market, symbol, count(*) FILTER (WHERE g IS NOT NULL) AS n,
               avg(CASE WHEN g > 0 THEN 1.0 ELSE 0.0 END) FILTER (WHERE g IS NOT NULL) AS hit,
               avg(g) AS avg
        FROM pg WHERE valid AND freq = 'gunluk' AND h = {R.PRIMARY_H}
        GROUP BY 1, 2, 3
        """,
    )
    return {"karne": karne, "logged": pending, "stock": stock}


def _rows(con: duckdb.DuckDBPyConnection, sql: str) -> list[dict[str, Any]]:
    rel = con.execute(sql)
    names = [d[0] for d in rel.description]
    return [dict(zip(names, r, strict=True)) for r in rel.fetchall()]
