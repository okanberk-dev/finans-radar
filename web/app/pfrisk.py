"""Portföyün geçmişi ve riski: bugünkü adetlerle son bir yıl, piyasayla kıyas ve krizlerde etkisi.

Hesaplar fiyat geçmişi olan hisselerle yapılır; kapsanan ağırlık her sonuçla birlikte verilir.
Bugünkü ağırlıklar geçmişe taşınır: "bu portföy o dönemi yaşasaydı" sorusudur, gerçek getiri değil.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

from . import crises, db

DAYS = 252
BENCH = {
    "abd": ("us_ew", "ABD hisseleri (en çok işlem gören 500, eşit paylı)"),
    "bist": ("bist_ew", "Borsa İstanbul (en çok işlem gören 100, eşit paylı)"),
}
PRICE = {"abd": ("us_prices", "ticker"), "bist": ("bist_prices", "symbol")}


def _covered(held: list[dict[str, Any]], market: str) -> list[dict[str, Any]]:
    return [
        p
        for p in held
        if p["market"] == market and p.get("weight") and len(p.get("hist") or []) > 21
    ]


def _bench_rows(market: str, start: date, end: date) -> list[dict[str, Any]]:
    table = BENCH[market][0]
    if not db.has(table):
        return []
    return db.rows(
        f"SELECT date::DATE AS d, idx FROM {table} WHERE date BETWEEN ? AND ? AND idx > 0 ORDER BY 1",
        [start, end],
    )


def _asof(rows: list[dict[str, Any]], days: list[date]) -> list[float | None]:
    """Her gün için o güne kadarki son değer (tatil ve eksik günler bir önceki günle dolar)."""
    out: list[float | None] = []
    i, last = 0, None
    for d in days:
        while i < len(rows) and rows[i]["d"] <= d:
            last = rows[i]["idx"]
            i += 1
        out.append(last)
    return out


def _max_drawdown(values: list[float], days: list[date]) -> dict[str, Any]:
    peak_i, worst, w_peak, w_trough = 0, 0.0, 0, 0
    for i, v in enumerate(values):
        if v > values[peak_i]:
            peak_i = i
        dd = v / values[peak_i] - 1
        if dd < worst:
            worst, w_peak, w_trough = dd, peak_i, i
    return {
        "dd": worst,
        "dd_amount": values[w_trough] - values[w_peak],
        "peak": days[w_peak],
        "trough": days[w_trough],
    }


def _rets(values: list[float]) -> list[float]:
    return [b / a - 1 for a, b in zip(values, values[1:], strict=False) if a]


def history(held: list[dict[str, Any]], market: str) -> dict[str, Any] | None:
    """Bugünkü adetlerle son bir yılın değeri, piyasa kıyası ve risk ölçüleri."""
    if market not in BENCH:
        return None
    cov = _covered(held, market)
    if not cov:
        return None
    series = []
    for p in cov:
        h = p["hist"][-(DAYS + 1) :]
        scale = h[-1]["c"] / h[-1]["a"]  # düzeltilmiş seri bugünkü fiyat ölçeğine
        series.append({r["d"]: r["a"] * scale * p["h"].qty for r in h})
    days = sorted(set.intersection(*(set(s) for s in series)))
    if len(days) < 21:
        return None
    values = [sum(s[d] for s in series) for d in days]
    bench = _asof(_bench_rows(market, days[0] - timedelta(days=10), days[-1]), days)
    rets = _rets(values)
    out: dict[str, Any] = {
        "symbols": [p["symbol"] for p in cov],
        "coverage": sum(p["weight"] for p in cov),
        "start": days[0],
        "end": days[-1],
        "ret": values[-1] / values[0] - 1,
        "vol": _stdev(rets) * math.sqrt(252) if len(rets) > 1 else None,
        "bad_day": sorted(rets)[int(0.05 * len(rets))] if len(rets) >= 20 else None,
        "bench_name": BENCH[market][1],
        "chart": {
            "d": [d.isoformat() for d in days],
            "p": [round(100 * v / values[0], 3) for v in values],
            "b": None,
        },
        **_max_drawdown(values, days),
    }
    if bench[0] and all(b is not None for b in bench):
        b0 = bench[0]
        out["bench_ret"] = bench[-1] / b0 - 1  # type: ignore[operator]
        out["chart"]["b"] = [round(100 * b / b0, 3) for b in bench]  # type: ignore[operator]
        out["beta"] = _beta(rets, _rets(bench))  # type: ignore[arg-type]
    return out


def _stdev(x: list[float]) -> float:
    m = sum(x) / len(x)
    return math.sqrt(sum((a - m) ** 2 for a in x) / (len(x) - 1))


def _beta(r: list[float], rb: list[float]) -> float | None:
    pairs = [(a, b) for a, b in zip(r, rb, strict=False)]
    if len(pairs) < 20:
        return None
    ma = sum(a for a, _ in pairs) / len(pairs)
    mb = sum(b for _, b in pairs) / len(pairs)
    var = sum((b - mb) ** 2 for _, b in pairs)
    return sum((a - ma) * (b - mb) for a, b in pairs) / var if var > 0 else None


def _window(
    table: str, key: str, col: str, symbols: list[str], start: date, end: date
) -> dict[str, float]:
    """Pencerenin başından (bir önceki kapanış) sonuna getiri; o dönemde işlem görmeyen atlanır.

    İşlem hacmi sıfır olan günler (işleme kapalı hisse için kaynağın tekrarladığı fiyat) sayılmaz:
    ör. 2022'de aylarca işleme kapatılan bir hisse kriz penceresinde "işlem görüyor" görünmesin.
    """
    where = f"{key} IN ({', '.join('?' * len(symbols))}) AND " if symbols else ""
    traded = next(
        (c for c in ("volume", "value_traded", "traded_value") if c in db.columns(table)), None
    )
    if traded:
        where += f"{traded} > 0 AND "
    rows = db.rows(
        f"""
        SELECT {key if symbols else "'_'"} AS s,
               arg_max({col}, date) FILTER (WHERE date < ?) AS a0,
               max(date) FILTER (WHERE date < ?)::DATE AS d0,
               arg_max({col}, date) AS a1, max(date)::DATE AS d1
        FROM {table}
        WHERE {where}date BETWEEN ? AND ? AND {col} > 0
        GROUP BY 1
        """,
        [start, start, *symbols, start - timedelta(days=10), end],
    )
    return {
        r["s"]: r["a1"] / r["a0"] - 1
        for r in rows
        if r["a0"] and r["d0"] and r["d1"] and r["d1"] >= end - timedelta(days=7)
    }


def stress(held: list[dict[str, Any]], market: str) -> list[dict[str, Any]]:
    """Geçmiş kriz pencerelerinde bugünkü ağırlıklarla portföyün (verisi olan kısmı) getirisi."""
    if market not in PRICE:
        return []
    table, key = PRICE[market]
    ws = [p for p in held if p["market"] == market and p.get("weight")]
    if not ws or not db.has(table):
        return []
    bench_table = BENCH[market][0]
    out = []
    for c in crises.for_market(market):
        rets = _window(table, key, "adj_close", [p["symbol"] for p in ws], c["start"], c["end"])
        cov = [p for p in ws if p["symbol"] in rets]
        if not cov:
            continue
        w = sum(p["weight"] for p in cov)
        bench = (
            _window(bench_table, "", "idx", [], c["start"], c["end"]).get("_")
            if db.has(bench_table)
            else None
        )
        out.append(
            {
                **c,
                "ret": sum(p["weight"] * rets[p["symbol"]] for p in cov) / w,
                "bench": bench,
                "coverage": w,
                "symbols": [p["symbol"] for p in cov],
                "worst": min(cov, key=lambda p: rets[p["symbol"]])["symbol"],
                "worst_ret": min(rets[p["symbol"]] for p in cov),
            }
        )
    out.sort(key=lambda r: r["start"], reverse=True)
    return out
