"""Bütün ABD hisseleri (ADR-047): ada göre gezme, arama, SPAC, fon ve ADR açıklamaları (ağsız)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import webdata
from app import config, db, main, plain, search, sectors, sync

# (sembol, ad, kolay alınıp satılıyor mu, piyasa değeri)
COMPANIES = [
    ("AAPL", "Apple Inc.", True, 4e12),
    ("KO", "The Coca-Cola Company", True, 3e11),
    ("COKE", "Coca-Cola Consolidated, Inc.", True, 1e10),
    ("F", "Ford Motor Company", True, 5e10),
    ("FORD", "Forward Industries, Inc.", False, 1e7),
    ("HIG", "The Hartford Insurance Group", True, 4e10),
    ("MCD", "McDonald's Corporation", True, 2e11),
    ("FLWS", "1-800-FLOWERS.COM, Inc.", False, 3e8),
    ("BRK.B", "Berkshire Hathaway Inc. Class B", True, 1e12),
    ("SPCX", "Bekleyen Acquisition Corp.", True, 2e8),
    ("FONX", "Municipal Income Trust", True, None),
]


@pytest.fixture
def us_site(site, tmp_path):
    folder = tmp_path / "data"
    shutil.copytree(site, folder)
    row = pq.read_table(site / "us_screen.parquet").to_pylist()[0]
    note = {"SPCX": "işi olmayan birleşme şirketi (SPAC)", "FONX": "yatırım fonu"}
    sector = {"SPCX": "Blank Check", "FONX": "Fund", "F": "Consumer Discretionary"}
    rows = [
        {
            **row,
            **{"ticker": sym, "sec_ticker": sym, "name": name, "liquid": liquid},
            **{"market_cap": cap, "warnings": note.get(sym, ""), "value_score": 0.9},
            "sector": sector.get(sym, "Consumer Staples"),
            "earnings_yield": 0.05,
            "book_to_price": 0.5,
            "pe": 10.0 if liquid else 900.0,
            "roe": 0.2,
            "rank": i + 1 if liquid and sym not in note else None,
        }
        for i, (sym, name, liquid, cap) in enumerate(COMPANIES)
    ]
    _write(folder, "us_screen", rows)
    config.DATA_DIR = folder
    db.reload()
    yield folder
    config.DATA_DIR = site
    db.reload()


def _write(folder: Path, name: str, rows: list[dict]) -> None:
    pq.write_table(pa.Table.from_pylist(rows), folder / f"{name}.parquet")


def _listed(page: str) -> list[str]:
    return re.findall(r'<a class="sym" href="/abd/([^"]+)"', page)


def test_written_name_is_matched_loosely():
    assert search.squash("Türk Hava Yolları A.O.") == search.squash("TURK HAVA YOLLARI AO")
    assert search.fold("ŞİŞE ÇĞÖÜ Iı") == "sise cgou ii"
    assert search.squash("Coca-Cola") == "cocacola" and search.squash(None) == ""


def test_find_puts_the_closest_company_first(us_site):
    def got(q):
        return [r["symbol"] for r in search.find("abd", q)]

    assert got("coca cola") == ["KO", "COKE"]  # "The" sayılmaz, büyük olan önce
    assert got("mcdonalds") == ["MCD"] and got("BRK-B") == ["BRK.B"]
    # sembolün kendisi, adında ayrı kelime, adının içinde parça
    assert got("ford") == ["FORD", "F", "HIG"]
    assert [r["near"] for r in search.find("abd", "ford")] == [0, 1, 5]
    assert got("%' OR 1=1") == [] and got(" ") == []


def test_us_list_browses_every_company_by_letter(client, us_site):
    page = client.get("/abd").text
    assert _listed(page)[0] == "AAPL" and 'data-only="liquid" data-target="screen" checked' in page
    for label in ("A harfiyle başlayan 1 şirket", "Rakamla başlayan 1 şirket"):
        assert f'aria-label="{label}"' in page
    assert '<span aria-hidden="true">Z</span>' in page  # bu harfle başlayan şirket yok
    # ada göre sıra; az işlem görenler de açık, "The Coca-Cola" C harfinde
    page = client.get("/abd", params={"harf": "c"}).text
    assert _listed(page) == ["KO", "COKE"] and "C harfiyle başlayan 2 şirket" in page
    page = client.get("/abd", params={"harf": "f"}).text
    assert _listed(page) == ["F", "FORD"] and 'data-target="screen" checked' not in page
    assert "Az işlem görüyor" in page and 'name="harf" value="F"' in page
    assert _listed(client.get("/abd", params={"harf": "#"}).text) == ["FLWS"]
    # harf ve sektör birlikte; arama bütün harflerde
    both = {"harf": "F", "sektor": sectors.us_label("Consumer Discretionary")}
    assert _listed(client.get("/abd", params=both).text) == ["F"]
    assert _listed(client.get("/abd", params={"harf": "A", "q": "cola"}).text) == ["KO", "COKE"]
    assert len(_listed(client.get("/abd", params={"harf": "x' OR 1=1"}).text)) == 0
    assert len(_listed(client.get("/abd", params={"harf": "'"}).text)) == len(COMPANIES)


def test_header_search_finds_names_in_both_markets(client, us_site):
    def to(q):
        r = client.get("/ara", params={"q": q}, follow_redirects=False)
        return r.headers.get("location"), r.text

    bist = webdata.bist_symbols()[0]
    assert to("  ")[0] == "/" and to(bist.lower())[0] == f"/bist/{bist}"
    us = webdata.us_tickers()[0]
    assert to(us)[0] == f"/abd/{us}"  # taramada olmayan ama fiyatı olan sembol
    assert to("apple")[0] == "/abd/AAPL" and to("berkshire")[0] == "/abd/BRK.B"
    where, page = to("Coca Cola")
    assert where is None and 'href="/abd/KO"' in page and 'href="/abd/COKE"' in page
    assert page.index("/abd/KO") < page.index("/abd/COKE") and "2 hisse bulundu" in page
    where, page = to("<b>yok</b>")
    assert where is None and "bulunamadı" in page and "<b>yok</b>" not in page
    # borsa fonu: sembol gerçek, sitede yok
    _write(us_site, "us_exchange", [{"symbol": "COLA", "exchange": "NYSE", "name": "Cola ETF"}])
    db.reload()
    where, page = to("cola")
    assert where is None and "COLA (Cola ETF) ABD borsalarında" in page and "/abd/KO" in page


def test_header_search_does_not_hide_a_same_named_company(client, us_site):
    """FORD sembolü başka bir şirket: "ford" yazan Ford Motor'u da görmeli."""
    px = pq.read_table(us_site / "us_prices.parquet").to_pylist()
    first = next(r for r in px)
    _write(us_site, "us_prices", [*px, *({**first, "ticker": s} for s in ("FORD", "F", "MCD"))])
    db.reload()
    r = client.get("/ara", params={"q": "ford"}, follow_redirects=False)
    assert r.status_code == 200
    assert r.text.index('href="/abd/FORD"') < r.text.index('href="/abd/F"')
    for q, target in (("f", "/abd/F"), ("mcd", "/abd/MCD")):  # tek harf ve tek karşılık doğrudan
        assert client.get("/ara", params={"q": q}, follow_redirects=False).headers["location"] == (
            target
        )


def test_funds_and_spacs_are_not_judged_like_companies(us_site):
    rows = {r["symbol"]: r for r in plain.rows("abd")}
    labels = {s: [c["label"] for c in plain.chips(rows[s], "abd")] for s in rows}
    assert labels["SPCX"] == ["Henüz işi yok (SPAC)"]
    assert labels["FONX"][0] == "Yatırım fonu" and "Ucuz" not in labels["FONX"]
    assert "Ucuz" in labels["AAPL"] and labels["FORD"][0] == "Az işlem görüyor"
    perf = {"perf": {"n": {"1y": 0.2}}}
    for sym, word in (("SPCX", "henüz bir işi yok"), ("FONX", "yatırım fonu")):
        profile = sectors.profile("abd", sym, rows[sym])
        card = plain.scorecard("abd", rows[sym], perf, profile)
        assert "trend" in [c["key"] for c in card["checks"]] and word in card["gaps"][0]
        assert not {"value", "profit", "growth", "debt"} & {c["key"] for c in card["checks"]}
        assert plain.peers("abd", sym, profile.sector) == []
    # ortanca ve sıralama kolay alınıp satılan şirketlerden: FORD'un 900'lük F/K'sı karışmaz
    uni = plain._universe("abd")
    assert uni["sectors"]["Gıda ve temel ihtiyaç"]["pe"] == 10.0
    assert uni["ranked"] == sum(1 for r in rows.values() if r["rank"])


@pytest.mark.parametrize(
    ("warnings", "accounts", "word"),
    [
        ("yabancı hisse sertifikası (ADR), oranı bilinmiyor", True, "sertifikası (ADR)"),
        ("hisse sayısı bilinmiyor", True, "toplam hisse sayısı"),
        ("bilanço verisi yok, dolar dışında raporluyor (EUR)", False, "dolarla değil avro ile"),
        ("bilanço verisi yok, dolar dışında raporluyor (XYZ)", False, "dolarla değil XYZ ile"),
        ("bilanço verisi yok", False, "bilançosu sitede yok"),
    ],
)
def test_missing_numbers_are_explained_in_plain_words(warnings, accounts, word):
    row = {"warnings": warnings, "roe": 0.1 if accounts else None, "liquid": True}
    gaps = plain.data_gaps(row)
    assert len(gaps) == 1 and word in gaps[0]


def test_pipeline_notes_are_the_ones_the_site_knows():
    """Site notları metinden tanır; pipeline'daki söz değişirse açıklama sessizce kaybolmasın."""
    src = Path(__file__).parents[1] / "pipelines/finans_etl/finans_logic.py"
    notes = dict(re.findall(r'^US_(\w+)_NOTE = "(.+)"$', src.read_text(encoding="utf-8"), re.M))
    assert set(notes) == {"FUND", "SPAC", "ADS", "SHARES", "CURRENCY"}
    assert plain.no_business({"warnings": notes["SPAC"]}) == "spac"
    assert plain.no_business({"warnings": f"düşük likidite, {notes['FUND']}"}) == "fund"
    assert plain.ADR_NOTE in notes["ADS"] and notes["SHARES"] == plain.SHARES_NOTE
    assert plain.CURRENCY_NOTE.search(notes["CURRENCY"] + " (EUR)")[1] == "EUR"
    src = src.read_text(encoding="utf-8")
    known = set(re.findall(r'^    \(\d+, \d+, "([^"]+)"\),$', src, re.M)) | {"Blank Check", "Fund"}
    assert len(known) > 8 and known <= set(sectors.US_SECTORS)


def test_bank_history_uses_interest_income(us_site):
    """Bankada sözleşme geliri yalnızca komisyondur; satış faiz gelirinden okunur (ADR-047)."""

    def row(ticker, concept, year, value):
        return {"ticker": ticker, "concept": concept, "frame": f"CY{year}", "value": value}

    fees, interest = search_names = (main.SEC_CONTRACT[0], main.SEC_LENDING[0])
    rows = [row("BANK", fees, y, 20.0) for y in (2023, 2024, 2025)]
    rows += [row("BANK", interest, y, 900.0) for y in (2024, 2025)]
    rows += [row("SHOP", fees, 2025, 500.0), row("SHOP", interest, 2025, 3.0)]
    _write(us_site, "sec_annual", rows)
    db.reload()
    assert [(r["year"], r["revenue"]) for r in main.sec_history("BANK")] == [
        (2024, 900.0),
        (2025, 900.0),
    ]
    assert main.sec_history("SHOP")[0]["revenue"] == 500.0
    # sitenin okuduğu her kalem senkronda isteniyor
    wanted = {c for names in main.SEC_LABELS.values() for c in names}
    assert set(search_names) <= wanted
    assert wanted <= set(re.findall(r"'(\w+)'", sync.TABLES["sec_annual"]))


def test_strategy_table_keeps_its_companies():
    """`karlilik` ön kayıtlıdır: brüt kâr kalemi olmayan ~5.000 şirket sec_pit'e girmez."""
    sql = sync.TABLES["sec_pit"]
    assert "cik IN (SELECT cik" in sql and "('GrossProfit', 'CostOfRevenue')" in sql
