"""Değerlendirme ve karne (ADR-042): maliyet sonrası fazla getiri, dönemler, istatistikler.

``engine`` sinyalleri ve ileri fiyatları kurduktan sonra burada:
- her AL / SAT sinyalinin 5, 15 ve 21 işlem günlük net fazla getirisi (maliyet: sinyal önceki
  değerlendirme gününe göre değiştiyse 2 × tek yön),
- dönem başına (seçim, test, son 5 yıl, tümü) sinyal ve gün düzeyinde ölçüler,
- Deflated Sharpe, PBO ve yayın kuralına göre durum,
- AL sepetinin ve ölçütün değeri (nominal, reel TL, USD), hisse başına "sinyali izlemek /
  hisseyi tutmak / ölçütü tutmak" karşılaştırması
hesaplanıp küçük Parquet tablolarına yazılır. Sayfalar yalnızca bu tabloları okur.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date
from typing import Any

import duckdb

from ..whatif import Curve, add_years
from . import registry as R
from . import stats as S

PERIODS = ("secim", "test", "son5", "tum")
PERIOD_LABELS = {
    "secim": "Seçim dönemi",
    "test": "Test dönemi",
    "son5": "Son 5 yıl",
    "tum": "Tümü",
}
SIDES = ("AL", "SAT", "ALL")


def _cost_case() -> str:
    whens = " ".join(f"WHEN '{k}' THEN {m.cost}" for k, m in R.MARKETS.items())
    return f"(CASE market {whens} ELSE 0.002 END)"


def build_tables(con: duckdb.DuckDBPyConnection, markets: list[str]) -> bool:
    """bt (değerlendirilen sinyaller) ve bth (ufuk başına net getiri) tablolarını kurar."""
    fwd = [
        m
        for m in markets
        if con.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [f"fwd_{m}"]
        ).fetchone()[0]
    ]
    if not fwd:
        return False
    hs = R.HORIZONS
    cols = ", ".join(
        f"f.d_{h}, least(greatest(f.p_{h} / f.p_in, 0.1), 10) - 1 AS r{h}, "
        f"f.b_{h} / f.b_in - 1 AS b{h}"
        for h in hs
    )
    union = " UNION ALL ".join(f"SELECT '{m}' AS market, * FROM fwd_{m}" for m in fwd)
    keys = ", ".join(f"'{s}'" for s in R.BACKTESTED)
    con.execute(
        f"""
        CREATE OR REPLACE TABLE bt AS
        WITH s AS (
          SELECT *, lag(gi) OVER w AS pgi, lag(signal) OVER w AS psig
          FROM sig WHERE is_eval AND in_uni AND s IN ({keys})
          WINDOW w AS (PARTITION BY s, market, k ORDER BY d)
        ),
        f AS ({union})
        SELECT s.s, s.market, s.d, s.k, s.gi, s.signal, s.score,
               NOT coalesce(s.pgi = s.gi - 1 AND s.psig = s.signal, false) AS is_new,
               f.d_in, f.p_in, {cols}
        FROM s JOIN f ON f.market = s.market AND f.k = s.k AND f.d = s.d
        WHERE f.p_in > 0
        """
    )
    parts = []
    for h in hs:
        parts.append(
            f"""
            SELECT s, market, d, k, gi, signal, is_new, {h} AS h, d_{h} AS d_exit,
                   r{h} AS r, b{h} AS b,
                   CASE signal WHEN 'AL' THEN 1 ELSE -1 END * ((1 + r{h}) / (1 + b{h}) - 1) AS gross
            FROM bt WHERE signal IN ('AL', 'SAT') AND r{h} IS NOT NULL AND b{h} IS NOT NULL
            """
        )
    con.execute(
        "CREATE OR REPLACE TABLE bth AS SELECT *, gross - CASE WHEN is_new THEN 2 * "
        f"{_cost_case()} ELSE 0 END AS g FROM ({' UNION ALL '.join(parts)})"
    )
    con.execute(
        "CREATE OR REPLACE TABLE latest_d AS SELECT market, max(d) AS d FROM sig GROUP BY 1"
    )
    return True


def _period_filters() -> dict[str, str]:
    """Dönem koşulları (bth / bt satırları için). Seçim döneminde getiri penceresi test
    dönemine taşan sinyal atılır (arındırma)."""
    hold = f"DATE '{R.HOLDOUT}'"
    recent = (
        f"(SELECT l.d - INTERVAL {R.RECENT_YEARS} YEAR FROM latest_d l WHERE l.market = x.market)"
    )
    return {
        "secim": f"x.d < {hold} AND x.d_exit < {hold}",
        "test": f"x.d >= {hold}",
        "son5": f"x.d >= {recent}",
        "tum": "true",
    }


def signal_stats(con: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    """Sinyal düzeyinde: sayı, isabet (net fazla getiri yönü doğru), ortalama net ve brüt."""
    flt = _period_filters()
    aggs = []
    for p, cond in flt.items():
        aggs += [
            f"count(*) FILTER (WHERE {cond}) AS n_{p}",
            f"avg(CASE WHEN g > 0 THEN 1.0 ELSE 0.0 END) FILTER (WHERE {cond}) AS hit_{p}",
            f"avg(g) FILTER (WHERE {cond}) AS avg_{p}",
            f"avg(gross) FILTER (WHERE {cond}) AS gross_{p}",
            f"min(x.d) FILTER (WHERE {cond}) AS first_{p}",
            f"max(x.d) FILTER (WHERE {cond}) AS last_{p}",
        ]
    rows = con.execute(
        f"""
        SELECT s, market, h, coalesce(signal, 'ALL') AS side, {", ".join(aggs)}
        FROM bth x
        GROUP BY GROUPING SETS ((s, market, h, signal), (s, market, h))
        """
    ).fetchall()
    names = [d[0] for d in con.description]
    out = []
    for r in rows:
        rec = dict(zip(names, r, strict=True))
        for p in PERIODS:
            out.append(
                {
                    "strategy": rec["s"],
                    "market": rec["market"],
                    "h": rec["h"],
                    "side": rec["side"],
                    "period": p,
                    "n": rec[f"n_{p}"] or 0,
                    "hit": rec[f"hit_{p}"],
                    "avg": rec[f"avg_{p}"],
                    "avg_gross": rec[f"gross_{p}"],
                    "first": rec[f"first_{p}"],
                    "last": rec[f"last_{p}"],
                }
            )
    return out


def turnover_stats(con: duckdb.DuckDBPyConnection, step: int) -> dict[tuple, dict[str, Any]]:
    """İşlem sıklığı: yeni (değişen) AL/SAT sinyallerinin payı ve hisse başına yıllık sayısı."""
    flt = _period_filters()
    out: dict[tuple, dict[str, Any]] = {}
    for p, cond in flt.items():
        cond = cond.replace("x.d_exit", "x.d")  # işlem sıklığı ufuktan bağımsız
        for s, market, rows, new in con.execute(
            f"""
            SELECT s, market, count(*) AS n,
                   count(*) FILTER (WHERE is_new AND signal IN ('AL', 'SAT')) AS new
            FROM bt x WHERE {cond} GROUP BY 1, 2
            """
        ).fetchall():
            years = rows * step / 252
            out[(s, market, p)] = {
                "turnover": new / rows if rows else None,
                "trades_py": new / years if years else None,
                "stock_rows": rows,
            }
    return out


def date_series(con: duckdb.DuckDBPyConnection) -> dict[tuple, list[tuple]]:
    """(strateji, pazar, ufuk) -> [(gün, çıkış günü, gi, o günün ortalama net getirisi, adet)]."""
    out: dict[tuple, list[tuple]] = defaultdict(list)
    for s, market, h, d, d_exit, gi, x, n in con.execute(
        """
        SELECT s, market, h, d, max(d_exit), max(gi), avg(g), count(*)
        FROM bth GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4
        """
    ).fetchall():
        out[(s, market, h)].append((d, d_exit, gi, x, n))
    return out


def _in_period(p: str, d: date, d_exit: date | None, latest: date) -> bool:
    if p == "secim":
        return d < R.HOLDOUT and d_exit is not None and d_exit < R.HOLDOUT
    if p == "test":
        return d >= R.HOLDOUT
    if p == "son5":
        return d >= add_years(latest, -R.RECENT_YEARS)
    return True


def series_stats(rows: list[tuple], h: int, step: int, chain_every: int | None) -> dict[str, Any]:
    xs = [r[3] for r in rows]
    t = S.newey_west_t(xs, math.ceil(h / step))
    out: dict[str, Any] = {
        "dates": len(xs),
        "mean_x": S.mean(xs),
        "t": t,
        "p": S.p_value(t),
        "sharpe": S.sharpe(xs, 252 / h),
        "mdd": None,
    }
    if chain_every:
        chain = [r[3] for r in rows if r[2] is not None and r[2] % chain_every == 0]
        out["mdd"] = S.max_drawdown(chain)
    return out


def chain_every(step: int) -> int | None:
    """Birincil ufukta örtüşmeyen zincir için kaç değerlendirme gününde bir (yoksa None)."""
    if step <= R.PRIMARY_H and R.PRIMARY_H % step == 0:
        return R.PRIMARY_H // step
    return None


def status_of(sel: dict[str, Any] | None, test: dict[str, Any] | None) -> str:
    """Ön kayıtlı yayın kuralı (ADR-042)."""
    if not sel or (sel.get("dates") or 0) < R.MIN_DATES or (sel.get("n") or 0) < R.MIN_SIGNALS:
        return "yetersiz"
    avg, t, dsr = sel.get("avg"), sel.get("t"), sel.get("dsr")
    if avg is None or t is None or avg <= 0 or t < R.WEAK_T:
        return "yaramadi"
    test_ok = bool(test and test.get("avg") is not None and test["avg"] > 0)
    if t >= R.RULE_T and dsr is not None and dsr >= R.RULE_DSR and test_ok:
        return "kanit"
    return "zayif"


def evaluate(con: duckdb.DuckDBPyConnection, markets: list[str], step: int) -> dict[str, Any]:
    """Karne satırları, durumlar, Deflated Sharpe ve PBO."""
    if not build_tables(con, markets):
        return {"karne": [], "status": {}, "trials": 0}
    latest = dict(con.execute("SELECT market, d FROM latest_d").fetchall())
    karne = signal_stats(con)
    turn = turnover_stats(con, step)
    series = date_series(con)
    every = chain_every(step)
    # Gün düzeyindeki ölçüler yalnızca iki yönün birlikte olduğu satırlara (ALL) yazılır
    per: dict[tuple, dict[str, Any]] = {}
    for (s, market, h), rows in series.items():
        for p in PERIODS:
            sub = [r for r in rows if _in_period(p, r[0], r[1], latest.get(market, r[0]))]
            per[(s, market, h, p)] = series_stats(sub, h, step, every if h == R.PRIMARY_H else None)
    # Deflated Sharpe: seçim dönemi, birincil ufuk; N = bütün strateji × pazar × ufuk denemeleri
    trials = len(series)
    srs = {}
    for (s, market, h, p), st in per.items():
        if p == "secim" and h == R.PRIMARY_H and st["dates"] >= 3:
            xs = [
                r[3]
                for r in series[(s, market, h)]
                if _in_period("secim", r[0], r[1], latest.get(market, r[0]))
            ]
            sd = S.stdev(xs)
            if sd:
                srs[(s, market)] = (xs, sum(xs) / len(xs) / sd)
    sr_var = S.stdev([v[1] for v in srs.values()]) ** 2 if len(srs) >= 2 else 0.0
    dsr = {k: S.deflated_sharpe(v[0], sr_var, trials) for k, v in srs.items()}
    for row in karne:
        key = (row["strategy"], row["market"], row["h"], row["period"])
        if row["side"] == "ALL" and key in per:
            row.update(per[key])
            if row["period"] == "secim" and row["h"] == R.PRIMARY_H:
                d, sr0 = dsr.get((row["strategy"], row["market"]), (None, None))
                row["dsr"], row["sr0"] = d, sr0
        row.update(turn.get((row["strategy"], row["market"], row["period"]), {}))
    # Durum: seçim dönemiyle karar, test dönemiyle doğrulama
    index = {(r["strategy"], r["market"], r["h"], r["side"], r["period"]): r for r in karne}
    status = {}
    for s, market in {(r["strategy"], r["market"]) for r in karne}:
        sel = index.get((s, market, R.PRIMARY_H, "ALL", "secim"))
        test = index.get((s, market, R.PRIMARY_H, "ALL", "test"))
        status[(s, market)] = status_of(sel, test)
    # PBO: pazar başına, stratejilerin seçim dönemi birincil ufuk serileri (ortak günler)
    pbo = {}
    for market in markets:
        cols = {
            s: {r[0]: r[3] for r in rows if _in_period("secim", r[0], r[1], r[0])}
            for (s, mk, h), rows in series.items()
            if mk == market and h == R.PRIMARY_H
        }
        if len(cols) >= 2:
            # Sinyal olmayan gün o strateji için sıfır fazla getiri (pozisyon yok)
            days = sorted(set().union(*(set(c) for c in cols.values())))
            names = sorted(cols)
            matrix = [[cols[n].get(d, 0.0) for n in names] for d in days]
            pbo[market] = S.pbo(matrix, R.PBO_PARTS) if len(matrix) >= 2 * R.PBO_PARTS else None
    return {
        "karne": karne,
        "status": status,
        "trials": trials,
        "sr_var": sr_var,
        "pbo": pbo,
        "latest": latest,
        "series": series,
    }


# ----------------------------------------------------------------- AL sepeti ve hisse karnesi
def curves(con: duckdb.DuckDBPyConnection, step: int) -> list[dict[str, Any]]:
    """AL sepeti (eşit ağırlık, birincil ufuk kadar tutulur; AL yoksa ölçüt), ölçüt ve
    sinyalleri izlemenin ölçüte göre değeri. Satır: dönem sonu günü ve o pencerenin getirileri."""
    every = chain_every(step)
    if not every:
        return []
    h = R.PRIMARY_H
    rows = con.execute(
        f"""
        SELECT s, market, d, min(d_in) AS d_in, max(d_{h}) AS d_out,
               avg(r{h}) FILTER (WHERE signal = 'AL') AS r_al,
               count(*) FILTER (WHERE signal = 'AL') AS n_al,
               avg(CASE WHEN is_new THEN 1.0 ELSE 0.0 END) FILTER (WHERE signal = 'AL') AS new_al,
               max(b{h}) AS b
        FROM bt WHERE gi % {every} = 0 AND r{h} IS NOT NULL AND b{h} IS NOT NULL
        GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
        """
    ).fetchall()
    rel = {
        (s, m, d): x
        for s, m, hh, d, x in con.execute(
            "SELECT s, market, h, d, avg(g) FROM bth GROUP BY 1, 2, 3, 4"
        ).fetchall()
        if hh == h
    }
    out = []
    for s, market, d, d_in, d_out, r_al, n_al, new_al, b in rows:
        cost = R.MARKETS[market].cost
        al = (r_al - 2 * cost * (new_al or 0)) if n_al else b
        out.append(
            {
                "strategy": s,
                "market": market,
                "d": d,
                "d_in": d_in,
                "d_out": d_out,
                "al": al,
                "bench": b,
                "rel": rel.get((s, market, d)),
                "n_al": n_al,
            }
        )
    return _fill_silent(out)


def _fill_silent(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Kuralın hiç sinyal üretmediği pencereler (ör. bilanço açıklaması olmayan günler): sepet
    ölçütte bekler. Pencere atlanırsa para sıfır getiriyle durmuş gibi görünür."""
    windows: dict[tuple[str, date], dict[str, Any]] = {}
    own: dict[tuple[str, str], dict[date, dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        windows.setdefault((r["market"], r["d"]), r)
        own[(r["strategy"], r["market"])][r["d"]] = r
    out = []
    for (s, market), have in own.items():
        first = min(have)
        for m, d in sorted(k for k in windows if k[0] == market and k[1] >= first):
            w = windows[(m, d)]
            wait = {**w, "strategy": s, "al": w["bench"], "rel": None, "n_al": 0}
            out.append(have.get(d) or wait)
    return out


def stock_table(con: duckdb.DuckDBPyConnection, step: int) -> list[dict[str, Any]]:
    """Hisse başına: sinyali izlemek (AL'da hisse, SAT'ta ölçüt, BEKLE'de önceki konum; başta
    hisse elde), hisseyi tutmak ve ölçütü tutmak; birincil ufuk pencereleri, maliyetli."""
    every = chain_every(step)
    h = R.PRIMARY_H
    if not every:
        return []
    recent = (
        f"(SELECT l.d - INTERVAL {R.RECENT_YEARS} YEAR FROM latest_d l WHERE l.market = x.market)"
    )
    rows = con.execute(
        f"""
        WITH w AS (
          SELECT s, market, k, d, signal, r{h} AS r, b{h} AS b,
                 coalesce(last_value(CASE WHEN signal <> 'BEKLE' THEN signal END IGNORE NULLS)
                   OVER o, 'AL') AS pos
          FROM bt WHERE gi % {every} = 0 AND r{h} IS NOT NULL AND b{h} IS NOT NULL
          WINDOW o AS (PARTITION BY s, market, k ORDER BY d ROWS UNBOUNDED PRECEDING)
        ),
        x AS (
          SELECT *, pos <> coalesce(lag(pos) OVER o2, 'AL') AS sw,
                 CASE WHEN pos = 'AL' THEN r ELSE b END AS rf
          FROM w WINDOW o2 AS (PARTITION BY s, market, k ORDER BY d)
        ),
        y AS (
          SELECT *, rf - CASE WHEN sw THEN 2 * {_cost_case()} ELSE 0 END AS rn,
                 d >= {recent} AS recent FROM x
        ),
        sg AS (
          SELECT s, market, k, d, signal, g FROM bth WHERE h = {h}
        )
        SELECT y.s, y.market, y.k, p.period,
               count(*) AS windows, sum(CASE WHEN sw THEN 1 ELSE 0 END) AS switches,
               exp(sum(ln(greatest(1 + rn, 0.01)))) - 1 AS follow,
               exp(sum(ln(greatest(1 + r, 0.01)))) - 1 AS hold,
               exp(sum(ln(greatest(1 + b, 0.01)))) - 1 AS bench,
               min(y.d) AS first, max(y.d) AS last
        FROM y JOIN (VALUES ('son5'), ('tum')) p(period)
          ON p.period = 'tum' OR y.recent
        GROUP BY 1, 2, 3, 4
        """
    ).fetchall()
    names = [d[0] for d in con.description]
    table = {(r[0], r[1], r[2], r[3]): dict(zip(names, r, strict=True)) for r in rows}
    sig_rows = con.execute(
        f"""
        SELECT s, market, k, p.period, count(*) AS n,
               avg(CASE WHEN g > 0 THEN 1.0 ELSE 0.0 END) AS hit, avg(g) AS avg
        FROM bth x JOIN (VALUES ('son5'), ('tum')) p(period)
          ON p.period = 'tum' OR x.d >= {recent}
        WHERE x.h = {h}
        GROUP BY 1, 2, 3, 4
        """
    ).fetchall()
    for s, market, k, period, n, hit, avg in sig_rows:
        rec = table.setdefault(
            (s, market, k, period),
            {"s": s, "market": market, "k": k, "period": period, "windows": 0},
        )
        rec.update(n=n, hit=hit, avg=avg)
    out = []
    for rec in table.values():
        years = (rec.get("windows") or 0) * h / 252
        for name in ("follow", "hold", "bench"):
            total = rec.get(name)
            rec[f"{name}_cagr"] = (
                (1 + total) ** (1 / years) - 1
                if total is not None and years >= 1 and total > -1
                else None
            )
        rec["years"] = years
        out.append(
            {
                "strategy": rec["s"],
                "market": rec["market"],
                "symbol": rec["k"],
                "period": rec["period"],
                **{
                    k: rec.get(k)
                    for k in (
                        "windows",
                        "switches",
                        "follow",
                        "hold",
                        "bench",
                        "follow_cagr",
                        "hold_cagr",
                        "bench_cagr",
                        "years",
                        "n",
                        "hit",
                        "avg",
                        "first",
                        "last",
                    )
                },
            }
        )
    return out


# ----------------------------------------------------------------- üç baz
def three_bases(
    rows: list[dict[str, Any]], market: str, cpi: Curve | None, usd: Curve | None
) -> dict[str, Any] | None:
    """Pencere getirilerinden AL sepeti ve ölçütün yıllık getirisi: pazarın para birimi,
    TÜFE ile reel TL ve diğer para birimi (BIST: USD, ABD: TL)."""
    if not rows:
        return None
    start, end = rows[0]["d_in"], rows[-1]["d_out"]
    years = (end - start).days / 365.25
    if years < 1:
        return None
    out: dict[str, Any] = {"start": start, "end": end, "years": years}
    for name in ("al", "bench"):
        level = 1.0
        for r in rows:
            level *= 1 + (r[name] or 0)
        native = level ** (1 / years) - 1
        out[f"{name}_native"] = native
        fx = usd.at(end) / usd.at(start) if usd and usd.at(start) and usd.at(end) else None
        infl = cpi.at(end) / cpi.at(start) if cpi and cpi.at(start) and cpi.at(end) else None
        if market == "bist":
            out[f"{name}_try"] = native
            out[f"{name}_usd"] = (level / fx) ** (1 / years) - 1 if fx else None
            out[f"{name}_real"] = (level / infl) ** (1 / years) - 1 if infl else None
        else:
            out[f"{name}_usd"] = native
            out[f"{name}_try"] = (level * fx) ** (1 / years) - 1 if fx else None
            out[f"{name}_real"] = (level * fx / infl) ** (1 / years) - 1 if fx and infl else None
    return out


def curve_periods(
    curve_rows: list[dict[str, Any]], latest: dict[str, date], cpi: Curve | None, usd: Curve | None
) -> list[dict[str, Any]]:
    by: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for r in curve_rows:
        by[(r["strategy"], r["market"])].append(r)
    out = []
    for (s, market), rows in by.items():
        last = latest.get(market) or rows[-1]["d"]
        for p in PERIODS:
            sub = [r for r in rows if _in_period(p, r["d"], r["d_out"], last)]
            tb = three_bases(sub, market, cpi, usd)
            if tb:
                out.append({"strategy": s, "market": market, "period": p, **tb})
    return out
