"""Sert fiyat hareketleri ve o günlerin haberleri.

İki soru yanıtlanır:
1. Bu hisse (ya da piyasa) en çok hangi günlerde yükseldi ve düştü, o günlerde ne açıklandı?
2. En büyük yükseliş ve düşüş dönemleri hangileriydi?

Hisse sayfasında günler yatırımcının yaşadığı ham getiriyle sıralanır; her günün yanında
piyasanın aynı günkü hareketi ve aradaki fark verilir. Böylece piyasa %5 düşerken %5 düşen
hisse ("piyasayla birlikte") ile piyasa yatayken %8 düşen hisse (şirkete özgü) ayırt edilir.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote_plus

from . import crises, events

# Aynı olayın art arda günlerini (tavan/taban serileri) tek kayıtta toplamak için en az aralık
MIN_GAP_SESSIONS = 5
# İşlem sırası uzun süre kapalı kaldıysa hareket tek güne ait değildir
HALT_DAYS = 10
# Dönüş eşiği: bir yükselişin bittiğini söylemek için zirveden en az bu kadar geri çekilme
ZIGZAG = 0.30
# Art arda bu büyüklükte (ya da daha sert) aynı yönlü günler tek hareket sayılır
STREAK_MIN = 0.05


def _ok(x: Any) -> bool:
    return x is not None and not (isinstance(x, float) and (math.isnan(x) or math.isinf(x)))


def daily(series: list[dict], value: str = "adj_close", bench: str = "bench") -> list[dict]:
    """Günlük getiri, piyasa getirisi ve piyasadan arındırılmış (göreli) getiri."""
    out: list[dict] = []
    prev = None
    for row in series:
        v = row.get(value)
        if not _ok(v) or v <= 0:
            continue
        if prev is not None:
            ret = v / prev[value] - 1
            b0, b1 = prev.get(bench), row.get(bench)
            mkt = b1 / b0 - 1 if _ok(b0) and _ok(b1) and b0 else None
            out.append(
                {
                    "date": row["date"],
                    "prev_date": prev["date"],
                    "ret": ret,
                    "mkt": mkt,
                    "abn": (1 + ret) / (1 + mkt) - 1 if mkt is not None and mkt > -1 else None,
                    "close": row.get("close", v),
                    "halt": (row["date"] - prev["date"]).days > HALT_DAYS,
                    "action": bool(row.get("corporate_action_day")),
                }
            )
        prev = row
    return out


def _compound(rows: list[dict], field: str) -> float | None:
    total = 1.0
    for r in rows:
        v = r.get(field)
        if v is None:
            return None
        total *= 1 + v
    return total - 1


def extremes(
    moves: list[dict],
    k: int = 8,
    key: str = "abn",
    gap: int = MIN_GAP_SESSIONS,
    streaks: bool = True,
) -> dict[str, list[dict]]:
    """En sert k yükseliş ve k düşüş; sıralama piyasadan arındırılmış getiriyle (yoksa ham).

    ``streaks``: art arda aynı yönde en az STREAK_MIN hareket eden günler tek hareket sayılır
    (tavan ya da taban serisi) ve bileşik getirisiyle sıralanır. Kayıtta ``first`` serinin ilk,
    ``date`` son günüdür; ``prev_date`` seriden önceki son işlem günüdür.
    ``gap``: seçilen iki hareket arasında en az bu kadar işlem günü olmalıdır.
    """

    def score(m: dict) -> float:
        v = m.get(key)
        return v if v is not None else m["ret"]

    n = len(moves)
    out: dict[str, list[dict]] = {}
    for kind, sign in (("up", 1), ("down", -1)):
        cands: list[tuple[float, int, int]] = []  # (bileşik skor, ilk indeks, son indeks)
        i = 0
        while i < n:
            j = i
            if streaks and sign * score(moves[i]) >= STREAK_MIN:
                # Yalnızca gerçekten art arda günler birleşir: araya askı (listeden çıkarılmış
                # gün) girdiyse seri orada biter
                while (
                    j + 1 < n
                    and sign * score(moves[j + 1]) >= STREAK_MIN
                    and moves[j + 1].get("prev_date", moves[j]["date"]) == moves[j]["date"]
                ):
                    j += 1
            total = 1.0
            for m in moves[i : j + 1]:
                total *= 1 + score(m)
            if sign * (total - 1) > 0:
                cands.append((total - 1, i, j))
            i = j + 1
        picked: list[dict] = []
        spans: list[tuple[int, int]] = []
        for total, lo, hi in sorted(cands, key=lambda c: sign * c[0], reverse=True):
            if len(picked) >= k:
                break
            if any(lo - b < gap and a - hi < gap for a, b in spans):
                continue
            rows = moves[lo : hi + 1]
            spans.append((lo, hi))
            picked.append(
                {
                    **rows[-1],
                    "first": rows[0]["date"],
                    "prev_date": rows[0]["prev_date"],
                    "days": len(rows),
                    "ret": _compound(rows, "ret"),
                    "mkt": _compound(rows, "mkt"),
                    "abn": _compound(rows, "abn"),
                    "kind": kind,
                    "score": total,
                }
            )
        out[kind] = picked
    return out


def episodes(series: list[dict], value: str = "adj_close", k: int = 5) -> dict[str, list[dict]]:
    """Zigzag ile en büyük yükseliş ve düşüş dönemleri (dönüş eşiği ZIGZAG).

    Düşüşlerde eski zirvenin ilk aşıldığı gün de bulunur (toparlanma).
    """
    pts = [(r["date"], r[value]) for r in series if _ok(r.get(value)) and r[value] > 0]
    if len(pts) < 3:
        return {"up": [], "down": []}
    up_th, down_th = 1 + ZIGZAG, 1 / (1 + ZIGZAG)
    pivots = [pts[0]]  # dönüş noktaları: (tarih, değer)
    hi = lo = pts[0]
    trend = 0  # 1 yükseliyor, -1 düşüyor, 0 belirsiz
    for d, v in pts[1:]:
        if v > hi[1]:
            hi = (d, v)
        if v < lo[1]:
            lo = (d, v)
        if trend >= 0 and v <= hi[1] * down_th:
            if hi[0] != pivots[-1][0]:
                pivots.append(hi)
            trend, lo = -1, (d, v)
        elif trend <= 0 and v >= lo[1] * up_th:
            if lo[0] != pivots[-1][0]:
                pivots.append(lo)
            trend, hi = 1, (d, v)
    last = hi if trend >= 0 else lo
    if last[0] != pivots[-1][0]:
        pivots.append(last)
    if pivots[-1][0] != pts[-1][0] and trend != 0:
        pivots.append(pts[-1])  # süren hareket

    dates = [d for d, _ in pts]
    out: dict[str, list[dict]] = {"up": [], "down": []}
    for (d0, v0), (d1, v1) in zip(pivots, pivots[1:], strict=False):
        ret = v1 / v0 - 1
        if ret == 0:
            continue
        row: dict[str, Any] = {
            "start": d0,
            "end": d1,
            "ret": ret,
            "days": (d1 - d0).days,
            "ongoing": d1 == pts[-1][0],
        }
        if ret < 0:
            j = bisect_right(dates, d1)
            rec = next((d for d, v in pts[j:] if v >= v0), None)
            row["recovered"] = rec
            row["recovery_days"] = (rec - d1).days if rec else None
        out["up" if ret > 0 else "down"].append(row)
    out["up"] = sorted(out["up"], key=lambda r: r["ret"], reverse=True)[:k]
    out["down"] = sorted(out["down"], key=lambda r: r["ret"])[:k]
    return out


# ----------------------------------------------------------------- bağlam ve haberler
def _as_date(x: Any) -> date | None:
    if isinstance(x, datetime):
        return x.date()
    return x if isinstance(x, date) else None


def search_url(query: str, start: date, end: date) -> str:
    """O tarihlerin haberleri için arama bağlantısı (yalnızca bağlantı; içerik çekilmez)."""
    fmt = "%m/%d/%Y"
    tbs = f"cdr:1,cd_min:{start.strftime(fmt)},cd_max:{end.strftime(fmt)}"
    return f"https://www.google.com/search?q={quote_plus(query)}&tbm=nws&tbs={quote_plus(tbs)}"


def context(move: dict, market: str) -> list[dict]:
    """Günün bilinen bağlamı: derlenmiş piyasa olayı ve kriz dönemi."""
    d = move["date"]
    tags: list[dict] = []
    region = "TR" if market == "bist" else "US"
    day = move.get("first") or d
    while day <= d and len(tags) < 2:
        ev = events.on(day, region)
        if ev:
            tags.append({"kind": "event", **ev})
        day += timedelta(days=1)
    for c in crises.for_market(market):
        if c["start"] <= d <= c["end"]:
            tags.append({"kind": "crisis", "title": c["name"], "text": c["note"]})
            break
    return tags


def attach_news(
    picked: list[dict],
    news: list[dict],
    market: str,
    query: str,
    per_move: int = 4,
) -> None:
    """Her hareket gününe, bir önceki işlem gününden o güne kadar yayımlanan bildirimleri ekler.

    BIST: KAP bildirimleri (özel durum açıklamaları önce). ABD: SEC başvuruları.
    Bildirim seans kapandıktan sonra da gelebildiği için pencere önceki işlem gününü içerir.
    """
    by_day: dict[date, list[dict]] = {}
    for n in news:
        d = _as_date(n.get("publish_ts") if market == "bist" else n.get("filing_date"))
        if d:
            by_day.setdefault(d, []).append(n)
    for m in picked:
        start, end = m["prev_date"], m["date"]
        found: list[dict] = []
        d = start
        while d <= end:
            found.extend(by_day.get(d, []))
            d += timedelta(days=1)
        if market == "bist":
            found.sort(
                key=lambda n: (n.get("disclosure_class") != "ODA", n.get("publish_ts") or end)
            )
        else:
            found.sort(key=lambda n: (n.get("form") not in ("8-K", "10-Q", "10-K"), n.get("form")))
        m["news"] = found[:per_move]
        m["news_more"] = max(len(found) - per_move, 0)
        m["context"] = context(m, market)
        m["search"] = search_url(query, start - timedelta(days=1), end + timedelta(days=1))
        m["with_market"] = (
            m.get("mkt") is not None and abs(m["mkt"]) >= 0.03 and m["ret"] * m["mkt"] > 0
        )


def stock_story(
    series: list[dict],
    market: str,
    symbol: str,
    name: str,
    load_news: Callable[[list[tuple[date, date]]], list[dict]] | None = None,
) -> dict[str, Any] | None:
    """Hisse sayfası için: en sert günler (haberleriyle) ve en büyük dönemler.

    ``load_news`` verilen tarih pencerelerindeki bildirimleri getirir; böylece yalnızca seçilen
    günlerin haberleri sorgulanır.
    """
    moves = [m for m in daily(series) if not m["halt"]]
    if len(moves) < 60:
        return None
    has_bench = any(m["abn"] is not None for m in moves[-60:])
    top = extremes(moves, k=6, key="ret")
    query = f"{symbol} {name}" if name and name != symbol else f"{symbol} hisse"
    picked = top["up"] + top["down"]
    news = load_news([(m["prev_date"], m["date"]) for m in picked]) if load_news else []
    attach_news(picked, news, market, query)
    eps = episodes(series)
    for kind in ("up", "down"):
        for e in eps[kind]:
            e["crises"] = [
                c["name"]
                for c in crises.for_market(market)
                if c["start"] <= e["end"] and c["end"] >= e["start"]
            ][:3]
            e["search"] = search_url(query, e["start"], e["end"])
    return {
        "top": top,
        "episodes": eps,
        "pins": [{"d": m["date"], "v": m["ret"], "a": m["abn"], "k": m["kind"]} for m in picked],
        "has_bench": has_bench,
    }


def market_days(series: list[dict], market: str, k: int = 15) -> dict[str, list[dict]]:
    """Piyasa endeksinin en sert günleri; derlenmiş olay açıklamalarıyla."""
    moves = daily(series, value="adj_close", bench="_none")
    # Piyasa günleri tek tek listelenir: derlenmiş olaylar güne göre eşleşir
    top = extremes(moves, k=k, key="ret", gap=1, streaks=False)
    label = "Borsa İstanbul" if market == "bist" else "Wall Street borsa"
    for kind in ("up", "down"):
        for m in top[kind]:
            m["context"] = context(m, market)
            m["search"] = search_url(
                label, m["prev_date"] - timedelta(days=1), m["date"] + timedelta(days=1)
            )
    return top


def catalog(market: str) -> list[dict]:
    """Derlenmiş olayların tamamı (yeniden eskiye), yıllara göre gruplanmış ve arama bağlantılı."""
    region = "TR" if market == "bist" else "US"
    label = "Borsa İstanbul" if market == "bist" else "Wall Street borsa"
    groups: dict[int, list[dict]] = {}
    for e in events.for_region(region):
        d = e["day"]
        e["search"] = search_url(label, d - timedelta(days=1), d + timedelta(days=1))
        groups.setdefault(d.year, []).append(e)
    return [{"year": y, "rows": rows} for y, rows in sorted(groups.items(), reverse=True)]
