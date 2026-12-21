"""Seans içi anlık ABD fiyatları: Tiingo IEX (ADR-040).

`GET https://api.tiingo.com/iex` tek istekte bütün ABD sembolleri için Tiingo'nun son fiyatını
verir (`tngoLast`: IEX'teki son işlem ya da Tiingo'nun uygun gördüğü alış/satış ortası; `last`
IEX yetkisi olmadan boştur). Belge: https://www.tiingo.com/documentation/iex (2.6.2). Belgede
çoklu sembol parametresi yok; sembol başına istek ücretsiz planın saatte 50 istek sınırını aşardı.
Anahtar `Authorization: Token ...` başlığında gider, URL'de görünmez.

- Yalnızca NYSE normal seansında çekilir (09:30-16:00 New York, yarım günlerde 13:00; hafta sonu
  ve borsa tatillerinde hiç). En sık REALTIME_INTERVAL_MIN dakikada bir.
- Önbellek `realtime.json` yalnızca istenen sembolleri (portföydeki ABD hisseleri) tutar.
- Ücretsiz planın aylık 1 GB'ı için indirilen bayt `realtime_usage.json`'da sayılır; ay içinde
  REALTIME_MONTHLY_MB aşılırsa ay sonuna kadar çekilmez. Tiingo'nun sıkıştırılmış mı açılmış mı
  boyutu saydığı belgede yazmıyor: ikisi de kaydedilir, kota sıkıştırılmış (ağdan inen) bayta
  bakar; ilk günlerde `--durum` ile ölçülüp gerekirse sıklık değiştirilir.

Konteynerde:  python -m app.realtime          seans açıksa çeker, yeni uyarıları bildirir, Claude
                                              sinyalinin tetiği aşıldıysa yeniden değerlendirir
              python -m app.realtime --durum  önbellek ve aylık kullanım
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from . import config

log = logging.getLogger(__name__)

URL = "https://api.tiingo.com/iex"
CACHE = "realtime.json"
USAGE = "realtime_usage.json"
NY = ZoneInfo("America/New_York")
OPEN, CLOSE, EARLY_CLOSE = time(9, 30), time(16, 0), time(13, 0)


# ------------------------------------------------------------------ seans takvimi
def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """Ayın n. haftanın günü (n=-1 son); weekday: pazartesi 0."""
    if n > 0:
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    d = nxt - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _easter(year: int) -> date:
    """Batı Paskalyası (anonim Gregoryen hesap)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month = (h + m - 7 * n + 114) // 31
    day = (h + m - 7 * n + 114) % 31 + 1
    return date(year, month, day)


def _observed(d: date) -> date:
    """Cumartesiye düşen tatil cumaya, pazara düşen pazartesiye kayar."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


@lru_cache(maxsize=8)
def holidays(year: int) -> frozenset[date]:
    """NYSE'nin tam gün kapalı olduğu günler (kurallı; olağanüstü kapanışlar dahil değil)."""
    days = {
        _nth_weekday(year, 1, 0, 3),  # Martin Luther King Jr. Day
        _nth_weekday(year, 2, 0, 3),  # Washington's Birthday
        _easter(year) - timedelta(days=2),  # Good Friday
        _nth_weekday(year, 5, 0, -1),  # Memorial Day
        _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),  # Labor Day
        _nth_weekday(year, 11, 3, 4),  # Thanksgiving
        _observed(date(year, 12, 25)),
    }
    if year >= 2022:
        days.add(_observed(date(year, 6, 19)))  # Juneteenth
    # Yılbaşı cumartesiye düşerse önceki cuma (yıl sonu) açık kalır
    if date(year, 1, 1).weekday() != 5:
        days.add(_observed(date(year, 1, 1)))
    return frozenset(days)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays(d.year)


def close_time(d: date) -> time:
    """Yarım günler: 3 Temmuz, Şükran Günü'nün ertesi, Noel arifesi (iş günüyse) 13:00."""
    half = {
        _nth_weekday(d.year, 11, 3, 4) + timedelta(days=1),
        date(d.year, 12, 24),
        date(d.year, 7, 3),
    }
    return EARLY_CLOSE if d in half else CLOSE


def is_open(now: datetime) -> bool:
    """NYSE normal seansı açık mı (now saat dilimli olmalı)."""
    local = now.astimezone(NY)
    d = local.date()
    return is_trading_day(d) and OPEN <= local.time() < close_time(d)


# ------------------------------------------------------------------ dosyalar
def _read(name: str, default: Any) -> Any:
    try:
        return json.loads((config.DATA_DIR / name).read_text())
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        log.exception("okunamadı: %s", name)
        return default


def _write(name: str, data: Any) -> None:
    p = config.DATA_DIR / name
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    tmp.chmod(0o600)
    tmp.replace(p)


# ------------------------------------------------------------------ ayrıştırma
def norm(symbol: str) -> str:
    """Tiingo 'brk-b' ve site 'BRK.B' aynı anahtara: 'BRK.B'."""
    return str(symbol or "").strip().upper().replace("-", ".")


_FRACTION = re.compile(r"(\.\d{6})\d+")


def parse_ts(text: Any) -> datetime | None:
    """ISO zaman damgası (nanosaniyeli ve 'Z' sonlu olabilir) -> saat dilimli datetime."""
    if not text:
        return None
    s = _FRACTION.sub(r"\1", str(text).strip()).replace("Z", "+00:00")
    try:
        t = datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _pos(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def parse(payload: Any, wanted: set[str]) -> dict[str, dict[str, Any]]:
    """IEX yanıtından istenen sembollerin son fiyatı, önceki kapanışı ve zamanı."""
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(payload, list):
        return out
    for row in payload:
        if not isinstance(row, dict):
            continue
        sym = norm(row.get("ticker"))
        if sym not in wanted:
            continue
        last = _pos(row.get("tngoLast")) or _pos(row.get("last"))
        ts = parse_ts(row.get("timestamp"))
        if last is None or ts is None:
            continue
        out[sym] = {
            "last": last,
            "prev_close": _pos(row.get("prevClose")),
            "open": _pos(row.get("open")),
            "high": _pos(row.get("high")),
            "low": _pos(row.get("low")),
            "ts": ts.isoformat(),
            "date": ts.astimezone(NY).date().isoformat(),
        }
    return out


# ------------------------------------------------------------------ çekme
def _usage(now: datetime) -> dict[str, Any]:
    month = now.astimezone(NY).strftime("%Y-%m")
    u = _read(USAGE, {})
    if not isinstance(u, dict) or u.get("month") != month:
        u = {"month": month, "requests": 0, "wire_bytes": 0, "bytes": 0}
    return u


def fetch(
    symbols: Iterable[str],
    now: datetime | None = None,
    client: httpx.Client | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Seans açıksa ve önbellek eskidiyse tek istekle çeker; ne yaptığını döndürür."""
    now = now or datetime.now(UTC)
    wanted = {norm(s) for s in symbols if s}
    if not config.TIINGO_API_KEY:
        return {"status": "anahtar yok"}
    if not wanted:
        return {"status": "sembol yok"}
    if not force and not is_open(now):
        return {"status": "seans kapalı"}
    cache = _read(CACHE, {})
    last = parse_ts(cache.get("fetched_at")) if isinstance(cache, dict) else None
    if not force and last and now - last < timedelta(minutes=config.REALTIME_INTERVAL_MIN - 0.5):
        return {"status": "taze"}
    usage = _usage(now)
    if usage["wire_bytes"] >= config.REALTIME_MONTHLY_MB * 1e6:
        return {"status": "aylık kota", **usage}
    own = client is None
    client = client or httpx.Client(timeout=30)
    try:
        resp = client.get(
            URL,
            headers={
                "Authorization": f"Token {config.TIINGO_API_KEY}",
                "User-Agent": config.USER_AGENT,
                "Accept-Encoding": "gzip",
            },
        )
        resp.raise_for_status()
        payload = resp.json()
    finally:
        if own:
            client.close()
    usage["requests"] += 1
    usage["wire_bytes"] += resp.num_bytes_downloaded
    usage["bytes"] += len(resp.content)
    _write(USAGE, usage)
    prices = parse(payload, wanted)
    old = cache.get("prices", {}) if isinstance(cache, dict) else {}
    # Bu çekimde gelmeyen sembolün önceki fiyatı korunur (zamanıyla birlikte)
    merged = {s: q for s, q in old.items() if s in wanted} | prices
    _write(CACHE, {"fetched_at": now.isoformat(timespec="seconds"), "prices": merged})
    return {"status": "çekildi", "symbols": len(prices), "missing": sorted(wanted - set(prices))}


# ------------------------------------------------------------------ okuma
def quotes() -> dict[str, dict[str, Any]]:
    cache = _read(CACHE, {})
    prices = cache.get("prices") if isinstance(cache, dict) else None
    return prices if isinstance(prices, dict) else {}


def quote(symbol: str) -> dict[str, Any] | None:
    """Önbellekteki son anlık fiyat: last, prev_close, ts (saat dilimli), date (New York günü)."""
    q = quotes().get(norm(symbol))
    if not isinstance(q, dict) or not _pos(q.get("last")):
        return None
    ts = parse_ts(q.get("ts"))
    if ts is None:
        return None
    return {
        **q,
        "ts": ts,
        "date": ts.astimezone(NY).date(),
        "time_ny": ts.astimezone(NY).strftime("%H:%M"),
    }


def status() -> dict[str, Any]:
    cache = _read(CACHE, {})
    return {
        "configured": bool(config.TIINGO_API_KEY),
        "open_now": is_open(datetime.now(UTC)),
        "fetched_at": cache.get("fetched_at") if isinstance(cache, dict) else None,
        "symbols": sorted(quotes()),
        "usage": _usage(datetime.now(UTC)),
    }


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser(description="Seans içi ABD fiyatları (Tiingo IEX)")
    ap.add_argument("--durum", action="store_true", help="önbellek ve aylık kullanımı yaz")
    args = ap.parse_args()
    if args.durum:
        print(json.dumps(status(), ensure_ascii=False, indent=1))
        return
    from . import notify, portfolio

    symbols = [h.symbol for h in portfolio.load().holdings if h.market == "abd"]
    try:
        out = fetch(symbols)
    except httpx.HTTPError as e:
        # Anahtar ya da istek ayrıntısı yazılmaz; yalnızca durum
        code = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None
        print({"status": "hata", "http": code, "type": type(e).__name__})
        raise SystemExit(1) from None
    print(out)
    if out["status"] == "çekildi":
        print(notify.run())
        # Portföy hissesi son Claude sinyalinin tetik seviyesini geçtiyse yeniden değerlendirme
        # (ADR-040; anahtar ya da bütçe yoksa hiçbir şey yapmaz)
        from . import ai_signals

        try:
            looked = ai_signals.relook_due()
        except Exception as e:  # fiyat ve bildirim işini bozmasın; ayrıntı (anahtar) yazılmaz
            print({"ai": "hata", "type": type(e).__name__})
        else:
            if looked:
                print({"ai": looked})
                print(notify.run())  # sinyal değiştiyse bildirilir


if __name__ == "__main__":
    main()
