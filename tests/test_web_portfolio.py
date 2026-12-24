"""Portföy: kayıt, değerleme, uyarılar ve düzenleme formu (sentetik veriyle, ağa çıkmadan)."""

from __future__ import annotations

import json
from datetime import date

import pytest
import webdata
from app import config, glossary, portfolio


@pytest.fixture
def pf_file(site, monkeypatch):
    """Paylaşılan veri klasöründe geçici portföy dosyası; test sonunda silinir."""
    path = site / portfolio.FILE
    monkeypatch.setattr(config, "PORTFOLIO_SEED", "")
    yield path
    for p in (path, path.with_suffix(".json.bak"), path.with_suffix(".json.tmp")):
        p.unlink(missing_ok=True)


def _write(path, holdings, **extra):
    path.write_text(json.dumps({"holdings": holdings, **extra}))


def test_parse_number_and_field_value():
    assert portfolio.parse_number("12,345678901") == pytest.approx(12.345678901)
    assert portfolio.parse_number("1.234,56") == pytest.approx(1234.56)
    assert portfolio.parse_number("1,234.56") == pytest.approx(1234.56)
    assert portfolio.parse_number("$41,25") == pytest.approx(41.25)
    assert portfolio.parse_number("12 TL") == 12
    for bad in ("", None, "abc", "nan", "inf", True):
        assert portfolio.parse_number(bad) is None
    # Forma yazılan değer geri okununca hassasiyet kaybolmaz
    for x in (250.123456789, 12.345678901, 0.000012, 1e-7, 5.0):
        assert portfolio.parse_number(portfolio.field_value(x)) == pytest.approx(x, rel=1e-12)
    assert portfolio.field_value(5.0) == "5"
    assert portfolio.parse_day("20.12.2026") == date(2026, 12, 20)
    assert portfolio.money(-1234.5) == "−$1.234,50"
    assert portfolio.money(10, "bist", 0, sign=True) == "+10 TL"
    assert portfolio.pct(None) == "–" and portfolio.pct(0.123, sign=True) == "+%12,3"


def test_payload_validation():
    pf = portfolio.from_payload(
        [
            {"symbol": "abcd", "qty": "12,5"},
            {"symbol": "ABCD", "qty": 1},  # tekrar: atlanır
            {"symbol": "bad symbol!", "qty": 1},
            {"symbol": "THYAO", "market": "bist", "qty": -5, "stop": "0"},
        ]
    )
    assert [(h.symbol, h.market, h.qty) for h in pf.holdings] == [
        ("ABCD", "abd", pytest.approx(12.5)),
        ("THYAO", "bist", 0.0),
    ]
    assert pf.holdings[1].stop is None
    with pytest.raises(ValueError):
        portfolio.from_payload("x")


def test_seed_from_env_creates_private_file(pf_file, monkeypatch):
    seed = [{"symbol": "WXYZ", "qty": 250.123456789, "price": 41.25, "price_date": "2026-12-20"}]
    monkeypatch.setattr(config, "PORTFOLIO_SEED", json.dumps(seed))
    pf = portfolio.load()
    assert pf.holdings[0].symbol == "WXYZ" and pf_file.exists()
    assert oct(pf_file.stat().st_mode & 0o777) == "0o600"
    # Dosya varken tohum bir daha okunmaz
    monkeypatch.setattr(config, "PORTFOLIO_SEED", "[]")
    assert portfolio.load().holdings[0].qty == pytest.approx(250.123456789)


def test_bad_seed_does_not_break(pf_file, monkeypatch):
    monkeypatch.setattr(config, "PORTFOLIO_SEED", "{bozuk")
    assert portfolio.load().holdings == []
    assert not pf_file.exists()


def test_view_values_weights_and_alerts(pf_file):
    us = webdata.us_tickers()
    _write(
        pf_file,
        [
            {"symbol": us[0], "qty": 100, "stop": 1e6},  # zarar-kes çoktan aşılmış
            {"symbol": us[1], "qty": 1, "cost": 1.0, "bought": "2022-01-03", "target": 0.5},
            {"symbol": "YOKBU", "qty": 2, "price": 50, "price_date": "2026-01-02"},
            {"symbol": us[2], "qty": 0, "buy": 1e6},
        ],
    )
    v = portfolio.view(today=date(2026, 12, 20))
    held = {p["symbol"]: p for p in v["held"]}
    assert set(held) == {us[0], us[1], "YOKBU"} and [p["symbol"] for p in v["watch"]] == [us[2]]
    assert sum(p["weight"] for p in v["held"]) == pytest.approx(1.0)
    assert v["held"][0]["weight"] >= v["held"][-1]["weight"]
    assert held["YOKBU"]["source"] == "elle" and held["YOKBU"]["value"] == 100
    assert held[us[0]]["source"] == "veri" and "ma200" in held[us[0]]
    assert v["total_usd"] == pytest.approx(sum(p["value"] for p in v["held"]))
    assert v["total_try"] == pytest.approx(v["total_usd"] * v["fx_now"])
    # Üç bazda getiri: dolar = fiyat/maliyet, TL = kur etkisiyle
    since = held[us[1]]["since"]
    assert since["usd"] == pytest.approx(held[us[1]]["price"] / 1.0 - 1)
    assert since["tl"] is not None and since["real"] is not None
    # Renkler girilen sıraya bağlı (ağırlık sırasına değil)
    assert held[us[0]]["slot"] == 1 and held["YOKBU"]["slot"] == 3
    titles = [a["title"] for a in v["alerts"]]
    assert f"{us[0]} zarar-kes seviyesinin altında" in titles
    assert f"{us[1]} hedef fiyata ulaştı" in titles
    # Uyarı, kullanıcının kendi kuralını hatırlatır; sitenin sat önerisi gibi okunmaz (kural 11)
    texts = [a["text"] for a in v["alerts"] if "senin kuralın" in str(a.values())]
    assert texts and all("zamanı" not in t for t in texts)
    assert any("Kendi kuralın" in t for t in texts)
    assert f"{us[2]} alım seviyene indi" in titles
    assert any(t.startswith("YOKBU fiyatı") for t in titles)  # eski elle girilmiş fiyat
    assert any("portföyün" in t for t in titles)  # tek hisse sınırı
    tones = [a["tone"] for a in v["alerts"]]
    assert tones == sorted(tones, key=portfolio.TONE_ORDER.get)


def test_technicals_cross_and_drawdown():
    up = [100.0] * 200 + [90.0] * 5 + [120.0]
    t = portfolio.technicals(up)
    assert t["cross"] == 1 and t["dist_ma200"] > 0 and t["at_high"]
    down = [100.0] * 200 + [101.0] * 5 + [80.8]
    t = portfolio.technicals(down)
    assert t["cross"] == -1 and t["from_high"] == pytest.approx(-0.2)
    assert t["day_chg"] == pytest.approx(-0.2)
    # Ortalamanın hep altında seyreden hissede "kesme" yok
    assert portfolio.technicals([100.0] * 200 + [90.0] * 6)["cross"] == 0
    assert portfolio.technicals([]) == {}


def test_portfolio_pages(client, pf_file):
    r = client.get("/portfoy")
    assert r.status_code == 200 and "Portföy henüz boş" in r.text
    us = webdata.us_tickers()
    _write(pf_file, [{"symbol": us[0], "qty": 10}, {"symbol": us[1], "qty": 5}])
    r = client.get("/portfoy")
    assert r.status_code == 200
    assert "Uyarılar" in r.text and us[0] in r.text and "tarama sinyali" in r.text
    assert 'href="/portfoy" class="on"' in r.text
    assert "Bu portföy son bir yılda ne yapardı?" in r.text and "data-history=" in r.text
    assert "Geçmiş krizlerde bu hisseler ne yaptı?" in r.text and 'class="pf-range"' in r.text
    # Uyarılar özetin hemen altında, risk ve geçmişten önce; terimler açıklama kutucuğuna bağlı
    assert (
        r.text.index('id="h-uyari"') < r.text.index('id="h-analiz"') < r.text.index('id="h-gecmis"')
    )
    for term in ("effective_n", "ma200", "vol", "max_dd", "bad_day", "beta", "stop"):
        assert f'data-term="{term}"' in r.text, term
    home = client.get("/")
    assert home.status_code == 200 and 'class="pf-strip"' in home.text
    r = client.get("/portfoy/duzenle")
    assert r.status_code == 200 and 'name="symbol"' in r.text


def test_portfolio_edit_form(client, pf_file):
    us = webdata.us_tickers()
    form = {
        "symbol": [us[0], "wxyz", "", us[1]],
        "market": ["abd", "abd", "abd", "abd"],
        "qty": ["12,345678901", "250.123456789", "", "3"],
        "cost": ["", "40", "", ""],
        "bought": ["", "2025-03-01", "", ""],
        "stop": ["", "30", "", ""],
        "target": ["", "", "", ""],
        "buy": ["", "", "", ""],
        "price": ["", "41,25", "", ""],
        "note": ["", "deneme", "", ""],
        "remove": ["3"],
        "max_weight": "30",
    }
    r = client.post("/portfoy/duzenle", data=form, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/portfoy")
    saved = json.loads(pf_file.read_text())
    assert [h["symbol"] for h in saved["holdings"]] == [us[0], "WXYZ"]
    added = saved["holdings"][1]
    assert added["qty"] == pytest.approx(250.123456789) and added["price"] == pytest.approx(41.25)
    assert added["price_date"] == date.today().isoformat() and added["note"] == "deneme"
    assert saved["rules"]["max_weight"] == pytest.approx(0.30)

    bad = dict(form, qty=["abc", "1", "", "1"], symbol=[us[0], "WXYZ", "", "WX YZ"])
    r = client.post("/portfoy/duzenle", data=bad, follow_redirects=False)
    assert r.status_code == 400 and "Kaydedilmedi" in r.text and "sayı olarak okunamadı" in r.text
    assert json.loads(pf_file.read_text())["holdings"][1]["symbol"] == "WXYZ"  # değişmedi

    r = client.post(
        "/portfoy/duzenle",
        data=form,
        headers={"origin": "https://kotu.example"},
        follow_redirects=False,
    )
    assert r.status_code == 403


def test_portfolio_requires_login(site):
    from app import main
    from fastapi.testclient import TestClient

    anon = TestClient(main.app)
    r = anon.get("/portfoy", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/giris")
    r = anon.post("/portfoy/duzenle", data={"symbol": "X"}, follow_redirects=False)
    assert r.status_code == 303


def test_chart_series_signal_and_correlation():
    from datetime import timedelta

    d0 = date(2025, 1, 1)
    hist = [{"d": d0 + timedelta(days=i), "a": 100.0 + i} for i in range(300)]
    s = portfolio.chart_series(hist)
    assert len(s["d"]) == len(s["p"]) == len(s["m"]) == 252
    # 200 günlük ortalama: son 200 değerin ortalaması
    assert s["m"][-1] == pytest.approx(sum(r["a"] for r in hist[-200:]) / 200)
    assert s["d"][-1] == hist[-1]["d"].isoformat()
    assert portfolio.chart_series(hist[:1]) is None
    short = portfolio.chart_series(hist[:150])
    assert len(short["p"]) == 150 and all(m is None for m in short["m"])

    p = {"symbol": "ABCD", "chart": s, "dist_ma200": 0.1, "ret_3m": 0.05}
    assert portfolio.signal(p)["label"] == "Yükseliş eğiliminde"
    assert portfolio.signal({**p, "dist_ma200": -0.1, "ret_3m": -0.2})["tone"] == "neg"
    assert portfolio.signal({**p, "ret_3m": -0.01})["label"] == "Yönü kararsız"
    assert portfolio.signal({**p, "dist_ma200": None})["label"] == "Veri yetersiz"
    assert portfolio.signal({"symbol": "ABCD", "chart": None})["label"] == "Fiyat geçmişi yok"

    r = portfolio.daily_returns(hist)
    assert len(r) == 126
    same = {"returns": r}
    flipped = {"returns": {k: -v for k, v in r.items()}}
    corr, n = portfolio.avg_correlation([same, dict(same)])
    assert corr == pytest.approx(1.0) and n == 2
    assert portfolio.avg_correlation([same, flipped])[0] == pytest.approx(-1.0)
    assert portfolio.avg_correlation([same]) == (None, 0)


def test_analysis_tiles_and_findings(pf_file):
    us = webdata.us_tickers()
    _write(
        pf_file,
        [
            {"symbol": us[0], "qty": 1000},
            {"symbol": us[1], "qty": 1},
            {"symbol": "YOKBU", "qty": 1, "price": 5, "price_date": "2026-12-18"},
        ],
    )
    v = portfolio.view(today=date(2026, 12, 20))
    a = v["analysis"]
    labels = [t["label"] for t in a["tiles"]]
    assert labels[:2] == ["Paran kaç hisseye yayılmış?", "En büyük iki hissenin payı"]
    assert "Ortalamasının altındaki hisseler" in labels and "Fiyatlar ne kadar oynuyor?" in labels
    assert all(t["term"] in glossary.TERMS for t in a["tiles"] if "term" in t)
    eff = 1 / sum(p["weight"] ** 2 for p in v["held"])
    assert a["tiles"][0]["value"] == portfolio._num(eff, 1)
    titles = [f["title"] for f in a["findings"]]
    assert "Risk birkaç hissede toplanmış" in titles and "Eksik veri" in titles
    assert "Hisseler birlikte mi hareket ediyor?" in titles
    missing = next(f for f in a["findings"] if f["title"] == "Eksik veri")
    assert "YOKBU" in missing["text"]
    held = {p["symbol"]: p for p in v["held"]}
    assert held[us[0]]["chart"] and held[us[0]]["signal"]["label"]
    assert (
        held["YOKBU"]["chart"] is None and held["YOKBU"]["signal"]["label"] == "Fiyat geçmişi yok"
    )
    assert portfolio.analysis([], portfolio.DEFAULT_RULES) is None
    # Payı olan göstergeler risk çubuğu için 0-1 arası bir oran taşır
    tiles = {t["label"]: t for t in a["tiles"]}
    top2 = sum(p["weight"] for p in v["held"][:2])
    assert tiles["En büyük iki hissenin payı"]["share"] == pytest.approx(top2)
    trend = [p for p in v["held"] if p.get("dist_ma200") is not None]
    below = [p for p in trend if p["dist_ma200"] < 0]
    share = tiles["Ortalamasının altındaki hisseler"]["share"]
    assert share == pytest.approx(len(below) / len(trend))
    assert "share" not in tiles["Paran kaç hisseye yayılmış?"]


def test_leaders_best_and_worst_12m():
    held = [
        {"symbol": "A", "ret_12m": 0.10, "href": "/abd/A"},
        {"symbol": "B", "ret_12m": None, "href": "/abd/B"},
        {"symbol": "C", "ret_12m": -0.25, "href": "/bist/C"},
        {"symbol": "D", "ret_12m": 0.40, "href": "/abd/D"},
    ]
    lead = portfolio.leaders(held)
    assert lead["best"] == {"symbol": "D", "ret": 0.40, "href": "/abd/D"}
    assert lead["worst"]["symbol"] == "C"
    # Tek hissede yalnızca en iyi; geçmişi olmayanlar sayılmaz
    assert portfolio.leaders(held[:2]) == {
        "best": {"symbol": "A", "ret": 0.10, "href": "/abd/A"},
        "worst": None,
    }
    assert portfolio.leaders([held[1]]) == {"best": None, "worst": None}


def test_three_month_break_levels_and_alert(pf_file, monkeypatch):
    from datetime import timedelta

    assert "break_3m" not in portfolio.technicals([100.0] * 63)
    assert portfolio.technicals([100.0] * 70 + [101.0])["break_3m"] == 1
    assert portfolio.technicals([100.0] * 70 + [99.0])["break_3m"] == -1
    assert portfolio.technicals([100.0, 90.0] * 40 + [95.0])["break_3m"] == 0

    # Düzeltilmiş seri, kapanışın yarısı (ör. 2'ye 1 bölünme sonrası): seviyeler fiyat ölçeğine çevrilir
    d0 = date(2026, 6, 1)
    hist = [{"d": d0 + timedelta(days=i), "a": 100.0, "c": 200.0} for i in range(80)]
    hist[-1] = {**hist[-1], "a": 80.0, "c": 160.0}
    monkeypatch.setattr(portfolio, "history", lambda m, s: hist if s == "ABCD" else [])
    _write(pf_file, [{"symbol": "ABCD", "qty": 1}, {"symbol": "WXYZ", "qty": 1, "price": 10}])
    v = portfolio.view(today=date(2026, 8, 20))
    p = next(p for p in v["held"] if p["symbol"] == "ABCD")
    assert p["levels"]["prev_low"] == pytest.approx(200) and p["levels"]["low"] == pytest.approx(
        160
    )
    assert p["levels"]["pos"] == 0
    alert = next(a for a in v["alerts"] if a["rule"] == "3 aylık kırılım")
    assert alert["title"] == "ABCD son 3 ayın en düşüğüne indi" and alert["tone"] == "neg"
    assert "$160,00" in alert["text"] and "$200,00" in alert["text"]


def test_rebalance_brings_weight_to_limit(pf_file):
    us = webdata.us_tickers()
    _write(pf_file, [{"symbol": us[0], "qty": 1000}, {"symbol": us[1], "qty": 1}])
    v = portfolio.view(today=date(2026, 12, 20))
    a = v["analysis"]
    big = v["held"][0]
    (r,) = a["rebalance"]
    assert r["symbol"] == big["symbol"] and a["limit"] == 0.25
    frac = (big["weight"] - 0.25) / big["weight"]
    assert r["qty"] == pytest.approx(1000 * frac) and r["amount"] == pytest.approx(
        big["value"] * frac
    )
    # Satış parası portföyde kalınca hissenin yeni payı tam sınır olur
    assert (big["value"] - r["amount"]) / v["total_usd"] == pytest.approx(0.25)


def test_max_drawdown_math():
    from app import pfrisk

    days = [date(2026, 1, i) for i in range(1, 6)]
    dd = pfrisk._max_drawdown([100.0, 120.0, 90.0, 130.0, 65.0], days)
    assert dd["dd"] == pytest.approx(-0.5) and dd["dd_amount"] == pytest.approx(-65)
    assert (dd["peak"], dd["trough"]) == (days[3], days[4])
    assert pfrisk._max_drawdown([1.0, 2.0, 3.0], days[:3])["dd"] == 0


def test_portfolio_history_risk_and_stress(pf_file):
    from app import crises, db, pfrisk

    us = webdata.us_tickers()
    _write(
        pf_file,
        [
            {"symbol": us[0], "qty": 100},
            {"symbol": us[1], "qty": 50},
            {"symbol": "YOKBU", "qty": 2, "price": 50, "price_date": "2026-12-18"},
        ],
    )
    v = portfolio.view(today=date(2026, 12, 20), deep=True)
    h, r = v["history"], v["risk"]
    held = {p["symbol"]: p for p in v["held"]}
    assert set(h["symbols"]) == {us[0], us[1]}
    assert h["coverage"] == pytest.approx(held[us[0]]["weight"] + held[us[1]]["weight"])
    c = h["chart"]
    assert len(c["d"]) == len(c["p"]) == len(c["b"]) == pfrisk.DAYS + 1
    assert c["p"][0] == 100 and c["b"][0] == 100
    assert c["p"][-1] / 100 - 1 == pytest.approx(h["ret"], abs=1e-4)
    # Son gün değeri bugünkü adetlerle bugünkü değer
    covered = held[us[0]]["value"] + held[us[1]]["value"]
    assert h["dd"] <= 0 and h["peak"] <= h["trough"] and h["dd_amount"] <= 0
    assert h["bench_ret"] is not None and h["beta"] is not None and h["vol"] > 0
    assert h["bad_day"] < 0
    labels = [t["label"] for t in r["tiles"]]
    assert labels == ["Son bir yıl", "En büyük düşüş", "Kötü bir gün", "Piyasaya duyarlılık"]
    assert "YOKBU" in r["note"] and "puan" in r["text"]
    bad = next(t for t in r["tiles"] if t["label"] == "Kötü bir gün")
    assert portfolio.money(h["bad_day"] * covered, "abd", 0) in bad["verdict"]

    # Kriz testi: her pencere bugünkü ağırlıklarla, en yeniden eskiye
    st = v["stress"]
    names = {x["name"] for x in crises.for_market("abd")}
    assert st and all(x["name"] in names for x in st)
    assert [x["start"] for x in st] == sorted((x["start"] for x in st), reverse=True)
    x = st[0]
    w0, w1 = held[us[0]]["weight"], held[us[1]]["weight"]

    def window_ret(sym):
        a0 = db.one(
            "SELECT adj_close FROM us_prices WHERE ticker = ? AND date < ? ORDER BY date DESC LIMIT 1",
            [sym, x["start"]],
        )["adj_close"]
        a1 = db.one(
            "SELECT adj_close FROM us_prices WHERE ticker = ? AND date <= ? ORDER BY date DESC LIMIT 1",
            [sym, x["end"]],
        )["adj_close"]
        return a1 / a0 - 1

    expect = (w0 * window_ret(us[0]) + w1 * window_ret(us[1])) / (w0 + w1)
    assert x["ret"] == pytest.approx(expect)
    assert x["coverage"] == pytest.approx(w0 + w1) and x["bench"] is not None
    assert x["worst_ret"] == pytest.approx(min(window_ret(us[0]), window_ret(us[1])))

    # Sayfa bölümleri
    assert portfolio.view(today=date(2026, 12, 20))["analysis"]  # deep olmadan da çalışır
    assert "history" not in portfolio.view(today=date(2026, 12, 20))


def test_turkish_number_suffix():
    from app.turkce import ek

    cases = {
        "%47": "%47'si", "%26": "%26'sı", "%40": "%40'ı", "%48": "%48'i", "%3": "%3'ü",
        "%9": "%9'u", "%10": "%10'u", "%100": "%100'ü", "%0": "%0'ı", "%57,7": "%57,7'si",
        "%12,5": "%12,5'i", "2": "2'si", "–": "–",
    }  # fmt: skip
    for text, want in cases.items():
        assert ek(text) == want, text
    assert ek("%47", belirtme=True) == "%47'sini" and ek("%26", belirtme=True) == "%26'sını"
    assert ek("%91", belirtme=True) == "%91'ini" and ek("%3", belirtme=True) == "%3'ünü"
    assert ek(4) == "4'ü"


def test_stress_skips_halted_stock(pf_file):
    from app import pfrisk

    halted = webdata.HALTED_US
    _write(pf_file, [{"symbol": halted, "qty": 10}, {"symbol": webdata.us_tickers()[0], "qty": 10}])
    v = portfolio.view(today=date(2026, 12, 20))
    st = {x["name"]: x for x in pfrisk.stress(v["held"], "abd")}
    # Pencere sonu işleme kapalı döneme düşüyor: hisse kapsamda değil
    assert halted not in st["Ukrayna işgali"]["symbols"]
    assert halted not in st["2022 Fed sıkılaşması"]["symbols"]
    assert halted in st["COVID-19 çöküşü"]["symbols"]
