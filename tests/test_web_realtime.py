"""Seans içi fiyatlar (Tiingo IEX): takvim, ayrıştırma, kota ve portföye bağlanma (ağa çıkmadan)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import httpx
import pytest
import webdata
from app import config, portfolio, realtime


def ny(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=realtime.NY)


# ----------------------------------------------------------------- seans takvimi
def test_nyse_holidays_follow_the_rules():
    h26, h27 = realtime.holidays(2026), realtime.holidays(2027)
    assert {
        date(2026, 1, 1),
        date(2026, 1, 19),
        date(2026, 2, 16),
        date(2026, 4, 3),  # Good Friday
        date(2026, 5, 25),
        date(2026, 6, 19),
        date(2026, 7, 3),  # 4 Temmuz cumartesi: cuma kapalı
        date(2026, 9, 7),
        date(2026, 11, 26),
        date(2026, 12, 25),
    } == set(h26)
    assert date(2027, 3, 26) in h27  # Good Friday
    assert date(2027, 6, 18) in h27 and date(2027, 7, 5) in h27  # cumartesi/pazar kayması
    assert date(2027, 12, 24) in h27  # Noel cumartesi: cuma kapalı
    # 2028'de yılbaşı cumartesi: 31 Aralık 2027 cuma açık kalır
    assert date(2027, 12, 31) not in h27 and realtime.is_trading_day(date(2027, 12, 31))


def test_session_hours_and_half_days():
    assert realtime.is_open(ny(2026, 12, 21, 9, 30))
    assert not realtime.is_open(ny(2026, 12, 21, 9, 29))
    assert not realtime.is_open(ny(2026, 12, 21, 16, 0))
    assert not realtime.is_open(ny(2026, 12, 19, 12, 0))  # cumartesi
    assert not realtime.is_open(ny(2026, 12, 25, 12, 0))  # Noel
    # Noel arifesi ve Şükran Günü ertesi 13:00'te kapanır
    assert realtime.is_open(ny(2026, 12, 24, 12, 59))
    assert not realtime.is_open(ny(2026, 12, 24, 13, 0))
    assert not realtime.is_open(ny(2026, 11, 27, 13, 30))
    # Yaz saati: aynı New York saati farklı UTC saatine düşer
    assert realtime.is_open(datetime(2026, 7, 6, 13, 30, tzinfo=UTC))  # 09:30 EDT
    assert not realtime.is_open(datetime(2026, 12, 21, 14, 0, tzinfo=UTC))  # 09:00 EST


# ----------------------------------------------------------------- ayrıştırma
IEX = [
    {
        "ticker": "brk-b",
        "timestamp": "2026-12-21T10:33:38.186520297-05:00",
        "tngoLast": 480.5,
        "last": None,
        "prevClose": 470.0,
        "open": 471.0,
        "high": 482.0,
        "low": 470.5,
    },
    {"ticker": "AAPL", "timestamp": "2026-12-21T15:33:00Z", "tngoLast": None, "last": None},
    {"ticker": "MSFT", "timestamp": "2026-12-21T15:33:00Z", "tngoLast": 400.0},
]


def test_parse_normalises_tickers_and_skips_empty_prices():
    out = realtime.parse(IEX, {"BRK.B", "AAPL"})
    assert set(out) == {"BRK.B"}  # AAPL fiyatsız, MSFT istenmedi
    q = out["BRK.B"]
    assert q["last"] == 480.5 and q["prev_close"] == 470.0
    assert q["date"] == "2026-12-21"
    assert realtime.parse({"detail": "Invalid token"}, {"AAPL"}) == {}


# ----------------------------------------------------------------- çekme
@pytest.fixture
def rt_dir(site, monkeypatch):
    monkeypatch.setattr(config, "TIINGO_API_KEY", "test-anahtar")
    monkeypatch.setattr(config, "REALTIME_INTERVAL_MIN", 10.0)
    monkeypatch.setattr(config, "PORTFOLIO_SEED", "")
    names = (realtime.CACHE, realtime.USAGE, portfolio.FILE)
    for n in names:
        (site / n).unlink(missing_ok=True)
    yield site
    for n in names:
        (site / n).unlink(missing_ok=True)


def _client(payload, calls):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=payload)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_only_in_session_and_respects_interval(rt_dir):
    calls: list[httpx.Request] = []
    client = _client(IEX, calls)
    assert realtime.fetch(["BRK.B"], ny(2026, 12, 19, 12, 0), client)["status"] == "seans kapalı"
    assert not calls
    out = realtime.fetch(["BRK.B", "ZZZZ"], ny(2026, 12, 21, 10, 40), client)
    assert out["status"] == "çekildi" and out["missing"] == ["ZZZZ"]
    req = calls[0]
    # Tek istekte yalnızca istenen semboller (Tiingo yazımıyla)
    assert str(req.url).startswith(realtime.URL)
    assert req.url.params["tickers"] == "brk-b,zzzz"
    assert req.headers["Authorization"] == "Token test-anahtar"
    assert "token" not in str(req.url)  # anahtar URL'de görünmez
    assert "finans-radar" in req.headers["User-Agent"]
    # Aralık dolmadan yeniden istek yok
    assert realtime.fetch(["BRK.B"], ny(2026, 12, 21, 10, 45), client)["status"] == "taze"
    assert len(calls) == 1
    assert realtime.fetch(["BRK.B"], ny(2026, 12, 21, 10, 51), client)["status"] == "çekildi"
    usage = json.loads((rt_dir / realtime.USAGE).read_text())
    assert usage["requests"] == 2 and usage["bytes"] > 0 and usage["month"] == "2026-12"
    q = realtime.quote("brk.b")
    assert q["last"] == 480.5 and q["date"] == date(2026, 12, 21) and q["time_ny"] == "10:33"


def test_fetch_needs_key_and_stops_at_monthly_quota(rt_dir, monkeypatch):
    calls: list[httpx.Request] = []
    client = _client(IEX, calls)
    monkeypatch.setattr(config, "TIINGO_API_KEY", "")
    assert realtime.fetch(["BRK.B"], ny(2026, 12, 21, 11, 0), client)["status"] == "anahtar yok"
    monkeypatch.setattr(config, "TIINGO_API_KEY", "k")
    monkeypatch.setattr(config, "REALTIME_MONTHLY_MB", 1.0)
    (rt_dir / realtime.USAGE).write_text(
        json.dumps({"month": "2026-12", "requests": 9, "wire_bytes": 2_000_000, "bytes": 9e6})
    )
    assert realtime.fetch(["BRK.B"], ny(2026, 12, 21, 11, 0), client)["status"] == "aylık kota"
    # Yeni ayda sayaç sıfırlanır
    assert realtime.fetch(["BRK.B"], ny(2027, 1, 4, 11, 0), client)["status"] == "çekildi"
    assert not calls[1:]


def test_http_error_is_raised_and_nothing_cached(rt_dir):
    def handler(request):
        return httpx.Response(500, json={"detail": "server"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(httpx.HTTPStatusError):
        realtime.fetch(["BRK.B"], ny(2026, 12, 21, 11, 0), client)
    assert not (rt_dir / realtime.CACHE).exists()


def test_rate_limit_pauses_until_retry_after(rt_dir):
    calls: list[httpx.Request] = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "1800"}, json={"detail": "limit"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = realtime.fetch(["BRK.B"], ny(2026, 12, 21, 11, 0), client)
    assert out["status"] == "hız sınırı" and out["until"].startswith("2026-12-21T16:30")
    assert not (rt_dir / realtime.CACHE).exists()
    # Bekleme süresince istek atılmaz; süre dolunca yeniden denenir
    assert realtime.fetch(["BRK.B"], ny(2026, 12, 21, 11, 20), client)["status"] == "hız sınırı"
    assert len(calls) == 1
    realtime.fetch(["BRK.B"], ny(2026, 12, 21, 11, 31), client)
    assert len(calls) == 2
    # Tiingo kota hatasını gövdede de verebilir: saat dönene kadar beklenir
    body = httpx.Response(200, json={"detail": "You have run over your hourly request allocation."})
    usage = realtime._usage(ny(2026, 12, 21, 12, 5))
    assert realtime.is_rate_limited(body, body.json())
    until = realtime.note_rate_limit(usage, body, ny(2026, 12, 21, 12, 5))
    assert until.startswith("2026-12-21T18:01")  # 17:05 UTC -> 18:01 UTC


def test_hourly_daily_and_symbol_quotas(rt_dir, monkeypatch):
    calls: list[httpx.Request] = []
    client = _client(IEX, calls)
    monkeypatch.setattr(config, "REALTIME_INTERVAL_MIN", 1.0)
    monkeypatch.setattr(config, "REALTIME_MAX_PER_HOUR", 2)
    monkeypatch.setattr(config, "REALTIME_MAX_SYMBOLS", 2)
    out = realtime.fetch(["BRK.B", "AAPL", "MSFT"], ny(2026, 12, 21, 10, 40), client)
    # aylık sembol payı 2: öncelik sırasında sondaki düşer
    assert out["over_symbol_quota"] == ["MSFT"]
    assert calls[0].url.params["tickers"] == "brk-b,aapl"
    realtime.fetch(["BRK.B", "AAPL", "MSFT"], ny(2026, 12, 21, 10, 42), client)
    out = realtime.fetch(["BRK.B"], ny(2026, 12, 21, 10, 44), client)
    assert out["status"] == "saatlik/günlük pay doldu" and len(calls) == 2
    # yeni saatte sayaç sıfırlanır; bu ay istenmiş semboller payı aşmadan sürer
    realtime.fetch(["MSFT", "AAPL"], ny(2026, 12, 21, 11, 1), client)
    assert calls[-1].url.params["tickers"] == "aapl"
    usage = json.loads((rt_dir / realtime.USAGE).read_text())
    assert usage["day_requests"] == 3 and usage["symbols"] == ["BRK.B", "AAPL"]


def test_unscheduled_closure_stops_requests_for_the_day(rt_dir):
    calls: list[httpx.Request] = []
    stale = [{"ticker": "BRK-B", "timestamp": "2026-12-18T16:00:00-05:00", "tngoLast": 470.0}]
    client = _client(stale, calls)
    out = realtime.fetch(["BRK.B"], ny(2026, 12, 21, 10, 40), client)
    assert out["closed_day"] is True
    assert (
        realtime.fetch(["BRK.B"], ny(2026, 12, 21, 11, 40), client)["status"] == "bugün işlem yok"
    )
    assert len(calls) == 1
    # açılışın ilk yarım saatinde eski fiyat kapanış sayılmaz
    (rt_dir / realtime.USAGE).unlink()
    (rt_dir / realtime.CACHE).unlink()
    assert "closed_day" not in realtime.fetch(["BRK.B"], ny(2026, 12, 21, 9, 35), client)


# ----------------------------------------------------------------- portföye bağlanma
def test_live_price_drives_portfolio_and_rule_alerts(rt_dir):
    sym = webdata.us_tickers()[0]
    hist = portfolio.history("abd", sym)
    last_close, data_day = hist[-1]["c"], hist[-1]["d"]
    stop = last_close * 0.9
    (rt_dir / portfolio.FILE).write_text(
        json.dumps({"holdings": [{"symbol": sym, "qty": 10, "stop": stop}]})
    )
    before = portfolio.view(today=data_day)
    assert before["held"][0]["source"] == "veri"
    assert not any("zarar-kes seviyesinin altında" in a["title"] for a in before["alerts"])

    live_day = date(data_day.year + 1, 1, 5)  # günlük veriden yeni bir iş günü
    ts = datetime(live_day.year, live_day.month, live_day.day, 11, 5, tzinfo=realtime.NY)
    payload = [
        {
            "ticker": sym,
            "timestamp": ts.isoformat(),
            "tngoLast": stop * 0.95,
            "prevClose": last_close,
        }
    ]
    realtime.fetch([sym], ts, _client(payload, []), force=True)
    v = portfolio.view(today=live_day)
    p = v["held"][0]
    assert p["source"] == "anlık" and p["price"] == pytest.approx(stop * 0.95)
    assert p["price_date"] == live_day and p["price_time"] == "11:05"
    assert p["day_chg"] == pytest.approx(stop * 0.95 / last_close - 1)
    assert v["live_time"] == "11:05"
    titles = [a["title"] for a in v["alerts"]]
    assert f"{sym} zarar-kes seviyesinin altında" in titles
    move = next(a for a in v["alerts"] if a["rule"] == "Sert günlük hareket")
    assert "seans içi 11:05 New York" in move["text"] and move["event"] == live_day.isoformat()

    # Günlük veri aynı güne yetişince anlık fiyat bırakılır
    (rt_dir / realtime.CACHE).write_text(
        json.dumps(
            {
                "fetched_at": ts.isoformat(),
                "prices": {sym: {"last": 1.0, "ts": f"{data_day.isoformat()}T11:00:00-05:00"}},
            }
        )
    )
    assert portfolio.view(today=live_day)["held"][0]["source"] == "veri"


def test_portfolio_page_shows_live_time(client, rt_dir):
    sym = webdata.us_tickers()[0]
    (rt_dir / portfolio.FILE).write_text(json.dumps({"holdings": [{"symbol": sym, "qty": 1}]}))
    ts = "2031-01-06T14:20:00-05:00"
    (rt_dir / realtime.CACHE).write_text(
        json.dumps({"fetched_at": ts, "prices": {sym: {"last": 123.0, "ts": ts}}})
    )
    page = client.get("/portfoy").text
    assert "14:20 New York" in page and "seans içi" in page
