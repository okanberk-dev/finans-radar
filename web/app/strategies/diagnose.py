"""Hangi strateji hangi pazarda neden sinyal üretmiyor ya da neden karar verilemiyor (ADR-043).

Motorun kurduğu tablolardan (``base_{m}``, ``sc_{m}``, ``sig``) kapsam sayıları çıkarır ve okunur
bir neden yazar. Hiçbir sinyali ya da karneyi değiştirmez: yalnızca eksik veriyi görünür kılar;
sonuç ``strat_meta.json`` içinde durur, sayfalar ve görev çıktısı oradan okur.
"""

from __future__ import annotations

from typing import Any

import duckdb

from . import engine
from . import registry as R

# Stratejinin fiyat dışındaki girdisi: (motorun tablosu, zaman sütunu, okunur kaynak adı)
SOURCES: dict[tuple[str, str], tuple[str, str, str]] = {
    ("karlilik", "bist"): ("gpa_bist", "pub", "KAP bilanço içerikleri"),
    ("karlilik", "abd"): ("gpa_abd", "pub", "tarihli SEC bilanço kayıtları"),
    ("bilanco_kaymasi", "bist"): ("ev_bist", "day0_d", "KAP bilanço takvimi"),
    ("bilanco_kaymasi", "abd"): ("ev_abd", "day0_d", "SEC 8-K bilanço bildirimleri"),
}

# Strateji çalışıyor ama bu hissede sinyal yok: olağan nedeni
STOCK_REASON = {
    "trend": "200 günlük fiyat geçmişi yok",
    "tsmom": "bir yıllık fiyat geçmişi yok",
    "momentum": "bir yıllık fiyat geçmişi yok",
    "dusuk_oynaklik": "bir yıllık fiyat geçmişi yok",
    "karlilik": "güncel bilançosunda brüt kâr yok (banka gibi) ya da bilançosu henüz inmedi",
    "bilanco_kaymasi": f"son {R.PEAD_ACTIVE_DAYS} işlem gününde bilanço açıklaması yok",
    "rsi": "100 günlük fiyat geçmişi yok",
    "haber_llm": "son günlerde puanlanmış haberi yok",
}


def coverage(
    con: duckdb.DuckDBPyConnection, markets: list[str], ev: dict[str, Any]
) -> list[dict[str, Any]]:
    """Strateji × pazar başına kapsam: son günde ve değerlendirme günlerinde kaç hisse."""
    sel = {
        (r["strategy"], r["market"]): r
        for r in ev.get("karne", [])
        if r["h"] == R.PRIMARY_H and r["side"] == "ALL" and r["period"] == "secim"
    }
    out = []
    for m in markets:
        universe = con.execute(
            f"SELECT count(*) FROM base_{m} WHERE is_latest AND in_uni"
        ).fetchone()[0]
        scored = {
            r[0]: r[1]
            for r in con.execute(
                f"SELECT s.s, count(*) FROM sc_{m} s JOIN base_{m} b ON b.k = s.k AND b.d = s.d "
                "WHERE b.is_latest AND b.in_uni AND s.score IS NOT NULL GROUP BY 1"
            ).fetchall()
        }
        rows = {
            r[0]: r[1:]
            for r in con.execute(
                """
                SELECT s, count(*) FILTER (WHERE is_latest AND in_uni),
                       count(DISTINCT d) FILTER (WHERE is_eval AND in_uni),
                       min(d) FILTER (WHERE is_eval AND in_uni),
                       max(d) FILTER (WHERE is_eval AND in_uni)
                FROM sig WHERE market = ? GROUP BY 1
                """,
                [m],
            ).fetchall()
        }
        for key in R.BACKTESTED:
            if m not in R.STRATEGIES[key].markets:
                continue
            latest, dates, first, last = rows.get(key, (0, 0, None, None))
            item: dict[str, Any] = {
                "strategy": key,
                "market": m,
                "universe": universe,
                "scored": scored.get(key, 0),
                "latest": latest,
                "dates": dates,
                "first": first,
                "last": last,
            }
            item["source"] = _source(con, key, m)
            item["reason"] = reason(item, sel.get((key, m)))
            out.append(item)
    return out


def _source(con: duckdb.DuckDBPyConnection, key: str, market: str) -> dict[str, Any] | None:
    spec = SOURCES.get((key, market))
    if spec is None:
        return None
    table, col, origin = spec
    if not engine.has(con, table):
        return {"name": origin, "rows": 0, "stocks": 0, "first": None, "last": None}
    n, k, lo, hi = con.execute(
        f"SELECT count(*), count(DISTINCT k), min(CAST({col} AS DATE)), max(CAST({col} AS DATE)) "
        f"FROM {table}"
    ).fetchone()
    return {"name": origin, "rows": n, "stocks": k, "first": lo, "last": hi}


def reason(item: dict[str, Any], sel: dict[str, Any] | None) -> str | None:
    """Sinyal ya da karar neden yok? Sorun yoksa None."""
    key, m = item["strategy"], item["market"]
    if not R.enabled(key, m):
        return "Temel veriye dayanan stratejiler kapalı (STRATEGY_FUNDAMENTALS)."
    src = item.get("source")
    if src is not None and not src["rows"]:
        return f"Kaynak veri henüz gelmedi: {src['name']}."
    if not item["latest"]:
        if key in engine.CROSS and item["scored"] < engine.CROSS_MIN:
            return (
                f"Evrendeki {item['universe']} hissenin {item['scored']} tanesinde güncel veri var; "
                f"sıralama için en az {engine.CROSS_MIN} gerekir."
            )
        if key == "bilanco_kaymasi":
            return f"Evrende son {R.PEAD_ACTIVE_DAYS} işlem gününde ölçülebilen bilanço açıklaması yok."
        return "Son veri gününde hiçbir hisse kuralın gerektirdiği geçmişe sahip değil."
    n, dates = (sel or {}).get("n") or 0, (sel or {}).get("dates") or 0
    if n < R.MIN_SIGNALS or dates < R.MIN_DATES:
        text = (
            f"Seçim döneminde {n} sinyal, {dates} değerlendirme günü var; karar için en az "
            f"{R.MIN_SIGNALS} sinyal ve {R.MIN_DATES} gün gerekir."
        )
        if src is not None and src["first"]:
            text += f" Kaynak veri {src['first']:%d.%m.%Y} gününde başlıyor."
        return text
    return None


def summary(meta: dict[str, Any], karne: list[dict[str, Any]]) -> list[str]:
    """Görev çıktısı için strateji × pazar başına bir satır (canlıda ne çalışıyor, ne çalışmıyor)."""
    status = {(r["strategy"], r["market"]): r["status"] for r in meta.get("status", [])}
    idx = {
        (r["strategy"], r["market"], r["period"]): r
        for r in karne
        if r.get("h") == R.PRIMARY_H and r.get("side") == "ALL"
    }

    def cell(r: dict[str, Any] | None) -> str:
        if not r or not r.get("n"):
            return "-"
        t = "-" if r.get("t") is None else f"{r['t']:.2f}"
        return f"n={r['n']} isabet=%{(r['hit'] or 0) * 100:.0f} ort=%{(r['avg'] or 0) * 100:+.2f} t={t}"

    lines = []
    for c in meta.get("coverage", []):
        k = (c["strategy"], c["market"])
        dsr = (idx.get((*k, "secim")) or {}).get("dsr")
        src = c.get("source")
        lines.append(
            f"{c['market']:4s} {c['strategy']:16s} {status.get(k, 'sonuç yok'):10s} "
            f"bugün {c['latest']}/{c['universe']} | seçim {cell(idx.get((*k, 'secim')))}"
            f" dsr={'-' if dsr is None else f'{dsr:.2f}'} | test {cell(idx.get((*k, 'test')))}"
            + (
                f" | kaynak {src['rows']} satır {src['stocks']} hisse {src['first']}..{src['last']}"
                if src
                else ""
            )
            + (f" | {c['reason']}" if c.get("reason") else "")
        )
    return lines
