"""Varlık kataloğu ve TL bazında fiyat eğrileri (senaryo ve karşılaştırmalar için).

Her varlık tek bir TL eğrisine indirgenir: dolar bazlı seriler o günün kuruyla çevrilir,
aylık seriler ay sonu tarihine oturtulup aradeğerlenir. Sınıf eğrileri senkronlar arasında
değişmediği için bellekte tutulur.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date, timedelta

from . import db, payouts
from .whatif import Curve, add_months, month_end


@dataclass(frozen=True)
class AssetDef:
    key: str
    label: str  # tablo ve grafik etiketi
    phrase: str  # cümle içinde: "... yatırılsaydı"
    note: str  # yöntem notu (neyi içerir, neyi içermez)
    source: tuple[str, str]  # (tür, ad): daily tablo ya da asset_monthly varlık adı


# Sıra, karşılaştırma tablosundaki varsayılan sıradır.
CLASSES: tuple[AssetDef, ...] = (
    AssetDef("usd", "Dolar", "dolara", "TCMB döviz kuru (alış-satış ortası).", ("usd", "")),
    AssetDef("eur", "Euro", "euroya", "TCMB döviz kuru, ay sonu.", ("monthly", "EUR/TRY")),
    AssetDef(
        "altin",
        "Gram altın",
        "gram altına",
        "Borsa İstanbul Kıymetli Madenler Piyasası kapanışı, ay sonu.",
        ("monthly", "Altın (gram, TL)"),
    ),
    AssetDef(
        "faiz",
        "TL faizi",
        "TL faizine",
        "Gecelik para piyasası faizi (TLREF) ile bileşik getiri; 2019 öncesi için TCMB politika "
        "faizinden türetilmiş vekil. Stopaj ve banka marjı düşülmemiştir; mevduat faizi "
        "genellikle bunun biraz altındadır.",
        ("rate", "TLREF (para piyasası)"),
    ),
    AssetDef(
        "bist",
        "Borsa İstanbul (piyasa)",
        "Borsa İstanbul'un en çok işlem gören 100 hissesine",
        "Her ay en çok işlem gören 100 hissenin eşit paylı sepeti.",
        ("daily", "bist_ew"),
    ),
    AssetDef(
        "xu100",
        "BIST 100 getiri endeksi",
        "BIST 100'e",
        "Borsa İstanbul'un resmi getiri endeksi (temettüler dahil), ay sonu.",
        ("monthly", "BIST 100 getiri endeksi"),
    ),
    AssetDef(
        "abd",
        "ABD hisseleri (piyasa)",
        "ABD'nin en çok işlem gören 500 hissesine",
        "Her ay en çok işlem gören 500 ABD hissesinin eşit ağırlıklı sepeti, TL karşılığı; "
        "bugünkü endeks üyelerinden kurulduğu için geçmiş getiriyi olduğundan iyi gösterir.",
        ("daily_usd", "us_ew"),
    ),
    AssetDef(
        "sp500",
        "S&P 500",
        "S&P 500'e",
        "Endeksin TL karşılığı, ay sonu; temettüler hariç.",
        ("monthly", "S&P 500 (TL)"),
    ),
    AssetDef(
        "nasdaq",
        "Nasdaq",
        "Nasdaq'a",
        "Nasdaq Composite endeksinin TL karşılığı, ay sonu; temettüler hariç.",
        ("monthly", "Nasdaq Composite (TL)"),
    ),
    AssetDef(
        "konut",
        "Konut",
        "konuta",
        "TCMB Konut Fiyat Endeksi (Türkiye geneli). Kira geliri, vergi ve masraflar hariç; "
        "tek bir evin değil ortalamanın seyridir.",
        ("monthly", "Konut (KFE)"),
    ),
    AssetDef(
        "otomobil",
        "Otomobil",
        "otomobile",
        "Kasko değer listesinden türetilen ikinci el değer endeksi; kullanım değeri ve "
        "masraflar hariç.",
        ("monthly", "Otomobil (kasko değer endeksi)"),
    ),
)
BY_KEY = {a.key: a for a in CLASSES}

# Politika faizi vekili: 1 haftalık repo politika faizi olmadan önce gecelik borçlanma faizi
RATE_SWITCH = date(2010, 5, 20)

_cache: dict[str, Curve | None] = {}
_cache_gen = -1
_lock = threading.Lock()


def _cached(key: str, build) -> Curve | None:  # type: ignore[no-untyped-def]
    global _cache_gen
    with _lock:
        if _cache_gen != db.generation():
            _cache.clear()
            _cache_gen = db.generation()
        if key in _cache:
            return _cache[key]
    value = build()
    with _lock:
        _cache[key] = value
    return value


def _points(sql: str, params: list | None = None) -> list[tuple[date, float]]:
    return [(r["d"], r["v"]) for r in db.rows(sql, params)]


def as_of() -> date | None:
    """Verinin son günü (günlük kur tablosuna göre)."""
    if not db.has("usdtry"):
        return None
    row = db.one("SELECT max(date)::DATE AS d FROM usdtry")
    return row["d"] if row else None


CPI_NOWCAST_MONTHS = 3  # açıklanmamış en çok bu kadar ay tahminle doldurulur


def nowcast(points: list[tuple[date, float]], until: date | None) -> list[tuple[date, float]]:
    """Henüz açıklanmamış aylar için TÜFE tahmini: son aylık artış hızı sürer.

    TÜFE bir ay gecikmeyle açıklanır. Tahmin olmazsa bugüne kadarki her reel getiri bir ay
    eksik enflasyonla hesaplanır (başlangıç günü kendi ayının, bitiş günü bir önceki ayın
    endeksini kullanır) ve reel getiri bir aylık enflasyon kadar yüksek görünür.
    """
    if until is None or len(points) < 2:
        return points
    (d0, v0), (d1, v1) = points[-2], points[-1]
    if v0 <= 0 or v1 <= 0 or add_months(d0, 1) != d1:
        return points
    step = v1 / v0
    out = list(points)
    for i in range(1, CPI_NOWCAST_MONTHS + 1):
        d = add_months(d1, i)
        if d > until:
            break
        out.append((d, v1 * step**i))
    return out


def cpi_published() -> date | None:
    """Resmî olarak açıklanmış son TÜFE ayı (ayın ilk günü)."""
    if not db.has("cpi"):
        return None
    row = db.one("SELECT max(date)::DATE AS d FROM cpi")
    return row["d"] if row else None


def cpi() -> Curve | None:
    """TÜFE eğrisi; son açıklanan aydan verinin son gününe kadarki aylar tahminle uzatılır."""

    def build() -> Curve | None:
        if not db.has("cpi"):
            return None
        pts = _points("SELECT date::DATE AS d, index_level AS v FROM cpi ORDER BY 1")
        c = Curve(nowcast(pts, as_of()))
        return c or None

    return _cached("_cpi", build)


def usd() -> Curve | None:
    def build() -> Curve | None:
        if not db.has("usdtry"):
            return None
        c = Curve(_points("SELECT date::DATE AS d, mid AS v FROM usdtry ORDER BY 1"))
        return c or None

    return _cached("_usd", build)


def _monthly(name: str) -> Curve | None:
    """asset_monthly: ay başı tarihiyle saklanan ay sonu değerleri."""
    if not db.has("asset_monthly"):
        return None
    limit = as_of() or date.today()
    pts = [
        (min(month_end(d), limit), v)
        for d, v in _points(
            "SELECT month::DATE AS d, value AS v FROM asset_monthly WHERE asset = ? ORDER BY 1",
            [name],
        )
    ]
    c = Curve(pts, interpolate=True)
    return c if len(c) >= 2 else None


def _policy_steps() -> list[tuple[date, float]]:
    """(tarih, yıllık % faiz) basamakları: 2010-05 öncesi gecelik borçlanma, sonrası politika."""
    if not db.has("policy_rates"):
        return []
    rows = db.rows(
        "SELECT date::DATE AS d, rate_type, borrowing, lending FROM policy_rates ORDER BY 1"
    )
    steps: dict[date, float] = {}
    for r in rows:
        if r["rate_type"] == "overnight" and r["d"] < RATE_SWITCH and r["borrowing"]:
            steps[r["d"]] = float(r["borrowing"])
        elif r["rate_type"] == "policy" and r["d"] >= RATE_SWITCH and r["lending"]:
            steps[r["d"]] = float(r["lending"])
    return sorted(steps.items())


def _compound(steps: list[tuple[date, float]], until: date) -> list[tuple[date, float]]:
    """Basamaklı yıllık faizi günlük bileşikle endekse çevirir (ilk gün = 1)."""
    out: list[tuple[date, float]] = []
    value = 1.0
    for i, (d, rate) in enumerate(steps):
        if d >= until:
            break
        out.append((d, value))
        nxt = min(steps[i + 1][0], until) if i + 1 < len(steps) else until
        value *= (1 + rate / 100 / 365) ** (nxt - d).days
    if out:
        out.append((until, value))
    return out


def _rate(name: str) -> Curve | None:
    tlref = _monthly(name)
    steps = _policy_steps()
    if not steps:
        return tlref
    until = tlref.first if tlref else (as_of() or date.today())
    proxy = _compound(steps, until)
    if not proxy:
        return tlref
    if not tlref:
        return Curve(proxy, interpolate=True)
    scale = tlref.values[0] / proxy[-1][1]
    pts = [(d, v * scale) for d, v in proxy[:-1]]
    pts += list(zip(tlref.dates, tlref.values, strict=True))
    return Curve(pts, interpolate=True)


def _daily(table: str) -> Curve | None:
    if not db.has(table):
        return None
    c = Curve(_points(f"SELECT date::DATE AS d, idx AS v FROM {table} ORDER BY 1"))
    return c if len(c) >= 2 else None


def class_curve(key: str) -> Curve | None:
    a = BY_KEY.get(key)
    if a is None:
        return None
    kind, name = a.source

    def build() -> Curve | None:
        if kind == "usd":
            return usd()
        if kind == "monthly":
            return _monthly(name)
        if kind == "rate":
            return _rate(name)
        if kind == "daily":
            return _daily(name)
        if kind == "daily_usd":
            base, fx = _daily(name), usd()
            if not base or not fx:
                return None
            c = base.scaled(fx)
            return c if len(c) >= 2 else None
        return None

    return _cached(key, build)


@dataclass
class Asset:
    key: str
    label: str
    phrase: str
    note: str
    curve: Curve
    href: str | None = None
    kind: str = "class"  # class | bist | abd


def _note(a: AssetDef) -> str:
    """Sepet, hisselerin düzeltilmiş fiyatından kurulur: temettü notu o veriye bağlıdır (ADR-045)."""
    return f"{a.note} {payouts.note()}" if a.key == "bist" else a.note


def stock(market: str, symbol: str) -> Asset | None:
    """Hisse eğrisi (TL). ABD hisseleri o günün kuruyla TL'ye çevrilir."""
    symbol = symbol.strip().upper()
    if not symbol or len(symbol) > 12:
        return None
    if market == "bist":
        if not db.has("bist_prices"):
            return None
        c = Curve(
            _points(
                "SELECT date::DATE AS d, adj_close AS v FROM bist_prices "
                "WHERE symbol = ? AND adj_close > 0 ORDER BY 1",
                [symbol],
            )
        )
        note = (
            "Bedelsiz ve bölünmeye göre düzeltilmiş fiyat; işlem maliyeti ve vergi yok. "
            + payouts.note()
        )
    else:
        fx = usd()
        if not db.has("us_prices") or not fx:
            return None
        c = Curve(
            _points(
                "SELECT date::DATE AS d, adj_close AS v FROM us_prices "
                "WHERE ticker = ? AND adj_close > 0 ORDER BY 1",
                [symbol],
            )
        ).scaled(fx)
        # Pipeline'ın temettü düzeltmeli sürümü us_screen'e dividend_yield sütununu da getirir
        if "dividend_yield" in db.columns("us_screen"):
            note = (
                "Bölünme ve nakit temettüye göre düzeltilmiş dolar fiyatının o günkü kurla "
                "TL karşılığı (temettüler yeniden yatırılmış sayılır); işlem maliyeti ve vergi yok."
            )
        else:
            note = (
                "Bölünmeye göre düzeltilmiş dolar fiyatının o günkü kurla TL karşılığı; "
                "temettüler, işlem maliyeti ve vergi yok."
            )
    if len(c) < 2:
        return None
    return Asset(
        f"{market}:{symbol}", symbol, f"{symbol} hissesine", note, c, f"/{market}/{symbol}", market
    )


def resolve(key: str) -> Asset | None:
    """'usd', 'altin', 'bist:THYAO', 'abd:AAPL' -> varlık ve eğrisi."""
    key = (key or "").strip()
    if ":" in key:
        market, _, symbol = key.partition(":")
        return stock(market, symbol) if market in ("bist", "abd") else None
    a = BY_KEY.get(key)
    c = class_curve(key) if a else None
    if not a or not c:
        return None
    return Asset(a.key, a.label, a.phrase, _note(a), c)


def find_symbol(text: str) -> Asset | None:
    """Serbest yazılan sembol: önce BIST, sonra ABD. 'abd:AAPL' biçimi piyasayı sabitler."""
    if ":" in text:
        return resolve(text.strip().lower().partition(":")[0] + ":" + text.partition(":")[2])
    return stock("bist", text) or stock("abd", text)


def alternatives(exclude: str = "") -> list[Asset]:
    out = []
    for a in CLASSES:
        if a.key == exclude:
            continue
        c = class_curve(a.key)
        if c:
            out.append(Asset(a.key, a.label, a.phrase, _note(a), c))
    return out


def calendar_grid(start: date, end: date, limit: int = 900) -> list[date]:
    """Başlangıç ve bitişi içeren, en çok ``limit`` günlük eşit aralıklı takvim ızgarası."""
    days = (end - start).days
    if days <= 0:
        return [end]
    step = max(1, -(-days // (limit - 1)))
    grid = [start + timedelta(days=i) for i in range(0, days, step)]
    grid.append(end)
    return grid
