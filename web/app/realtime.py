"""Seans içi anlık ABD fiyatları: Tiingo IEX (ADR-040, ADR-041).

`GET https://api.tiingo.com/iex/?tickers=aapl,brk-b,...` tek istekte istenen bütün sembollerin
Tiingo son fiyatını verir (`tngoLast`: IEX'teki son işlem ya da Tiingo'nun uygun gördüğü
alış/satış ortası; `last` IEX yetkisi olmadan boştur). Belge:
https://www.tiingo.com/documentation/iex (çoklu sembol `tickers` parametresiyle). Eskiden
parametresiz uç (bütün ABD) kullanılıyordu: yanıt büyük, aylık farklı sembol sayımı belirsizdi.
Anahtar `Authorization: Token ...` başlığında gider, URL'de görünmez.

Kota (ücretsiz plan: saatte 50, günde 1000 istek, ayda 500 farklı sembol) ingest'teki Tiingo
geçmiş işiyle ortaktır. Geçmiş işi saatte 40 istek ve ayda 400 sembol kullanır, seansta durur;
site kalan payla sınırlanır (`realtime_usage.json`'da sayılır):
- saatte REALTIME_MAX_PER_HOUR (10), günde REALTIME_MAX_PER_DAY (150) istek; portföy fiyat
  geçmişi (pfhistory) de aynı sayaçtan düşer,
- ayda REALTIME_MAX_SYMBOLS (80) farklı sembol: önce portföy ve izleme listesi, sonra Radar'daki
  ABD hisseleri, sonra ABD listesinin başı (REALTIME_LIST_SYMBOLS); dolunca yeni sembol eklenmez,
- 429 (ya da "allocation" hatası) gelince Retry-After kadar, yoksa saat dönene kadar istek yok,
- aylık REALTIME_MONTHLY_MB indirme sınırı.

- Yalnızca NYSE normal seansında çekilir (09:30-16:00 New York, yarım günlerde 13:00; hafta sonu
  ve borsa tatillerinde hiç). En sık REALTIME_INTERVAL_MIN dakikada bir. Takvimde olmayan
  olağanüstü kapanışta (ör. ulusal yas günü) gelen bütün fiyatlar önceki güne aitse o gün bir daha
  istek atılmaz.
- Önbellek `realtime.json` yalnızca istenen sembolleri tutar.

Konteynerde:  python -m app.realtime          seans açıksa çeker, yeni uyarıları bildirir, Claude
                                              sinyalinin tetiği aşıldıysa yeniden değerlendirir;
                                              portföy hissesinin fiyat geçmişi eksikse tamamlar
              python -m app.realtime --durum  önbellek ve kullanım sayaçları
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

URL = "https://api.tiingo.com/iex/"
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


# ------------------------------------------------------------------ kota
def tiingo_ticker(symbol: str) -> str:
    """Site 'BRK.B' -> Tiingo 'brk-b'."""
    return norm(symbol).replace(".", "-").lower()


def _usage(now: datetime) -> dict[str, Any]:
    """Ay, saat ve gün sayaçları (saat UTC, gün New York); dönem değişince sıfırlanır."""
    month = now.astimezone(NY).strftime("%Y-%m")
    u = _read(USAGE, {})
    if not isinstance(u, dict) or u.get("month") != month:
        u = {"month": month, "requests": 0, "wire_bytes": 0, "bytes": 0}
    hour = now.astimezone(UTC).strftime("%Y-%m-%dT%H")
    day = now.astimezone(NY).date().isoformat()
    if u.get("hour") != hour:
        u["hour"], u["hour_requests"] = hour, 0
    if u.get("day") != day:
        u["day"], u["day_requests"] = day, 0
    if not isinstance(u.get("symbols"), list):
        u["symbols"] = []
    return u


def requests_left(usage: dict[str, Any]) -> int:
    return max(
        0,
        min(
            config.REALTIME_MAX_PER_HOUR - int(usage.get("hour_requests") or 0),
            config.REALTIME_MAX_PER_DAY - int(usage.get("day_requests") or 0),
        ),
    )


def blocked(usage: dict[str, Any], now: datetime) -> bool:
    until = parse_ts(usage.get("blocked_until"))
    return bool(until and now < until)


def count(usage: dict[str, Any], resp: httpx.Response) -> None:
    for k in ("requests", "hour_requests", "day_requests"):
        usage[k] = int(usage.get(k) or 0) + 1
    usage["wire_bytes"] = int(usage.get("wire_bytes") or 0) + resp.num_bytes_downloaded
    usage["bytes"] = int(usage.get("bytes") or 0) + len(resp.content)


def admit(symbols: Iterable[str], usage: dict[str, Any]) -> list[str]:
    """Aylık farklı sembol payı: bu ay istenmiş olanlar her zaman, yeniler pay dolana kadar.

    Sıra önceliktir (portföy önce); pay dolunca listenin sonundakiler bu ay anlık fiyat almaz.
    """
    known = list(dict.fromkeys(usage.get("symbols") or []))
    seen = set(known)
    out = []
    for s in dict.fromkeys(norm(x) for x in symbols if x):
        if s in seen:
            out.append(s)
        elif len(seen) < config.REALTIME_MAX_SYMBOLS:
            seen.add(s)
            known.append(s)
            out.append(s)
    usage["symbols"] = known
    return out


def is_rate_limited(resp: httpx.Response, payload: Any = None) -> bool:
    """429 ya da Tiingo'nun gövdede verdiği kota hatası ("... request allocation ...")."""
    if resp.status_code == 429:
        return True
    detail = payload.get("detail") if isinstance(payload, dict) else None
    return isinstance(detail, str) and bool(
        re.search(r"allocation|rate limit|too many", detail, re.I)
    )


def note_rate_limit(usage: dict[str, Any], resp: httpx.Response, now: datetime) -> str:
    """Retry-After (saniye) kadar, yoksa saat dönene kadar istek atılmaz."""
    retry = str(resp.headers.get("Retry-After") or "").strip()
    if retry.isdigit():
        until = now + timedelta(seconds=int(retry))
    else:
        until = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(
            hours=1, minutes=1
        )
    usage["blocked_until"] = until.astimezone(UTC).isoformat(timespec="seconds")
    usage["rate_limited"] = int(usage.get("rate_limited") or 0) + 1
    return usage["blocked_until"]


def tiingo_headers() -> dict[str, str]:
    return {
        "Authorization": f"Token {config.TIINGO_API_KEY}",
        "User-Agent": config.USER_AGENT,
        "Accept-Encoding": "gzip",
    }


# ------------------------------------------------------------------ çekme
def fetch(
    symbols: Iterable[str],
    now: datetime | None = None,
    client: httpx.Client | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Seans açıksa ve önbellek eskidiyse istenen sembolleri tek istekle çeker.

    `symbols` öncelik sırasıyla verilir (aylık sembol payı dolarsa sondakiler düşer).
    Ne yaptığını döndürür; 429 hata değil durumdur (sonraki çalıştırmalar bekler).
    """
    now = now or datetime.now(UTC)
    if not config.TIINGO_API_KEY:
        return {"status": "anahtar yok"}
    symbols = list(dict.fromkeys(norm(s) for s in symbols if s))
    if not symbols:
        return {"status": "sembol yok"}
    if not force and not is_open(now):
        return {"status": "seans kapalı"}
    usage = _usage(now)
    today = now.astimezone(NY).date()
    if not force and usage.get("closed_day") == today.isoformat():
        return {"status": "bugün işlem yok"}
    cache = _read(CACHE, {})
    last = parse_ts(cache.get("fetched_at")) if isinstance(cache, dict) else None
    if not force and last and now - last < timedelta(minutes=config.REALTIME_INTERVAL_MIN - 0.5):
        return {"status": "taze"}
    if usage["wire_bytes"] >= config.REALTIME_MONTHLY_MB * 1e6:
        return {"status": "aylık kota", **usage}
    if blocked(usage, now):
        return {"status": "hız sınırı", "until": usage["blocked_until"]}
    if requests_left(usage) < 1:
        return {"status": "saatlik/günlük pay doldu", "hour": usage["hour_requests"]}
    wanted = admit(symbols, usage)
    if not wanted:
        _write(USAGE, usage)
        return {"status": "aylık sembol payı doldu"}
    own = client is None
    client = client or httpx.Client(timeout=30)
    try:
        resp = client.get(
            URL,
            params={"tickers": ",".join(tiingo_ticker(s) for s in wanted)},
            headers=tiingo_headers(),
        )
        count(usage, resp)
        payload = None if resp.status_code == 429 else _json(resp)
        if is_rate_limited(resp, payload):
            until = note_rate_limit(usage, resp, now)
            _write(USAGE, usage)
            return {"status": "hız sınırı", "until": until}
        _write(USAGE, usage)
        resp.raise_for_status()
    finally:
        if own:
            client.close()
    prices = parse(payload, set(wanted))
    # Takvimde olmayan kapanış: seans başlayalı yarım saat olduğu halde gelen bütün fiyatlar
    # önceki günün; bugün bir daha istek atılmaz
    local = now.astimezone(NY)
    if (
        prices
        and local.time() >= time(10, 0)
        and all(q["date"] < today.isoformat() for q in prices.values())
    ):
        usage["closed_day"] = today.isoformat()
        _write(USAGE, usage)
    old = cache.get("prices", {}) if isinstance(cache, dict) else {}
    # Bu çekimde gelmeyen sembolün önceki fiyatı korunur (zamanıyla birlikte)
    merged = {s: q for s, q in old.items() if s in symbols} | prices
    _write(CACHE, {"fetched_at": now.isoformat(timespec="seconds"), "prices": merged})
    out: dict[str, Any] = {
        "status": "çekildi",
        "symbols": len(prices),
        "missing": sorted(set(wanted) - set(prices)),
    }
    if dropped := sorted(set(symbols) - set(wanted)):
        out["over_symbol_quota"] = dropped
    if usage.get("closed_day") == today.isoformat():
        out["closed_day"] = True
    return out


def _json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return None


def watch_symbols() -> list[str]:
    """Anlık fiyatı izlenen ABD sembolleri, öncelik sırasıyla: portföy (izlenenler dahil) ve
    WATCHLIST_US, Radar'daki ABD hisseleri, ABD listesinin başı."""
    from . import db, portfolio

    syms = [h.symbol for h in portfolio.load().holdings if h.market == "abd"]
    syms += watchlist()
    if db.has("opportunities"):
        syms += [
            r["symbol"]
            for r in db.rows(
                "SELECT symbol FROM opportunities WHERE market = 'ABD' ORDER BY rank NULLS LAST"
            )
        ]
    if config.REALTIME_LIST_SYMBOLS > 0 and db.has("us_screen"):
        syms += [
            r["ticker"]
            for r in db.rows(
                "SELECT ticker FROM us_screen WHERE rank IS NOT NULL ORDER BY rank LIMIT ?",
                [config.REALTIME_LIST_SYMBOLS],
            )
        ]
    return list(dict.fromkeys(norm(s) for s in syms if s))


def watchlist() -> list[str]:
    """WATCHLIST_US (isteğe bağlı, ingest'teki ile aynı biçim: virgül/boşlukla ayrılmış)."""
    out = []
    for tok in re.split(r"[\s,;]+", config.WATCHLIST_US or ""):
        t = norm(tok)
        if t and re.fullmatch(r"[A-Z][A-Z0-9.]{0,9}", t):
            out.append(t)
    return list(dict.fromkeys(out))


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


def fresh(symbols: Iterable[str], after: date | None) -> dict[str, dict[str, Any]]:
    """Günlük verinin son gününden (after) yeni anlık fiyatlar: sembol -> quote (+ değişim)."""
    out = {}
    for s in symbols:
        q = quote(s)
        if q and (after is None or q["date"] > after):
            prev = q.get("prev_close")
            out[norm(s)] = {**q, "chg": (q["last"] / prev - 1) if prev else None}
    return out


def status() -> dict[str, Any]:
    cache = _read(CACHE, {})
    now = datetime.now(UTC)
    usage = _usage(now)
    return {
        "configured": bool(config.TIINGO_API_KEY),
        "open_now": is_open(now),
        "fetched_at": cache.get("fetched_at") if isinstance(cache, dict) else None,
        "symbols": sorted(quotes()),
        "usage": {k: v for k, v in usage.items() if k != "symbols"},
        "month_symbols": len(usage.get("symbols") or []),
        "requests_left": requests_left(usage),
    }


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser(description="Seans içi ABD fiyatları (Tiingo IEX)")
    ap.add_argument("--durum", action="store_true", help="önbellek ve aylık kullanımı yaz")
    args = ap.parse_args()
    if args.durum:
        print(json.dumps(status(), ensure_ascii=False, indent=1))
        return
    from . import notify, pfhistory

    try:
        out = fetch(watch_symbols())
    except httpx.HTTPError as e:
        # Anahtar ya da istek ayrıntısı yazılmaz; yalnızca durum
        code = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None
        print({"status": "hata", "http": code, "type": type(e).__name__})
        raise SystemExit(1) from None
    print(out)
    # Portföy ve izleme listesindeki ABD hisselerinin eksik fiyat geçmişi (aynı kota sayacından)
    try:
        print({"pfhistory": pfhistory.refresh()})
    except Exception as e:  # anlık fiyat işini bozmasın; ayrıntı (anahtar) yazılmaz
        print({"pfhistory": "hata", "type": type(e).__name__})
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
