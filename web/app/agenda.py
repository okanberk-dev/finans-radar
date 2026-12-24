"""Yaklaşan önemli günler: faiz kararları, enflasyon verileri ve hisselerin bilanço günleri (ADR-046).

Faiz kararları ve ABD enflasyonu, kurumların yayımladığı takvimlerden elle yazıldı (`url`). Takvimler
yılda bir uzar (TCMB'ninki aralık sonunda); liste bitince satırlar kendiliğinden kalkar. TÜİK
enflasyonu ayın 3'ünde, hafta sonuna gelirse pazartesi yayımlar; bu gün "beklenen" diye gösterilir.
Bilanço günü tahmindir: şirket geçen yıl aynı dönemi hangi gün açıkladıysa onun 52 hafta sonrası.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

from . import db
from .insights import AYLAR

IST = ZoneInfo("Europe/Istanbul")
NY = ZoneInfo("America/New_York")
YEAR = timedelta(weeks=52)
LATE = timedelta(days=14)  # beklenen gün bu kadar geçtiyse tahmin gösterilmez (veri eksiktir)
MATCH = timedelta(days=45)  # geçen yılın aynı dönemi sayılacak en büyük kayma
MAX_GAP = timedelta(days=200)  # iki rapor arası bundan uzunsa aradaki rapor elimizde yoktur
SOON = timedelta(days=60)  # portföydeki hisseler için ne kadar öncesinden gösterilir


class Calendar(NamedTuple):
    key: str
    title: str
    why: str
    at: time
    tz: ZoneInfo
    url: str
    days: tuple[date, ...]


class Report(NamedTuple):
    day: date  # tahmini gün
    last_year: date  # geçen yıl aynı dönemin açıklandığı gün
    due: bool  # tahmini gün geldi ya da birkaç gün geçti


def _days(text: str) -> tuple[date, ...]:
    return tuple(date.fromisoformat(d) for d in text.split())


CALENDARS: tuple[Calendar, ...] = (
    Calendar(
        "tcmb",
        "Merkez Bankası faiz kararı",
        "Faiz düşerse mevduatın getirisi azalır; borsa ve ev fiyatları genelde bundan destek "
        "bulur. Artarsa tersi olur.",
        time(14, 0),
        IST,
        "https://www.tcmb.gov.tr/wps/wcm/connect/ea5d7e65-1943-4d8e-9178-3a1b3e1010db/"
        "2027_Para_Politikas%C4%B1_Metni.pdf?MOD=AJPERES",
        _days(
            "2027-01-21 2027-03-18 2027-04-22 2027-06-10 2027-07-22 2027-09-16 2027-10-21 "
            "2027-12-16 2028-01-20 2028-03-16 2028-04-27 2028-06-15"
        ),
    ),
    Calendar(
        "fed",
        "ABD Merkez Bankası (Fed) faiz kararı",
        "Doların değerini ve ABD hisselerini etkiler.",
        time(14, 0),
        NY,
        "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
        # Kararın açıklandığı ikinci günler. 26-27 Ekim 2027 toplantısında faiz kararı yok.
        _days(
            "2027-01-27 2027-03-17 2027-04-28 2027-06-09 2027-07-28 2027-09-15 2027-11-17 "
            "2028-01-26"
        ),
    ),
    Calendar(
        "abd-tufe",
        "ABD enflasyonu açıklanıyor",
        "Yüksek çıkarsa ABD'de faizin yüksek kalacağı düşünülür; ABD hisseleri genelde geriler.",
        time(8, 30),
        NY,
        "https://www.bls.gov/schedule/news_release/cpi.htm",
        _days(
            "2027-01-13 2027-02-11 2027-03-10 2027-04-13 2027-05-12 2027-06-10 2027-07-14 "
            "2027-08-11 2027-09-14 2027-10-14 2027-11-10 2027-12-10"
        ),
    ),
)
TUIK_URL = "https://veriportali.tuik.gov.tr/tr/press-releases"


def now() -> datetime:
    return datetime.now(IST)


def cpi_day(year: int, month: int) -> date:
    """TÜİK'in o ay enflasyonu açıklaması beklenen gün: ayın 3'ü ya da izleyen pazartesi."""
    d = date(year, month, 3)
    return d + timedelta(days=7 - d.weekday()) if d.weekday() >= 5 else d


def _wait(days: int) -> str:
    return {0: "bugün", 1: "yarın"}.get(days, f"{days} gün sonra")


def upcoming(moment: datetime | None = None, limit: int = 4) -> list[dict[str, Any]]:
    """Bugünden başlayarak sıradaki günler (İstanbul saatiyle)."""
    today = (moment or now()).astimezone(IST).date()
    found = [
        {
            "key": c.key,
            "title": c.title,
            "why": c.why,
            "at": datetime.combine(d, c.at, c.tz).astimezone(IST),
            "url": c.url,
            "exact": True,
        }
        for c in CALENDARS
        for d in c.days
    ]
    for k in range(4):
        years, month = divmod(today.month - 1 + k, 12)
        d = cpi_day(today.year + years, month + 1)
        about = AYLAR[(month - 1) % 12]
        found.append(
            {
                "key": "tufe",
                "title": f"{about} ayı enflasyonu açıklanıyor",
                "why": "Türkiye'de fiyatların ne kadar arttığı belli olur; faiz kararını da etkiler.",
                "at": datetime.combine(d, time(10, 0), IST),
                "url": TUIK_URL,
                "exact": False,
            }
        )
    found = sorted((e for e in found if e["at"].date() >= today), key=lambda e: e["at"])[:limit]
    return [{**e, "wait": _wait((e["at"].date() - today).days)} for e in found]


# ------------------------------------------------------------------ bilanço günleri
def next_report(days: Sequence[date], today: date) -> Report | None:
    """Son rapordan sonraki raporun tahmini günü; geçen yılın karşılığı bilinmiyorsa None."""
    days = sorted(set(days))
    if not days:
        return None
    year_ago = days[-1] - YEAR
    same = min(days, key=lambda d: abs(d - year_ago))
    after = next((d for d in days if d > same), None)
    if after is None or abs(same - year_ago) > MATCH or after - same > MAX_GAP:
        return None
    guess = after + YEAR
    return Report(guess, after, guess <= today) if guess >= today - LATE else None


def _report_days(market: str, symbols: Iterable[str]) -> dict[str, list[date]]:
    """Hisselerin bilanço açıkladığı günler: KAP rapor takvimi ya da SEC 8-K madde 2.02."""
    names = sorted(set(symbols))
    if not names or not db.has("kap_report_dates" if market == "bist" else "sec_filings"):
        return {}
    marks = ", ".join("?" * len(names))
    sql = (
        f"SELECT symbol, min(publish_ts)::DATE AS day FROM kap_report_dates "
        f"WHERE symbol IN ({marks}) AND publish_ts IS NOT NULL GROUP BY symbol, year, period"
        if market == "bist"
        else f"SELECT DISTINCT ticker AS symbol, filing_date::DATE AS day FROM sec_filings "
        f"WHERE ticker IN ({marks}) AND form = '8-K' AND items LIKE '%2.02%' "
        f"AND filing_date IS NOT NULL"
    )
    out: dict[str, list[date]] = {}
    for r in db.rows(sql, names):
        out.setdefault(r["symbol"], []).append(r["day"])
    return out


def report_for(market: str, symbol: str, today: date | None = None) -> Report | None:
    days = _report_days(market, [symbol]).get(symbol, [])
    return next_report(days, today or now().date())


def own_reports(
    holdings: Iterable[tuple[str, str]], today: date | None = None
) -> list[dict[str, Any]]:
    """Portföydeki hisselerden iki ay içinde bilanço açıklaması beklenenler, yakından uzağa."""
    today = today or now().date()
    held = list(holdings)
    out = []
    for market in ("bist", "abd"):
        days = _report_days(market, [s for m, s in held if m == market])
        for symbol, ds in days.items():
            r = next_report(ds, today)
            if r and r.day <= today + SOON:
                out.append({"market": market, "symbol": symbol, "day": r.day, "due": r.due})
    return sorted(out, key=lambda r: (r["day"], r["symbol"]))
