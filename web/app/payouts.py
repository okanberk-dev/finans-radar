"""BIST'te temettü, bedelsiz ve bedelli günleri (ADR-045).

Borsa İstanbul'un günlük bülteni Aralık 2015'ten beri bu günleri bir kodla işaretler (`bist_actions`).
Gün kesindir; tutar bültende yazmaz, o günün açılışındaki fiyat düşüşünden tahmin edilir. 2016'daki
gerçek düzeltmelerle ölçüldüğünde tek ödemede ortalama hata fiyatın yaklaşık %1,4'ü (çok işlem gören
hisselerde %0,7'si). Bu yüzden tutar yalnızca belirgin olduğunda ve "yaklaşık" diye yazılır.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from . import db

DIVIDEND = 6
KINDS = {1: "Bedelli", 3: "Bedelsiz", 4: "Sermaye azaltımı", DIVIDEND: "Temettü"}
YEARS = 5
# Son 12 ayın tahmini toplamı bunun altındaysa tahmin hatasından ayırt edilemez, tutar yazılmaz
MIN_SHOWN = 0.03

_cache: dict[str, Any] = {}


@dataclass(frozen=True)
class Paid:
    count: int = 0  # son 12 aydaki temettü günü sayısı
    last: date | None = None  # son temettü günü
    years: int = 0  # son beş yılın (12 aylık dilimler) kaçında temettü var
    share: float = 0.0  # son 12 ayda ödenenlerin fiyata oranı (tahmini)

    @property
    def shown_share(self) -> float | None:
        return self.share if self.share >= MIN_SHOWN else None


NONE = Paid()


def codes(raw: str | None) -> set[int]:
    """Bülten kodu: "06", "6" ya da aynı gün iki işlem varsa "01-03"."""
    return {int(x) for x in re.findall(r"\d+", raw or "")}


def label(raw: str | None) -> str:
    names = [name for code, name in KINDS.items() if code in codes(raw)]
    if not names:
        return "Kurumsal işlem"
    return " ve ".join([names[0], *(n.lower() for n in names[1:])])


def available() -> bool:
    """Temettü günleri siteye geldi mi?"""
    return db.has("bist_actions")


def adjusted() -> bool:
    """Sitedeki fiyatlar temettü günlerine göre düzeltilmiş mi?

    Günler (`bist_actions`) pipeline'ın yeni sürümünden sonra bir saat içinde, fiyatlar ise sonraki
    tam senkronda gelir. Bu yüzden fiyatların kendisine bakılır: düzeltilen gün yeni sürümde
    `corporate_action_day` olarak işaretlidir.
    """
    if not (available() and db.has("bist_prices")):
        return False
    gen = db.generation()
    if _cache.get("adjusted_gen") != gen:
        r = db.one(
            "SELECT count(*) AS n, count(*) FILTER (WHERE p.corporate_action_day) AS done "
            "FROM bist_actions a JOIN bist_prices p "
            "ON p.symbol = a.symbol AND p.date::DATE = a.date::DATE WHERE a.ratio < 1"
        )
        _cache.update(adjusted_gen=gen, adjusted=bool(r and r["n"] and r["done"] >= 0.9 * r["n"]))
    return _cache["adjusted"]


def note() -> str:
    """BIST getirilerinin yanına yazılan not; fiyatlar neyi kapsıyorsa onu söyler."""
    if adjusted():
        return "Aralık 2015'ten beri temettüler yaklaşık olarak dahil, daha eskileri dahil değil."
    return "Temettüler dahil değil."


def summarize(events: list[tuple[date, str | None, float | None]], as_of: date) -> Paid:
    """Bir hissenin işlem günlerinden (gün, kod, düzeltme oranı) temettü özeti."""
    paid = [(d, r) for d, code, r in events if DIVIDEND in codes(code) and d <= as_of]
    if not paid:
        return NONE
    recent = [r for d, r in paid if d > as_of - timedelta(days=365)]
    slices = {(as_of - d).days // 365 for d, _ in paid}
    return Paid(
        count=len(recent),
        last=max(d for d, _ in paid),
        years=sum(1 for k in range(YEARS) if k in slices),
        share=sum(1 - r for r in recent if r is not None and 0 < r < 1),
    )


def paid_by_symbol() -> dict[str, Paid]:
    """Sembol -> temettü özeti; veri yenilenince (db.generation) baştan hesaplanır."""
    if not available():
        return {}
    gen = db.generation()
    if _cache.get("gen") != gen:
        last = (
            db.one("SELECT max(date)::DATE AS d FROM bist_prices")
            if db.has("bist_prices")
            else None
        )
        events: dict[str, list[tuple[date, str | None, float | None]]] = {}
        for r in db.rows(
            "SELECT symbol, date::DATE AS d, code, ratio FROM bist_actions WHERE date IS NOT NULL"
        ):
            events.setdefault(str(r["symbol"]), []).append((r["d"], r["code"], r["ratio"]))
        as_of = (last or {}).get("d") or max(
            (e[0] for v in events.values() for e in v), default=None
        )
        summary = {s: summarize(v, as_of) for s, v in events.items()} if as_of else {}
        _cache.update(gen=gen, map=summary)
    return _cache["map"]


def paid(symbol: str | None) -> Paid | None:
    """Hissenin temettü özeti; None "bilinmiyor" demektir (işaretler gelmedi ya da hisse yok)."""
    return paid_by_symbol().get(symbol, NONE) if symbol and available() else None


def history(symbol: str, limit: int = 40) -> list[dict[str, Any]]:
    """Hisse sayfası: kurumsal işlem günleri ve türleri, yeniden eskiye."""
    if not db.has("bist_prices"):
        return []
    if not available():
        rows = db.rows(
            "SELECT date::DATE AS date, NULL AS code FROM bist_prices "
            "WHERE symbol = ? AND corporate_action_day ORDER BY 1 DESC LIMIT ?",
            [symbol, limit],
        )
    else:
        rows = db.rows(
            "SELECT p.date::DATE AS date, a.code FROM bist_prices p "
            "LEFT JOIN bist_actions a ON a.symbol = p.symbol AND a.date::DATE = p.date::DATE "
            "WHERE p.symbol = ? AND (p.corporate_action_day OR a.code IS NOT NULL) "
            "ORDER BY 1 DESC LIMIT ?",
            [symbol, limit],
        )
    return [{"date": r["date"], "label": label(r["code"]) if r["code"] else None} for r in rows]
