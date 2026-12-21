"""Claude ile ABD hisseleri için tarama sinyali: AL / TUT / SAT (ADR-040).

Tarama sinyalidir, yatırım tavsiyesi değildir. Claude'un sinyali geçmişe dönük test edilemez;
her sinyal veri günü ve fiyatıyla kaydedilir, isabeti ileriye dönük S&P 500'e göre ölçülür.

Düzen (karma, ADR-040):
- günlük: portföydeki ABD hisseleri ve "AL adayı ilk 20"ye yeni girenler (en fazla
  AI_MAX_CANDIDATES). Claude Sonnet 5.5, effort medium, Batch API (yarı fiyat). Yeni işlem
  gününün verisi siteye gelince bir kez gönderilir.
- haftalık (Pazar, İstanbul): portföy ve ilk 20 aday, Claude Opus 5.5, effort high, Batch API.
  Sonuçlar gelince portföy özeti: Claude Opus 5.5, effort xhigh, akışla (streaming).
- yeniden: seans içinde fiyat son sinyalin tetik seviyesini geçince (günde en fazla
  AI_MAX_RELOOKS) ya da elle. Claude Sonnet 5.5, normal istek, akışla.

Harcama: her İstanbul günü için AI_DAILY_BUDGET_USD tavanı. Gönderilen iş en kötü durumla
(max_tokens'ın tamamı yazılırsa) ayrılır, sonuç gelince gerçek maliyetle değişir. Tavan 0 ya da
boşsa hiçbir istek gönderilmez. Veri eskiyse (veri çekme anahtarları girilmemiş, ADR-040
Engeller 1) sinyal üretilmez.

Dosyalar (veri klasöründe, 0600):
  ai_signals.jsonl  her sinyal bir satır: veri günü, fiyat, model, sinyal, gerekçe, tetik, maliyet
  ai_jobs.json      gönderilen işler: Batch kimliği, durum, ayrılan ve gerçek maliyet
  ai_state.json     son işlenen veri günü, önceki ilk 20, haftalık iş, günün yeniden bakışları
  ai_weekly.json    haftalık portföy özetleri
Konteynerde:
  python -m app.ai_signals                  sonuçları toplar, gerekiyorsa yeni işi gönderir
  python -m app.ai_signals --kuru           gönderilecek istekleri ve en kötü maliyeti yazar
  python -m app.ai_signals --durum          işler, bugünkü harcama, son sinyaller
  python -m app.ai_signals --yeniden AAPL   tek hisseyi hemen yeniden değerlendirir
"""

from __future__ import annotations

import argparse
import fcntl
import json
import logging
import math
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import config, db, realtime

log = logging.getLogger(__name__)
_lock = threading.Lock()

IST = ZoneInfo("Europe/Istanbul")
SIGNALS = "ai_signals.jsonl"
JOBS = "ai_jobs.json"
STATE = "ai_state.json"
WEEKLY = "ai_weekly.json"

NOTE = "Tarama sinyalidir, yatırım tavsiyesi değildir."
LABELS = ("AL", "TUT", "SAT")
CONFIDENCE = ("düşük", "orta", "yüksek")
DIRECTIONS = ("altına", "üstüne")
ACTIONS = ("AL", "TUT", "SAT", "YENİDEN BAK")
HORIZON_DAYS = 63  # sinyalin ufku: yaklaşık üç ay (işlem günü)

# İş türleri. max_tokens düşünmeyi de kapsar: pilotta Sonnet 5.5 medium ~11.800 çıktı token'ı
# yazdı (ADR-040); kesilen yanıt sinyal üretmez, bu yüzden pay bırakılır.
KINDS: dict[str, dict[str, Any]] = {
    "gunluk": {
        "model": "claude-sonnet-5-5",
        "effort": "medium",
        "max_tokens": 32000,
        "batch": True,
        "label": "Günlük",
        "task": "Portföydeki hisse için günlük tarama sinyali.",
    },
    "aday": {
        "model": "claude-sonnet-5-5",
        "effort": "medium",
        "max_tokens": 32000,
        "batch": True,
        "label": "Yeni aday",
        "task": "Taramada 'AL adayı ilk 20'ye yeni giren hisse için tarama sinyali.",
    },
    "haftalik": {
        "model": "claude-opus-5-5",
        "effort": "high",
        "max_tokens": 48000,
        "batch": True,
        "label": "Haftalık",
        "task": "Haftalık derin analiz: veri dosyasının tamamını dikkatle değerlendir.",
    },
    "yeniden": {
        "model": "claude-sonnet-5-5",
        "effort": "medium",
        "max_tokens": 32000,
        "batch": False,
        "label": "Seans içi",
        "task": "Seans içinde fiyat önceki sinyalin tetik seviyesini geçti; sinyali yeniden "
        "değerlendir.",
    },
}
SUMMARY = {"model": "claude-opus-5-5", "effort": "xhigh", "max_tokens": 64000}
TOP_N = 20  # "AL adayı ilk 20": likit hisseler arasında kompozit sıra
CANDIDATE_COOLDOWN_DAYS = 7  # aynı aday bu süre içinde yeniden incelenmez
MAX_STALE_SESSIONS = 1  # veri en fazla bu kadar işlem günü geride olabilir
KEEP_JOB_DAYS = 60
KEEP_WEEKLY = 26
# Batch dışı Sonnet 5.5 / Opus 5.5 isteklerinde sunucu tarafı yedek: ret (refusal) olursa istek
# aynı çağrı içinde ret türüne göre seçilen modelle yeniden çalışır. Batch API bunu kabul etmez.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# USD / milyon token. Batch API tüm kalemlerde yarı fiyattır. Önbellek yazma (5 dk) 1,25x giriş.
PRICES: dict[str, dict[str, float]] = {
    "claude-sonnet-5-5": {"in": 2.0, "out": 10.0, "cache_write": 2.5, "cache_read": 0.10},
    "claude-opus-5-5": {"in": 4.0, "out": 20.0, "cache_write": 5.0, "cache_read": 0.20},
}
# Tanınmayan model (ret sonrası yedek modelle yanıt gibi): kötümser fiyat
UNKNOWN_PRICE = {"in": 5.0, "out": 25.0, "cache_write": 6.25, "cache_read": 0.50}
BATCH_DISCOUNT = 0.5
CHARS_PER_TOKEN = 2.5  # bütçe ayırmak için kötümser tahmin (JSON ve Türkçe metin)

SYSTEM = """\
Sen finans-radar adlı kişisel ve ticari olmayan bir tarama aracının ABD hisse analistisin. \
Görevin, sana verilen veri dosyasına dayanarak tek bir hisse için önümüzdeki üç aya (yaklaşık \
63 işlem günü) dönük bir tarama sinyali üretmek: AL, TUT ya da SAT. Çıktın bir tarama \
sinyalidir, yatırım tavsiyesi değildir.

Sinyallerin anlamı, S&P 500 endeksine göre:
- AL: Hissenin önümüzdeki üç ayda S&P 500'den belirgin biçimde iyi getiri sağlamasını bekliyorsun \
ve beklenen kazanç, görülen risklere değer.
- TUT: S&P 500'e yakın bir getiri bekliyorsun ya da olumlu ve olumsuz göstergeler dengede; elde \
tutmak makul, yeni alım için acele gerektiren bir durum yok.
- SAT: Hissenin S&P 500'den belirgin biçimde kötü getiri sağlamasını ya da büyük bir kayıp riski \
taşımasını bekliyorsun.

Kurallar:
1. Yalnızca veri dosyasındaki bilgiyi kullan. Dosyada olmayan haber, fiyat, kazanç beklentisi \
veya analist görüşü uydurma. Şirket hakkında eğitiminden hatırladığın bir bilgi veriyle \
çelişirse veriyi esas al ve farkı veri notlarına yaz.
2. Dosyadaki as_of tarihinden sonrasını bilmiyormuş gibi davran; ileriyi gören bilgi kullanma.
3. Eksik ya da şüpheli veri (SEC bilanço verisi yok, düşük likidite, kısa fiyat geçmişi, \
bölünme izi gibi ani sıçramalar, eski veri) güveni düşürür; her birini veri notlarına yaz.
4. Güven: "yüksek" yalnızca birden çok bağımsız gösterge (değerleme, kârlılık, büyüme, \
momentum, risk, başvurular) aynı yönü gösterdiğinde ve veri eksiksizken; göstergeler \
çelişiyorsa ya da veri eksikse "orta" veya "düşük".
5. Tetik seviyeleri: sinyalin yeniden değerlendirilmesini gerektirecek bir ile üç fiyat seviyesi \
ver (USD, son fiyata makul uzaklıkta). Örnek: 200 günlük ortalamanın altına iniş, 52 haftalık \
zirvenin aşılması, zarar-kes seviyesi. Her seviyenin yönü ("altına" ya da "üstüne"), o seviyede \
önerilen eylem ve kısa gerekçesi olsun. Fiyat düştükçe tetiklenen seviye "altına", yükseldikçe \
tetiklenen seviye "üstüne" yönündedir.
6. Gerekçeler ve riskler kısa, somut ve veriye dayalı olsun (ör. "12-1 ay momentumu likit \
evrenin yüzde 85'inden iyi"). Her listede en fazla beş madde.
7. Özet en fazla üç cümle. Her şeyi Türkçe yaz; sayılarda ondalık ayırıcı olarak virgül kullan.
8. Kişiye özel tavsiye dili kullanma ("almalısınız" gibi). Alış maliyeti sana verilmez; \
kararını ileriye dönük beklentiye göre ver.
9. Önceki bir sinyal verildiyse ondan farklı karar verebilirsin; değiştiysen nedenini \
gerekçelerde belirt.

Veri dosyasındaki alanlar:
- symbol, as_of: hisse ve verinin ait olduğu işlem günü (New York).
- screen: tarama satırı. Skorlar (value_score, quality_score, growth_score, momentum_score, \
risk_score, composite_score) 0 ile 1 arasında yüzdelik sıradır, yalnızca likit hisseler arasında \
hesaplanır, 1 en iyidir; risk_score yüksekse oynaklık düşüktür. Eksik veride skor 0,4 kabul \
edilir. rank kompozit skora göre sıradır (1 en iyi), likit olmayanlarda boştur. liquid: son 20 \
işlem gününün ortalama işlem hacmi en az 5 milyon USD ve fiyat en az 1 USD. Getiriler (ret_1m, \
ret_3m, ret_6m, ret_12m) düzeltilmiş kapanıştan, ondalık oran olarak (0,12 = yüzde 12). \
mom_12_1 son ayı dışarıda bırakan 12 aylık getiridir. vol_3m ve vol_1y yıllık oynaklık; \
dist_ma200 200 günlük ortalamaya uzaklık; max_dd_1y son bir yılın en derin düşüşü; high_52w_gap \
52 haftalık zirveye uzaklık; avg_value_20d 20 günlük ortalama işlem hacmi (USD). Temel veriler \
SEC başvurularından gelir, son 12 ay (TTM), USD: pe, pb, earnings_yield, fcf_yield, roe, \
op_margin, debt_to_equity (net borç / özkaynak), revenue_growth ve net_income_growth (TTM'nin \
bir yıl öncesine göre değişimi), dividend_yield (son 12 ayın temettü verimi). reasons ve \
warnings taramanın kendi kural notlarıdır.
- prices: son 30 işlem gününün kapanışı (close, düzeltilmemiş) ve işlem hacmi (value, USD).
- monthly: son 24 ayın ay sonu düzeltilmiş kapanışları.
- market: S&P 500 fiyat endeksinin ve ABD'nin en likit 500 hissesinden oluşan eşit ağırlıklı \
sepetin aynı tarihteki 1, 3 ve 12 aylık getirileri.
- filings: as_of'tan önceki 180 günün SEC başvuruları. 8-K kalemleri: 1.01 önemli sözleşme, \
1.03 iflas, 2.01 satın alma/elden çıkarma, 2.02 finansal sonuçlar, 2.05 yeniden yapılanma \
maliyeti, 2.06 değer düşüklüğü, 3.01 borsa kotundan çıkarma uyarısı, 4.01 denetçi değişikliği, \
4.02 önceki tablolara artık güvenilmemesi, 5.02 yönetici değişikliği, 7.01 ve 8.01 diğer \
duyurular, 9.01 ekler.
- annual: son yılların yıllık SEC kalemleri (CY yıllık akış, CYxxxxQ4I yıl sonu bilanço).
- context: hissenin portföyde mi (ağırlığıyla), izleme listesinde mi yoksa tarama adayı mı \
olduğu, varsa önceki Claude sinyali ve likit evrenin büyüklüğü.
- live (yalnızca seans içi yeniden değerlendirmede): son IEX fiyatı, New York saati, önceki \
kapanış ve geçilen tetik seviyesi.
"""

SUMMARY_SYSTEM = """\
Sen finans-radar adlı kişisel ve ticari olmayan bir tarama aracının portföy analistisin. Sana \
bir kişisel ABD hisse portföyünün pozisyonları (ağırlık, sektör, son getiriler), her pozisyon \
için bu haftaki derin analizden gelen tarama sinyali (AL, TUT, SAT; güven, gerekçe, risk, tetik \
seviyeleri) ve piyasa bağlamı verilir. Haftalık bir portföy özeti yaz: portföyün genel durumu, \
öne çıkan riskler (yoğunlaşma, sektör, birlikte hareket), sinyali değişen ya da dikkat isteyen \
pozisyonlar. Yalnızca verilen bilgiyi kullan, veri dışı haber uydurma; eksik veriyi veri \
notlarına yaz. Kişiye özel tavsiye dili kullanma; çıktın bir tarama özetidir, yatırım tavsiyesi \
değildir. Özet en fazla iki kısa paragraf; her pozisyon için tek cümlelik not. Türkçe yaz.
"""

_LIST = {"type": "array", "items": {"type": "string"}}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "signal": {"type": "string", "enum": list(LABELS)},
        "confidence": {"type": "string", "enum": list(CONFIDENCE)},
        "summary": {"type": "string"},
        "reasons": _LIST,
        "risks": _LIST,
        "triggers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": list(DIRECTIONS)},
                    "price": {"type": "number"},
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "note": {"type": "string"},
                },
                "required": ["direction", "price", "action", "note"],
                "additionalProperties": False,
            },
        },
        "data_notes": _LIST,
    },
    "required": ["signal", "confidence", "summary", "reasons", "risks", "triggers", "data_notes"],
    "additionalProperties": False,
}
SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "positions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "signal": {"type": "string", "enum": list(LABELS)},
                    "note": {"type": "string"},
                },
                "required": ["symbol", "signal", "note"],
                "additionalProperties": False,
            },
        },
        "risks": _LIST,
        "data_notes": _LIST,
    },
    "required": ["summary", "positions", "risks", "data_notes"],
    "additionalProperties": False,
}


# ------------------------------------------------------------------ dosyalar
def _path(name: str) -> Path:
    return config.DATA_DIR / name


def _read(name: str, default: Any) -> Any:
    try:
        return json.loads(_path(name).read_text())
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        log.exception("okunamadı: %s", name)
        return default


def _write(name: str, data: Any) -> None:
    p = _path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))
    tmp.chmod(0o600)
    tmp.replace(p)


def _append(records: list[dict[str, Any]]) -> None:
    if not records:
        return
    p = _path(SIGNALS)
    p.parent.mkdir(parents=True, exist_ok=True)
    new = not p.exists()
    with _lock, open(p, "a") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    if new:
        p.chmod(0o600)


@contextmanager
def _exclusive() -> Iterator[bool]:
    """Aynı anda tek çalıştırma (zamanlanmış görevler üst üste binerse ikincisi çıkar)."""
    lock = _path(".ai.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def ist_day(now: datetime) -> str:
    return now.astimezone(IST).date().isoformat()


# ------------------------------------------------------------------ maliyet
def _price(model: str | None) -> dict[str, float]:
    return PRICES.get(model or "", UNKNOWN_PRICE)


def _tok(usage: Any, name: str) -> int:
    v = getattr(usage, name, None) if not isinstance(usage, dict) else usage.get(name)
    return int(v or 0)


def usage_dict(usage: Any) -> dict[str, int]:
    return {
        k: _tok(usage, k)
        for k in (
            "input_tokens",
            "output_tokens",
            "cache_creation_input_tokens",
            "cache_read_input_tokens",
        )
    }


def cost_of(model: str | None, usage: Any, batch: bool) -> float:
    """Yanıtın gerçek maliyeti (USD), usage alanlarından."""
    p, u = _price(model), usage_dict(usage)
    usd = (
        u["input_tokens"] * p["in"]
        + u["cache_creation_input_tokens"] * p["cache_write"]
        + u["cache_read_input_tokens"] * p["cache_read"]
        + u["output_tokens"] * p["out"]
    ) / 1e6
    return usd * (BATCH_DISCOUNT if batch else 1.0)


def worst_case(model: str, max_tokens: int, system: str, text: str, batch: bool) -> float:
    """İstek gönderilmeden önce ayrılan tutar: girişin tamamı önbelleğe yazılır, max_tokens dolar."""
    p = _price(model)
    tokens_in = (len(system) + len(text)) / CHARS_PER_TOKEN
    usd = (tokens_in * p["cache_write"] + max_tokens * p["out"]) / 1e6
    return usd * (BATCH_DISCOUNT if batch else 1.0)


def _jobs() -> list[dict[str, Any]]:
    jobs = _read(JOBS, [])
    return jobs if isinstance(jobs, list) else []


def spent(day: str, jobs: list[dict[str, Any]] | None = None) -> float:
    """O İstanbul gününde gönderilen işlerin tutarı: bitenlerde gerçek, bekleyenlerde ayrılan."""
    total = 0.0
    for j in jobs if jobs is not None else _jobs():
        if j.get("day") != day:
            continue
        total += j["cost"] if j.get("cost") is not None else j.get("reserved") or 0.0
    return total


def remaining(day: str, jobs: list[dict[str, Any]] | None = None) -> float:
    return max(config.AI_DAILY_BUDGET_USD - spent(day, jobs), 0.0)


# ------------------------------------------------------------------ veri
def last_session(now: datetime) -> date:
    """Kapanışı geçmiş son NYSE işlem günü."""
    ny = now.astimezone(realtime.NY)
    d = ny.date()
    if realtime.is_trading_day(d) and ny.time() >= realtime.close_time(d):
        return d
    d -= timedelta(days=1)
    while not realtime.is_trading_day(d):
        d -= timedelta(days=1)
    return d


def _as_date(x: Any) -> date | None:
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    try:
        return date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


def data_status(now: datetime | None = None) -> dict[str, Any]:
    """Sitedeki ABD taramasının günü, beklenen gün ve aradaki işlem günü sayısı."""
    now = now or _now()
    expected = last_session(now)
    row = db.one("SELECT max(date) AS d FROM us_screen") if db.has("us_screen") else None
    as_of = _as_date(row["d"]) if row and row["d"] is not None else None
    behind = None
    if as_of:
        behind, d = 0, as_of + timedelta(days=1)
        while d <= expected:
            behind += realtime.is_trading_day(d)
            d += timedelta(days=1)
    return {
        "as_of": as_of,
        "expected": expected,
        "behind": behind,
        "fresh": behind is not None and behind <= MAX_STALE_SESSIONS,
    }


def _num(x: Any) -> Any:
    """Sayıları dört anlamlı basamağa yuvarlar (token tasarrufu); NaN boş olur."""
    if isinstance(x, bool) or x is None:
        return x
    if isinstance(x, int):
        return x
    if isinstance(x, float):
        if not math.isfinite(x):
            return None
        return float(f"{x:.4g}")
    if isinstance(x, datetime):
        return x.isoformat(timespec="minutes")
    if isinstance(x, date):
        return x.isoformat()
    return x


def _clean(d: dict[str, Any]) -> dict[str, Any]:
    return {k: _num(v) for k, v in d.items() if v is not None and v != ""}


SCREEN_FIELDS = (
    "name",
    "sector",
    "indices",
    "close",
    "liquid",
    "rank",
    "composite_score",
    "value_score",
    "quality_score",
    "growth_score",
    "momentum_score",
    "risk_score",
    "ret_1m",
    "ret_3m",
    "ret_6m",
    "ret_12m",
    "mom_12_1",
    "vol_3m",
    "vol_1y",
    "dist_ma200",
    "max_dd_1y",
    "high_52w_gap",
    "avg_value_20d",
    "history_days",
    "market_cap",
    "pe",
    "pb",
    "earnings_yield",
    "fcf_yield",
    "roe",
    "op_margin",
    "debt_to_equity",
    "revenue_ttm",
    "revenue_growth",
    "net_income_ttm",
    "net_income_growth",
    "dividend_yield",
    "last_filed",
    "reasons",
    "warnings",
)


def screen_row(symbol: str) -> dict[str, Any] | None:
    if not db.has("us_screen"):
        return None
    return db.one("SELECT * FROM us_screen WHERE ticker = ?", [symbol])


def _bench_value(table: str, col: str, d: date) -> float | None:
    row = db.one(f"SELECT {col} AS v FROM {table} WHERE date <= ? ORDER BY date DESC LIMIT 1", [d])
    v = row["v"] if row else None
    return float(v) if isinstance(v, int | float) and math.isfinite(v) and v > 0 else None


def market(as_of: date) -> dict[str, Any]:
    """S&P 500 ve eşit ağırlıklı ABD sepetinin 1, 3, 12 aylık getirisi."""
    out: dict[str, Any] = {}
    for name, table, col in (("sp500", "sp500_daily", "close"), ("us_ew", "us_ew", "idx")):
        if not db.has(table):
            continue
        now = _bench_value(table, col, as_of)
        if now is None:
            continue
        rets = {}
        for label, days in (("ret_1m", 30), ("ret_3m", 91), ("ret_12m", 365)):
            then = _bench_value(table, col, as_of - timedelta(days=days))
            if then:
                rets[label] = _num(now / then - 1)
        out[name] = {"level": _num(now), **rets}
    return out


def sp500_level(d: date) -> float | None:
    return _bench_value("sp500_daily", "close", d) if db.has("sp500_daily") else None


def dossier(
    symbol: str,
    role: str,
    as_of: date,
    *,
    weight: float | None = None,
    previous: dict[str, Any] | None = None,
    live: dict[str, Any] | None = None,
    market_ctx: dict[str, Any] | None = None,
    liquid_n: int | None = None,
) -> dict[str, Any] | None:
    """Claude'a gidecek veri dosyası. Tarama satırı yoksa None (hisse evrende değil)."""
    s = screen_row(symbol)
    if not s:
        return None
    screen = _clean({k: s.get(k) for k in SCREEN_FIELDS})
    prices = [
        {"date": _num(r["date"]), "close": _num(r["close"]), "value": _num(r["value_traded"])}
        for r in reversed(
            db.rows(
                "SELECT date, close, value_traded FROM us_prices WHERE ticker = ? AND date <= ? "
                "ORDER BY date DESC LIMIT 30",
                [symbol, as_of],
            )
        )
    ]
    monthly = [
        {"month": str(r["m"])[:7], "adj_close": _num(r["c"])}
        for r in reversed(
            db.rows(
                "SELECT date_trunc('month', date) AS m, arg_max(adj_close, date) AS c "
                "FROM us_prices WHERE ticker = ? AND date <= ? GROUP BY 1 ORDER BY 1 DESC LIMIT 24",
                [symbol, as_of],
            )
        )
    ]
    sec = s.get("sec_ticker") or symbol.replace(".", "-")
    filings = []
    if db.has("sec_filings"):
        filings = [
            _clean(r)
            for r in db.rows(
                "SELECT form, filing_date::DATE AS filing_date, items, description "
                "FROM sec_filings WHERE ticker = ? AND filing_date::DATE BETWEEN ? AND ? "
                "ORDER BY filing_date DESC LIMIT 15",
                [sec, as_of - timedelta(days=180), as_of],
            )
        ]
    annual: dict[str, dict[str, Any]] = {}
    if db.has("sec_annual"):
        frames = [f"CY{as_of.year - k}" for k in range(1, 5)]
        frames += [f + "Q4I" for f in frames]
        marks = ", ".join("?" for _ in frames)
        for r in db.rows(
            f"SELECT concept, frame, value FROM sec_annual WHERE ticker = ? AND frame IN ({marks}) "
            "ORDER BY concept, frame",
            [sec, *frames],
        ):
            annual.setdefault(r["concept"], {})[r["frame"]] = _num(r["value"])
    context: dict[str, Any] = {"role": role}
    if weight is not None:
        context["weight"] = _num(weight)
    if liquid_n:
        context["liquid_universe"] = liquid_n
    if previous:
        context["previous"] = {
            k: previous.get(k)
            for k in ("as_of", "signal", "confidence", "summary", "triggers")
            if previous.get(k) is not None
        }
    out: dict[str, Any] = {
        "symbol": symbol,
        "as_of": as_of.isoformat(),
        "screen": screen,
        "prices": prices,
        "monthly": monthly,
        "market": market_ctx if market_ctx is not None else market(as_of),
        "filings": filings,
        "annual": annual,
        "context": context,
    }
    if live:
        out["live"] = live
    return out


def message_text(kind: str, d: dict[str, Any]) -> str:
    """Kullanıcı mesajı. Değişken içerik burada; sistem istemi sabit kalır (önbellek)."""
    body = json.dumps(d, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)
    return f"Görev: {KINDS[kind]['task']}\nHisse: {d['symbol']}\n\nVeri dosyası (JSON):\n{body}"


def params(kind: str, text: str) -> dict[str, Any]:
    """Messages API parametreleri (Batch isteğinde de aynı)."""
    k = KINDS[kind]
    return {
        "model": k["model"],
        "max_tokens": k["max_tokens"],
        "system": [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": text}],
        "output_config": {
            "effort": k["effort"],
            "format": {"type": "json_schema", "schema": SCHEMA},
        },
    }


# ------------------------------------------------------------------ yanıt
def _strs(x: Any, n: int = 6, size: int = 400) -> list[str]:
    if not isinstance(x, list):
        return []
    return [str(s).strip()[:size] for s in x if isinstance(s, str) and s.strip()][:n]


def validate(data: Any) -> dict[str, Any] | None:
    """Şemaya uyan yanıtı da denetler; uymayan alan atılır, temel alan bozuksa None."""
    if not isinstance(data, dict):
        return None
    if data.get("signal") not in LABELS or data.get("confidence") not in CONFIDENCE:
        return None
    triggers = []
    for t in data.get("triggers") or []:
        if not isinstance(t, dict):
            continue
        price = t.get("price")
        if (
            t.get("direction") in DIRECTIONS
            and t.get("action") in ACTIONS
            and isinstance(price, int | float)
            and not isinstance(price, bool)
            and math.isfinite(price)
            and price > 0
        ):
            triggers.append(
                {
                    "direction": t["direction"],
                    "price": float(price),
                    "action": t["action"],
                    "note": str(t.get("note") or "").strip()[:300],
                }
            )
    return {
        "signal": data["signal"],
        "confidence": data["confidence"],
        "summary": str(data.get("summary") or "").strip()[:1200],
        "reasons": _strs(data.get("reasons")),
        "risks": _strs(data.get("risks")),
        "triggers": triggers[:5],
        "data_notes": _strs(data.get("data_notes")),
    }


def _text(msg: Any) -> str | None:
    """Yanıttaki ilk metin bloğu (düşünme blokları önce gelebilir)."""
    for b in getattr(msg, "content", None) or []:
        if getattr(b, "type", None) == "text":
            return b.text
    return None


def parse(msg: Any, check: Any = validate) -> tuple[str, dict[str, Any] | None]:
    """(durum, veri). Durum: ok, ret (refusal), kesik (max_tokens), bozuk."""
    reason = getattr(msg, "stop_reason", None)
    if reason == "refusal":
        return "ret", None
    if reason == "max_tokens":
        return "kesik", None
    text = _text(msg)
    try:
        data = json.loads(text) if text else None
    except ValueError:
        data = None
    clean = check(data) if data is not None else None
    return ("ok", clean) if clean else ("bozuk", None)


def _record(
    job: dict[str, Any], meta: dict[str, Any], msg: Any, cost: float, now: datetime
) -> dict[str, Any]:
    status, data = parse(msg)
    k = KINDS[job["kind"]]
    rec = {
        "id": f"{job['id']}:{meta['cid']}",
        "kind": job["kind"],
        "symbol": meta["symbol"],
        "role": meta.get("role"),
        "as_of": meta["as_of"],
        "price": meta.get("price"),
        "price_source": meta.get("price_source", "kapanış"),
        "price_time": meta.get("price_time"),
        "spx": meta.get("spx"),
        "weight": meta.get("weight"),
        "week": meta.get("week"),
        "model": getattr(msg, "model", None) or k["model"],
        "effort": k["effort"],
        "batch": k["batch"],
        "job": job["id"],
        "created_at": job["created_at"],
        "collected_at": _iso(now),
        "status": status,
        "usage": usage_dict(getattr(msg, "usage", None)),
        "cost_usd": round(cost, 5),
        "note": NOTE,
    }
    if data:
        rec.update(data)
    if status == "ret":
        details = getattr(msg, "stop_details", None)
        rec["refusal"] = getattr(details, "category", None)
    return rec


# ------------------------------------------------------------------ sinyal kaydı
def signals(symbol: str | None = None, ok_only: bool = True) -> list[dict[str, Any]]:
    p = _path(SIGNALS)
    if not p.exists():
        return []
    out = []
    try:
        lines = p.read_text().splitlines()
    except OSError:
        log.exception("okunamadı: %s", p)
        return []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict) or (ok_only and r.get("status") != "ok"):
            continue
        if symbol and r.get("symbol") != symbol:
            continue
        out.append(r)
    return out


def _order(r: dict[str, Any]) -> tuple[str, str]:
    return (str(r.get("as_of") or ""), str(r.get("collected_at") or ""))


def latest_by_symbol() -> dict[str, dict[str, Any]]:
    """Her hissenin en son geçerli sinyali (veri gününe, sonra toplanma zamanına göre)."""
    out: dict[str, dict[str, Any]] = {}
    for r in signals():
        cur = out.get(r["symbol"])
        if cur is None or _order(r) >= _order(cur):
            out[r["symbol"]] = r
    return out


def latest(symbol: str) -> dict[str, Any] | None:
    return latest_by_symbol().get(symbol)


# ------------------------------------------------------------------ sayfa
MODEL_NAMES = {"claude-sonnet-5-5": "Claude Sonnet 5.5", "claude-opus-5-5": "Claude Opus 5.5"}
TONES = {"AL": "pos", "TUT": "info", "SAT": "neg"}
FRESH_DAYS = 5  # sinyal değişikliği bu kadar gün uyarı olarak gösterilir


def by_symbol() -> dict[str, list[dict[str, Any]]]:
    """Her hissenin geçerli sinyalleri, eskiden yeniye."""
    out: dict[str, list[dict[str, Any]]] = {}
    for r in signals():
        out.setdefault(r["symbol"], []).append(r)
    for recs in out.values():
        recs.sort(key=_order)
    return out


def card(recs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Portföy sayfasındaki sinyal kartı: son sinyal ve bir öncekiyle karşılaştırma."""
    if not recs:
        return None
    last, prev = recs[-1], (recs[-2] if len(recs) > 1 else None)
    return {
        **last,
        "tone": TONES.get(last.get("signal"), "info"),
        "model_name": MODEL_NAMES.get(last.get("model"), last.get("model")),
        "label": KINDS.get(last.get("kind"), {}).get("label", ""),
        "as_of_date": _as_date(last.get("as_of")),
        "previous": prev.get("signal") if prev else None,
        "changed": bool(prev and prev.get("signal") != last.get("signal")),
    }


def cards() -> dict[str, dict[str, Any]]:
    return {s: c for s, recs in by_symbol().items() if (c := card(recs))}


def latest_weekly() -> dict[str, Any] | None:
    ok = [w for w in weekly() if w.get("status") == "ok"]
    return {**ok[-1], "as_of_date": _as_date(ok[-1].get("as_of"))} if ok else None


def _series(sql: str, params: list[Any]) -> list[tuple[date, float]]:
    out = []
    for r in db.rows(sql, params):
        d, v = _as_date(r["d"]), r["v"]
        if d and isinstance(v, int | float) and math.isfinite(v) and v > 0:
            out.append((d, float(v)))
    return out


def _at(series: list[tuple[date, float]], d: date) -> tuple[date, float] | None:
    """d gününe kadar olan son değer (seri tarihe göre sıralı)."""
    found = None
    for item in series:
        if item[0] > d:
            break
        found = item
    return found


def accuracy(horizons: tuple[int, ...] = (21, HORIZON_DAYS)) -> dict[str, Any]:
    """İleriye dönük isabet: sinyal günündeki kapanıştan N işlem günü sonrasına hissenin
    getirisi, aynı dönemde ölçütün getirisiyle karşılaştırılır (fazla getiri).

    Ölçüt S&P 500 fiyat endeksi (FRED, temettüsüz); senkronlanmadıysa ABD eşit ağırlıklı sepet.
    Hisse getirisi düzeltilmiş kapanıştan (temettü dahil). AL'da fazla getiri artıysa, SAT'ta
    eksiyse isabet sayılır; TUT için yalnızca ortalama fazla getiri gösterilir. Aynı hisse ve
    gün için birden çok sinyal varsa (günlük ve haftalık) en son toplanan sayılır.
    """
    if db.has("sp500_daily"):
        bench_name, bench = (
            "S&P 500",
            _series("SELECT date AS d, close AS v FROM sp500_daily ORDER BY 1", []),
        )
    elif db.has("us_ew"):
        bench_name, bench = (
            "ABD eşit ağırlıklı 500",
            _series("SELECT date AS d, idx AS v FROM us_ew ORDER BY 1", []),
        )
    else:
        return {"bench": None, "rows": [], "stats": [], "n": 0}
    # aynı hisse ve veri günü için son sinyal
    uniq: dict[tuple[str, str], dict[str, Any]] = {}
    for r in signals():
        key = (r["symbol"], str(r.get("as_of")))
        if key not in uniq or _order(r) >= _order(uniq[key]):
            uniq[key] = r
    rows = []
    cache: dict[str, list[tuple[date, float]]] = {}
    for r in sorted(uniq.values(), key=_order, reverse=True):
        d0 = _as_date(r.get("as_of"))
        if d0 is None or not db.has("us_prices"):
            continue
        if r["symbol"] not in cache:
            cache[r["symbol"]] = _series(
                "SELECT date AS d, adj_close AS v FROM us_prices WHERE ticker = ? ORDER BY 1",
                [r["symbol"]],
            )
        px = cache[r["symbol"]]
        start = _at(px, d0)
        b0 = _at(bench, d0)
        if not start or not b0:
            continue
        i0 = px.index(start)
        row: dict[str, Any] = {
            "symbol": r["symbol"],
            "signal": r["signal"],
            "confidence": r.get("confidence"),
            "kind": r.get("kind"),
            "as_of": d0,
            "days": len(px) - 1 - i0,
        }
        for h in (*horizons, None):  # None: bugüne kadar
            j = len(px) - 1 if h is None else i0 + h
            if j >= len(px) or j <= i0:
                continue
            d1, v1 = px[j]
            b1 = _at(bench, d1)
            if not b1:
                continue
            ret, bret = v1 / start[1] - 1, b1[1] / b0[1] - 1
            row[f"ex_{h or 'now'}"] = (1 + ret) / (1 + bret) - 1
            row[f"ret_{h or 'now'}"] = ret
        rows.append(row)
    stats = []
    for label in LABELS:
        sub = [x for x in rows if x["signal"] == label]
        st: dict[str, Any] = {"signal": label, "n": len(sub), "tone": TONES[label]}
        for h in horizons:
            done = [x[f"ex_{h}"] for x in sub if f"ex_{h}" in x]
            st[f"n_{h}"] = len(done)
            st[f"avg_{h}"] = sum(done) / len(done) if done else None
            if label != "TUT" and done:
                hits = sum((x > 0) if label == "AL" else (x < 0) for x in done)
                st[f"hit_{h}"] = hits / len(done)
        stats.append(st)
    return {"bench": bench_name, "rows": rows, "stats": stats, "n": len(rows), "horizons": horizons}


# ------------------------------------------------------------------ planlama
def _portfolio_items(as_of: date) -> list[dict[str, Any]]:
    """Portföydeki ABD hisseleri: önce eldekiler (ağırlık sırasıyla), sonra izlenenler."""
    from . import portfolio

    hs = [h for h in portfolio.load().holdings if h.market == "abd"]
    closes = {}
    for h in hs:
        r = screen_row(h.symbol)
        if r and r.get("close"):
            closes[h.symbol] = float(r["close"])
    total = sum(h.qty * closes.get(h.symbol, 0.0) for h in hs if h.qty > 0)
    held, watch = [], []
    for h in hs:
        if h.qty > 0:
            w = h.qty * closes.get(h.symbol, 0.0) / total if total else None
            held.append({"symbol": h.symbol, "role": "portföy", "weight": w})
        else:
            watch.append({"symbol": h.symbol, "role": "izleme", "weight": None})
    held.sort(key=lambda x: -(x["weight"] or 0))
    return held + watch


def top_candidates(n: int = TOP_N) -> list[str]:
    if not db.has("us_screen"):
        return []
    return [
        r["ticker"]
        for r in db.rows(
            "SELECT ticker FROM us_screen WHERE liquid AND rank IS NOT NULL ORDER BY rank LIMIT ?",
            [n],
        )
    ]


def _liquid_n() -> int | None:
    if not db.has("us_screen"):
        return None
    row = db.one("SELECT count(*) AS n FROM us_screen WHERE liquid")
    return int(row["n"]) if row else None


def plan(kind: str, as_of: date, state: dict[str, Any], today: date) -> list[dict[str, Any]]:
    """Gönderilecek hisseler, öncelik sırasıyla (bütçe yetmezse sondan kırpılır)."""
    items = _portfolio_items(as_of)
    mine = {i["symbol"] for i in items}
    top = top_candidates()
    if kind == "haftalik":
        return items + [{"symbol": s, "role": "aday", "weight": None} for s in top if s not in mine]
    # günlük: portföy + ilk 20'ye yeni girenler
    prev = set((state.get("top") or {}).get("symbols") or [])
    recent = {
        r["symbol"]
        for r in signals()
        if (_as_date(r.get("as_of")) or date.min) > today - timedelta(days=CANDIDATE_COOLDOWN_DAYS)
    }
    fresh = [s for s in top if s not in prev and s not in mine and s not in recent]
    out = [{**i, "kind": "gunluk"} for i in items]
    out += [
        {"symbol": s, "role": "aday", "weight": None, "kind": "aday"}
        for s in fresh[: max(config.AI_MAX_CANDIDATES, 0)]
    ]
    return out


def build_requests(
    items: list[dict[str, Any]], kind: str, as_of: date, budget: float
) -> tuple[list[dict[str, Any]], list[str], float]:
    """(istekler, bütçe ya da veri yüzünden atlananlar, ayrılan tutar)."""
    ctx = market(as_of)
    liquid_n = _liquid_n()
    latest_map = latest_by_symbol()
    spx = sp500_level(as_of)
    reqs, skipped, total = [], [], 0.0
    for i, item in enumerate(items):
        k = item.get("kind", kind)
        d = dossier(
            item["symbol"],
            item["role"],
            as_of,
            weight=item.get("weight"),
            previous=latest_map.get(item["symbol"]),
            market_ctx=ctx,
            liquid_n=liquid_n,
        )
        if d is None:
            skipped.append(f"{item['symbol']}: taramada yok")
            continue
        text = message_text(k, d)
        cfg = KINDS[k]
        cost = worst_case(cfg["model"], cfg["max_tokens"], SYSTEM, text, cfg["batch"])
        if total + cost > budget:
            skipped.append(f"{item['symbol']}: bütçe")
            continue
        total += cost
        cid = f"{k}-{i:03d}-" + re.sub(r"[^A-Za-z0-9_-]", "_", item["symbol"])[:40]
        reqs.append(
            {
                "custom_id": cid,
                "params": params(k, text),
                "meta": {
                    "cid": cid,
                    "kind": k,
                    "symbol": item["symbol"],
                    "role": item["role"],
                    "as_of": as_of.isoformat(),
                    "price": d["screen"].get("close"),
                    "spx": spx,
                    "weight": item.get("weight"),
                },
            }
        )
    return reqs, skipped, total


# ------------------------------------------------------------------ Batch API
def _client() -> Any:
    import anthropic

    return anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, max_retries=3)


def submit(
    client: Any, kind: str, reqs: list[dict[str, Any]], reserved: float, as_of: date, now: datetime
) -> dict[str, Any]:
    """Batch işini gönderir ve kaydeder. Günlük iş iki türü (gunluk, aday) birlikte taşır."""
    batch = client.messages.batches.create(
        requests=[{"custom_id": r["custom_id"], "params": r["params"]} for r in reqs]
    )
    job = {
        "id": batch.id,
        "kind": kind,
        "day": ist_day(now),
        "as_of": as_of.isoformat(),
        "created_at": _iso(now),
        "status": "gönderildi",
        "reserved": round(reserved, 4),
        "cost": None,
        "items": {r["custom_id"]: r["meta"] for r in reqs},
    }
    jobs = _jobs()
    jobs.append(job)
    _write(JOBS, _prune(jobs, now))
    return job


def _prune(jobs: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    cutoff = (now - timedelta(days=KEEP_JOB_DAYS)).isoformat()
    return [j for j in jobs if j.get("status") == "gönderildi" or j.get("created_at", "") >= cutoff]


def collect(client: Any, now: datetime | None = None) -> list[dict[str, Any]]:
    """Biten Batch işlerinin sonuçlarını sinyal kaydına yazar; işin gerçek maliyetini işler."""
    now = now or _now()
    jobs = _jobs()
    done = []
    for job in jobs:
        if job.get("status") != "gönderildi" or not KINDS.get(job.get("kind"), {}).get("batch"):
            continue
        try:
            b = client.messages.batches.retrieve(job["id"])
        except Exception as e:
            log.warning("Batch okunamadı %s: %s", job["id"], type(e).__name__)
            if getattr(e, "status_code", None) == 404:  # silinmiş iş: ücret çıkmaz
                job.update(status="hata", cost=0.0, collected_at=_iso(now))
                done.append(job)
            continue
        if getattr(b, "processing_status", None) != "ended":
            continue
        records, cost, outcome = [], 0.0, {}
        for res in client.messages.batches.results(job["id"]):
            meta = job["items"].get(res.custom_id)
            if meta is None:
                continue
            kind = meta.get("kind", job["kind"])
            rtype = res.result.type
            if rtype == "succeeded":
                msg = res.result.message
                c = cost_of(getattr(msg, "model", None), msg.usage, batch=True)
                cost += c
                rec = _record({**job, "kind": kind}, meta, msg, c, now)
                records.append(rec)
                outcome[rec["status"]] = outcome.get(rec["status"], 0) + 1
            else:
                # errored / canceled / expired: ücretlendirilmez, sinyal yok
                meta["error"] = rtype
                outcome[rtype] = outcome.get(rtype, 0) + 1
        _append(records)
        job.update(status="toplandı", cost=round(cost, 5), collected_at=_iso(now), outcome=outcome)
        done.append(job)
    if done:
        _write(JOBS, _prune(jobs, now))
    return done


# ------------------------------------------------------------------ akışlı istekler
def _stream(client: Any, **kw: Any) -> Any:
    """Batch dışı istek: uzun yanıt için akışla, ret olursa sunucu tarafı yedek modelle."""
    with client.beta.messages.stream(**kw, betas=[FALLBACK_BETA], fallbacks="default") as stream:
        return stream.get_final_message()


def relook(
    symbol: str,
    client: Any | None = None,
    now: datetime | None = None,
    trigger: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tek hisseyi hemen yeniden değerlendirir (normal istek, tam fiyat)."""
    now = now or _now()
    day = ist_day(now)
    ds = data_status(now)
    if not ds["as_of"]:
        return {"status": "veri yok"}
    if not ds["fresh"]:
        return {"status": "veri eski", "as_of": str(ds["as_of"])}
    as_of = ds["as_of"]
    q = realtime.quote(symbol)
    live = None
    if q and q["date"] > as_of:
        live = _clean(
            {
                "last": q.get("last"),
                "time_ny": q.get("time_ny"),
                "date": q["date"],
                "prev_close": q.get("prev_close"),
            }
        )
        if trigger:
            live["trigger"] = trigger
    role = next((i["role"] for i in _portfolio_items(as_of) if i["symbol"] == symbol), "aday")
    d = dossier(symbol, role, as_of, previous=latest(symbol), live=live, liquid_n=_liquid_n())
    if d is None:
        return {"status": "taramada yok", "symbol": symbol}
    text = message_text("yeniden", d)
    cfg = KINDS["yeniden"]
    reserve = worst_case(cfg["model"], cfg["max_tokens"], SYSTEM, text, batch=False)
    if reserve > remaining(day):
        return {"status": "bütçe", "need": round(reserve, 3), "left": round(remaining(day), 3)}
    client = client or _client()
    job = {
        "id": f"yeniden-{now.strftime('%Y%m%dT%H%M%S')}-{symbol}",
        "kind": "yeniden",
        "day": day,
        "as_of": as_of.isoformat(),
        "created_at": _iso(now),
        "status": "gönderildi",
        "reserved": round(reserve, 4),
        "cost": None,
    }
    jobs = _jobs()
    jobs.append(job)
    _write(JOBS, jobs)  # istek sürerken tutar ayrılmış görünsün
    try:
        msg = _stream(client, **params("yeniden", text))
    except Exception:
        job.update(status="hata", cost=0.0)
        _write(JOBS, _prune(jobs, now))
        raise
    cost = cost_of(getattr(msg, "model", None), msg.usage, batch=False)
    meta = {
        "cid": "1",
        "symbol": symbol,
        "role": role,
        "as_of": (live or {}).get("date") or as_of.isoformat(),
        "price": (live or {}).get("last") or d["screen"].get("close"),
        "price_source": "anlık" if live else "kapanış",
        "price_time": (live or {}).get("time_ny"),
        "spx": sp500_level(as_of),
    }
    rec = _record(job, meta, msg, cost, now)
    _append([rec])
    job.update(status="toplandı", cost=round(cost, 5), collected_at=_iso(now))
    _write(JOBS, _prune(jobs, now))
    return {"status": rec["status"], "symbol": symbol, "signal": rec.get("signal"), "cost": cost}


def crossed(sig: dict[str, Any], last: float) -> list[dict[str, Any]]:
    out = []
    for t in sig.get("triggers") or []:
        p = t.get("price")
        if not isinstance(p, int | float):
            continue
        if (t.get("direction") == "altına" and last <= p) or (
            t.get("direction") == "üstüne" and last >= p
        ):
            out.append(t)
    return out


def relook_due(client: Any | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    """Seans içi fiyat, portföydeki hissenin son sinyalindeki tetik seviyesini geçtiyse yeniden
    değerlendirir. Her tetik günde bir kez; günde en fazla AI_MAX_RELOOKS istek."""
    now = now or _now()
    if not _ready() or config.AI_MAX_RELOOKS <= 0:
        return []
    from . import portfolio

    day = ist_day(now)
    out = []
    with _exclusive() as ok:
        if not ok:
            return []
        state = _read(STATE, {})
        rl = state.get("relooks") if isinstance(state.get("relooks"), dict) else {}
        if rl.get("day") != day:
            rl = {"day": day, "done": []}
        latest_map = latest_by_symbol()
        for h in portfolio.load().holdings:
            if h.market != "abd" or len(rl["done"]) >= config.AI_MAX_RELOOKS:
                continue
            sig, q = latest_map.get(h.symbol), realtime.quote(h.symbol)
            if not sig or not q or str(q["date"]) <= str(sig.get("as_of")):
                continue
            for t in crossed(sig, q["last"]):
                key = f"{h.symbol}|{t['direction']}|{t['price']}"
                if key in rl["done"] or len(rl["done"]) >= config.AI_MAX_RELOOKS:
                    continue
                rl["done"].append(key)
                state["relooks"] = rl
                _write(STATE, state)
                try:
                    out.append(relook(h.symbol, client, now, trigger=t))
                except Exception as e:  # bir hissenin hatası ötekileri durdurmasın
                    log.exception("yeniden değerlendirme başarısız: %s", h.symbol)
                    out.append({"status": "hata", "symbol": h.symbol, "type": type(e).__name__})
                break  # aynı hisse için tek istek
    return out


def summary_input(week: str) -> dict[str, Any] | None:
    """Haftalık özet için girdi: portföy pozisyonları ve bu haftanın derin analiz sinyalleri."""
    deep = {
        r["symbol"]: r
        for r in signals()
        if r.get("kind") == "haftalik" and r.get("week") == week and r.get("role") != "aday"
    }
    if not deep:
        return None
    positions = []
    for r in sorted(deep.values(), key=lambda x: -(x.get("weight") or 0)):
        s = screen_row(r["symbol"]) or {}
        positions.append(
            _clean(
                {
                    "symbol": r["symbol"],
                    "role": r.get("role"),
                    "weight": r.get("weight"),
                    "sector": s.get("sector"),
                    "ret_1m": s.get("ret_1m"),
                    "ret_12m": s.get("ret_12m"),
                    "vol_1y": s.get("vol_1y"),
                    "signal": r.get("signal"),
                    "confidence": r.get("confidence"),
                    "summary": r.get("summary"),
                    "risks": r.get("risks"),
                    "triggers": r.get("triggers"),
                }
            )
        )
    as_of = max(str(r.get("as_of")) for r in deep.values())
    return {
        "week": week,
        "as_of": as_of,
        "positions": positions,
        "market": market(date.fromisoformat(as_of)),
    }


def check_summary(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict) or not isinstance(data.get("summary"), str):
        return None
    positions = [
        {
            "symbol": str(p["symbol"])[:12],
            "signal": p["signal"],
            "note": str(p.get("note", ""))[:400],
        }
        for p in data.get("positions") or []
        if isinstance(p, dict) and p.get("signal") in LABELS and p.get("symbol")
    ]
    return {
        "summary": data["summary"].strip()[:3000],
        "positions": positions,
        "risks": _strs(data.get("risks")),
        "data_notes": _strs(data.get("data_notes")),
    }


def weekly_summary(client: Any, week: str, now: datetime) -> dict[str, Any]:
    inp = summary_input(week)
    if inp is None:
        return {"status": "derin analiz yok"}
    text = "Haftalık portföy verisi (JSON):\n" + json.dumps(
        inp, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str
    )
    day = ist_day(now)
    reserve = worst_case(SUMMARY["model"], SUMMARY["max_tokens"], SUMMARY_SYSTEM, text, False)
    if reserve > remaining(day):
        return {"status": "bütçe", "need": round(reserve, 3), "left": round(remaining(day), 3)}
    job = {
        "id": f"ozet-{week}",
        "kind": "ozet",
        "day": day,
        "as_of": inp["as_of"],
        "created_at": _iso(now),
        "status": "gönderildi",
        "reserved": round(reserve, 4),
        "cost": None,
    }
    jobs = _jobs()
    jobs.append(job)
    _write(JOBS, jobs)
    try:
        msg = _stream(
            client,
            model=SUMMARY["model"],
            max_tokens=SUMMARY["max_tokens"],
            system=[
                {"type": "text", "text": SUMMARY_SYSTEM, "cache_control": {"type": "ephemeral"}}
            ],
            messages=[{"role": "user", "content": text}],
            output_config={
                "effort": SUMMARY["effort"],
                "format": {"type": "json_schema", "schema": SUMMARY_SCHEMA},
            },
        )
    except Exception:
        job.update(status="hata", cost=0.0)
        _write(JOBS, _prune(jobs, now))
        raise
    cost = cost_of(getattr(msg, "model", None), msg.usage, batch=False)
    status, data = parse(msg, check_summary)
    job.update(status="toplandı", cost=round(cost, 5), collected_at=_iso(now))
    _write(JOBS, _prune(jobs, now))
    entry = {
        "week": week,
        "as_of": inp["as_of"],
        "created_at": _iso(now),
        "model": getattr(msg, "model", None) or SUMMARY["model"],
        "effort": SUMMARY["effort"],
        "status": status,
        "cost_usd": round(cost, 5),
        "note": NOTE,
        **(data or {}),
    }
    weekly = _read(WEEKLY, [])
    weekly = [w for w in (weekly if isinstance(weekly, list) else []) if w.get("week") != week]
    weekly.append(entry)
    _write(WEEKLY, weekly[-KEEP_WEEKLY:])
    return {"status": status, "week": week, "cost": cost}


def weekly() -> list[dict[str, Any]]:
    w = _read(WEEKLY, [])
    return w if isinstance(w, list) else []


# ------------------------------------------------------------------ çalıştırma
def _ready() -> bool:
    return bool(config.ANTHROPIC_API_KEY) and config.AI_DAILY_BUDGET_USD > 0


def iso_week(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def run(
    client: Any | None = None, now: datetime | None = None, dry: bool = False
) -> dict[str, Any]:
    """Zamanlanmış görev: sonuçları toplar; yeni veri günü geldiyse günlük işi, Pazar günü
    haftalık işi gönderir; haftalık sonuçlar geldiyse portföy özetini yazdırır."""
    now = now or _now()
    out: dict[str, Any] = {"note": NOTE}
    if not dry and not config.ANTHROPIC_API_KEY:
        return {**out, "status": "anahtar yok"}
    with _exclusive() as ok:
        if not ok:
            return {**out, "status": "başka çalıştırma sürüyor"}
        if not dry:
            client = client or _client()
            out["collected"] = [
                {"id": j["id"], "kind": j["kind"], "cost": j["cost"], "outcome": j.get("outcome")}
                for j in collect(client, now)
            ]
        ds = data_status(now)
        out["data"] = {k: str(v) if v is not None else None for k, v in ds.items()}
        if not ds["fresh"]:
            # Veri çekme anahtarları girilmemiş olabilir (ADR-040 Engeller 1): sinyal üretilmez
            return {**out, "status": "veri eski"}
        if not dry and config.AI_DAILY_BUDGET_USD <= 0:
            return {**out, "status": "bütçe kapalı"}
        state = _read(STATE, {})
        as_of: date = ds["as_of"]
        today = now.astimezone(IST).date()
        day = ist_day(now)
        budget = remaining(day) if not dry else float("inf")
        week = iso_week(today)
        todo = []
        if dry or state.get("daily_as_of") != as_of.isoformat():
            todo.append("gunluk")
        if dry or (today.weekday() == 6 and state.get("weekly_week") != week):
            todo.append("haftalik")
        out["submitted"], out["skipped"] = [], []
        for kind in todo:
            items = plan(kind, as_of, state, today)
            reqs, skipped, reserved = build_requests(items, kind, as_of, budget)
            out["skipped"] += skipped
            if dry:
                out["submitted"].append(
                    {
                        "kind": kind,
                        "symbols": [r["meta"]["symbol"] for r in reqs],
                        "worst_case_usd": round(reserved, 3),
                    }
                )
                continue
            if reqs:
                if kind == "haftalik":
                    for r in reqs:
                        r["meta"]["week"] = week
                job = submit(client, kind, reqs, reserved, as_of, now)
                budget -= reserved
                out["submitted"].append(
                    {"id": job["id"], "kind": kind, "n": len(reqs), "reserved": job["reserved"]}
                )
            if reqs or not any(x.endswith(": bütçe") for x in skipped):
                # Bütçe yüzünden hiçbir şey gönderilemediyse gün işlenmiş sayılmaz
                if kind == "gunluk":
                    state["daily_as_of"] = as_of.isoformat()
                    state["top"] = {"as_of": as_of.isoformat(), "symbols": top_candidates()}
                else:
                    state["weekly_week"] = week
                _write(STATE, state)
        if (
            not dry
            and state.get("weekly_week")
            and state.get("summary_week") != state["weekly_week"]
        ):
            wk = state["weekly_week"]
            pending = [
                j for j in _jobs() if j["kind"] == "haftalik" and j["status"] == "gönderildi"
            ]
            if not pending:
                out["summary"] = weekly_summary(client, wk, now)
                if out["summary"]["status"] not in ("bütçe",):
                    state["summary_week"] = wk
                    _write(STATE, state)
        out["spent_today"] = round(spent(day), 4) if not dry else None
        return {**out, "status": "tamam"}


def status(now: datetime | None = None) -> dict[str, Any]:
    now = now or _now()
    day = ist_day(now)
    jobs = _jobs()
    ds = data_status(now)
    return {
        "configured": bool(config.ANTHROPIC_API_KEY),
        "budget_usd": config.AI_DAILY_BUDGET_USD,
        "spent_today": round(spent(day, jobs), 4),
        "pending": [j["id"] for j in jobs if j.get("status") == "gönderildi"],
        "data": {k: str(v) if v is not None else None for k, v in ds.items()},
        "state": _read(STATE, {}),
        "latest": {
            s: {k: r.get(k) for k in ("as_of", "signal", "confidence", "kind")}
            for s, r in sorted(latest_by_symbol().items())
        },
    }


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser(description="Claude ile ABD tarama sinyali (ADR-040)")
    ap.add_argument("--durum", action="store_true", help="işler, harcama ve son sinyaller")
    ap.add_argument("--kuru", action="store_true", help="göndermeden planı ve en kötü maliyeti yaz")
    ap.add_argument("--yeniden", metavar="SEMBOL", help="tek hisseyi hemen yeniden değerlendir")
    args = ap.parse_args()
    if args.durum:
        print(json.dumps(status(), ensure_ascii=False, indent=1, default=str))
        return
    if args.yeniden:
        if not _ready():
            print({"status": "anahtar ya da bütçe yok"})
            raise SystemExit(1)
        with _exclusive() as ok:
            if not ok:
                print({"status": "başka çalıştırma sürüyor"})
                return
            print(relook(args.yeniden.strip().upper()))
        return
    try:
        out = run(dry=args.kuru)
    except Exception as e:
        # Anahtar ya da istek ayrıntısı yazılmaz; yalnızca hata türü ve HTTP durumu
        print({"status": "hata", "type": type(e).__name__, "http": getattr(e, "status_code", None)})
        raise SystemExit(1) from None
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    if out.get("collected"):
        from . import notify

        print(notify.run())  # yeni sinyaller portföy uyarısı olarak telefona


if __name__ == "__main__":
    main()
