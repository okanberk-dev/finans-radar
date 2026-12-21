"""Taramada olmayan portföy hisseleri (KLMN, FGHI): yedek fiyat geçmişi, sembol doğrulama, boş
durum sayfası, fiyat etiketleri ve seans içi fiyatın listelerde görünmesi (ağa çıkmadan)."""

from __future__ import annotations

import json
import shutil
from datetime import date, datetime, timedelta

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import webdata
from app import config, db, pfhistory, portfolio, realtime

NOW = datetime(2026, 12, 21, 11, 0, tzinfo=realtime.NY)
LISTING = date(2025, 1, 2)


@pytest.fixture
def pf_site(site, tmp_path, monkeypatch):
    """Paylaşılan verinin kopyası; portföy KLMN (fiyatsız), FGHI (geçersiz) ve U000 (veride)."""
    folder = tmp_path / "data"
    folder.mkdir()
    for name in ("bist_prices", "us_prices", "cpi", "usdtry", "bist_screen", "us_screen"):
        shutil.copy(site / f"{name}.parquet", folder / f"{name}.parquet")
    # Nasdaq sembol dizini: KLMN var (NYSE), FGHI yok
    listings = [
        {"symbol": t, "exchange": "NASDAQ", "name": f"{t} Corp"} for t in webdata.us_tickers()
    ]
    listings.append({"symbol": "KLMN", "exchange": "NYSE", "name": "Klmn, Inc. Common Stock"})
    pq.write_table(pa.Table.from_pylist(listings), folder / "us_exchange.parquet")
    (folder / portfolio.FILE).write_text(
        json.dumps(
            {
                "holdings": [
                    {"symbol": "U000", "qty": 10},
                    {"symbol": "KLMN", "qty": 100, "price": 40.0, "price_date": "2026-12-20"},
                    {"symbol": "FGHI", "qty": 5, "price": 300.0, "price_date": "2026-12-20"},
                ]
            }
        )
    )
    monkeypatch.setattr(config, "DATA_DIR", folder)
    monkeypatch.setattr(config, "PORTFOLIO_SEED", "")
    monkeypatch.setattr(config, "TIINGO_API_KEY", "test-anahtar")
    monkeypatch.setattr(config, "WATCHLIST_US", "")
    db.reload()
    yield folder
    monkeypatch.undo()
    db.reload()


def _tiingo(calls: list[httpx.Request]) -> httpx.Client:
    days = [
        LISTING + timedelta(days=i)
        for i in range(800)
        if (LISTING + timedelta(days=i)).weekday() < 5
    ]

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        path = req.url.path
        if path == "/tiingo/daily/klmn":
            return httpx.Response(
                200,
                json={"ticker": "KLMN", "name": "Klmn Inc", "exchangeCode": "NYSE",
                      "startDate": "2021-10-01", "endDate": "2026-12-18"},
            )  # fmt: skip
        if path == "/tiingo/daily/klmn/prices":
            assert req.url.params["startDate"] == "2021-10-01"
            return httpx.Response(
                200,
                json=[
                    {"date": f"{d.isoformat()}T00:00:00.000Z", "close": 30 + i * 0.01,
                     "adjClose": 30 + i * 0.01, "volume": 1e6}
                    for i, d in enumerate(days)
                ],
            )  # fmt: skip
        return httpx.Response(404, json={"detail": "Not found."})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_missing_portfolio_history_is_filled_from_tiingo(pf_site):
    assert pfhistory.needed() == ["KLMN", "FGHI"]  # U000 pipeline'da var
    calls: list[httpx.Request] = []
    out = pfhistory.refresh(NOW, _tiingo(calls))
    assert out["semboller"]["FGHI"] == "Tiingo'da yok"
    assert out["semboller"]["KLMN"].endswith(" gün")
    assert [c.url.path for c in calls] == [
        "/tiingo/daily/klmn", "/tiingo/daily/klmn/prices", "/tiingo/daily/fghi"
    ]  # fmt: skip
    assert all(c.headers["Authorization"] == "Token test-anahtar" for c in calls)
    assert all("token" not in str(c.url).lower() for c in calls)
    usage = json.loads((pf_site / realtime.USAGE).read_text())
    assert usage["hour_requests"] == 3 and usage["day_requests"] == 3
    # us_prices görünümü KLMN'yu pipeline'ın son gününe kadar içerir; son gün ilerlemez
    last = db.one("SELECT max(date)::DATE AS d FROM us_prices")["d"]
    assert last == webdata.END
    klmn = db.one("SELECT count(*) AS n, max(date)::DATE AS d FROM us_prices WHERE ticker = 'KLMN'")
    assert klmn["n"] > 400 and klmn["d"] <= webdata.END
    assert pfhistory.info("FGHI") == {"checked": "2026-12-21", "valid": False}
    # aynı gün yeniden istek yok
    assert pfhistory.refresh(NOW, _tiingo(calls))["status"] == "gerek yok"
    assert len(calls) == 3


def test_pipeline_coverage_retires_the_backup(pf_site):
    pfhistory.refresh(NOW, _tiingo([]))
    base = pq.read_table(pf_site / "us_prices.parquet").to_pylist()
    base.append({"ticker": "KLMN", "date": webdata.END, "close": 1.0, "adj_close": 1.0,
                 "value_traded": 1.0})  # fmt: skip
    pq.write_table(pa.Table.from_pylist(base), pf_site / "us_prices.parquet")
    db.reload()
    assert db.one("SELECT count(*) AS n FROM us_prices WHERE ticker = 'KLMN'")["n"] == 1
    assert pfhistory.needed() == ["FGHI"]


def test_portfolio_labels_manual_prices_and_validates_symbols(pf_site, client):
    assert portfolio.last_session("abd", date(2026, 12, 20)) == date(2026, 12, 18)
    assert portfolio.last_session("abd", date(2026, 12, 25)) == date(2026, 12, 24)  # Noel
    v = portfolio.view(today=date(2026, 12, 21))
    by = {p["symbol"]: p for p in v["held"]}
    assert by["KLMN"]["source"] == "elle" and by["FGHI"]["source"] == "elle"
    # elle girilen fiyat kapanış gibi gösterilmez; tarih ve kaynak ayrı yazılır
    assert v["price_note"] == (
        "18 Aralık 2026 kapanışı (1 hisse); elle girilen: KLMN (20 Aralık 2026), "
        "FGHI (20 Aralık 2026)"
    )
    # günlük değişim yalnızca önceki kapanışı bilinen pozisyondan, yüzde de onun değerine göre
    u = by["U000"]
    assert v["day_n"] == 1
    assert v["day_pct"] == pytest.approx(u["day_chg"])
    assert by["KLMN"]["name"] == "Klmn, Inc."  # Nasdaq dizininden, ek temizlenmiş
    assert by["KLMN"]["check"]["status"] == "ok"
    assert by["FGHI"]["check"]["status"] == "unknown"  # Tiingo'ya henüz sorulmadı
    page = client.get("/portfoy").text
    assert "kapanışına göre" not in page and "elle girilen: KLMN (20 Aralık 2026)" in page
    assert "(1 hissede; elle girilen fiyatın önceki günü yok)" in page

    pfhistory.refresh(NOW, _tiingo([]))
    v = portfolio.view(today=date(2026, 12, 21))
    by = {p["symbol"]: p for p in v["held"]}
    assert by["KLMN"]["source"] == "veri" and by["KLMN"]["day_chg"] is not None
    assert v["day_n"] == 2
    assert by["FGHI"]["check"]["status"] == "invalid"
    assert "FGHI ABD borsalarında bulunamadı" in client.get("/portfoy").text


def test_tracked_symbols_open_a_page_instead_of_404(pf_site, client, monkeypatch):
    page = client.get("/abd/FGHI")
    assert page.status_code == 200
    assert "portföyünde" in page.text and "fiyat geçmişi" in page.text
    assert client.get("/abd/ZZZZ").status_code == 404  # takip edilmeyen sembol
    monkeypatch.setattr(config, "WATCHLIST_US", "zzzz, qqqq")
    assert "izleme listende" in client.get("/abd/ZZZZ").text
    pfhistory.refresh(NOW, _tiingo([]))
    assert "ABD borsalarında bulunamadı" in client.get("/abd/FGHI").text
    detail = client.get("/abd/KLMN")
    assert detail.status_code == 200 and "Bulunamadı" not in detail.text


def test_live_prices_show_on_radar_and_us_list(pf_site, client):
    sym = webdata.us_tickers()[0]
    ts = "2026-12-21T14:20:00-05:00"
    (pf_site / realtime.CACHE).write_text(
        json.dumps(
            {"fetched_at": ts, "prices": {sym: {"last": 123.0, "prev_close": 120.0, "ts": ts}}}
        )
    )
    page = client.get("/abd").text
    assert "123,00 · 14:20 NY" in page and "Tiingo IEX" in page
    opp = [{"market": "ABD", "rank": 1, "symbol": sym, "name": "X", "close": 120.0}]
    pq.write_table(pa.Table.from_pylist(opp), pf_site / "opportunities.parquet")
    db.reload()
    home = client.get("/").text
    assert "14:20 NY" in home and "seans içi" in home
    # günlük veri aynı güne yetişince anlık satır gösterilmez
    old = "2026-12-18T14:20:00-05:00"
    (pf_site / realtime.CACHE).write_text(
        json.dumps({"fetched_at": ts, "prices": {sym: {"last": 1.0, "ts": old}}})
    )
    assert "14:20 NY" not in client.get("/abd").text
    (pf_site / realtime.CACHE).write_text(
        json.dumps({"fetched_at": ts, "prices": {sym: {"last": 123.0, "ts": ts}}})
    )
    assert "Seans içi 123,00 $ · 21.12 14:20 New York" in client.get(f"/abd/{sym}").text


def test_watch_symbols_order_and_quota(pf_site, monkeypatch):
    monkeypatch.setattr(config, "WATCHLIST_US", "STUV")
    monkeypatch.setattr(config, "REALTIME_LIST_SYMBOLS", 2)
    syms = realtime.watch_symbols()
    # portföy, izleme listesi, liste başı (U000 tekrar edilmez)
    assert syms == ["U000", "KLMN", "FGHI", "STUV", "U001"]


def test_splits_are_listed_for_review(pf_site, client):
    """Madde 5: 2026 bölünmeleri Veri sayfasında F/K ile; detay sayfasında not."""
    sym = webdata.us_tickers()[2]
    rows = [
        {"ticker": sym, "execution_date": date(2026, 11, 20), "ratio": 8.0},
        {"ticker": "U003", "execution_date": date(2026, 6, 2), "ratio": 0.1},
        {"ticker": "U004", "execution_date": date(2025, 6, 2), "ratio": 2.0},  # 2026 öncesi
    ]
    pq.write_table(pa.Table.from_pylist(rows), pf_site / "us_splits.parquet")
    db.reload()
    page = client.get("/veri").text
    assert "2026 bölünmeleri" in page and f'href="/abd/{sym}"' in page
    assert "20.11.2026" in page and 'href="/abd/U004"' not in page
    detail = client.get(f"/abd/{sym}").text
    assert "20.11.2026 (8'e 1 bölünme)" in detail
    assert "10 payın 1 paya birleşmesi" in client.get("/abd/U003").text
