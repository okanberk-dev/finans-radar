"""Şirketin iş kolu, temettü geçmişi ve katılım uygunluğu (ADR-044).

BIST için ayrı bir sektör listesi yok; Borsa İstanbul'un her gün yayımladığı endeks bileşenleri
(`bist_index_members`) bu bilgiyi zaten taşır: "BIST Banka" endeksindeki hisse bankadır, "BIST
Temettü 10 Yıl"daki hisse uzun süredir temettü dağıtıyordur. ABD'de sektör tarama tablosunda
İngilizce gelir, burada Türkçe karşılığı verilir. Hiçbiri skorlara katılmaz.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import db

# (endeks kodu, okunur ad). Sıra önemlidir: hisse birden çok sektör endeksindeyse ilk eşleşen alınır
# (dar tanım önce: gayrimenkul ortaklığı "BIST Mali"den önce gelir).
BIST_SECTORS: tuple[tuple[str, str], ...] = (
    ("XBANK", "Banka"),
    ("XSGRT", "Sigorta"),
    ("XFINK", "Faktoring ve finansal kiralama"),
    ("XAKUR", "Aracı kurum"),
    ("XYORT", "Menkul kıymet yatırım ortaklığı"),
    ("XGSYO", "Girişim sermayesi ortaklığı"),
    ("XGMYO", "Gayrimenkul yatırım ortaklığı"),
    ("XHOLD", "Holding ve yatırım"),
    ("XGIDA", "Gıda ve içecek"),
    ("XKMYA", "Kimya, petrol ve plastik"),
    ("XMANA", "Demir, çelik ve metal"),
    ("XMESY", "Makine, otomotiv ve elektrikli eşya"),
    ("XTAST", "Çimento, cam ve seramik"),
    ("XTEKS", "Tekstil ve deri"),
    ("XKAGT", "Orman, kâğıt ve basım"),
    ("XMADN", "Madencilik"),
    ("XINSA", "İnşaat"),
    ("XELKT", "Elektrik"),
    ("XILTM", "İletişim"),
    ("XBLSM", "Bilişim"),
    ("XULAS", "Ulaştırma"),
    ("XSPOR", "Spor kulübü"),
    ("XTRZM", "Turizm ve restoran"),
    ("XKNKL", "Turizm ve restoran"),
    ("XYIHZ", "Turizm ve restoran"),
    ("XPTIC", "Perakende"),
    ("XTTIC", "Toptan ticaret"),
    ("XTCRT", "Ticaret"),
    # Alt sektör endeksi olmayan hisse için geniş gruplar
    ("XUTEK", "Teknoloji"),
    ("XUHIZ", "Diğer hizmetler"),
    ("XUSIN", "Diğer sanayi"),
    ("XUMAL", "Diğer finans"),
)

# ABD: Wikipedia listelerindeki GICS (S&P 500) ve ICB (Nasdaq-100) adları
US_SECTORS: dict[str, str] = {
    "Information Technology": "Teknoloji",
    "Technology": "Teknoloji",
    "Communication Services": "İletişim ve medya",
    "Telecommunications": "İletişim ve medya",
    "Health Care": "Sağlık",
    "Financials": "Finans",
    "Consumer Discretionary": "Otomobil, giyim ve eğlence",
    "Consumer Staples": "Gıda ve temel ihtiyaç",
    "Industrials": "Sanayi",
    "Energy": "Enerji",
    "Utilities": "Elektrik, su ve gaz",
    "Real Estate": "Gayrimenkul",
    "Materials": "Hammadde",
    "Basic Materials": "Hammadde",
    "Blank Check": "Birleşme şirketi (SPAC)",
    "Fund": "Yatırım fonu",
}
# Kendi işi olmayanlar: "aynı işi yapan şirketler" kıyası bunlarda anlamsızdır
NOT_COMPANIES = (US_SECTORS["Blank Check"], US_SECTORS["Fund"])

# Borsa İstanbul tanımı: BIST Temettü 10 Yıl, 5 Yıl ve BIST Temettü endeksleri sırasıyla son 10, 5 ve
# 3 yılda nakit temettü dağıtan şirketlerin paylarından oluşur
DIVIDEND_INDICES: tuple[tuple[str, int], ...] = (("XT10Y", 10), ("XT05Y", 5), ("XTMTU", 3))
# Katılım finansı (faizsiz finans) ilkelerine uygun sayılan paylar
PARTICIPATION_INDEX = "XKTUM"


@dataclass(frozen=True)
class Profile:
    """Endeks üyeliğinden çıkan bilgiler; endeks verisi yoksa hepsi None."""

    sector: str | None = None
    dividend_years: int | None = None  # 10, 5, 3 ya da 0 (temettü endeksinde değil)
    participation: bool | None = None  # katılım (faizsiz) esaslarına uygun listede mi


EMPTY = Profile()
_cache: dict[str, Any] = {}


def us_label(sector: str | None) -> str | None:
    if not sector:
        return None
    return US_SECTORS.get(sector, sector)


def bist_sector(codes: set[str]) -> str | None:
    """Hissenin üye olduğu endeks kodlarından sektörü: listedeki ilk eşleşme."""
    return next((label for code, label in BIST_SECTORS if code in codes), None)


def profile_from(codes: set[str]) -> Profile:
    return Profile(
        sector=bist_sector(codes),
        dividend_years=next((y for code, y in DIVIDEND_INDICES if code in codes), 0),
        participation=PARTICIPATION_INDEX in codes,
    )


def bist_profiles() -> dict[str, Profile]:
    """Sembol -> profil; veri yenilenince (db.generation) baştan kurulur."""
    if not db.has("bist_index_members"):
        return {}
    gen = db.generation()
    if _cache.get("gen") != gen:
        members: dict[str, set[str]] = {}
        for r in db.rows("SELECT symbol, index_code FROM bist_index_members"):
            members.setdefault(str(r["symbol"]), set()).add(str(r["index_code"]))
        _cache.update(gen=gen, map={s: profile_from(c) for s, c in members.items()})
    return _cache["map"]


def profile(market: str, symbol: str, screen: dict[str, Any] | None = None) -> Profile:
    if market == "bist":
        return bist_profiles().get(symbol, EMPTY)
    return Profile(sector=us_label((screen or {}).get("sector")))
