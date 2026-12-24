"""Kişisel portföy: pozisyonlar, değer, ağırlık ve kural tabanlı uyarılar (tarama sinyali).

Pozisyonlar repoda değil, sitenin kalıcı veri klasöründe (``portfolio.json``) durur. Dosya yoksa
bir kez ``PORTFOLIO_SEED`` ortam değişkeninden (JSON) oluşturulur; sonra site üzerinden düzenlenir.

Uyarılar iki türlüdür: kullanıcının kendi kuralları (zarar-kes, hedef, alım seviyesi, tek hisse
sınırı) ve fiyat geçmişinden okunan durumlar (200 günlük ortalamanın kesilmesi, zirveden düşüş,
sert günlük hareket). Hiçbiri yatırım tavsiyesi değildir; cümleler durumu ve kuralı tarif eder.
"""

from __future__ import annotations

import json
import logging
import math
import re
import sys
import threading
from dataclasses import dataclass, field, fields
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from . import ai_signals, config, curves, db, pfrisk, realtime
from .turkce import ek

log = logging.getLogger(__name__)

FILE = "portfolio.json"
MARKETS = {"abd": "ABD", "bist": "BIST"}
CURRENCY = {"abd": "$", "bist": "TL"}
# Uyarı eşikleri; tek hisse sınırı kullanıcı tarafından değiştirilebilir
DEFAULT_RULES: dict[str, float] = {"max_weight": 0.25, "move": 0.07, "drawdown": 0.30}
SYMBOL = re.compile(r"^[A-Z][A-Z0-9.\-]{0,11}$")
TONE_ORDER = {"neg": 0, "warn": 1, "pos": 2, "info": 3}
SLOTS = 8  # dağılım çubuğundaki ayrı renk sayısı (doğrulanmış kategorik palet)
STALE_DAYS = 7  # elle girilen fiyat bu kadar eskiyse uyar

_lock = threading.Lock()


# ------------------------------------------------------------------ biçim
def parse_number(text: Any) -> float | None:
    """'12,5' / '1.234,56' / '1,234.56' / '41.25' / '$41,25' -> sayı; boş ya da geçersizse None."""
    if text is None or isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return float(text) if math.isfinite(text) else None
    s = re.sub(r"[\s$₺%]|TL", "", str(text), flags=re.IGNORECASE)
    if not s:
        return None
    if "," in s and "." in s:
        s = (
            s.replace(".", "").replace(",", ".")
            if s.rfind(",") > s.rfind(".")
            else s.replace(",", "")
        )
    elif "," in s:
        s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def parse_day(text: Any) -> date | None:
    if isinstance(text, date):
        return text
    s = str(text or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _num(x: float | None, digits: int = 2) -> str:
    if x is None or not math.isfinite(x):
        return "–"
    s = f"{x:,.{digits}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def money(x: Any, market: str = "abd", digits: int = 2, sign: bool = False) -> str:
    """$1.234,56 / 1.234,56 TL; sign=True ile +/− işareti."""
    if not _finite(x):
        return "–"
    body = _num(abs(x), digits)
    mark = "−" if x < 0 and body.strip("0,.") else ("+" if sign and x > 0 else "")
    return f"{mark}${body}" if market == "abd" else f"{mark}{body} TL"


def field_value(x: Any) -> str:
    """Form alanı için: 12.345678901 -> '12,345678901', tarih -> ISO, boş -> ''."""
    if x is None or x == "":
        return ""
    if isinstance(x, date):
        return x.isoformat()
    if isinstance(x, float):
        text = repr(x)  # en kısa geri dönüşlü yazım: hassasiyet kaybolmaz
        if "e" in text or "E" in text:
            text = f"{x:.12f}".rstrip("0").rstrip(".")
        if text.endswith(".0"):
            text = text[:-2]
        return text.replace(".", ",")
    return str(x)


def _finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def pct(x: Any, digits: int = 1, sign: bool = False) -> str:
    if not _finite(x):
        return "–"
    v = x * 100
    body = _num(abs(v), digits)
    if v < 0 and body.strip("0,"):
        return f"−%{body}"
    return f"+%{body}" if sign and v > 0 else f"%{body}"


# ------------------------------------------------------------------ model
@dataclass
class Holding:
    symbol: str
    market: str = "abd"
    qty: float = 0.0  # 0 = yalnızca izleme
    cost: float | None = None  # ortalama maliyet, hissenin para biriminde
    bought: date | None = None  # ilk alış (getiriyi üç bazda göstermek için)
    stop: float | None = None  # zarar-kes seviyesi
    target: float | None = None  # hedef fiyat
    buy: float | None = None  # alım / ekleme seviyesi
    price: float | None = None  # elle girilen son fiyat (veri yokken kullanılır)
    price_date: date | None = None
    note: str = ""

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for f in fields(self):
            v = getattr(self, f.name)
            if v is None or v == "":
                continue
            out[f.name] = v.isoformat() if isinstance(v, date) else v
        return out

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Holding | None:
        symbol = str(d.get("symbol", "")).strip().upper()
        if not SYMBOL.match(symbol):
            return None
        market = str(d.get("market") or "abd").lower()
        qty = parse_number(d.get("qty"))
        return cls(
            symbol=symbol,
            market=market if market in MARKETS else "abd",
            qty=max(qty or 0.0, 0.0),
            cost=_positive(d.get("cost")),
            bought=parse_day(d.get("bought")),
            stop=_positive(d.get("stop")),
            target=_positive(d.get("target")),
            buy=_positive(d.get("buy")),
            price=_positive(d.get("price")),
            price_date=parse_day(d.get("price_date")),
            note=str(d.get("note") or "").strip()[:200],
        )


def _positive(x: Any) -> float | None:
    v = parse_number(x)
    return v if v is not None and v > 0 else None


@dataclass
class Portfolio:
    holdings: list[Holding] = field(default_factory=list)
    rules: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_RULES))
    updated_at: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "version": 1,
            "updated_at": self.updated_at,
            "rules": self.rules,
            "holdings": [h.to_json() for h in self.holdings],
        }


def from_payload(payload: Any) -> Portfolio:
    """Dosya ya da tohum içeriği: pozisyon listesi veya {"holdings": [...], "rules": {...}}."""
    if isinstance(payload, list):
        payload = {"holdings": payload}
    if not isinstance(payload, dict):
        raise ValueError("portföy JSON'u liste ya da nesne olmalı")
    rules = dict(DEFAULT_RULES)
    for k, v in (payload.get("rules") or {}).items():
        num = parse_number(v)
        if k in DEFAULT_RULES and num is not None and 0 < num < 1:
            rules[k] = num
    seen: set[tuple[str, str]] = set()
    holdings = []
    for item in payload.get("holdings") or []:
        h = Holding.from_json(item) if isinstance(item, dict) else None
        if h and (h.market, h.symbol) not in seen:
            seen.add((h.market, h.symbol))
            holdings.append(h)
    return Portfolio(holdings, rules, payload.get("updated_at"))


# ------------------------------------------------------------------ dosya
def path() -> Path:
    return config.DATA_DIR / FILE


def _write(pf: Portfolio) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        p.replace(p.with_suffix(".json.bak"))  # bir önceki sürüm
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(pf.to_json(), ensure_ascii=False, indent=1))
    tmp.chmod(0o600)
    tmp.replace(p)


def load() -> Portfolio:
    with _lock:
        p = path()
        if p.exists():
            try:
                return from_payload(json.loads(p.read_text()))
            except (ValueError, OSError):
                log.exception("portföy dosyası okunamadı: %s", p)
                return Portfolio()
        seed = config.PORTFOLIO_SEED.strip()
        if not seed:
            return Portfolio()
        try:
            pf = from_payload(json.loads(seed))
        except ValueError:
            log.exception("PORTFOLIO_SEED okunamadı")
            return Portfolio()
        pf.updated_at = _now()
        _write(pf)
        return pf


def save(pf: Portfolio) -> None:
    pf.updated_at = _now()
    with _lock:
        _write(pf)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def from_form(form: Any, current: Portfolio | None = None) -> tuple[Portfolio, list[str]]:
    """Düzenleme formu -> portföy. Sembolü boş ya da 'sil' işaretli satırlar atlanır."""
    cols = ("symbol", "market", "qty", "cost", "bought", "stop", "target", "buy", "price", "note")
    lists = {c: form.getlist(c) for c in cols}
    remove = set(form.getlist("remove"))
    n = max((len(v) for v in lists.values()), default=0)
    errors: list[str] = []
    holdings: list[Holding] = []
    seen: set[tuple[str, str]] = set()
    old = {(h.market, h.symbol): h for h in (current.holdings if current else [])}
    for i in range(n):
        row = {c: (lists[c][i] if i < len(lists[c]) else "") for c in cols}
        symbol = str(row["symbol"]).strip().upper()
        if not symbol or str(i) in remove:
            continue
        if not SYMBOL.match(symbol):
            errors.append(f"'{symbol}' geçerli bir sembol değil.")
            continue
        for c in ("qty", "cost", "stop", "target", "buy", "price"):
            if str(row[c]).strip() and parse_number(row[c]) is None:
                errors.append(f"{symbol}: '{row[c]}' sayı olarak okunamadı.")
        if str(row["bought"]).strip() and parse_day(row["bought"]) is None:
            errors.append(f"{symbol}: alış tarihi okunamadı (GG.AA.YYYY).")
        h = Holding.from_json(row)
        if h is None:
            continue
        key = (h.market, h.symbol)
        if key in seen:
            errors.append(f"{symbol} iki kez yazılmış; bir satırda birleştirin.")
            continue
        seen.add(key)
        prev = old.get(key)
        if h.price is not None:
            same = prev is not None and prev.price == h.price
            h.price_date = prev.price_date if same and prev else date.today()
        holdings.append(h)
    rules = dict(current.rules if current else DEFAULT_RULES)
    mw = parse_number(form.get("max_weight"))
    if mw is not None:
        if 1 <= mw <= 100:
            rules["max_weight"] = mw / 100
        else:
            errors.append("Tek hisse sınırı 1 ile 100 arasında bir yüzde olmalı.")
    return Portfolio(holdings, rules), errors


# ------------------------------------------------------------------ fiyat geçmişi
PRICE_SQL = {
    "abd": "SELECT date::DATE AS d, close AS c, adj_close AS a FROM us_prices "
    "WHERE ticker = ? AND close > 0 ORDER BY date DESC LIMIT 460",
    "bist": "SELECT date::DATE AS d, close AS c, adj_close AS a FROM bist_prices "
    "WHERE symbol = ? AND close > 0 ORDER BY date DESC LIMIT 460",
}
PRICE_TABLE = {"abd": "us_prices", "bist": "bist_prices"}
SCREEN = {"abd": ("us_screen", "ticker"), "bist": ("bist_screen", "symbol")}


def history(market: str, symbol: str) -> list[dict[str, Any]]:
    if not db.has(PRICE_TABLE[market]):
        return []
    rows = db.rows(PRICE_SQL[market], [symbol])
    return [r for r in reversed(rows) if r["a"] and r["a"] > 0]


_SHARE_SUFFIX = re.compile(
    r"(?i)[\s,-]*(class [a-z] )?(common stock|ordinary shares|common shares)\s*$"
)


def _listing(symbol: str) -> dict[str, Any] | None:
    """Nasdaq sembol dizini satırı (sitede us_exchange): BRK.B / BRK-B iki yazımla da."""
    if not db.has("us_exchange"):
        return None
    cols = db.columns("us_exchange")
    pick = "symbol, exchange" + (", name" if "name" in cols else "")
    for cand in dict.fromkeys((symbol, symbol.replace("-", "."), symbol.replace(".", "-"))):
        row = db.one(f"SELECT {pick} FROM us_exchange WHERE symbol = ?", [cand])
        if row:
            return row
    return None


def company_name(market: str, symbol: str) -> str | None:
    """Tarama tablosundaki ad; ABD'de taramada yoksa Nasdaq sembol dizini, o da yoksa Tiingo."""
    table, key = SCREEN[market]
    if db.has(table) and "name" in db.columns(table):
        row = db.one(f"SELECT name FROM {table} WHERE {key} = ?", [symbol])
        if row and row["name"]:
            return row["name"]
    if market != "abd":
        return None
    listing = _listing(symbol)
    if listing and listing.get("name"):
        return _SHARE_SUFFIX.sub("", str(listing["name"])).strip() or None
    from . import pfhistory

    meta = pfhistory.info(symbol)
    return (meta or {}).get("name") or None


def symbol_check(market: str, symbol: str) -> dict[str, Any]:
    """ABD sembolünün geçerliliği: tarama, Nasdaq sembol dizini ve Tiingo'ya göre.

    status: "ok" (biri tanıyor), "invalid" (dizin yüklü ve sembol yok, Tiingo da 404 verdi),
    "unknown" (henüz doğrulanamadı). BIST için her zaman "ok" (sembol listesi bültenden gelir).
    """
    if market != "abd":
        return {"status": "ok"}
    table, key = SCREEN[market]
    if db.has(table) and db.one(f"SELECT 1 AS x FROM {table} WHERE {key} = ?", [symbol]):
        return {"status": "ok", "source": "tarama"}
    listing = _listing(symbol)
    if listing:
        return {"status": "ok", "source": "Nasdaq sembol dizini", "exchange": listing["exchange"]}
    from . import pfhistory

    meta = pfhistory.info(symbol) or {}
    if meta.get("valid"):
        return {"status": "ok", "source": "Tiingo", "exchange": meta.get("exchange")}
    if meta.get("valid") is False and db.has("us_exchange"):
        return {
            "status": "invalid",
            "message": f"{symbol} ABD borsalarında bulunamadı (Nasdaq sembol dizini ve Tiingo). "
            "Sembolü kontrol edin.",
        }
    return {"status": "unknown", "message": f"{symbol} henüz doğrulanamadı."}


def technicals(adj: list[float]) -> dict[str, Any]:
    """Düzeltilmiş kapanış dizisinden (eskiden yeniye) trend ve risk ölçüleri."""
    out: dict[str, Any] = {}
    n = len(adj)
    if n == 0:
        return out
    last = adj[-1]
    if n >= 2:
        out["day_chg"] = last / adj[-2] - 1
    for key, k in (("ret_1m", 21), ("ret_3m", 63), ("ret_12m", 252)):
        if n > k:
            out[key] = last / adj[-1 - k] - 1
    if n >= 200:
        ma = sum(adj[-200:]) / 200
        out["ma200"] = ma
        out["dist_ma200"] = last / ma - 1
        # Son 5 işlem gününde ortalamanın kesilmesi: +1 yukarı, -1 aşağı
        if n >= 206:
            s = sum(adj[-206:-6])
            above_before = None
            cross = 0
            for i in range(n - 6, n):
                s += adj[i] - adj[i - 200]
                above = adj[i] > s / 200
                if above_before is not None and above != above_before:
                    cross = 1 if above else -1
                above_before = above
            out["cross"] = cross
    window = adj[-252:]
    if n >= 60:
        hi = max(window)
        out["high_52w"] = hi
        out["from_high"] = last / hi - 1
        out["at_high"] = last >= hi * 0.999
    if n >= 22:
        rets = [math.log(adj[i] / adj[i - 1]) for i in range(max(1, n - 63), n)]
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / max(len(rets) - 1, 1)
        out["vol_3m"] = math.sqrt(var) * math.sqrt(252)
    if n >= 64:
        # Son 3 ayın (63 işlem günü) dibi ve zirvesi; bugün öncekilerin dışına çıktıysa kırılım
        prev = adj[-64:-1]
        out["low_3m"], out["high_3m"] = min(adj[-63:]), max(adj[-63:])
        out["prev_low_3m"], out["prev_high_3m"] = min(prev), max(prev)
        out["break_3m"] = -1 if last < min(prev) else 1 if last > max(prev) else 0
    return out


# ------------------------------------------------------------------ değerleme
def _fx() -> tuple[Any, float | None]:
    fx = curves.usd()
    return fx, (fx.last_value if fx else None)


def chart_series(hist: list[dict[str, Any]], days: int = 252) -> dict[str, list[Any]] | None:
    """Son bir yılın düzeltilmiş kapanışı ve 200 günlük ortalaması (grafik için)."""
    n = len(hist)
    if n < 2:
        return None
    pre = [0.0]
    for r in hist:
        pre.append(pre[-1] + r["a"])
    out: dict[str, list[Any]] = {"d": [], "p": [], "m": []}
    for i in range(max(0, n - days), n):
        out["d"].append(hist[i]["d"].isoformat())
        out["p"].append(round(hist[i]["a"], 4))
        out["m"].append(round((pre[i + 1] - pre[i - 199]) / 200, 4) if i >= 199 else None)
    return out


def daily_returns(hist: list[dict[str, Any]], days: int = 126) -> dict[date, float]:
    """Son altı ayın günlük log getirileri (tarihe göre; korelasyon için)."""
    tail = hist[-days - 1 :]
    return {c["d"]: math.log(c["a"] / p["a"]) for p, c in zip(tail, tail[1:], strict=False)}


def _corr(x: list[float], y: list[float]) -> float | None:
    n = len(x)
    mx, my = sum(x) / n, sum(y) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y, strict=True))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    return sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else None


def avg_correlation(held: list[dict[str, Any]], min_days: int = 40) -> tuple[float | None, int]:
    """Hisse çiftlerinin günlük getiri korelasyonunun ortalaması ve hesaba giren hisse sayısı."""
    series = [p["returns"] for p in held if len(p.get("returns") or {}) >= min_days]
    pairs: list[float] = []
    for i, a in enumerate(series):
        for b in series[i + 1 :]:
            common = sorted(a.keys() & b.keys())
            if len(common) < min_days:
                continue
            c = _corr([a[d] for d in common], [b[d] for d in common])
            if c is not None:
                pairs.append(c)
    return (sum(pairs) / len(pairs) if pairs else None), (len(series) if pairs else 0)


def signal(p: dict[str, Any]) -> dict[str, str]:
    """Tarama sinyali: uzun dönem trend (200 günlük ortalama) ve son 3 ayın yönü birlikte."""
    if not p.get("chart"):
        return {"label": "Fiyat geçmişi yok", "tone": "none", "text": ""}
    d, r3 = p.get("dist_ma200"), p.get("ret_3m")
    if d is None or r3 is None:
        return {
            "label": "Veri yetersiz",
            "tone": "none",
            "text": "Yönünü söylemek için en az 200 işlem günlük fiyat geçmişi gerekir.",
        }
    side = f"son 200 günün ortalamasının {pct(abs(d), 0)} {'üstünde' if d >= 0 else 'altında'}"
    text = f"Fiyat {side}; son 3 ayda {pct(r3, 0, sign=True)}."
    if d > 0 and r3 > 0:
        return {"label": "Yükseliş eğiliminde", "tone": "pos", "text": text}
    if d < 0 and r3 < 0:
        return {"label": "Düşüş eğiliminde", "tone": "neg", "text": text}
    return {"label": "Yönü kararsız", "tone": "warn", "text": text}


def _names(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " ve " + items[-1]


def analysis(held: list[dict[str, Any]], rules: dict[str, float]) -> dict[str, Any] | None:
    """Portföyün risk özeti: yoğunlaşma, trend, oynaklık, birlikte hareket ve veri boşlukları."""
    ws = [p for p in held if p.get("weight")]
    if not ws:
        return None
    eff = 1 / sum(p["weight"] ** 2 for p in ws)
    top = ws[:2]
    top_w = sum(p["weight"] for p in top)
    trend = [p for p in ws if p.get("dist_ma200") is not None]
    below = [p for p in trend if p["dist_ma200"] < 0]
    vols = [(p["weight"], p["vol_3m"]) for p in ws if p.get("vol_3m") is not None]
    vol = sum(w * v for w, v in vols) / sum(w for w, _ in vols) if vols else None
    corr, n_corr = avg_correlation(ws)
    missing = [p for p in ws if not p.get("chart")]
    over = top[0]["weight"] > rules["max_weight"]

    tiles: list[dict[str, Any]] = []
    if len(ws) > 1:
        tone, verdict = (
            ("warn", "Az hisseye toplanmış")
            if eff < 4
            else ("none", "Orta düzeyde dağılmış")
            if eff < 8
            else ("pos", "İyi dağılmış")
        )
        tiles.append(
            {
                "label": "Paran kaç hisseye yayılmış?",
                "term": "effective_n",
                "value": _num(eff, 1),
                "verdict": verdict,
                "tone": tone,
                "note": f"{len(ws)} hissen var ama payları eşit değil: risk açısından eşit paylı "
                f"{_num(eff, 1)} hisse gibi davranıyor.",
            }
        )
        tiles.append(
            {
                "label": "En büyük iki hissenin payı",
                "value": pct(top_w, 0),
                "share": top_w,
                "verdict": f"{top[0]['symbol']} sınırın üstünde" if over else "Sınırın içinde",
                "tone": "warn" if over else "pos",
                "note": f"{_names([p['symbol'] for p in top])}. Tek hisse için koyduğun sınır "
                f"{pct(rules['max_weight'], 0)}.",
            }
        )
    if trend:
        share = len(below) / len(trend)
        tone, verdict = (
            ("neg", "Gidişat zayıf")
            if share > 0.5
            else ("pos", "Gidişat iyi")
            if not below
            else ("warn", "Karışık")
        )
        note = "Fiyatı 200 günlük ortalamasının altına inen hisse, çoğu zaman güç kaybediyordur"
        if missing:
            note += f"; {_names([p['symbol'] for p in missing])} için veri yok"
        tiles.append(
            {
                "label": "Ortalamasının altındaki hisseler",
                "term": "ma200",
                "value": f"{len(below)} / {len(trend)}",
                "share": share,
                "verdict": verdict,
                "tone": tone,
                "note": note + ".",
            }
        )
    if vol is not None:
        tone, verdict = (
            ("neg", "Çok oynak")
            if vol > 0.6
            else ("warn", "Oynak")
            if vol > 0.35
            else ("none", "Orta")
            if vol > 0.2
            else ("pos", "Sakin")
        )
        tiles.append(
            {
                "label": "Fiyatlar ne kadar oynuyor?",
                "term": "vol",
                "value": pct(vol, 0),
                "verdict": verdict,
                "tone": tone,
                "note": "Yıllık oynaklık, son 3 ayın günlük hareketlerinden. Borsanın genelinde "
                "çoğunlukla %15–25 olur.",
            }
        )

    findings: list[dict[str, str]] = []
    if len(ws) > 1 and over:
        w0 = top[0]["weight"]
        findings.append(
            {
                "tone": "warn",
                "title": "Risk birkaç hissede toplanmış",
                "text": f"Portföyün {ek(pct(top_w, 0))} iki hissede ({_names([p['symbol'] for p in top])}). "
                f"{top[0]['symbol']} tek başına {pct(w0, 0)}: bu hisse %30 düşerse portföy yalnızca "
                f"bu yüzden yaklaşık {pct(w0 * 0.3, 0)} kaybeder.",
            }
        )
    if corr is not None:
        if corr >= 0.6:
            level, tone = (
                "büyük ölçüde birlikte hareket ediyor; biri düşerken ötekiler korumuyor",
                "warn",
            )
        elif corr >= 0.3:
            level, tone = "kısmen birlikte hareket ediyor", "none"
        else:
            level, tone = "birbirinden bağımsız hareket ediyor; parayı bölmek işe yarıyor", "pos"
        findings.append(
            {
                "tone": tone,
                "title": "Hisseler birlikte mi hareket ediyor?",
                "text": f"Son altı ayda, fiyat geçmişi olan {n_corr} hisse {level}. Ortalama "
                f"korelasyon {_num(corr, 2)}; 1 hep birlikte, 0 birbirinden bağımsız demektir.",
            }
        )
    if trend:
        deep = min(
            (p for p in trend if p.get("from_high") is not None),
            key=lambda p: p["from_high"],
            default=None,
        )
        if below:
            text = (
                f"{len(trend)} hissenin {ek(len(below))} son 200 günün ortalamasının altında "
                f"({_names([p['symbol'] for p in below])})."
            )
            tone = "neg" if len(below) * 2 > len(trend) else "warn"
        else:
            text = "Fiyat geçmişi olan hisselerin hepsi son 200 günün ortalamasının üstünde."
            tone = "pos"
        if deep and deep["from_high"] <= -0.2:
            text += (
                f" En çok gerileyen {deep['symbol']}: son bir yılın en yüksek fiyatının "
                f"{pct(-deep['from_high'], 0)} altında."
            )
        findings.append({"tone": tone, "title": "Fiyatların gidişatı", "text": text})
    if missing:
        mw = sum(p["weight"] for p in missing)
        findings.append(
            {
                "tone": "none",
                "title": "Eksik veri",
                "text": f"{_names([p['symbol'] for p in missing])} için fiyat geçmişi yok "
                f"(portföyün {ek(pct(mw, 0))}). Bu hisselerin gidişatı ve oynaklığı "
                "hesaplanamıyor; değeri elle girilen fiyatla hesaplanıyor.",
            }
        )
    # Dengeleme: sınırı aşan pozisyonda ne kadar satılırsa sınıra iner (satış parası portföyde kalırsa)
    limit = rules["max_weight"]
    rebalance = []
    if len(ws) > 1:
        for p in ws:
            if p["weight"] > limit and p.get("value"):
                frac = (p["weight"] - limit) / p["weight"]
                rebalance.append(
                    {
                        "symbol": p["symbol"],
                        "market": p["market"],
                        "weight": p["weight"],
                        "qty": p["h"].qty * frac,
                        "amount": p["value"] * frac,
                    }
                )
    return {"tiles": tiles, "findings": findings, "rebalance": rebalance, "limit": limit}


def last_session(market: str, d: date) -> date:
    """d günü ya da öncesindeki son işlem günü (ABD: NYSE takvimi; BIST: hafta içi)."""
    for _ in range(10):
        if (market == "abd" and realtime.is_trading_day(d)) or (
            market != "abd" and d.weekday() < 5
        ):
            return d
        d = date.fromordinal(d.toordinal() - 1)
    return d


def live_quote(h: Holding, data_date: date | None) -> dict[str, Any] | None:
    """Seans içi fiyat (ADR-040): yalnızca ABD'de, günlük veriden ve elle girilenden yeniyse."""
    if h.market != "abd":
        return None
    q = realtime.quote(h.symbol)
    if not q or (data_date and q["date"] <= data_date):
        return None
    if h.price is not None and h.price_date and q["date"] < h.price_date:
        return None
    return q


def position(h: Holding, fx: Any, fx_now: float | None, cpi: Any) -> dict[str, Any]:
    hist = history(h.market, h.symbol)
    tech = technicals([r["a"] for r in hist])
    data_date = hist[-1]["d"] if hist else None
    # Elle girilen fiyatın tarihinden önceki son seans veride varsa veri kullanılır: pazar günü
    # girilen fiyat cuma kapanışından yeni değildir (20.12.2026 pazar, veri 18.12 cuma)
    use_data = bool(hist) and (
        h.price_date is None or h.price is None or data_date >= last_session(h.market, h.price_date)
    )
    live = live_quote(h, data_date)
    price_time = None
    if live:
        price, price_date, source = live["last"], live["date"], "anlık"
        price_time = live["time_ny"]
        # Günlük hareket önceki kapanışa göre; elle ya da veriyle hesaplanan değerin yerine
        tech.pop("day_chg", None)
        if live.get("prev_close"):
            tech["day_chg"] = live["last"] / live["prev_close"] - 1
    elif use_data:
        price, price_date, source = hist[-1]["c"], data_date, "veri"
    elif h.price is not None:
        price, price_date, source = h.price, h.price_date, "elle"
        tech.pop("day_chg", None)  # elle girilen fiyatın önceki günü yok
    else:
        price, price_date, source = None, None, ""
    value = h.qty * price if price is not None else None
    if value is None:
        value_usd = value_try = None
    elif h.market == "abd":
        value_usd, value_try = value, (value * fx_now if fx_now else None)
    else:
        value_try, value_usd = value, (value / fx_now if fx_now else None)
    p: dict[str, Any] = {
        "h": h,
        "symbol": h.symbol,
        "market": h.market,
        "cur": CURRENCY[h.market],
        "name": company_name(h.market, h.symbol),
        "check": symbol_check(h.market, h.symbol) if not hist else {"status": "ok"},
        "href": f"/{h.market}/{h.symbol}",
        "price": price,
        "price_date": price_date,
        "price_time": price_time,
        "source": source,
        "data_date": data_date,
        "value": value,
        "value_usd": value_usd,
        "value_try": value_try,
        "chart": chart_series(hist),
        "returns": daily_returns(hist) if len(hist) > 1 else {},
        "hist": hist,
        **tech,
    }
    if hist and hist[-1].get("c"):
        # Düzeltilmiş seviyeler bugünkü fiyat ölçeğine (bölünme ve temettü sonrası karşılaştırılabilir)
        k = hist[-1]["c"] / hist[-1]["a"]
        lv = {
            key: tech[src] * k
            for key, src in (
                ("low", "low_3m"),
                ("high", "high_3m"),
                ("prev_low", "prev_low_3m"),
                ("prev_high", "prev_high_3m"),
                ("ma200", "ma200"),
            )
            if tech.get(src)
        }
        if "low" in lv and lv["high"] > lv["low"]:
            lv["pos"] = min(max((hist[-1]["c"] - lv["low"]) / (lv["high"] - lv["low"]), 0.0), 1.0)
        p["levels"] = lv
    p["signal"] = signal(p)
    if h.cost and price is not None:
        p["pnl"] = h.qty * (price - h.cost)
        p["pnl_pct"] = price / h.cost - 1
        p["pnl_usd"] = p["pnl"] if h.market == "abd" else (p["pnl"] / fx_now if fx_now else None)
    if h.cost and h.bought and price is not None and price_date:
        p["since"] = since_returns(h, price, price_date, fx, cpi)
    return p


def since_returns(
    h: Holding, price: float, price_date: date, fx: Any, cpi: Any
) -> dict[str, float | None]:
    """Alıştan bugüne getiri üç bazda: nominal TL, TÜFE ile reel TL, dolar."""
    assert h.cost and h.bought
    fx_b = fx.at(h.bought) if fx else None
    fx_n = fx.at(price_date) if fx else None
    native = price / h.cost - 1
    if h.market == "abd":
        usd = native
        tl = (1 + native) * fx_n / fx_b - 1 if fx_b and fx_n else None
    else:
        tl = native
        usd = (1 + native) * fx_b / fx_n - 1 if fx_b and fx_n else None
    real = None
    if tl is not None and cpi:
        c0, c1 = cpi.at(h.bought), cpi.at(price_date)
        if c0 and c1:
            real = (1 + tl) / (c1 / c0) - 1
    return {"tl": tl, "real": real, "usd": usd}


def leaders(held: list[dict[str, Any]]) -> dict[str, Any]:
    """Son 12 ayda en iyi ve en zayıf pozisyon (fiyat geçmişi olanlar arasında).

    Getiri düzeltilmiş kapanıştan, hissenin kendi para biriminde; tek hisse varsa yalnızca "best".
    """
    rs = [p for p in held if p.get("ret_12m") is not None]
    if not rs:
        return {"best": None, "worst": None}
    rs.sort(key=lambda p: p["ret_12m"])

    def pick(p: dict[str, Any]) -> dict[str, Any]:
        return {"symbol": p["symbol"], "ret": p["ret_12m"], "href": p["href"]}

    return {"best": pick(rs[-1]), "worst": pick(rs[0]) if len(rs) > 1 else None}


def apply_weights(held: list[dict[str, Any]]) -> bool:
    """Ağırlık tüm portföy değeri üzerinden (tek pazarda kendi para birimi, çok pazarda USD).

    Fiyatı yalnızca elle girilen pozisyon da paydaya girer; hiç fiyatı olmayan girmez.
    Döndürür: tek pazar mı.
    """
    one_market = len({p["market"] for p in held}) <= 1
    basis = "value" if one_market else "value_usd"
    total = sum(p[basis] or 0 for p in held)
    for p in held:
        p["weight"] = (p[basis] / total) if total and p[basis] is not None else None
    return one_market


def current_weights() -> dict[tuple[str, str], float | None]:
    """Portföy sayfasındaki ağırlıklar: (pazar, sembol) -> pay.

    Claude sinyali bağlamı bunu kullanır (ADR-041): eskiden ağırlık yalnızca aynı pazarda ve
    günlük kapanışı olan hisseler arasında hesaplanıyordu; fiyat geçmişi olmayan
    pozisyonlar paydadan düşünce bir hissenin ağırlığı olduğundan çok daha yüksek görünüyordu.
    """
    pf = load()
    fx, fx_now = _fx()
    held = [position(h, fx, fx_now, None) for h in pf.holdings if h.qty > 0]
    apply_weights(held)
    return {(p["market"], p["symbol"]): p["weight"] for p in held}


def view(
    pf: Portfolio | None = None, today: date | None = None, deep: bool = False
) -> dict[str, Any]:
    """Portföy sayfası için her şey: pozisyonlar, toplamlar, dağılım ve uyarılar.

    deep: portföyün bir yıllık geçmişi ve kriz testi de hesaplanır (yalnızca portföy sayfası).
    """
    pf = pf or load()
    today = today or date.today()
    fx, fx_now = _fx()
    cpi = curves.cpi()
    rows = [position(h, fx, fx_now, cpi) for h in pf.holdings]
    ai_cards = ai_signals.cards()  # Claude tarama sinyalleri (ADR-040), yalnızca ABD
    for p in rows:
        p["ai"] = ai_cards.get(ai_signals.key(p["market"], p["symbol"]))
    held = [p for p in rows if p["h"].qty > 0]
    watch = [p for p in rows if p["h"].qty <= 0]
    # Renk, hisseye girildiği sırayla bağlanır (ağırlık sırası değişince renk değişmesin);
    # sekizden sonrası "diğer" (0) olur
    for i, p in enumerate(held, start=1):
        p["slot"] = i if i <= SLOTS else 0
    one_market = apply_weights(held)
    held.sort(key=lambda p: -(p.get("weight") or 0))
    total_usd = _sum(p["value_usd"] for p in held)
    total_try = _sum(p["value_try"] for p in held)
    # Günlük değişim yalnızca önceki kapanışı bilinen pozisyonlardan (elle girilen fiyatın önceki
    # günü yok); yüzde de aynı pozisyonların dünkü değerine göre
    moved = [p for p in held if p.get("day_chg") is not None and p["value_usd"] is not None]
    day_usd = _sum(p["value_usd"] * p["day_chg"] / (1 + p["day_chg"]) for p in moved)
    moved_usd = _sum(p["value_usd"] for p in moved)
    prev_usd = (moved_usd - day_usd) if moved_usd is not None and day_usd is not None else None
    with_cost = [p for p in held if p.get("pnl_usd") is not None]
    cost_usd = _sum(p["value_usd"] - p["pnl_usd"] for p in with_cost if p["value_usd"])
    pnl_usd = _sum(p["pnl_usd"] for p in with_cost)
    mix = [
        {"label": p["symbol"], "weight": p["weight"], "slot": p["slot"]}
        for p in held
        if p.get("weight") and p["slot"]
    ]
    other = sum(p["weight"] or 0 for p in held if not p["slot"])
    if other:
        mix.append({"label": "Diğer", "weight": other, "slot": 0})
    dates = [p["price_date"] for p in held if p["price_date"]]
    return {
        "pf": pf,
        "held": held,
        "watch": watch,
        "market": held[0]["market"] if held and one_market else "abd",
        "total_usd": total_usd,
        "total_try": total_try,
        "fx_now": fx_now,
        "day_usd": day_usd,
        "day_pct": (day_usd / prev_usd) if day_usd is not None and prev_usd else None,
        "day_n": len(moved),
        "price_note": price_note(held),
        "pnl_usd": pnl_usd,
        "pnl_pct": (pnl_usd / cost_usd) if pnl_usd is not None and cost_usd else None,
        "cost_known": len(with_cost),
        "asof": max(dates) if dates else None,
        "live_time": max((p["price_time"] for p in held if p.get("price_time")), default=None),
        "manual": [p for p in rows if p["source"] == "elle"],
        "has_since": any(p.get("since") for p in held),
        "mix": mix,
        "leaders": leaders(held),
        "alerts": alerts(pf, held, watch, today),
        "ai_weekly": ai_signals.latest_weekly(),
        "ai_any": any(p.get("ai") for p in rows),
        "analysis": analysis(held, pf.rules),
        **(_deep(held, held[0]["market"] if held and one_market else None) if deep else {}),
        "rules": pf.rules,
    }


def price_note(held: list[dict[str, Any]]) -> str | None:
    """Fiyatların tarihi ve kaynağı, ayrı ayrı: seans içi, günlük veri kapanışı, elle girilen.

    Elle girilen fiyat kapanış gibi gösterilmez (20 Aralık 2026 pazar günü elle girilen fiyat
    "20 Aralık kapanışı" yazıyordu): sembolü ve girildiği tarihle ayrıca yazılır.
    """
    n = len(held)

    def cnt(group: list[dict[str, Any]]) -> str:
        return f" ({len(group)} hisse)" if len(group) < n else ""

    parts = []
    live = [p for p in held if p["source"] == "anlık"]
    data = [p for p in held if p["source"] == "veri"]
    manual = [p for p in held if p["source"] == "elle"]
    none = [p for p in held if not p["source"]]
    if live:
        d = max(p["price_date"] for p in live)
        t = max(p["price_time"] or "" for p in live)
        parts.append(f"seans içi {_day(d)} {t} New York{cnt(live)}")
    if data:
        parts.append(f"{_day(max(p['price_date'] for p in data))} kapanışı{cnt(data)}")
    if manual:
        items = ", ".join(
            p["symbol"] + (f" ({_day(p['price_date'])})" if p["price_date"] else "") for p in manual
        )
        parts.append(f"elle girilen: {items}")
    if none:
        parts.append("fiyatı yok: " + ", ".join(p["symbol"] for p in none))
    return "; ".join(parts) or None


AYLAR = (
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
)  # fmt: skip


def _day(d: date) -> str:
    return f"{d.day} {AYLAR[d.month - 1]} {d.year}"


def _dg(x: float) -> int:
    """Küçük yüzdelerde bir ondalık (+%0 yerine +%0,4), büyüklerde tam sayı."""
    return 1 if abs(x) < 0.095 else 0


def _deep(held: list[dict[str, Any]], market: str | None) -> dict[str, Any]:
    empty: dict[str, Any] = {"history": None, "stress": [], "risk": None}
    if not market:
        return empty
    try:
        hist = pfrisk.history(held, market)
        stress = pfrisk.stress(held, market)
    except Exception:  # risk bölümü sayfayı düşürmesin
        log.exception("portföy geçmişi hesaplanamadı")
        return empty
    return {"history": hist, "stress": stress, "risk": risk_view(hist, held, market)}


def risk_view(
    h: dict[str, Any] | None, held: list[dict[str, Any]], market: str
) -> dict[str, Any] | None:
    """Geçmişin özeti: kutucuklar, tek cümlelik yorum ve kapsam notu."""
    if not h:
        return None
    m = market
    covered = [p for p in held if p["symbol"] in h["symbols"]]
    value = sum(p["value"] for p in covered if p.get("value"))
    bench = h["bench_name"].split(" (")[0]
    ret, bret = h["ret"], h.get("bench_ret")
    tiles: list[dict[str, Any]] = []
    if bret is not None:
        ahead = ret >= bret
        tiles.append(
            {
                "label": "Son bir yıl",
                "value": pct(ret, _dg(ret), sign=True),
                "verdict": "Piyasanın önünde" if ahead else "Piyasanın gerisinde",
                "tone": "pos" if ahead else "warn",
                "note": f"Aynı dönemde {bench} {pct(bret, _dg(bret), sign=True)}.",
            }
        )
    else:
        tiles.append(
            {
                "label": "Son bir yıl",
                "value": pct(ret, _dg(ret), sign=True),
                "verdict": "Piyasa verisi yok",
                "tone": "none",
                "note": f"{_day(h['start'])} ile {_day(h['end'])} arası.",
            }
        )
    dd = h["dd"]
    tiles.append(
        {
            "label": "En büyük düşüş",
            "term": "max_dd",
            "value": pct(dd, 0),
            "verdict": "Derin" if dd < -0.3 else "Orta" if dd < -0.15 else "Sınırlı",
            "tone": "neg" if dd < -0.3 else "warn" if dd < -0.15 else "pos",
            "note": f"{_day(h['peak'])} günkü en yüksek değerinden {_day(h['trough'])} günkü "
            "en düşüğüne."
            if dd < 0
            else "Dönem boyunca en yüksek değerinden düşmedi.",
        }
    )
    bad = h.get("bad_day")
    if bad is not None:
        tiles.append(
            {
                "label": "Kötü bir gün",
                "term": "bad_day",
                "value": pct(bad, 1),
                "verdict": f"≈ {money(bad * value, m, 0)}" if value else "",
                "tone": "neg" if bad < -0.04 else "warn" if bad < -0.02 else "none",
                "note": "Yaklaşık ayda bir gün, kayıp bundan büyük oldu.",
            }
        )
    beta = h.get("beta")
    if beta is not None:
        tiles.append(
            {
                "label": "Piyasaya duyarlılık",
                "term": "beta",
                "value": _num(beta, 2),
                "verdict": "Piyasadan sert oynuyor"
                if beta > 1.2
                else "Piyasa kadar oynuyor"
                if beta > 0.8
                else "Piyasadan sakin",
                "tone": "warn" if beta > 1.2 else "none" if beta > 0.8 else "pos",
                "note": f"{bench} %1 oynadığında portföy ortalama %{_num(beta, 1)} oynadı.",
            }
        )
    parts = []
    if bret is not None:
        diff = ret - bret
        parts.append(
            f"Bugünkü adetlerle tutulsaydı bu hisseler son bir yılda {pct(ret, _dg(ret), sign=True)} "
            f"değişirdi; aynı dönemde {bench} {pct(bret, _dg(bret), sign=True)}. "
            + (
                f"Piyasanın {_num(abs(diff) * 100, _dg(diff))} puan "
                f"{'önünde' if diff >= 0 else 'gerisinde'} kaldı."
            )
        )
    if dd < -0.15:
        parts.append(
            f"Yol sarsıntılıydı: en yüksekten en düşüğe {pct(dd, 0)} düştü"
            + f" ({money(h['dd_amount'], m, 0)})"
            + "."
        )
    if h.get("vol") is not None:
        parts.append(
            f"Yıllık oynaklık {pct(h['vol'], 0)}; borsanın genelinde çoğunlukla %15–25 olur."
        )
    missing = [p["symbol"] for p in held if p["symbol"] not in h["symbols"] and p.get("weight")]
    note = f"Hesap portföyün {ek(pct(h['coverage'], 0), belirtme=True)} kapsıyor ({_names(h['symbols'])})."
    if missing:
        note += f" {_names(missing)} için bir yıllık fiyat geçmişi yok."
    return {"tiles": tiles, "text": " ".join(parts), "note": note}


def _sum(values: Any) -> float | None:
    vals = [v for v in values if v is not None]
    return sum(vals) if vals else None


# ------------------------------------------------------------------ uyarılar
def _alert(
    tone: str, symbol: str | None, title: str, text: str, rule: str, event: str | None = None
) -> dict[str, Any]:
    # event: tek seferlik olayın günü (bildirimde aynı olay bir kez gönderilir, ertesi günkü yeniden)
    return {
        "tone": tone,
        "symbol": symbol,
        "title": title,
        "text": text,
        "rule": rule,
        "event": event,
    }


def alerts(
    pf: Portfolio, held: list[dict[str, Any]], watch: list[dict[str, Any]], today: date
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    rules = pf.rules
    for p in held + watch:
        h, s, price = p["h"], p["symbol"], p["price"]
        m = p["market"]
        if price is None:
            out.append(
                _alert(
                    "warn",
                    s,
                    f"{s}: fiyat yok",
                    "Bu sembol için fiyat verisi yok ve elle bir fiyat da girilmedi; değeri "
                    "hesaplanamıyor. Düzenle sayfasından son fiyatı girebilirsin.",
                    "Veri",
                )
            )
            continue
        # Kullanıcının kendi kuralları
        if h.stop and h.qty > 0:
            if price <= h.stop:
                out.append(
                    _alert(
                        "neg",
                        s,
                        f"{s} zarar-kes seviyesinin altında",
                        f"Son fiyat {money(price, m)}, senin belirlediğin seviye "
                        f"{money(h.stop, m)}. Kendi kuralın, zarar büyümeden satmayı düşünmekti.",
                        "Zarar-kes (senin kuralın)",
                    )
                )
            elif price <= h.stop * 1.05:
                out.append(
                    _alert(
                        "warn",
                        s,
                        f"{s} zarar-kes seviyesine yaklaştı",
                        f"Son fiyat {money(price, m)}, seviye {money(h.stop, m)} "
                        f"({pct(h.stop / price - 1)} aşağıda).",
                        "Zarar-kes (senin kuralın)",
                    )
                )
        if h.target and price >= h.target:
            out.append(
                _alert(
                    "pos",
                    s,
                    f"{s} hedef fiyata ulaştı",
                    f"Son fiyat {money(price, m)}, hedefin {money(h.target, m)}. Kendi kuralın, bu "
                    "noktada kârı almayı ya da hedefi yükseltmeyi düşünmekti.",
                    "Hedef fiyat (senin kuralın)",
                )
            )
        if h.buy and price <= h.buy:
            out.append(
                _alert(
                    "pos",
                    s,
                    f"{s} alım seviyene indi",
                    f"Son fiyat {money(price, m)}, senin alım seviyen {money(h.buy, m)}.",
                    "Alım seviyesi (senin kuralın)",
                )
            )
        w = p.get("weight")
        if w is not None and w > rules["max_weight"] and len(held) > 1:
            out.append(
                _alert(
                    "warn",
                    s,
                    f"{s} portföyün {ek(pct(w, 0))}",
                    f"Tek hisse için sınırın {pct(rules['max_weight'], 0)}. Bu hisse %30 düşerse "
                    f"portföy tek başına bu yüzden yaklaşık {pct(w * 0.3, 0)} değer kaybeder.",
                    "Tek hisse sınırı (senin kuralın)",
                )
            )
        # Fiyat geçmişinden okunan durumlar
        if p.get("cross") == -1:
            out.append(
                _alert(
                    "neg",
                    s,
                    f"{s} son 200 günün ortalamasının altına indi",
                    f"Fiyat ortalamanın {pct(-p['dist_ma200'])} altında. Uzun süren yükselişin "
                    "zayıfladığına işaret sayılır; tek başına kesin değildir.",
                    "200 günlük ortalama",
                )
            )
        elif p.get("cross") == 1:
            out.append(
                _alert(
                    "pos",
                    s,
                    f"{s} son 200 günün ortalamasının üstüne çıktı",
                    f"Fiyat ortalamanın {pct(p['dist_ma200'])} üstünde. Gidişatın "
                    "güçlendiğine işaret sayılır; tek başına kesin değildir.",
                    "200 günlük ortalama",
                )
            )
        fh = p.get("from_high")
        if fh is not None and fh <= -rules["drawdown"]:
            out.append(
                _alert(
                    "warn",
                    s,
                    f"{s} zirvesinin {pct(-fh, 0)} altında",
                    f"Son bir yılın en yüksek fiyatı {money(p['high_52w'], m)} idi (temettü ve "
                    f"bölünmeye göre düzeltilmiş); son fiyat bunun {pct(-fh)} altında.",
                    "Zirveden düşüş",
                )
            )
        elif p.get("at_high"):
            out.append(
                _alert(
                    "pos",
                    s,
                    f"{s} son bir yılın zirvesinde",
                    "Son günün fiyatı, son bir yılın en yükseği.",
                    "52 haftalık zirve",
                )
            )
        br = p.get("break_3m") if "prev_low" in p.get("levels", {}) else 0
        if br == -1:
            out.append(
                _alert(
                    "neg",
                    s,
                    f"{s} son 3 ayın en düşüğüne indi",
                    f"Son fiyat {money(p['hist'][-1]['c'], m)}; önceki 3 ayın en "
                    f"düşüğü {money(p['levels']['prev_low'], m)} idi. Düşüşün sürebileceğine "
                    "işaret sayılır; tek başına kesin değildir.",
                    "3 aylık kırılım",
                )
            )
        elif br == 1:
            out.append(
                _alert(
                    "pos",
                    s,
                    f"{s} son 3 ayın zirvesine çıktı",
                    f"Son fiyat {money(p['hist'][-1]['c'], m)}; önceki 3 ayın en "
                    f"yükseği {money(p['levels']['prev_high'], m)} idi. Yükselişin sürebileceğine "
                    "işaret sayılır; tek başına kesin değildir.",
                    "3 aylık kırılım",
                )
            )
        d = p.get("day_chg")
        if d is not None and abs(d) >= rules["move"]:
            out.append(
                _alert(
                    "pos" if d > 0 else "neg",
                    s,
                    f"{s} son işlem gününde {pct(d, sign=True)}",
                    f"Bir günde {pct(rules['move'], 0)} eşiğinden fazla oynadı "
                    f"({p['price_date'].strftime('%d.%m.%Y') if p['price_date'] else ''}"
                    f"{', seans içi ' + p['price_time'] + ' New York' if p.get('price_time') else ''}).",
                    "Sert günlük hareket",
                    p["price_date"].isoformat() if p["price_date"] else None,
                )
            )
        if (
            p["source"] == "elle"
            and p["price_date"]
            and (today - p["price_date"]).days > STALE_DAYS
        ):
            out.append(
                _alert(
                    "warn",
                    s,
                    f"{s} fiyatı {(today - p['price_date']).days} gün önce girildi",
                    "Bu sembolün fiyat verisi yok; değer elle girilen eski fiyatla hesaplanıyor.",
                    "Veri",
                )
            )
    out += ai_alerts(held + watch, today)
    # Portföy geneli
    if held and all(p["market"] == "abd" for p in held):
        out.append(
            _alert(
                "info",
                None,
                "Portföyün tamamı dolar cinsinden",
                "TL olarak sonucun kura da bağlı: dolar enflasyondan yavaş yükselirse, hisseler "
                "yerinde saysa bile paranın Türkiye'deki alım gücü azalır.",
                "Para birimi",
            )
        )
    without = [p["symbol"] for p in held if not (p["h"].stop or p["h"].target)]
    if without:
        out.append(
            _alert(
                "info",
                None,
                "Zarar-kes ve hedef girilmemiş",
                f"{', '.join(without)} için kural yok. Seviyeleri girersen fiyat oraya geldiğinde "
                "burada uyarı görürsün.",
                "Kurallar",
            )
        )
    out.sort(key=lambda a: TONE_ORDER[a["tone"]])
    return out


def ai_alerts(rows: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Claude tarama sinyali (ADR-040): sinyal değişti ya da fiyat tetik seviyesini geçti."""
    out = []
    for p in rows:
        c, price = p.get("ai"), p.get("price")
        if not c or price is None:
            continue
        s, m, d0 = p["symbol"], p["market"], c.get("as_of_date")
        if c["changed"] and d0 and (today - d0).days <= ai_signals.FRESH_DAYS:
            out.append(
                _alert(
                    c["tone"],
                    s,
                    f"{s}: Claude tarama sinyali {c['previous']} → {c['signal']}",
                    f"{c.get('summary') or ''} ({c['model_name']}, {_day(d0)} verisi; "
                    f"{ai_signals.NOTE.lower()})",
                    "Claude sinyali",
                    event=str(c.get("as_of")),
                )
            )
        # Tetik yalnızca sinyalden sonraki fiyatla değerlendirilir
        if not d0 or not p.get("price_date") or p["price_date"] <= d0:
            continue
        for t in ai_signals.crossed(c, price):
            yon = "altına indi" if t["direction"] == "altına" else "üstüne çıktı"
            out.append(
                _alert(
                    "warn",
                    s,
                    f"{s} Claude tetik seviyesinin {yon} ({money(t['price'], m)})",
                    f"Son fiyat {money(price, m)}. {_day(d0)} sinyalinde ({c['signal']}) bu "
                    f"seviyede önerilen: {t['action']}. {t.get('note') or ''}".strip(),
                    "Claude tetik seviyesi",
                    event=f"{c.get('as_of')} {t['direction']} {t['price']}",
                )
            )
    return out


def main() -> None:
    """Uyarıları metin olarak yazar (konteynerde): python -m app.portfolio [--derin]"""
    logging.basicConfig(level=logging.WARNING)
    v = view()
    print(f"Toplam: {_num(v['total_usd'])} $  ({_num(v['total_try'], 0)} TL)")
    for p in v["held"]:
        print(
            f"  {p['symbol']:6} {_num(p['h'].qty, 4):>14} x {_num(p['price']):>10} "
            f"= {_num(p['value']):>12}  {pct(p.get('weight'), 1):>7}  [{p['source']}]"
        )
    for a in v["alerts"]:
        print(f"[{a['tone']}] {a['title']}: {a['text']}")
    if "--derin" in sys.argv:
        d = _deep(v["held"], v["market"] if len({p["market"] for p in v["held"]}) == 1 else None)
        if d["risk"]:
            print("Geçmiş:", d["risk"]["text"])
            print(" ", d["risk"]["note"])
            for t in d["risk"]["tiles"]:
                print(f"  {t['label']}: {t['value']} ({t['verdict']})")
        for c in d["stress"]:
            print(
                f"  {c['name']}: {pct(c['ret'], 0, sign=True)} / piyasa "
                f"{pct(c['bench'], 0, sign=True)}, kapsam {pct(c['coverage'], 0)}, "
                f"en kötü {c['worst']} {pct(c['worst_ret'], 0, sign=True)}"
            )


if __name__ == "__main__":
    main()
