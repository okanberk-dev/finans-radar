"""Site uçtan uca (sentetik veriyle, ağa çıkmadan): eğriler, senaryolar, strateji testi, sayfalar."""

from __future__ import annotations

import math
import shutil
from datetime import date, datetime, timedelta

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
import webdata
from app import backtest, config, curves, db, main, scenario, sync, whatif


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
    for key in ("momentum", "dusuk_oynaklik", "deger", "dip", "fskor", "cok_etkenli"):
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
    # Bilanço gerektiren sepetler kurulmaz; çok etkenli sepet de değer ölçüsü olmadan kurulmaz
    assert names == set(backtest.STRATEGIES) - {"deger", "fskor", "cok_etkenli"}


def _last_sepet(folder, key: str) -> dict[str, float]:
    rows = pq.read_table(folder / "bt_holdings.parquet").to_pylist()
    return {r["symbol"]: r["score"] for r in rows if r["strategy"] == key}


def test_fscore_basket_takes_highest_complete_scores(site):
    """F-skoru sepeti: dokuz ölçütü de hesaplanan raporlar, en yüksek skor, eşitlikte ucuz olan."""
    held = _last_sepet(site, "fskor")
    assert len(held) == backtest.BASKET
    symbols = webdata.bist_symbols()
    # Bir ölçütü hesaplanamayan (f_score_n = 8) hisseler sepete girmez
    incomplete = {s for i, s in enumerate(symbols) if i % 5 == 0}
    assert not set(held) & incomplete
    # Sepetteki en düşük skor, sepet dışında kalan uygun hisselerin en yükseğinden küçük olamaz
    month = db.one("SELECT max(month) AS m FROM bt_holdings")["m"]
    fund = db.rows(
        "SELECT symbol, f_score FROM kap_fundamentals WHERE f_score_n = 9 "
        "QUALIFY row_number() OVER (PARTITION BY symbol ORDER BY publish_ts DESC) = 1"
    )
    assert month >= date(2026, 11, 1)
    latest = {r["symbol"]: r["f_score"] for r in fund}
    assert {s: float(latest[s]) for s in held} == held
    outside = [v for s, v in latest.items() if s not in held and s != webdata.DELISTED]
    assert min(held.values()) >= max(outside)


def test_backtest_table_from_an_older_version_is_rebuilt(scratch_site, site):
    """Yeni sepet eklenen sürüm açıldığında eski tablo bir sonraki senkron beklenmeden yenilenir."""
    for name in ("bist_prices", "kap_fundamentals"):
        shutil.copy(site / f"{name}.parquet", scratch_site / f"{name}.parquet")
    db.reload()
    assert backtest.stale()  # tablo yok
    backtest.build()
    db.reload()
    assert not backtest.stale()
    old = pq.read_table(scratch_site / "bt_monthly.parquet")
    old = old.filter(pc.not_equal(old["strategy"], "cok_etkenli"))
    pq.write_table(old, scratch_site / "bt_monthly.parquet")
    db.reload()
    assert backtest.stale()
    # bilanço verisi olmayan kurulumda değer ve çok etkenli sepetler hiç olmaz: bu eski sayılmaz
    (scratch_site / "kap_fundamentals.parquet").unlink()
    (scratch_site / "bt_monthly.parquet").unlink()
    db.reload()
    backtest.build()
    db.reload()
    assert not backtest.stale()


def test_us_price_note_follows_the_pipeline_version(scratch_site, site):
    """ABD fiyat notu, temettü düzeltmesi veriye gelmeden 'temettü dahil' demez."""
    for name in ("us_prices", "usdtry", "us_screen"):
        shutil.copy(site / f"{name}.parquet", scratch_site / f"{name}.parquet")
    db.reload()
    assert "dividend_yield" not in db.columns("us_screen")
    assert "temettüler, işlem maliyeti ve vergi yok" in curves.stock("abd", "U000").note
    screen = pq.read_table(scratch_site / "us_screen.parquet")
    screen = screen.append_column("dividend_yield", pa.array([0.02] * screen.num_rows))
    pq.write_table(screen, scratch_site / "us_screen.parquet")
    db.reload()
    assert "temettüler yeniden yatırılmış" in curves.stock("abd", "U000").note
    assert ("dividend_yield", "Temettü verimi", "pct") in main.visible_cols(
        main.US_COLS, db.rows("SELECT * FROM us_screen"), main.US_NEEDS
    )


def test_fscore_basket_is_hidden_until_the_column_arrives(scratch_site, site):
    """Pipeline güncellenmeden önce (sütun yokken) strateji kurulmaz ve sayfada görünmez."""
    shutil.copy(site / "bist_prices.parquet", scratch_site / "bist_prices.parquet")
    fund = pq.read_table(site / "kap_fundamentals.parquet").drop_columns(["f_score", "f_score_n"])
    pq.write_table(fund, scratch_site / "kap_fundamentals.parquet")
    db.reload()
    backtest.build()
    db.reload()
    names = {r["strategy"] for r in pq.read_table(scratch_site / "bt_monthly.parquet").to_pylist()}
    assert names == set(backtest.STRATEGIES) - {"fskor"}
    page = backtest.page()
    assert page["ready"] and "fskor" not in {r["key"] for r in page["table"]}
    # Sütun gelince diğer sepetlerin sonuçları değişmez
    with_fs = {
        (r["strategy"], r["month"]): r["ret"]
        for r in pq.read_table(site / "bt_monthly.parquet").to_pylist()
        if r["strategy"] != "fskor"
    }
    without = {
        (r["strategy"], r["month"]): r["ret"]
        for r in pq.read_table(scratch_site / "bt_monthly.parquet").to_pylist()
    }
    assert set(without) == set(with_fs)
    for key, ret in with_fs.items():  # toplama sırası değişebilir: son basamak farkı olağan
        assert without[key] == pytest.approx(ret, abs=1e-12), key


def test_multi_factor_basket_averages_three_ranks(site):
    """Çok etkenli sepet: yalnızca üç ölçüsü de bilinen hisseler; skor 0 ile 1 arasında."""
    held = _last_sepet(site, "cok_etkenli")
    assert len(held) == backtest.BASKET
    assert all(0 <= v <= 1 for v in held.values())
    # Üç ölçünün de uç sepetlerinde olmayan bir hisse seçilebilir; ama üçünde de en kötü olamaz:
    # seçilenlerin ortalama sırası evrenin ortasının (0,5) üstündedir
    assert min(held.values()) > 0.5
    # Değer ölçüsü ilk bilançonun yayımlanmasını bekler: çok etkenli sepet değer sepetiyle başlar
    first = {
        r["strategy"]: r["m"]
        for r in db.rows("SELECT strategy, min(month) AS m FROM bt_monthly GROUP BY 1")
    }
    assert first["cok_etkenli"] == first["deger"] > first["momentum"]


def test_backtest_page_costs_and_window(site):
    free, costly = backtest.page(cost_pct=0.0), backtest.page(cost_pct=1.0)
    assert free["ready"] and costly["ready"]
    a = {r["key"]: r for r in free["table"]}
    b = {r["key"]: r for r in costly["table"]}
    assert a["piyasa"]["stats"]["cagr"] == b["piyasa"]["stats"]["cagr"]  # ölçüt maliyetsiz
    for key in ("momentum", "dusuk_oynaklik", "deger", "dip", "fskor", "cok_etkenli"):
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
    assert "Bilanço puanı (Piotroski F-skoru)</a>" in page and "8 / 9" in page
    assert "7<small" in page  # rapor geçmişi tablosunda dönem dönem
    other = client.get(f"/bist/{bist[1]['symbol']}").text
    assert "Bilanço puanı (Piotroski F-skoru)</a>" not in other
    us_page = client.get("/abd").text
    assert "Satış büyümesi" in us_page and "Büyüme" in us_page
    assert "Satış büyümesi (12 ay, $)" in client.get(f"/abd/{us[3]['ticker']}").text


def test_us_list_shows_head_and_searches_whole_list(client, site, monkeypatch):
    tickers = webdata.us_tickers()
    monkeypatch.setattr(main, "US_LIST_LIMIT", 3)
    page = client.get("/abd").text
    assert f"{len(tickers)} ABD hissesi" in page and "Aşağıda ilk 3 tanesi var" in page
    assert f"Bütün {len(tickers)} hissede ara</button>" in page
    assert f'href="/abd/{tickers[0]}"' in page and f'href="/abd/{tickers[5]}"' not in page
    # arama sınırın dışındaki hisseyi de bulur
    found = client.get("/abd", params={"q": tickers[5].lower()}).text
    assert f'href="/abd/{tickers[5]}"' in found and f'href="/abd/{tickers[0]}"' not in found
    assert client.get("/abd", params={"q": "%' OR 1=1 --"}).status_code == 200


def test_health_checks_stay_out_of_access_log():
    import logging

    from app import main

    f = main._SkipHealthChecks()

    def rec(line: str) -> logging.LogRecord:
        return logging.LogRecord("uvicorn.access", logging.INFO, "", 0, line, None, None)

    assert not f.filter(rec('127.0.0.1:1 - "GET /healthz HTTP/1.1" 200'))
    assert f.filter(rec('127.0.0.1:1 - "GET /senaryo HTTP/1.1" 200'))


# ----------------------------------------------------------------- inceleme sonrası düzeltmeler


def test_cpi_nowcast_fills_unpublished_months():
    pts = [(date(2026, 9, 1), 100.0), (date(2026, 10, 1), 102.0), (date(2026, 11, 1), 105.06)]
    out = curves.nowcast(pts, date(2026, 12, 18))
    # Aralık henüz açıklanmadı: kasımın aylık artışı (%3) sürer
    assert out[-1] == (date(2026, 12, 1), pytest.approx(105.06 * 1.03))
    assert len(out) == 4
    # Açıklanan ay zaten güncelse ya da veri kasımda bitiyorsa tahmin eklenmez
    assert curves.nowcast(pts, date(2026, 11, 30)) == pts
    # En çok üç ay; aralıklı (ardışık olmayan) seride tahmin yapılmaz
    assert len(curves.nowcast(pts, date(2028, 1, 1))) == 6
    assert curves.nowcast([pts[0], pts[2]], date(2026, 12, 18)) == [pts[0], pts[2]]
    assert curves.nowcast(pts[:1], date(2026, 12, 18)) == pts[:1]


def test_one_year_real_return_uses_twelve_months_of_inflation(site):
    """Son açıklanan TÜFE bir ay geride kalınca 12 aylık reel getiri 11 ayla hesaplanmamalı."""
    by = {r["date"]: r["index_level"] for r in pq.read_table(site / "cpi.parquet").to_pylist()}
    as_of = curves.as_of()
    month = as_of.replace(day=1)
    prev, prev2 = whatif.add_months(month, -1), whatif.add_months(month, -2)
    assert max(by) == prev  # sentetik veri de gerçekteki gibi: resmî TÜFE bir ay geride
    c = curves.cpi()
    assert curves.cpi_published() == prev
    assert c.last == month
    # Açıklanmamış ay, bir önceki ayın artış hızıyla tahmin edilir
    assert c.at(as_of) == pytest.approx(by[prev] * by[prev] / by[prev2])
    year_ago = whatif.add_years(as_of, -1)
    twelve = c.at(as_of) / c.at(year_ago) - 1
    eleven = by[prev] / by[year_ago.replace(day=1)] - 1
    assert twelve > eleven  # on ikinci ayın enflasyonu da hesapta
    # Hisse sayfasının reel çarpanı aynı eğriden gelir
    rows = main.price_series("bist_prices", "symbol", webdata.bist_symbols()[0])
    assert rows[-1]["cpi_f"] == pytest.approx(1.0)
    ago = next(r for r in rows if r["date"] >= year_ago)
    assert ago["cpi_f"] == pytest.approx(c.last_value / c.at(ago["date"]))
    assert ago["cpi_f"] == pytest.approx(1 + twelve, rel=0.02)
    # Senaryo sayfası hangi ayın resmî, hangisinin tahmin olduğunu bildirir
    res = scenario.page(v="usd", t=str(year_ago), tutar="1000")["result"]
    assert res["cpi_last"] == prev and res["cpi_estimated"] is True


def _monthly(folder):
    return {
        (r["strategy"], r["month"]): r
        for r in pq.read_table(folder / "bt_monthly.parquet").to_pylist()
    }


def test_suspended_stock_loss_is_booked_when_trading_resumes(scratch_site, site):
    """Askıya alınan hisse satılamaz; yeniden açıldığındaki kayıp bir aya yazılmalıdır."""
    sym = webdata.bist_symbols()[1]
    rows = pq.read_table(site / "bist_prices.parquet").to_pylist()
    halt_from, halt_to = date(2023, 4, 15), date(2023, 7, 10)
    out = []
    for r in rows:
        if r["symbol"] == sym:
            if halt_from <= r["date"] < halt_to:
                continue  # işlem yok
            if r["date"] >= halt_to:
                r = {**r, "close": r["close"] * 0.4, "adj_close": r["adj_close"] * 0.4}
        out.append(r)
    pq.write_table(pa.Table.from_pylist(out), scratch_site / "bist_prices.parquet")
    db.reload()
    backtest.build()
    base, cut = _monthly(site), _monthly(scratch_site)
    held = db.one(
        "SELECT count(*) AS n FROM read_parquet(?) WHERE strategy = 'piyasa' AND month = ?",
        [(scratch_site / "bt_monthly.parquet").as_posix(), date(2023, 7, 1)],
    )
    assert held["n"] == 1
    july_base, july = base[("piyasa", date(2023, 7, 1))], cut[("piyasa", date(2023, 7, 1))]
    # Nisan ortasında duran hisse nisan sonunda evrene girmez; mart sonunda seçilmiş olan
    # pozisyon temmuzda (açılış ayı) ek satır olarak kapanır
    assert july["n"] == july_base["n"]  # 28 taze hisse + 1 askıdan dönen
    assert cut[("piyasa", date(2023, 5, 1))]["n"] == july_base["n"] - 1
    # Kayıp (~ -%60'ın 1/29'u) temmuz sonucuna yazılmış olmalı
    assert july["ret"] < july_base["ret"] - 0.015
    # Geri dönen satır yeni alım sayılmaz: devir oranı artmaz
    assert july["turnover"] <= july_base["turnover"] + 1e-9
    # Toplam etki: piyasa sepetinin birikimli düzeyi kaybı taşır
    level = lambda t: math.prod(1 + r["ret"] for (s, m), r in t.items() if s == "piyasa")  # noqa: E731
    assert level(cut) < level(base) * 0.985


def test_value_score_survives_bonus_issue_before_publication(scratch_site, site):
    """Dönem sonu ile yayın günü arasındaki bedelsiz, hisseyi olduğundan ucuz göstermemeli."""
    sym = webdata.LATE_FILER
    fund = [
        r
        for r in pq.read_table(site / "kap_fundamentals.parquet").to_pylist()
        if r["report_end"] == date(2023, 12, 31)
    ]
    pq.write_table(pa.Table.from_pylist(fund), scratch_site / "kap_fundamentals.parquet")
    shutil.copy(site / "bist_prices.parquet", scratch_site / "bist_prices.parquet")
    db.reload()
    backtest.build()
    before = {k: v["ret"] for k, v in _monthly(scratch_site).items() if k[0] == "deger"}
    assert len(before) >= 12
    # 2024-02-01'de %900 bedelsiz: ham fiyat onda bire iner, düzeltilmiş fiyat değişmez.
    # Rapor (dönem sonu 2023-12-31, bedelsiz öncesi sermaye) 2024-03-10'da yayımlanır.
    rows = pq.read_table(site / "bist_prices.parquet").to_pylist()
    for r in rows:
        if r["symbol"] == sym and r["date"] >= date(2024, 2, 1):
            r["close"] = r["close"] / 10
    pq.write_table(pa.Table.from_pylist(rows), scratch_site / "bist_prices.parquet")
    db.reload()
    backtest.build()
    after = {k: v["ret"] for k, v in _monthly(scratch_site).items() if k[0] == "deger"}
    # Düzeltilmiş fiyatlar aynı olduğuna göre sepet de, getirisi de aynı kalmalı
    assert after.keys() == before.keys()
    for key, ret in before.items():
        assert after[key] == pytest.approx(ret, abs=1e-12), key


def test_valuation_history_anchors_market_cap_at_period_end():
    from app import analytics

    days = [date(2023, 12, 29), date(2024, 1, 31), date(2024, 2, 1), date(2024, 3, 8)]
    # 1 Şubat'ta %900 bedelsiz: ham fiyat 50 → 5, düzeltilmiş fiyat aynı
    series = [
        {"date": days[0], "close": 50.0, "adj_close": 5.0},
        {"date": days[1], "close": 50.0, "adj_close": 5.0},
        {"date": days[2], "close": 5.0, "adj_close": 5.0},
        {"date": days[3], "close": 6.0, "adj_close": 6.0},
    ]
    report = {
        "publish_ts": datetime(2024, 3, 10, 18),
        "report_end": date(2023, 12, 31),
        "paid_in_capital": 100.0,  # bedelsiz öncesi sermaye
        "equity_parent": 2000.0,
        "net_income_parent_ann": 600.0,
    }
    v = analytics.valuation_history([report], series)[0]
    # Piyasa değeri: 100 pay × 50 TL = 5.000 dönem sonunda; fiyat %20 arttı → 6.000
    assert v["mcap"] == pytest.approx(6000.0)
    assert v["pb"] == pytest.approx(3.0) and v["pe"] == pytest.approx(10.0)


def test_strategy_page_start_year_and_cost_inputs(client, scratch_site, site):
    # Veri 2026 ortasında bitiyor: 2026'dan başlamak 12 aydan az sonuç bırakır
    rows = [
        r
        for r in pq.read_table(site / "bt_monthly.parquet").to_pylist()
        if r["month"] <= date(2026, 6, 1)
    ]
    pq.write_table(pa.Table.from_pylist(rows), scratch_site / "bt_monthly.parquet")
    for name in ("cpi", "usdtry"):
        shutil.copy(site / f"{name}.parquet", scratch_site / f"{name}.parquet")
    db.reload()
    full = backtest.page()
    assert full["ready"] and full["years"][-1] == 2025
    # Seçilemeyen yıl istenirse en yakın geçerli yıla düşülür; sayfa çıkmaza girmez
    late = backtest.page(start_year=2026)
    assert late["ready"] and late["start_year"] == 2025
    assert backtest.page(start_year=1900)["start_year"] == full["years"][0]
    page = client.get("/strateji?yil=2026").text
    assert '<option value="2025" selected>' in page and 'value="2026"' not in page
    # Sınır dışı maliyet kırpılır ve seçili görünür
    high = backtest.page(cost_pct=50)
    assert high["cost"] == 5.0 and {"v": 5.0, "label": "%5,0"} in high["cost_options"]
    assert backtest.page(cost_pct=0.35)["cost_options"][3] == {"v": 0.35, "label": "%0,35"}
    for query in ("yil=²", "yil=abc", "yil=99999999999999999999", "maliyet=nan", "maliyet=inf"):
        r = client.get(f"/strateji?{query}")
        assert r.status_code == 200, query
    assert 'value="3.0" selected' in client.get("/strateji?maliyet=3").text


def test_strategy_page_reports_too_short_history(scratch_site, site):
    rows = [
        r
        for r in pq.read_table(site / "bt_monthly.parquet").to_pylist()
        if r["month"] >= date(2026, 6, 1)
    ]
    pq.write_table(pa.Table.from_pylist(rows), scratch_site / "bt_monthly.parquet")
    db.reload()
    ctx = backtest.page()
    assert not ctx["ready"] and ctx["too_short"]


def test_late_strategy_starts_at_market_level(site):
    ctx = backtest.page()
    paths = {p["key"]: p["v"] for p in ctx["chart"]["paths"]}
    market, value = paths["piyasa"], paths["deger"]
    first = next(i for i, v in enumerate(value) if v is not None)
    assert first > 0, "değer sepeti bilanço geldikten sonra başlar"
    assert value[first] == pytest.approx(market[first])
    assert market[0] == 100.0


def test_dollar_scenario_hides_beat_dollar_column(site):
    res = scenario.page(
        v="usd", h="", t="2019-01-02", bitis="", tutar="1000", mod="tek", endeksli=True
    )
    assert res["result"]["rolling"]
    assert all(w["beat_usd"] is None for w in res["result"]["rolling"])


# ----------------------------------------------------------------- veri kapsamı
def test_coverage_reports_first_last_and_entities(site):
    from app import coverage

    rows = {r["name"]: r for r in coverage.compute(today=date(2026, 12, 20))}
    bist = rows["bist_prices"]
    assert bist["first"] == webdata.START
    assert bist["last"] == webdata.END
    assert bist["entities"] == webdata.N_BIST
    assert bist["days_old"] == 2
    assert rows["kap_news"]["date_col"] == "publish_ts"
    depth = coverage.yearly_depth("bist_prices", "date", "symbol")
    # Borsadan çıkan hisse çıktığı yıldan sonra sayılmaz
    assert depth[0]["entities"] == webdata.N_BIST and depth[-1]["entities"] == webdata.N_BIST - 1


# ----------------------------------------------------------------- çıkarımlar
def _insight(groups, title):
    for g in groups:
        for i in g["items"]:
            if i["title"] == title:
                return i
    return None


def test_insights_from_synthetic_data(site):
    from app import insights

    groups = insights.build()
    # Sentetik fiyatlar sabit bir günde biter; takvim ilerleyince "güncel değil" uyarısı eklenir
    keys = [g["key"] for g in groups if g["key"] != "veri"]
    assert keys[:2] == ["para", "varlik"] and "bist" in keys and "strateji" in keys
    # TÜFE ayda %2: yıllık %26,8; politika faizi %50 -> reel faiz (1,5 / 1,268) - 1
    infl = _insight(groups, "Enflasyon")
    assert infl["metric"] == "%26,8" and "yatay" in infl["text"]
    real = _insight(groups, "Reel faiz")
    assert real["tone"] == "pos"
    assert real["metric"] == insights.pct(1.5 / 1.02**12 - 1, sign=True)
    assert _insight(groups, "Dolar, son 12 ayda")["basis"].endswith("18 Aralık 2026")
    strat = _insight(groups, "Strateji testi özeti")
    assert "geleceğe" not in strat["text"] and "işe yaramayabilir" in strat["text"]
    # Türkçe biçim: ondalık virgül, eksi işareti
    assert insights.pct(-0.0512) == "−%5,1" and insights.pct(0.5, 0, sign=True) == "+%50"


def test_insights_page_renders(client):
    r = client.get("/cikarimlar")
    assert r.status_code == 200
    assert "Veri ne söylüyor?" in r.text and "Reel faiz" in r.text
    assert config.DISCLAIMER in r.text and "tarama sinyali" in r.text
    assert 'href="/cikarimlar" class="on"' in r.text


def test_insights_cover_housing_cars_screen_and_warnings(scratch_site, site):
    from app import insights

    for name in ("cpi", "usdtry", "bist_prices"):
        shutil.copy(site / f"{name}.parquet", scratch_site / f"{name}.parquet")
    last = webdata.END
    screen = [
        {
            "symbol": f"S{i:02d}",
            "trade_date": last,
            "liquid": True,
            "dist_ma200": 0.1 if i < 30 else -0.1,  # 30 / 40 ortalamanın üzerinde
            "ret_12m": 0.6 if i < 10 else 0.1,  # 10 / 40 enflasyonu geçti
            "pe": 8.0 + i,
            "pb": 0.5 if i < 4 else 2.0,
        }
        for i in range(40)
    ]
    kfe = [
        {
            "region_code": code,
            "region": name,
            "month": date(2026, 10, 1),
            "kfe": 100.0,
            "chg_12m_nominal": 0.3,
            "chg_12m_real": real,
        }
        for code, name, real in (
            ("TR", "Türkiye", -0.02),
            ("TR10", "İstanbul", 0.03),
            ("TR31", "İzmir", -0.01),
            ("TRC", "Güneydoğu Anadolu", -0.08),
        )
    ]
    il = [
        {
            "il_key": "TR",
            "il": "Türkiye",
            "month": date(2026, 7, 1),
            "gross_yield": 0.055,
            "payback_years": 18.2,
        }
    ]
    kasko = [
        {"list_month": date(2025, 11, 1), "index_value": 100.0, "pairs": 1000},
        {"list_month": date(2025, 12, 1), "index_value": 100.5, "pairs": 1000},
        *[
            {"list_month": date(2026, m, 1), "index_value": 100.0 + m, "pairs": 1000}
            for m in range(1, 12)
        ],
    ]
    brands = [
        {"brand": f"Marka{i}", "median_real_12m": 0.05 - i * 0.02, "models": 9} for i in range(7)
    ]
    opps = [
        {
            "market": "BIST",
            "symbol": f"S{i:02d}",
            "rank": i + 1,
            "composite_score": 0.9 - i / 50,
            "reasons": "Düşük F/K",
        }
        for i in range(6)
    ]
    for name, rows_ in (
        ("bist_screen", screen),
        ("konut_kfe", kfe),
        ("konut_il", il),
        ("kasko_index", kasko),
        ("kasko_brand_retention", brands),
        ("opportunities", opps),
    ):
        pq.write_table(pa.Table.from_pylist(rows_), scratch_site / f"{name}.parquet")
    db.reload()

    groups = insights.build()
    breadth = _insight(groups, "Piyasa genişliği")
    assert breadth["metric"] == "%75" and breadth["tone"] == "pos"
    beat = _insight(groups, "Enflasyonu yenen hisseler")
    assert "40 hisseden 10 tanesi" in beat["text"] and beat["tone"] == "neg"
    val = _insight(groups, "Değerleme")
    assert val["metric"] == "PD/DD 2,00" and "4 hisse defter değerinin altında" in val["text"]
    top = _insight(groups, "BIST: notu en yüksek beş hisse")
    assert [x["label"] for x in top["items"]] == ["S00", "S01", "S02", "S03", "S04"]
    assert top["items"][0]["href"] == "/bist/S00"
    house = _insight(groups, "Konut fiyatları (reel)")
    assert house["metric"] == "−%2,0" and "İstanbul (+%3,0)" in house["text"]
    assert "Güneydoğu Anadolu (−%8,0)" in house["text"]
    assert _insight(groups, "Kira getirisi")["metric"] == "%5,5"
    assert _insight(groups, "İkinci el araç değerleri")["basis"].endswith("Kasım 2026")
    assert "Marka0 (+%5,0)" in _insight(groups, "Değerini en iyi koruyan markalar")["text"]
    # KAP bilançosu ve haber tablosu yok: veri uyarıları en başta
    assert groups[0]["key"] == "veri"
    titles = {i["title"] for i in groups[0]["items"]}
    assert {"BIST bilançoları eksik", "Haber akışı yok"} <= titles
    stale = insights.data_warnings(today=last + timedelta(days=10))
    assert any(i.title == "Fiyatlar güncel değil" for i in stale)


def test_insights_without_data(scratch_site, client):
    from app import insights

    assert insights.build() == []
    r = client.get("/cikarimlar")
    assert r.status_code == 200 and "Gözlem üretecek veri henüz yok" in r.text


def test_unknown_symbol_gets_html_page_with_suggestions(client):
    html = {"accept": "text/html"}
    r = client.get("/bist/AAA0X", headers=html)
    assert r.status_code == 404
    assert "AAA0X bulunamadı" in r.text and 'href="/bist/AAA01"' in r.text
    assert config.DISCLAIMER in r.text  # site düzeni içinde
    r = client.get("/sayfa-yok", headers=html)
    assert r.status_code == 404 and "Bulunamadı" in r.text
    # Tarayıcı dışı istemciler JSON almaya devam eder
    r = client.get("/bist/AAA0X", headers={"accept": "application/json"})
    assert r.status_code == 404 and r.json() == {"detail": "AAA0X bulunamadı"}


def test_query_checks_run(site, monkeypatch, capsys):
    from app import query

    sym = webdata.bist_symbols()[0]
    args = {
        "hisse": [sym],
        "olaylar": [sym],
        "fiyat": [sym, "2024-01-01", "2024-02-01"],
        "sicrama_gunleri": ["2024"],
        "abd_aylik": [webdata.us_tickers()[0]],
        "abd_fiyat": [webdata.us_tickers()[0], "2024-01-01", "2024-02-01"],
    }
    for name in query.CHECKS:
        monkeypatch.setattr("sys.argv", ["query", name, *args.get(name, [])])
        query.main()
        assert capsys.readouterr().out.strip(), name
    monkeypatch.setattr("sys.argv", ["query", "DROP", "TABLE", "x"])
    with pytest.raises(SystemExit):
        query.main()


def test_missing_tables_are_rechecked_hourly():
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)
    known = {n: {"rows": 1} for n in sync.TABLES}
    meta = {
        "finished_at": (now - timedelta(minutes=30)).isoformat(),
        "tables": {**known, "kap_news": {"missing": True}},
    }
    assert sync.missing_due(meta, now) == []  # son denemeden bir saat geçmedi
    assert sync.missing_due(meta, now + timedelta(hours=1)) == ["kap_news"]
    meta["missing_checked_at"] = (now + timedelta(minutes=50)).isoformat()
    assert sync.missing_due(meta, now + timedelta(hours=1)) == []
    assert sync.missing_due({"tables": known}, now) == []
    assert "SEC_USER_AGENT" in sync.MISSING_NOTES["sec_filings"]


def test_new_table_syncs_at_once_and_rebuilds_strategies(monkeypatch, tmp_path):
    """Yeni sürümün eklediği tablo sonraki tam senkronu beklemez; gelince stratejiler yeniden
    derlenir (21.12: karlilik ABD, sec_pit yüzünden saatlerce sinyal üretmedi)."""
    import json as _json
    from datetime import UTC, datetime

    import pyarrow as pa

    now = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)
    known = {n: {"rows": 1} for n in sync.TABLES if n not in ("sec_pit", "kap_report_dates")}
    meta = {"finished_at": now.isoformat(), "tables": known}
    assert sync.missing_due(meta, now) == ["sec_pit", "kap_report_dates"]
    assert sync.missing_due({}, now) == []  # ilk tam senkron henüz yapılmadı

    asked, spawned = [], []

    def fake(sql):
        asked.append(sql)
        if "kap_report_dates" in sql:
            raise RuntimeError("TABLE_OR_VIEW_NOT_FOUND")
        return pa.table({"ticker": ["AAA"]})

    monkeypatch.setattr(sync.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(sync.config, "databricks_configured", lambda: True)
    monkeypatch.setattr(sync, "query_arrow", fake)
    monkeypatch.setattr(sync, "is_missing_table", lambda exc: "NOT_FOUND" in str(exc))
    monkeypatch.setattr(sync.db, "reload", lambda: None)
    monkeypatch.setattr(
        sync, "spawn_strategies", lambda only_stale=False: spawned.append(only_stale)
    )
    (tmp_path / sync.META_FILE).write_text(_json.dumps(meta))
    out = sync.sync_all(["sec_pit", "kap_report_dates"])
    assert len(asked) == 2 and (tmp_path / "sec_pit.parquet").exists()
    assert out["tables"]["sec_pit"]["rows"] == 1 and out["tables"]["kap_report_dates"]["missing"]
    assert spawned == [True]
    # Hiçbiri gelmediyse derleyici boşuna başlatılmaz
    sync.sync_all(["kap_report_dates"])
    assert spawned == [True]


def test_detail_page_survives_missing_fundamental_fields(client, scratch_site, site):
    """Bir IFRS şirketinin detay sayfası 500 veriyordu: SEC kaydında net_income yoktu ve şablon
    f.net_income ile işlem yapıyordu. Eksik alan '–' olur; IFRS kavramları us-gaap gibi okunur."""
    for name in ("bist_prices", "us_prices", "cpi", "usdtry", "bist_screen", "us_screen"):
        shutil.copy(site / f"{name}.parquet", scratch_site / f"{name}.parquet")
    us = webdata.us_tickers()
    sec = [
        # yalnızca satış: net kâr, nakit akışı vb. hiç yok
        {"ticker": us[0], "concept": "Revenues", "frame": "CY2025", "value": 1e9},
        # 20-F veren IFRS şirketi
        {"ticker": us[1], "concept": "Revenue", "frame": "CY2025", "value": 5e8},
        {"ticker": us[1], "concept": "ProfitLossAttributableToOwnersOfParent", "frame": "CY2025",
         "value": -4e7},
        {"ticker": us[1], "concept": "EquityAttributableToOwnersOfParent", "frame": "CY2025Q4I",
         "value": 3e9},
    ]  # fmt: skip
    pq.write_table(pa.Table.from_pylist(sec), scratch_site / "sec_annual.parquet")
    # eski şemalı KAP satırı: birçok sütun yok
    bist = webdata.bist_symbols()[0]
    fund = [{"symbol": bist, "report_end": date(2026, 9, 30), "period_type": "Q3",
             "consolidation": "Konsolide", "publish_ts": datetime(2026, 11, 5, 18),
             "revenue_ann": 1e9}]  # fmt: skip
    pq.write_table(pa.Table.from_pylist(fund), scratch_site / "kap_fundamentals.parquet")
    db.reload()

    assert main.sec_history(us[0])[0]["net_income"] is None
    nbis = main.sec_history(us[1])[0]
    assert nbis["revenue"] == 5e8 and nbis["net_income"] == -4e7 and nbis["equity"] == 3e9
    page = client.get(f"/abd/{us[0]}")
    assert page.status_code == 200 and "Yıllık finansallar" in page.text
    page = client.get(f"/abd/{us[1]}")
    assert page.status_code == 200 and "−%8,0" in page.text  # net marj -40 / 500
    assert client.get(f"/bist/{bist}").status_code == 200
