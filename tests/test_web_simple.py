"""Sade görünüm (ADR-044): sözlük ve açıklama kutucuğu, karne, sade liste, ana sayfa (ağsız)."""

from __future__ import annotations

import re
import shutil
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import webdata
from app import config, db, glossary, insights, main, plain
from app.whatif import add_months

TEMPLATES = Path(main.__file__).parent / "templates"


@pytest.fixture
def scratch_site(site, tmp_path):
    """Paylaşılan veriyi bozmadan değiştirilebilen ayrı bir veri klasörü."""
    folder = tmp_path / "data"
    shutil.copytree(site, folder)
    config.DATA_DIR = folder
    db.reload()
    yield folder
    config.DATA_DIR = site
    db.reload()


def _write(folder: Path, name: str, rows: list[dict]) -> None:
    pq.write_table(pa.Table.from_pylist(rows), folder / f"{name}.parquet")


# ----------------------------------------------------------------- sözlük
def test_every_term_used_in_templates_is_in_the_glossary():
    used: set[str] = set(main.COL_TERMS.values())
    for path in TEMPLATES.glob("*.html"):
        text = path.read_text(encoding="utf-8")
        used |= set(re.findall(r"\b[tq]\('(\w+)'", text))
        used |= set(re.findall(r"data-term=\"(\w+)\"", text))
        used |= set(re.findall(r"term\('(\w+)'", text))
        for keys in re.findall(r"explain\(\[([^\]]*)\]", text):
            # "'kap' if p == 'bist' else 'sec'": koşulun içindeki söz terim değildir
            used |= set(re.findall(r"'(\w+)'", re.sub(r"if .*? else", "", keys)))
    assert len(used) > 40 and not used - set(glossary.TERMS)


def test_scorecard_terms_are_in_the_glossary(site):
    from app import plain

    source = Path(plain.__file__).read_text(encoding="utf-8")
    keys = set(re.findall(r"\"(\w+)\"\s*\n?\s*\)", source)) & set(glossary.TERMS)
    assert {"pe", "roe", "sales_growth", "debt_to_equity", "trend", "vol", "dividend"} <= keys


def test_guide_groups_cover_each_term_once():
    keys = [k for _, _, ks in glossary.GROUPS for k in ks]
    assert len(keys) == len(set(keys)) and set(keys) == set(glossary.TERMS)
    assert set(glossary.READ) <= set(glossary.TERMS)


def test_terms_json_is_cached_and_versioned(client):
    page = client.get("/").text
    url = re.search(r'data-terms="([^"]+)"', page).group(1)
    r = client.get(url)
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    terms = r.json()
    assert set(terms) == set(glossary.TERMS)
    assert terms["pe"]["t"].startswith("F/K") and "ucuz" in terms["pe"]["r"]
    # Giriş yapılmadan sözlük de görünmez
    from fastapi.testclient import TestClient

    anon = TestClient(main.app).get(url, follow_redirects=False)
    assert anon.status_code in (302, 303, 307, 401)


def test_guide_has_an_anchor_for_every_term(client):
    page = client.get("/rehber").text
    for key in glossary.TERMS:
        assert f'id="t-{key}"' in page
    assert "Önce bunları bil" in page and glossary.READ["reel"] in page


def test_explanations_are_not_browser_tooltips():
    """`title=` telefonda hiç açılmaz: terimler kutucukla (t/q makroları) açıklanır."""
    for path in TEMPLATES.glob("*.html"):
        assert "<abbr" not in path.read_text(encoding="utf-8"), path.name


# ----------------------------------------------------------------- hisse sayfası
def test_stock_without_accounts_says_so_first(client, scratch_site):
    """Bilançosu olmayan hissede "ne ucuz ne pahalı" yazmaz; eksik, cevaplardan önce söylenir."""
    rows = pq.read_table(scratch_site / "bist_screen.parquet").to_pylist()
    row = next(r for r in rows if r["symbol"] == "BBB02")
    row.update(dict.fromkeys((*plain.ACCOUNTS, "f_score", "f_score_n", "report_end")))
    row.update(value_score=0.4, warnings="bilanço verisi yok", liquid=True)
    _write(scratch_site, "bist_screen", rows)
    db.reload()
    page = client.get("/bist/BBB02").text
    card = page.split('id="karne"')[1].split("</section>")[0]
    assert 0 < card.index("bilançosu sitede yok") < card.index('<ul class="kn">')
    assert "Ucuz mu, pahalı mı?" not in card and "ne pahalı" not in card
    assert "<b>40</b>" not in page.split('id="sayilar"')[1].split("</details>")[0]
    assert client.get("/bist").status_code == 200


def test_stock_page_opens_with_the_scorecard(client, scratch_site):
    sym = webdata.symbols()[0] if hasattr(webdata, "symbols") else "AAA01"
    rows = pq.read_table(scratch_site / "bist_screen.parquet").to_pylist()
    for i, r in enumerate(rows):
        r.update(
            value_score=0.9 - i / 50,
            earnings_yield=0.16,
            book_to_price=0.8,
            fcf_yield=0.05,
            risk_score=0.2,
            composite_score=0.8 - i / 100,
            rank=i + 1,
            roe=0.4 - i / 100,
            pe=6.0 + i,
            vol_3m=0.6,
            max_dd_1y=-0.35,
            debt_to_equity=0.3,
            revenue_growth_real=-0.05,
            liquid=True,
        )
    _write(scratch_site, "bist_screen", rows)
    names = [r["symbol"] for r in rows]
    _write(
        scratch_site,
        "bist_index_members",
        [
            {"symbol": s, "index_code": code, "date": date(2026, 12, 18)}
            for i, s in enumerate(names)
            for code in (["XBANK"] if i % 2 else ["XGIDA", "XT10Y", "XKTUM"])
        ],
    )
    db.reload()
    page = client.get(f"/bist/{sym}").text
    card = page.split('id="karne"')[1].split("</section>")[0]
    assert "Ucuz tarafta" in card and "İyi kazanıyor" in card and "Çok oynak" in card
    assert "satışları küçülüyor" in card and "Tarama sinyalidir" in card
    assert "son 10 yılda düzenli ödeyenler listesinde" in card and 'data-term="dividend"' in card
    assert "Gıda" in page and 'href="/bist?sektor=' in page and "Katılım esaslarına uygun" in page
    # Aynı iş kolundakiler: hissenin kendisi de listede, bankalar değil
    same = page.split('id="h-benzer"')[1].split("</section>")[0]
    assert f'href="/bist/{names[0]}" aria-current="page"' in same
    assert f'href="/bist/{names[2]}"' in same and f'href="/bist/{names[1]}"' not in same
    # Karne fiyat grafiğinden önce gelir, ayrıntılar kapalı bölümlerdedir
    assert page.index('id="karne"') < page.index("Fiyat geçmişi</h2>") < page.index('id="risk"')
    for key in ("finansallar", "sayilar", "risk", "yillar", "sert-gunler", "ya-alsaydim"):
        assert re.search(rf'id="{key}">\s*<details class="fold">', page), key


def test_stock_page_works_without_screen_row(client, site):
    """Tarama tablosunda olmayan (delist) hissenin sayfası da açılır; yalnız fiyat soruları kalır."""
    page = client.get(f"/bist/{webdata.DELISTED}")
    assert page.status_code == 200
    assert "Ucuz mu, pahalı mı?" not in page.text and "Fiyat geçmişi" in page.text


# ----------------------------------------------------------------- listeler
def test_bist_list_is_simple_by_default_and_filters_by_sector(client, scratch_site):
    rows = pq.read_table(scratch_site / "bist_screen.parquet").to_pylist()
    names = [r["symbol"] for r in rows]
    # Endeks üyeliği yüklenmeden önce sektör ve temettü süzgeci yok
    (scratch_site / "bist_index_members.parquet").unlink(missing_ok=True)
    db.reload()
    page = client.get("/bist").text
    assert 'data-pick="sector"' not in page and 'data-only="dividend"' not in page
    assert 'class="data sortable simple"' in page and "Bütün sayılar" in page
    _write(
        scratch_site,
        "bist_index_members",
        [
            {"symbol": names[0], "index_code": "XBANK", "date": date(2026, 12, 18)},
            {"symbol": names[0], "index_code": "XTMTU", "date": date(2026, 12, 18)},
            {"symbol": names[1], "index_code": "XGIDA", "date": date(2026, 12, 18)},
        ],
    )
    db.reload()
    page = client.get("/bist", params={"sektor": "Banka"}).text
    assert '<option value="Banka" selected>' in page and 'data-only="dividend"' in page
    row = re.search(rf'<tr [^>]*data-search="{names[0]} [^>]*>', page).group(0)
    assert 'data-dividend="1"' in row and 'data-katilim="0"' in row and 'data-sector="Banka"' in row


def test_us_list_filters_by_sector_on_the_server(client, scratch_site):
    rows = pq.read_table(scratch_site / "us_screen.parquet").to_pylist()
    for i, r in enumerate(rows):
        r["sector"] = "Energy" if i == 0 else "Technology" if i == 1 else None
    _write(scratch_site, "us_screen", rows)
    db.reload()
    label = main.sectors.us_label("Energy")
    page = client.get("/abd", params={"sektor": label}).text
    assert f'href="/abd/{rows[0]["ticker"]}"' in page
    assert f'href="/abd/{rows[1]["ticker"]}"' not in page
    # Bilinmeyen sektör adı süzgeç sayılmaz, sorguya da karışmaz
    odd = client.get("/abd", params={"sektor": "x' OR 1=1 --"})
    assert odd.status_code == 200 and f'href="/abd/{rows[1]["ticker"]}"' in odd.text


# ----------------------------------------------------------------- ana sayfa
def test_asset_race_scales_bars_around_zero():
    month = date(2026, 11, 1)
    rows = [
        {"asset": "Altın (gram, TL)", "real_try": 0.30, "nominal_try": 0.7, "usd": 0.4},
        {"asset": "USD/TRY", "real_try": -0.10, "nominal_try": 0.2, "usd": 0.0},
        {"asset": "Bilinmeyen", "real_try": float("nan"), "nominal_try": 0.2, "usd": None},
    ]
    race = main.asset_race([{**r, "month": month} for r in rows])
    assert race["zero"] == 25.0 and race["beat"] == 1 and race["month"] == month
    gold, usd = race["rows"]
    assert (gold["name"], gold["now"], gold["width"]) == ("Gram altın", pytest.approx(170), 75.0)
    assert (usd["name"], usd["width"]) == ("Dolar", 25.0)
    assert main.asset_race([]) is None


def test_home_is_plain_and_keeps_the_disclaimer(client, site):
    page = client.get("/").text
    assert "Bir yıl önceki 100 TL" in page and 'class="race panel"' in page
    assert "Şu an bilmen gerekenler" in page and "Bir yıl önce 100 TL olan alışveriş" not in page
    assert "tarama sinyalidir" in page and config.DISCLAIMER in page
    # Her öne çıkan bulgu tek cümledir ve kendi başlığını taşır
    facts = main.highlights()
    assert 1 <= len(facts) <= 4
    assert all(f["plain"] and not f["title"].startswith("Son ") for f in facts)


@pytest.mark.parametrize(
    "path",
    [
        *("/", "/portfoy", "/portfoy/duzenle", "/bist", "/abd", "/abd?q=u0", "/cikarimlar"),
        *("/haberler?q=rapor", "/senaryo", "/hareketler", "/krizler", "/sinyaller", "/strateji"),
        *("/varliklar", "/konut", "/otomobil?q=toyota", "/rehber", "/veri"),
        *("/bist/AAA01", "/abd/U000"),
    ],
)
def test_pages_open_without_template_leftovers(client, path):
    """Şablonda makro adı sayfa değişkeniyle çakışınca ekrana "<Macro 'q'>" yazılıyordu."""
    r = client.get(path)
    assert r.status_code == 200
    assert "Macro &#39;" not in r.text and "<Macro" not in r.text and "Undefined" not in r.text


def test_search_text_survives_in_the_box(client):
    assert 'name="q" value="TOYOTA"' in client.get("/otomobil", params={"q": "TOYOTA"}).text
    assert 'name="q" value="rapor"' in client.get("/haberler", params={"q": "rapor"}).text


def test_sortable_headers_sort_when_their_label_is_tapped():
    """Terim bağlantısı (t) başlık yazısının kendisi olursa dokunuş sıralamaz, açıklama açar."""
    for path in TEMPLATES.glob("*.html"):
        text = path.read_text(encoding="utf-8")
        for table in re.findall(r'<table class="[^"]*sortable.*?</thead>', text, re.S):
            assert not re.search(r"<th[^>]*>\s*\{\{\s*t\(", table), path.name


def test_navigation_reaches_every_page(client):
    page = client.get("/rehber").text
    nav = page.split('<nav class="main"')[1].split("</nav>")[0]
    for href in (
        *("/", "/portfoy", "/bist", "/abd", "/cikarimlar", "/haberler", "/senaryo", "/hareketler"),
        *("/krizler", "/sinyaller", "/strateji", "/varliklar", "/konut", "/otomobil"),
        *("/rehber", "/veri"),
    ):
        assert f'href="{href}"' in nav, href


# ----------------------------------------------------------------- yayını duran kaynak
CAR = "Otomobil (kasko değer endeksi)"


def _car_list_ends(folder: Path, behind: int) -> date:
    """Kasko listesi son TÜFE ayından ``behind`` ay önce durmuş gibi yazar; öteki seriler sürer."""
    last = add_months(db.one("SELECT max(date)::DATE AS d FROM cpi")["d"], -behind)
    idx = [
        {"list_month": add_months(last, -i), "index_value": 200.0 * 0.98**i}
        for i in range(13, -1, -1)
    ]
    _write(folder, "kasko_index", idx)
    _write(
        folder,
        "kasko_brand_retention",
        [
            {
                "brand": f"MARKA{i}",
                "median_real_12m": 0.1 - i / 50,
                "median_usd_12m": 0.0,
                "median_value_try": 1e6,
                "models": 9,
            }
            for i in range(6)
        ],
    )
    returns = db.rows("SELECT * FROM asset_returns")
    _write(
        folder, "asset_returns", [{**r, "month": last} if r["asset"] == CAR else r for r in returns]
    )
    monthly = db.rows("SELECT * FROM asset_monthly")
    _write(folder, "asset_monthly", [r for r in monthly if r["asset"] != CAR or r["month"] <= last])
    db.reload()
    return last


def test_stopped_car_list_is_not_shown_as_the_last_year(scratch_site, client):
    """TSB listesi 1 Ocak 2027'de duruyor: eski yıl, ötekilerin yanında "son 12 ay" görünmesin."""

    def shown() -> tuple[bool, int, bool]:
        race = [r["asset"] for r in main.asset_race(insights.asset_rows(12))["rows"]]
        page = client.get("/otomobil").text
        return CAR in race, len(insights.cars()), "bu listeyi 2027'den beri toplu" in page

    last = _car_list_ends(scratch_site, 0)
    assert shown() == (True, 2, False)
    assert f"Son liste: <b>{insights.ay(last)}</b>" in client.get("/otomobil").text
    # Liste durdu ama hâlâ yeni sayılır: sayfa söyler, kıyaslar sürer
    _car_list_ends(scratch_site, 2)
    assert shown() == (True, 2, True)
    last = _car_list_ends(scratch_site, 6)
    assert shown() == (False, 0, True)
    assert CAR not in " ".join(i.text for i in insights.assets())
    # "Ya alsaydım?": donmuş son değer bugünkü değer diye kıyaslanmaz, nedeni yazılır
    page = client.get("/senaryo", params={"v": "usd"}).text
    assert f"Otomobil (son veri {last:%m.%Y})" in page
    own = client.get("/senaryo", params={"v": "otomobil"})  # kendi senaryosu son verisinde biter
    assert own.status_code == 200 and "Otomobil" in own.text
