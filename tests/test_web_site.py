"""Site uçtan uca (sentetik veriyle, ağa çıkmadan): eğriler, senaryolar, strateji testi, sayfalar."""

from __future__ import annotations

import shutil
from datetime import date, timedelta

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
import webdata
from app import backtest, config, curves, db, scenario, sync, whatif


@pytest.fixture
def scratch_site(site, tmp_path):
    """Paylaşılan veriyi bozmadan değiştirilebilen ayrı bir veri klasörü."""
    folder = tmp_path / "data"
    folder.mkdir()
    config.DATA_DIR = folder
    db.reload()
    yield folder
    config.DATA_DIR = site
    db.reload()


# ----------------------------------------------------------------- eğriler
def test_monthly_series_sit_on_month_ends(site):
    gold = curves.class_curve("altin")
    assert gold.interpolate
    assert gold.first == date(2012, 1, 31)
    assert gold.dates[1] == date(2012, 2, 29)
    # Son ay henüz bitmediyse nokta verinin son gününe çekilir, geleceğe taşmaz
    assert gold.last <= curves.as_of()


def test_rate_curve_extends_tlref_with_policy_rate(site):
    rate = curves.class_curve("faiz")
    tlref_start = date(2019, 1, 31)
    assert rate.first == date(2002, 1, 2)
    # 2010-05-20 ile 2018-09-14 arası politika faizi %7: günlük bileşik
    a, b = date(2012, 1, 1), date(2013, 1, 1)
    assert rate.at(b) / rate.at(a) == pytest.approx((1 + 0.07 / 365) ** (b - a).days, rel=1e-9)
    # 2010 öncesi gecelik borçlanma faizi kullanılır (borç verme değil)
    a, b = date(2009, 1, 1), date(2009, 7, 1)
    assert rate.at(b) / rate.at(a) == pytest.approx((1 + 0.155 / 365) ** (b - a).days, rel=1e-9)
    # Geçiş noktasında sıçrama yok: vekil seri TLREF'in ilk değerine ölçeklenir
    before = rate.at(tlref_start - timedelta(days=1))
    assert rate.at(tlref_start) / before == pytest.approx(1 + 0.24 / 365, rel=1e-6)


def test_us_stock_is_converted_at_that_days_rate(site):
    asset = curves.stock("abd", "u000")
    day = date(2024, 3, 14)
    px = db.one("SELECT adj_close FROM us_prices WHERE ticker = 'U000' AND date = ?", [day])[
        "adj_close"
    ]
    fx = db.one("SELECT mid FROM usdtry WHERE date = ?", [day])["mid"]
    assert asset.key == "abd:U000" and asset.kind == "abd"
    assert asset.curve.at(day) == pytest.approx(px * fx)


def test_resolve_and_symbol_lookup(site):
    assert curves.resolve("usd").label and curves.resolve("yok") is None
    assert curves.resolve("bist:AAA01").href == "/bist/AAA01"
    assert curves.find_symbol("aaa01").key == "bist:AAA01"
    assert curves.find_symbol("U003").key == "abd:U003"
    assert curves.find_symbol("abd:U003").key == "abd:U003"
    assert curves.find_symbol("OLMAYAN") is None
    assert curves.resolve("kripto:BTC") is None


# ----------------------------------------------------------------- senaryo sayfası
def test_dollar_scenario_matches_exchange_rate(site):
    ctx = scenario.page(v="usd", t="2019-03-05", tutar="25.000")
    r = ctx["result"]
    usd = curves.usd()
    assert ctx["error"] is None and r["amount"] == 25_000
    assert r["main"]["final"] == pytest.approx(25_000 * usd.last_value / usd.at(date(2019, 3, 5)))
    assert r["main"]["usd"] == pytest.approx(0.0, abs=1e-9)  # dolar, dolar bazında kazandırmaz
    rows = {x["key"]: x for x in r["rows"]}
    assert rows["_nakit"]["final"] == 25_000 and rows["_nakit"]["real"] < 0
    assert rows["_tufe"]["real"] == pytest.approx(0.0, abs=1e-9)
    assert rows["_tufe"]["final"] == pytest.approx(rows["_tufe"]["invested_real"])
    finals = [x["final"] for x in r["rows"]]
    assert finals == sorted(finals, reverse=True)  # sıralama: bugünkü değere göre
    assert len(r["chart"]["d"]) == len(r["chart"]["paths"][0]["v"]) == len(r["chart"]["f"])


def test_weekend_start_buys_on_next_session(site):
    ctx = scenario.page(h="AAA01", t="2024-03-09", tutar="1000")  # cumartesi
    price = whatif.Curve(
        (r["date"], r["adj_close"])
        for r in db.rows("SELECT date, adj_close FROM bist_prices WHERE symbol = 'AAA01'")
    )
    assert ctx["asset"].key == "bist:AAA01"
    assert ctx["result"]["main"]["final"] == pytest.approx(
        1000 * price.last_value / price.at(date(2024, 3, 11))
    )


def test_monthly_plan_indexed_versus_fixed(site):
    fixed = scenario.page(v="bist", t="2020-01-15", tutar="1.000", mod="aylik", endeksli=False)
    indexed = scenario.page(v="bist", t="2020-01-15", tutar="1.000", mod="aylik", endeksli=True)
    n = fixed["result"]["n_flows"]
    assert n == indexed["result"]["n_flows"] == 84  # 2020-01-15 ... 2026-12-15
    assert fixed["result"]["main"]["invested"] == pytest.approx(1000 * n)
    # Endeksli planda her taksit bugünün 1.000 TL'sidir: reel toplam taksit sayısı × 1.000
    assert indexed["result"]["main"]["invested_real"] == pytest.approx(1000 * n, rel=0.02)
    assert indexed["result"]["main"]["invested"] < fixed["result"]["main"]["invested"]
    assert fixed["result"]["main"]["real_ann"] is not None


def test_scenario_handles_bad_input(site):
    assert "bulunamadı" in scenario.page(h="YOK99")["error"]
    assert scenario.page(v="bist", t="2030-01-01")["error"]
    early = scenario.page(v="bist", t="1990-01-01")["result"]
    assert early["clamped"] and early["start"] == early["first"]
    # Geçersiz tutar ve tarih varsayılana döner
    ok = scenario.page(v="usd", t="dün", tutar="çok")
    assert ok["error"] is None and ok["result"]["amount"] == 10_000


def test_delisted_stock_scenario_ends_on_last_trade(site):
    r = scenario.page(h=webdata.DELISTED, t="2020-01-02")["result"]
    assert r["end"] == date(2022, 6, 30)
    # Alternatifler de aynı gün biter: adil kıyas
    assert all(len(p["v"]) == len(r["chart"]["d"]) for p in r["chart"]["paths"])


def test_lookback_for_stock_page(site):
    lb = scenario.lookback("bist", "AAA01")
    assert [r["label"] for r in lb["rows"]][:3] == ["1 yıl önce", "3 yıl önce", "5 yıl önce"]
    assert lb["key"] == "bist:AAA01" and lb["amount"] == 10_000
    assert set(lb["rows"][0]["alts"]) == {k for k, _ in lb["alts"]}
    assert scenario.lookback("bist", "YOK99") is None


def test_amount_parsing():
    assert scenario.parse_amount("10.000", 1) == 10_000
    assert scenario.parse_amount("2.500,50", 1) == 2500.5
    assert scenario.parse_amount("1500", 1) == 1500
    assert scenario.parse_amount("12.5", 1) == 12.5
    assert scenario.parse_amount("", 7) == 7 and scenario.parse_amount("abc", 7) == 7
    assert scenario.parse_amount("-5", 7) == scenario.MIN_AMOUNT


# ----------------------------------------------------------------- strateji testi
def test_backtest_tables(site):
    got = {
        r["strategy"]: r
        for r in db.rows(
            "SELECT strategy, count(*) AS n, min(n) AS smallest, max(n) AS largest, "
            "max(turnover) AS t1, min(turnover) AS t0 FROM bt_monthly GROUP BY 1"
        )
    }
    assert set(got) == set(backtest.STRATEGIES)
    assert got["piyasa"]["largest"] == webdata.N_BIST
    for key in ("momentum", "dusuk_oynaklik", "deger", "dip"):
        assert got[key]["smallest"] == got[key]["largest"] == backtest.BASKET
        assert 0 <= got[key]["t0"] <= got[key]["t1"] <= 1
    # Momentum 12 aylık geçmiş ister: ilk sepet verinin başlamasından 13 ay sonra tutulur
    first = db.one("SELECT min(month) AS m FROM bt_monthly WHERE strategy = 'momentum'")["m"]
    assert first == date(2019, 2, 1)


def test_momentum_and_dip_pick_opposite_ends(site):
    held = {}
    for r in db.rows("SELECT strategy, symbol FROM bt_holdings"):
        held.setdefault(r["strategy"], set()).add(r["symbol"])
    assert len(held["momentum"]) == len(held["dip"]) == backtest.BASKET
    assert not held["momentum"] & held["dip"]


def test_backtest_does_not_see_the_future(scratch_site, site):
    """Veri bir tarihte kesilince o tarihe kadarki aylık sonuçlar değişmemelidir."""
    cutoff = date(2023, 6, 30)
    full = {
        (r["strategy"], r["month"]): (r["ret"], r["n"], r["turnover"])
        for r in pq.read_table(site / "bt_monthly.parquet").to_pylist()
        if r["month_end"] <= cutoff
    }
    prices = pq.read_table(site / "bist_prices.parquet")
    pq.write_table(
        prices.filter(pc.less_equal(prices["date"], cutoff)),
        scratch_site / "bist_prices.parquet",
    )
    fund = pq.read_table(site / "kap_fundamentals.parquet")
    # Bilançolar kesilmez: kesim gününden sonra yayımlananlar zaten kullanılmamalıdır
    pq.write_table(fund, scratch_site / "kap_fundamentals.parquet")
    db.reload()
    backtest.build()
    cut = {
        (r["strategy"], r["month"]): (r["ret"], r["n"], r["turnover"])
        for r in pq.read_table(scratch_site / "bt_monthly.parquet").to_pylist()
    }
    assert len(full) > 150 and set(cut) == set(full)
    for key, (ret, n, turnover) in full.items():
        assert cut[key][0] == pytest.approx(ret, abs=1e-12), key
        assert cut[key][1:] == (n, turnover), key


def test_value_basket_waits_for_publication(scratch_site, site):
    """Dönemi bitmiş ama henüz yayımlanmamış bilanço değer sıralamasına girmez."""
    shutil.copy(site / "bist_prices.parquet", scratch_site / "bist_prices.parquet")
    fund = pq.read_table(site / "kap_fundamentals.parquet").to_pylist()
    # Tek bilanço dönemi: 2023 yıl sonu, hepsi 2024-03-01'de; geç bildiren 2024-03-11'de
    only = [r for r in fund if r["report_end"] == date(2023, 12, 31)]
    pq.write_table(pa.Table.from_pylist(only), scratch_site / "kap_fundamentals.parquet")
    db.reload()
    backtest.build()
    first = db.rows(
        "SELECT min(month) AS m FROM read_parquet(?) WHERE strategy = 'deger'",
        [(scratch_site / "bt_monthly.parquet").as_posix()],
    )[0]["m"]
    # Şubat sonunda hiçbir bilanço bilinmiyor; mart sonunda biliniyor: ilk sepet nisanda tutulur
    assert first == date(2024, 4, 1)


def test_backtest_without_fundamentals(scratch_site, site):
    shutil.copy(site / "bist_prices.parquet", scratch_site / "bist_prices.parquet")
    db.reload()
    backtest.build()
    names = {r["strategy"] for r in pq.read_table(scratch_site / "bt_monthly.parquet").to_pylist()}
    assert names == set(backtest.STRATEGIES) - {"deger"}


def test_backtest_page_costs_and_window(site):
    free, costly = backtest.page(cost_pct=0.0), backtest.page(cost_pct=1.0)
    assert free["ready"] and costly["ready"]
    a = {r["key"]: r for r in free["table"]}
    b = {r["key"]: r for r in costly["table"]}
    assert a["piyasa"]["stats"]["cagr"] == b["piyasa"]["stats"]["cagr"]  # ölçüt maliyetsiz
    for key in ("momentum", "dusuk_oynaklik", "deger", "dip"):
        assert b[key]["stats"]["cagr"] < a[key]["stats"]["cagr"]
        assert b[key]["cost_drag"] > 0 and a[key]["cost_drag"] == pytest.approx(0.0, abs=1e-12)
        assert a[key]["gross"]["cagr"] == pytest.approx(b[key]["gross"]["cagr"])
        assert 0 < a[key]["turnover"] <= 1
    later = backtest.page(cost_pct=0.2, start_year=2022)
    assert later["start_year"] == 2022
    assert all(r["since"].year == 2022 for r in later["table"] if r["stats"])
    chart = later["chart"]
    assert chart["rebase"] and all(len(p["v"]) == len(chart["d"]) for p in chart["paths"])
    assert later["year_rows"][0]["year"] == 2026 and later["year_rows"][-1]["year"] == 2022


def test_backtest_page_without_data(scratch_site):
    assert backtest.page()["ready"] is False
    backtest.build()  # fiyat yokken sessizce çıkar
    assert not (scratch_site / "bt_monthly.parquet").exists()


# ----------------------------------------------------------------- senkron zamanlaması
def test_sync_retry_backs_off_after_repeated_errors(monkeypatch):
    monkeypatch.setattr(config, "SYNC_INTERVAL_HOURS", 6.0)
    ok = {"tables": {"a": {"error": None}}}
    bad = {"tables": {"a": {"error": "boom"}}}
    assert sync.retry_hours(ok) == 6.0
    assert sync.retry_hours({**bad, "error_streak": 1}) == 0.25
    assert sync.retry_hours({**bad, "error_streak": sync.MAX_QUICK_RETRIES}) == 0.25
    assert sync.retry_hours({**bad, "error_streak": sync.MAX_QUICK_RETRIES + 1}) == 6.0
    assert sync.retry_hours(bad) == 0.25  # eski meta dosyası: sayaç yok


# ----------------------------------------------------------------- sayfalar
PAGES = [
    "/",
    "/bist",
    "/abd",
    "/bist/AAA01",
    f"/bist/{webdata.DELISTED}",
    "/abd/U000",
    "/senaryo",
    "/senaryo?v=usd&t=2019-03-05&tutar=25.000",
    "/senaryo?h=AAA01&mod=aylik&tutar=1.000",
    "/senaryo?v=abd:U003&mod=aylik&sabit=1",
    "/senaryo?v=faiz&t=2005-01-03",
    "/senaryo?v=konut",
    "/senaryo?h=YOK99",
    "/hareketler",
    "/hareketler?p=abd&d=1a",
    "/hareketler?d=1y",
    "/strateji",
    "/strateji?maliyet=0,5&yil=2021",
    "/strateji?maliyet=x&yil=x",
    "/krizler",
    "/haberler",
    "/varliklar",
    "/rehber",
    "/veri",
    "/konut",
    "/otomobil",
]


@pytest.mark.parametrize("path", PAGES)
def test_pages_render(client, path):
    r = client.get(path)
    assert r.status_code == 200, path
    assert config.DISCLAIMER in r.text  # her sayfada: yatırım tavsiyesi değildir


def test_stock_page_shows_jump_day_news_and_lookback(client):
    html = client.get("/bist/AAA01").text
    assert "En sert günler ve o günlerin haberleri" in html
    assert "14 Mart 2024" in html and "Yeni İş İlişkisi" in html
    assert "Genel Kurul Toplantı Sonucu" not in html.split("En sert günler")[1].split("Radar")[0]
    assert "Ya alsaydım?" in html and "/senaryo?v=bist:AAA01" in html
    assert "En büyük yükseliş ve düşüş dönemleri" in html


def test_market_crash_day_is_flagged_as_market_wide(client, site):
    """Bütün piyasanın düştüğü gün listede kalır ama 'piyasayla birlikte' diye işaretlenir."""
    from app import main, moves

    series = main.price_series("bist_prices", "symbol", "BBB02", bench="bist_ew")
    story = moves.stock_story(series, "bist", "BBB02", "BBB02 A.Ş.")
    crash = next(m for m in story["top"]["down"] if m["date"] == webdata.CRASH_DAY)
    assert crash["with_market"] and abs(crash["abn"]) < 0.01 and crash["ret"] < -0.06
    # Piyasadan arındırılmış sıralamada aynı gün sıra dışı değildir
    specific = moves.extremes(moves.daily(series), k=6, key="abn")
    assert webdata.CRASH_DAY not in [m["date"] for m in specific["down"]]
    jump = moves.stock_story(
        main.price_series("bist_prices", "symbol", "AAA01", bench="bist_ew"), "bist", "AAA01", ""
    )["top"]["up"][0]
    assert jump["date"] == webdata.JUMP_DAY and not jump["with_market"]


def test_scenario_page_content(client):
    html = client.get("/senaryo?v=usd&t=2019-03-05&tutar=25.000").text
    assert "5 Mart 2019" in html and "25.000 TL" in html
    assert "Yastık altı" in html and "Enflasyon kadar artsaydı" in html
    assert "FR.scenario(" in html


def test_movers_page_lists_curated_history(client):
    html = client.get("/hareketler").text
    assert "En çok yükselenler" in html and "tarihinden sert günler" in html
    assert "21 Şubat 2001" in html and "Kaynak:" in html
    us = client.get("/hareketler?p=abd").text
    assert "19 Ekim 1987" in us and "21 Şubat 2001" not in us


def test_strategy_page_content(client):
    html = client.get("/strateji").text
    for label, _, _ in backtest.STRATEGIES.values():
        assert label in html
    assert "Bu testin sınırları" in html or "sınır" in html


def test_login_required(site):
    from app import main
    from fastapi.testclient import TestClient

    anon = TestClient(main.app)
    r = anon.get("/senaryo?v=usd", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/giris?next=")
    assert anon.get("/healthz").status_code == 200


@pytest.mark.parametrize(
    "path",
    ["/", "/bist", "/senaryo", "/hareketler", "/strateji", "/krizler", "/varliklar", "/veri"],
)
def test_pages_render_without_data(client, scratch_site, path):
    r = client.get(path)
    assert r.status_code == 200, path
    assert config.DISCLAIMER in r.text


def test_kap_headline_prefers_summary_for_generic_subjects():
    from app import main

    generic = {
        "subject": "Özel Durum Açıklaması (Genel)",
        "summary": "BİRLEŞME İŞLEMİNDEN VAZGEÇİLMESİ HK.",
    }
    assert main.kap_headline(generic) == {
        "title": "Birleşme işleminden vazgeçilmesi hk.",
        "detail": None,
    }
    same = {"subject": "Yeni İş İlişkisi", "summary": "YENİ İŞ İLİŞKİSİ"}
    assert main.kap_headline(same) == {"title": "Yeni İş İlişkisi", "detail": None}
    both = {
        "subject": "Kar Payı Dağıtım İşlemlerine İlişkin Bildirim",
        "summary": "2025 Yılı Kar Payı",
    }
    assert main.kap_headline(both)["detail"] == "2025 Yılı Kar Payı"
    assert main.kap_headline({"subject": None, "summary": None})["title"] == "Bildirim"
    assert main.soften("IŞIK İLE ILIK") == "Işık ile ılık"  # Türkçe büyük/küçük harf
    assert main.soften("Kasım 2026 Trafik Sonuçları") == "Kasım 2026 Trafik Sonuçları"


def test_backtest_yearly_rows_use_matching_inflation(site):
    page = backtest.page(cost_pct=0.2, start_year=2022)
    rows = {r["year"]: r for r in page["year_rows"]}
    cpi = curves.cpi()
    full = rows[2024]
    assert not full["partial"] and full["months"] == 12
    assert full["infl"] == pytest.approx(
        cpi.at(date(2024, 12, 31)) / cpi.at(date(2023, 12, 31)) - 1
    )
    assert rows[2026]["partial"] is False  # 2026'nın 12 ayı da var (aralık ayı sürüyor)
    assert all(c is None or c["n"] == 12 for c in full["vals"].values())
    # Çizgilerin hepsi piyasa takvimindeki günlere oturur: grafikte boşluk kalmaz
    market = next(p for p in page["chart"]["paths"] if p["key"] == "piyasa")
    assert all(v is not None for v in market["v"])


def test_new_pipeline_columns_appear_only_when_present(client, scratch_site, site):
    """F-skoru ve ABD satış büyümesi: pipeline'ın yeni sürümü yüklenene kadar sütun gizli."""
    from app import main

    for name in ("bist_prices", "us_prices", "cpi", "usdtry", "bist_screen", "us_screen"):
        shutil.copy(site / f"{name}.parquet", scratch_site / f"{name}.parquet")
    db.reload()
    assert "F-skoru" not in client.get("/bist").text
    assert "Satış büyümesi" not in client.get("/abd").text
    old_row = {"ticker": "A", "growth_score": 0.4}
    cols = main.visible_cols(main.US_COLS, [old_row], main.US_NEEDS)
    assert "growth_score" not in [c[0] for c in cols]  # sabit (nötr) skor gösterilmez

    bist = pq.read_table(site / "bist_screen.parquet").to_pylist()
    for i, r in enumerate(bist):
        r["f_score"], r["f_score_n"] = (8, 9) if i == 0 else (None, 0)
    pq.write_table(pa.Table.from_pylist(bist), scratch_site / "bist_screen.parquet")
    us = pq.read_table(site / "us_screen.parquet").to_pylist()
    for i, r in enumerate(us):
        r["growth_score"], r["revenue_growth"] = i / len(us), 0.01 * i
    pq.write_table(pa.Table.from_pylist(us), scratch_site / "us_screen.parquet")
    fund = pq.read_table(site / "kap_fundamentals.parquet").to_pylist()
    for r in fund:
        r["f_score"], r["f_score_n"] = 7, 9
    pq.write_table(pa.Table.from_pylist(fund), scratch_site / "kap_fundamentals.parquet")
    db.reload()

    assert "F-skoru" in client.get("/bist").text
    page = client.get(f"/bist/{bist[0]['symbol']}").text
    assert "Piotroski F-skoru" in page and "8 / 9" in page
    assert "7<small" in page  # rapor geçmişi tablosunda dönem dönem
    other = client.get(f"/bist/{bist[1]['symbol']}").text
    assert "Piotroski F-skoru</abbr>" not in other
    us_page = client.get("/abd").text
    assert "Satış büyümesi" in us_page and "Büyüme" in us_page
    assert "Satış büyümesi (12 ay, $)" in client.get(f"/abd/{us[3]['ticker']}").text


def test_health_checks_stay_out_of_access_log():
    import logging

    from app import main

    f = main._SkipHealthChecks()

    def rec(line: str) -> logging.LogRecord:
        return logging.LogRecord("uvicorn.access", logging.INFO, "", 0, line, None, None)

    assert not f.filter(rec('127.0.0.1:1 - "GET /healthz HTTP/1.1" 200'))
    assert f.filter(rec('127.0.0.1:1 - "GET /senaryo HTTP/1.1" 200'))
