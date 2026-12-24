"""Hisse karnesi ve sektör bilgisi: sade hükümler doğru eşiklerden, doğru cümlelerle çıkıyor mu?"""

from __future__ import annotations

from datetime import date

import pytest
from app import plain, sectors


# ------------------------------------------------------------------ hükümler
@pytest.mark.parametrize(
    ("fn", "value", "label"),
    [
        (plain.value_verdict, 0.9, "Ucuz tarafta"),
        (plain.value_verdict, 0.5, "Ne ucuz ne pahalı"),
        (plain.value_verdict, 0.1, "Pahalı tarafta"),
        (plain.growth_verdict, 0.25, "Hızlı büyüyor"),
        (plain.growth_verdict, 0.05, "Büyüyor"),
        (plain.growth_verdict, 0.0, "Yerinde sayıyor"),
        (plain.growth_verdict, -0.08, "Küçülüyor"),
        (plain.growth_verdict, -0.4, "Hızlı küçülüyor"),
        (plain.debt_verdict, -0.2, "Nakdi borcundan fazla"),
        (plain.debt_verdict, 0.3, "Borcu az"),
        (plain.debt_verdict, 0.8, "Makul"),
        (plain.debt_verdict, 1.5, "Yüksek"),
        (plain.debt_verdict, 3.0, "Çok yüksek"),
        (plain.trend_verdict, 0.2, "Yükselişte"),
        (plain.trend_verdict, 0.02, "Yatay"),
        (plain.trend_verdict, -0.2, "Düşüşte"),
        (plain.calm_verdict, 0.9, "Sakin"),
        (plain.calm_verdict, 0.1, "Çok oynak"),
    ],
)
def test_verdict_thresholds(fn, value, label):  # type: ignore[no-untyped-def]
    assert fn(value)[0] == label


@pytest.mark.parametrize(
    "fn", [plain.value_verdict, plain.growth_verdict, plain.debt_verdict, plain.trend_verdict]
)
@pytest.mark.parametrize("value", [None, float("nan")])
def test_missing_value_gives_no_verdict(fn, value):  # type: ignore[no-untyped-def]
    assert fn(value) is None


def test_loss_beats_rank_and_fscore_uses_share():
    assert plain.profit_verdict(None, None, loss=True)[0] == "Zarar ediyor"
    assert plain.profit_verdict(-0.1, 0.9)[0] == "Zarar ediyor"
    assert plain.profit_verdict(0.2, None) is None
    assert plain.fscore_verdict(8, 9)[0] == "Güçleniyor"
    assert plain.fscore_verdict(6, 8)[0] == "Güçleniyor"  # payda eksik soru kadar küçülür
    assert plain.fscore_verdict(2, 9)[0] == "Zayıflıyor"
    assert plain.fscore_verdict(None, 9) is None


def test_calm_falls_back_to_volatility_when_not_ranked():
    assert plain.calm_verdict(None, 0.2)[0] == "Sakin"
    assert plain.calm_verdict(None, 0.7)[0] == "Çok oynak"
    assert plain.calm_verdict(None, None) is None


# ------------------------------------------------------------------ sektör
def test_sector_priority_prefers_the_narrow_index():
    # Gayrimenkul ortaklığı "BIST Mali" endeksinde de vardır
    assert sectors.bist_sector({"XUMAL", "XGMYO", "XU100"}) == "Gayrimenkul yatırım ortaklığı"
    assert sectors.bist_sector({"XUTEK", "XUSIN"}) == "Teknoloji"
    assert sectors.bist_sector({"XU100", "XUTUM"}) is None


def test_profile_reads_dividend_and_participation_lists():
    p = sectors.profile_from({"XBANK", "XT10Y", "XT05Y", "XTMTU"})
    assert (p.sector, p.dividend_years, p.participation) == ("Banka", 10, False)
    assert sectors.profile_from({"XTMTU", "XKTUM"}).dividend_years == 3
    assert sectors.profile_from({"XKTUM"}).participation is True
    assert sectors.profile_from({"XKTUM"}).dividend_years == 0


def test_us_sector_label_is_turkish_and_unknown_passes_through():
    assert sectors.us_label("Health Care") == "Sağlık"
    assert sectors.us_label("Yeni Sektör") == "Yeni Sektör"
    assert sectors.us_label(None) is None


# ------------------------------------------------------------------ karne
SCREEN = {
    "symbol": "AAA01",
    "liquid": True,
    "rank": 2,
    "composite_score": 0.812,
    "value_score": 0.9,
    "risk_score": 0.1,
    "earnings_yield": 0.156,
    "book_to_price": 0.83,
    "fcf_yield": 0.05,
    "report_end": date(2026, 9, 30),
    "pe": 6.4,
    "pb": 1.2,
    "roe": 0.31,
    "revenue_growth_real": 0.14,
    "debt_to_equity": 1.4,
    "vol_3m": 0.55,
    "max_dd_1y": -0.34,
    "f_score": 8,
    "f_score_n": 9,
    "warnings": "",
}
PERF = {
    "perf": {"n": {"1y": 0.5}, "r": {"1y": 0.12}, "u": {"1y": 0.2}},
    "bench_perf": {"1y": 0.3},
}


@pytest.fixture
def universe(monkeypatch):  # type: ignore[no-untyped-def]
    """Kıyas verisi: ROE sıralaması ve bir sektörün ortancaları (veritabanına dokunmadan)."""
    uni = {
        "roe": [i / 20 for i in range(11)],
        "ranked": 40,
        "rows": [],
        "sectors": {"Gıda ve içecek": {"n": 9, "pe": 11.0, "pb": 2.0, "roe": 0.18}},
    }
    monkeypatch.setattr(plain, "_universe", lambda market: uni)
    return uni


def by_key(card):  # type: ignore[no-untyped-def]
    return {c["key"]: c for c in card["checks"]}


def test_scorecard_speaks_plain_turkish(universe):  # type: ignore[no-untyped-def]
    p = sectors.Profile("Gıda ve içecek", 5, True)
    card = plain.scorecard("bist", SCREEN, PERF, p)
    c = by_key(card)
    assert c["value"]["verdict"] == "Ucuz tarafta"
    assert "bir yıllık kârının 6,4 katı" in c["value"]["text"]
    assert "Gıda ve içecek şirketlerinde bu sayı genelde 11,0" in c["value"]["text"]
    # KAP raporu yılbaşından bu yanadır: "son 12 ayda" denmez
    assert "karşılık, son raporundaki hızıyla yılda 31 TL kâr ediyor" in c["profit"]["text"]
    assert c["growth"]["text"] == (
        "Son raporunda satışları, enflasyon düşüldükten sonra, geçen yılın aynı dönemine göre "
        "%14 arttı (dönem sonu 30.09.2026)."
    )
    assert not any("12 ay" in c[k]["text"] for k in ("value", "profit", "growth"))
    assert "140 TL borcu var" in c["debt"]["text"]
    assert c["calm"]["text"].startswith("Sıradan bir günde fiyatı yaklaşık %3,5")
    assert "%34 altına" in c["calm"]["text"]
    assert c["dividend"]["verdict"] == "Düzenli dağıtıyor"
    assert card["note"] == {
        "value": 81,
        "rank": 2,
        "of": 40,
        "label": "Taramada üst sıralarda",
        "tone": "pos",
    }
    assert "ucuz tarafta" in card["good"] and "borcu yüksek" in card["care"]


def test_scorecard_price_question_uses_three_bases_and_judges_real(universe):  # type: ignore[no-untyped-def]
    """TL +%50 olsa da hüküm enflasyon sonrası getiriden verilir (CLAUDE.md kural 8)."""
    a = {**PERF, "perf": {"n": {"1y": 0.35}, "r": {"1y": -0.15}, "u": {"1y": 0.05}}}
    c = by_key(plain.scorecard("bist", SCREEN, a))
    assert c["trend"]["verdict"] == "Düşüşte"
    for part in ("TL olarak %35 arttı", "enflasyon düşülünce −%15", "dolar olarak +%5"):
        assert part in c["trend"]["text"]


def test_scorecard_us_is_judged_in_dollars(universe):  # type: ignore[no-untyped-def]
    s = {**SCREEN, "revenue_growth": 0.04, "dividend_yield": 0.021, "lt_debt": 5e9}
    a = {"perf": {"n": {"1y": -0.2}, "t": {"1y": 0.1}, "r": {"1y": -0.18}}}
    c = by_key(plain.scorecard("abd", s, a, sectors.Profile("Teknoloji")))
    assert c["trend"]["verdict"] == "Düşüşte"
    assert "dolar olarak %20 azaldı" in c["trend"]["text"]
    assert "2,1 dolar nakit" in c["dividend"]["text"]
    assert "her 100 dolarına karşılık, yılda 31 dolar kâr etti" in c["profit"]["text"]
    assert c["growth"]["text"] == "Satışları son 12 ayda dolar olarak %4 arttı."
    assert "fscore" not in c


def test_debt_is_not_asked_for_banks_or_when_unknown(universe):  # type: ignore[no-untyped-def]
    assert "debt" not in by_key(plain.scorecard("bist", {**SCREEN, "layout": "bank"}, PERF))
    assert "debt" not in by_key(plain.scorecard("bist", SCREEN, PERF, sectors.Profile("Sigorta")))
    # SEC'te borç kalemi yoksa "nakdi borcundan fazla" denmez
    s = {**SCREEN, "debt_to_equity": -0.4, "lt_debt": None}
    assert "debt" not in by_key(plain.scorecard("abd", s, PERF))


def test_loss_making_company_is_not_called_cheap_by_earnings(universe):  # type: ignore[no-untyped-def]
    s = {**SCREEN, "pe": None, "roe": -0.12, "warnings": "zarar ediyor, düşük likidite"}
    c = by_key(plain.scorecard("bist", s, PERF))
    assert "Şirket son raporunda zarar yazdığı için fiyatı kârıyla" in c["value"]["text"]
    assert c["profit"]["verdict"] == "Zarar ediyor"
    assert "yılda 12 TL eriyor" in c["profit"]["text"]
    us = by_key(plain.scorecard("abd", s, PERF))
    assert "Şirket son 12 ayda zarar ettiği için" in us["value"]["text"]
    assert us["profit"]["text"].startswith("Son 12 ayda ortakların her 100 dolarından 12 dolar")
    # Özkaynağı eksi olan zarardaki şirkette oran yoktur, cümle yine de döneme sadıktır
    c = by_key(plain.scorecard("bist", {**s, "roe": None}, PERF))
    assert c["profit"]["text"] == "Son raporunda kâr değil zarar yazdı."


def test_no_accounts_means_no_comparison(universe):  # type: ignore[no-untyped-def]
    """Bilançosu olmayan hissede değer skoru pipeline'ın nötr dolgusudur (0,4): hüküm verilmez."""
    missing = dict.fromkeys((*plain.ACCOUNTS, "f_score", "f_score_n", "report_end"))
    s = {**SCREEN, **missing, "value_score": 0.4, "warnings": "bilanço verisi yok"}
    for market in ("bist", "abd"):
        card = plain.scorecard(market, s, PERF)
        assert not {"value", "profit", "growth", "debt"} & set(by_key(card))
        assert len(card["gaps"]) == 1 and "bilançosu sitede yok" in card["gaps"][0]
        assert "genel not yalnızca fiyat hareketine" in card["gaps"][0]
        assert {c["label"] for c in plain.chips(s, market)} == {"Çok oynak"}
    # Az işlem görende genel not zaten verilmez
    gaps = plain.scorecard("bist", {**s, "liquid": False}, PERF)["gaps"]
    assert gaps[0].endswith("cevapsız.")
    # Ham notlar da dolgudur: tabloda "40" yerine boş görünür; olmayan sütun eklenmez
    row = plain.drop_filler({**s, "quality_score": 0.47, "composite_score": 0.5})
    assert (row["value_score"], row["quality_score"], row["composite_score"]) == (None, None, 0.5)
    assert "growth_score" not in row and plain.drop_filler({**SCREEN})["value_score"] == 0.9
    # Tek girdi kıyas için az; bankada serbest nakit hep boştur, kalan ikisi yeter
    assert plain.value_score({"value_score": 0.2, "fcf_yield": 0.1}) is None
    bank = {**SCREEN, "fcf_yield": None, "layout": "bank"}
    assert by_key(plain.scorecard("bist", bank, PERF))["value"]["verdict"] == "Ucuz tarafta"
    assert plain.scorecard("bist", SCREEN, PERF)["gaps"] == []


def test_odd_accounts_are_explained_under_the_answers(universe):  # type: ignore[no-untyped-def]
    s = {**SCREEN, "warnings": "negatif özkaynak, SEC kâr verisi tutarsız"}
    gaps = plain.scorecard("abd", s, PERF)["gaps"]
    assert ["birbirini tutmuyor" in g for g in gaps] == [True, False]
    assert "negatif özkaynak" in gaps[1]


def test_illiquid_stock_has_no_overall_note(universe):  # type: ignore[no-untyped-def]
    card = plain.scorecard("bist", {**SCREEN, "liquid": False, "rank": None}, PERF)
    assert card["note"] is None and card["illiquid"] is True


def test_scorecard_without_any_data_is_none(universe):  # type: ignore[no-untyped-def]
    assert plain.scorecard("bist", None, None) is None


def test_chips_agree_with_the_scorecard(universe):  # type: ignore[no-untyped-def]
    row = {**SCREEN, "ret_12m": 0.2}
    labels = [c["label"] for c in plain.chips(row, "bist", inflation=0.4, limit=9)]
    # TL olarak +%20 ama enflasyon %40: fiyat aslında düşüşte
    assert labels == ["Ucuz", "Kârlı", "Büyüyor", "Düşüşte", "Çok oynak"]
    assert len(plain.chips(row, "bist", 0.4)) == 4
    assert plain.chips({"symbol": "X"}, "bist") == []


def test_illiquid_chip_uses_volatility_like_the_card(universe):  # type: ignore[no-untyped-def]
    """Az işlem görenler kendi aralarında sıralanır: %80 oynak hisse orada "en sakin" çıkabilir."""
    s = {**SCREEN, "liquid": False, "risk_score": 0.9, "vol_3m": 0.8}
    assert by_key(plain.scorecard("bist", s, PERF))["calm"]["verdict"] == "Çok oynak"
    labels = [c["label"] for c in plain.chips(s, "bist", limit=9)]
    assert "Çok oynak" in labels and "Sakin" not in labels


def test_peers_come_from_the_same_sector_and_include_the_stock(universe):  # type: ignore[no-untyped-def]
    def row(sym, cap, sector="Banka", liquid=True):  # type: ignore[no-untyped-def]
        return {"symbol": sym, "market_cap": cap, "sector": sector, "liquid": liquid}

    universe["rows"] = [
        row("A", 5.0),
        row("B", 9.0),
        row("C", None),
        row("D", 7.0, liquid=False),
        row("E", 99.0, "Sigorta"),
        row("ME", 1.0),
    ]
    got = plain.peers("bist", "ME", "Banka")
    assert [r["symbol"] for r in got] == ["B", "A", "ME", "C"]
    assert [r["symbol"] for r in got if r["me"]] == ["ME"]
    assert plain.peers("bist", "ME", None) == []
    assert plain.peers("bist", "E", "Sigorta") == []  # kıyaslanacak başka şirket yok
