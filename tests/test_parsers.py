"""Ayrıştırıcı testleri: gerçek kaynaklardan kırpılmış örnek dosyalarla, ağ yok."""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path

import httpx
import pandas as pd
import pytest
from openpyxl import Workbook

from finans_radar.core.redact import redact
from finans_radar.ingest.connectors import bist, eodhd, fred, kap, massive, sec, tcmb, tsb

FIX = Path(__file__).parent / "fixtures"


def _xlsx(rows: list[list], sheet: str = "Sheet1") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# Borsa İstanbul verisi repoya konmaz: bülten testleri gerçek başlık yapısıyla sahte satırlar kullanır
TR_HEADER_2026 = (
    "TARIH;ISLEM  KODU;BULTEN ADI;PAZAR GRUBU;PAZAR;YAPISAL BAZDA PIYASA ALT BOLUMU;"
    "ENSTRUMAN GRUBU;ENSTRUMAN TIPI;ENSTRUMAN SINIFI;ISLEM YONTEMI;PIYASA YAPICI;"
    "BIST 100 ENDEKS;BIST 30 ENDEKS;BRUT TAKAS;OZSERMAYE HALI;GECICI DURDURMA;"
    "ONCEKI KAPANIS FIYATI;ACILIS FIYATI;ACILIS SEANSI FIYATI;EN DUSUK FIYAT;EN YUKSEK FIYAT;"
    "KAPANIS FIYATI;KAPANIS SEANSI FIYATI;DEGISIM (%);BEKLEYEN EN IYI ALIS;BEKLEYEN EN IYI SATIS;"
    "A.O.F;TOPLAM ISLEM HACMI;TOPLAM ISLEM ADEDI;TOPLAM SOZLESME SAYISI;REFERANS FIYAT;"
    "BIST KATILIM TUM ENDEKS"
)
EN_HEADER = "TRADE DATE;" + ";".join(["X"] * (TR_HEADER_2026.count(";")))


def _bulletin(header: str, rows: list[str]) -> bytes:
    return ("\n".join([header, EN_HEADER, *rows]) + "\n").encode("cp1254")


def test_equity_bulletin_keeps_only_equities_and_etfs():
    rows = [
        "2026-12-17;AAAA.E;AAAA SANAYI;;Z;MSPOT;EQT;MSPOTEQT;C;SI;0;1;0;0;;0;"
        "10.00;10.10;10.10;9.90;10.60;10.50;10.50;5.0;10.4;10.5;10.31;1000000;97000;850;0;1",
        "2026-12-17;AAAA.AOF;AAAA AOF;;Z;MSPOT;AOF;MSPOTAOF;C;SI;0;0;0;0;;0;"
        "0;0;0;0;0;0;0;0;0;0;0;0;0;0;0;0",
        "2026-12-17;FONX.F;FON ETF;;Z;MSPOT;ETF;MSPOTETF;C;SI;0;0;0;0;;0;"
        "5;5;5;5;5;5;5;0;5;5;5;100;20;2;0;0",
    ]
    df = bist.parse_equity_bulletin(_bulletin(TR_HEADER_2026, rows))
    assert set(df["code"]) == {"AAAA.E", "FONX.F"}
    row = df[df["symbol"] == "AAAA"].iloc[0]
    assert row["trade_date"] == date(2026, 12, 17)
    assert row["close"] == pytest.approx(10.50)
    assert row["prev_close"] == pytest.approx(10.00)
    assert row["in_bist100"] == 1 and row["in_participation_all"] == 1
    assert list(df.columns) == list(bist.EQUITY_SCHEMA)


def test_equity_bulletin_old_header_format():
    header = TR_HEADER_2026.replace("PAZAR GRUBU", "A_B_C_D GRUBU").replace(
        ";BIST KATILIM TUM ENDEKS", ""
    )
    row = (
        "2016-01-04;BBBB.E;BBBB A.S.;A;Z;MSPOT;EQT;MSPOTEQT;C;SI;0;0;0;0;;0;"
        "6.16;6.14;6.14;6.02;6.14;6.03;6.03;-2.11;6.02;6.03;6.05;290704;48025;200;0"
    )
    df = bist.parse_equity_bulletin(_bulletin(header, [row]))
    assert df.iloc[0]["trade_date"] == date(2016, 1, 4)
    assert df.iloc[0]["market_group"] == "A"
    assert pd.isna(df.iloc[0]["in_participation_all"])


def test_equity_bulletin_dotted_date_is_day_first():
    # Haziran 2020'nin ilk günlerinde bültenler tarihi '8.06.2020' biçiminde yazmış; ay-önce
    # okununca 6 Ağustos oluyor ve o günün gerçek verisiyle çakışıyordu
    row = (
        "8.06.2020;BBBB.E;BBBB A.S.;;Z;MSPOT;EQT;MSPOTEQT;C;SI;0;1;0;0;;0;"
        "12.72;12.73;12.80;12.60;12.64;12.64;12.64;-0.6;12.6;12.7;12.77;751444228;58000;35314;0;1"
    )
    df = bist.parse_equity_bulletin(_bulletin(TR_HEADER_2026, [row]))
    assert df.iloc[0]["trade_date"] == date(2020, 6, 8)


def test_to_datetime_reads_dotted_dates_day_first():
    from finans_radar.core.frames import to_datetime

    s = pd.Series(["1.06.2020", "12.06.2020", "2020-06-12", None, "13.06.2020 18:30:00"])
    out = list(to_datetime(s))
    assert [d.date() if pd.notna(d) else None for d in out] == [
        date(2020, 6, 1),
        date(2020, 6, 12),
        date(2020, 6, 12),
        None,
        date(2020, 6, 13),
    ]
    assert out[4].hour == 18
    # Noktasız seri eskisi gibi
    iso = to_datetime(pd.Series(["2026-12-17", "2026-12-18"]), utc=True)
    assert str(iso.dt.tz) == "UTC" and iso.iloc[1].day == 18


def test_index_csv():
    raw = (
        "KAYIT SIRA;ENDEKS KODU;ENDEKSLER;ENDEKSLERIN INGILIZCE ISIMLERI;KUR TURU;TARIH;"
        "KAPANIS;ACILIS;EN DUSUK;EN YUKSEK\n"
        "ORDER;INDEX CODE;X;X;X;X;X;X;X;X\n"
        "1;XTEST;TEST ENDEKS;TEST INDEX;TRY;17/12/2026;100.5;99;98;101\n"
    ).encode("cp1254")
    df = bist.parse_index_csv(raw, "price")
    assert df.iloc[0]["date"] == date(2026, 12, 17)
    assert df.iloc[0]["close"] == pytest.approx(100.5)
    assert df.iloc[0]["index_kind"] == "price"


def test_index_members():
    raw = (
        "BILESEN KODU;BULTEN_ADI;ENDEKS KODU;ENDEKS ADI;ENDEKS INGILIZCE ADI;TARIH(GG/AA/YYYY)\n"
        "CONSTITUENT CODE;X;X;X;X;X\n"
        "AAAA.E;AAAA SANAYI;XTEST;TEST;TEST;18/12/2026\n"
    ).encode("cp1254")
    df = bist.parse_index_members(raw)
    assert df.iloc[0]["symbol"] == "AAAA" and df.iloc[0]["index_code"] == "XTEST"
    assert df.iloc[0]["date"] == date(2026, 12, 18)


def test_gold_bulletin():
    rows = [
        [None, None, None, None, None, None],
        [None, "ALTIN", None, "TÜMÜ", "STANDART", "STANDART DIŞI"],
        [None, "Kapanış Fiyatı", "TRY/KG", 6124000, 6124000, "-"],
        [None, None, "USD/ONS", 3700.5, 3700.5, "-"],
        [None, "GÜMÜŞ", None, "TÜMÜ", "STANDART", "STANDART DIŞI"],
        [None, "Kapanış Fiyatı", "TRY/KG", 71500, 71500, "-"],
    ]
    df = bist.parse_gold_bulletin(_xlsx(rows, "T+0 Fiyat İstatistikleri"), date(2026, 12, 17))
    gold = df[(df["metal"] == "ALTIN") & (df["unit"] == "TRY/KG")].iloc[0]
    assert gold["value_all"] == 6124000
    assert pd.isna(gold["value_non_standard"])
    assert set(df["metal"]) == {"ALTIN", "GÜMÜŞ"}


def test_tlref_utf16():
    text = (
        "Tarih (GG.AA.YYYY) / Date;Endeks Kodu;Endeksler;Endeksler EN;Kur;Seans;Kapanış;En Düşük;En Yüksek\n"
        "14.06.2019;BISTTLREF;BIST TLREF ENDEKSI;BIST TLREF INDEX;TL;1;1000;1000;1000\n"
    )
    df = bist.parse_tlref_index(text.encode("utf-16"))
    assert df.iloc[0]["date"] == date(2019, 6, 14)
    assert df.iloc[0]["close"] == 1000


def test_tcmb_fx_xml():
    df = tcmb.parse_fx_xml((FIX / "tcmb_fx_sample.xml").read_bytes())
    usd = df[df["currency"] == "USD"].iloc[0]
    assert usd["date"] == date(2026, 12, 17)
    assert usd["forex_buying"] == pytest.approx(51.2131)


def test_fred_csv_handles_missing_dot():
    df = fred.parse_fredgraph_csv((FIX / "fred_sample.csv").read_bytes(), "DGS10")
    assert len(df) == 3
    assert pd.isna(df.iloc[1]["value"])
    assert df.iloc[2]["value"] == pytest.approx(4.20)


KAP_HTML = """
<html><body>
<div>Sunum Para Birimi 1.000.000 TL Finansal Tablo Niteliği Konsolide</div>
<table class="financial-table tbl_general_role_210015">
 <tr><td class="context-header">Cari Dönem 30.09.2026 Current Period 30.09.2026</td>
     <td class="context-header">Önceki Dönem 31.12.2025 Previous Period 31.12.2025</td></tr>
 <tr class="general_role_210015-row-4 data-input-row presentation-enabled">
   <td><div class="gwt-Label multi-language-content content-tr">Ödenmiş Sermaye</div></td>
   <td class="taxonomy-context-value">1.380</td><td class="taxonomy-context-value">1.380</td></tr>
 <tr class="general_role_210015-row-5 data-input-row presentation-enabled">
   <td><div class="gwt-Label multi-language-content content-tr">Geçmiş Yıllar Zararları</div></td>
   <td class="taxonomy-context-value">(1.234,5)</td><td class="taxonomy-context-value"></td></tr>
</table></body></html>
"""


def test_kap_report_parser():
    meta = {
        "disclosureIndex": 1,
        "stockCodes": "THYAO",
        "year": 2026,
        "ruleType": "9 Aylık",
        "period": 3,
        "publishDate": "10.11.2026 18:30:00",
        "kapTitle": "THY",
    }
    df = kap.parse_report_html(KAP_HTML, meta)
    assert set(df["currency"]) == {"TL"}
    assert set(df["scale"]) == {1_000_000.0}
    capital = df[(df["label"] == "Ödenmiş Sermaye") & (df["col_no"] == 0)].iloc[0]
    assert capital["value"] == 1380
    assert capital["col_header"].startswith("Cari Dönem")
    loss = df[df["label"] == "Geçmiş Yıllar Zararları"]
    assert len(loss) == 1 and loss.iloc[0]["value"] == pytest.approx(-1234.5)
    assert str(df["publish_ts"].iloc[0].tz) == "UTC"


@pytest.mark.parametrize(
    ("text", "expected"),
    [("85.290", 85290.0), ("1.234,56", 1234.56), ("(12)", -12.0), ("-", None), ("", None)],
)
def test_kap_number(text, expected):
    assert kap.parse_number(text) == expected


def test_tsb_kasko_excel():
    rows = [
        ["Aralık 2026"] + [None] * 5,
        ["Marka Kodu", "Tip Kodu", "Marka Adı", "Tip Adı", 2026, 2025],
        [3, 210, "ALFA ROMEO", "MITO 1.4", 0, 526071],
        [5, 100, "AUDI", "A3 1.5", 2500000, 0],
    ]
    df = tsb.parse_kasko_excel(_xlsx(rows, "Smarka"), "202612R1")
    assert len(df) == 2  # sıfır değerler atılır
    alfa = df[df["brand"] == "ALFA ROMEO"].iloc[0]
    assert alfa["model_year"] == 2025 and alfa["value_try"] == 526071
    assert alfa["brand_code"] == "3" and alfa["list_period"] == "Aralık 2026"


def test_sec_companyfacts_and_latest_filing():
    payload = {
        "cik": 320193,
        "entityName": "Apple Inc.",
        "facts": {
            "us-gaap": {
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "start": "2025-09-28",
                                "end": "2025-12-27",
                                "val": 42.0,
                                "accn": "a1",
                                "fy": 2026,
                                "fp": "Q1",
                                "form": "10-Q",
                                "filed": "2026-01-30",
                            }
                        ]
                    }
                }
            }
        },
    }
    df = sec.parse_companyfacts(payload, "AAPL")
    assert df.iloc[0]["cik"] == "0000320193"
    assert df.iloc[0]["filed"] == date(2026, 1, 30)
    subs = {"filings": {"recent": {"form": ["8-K", "10-Q"], "accessionNumber": ["x", "y"]}}}
    assert sec.latest_periodic_filing(subs) == "y"


def test_sec_companyfacts_reads_ifrs_filers():
    """20-F veren IFRS şirketinin (örnek) kalemleri ifrs-full'den okunur."""
    item = {"start": "2025-01-01", "end": "2025-12-31", "accn": "b1", "fy": 2025, "fp": "FY",
            "form": "20-F", "filed": "2026-04-01"}  # fmt: skip
    payload = {
        "cik": 1234567,
        "entityName": "Örnek IFRS Şirketi N.V.",
        "facts": {
            "ifrs-full": {
                "Revenue": {"units": {"USD": [{**item, "val": 500.0}]}},
                "ProfitLossAttributableToOwnersOfParent": {
                    "units": {"USD": [{**item, "val": -50.0}]}
                },
                "SomethingElse": {"units": {"USD": [{**item, "val": 1.0}]}},
            }
        },
    }
    df = sec.parse_companyfacts(payload, "STUV")
    assert set(df["taxonomy"]) == {"ifrs-full"}
    assert set(df["concept"]) == {"Revenue", "ProfitLossAttributableToOwnersOfParent"}
    assert df.loc[df["concept"] == "Revenue", "value"].iloc[0] == 500.0


def test_massive_dividends_skip_completed_months(monkeypatch):
    """Ek g: iki yıllık temettü geri doldurması her ay ~3 saat sürüyordu (dakikada 5 istek)."""
    from finans_radar.core.http import HttpClient
    from finans_radar.core.settings import Settings
    from finans_radar.ingest.base import FetchContext

    assert massive.month_windows(date(2026, 10, 20), date(2026, 12, 21)) == [
        (date(2026, 12, 1), date(2026, 12, 21), date(2026, 12, 31)),
        (date(2026, 11, 1), date(2026, 11, 30), date(2026, 11, 30)),
        (date(2026, 10, 1), date(2026, 10, 31), date(2026, 10, 31)),
    ]
    keys = {"window=2025-01-01_2025-12-31", "month=2026-01"}
    assert massive.covered(keys, date(2025, 6, 1), date(2025, 6, 30))
    assert massive.covered(keys, date(2026, 1, 1), date(2026, 1, 31))
    assert not massive.covered(keys, date(2026, 2, 1), date(2026, 2, 28))

    asked: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        asked.append(req.url.params["ex_dividend_date.gte"])
        return httpx.Response(200, json={"results": []})

    class Today(date):
        @classmethod
        def today(cls):
            return date(2026, 12, 21)

    monkeypatch.setattr(massive, "date", Today)
    monkeypatch.setenv("MASSIVE_API_KEY", "test-anahtar")
    http = HttpClient("test", transport=httpx.MockTransport(handler), min_interval={})
    http._min_interval = {}
    conn = massive.Massive(http, Settings(_env_file=None))
    ctx = FetchContext(
        start=date(2025, 12, 1), end=date(2026, 12, 21), keys=lambda: keys | {"month=2026-03"}
    )
    batches = list(conn.fetch("us_dividends", ctx))
    # tamamlanmış ve indirilmiş aylar (2026-01, 2026-03) atlanır; son iki ay hep yeniden
    assert "2026-01-01" not in asked and "2026-03-01" not in asked
    assert asked[:2] == ["2026-12-01", "2026-11-01"] and "2026-02-01" in asked
    assert "2025-12-01" not in asked  # eski window= dosyası ayı kapsıyor
    assert batches[0].key == "month=2026-12/to=2026-12-21" and batches[1].key == "month=2026-11"


def test_massive_paginate_stops_on_loops(monkeypatch):
    """21.12: bölünme geri doldurması saatlerce sayfaladı; tekrar eden next_url, aralık dışı
    sayfa ve sayfa sınırı sayfalamayı durdurur."""
    from finans_radar.core.http import HttpClient
    from finans_radar.core.settings import Settings
    from finans_radar.ingest.base import FetchContext

    calls = {"n": 0}
    mode = {"v": "loop"}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if mode["v"] == "loop":  # her sayfa aynı imleci döndürür
            rows = [
                {"ticker": "AAA", "execution_date": "2026-12-01", "split_from": 1, "split_to": 2}
            ]
            return httpx.Response(200, json={"results": rows, "next_url": "https://x/next?c=1"})
        if mode["v"] == "outside":  # süzgeç uygulanmıyor: sayfa 1 aralıkta, sonrası 1990'lar
            n = calls["n"]
            d = "2026-12-01" if n == 1 else "1995-01-01"
            rows = [{"ticker": f"T{n}", "execution_date": d, "split_from": 1, "split_to": 2}]
            return httpx.Response(200, json={"results": rows, "next_url": f"https://x/next?c={n}"})
        n = calls["n"]  # sonsuz ama farklı imleçler
        rows = [{"ticker": f"T{n}", "execution_date": "2026-12-01", "split_from": 1, "split_to": 2}]
        return httpx.Response(200, json={"results": rows, "next_url": f"https://x/next?c={n}"})

    monkeypatch.setenv("MASSIVE_API_KEY", "test-anahtar")
    http = HttpClient("test", transport=httpx.MockTransport(handler), min_interval={})
    http._min_interval = {}
    conn = massive.Massive(http, Settings(_env_file=None))
    ctx = FetchContext(start=date(2026, 11, 21), end=date(2026, 12, 21), keys=lambda: set())

    (b,) = list(conn.fetch("us_splits", ctx))
    assert calls["n"] == 2 and len(b.df) == 2  # ikinci sayfada aynı imleç: durdu

    mode["v"], calls["n"] = "outside", 0
    (b,) = list(conn.fetch("us_splits", ctx))
    assert calls["n"] == 2 and list(b.df["ticker"]) == ["T1"]

    mode["v"], calls["n"] = "endless", 0
    monkeypatch.setattr(massive, "MAX_PAGES", 7)
    rows = list(conn._paginate("/v3/reference/splits", {}, max_pages=massive.MAX_PAGES))
    assert calls["n"] == 7 and len(rows) == 7


def test_massive_paginate_keeps_cursor(monkeypatch):
    """`next_url` imleci sorgusundadır; boş `params` sözlüğü httpx'te sorguyu siliyordu ve her
    liste ilk 1000 satırda kesiliyordu (21.12.2026: iki yılın bölünmeleri ve her ayın temettüsü)."""
    from finans_radar.core.http import HttpClient
    from finans_radar.core.settings import Settings
    from finans_radar.ingest.base import FetchContext

    asked: list[dict[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        q = dict(req.url.params)
        asked.append(q)
        n = int(q.get("cursor", "1"))
        day = "2026-12-01" if "cursor" in q or "execution_date.gte" in q else "1995-01-01"
        rows = [{"ticker": f"T{n}", "execution_date": day, "split_from": 1, "split_to": 2}]
        nxt = f"https://api.massive.com/v3/reference/splits?cursor={n + 1}" if n < 4 else None
        return httpx.Response(200, json={"results": rows, "next_url": nxt})

    monkeypatch.setenv("MASSIVE_API_KEY", "test-anahtar")
    http = HttpClient("test", transport=httpx.MockTransport(handler), min_interval={})
    http._min_interval = {}
    conn = massive.Massive(http, Settings(_env_file=None))
    ctx = FetchContext(start=date(2026, 11, 21), end=date(2026, 12, 21), keys=lambda: set())
    (b,) = list(conn.fetch("us_splits", ctx))
    assert [q.get("cursor") for q in asked] == [None, "2", "3", "4"]
    assert sorted(b.df["ticker"]) == ["T1", "T2", "T3", "T4"]


def test_massive_grouped():
    payload = {
        "results": [
            {"T": "AAPL", "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 100, "vw": 1.2, "t": 0, "n": 10}
        ]
    }
    df = massive.parse_grouped(payload, date(2026, 12, 17))
    assert df.iloc[0]["ticker"] == "AAPL" and df.iloc[0]["close"] == 1.5


TUFE_HTML = """<table><tr><th>Ay-Yıl</th><th>TÜFE (Yıllık % Değişim)</th>
<th>TÜFE (Aylık % Değişim)</th></tr>
<tr><td>11-2026</td><td>30.08</td><td>1.11</td></tr>
<tr><td>10-2026</td><td>29,77</td><td>2,58</td></tr></table>"""

RATE_HTML = """<table><tr><td>Tarih</td><td>Borç Alma</td><td>Borç Verme</td></tr>
<tr><td>20.05.2010</td><td>-</td><td>7.00</td></tr>
<tr><td>23.10.26</td><td>34.50</td><td>39.00</td></tr></table>"""


def test_tcmb_inflation_html_keeps_decimal_point():
    df = tcmb.parse_tufe_html(TUFE_HTML)
    assert df.iloc[0]["date"] == date(2026, 11, 1)
    assert df.iloc[0]["yoy_pct"] == pytest.approx(30.08)
    assert df.iloc[1]["mom_pct"] == pytest.approx(2.58)


def test_tcmb_rate_html():
    df = tcmb.parse_rate_html(RATE_HTML, "policy")
    assert len(df) == 2
    assert pd.isna(df.iloc[0]["borrowing"]) and df.iloc[0]["lending"] == 7.0
    assert df.iloc[1]["date"] == date(2026, 10, 23)


def test_kap_companies_excel():
    rows = [
        ["Şirketler Listesi", None, None, None],
        [None] * 4,
        ["Kod", "Şirket Ünvanı", "Şehir", "Bağımsız Denetim Kuruluşu"],
        ["A", None, None, None],
        ["AAAA", "AAAA SANAYİ A.Ş.", "İSTANBUL", "X DENETİM"],
    ]
    df = kap.parse_companies_excel(_xlsx(rows))
    assert list(df["symbol"]) == ["AAAA"]


def test_eodhd_bulk():
    payload = [
        {
            "code": "AAAA",
            "exchange_short_name": "IS",
            "date": "2026-12-17",
            "open": 1,
            "high": 2,
            "low": 0.5,
            "close": 1.5,
            "adjusted_close": 1.4,
            "volume": 100,
        }
    ]
    df = eodhd.parse_bulk(payload, date(2026, 12, 17))
    assert df.iloc[0]["symbol"] == "AAAA" and df.iloc[0]["adjusted_close"] == 1.4


def test_redact_hides_keys():
    text = (
        "Client error for url 'https://eodhd.com/api/x?api_token=SECRET123&fmt=json' Bearer abc.def"
    )
    out = redact(text)
    assert "SECRET123" not in out and "abc.def" not in out


def _legacy_sheet(rows: list[list], with_open: bool) -> pd.DataFrame:
    header = [None, "HİSSE\nSENEDİNİN\nKODU", "HİSSE SENEDİNİN ADI", "ÖNCEKİ\nKAPANIŞ\nFİYATI"]
    header += ["AÇILIŞ\nFİYATI"] if with_open else []
    header += [
        "EN DÜŞÜK\nFİYAT",
        "EN YÜKSEK\nFİYAT",
        "KAPANIŞ\nFİYATI",
        "AĞIRLIKLI\nORTALAMA\nFİYAT",
    ]
    header += ["TOPLAM\nİŞLEM\nHACMİ", "TOPLAM\nİŞLEM \nADEDİ", "TOPLAM\nSÖZLEŞME\nSAYISI"]
    top = [[None] * len(header) for _ in range(9)]
    top[8][0] = "HİSSE SENETLERİ PİYASASI - ULUSAL PAZAR"
    return pd.DataFrame([*top, header, [None] * len(header), *rows])


def test_legacy_two_sessions_and_redenomination():
    from finans_radar.ingest.connectors.bist import combine_legacy_sessions, parse_legacy_session

    s1 = parse_legacy_session(
        {
            "N1- 1": _legacy_sheet(
                [
                    [
                        None,
                        "AAAAA.E",
                        "A ŞİRKETİ",
                        8300,
                        8200,
                        8400,
                        8350,
                        8300,
                        830e6,
                        100_000,
                        10,
                    ],
                    [None, "BBBBB.V", "VARANT", 10, 10, 10, 10, 10, 1e6, 100, 1],
                ],
                with_open=False,
            ),
            "Endeksler": pd.DataFrame([[1, 2]]),
        }
    )
    s2 = parse_legacy_session(
        {
            "N2- 1": _legacy_sheet(
                [[None, "AAAAA.E", "A ŞİRKETİ", 8350, 8300, 8500, 8450, 8400, 1680e6, 200_000, 20]],
                with_open=False,
            )
        }
    )
    df = combine_legacy_sessions(s1, s2, date(2004, 12, 29))
    assert list(df["symbol"]) == ["AAAAA"]  # varant elendi
    row = df.iloc[0]
    assert row["prev_close"] == 8.3 and row["close"] == 8.45  # 2. seans kapanışı, /1000
    assert row["low"] == 8.2 and row["high"] == 8.5
    assert row["traded_value"] == 2510.0  # (830e6 + 1680e6) / 1e6
    assert row["traded_volume"] == 300.0
    assert row["num_trades"] == 30
    assert row["market"] == "HİSSE SENETLERİ PİYASASI - ULUSAL PAZAR"

    only_s1 = combine_legacy_sessions(s1, None, date(2010, 1, 4))
    assert only_s1.iloc[0]["close"] == 8350  # 2005 sonrası ölçek değişmez


def test_nasdaqtraded_parse():
    from finans_radar.ingest.connectors.nasdaqtrader import parse_nasdaqtraded

    text = (
        "Nasdaq Traded|Symbol|Security Name|Listing Exchange|Market Category|ETF|Round Lot Size|"
        "Test Issue|Financial Status|CQS Symbol|NASDAQ Symbol|NextShares\n"
        "Y|AAA|A Corp Common Stock|Q|Q|N|100|N|N||AAA|N\n"
        "Y|BBB|B Fund ETF|P| |Y|100|N||BBB|BBB|N\n"
        "Y|ZZZT|Test Issue|Q|G|N|100|Y|N||ZZZT|N\n"
        "File Creation Time: 1218202612:00|||||||||||\n"
    )
    df = parse_nasdaqtraded(text)
    assert list(df["symbol"]) == ["AAA", "BBB"]
    assert list(df["exchange"]) == ["NASDAQ", "NYSE Arca"]
    assert df.iloc[0]["nasdaq_tier"] == "Global Select"
    assert list(df["is_etf"]) == [0, 1]


def test_tiingo_parse_and_universe():
    from finans_radar.ingest.connectors.tiingo import parse_prices, pick_universe

    payload = [
        {
            "date": "2020-01-02T00:00:00.000Z",
            "open": 1,
            "high": 2,
            "low": 0.5,
            "close": 1.5,
            "volume": 10,
            "adjOpen": 1,
            "adjHigh": 2,
            "adjLow": 0.5,
            "adjClose": 1.5,
            "adjVolume": 10,
            "divCash": 0.0,
            "splitFactor": 1.0,
        }
    ]
    df = parse_prices(payload, "BRK-B")
    assert df.iloc[0]["date"] == date(2020, 1, 2) and df.iloc[0]["adj_close"] == 1.5
    assert df.iloc[0]["symbol"] == "BRK-B"
    universe = pd.DataFrame(
        {"index_code": ["SP500", "NDX100", "SP500"], "symbol": ["BRK.B", "AAPL", "AAPL"]}
    )
    assert pick_universe(universe) == ["AAPL", "BRK-B"]
    assert pick_universe(universe, limit=1) == ["AAPL"]


def test_watchlist_extends_us_universe():
    from finans_radar.ingest.connectors.tiingo import pick_universe
    from finans_radar.ingest.connectors.wikipedia import parse_watchlist, with_watchlist

    assert parse_watchlist(" abcd, WXYZ;qrst  brk.b x$y ABCD") == ["ABCD", "WXYZ", "QRST", "BRK.B"]
    assert parse_watchlist(None) == []
    universe = pd.DataFrame(
        {
            "index_code": ["SP500", "NDX100"],
            "symbol": ["MSFT", "AAPL"],
            "name": ["Microsoft", "Apple"],
        }
    )
    out = with_watchlist(universe, "MSFT, QRST, WXYZ")
    # Endekste olan sembol tekrar eklenmez; yeniler WATCH koduyla gelir ve Tiingo'da önceliklidir
    assert list(out["symbol"]) == ["MSFT", "AAPL", "QRST", "WXYZ"]
    assert list(out["index_code"]) == ["SP500", "NDX100", "WATCH", "WATCH"]
    assert pick_universe(out, limit=3) == ["QRST", "WXYZ", "AAPL"]
    assert with_watchlist(universe, "") is universe


def test_tiingo_plan_respects_monthly_symbol_budget():
    """Tiingo anahtarı siteyle paylaşılır: ayda en fazla `budget` farklı sembol (ADR-041)."""
    from finans_radar.ingest.connectors.tiingo import plan_symbols

    universe = pd.DataFrame(
        {
            "index_code": ["WATCH", "WATCH", "NDX100", "NDX100", "SP500", "SP500", "SP500"],
            "symbol": ["KLMN", "FGHI", "AAPL", "MSFT", "BRK.B", "JPM", "KO"],
        }
    )
    keys = {
        "symbol=AAPL/month=2026-10",  # endeks hissesi, eskiden indirilmiş
        "symbol=MSFT/month=2026-11",
        "symbol=KLMN/month=2026-12",  # bu ay indirildi: bütçeye sayılır, tekrar istenmez
    }
    # izleme listesi, sonra hiç indirilmemişler (NDX, SP500 sırası), sonra en eski yenileme
    assert plan_symbols(universe, keys, "2026-12", budget=10) == [
        "FGHI", "BRK-B", "JPM", "KO", "AAPL", "MSFT"
    ]  # fmt: skip
    assert plan_symbols(universe, keys, "2026-12", budget=3) == ["FGHI", "BRK-B"]
    assert plan_symbols(universe, keys, "2026-12", budget=1) == []
    assert plan_symbols(universe, keys, "2026-12", budget=1, force=True) == ["KLMN"]


def test_tiingo_history_yields_to_us_session():
    from datetime import UTC, datetime

    from finans_radar.ingest.connectors.tiingo import us_session_reserved

    assert us_session_reserved(datetime(2026, 12, 21, 14, 45, tzinfo=UTC))  # pazartesi seans
    assert us_session_reserved(datetime(2026, 7, 20, 13, 35, tzinfo=UTC))  # yaz saati açılış
    assert not us_session_reserved(datetime(2026, 12, 21, 22, 30, tzinfo=UTC))  # gece işi
    assert not us_session_reserved(datetime(2026, 12, 20, 15, 0, tzinfo=UTC))  # pazar


def test_tiingo_fetch_stops_when_session_opens(monkeypatch):
    from datetime import UTC, datetime

    from finans_radar.core.http import HttpClient
    from finans_radar.core.settings import Settings
    from finans_radar.ingest.base import FetchContext
    from finans_radar.ingest.connectors import tiingo

    clock = iter(
        [datetime(2026, 12, 22, 12, 58, tzinfo=UTC), datetime(2026, 12, 22, 13, 1, tzinfo=UTC)]
    )

    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ARG003
            return next(clock)

    universe = pd.DataFrame({"index_code": ["WATCH", "WATCH"], "symbol": ["KLMN", "FGHI"]})
    monkeypatch.setattr(tiingo, "datetime", FakeDatetime)
    monkeypatch.setattr(tiingo, "fetch_us_universe", lambda http, watch: universe)
    monkeypatch.setenv("TIINGO_API_KEY", "test-anahtar")
    asked: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        asked.append(req.url.path)
        return httpx.Response(200, json=[])

    http = HttpClient("test", transport=httpx.MockTransport(handler), min_interval={})
    http._min_interval = {}
    conn = tiingo.Tiingo(http, Settings(_env_file=None))
    list(conn.fetch("us_history", FetchContext(start=date(2026, 12, 1), end=date(2026, 12, 22))))
    assert asked == ["/tiingo/daily/FGHI/prices"]  # 13:01 UTC: KLMN istenmeden durdu


def _wiki_table(n: int, col: str = "Symbol") -> str:
    rows = "".join(f"<tr><td>T{i:03d}</td><td>Firma {i}</td></tr>" for i in range(n))
    return f"<table><tr><th>{col}</th><th>Security</th></tr>{rows}</table>"


def test_us_universe_is_all_or_nothing():
    """Ek b: yarım ya da bozuk liste evreni bozmasın; hata hâlinde önceki görüntü geçerli kalır."""
    from finans_radar.core.http import HttpClient
    from finans_radar.ingest.connectors import wikipedia

    pages = {"S%26P_500": _wiki_table(503), "NASDAQ-100": _wiki_table(101, "Ticker")}

    def handler(req: httpx.Request) -> httpx.Response:
        body = next((v for k, v in pages.items() if k in str(req.url)), None)
        return httpx.Response(200, text=body) if body else httpx.Response(404)

    http = HttpClient("test", transport=httpx.MockTransport(handler), min_interval={})
    http._min_interval = {}
    df = wikipedia.fetch_us_universe(http, "KLMN FGHI")
    assert df.groupby("index_code").size().to_dict() == {"NDX100": 101, "SP500": 503, "WATCH": 2}
    pages["NASDAQ-100"] = _wiki_table(60, "Ticker")  # düzenleme ortasında yarım tablo
    with pytest.raises(ValueError, match="NDX100: 60 üye"):
        wikipedia.fetch_us_universe(http)
    del pages["NASDAQ-100"]  # sayfa alınamadı: yalnızca S&P 500'lük görüntü yazılmaz
    with pytest.raises(httpx.HTTPStatusError):
        wikipedia.fetch_us_universe(http)


def test_de_constituents_and_dax_annual():
    from finans_radar.ingest.connectors.wikipedia import parse_dax_annual, parse_de_constituents

    rows = "".join(f"<tr><td>X{i}.DE</td><td>Firma {i}</td><td>Sektör</td></tr>" for i in range(30))
    html = (
        "<table><tr><th>Ticker</th><th>Company</th><th>Prime Standard Sector</th></tr>"
        f"{rows}</table>"
        "<table><tr><th>Year</th><th>Closing level</th></tr>"
        "<tr><td>2024</td><td>19,909.14</td></tr><tr><td>2025</td><td>24,490.41</td></tr></table>"
    )
    df = parse_de_constituents(html, "DAX")
    assert len(df) == 30 and df.iloc[0]["symbol"] == "X0" and df.iloc[0]["ticker"] == "X0.DE"
    annual = parse_dax_annual(html)
    assert list(annual["close"]) == [19909.14, 24490.41]


def test_tuik_dataflows_and_csv():
    from finans_radar.ingest.connectors.tuik import flow_group, parse_dataflows, parse_sdmx_csv

    xml = b"""<?xml version="1.0"?>
<message:Structure xmlns:message="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/message"
  xmlns:structure="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure"
  xmlns:common="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common">
 <message:Structures><structure:Dataflows>
  <structure:Dataflow id="DF_SATIS_SEKLI_DURUMU_ILILCE_V3" agencyID="TR" version="1.0">
   <common:Name xml:lang="tr">Konut Sat\xc4\xb1\xc5\x9f \xc4\xb0statistikleri</common:Name>
   <common:Name xml:lang="en">House Sales</common:Name>
   <structure:Structure><Ref id="DSD_KONUT" version="1.2" agencyID="TR"/></structure:Structure>
  </structure:Dataflow>
  <structure:Dataflow id="DF_EMISYON" agencyID="TR" version="1.1">
   <common:Name xml:lang="tr">Emisyon</common:Name>
  </structure:Dataflow>
 </structure:Dataflows></message:Structures></message:Structure>"""
    flows = parse_dataflows(xml)
    assert list(flows["dataflow_id"]) == ["DF_SATIS_SEKLI_DURUMU_ILILCE_V3", "DF_EMISYON"]
    assert flows.iloc[0]["group"] == "housing" and pd.isna(flows.iloc[1]["group"])
    assert flows.iloc[0]["dsd_id"] == "DSD_KONUT" and flows.iloc[0]["dsd_version"] == "1.2"

    csv_text = (
        "DATAFLOW,FREQ,REF_AREA,SATIS_TUR,TIME_PERIOD,OBS_VALUE,OBS_STATUS\n"
        "TR:DF_KONUT_SATIS(1.0),M,TR100,_T,2026-11,25000,A\n"
        "TR:DF_KONUT_SATIS(1.0),M,TR100,_T,2026-10,,A\n"
    )
    df = parse_sdmx_csv(csv_text, "DF_KONUT_SATIS")
    assert len(df) == 1
    row = df.iloc[0]
    assert row["series_key"] == "M.TR100._T" and row["value"] == 25000
    assert row["dimensions"] == "FREQ=M;REF_AREA=TR100;SATIS_TUR=_T"

    labelled = (
        "DATAFLOW,FREQ: Frekans,REF_AREA: Bölge,TIME_PERIOD: Dönem,OBS_VALUE,OBS_VALUE\n"
        "TR:X(1.0),M: Aylık,TR100: İstanbul,2026-11,12,12\n"
    )
    df2 = parse_sdmx_csv(labelled, "X")
    assert df2.iloc[0]["series_key"] == "M.TR100" and df2.iloc[0]["value"] == 12
    assert flow_group("DF_MOTORLU_KARA_TASIT_MARKA_V2") == "vehicles"


def test_tcmb_fx_old_lira_is_redenominated():
    xml = (
        '<?xml version="1.0" encoding="ISO-8859-9"?>'
        '<Tarih_Date Date="12/01/1998" Tarih="01.12.1998">'
        '<Currency CurrencyCode="USD" Kod="USD"><Unit>1</Unit><CurrencyName>US DOLLAR</CurrencyName>'
        "<ForexBuying>301320</ForexBuying><ForexSelling>302770</ForexSelling></Currency>"
        "</Tarih_Date>"
    ).encode("iso-8859-9")
    df = tcmb.parse_fx_xml(xml)
    assert df.iloc[0]["forex_buying"] == pytest.approx(0.30132)


def test_tuik_generic_xml():
    from finans_radar.ingest.connectors.tuik import parse_sdmx_response

    xml = b"""<?xml version="1.0" encoding="utf-8"?>
<message:GenericData xmlns:message="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/message"
  xmlns:generic="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/data/generic">
 <message:DataSet>
  <generic:Series>
   <generic:SeriesKey><generic:Value id="FREQ" value="M"/><generic:Value id="REF_AREA" value="TR100"/></generic:SeriesKey>
   <generic:Obs><generic:ObsDimension id="TIME_PERIOD" value="2026-10"/><generic:ObsValue value="20000"/>
     <generic:Attributes><generic:Value id="OBS_STATUS" value="A"/></generic:Attributes></generic:Obs>
   <generic:Obs><generic:ObsDimension id="TIME_PERIOD" value="2026-11"/><generic:ObsValue value="21000.5"/></generic:Obs>
  </generic:Series>
 </message:DataSet>
</message:GenericData>"""
    df = parse_sdmx_response(xml, "DF_X")
    assert list(df["time_period"]) == ["2026-10", "2026-11"]
    assert list(df["value"]) == [20000.0, 21000.5]
    assert df.iloc[0]["series_key"] == "M.TR100" and df.iloc[0]["obs_status"] == "A"
    assert df.iloc[0]["dimensions"] == "FREQ=M;REF_AREA=TR100"


def test_tuik_structure_codes():
    from finans_radar.ingest.connectors.tuik import parse_structure

    xml = """<?xml version="1.0" encoding="utf-8"?>
<message:Structure xmlns:message="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/message"
  xmlns:structure="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure"
  xmlns:common="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common">
 <message:Structures>
  <structure:Codelists>
   <structure:Codelist id="CL_ILCE" agencyID="TR" version="1.0">
    <structure:Code id="TR100"><common:Name xml:lang="tr">İstanbul</common:Name></structure:Code>
    <structure:Code id="1103"><common:Name xml:lang="tr">Kadıköy</common:Name>
      <structure:Parent><Ref id="TR100"/></structure:Parent></structure:Code>
   </structure:Codelist>
  </structure:Codelists>
  <structure:DataStructures><structure:DataStructure id="DSD_X" version="1.0">
   <structure:DataStructureComponents><structure:DimensionList id="DimensionDescriptor">
    <structure:Dimension id="REF_AREA" position="1"><structure:LocalRepresentation>
     <structure:Enumeration><Ref id="CL_ILCE" version="1.0" agencyID="TR"/></structure:Enumeration>
    </structure:LocalRepresentation></structure:Dimension>
   </structure:DimensionList></structure:DataStructureComponents>
  </structure:DataStructure></structure:DataStructures>
 </message:Structures>
</message:Structure>""".encode()
    df = parse_structure(xml, "DSD_X")
    assert list(df["code_id"]) == ["TR100", "1103"]
    assert df.iloc[1]["name_tr"] == "Kadıköy" and df.iloc[1]["parent_id"] == "TR100"
    assert set(df["dimension_id"]) == {"REF_AREA"}


def test_sec_filings_parse():
    from finans_radar.ingest.connectors.sec import parse_filings

    subs = {
        "cik": "320193",
        "filings": {
            "recent": {
                "accessionNumber": [
                    "0000320193-26-000010",
                    "0000320193-26-000009",
                    "0000320193-08-000001",
                ],
                "filingDate": ["2026-11-01", "2026-10-30", "2003-01-01"],
                "reportDate": ["2026-09-27", "2026-10-30", ""],
                "acceptanceDateTime": ["2026-11-01T16:05:00.000Z", "2026-10-30T16:30:00.000Z", ""],
                "form": ["10-K", "8-K", "8-K"],
                "items": ["", "2.02,9.01", "8.01"],
                "primaryDocument": ["aapl-20260927.htm", "a8k.htm", "x.htm"],
                "primaryDocDescription": ["10-K", "8-K", "8-K"],
            }
        },
    }
    df = parse_filings(subs, "AAPL")
    assert list(df["form"]) == ["10-K", "8-K"]  # madde 2.02 öncesi (2004-08) elendi
    assert df.iloc[1]["items"] == "2.02,9.01"
    assert df.iloc[0]["url"] == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019326000010/aapl-20260927.htm"
    )
    assert str(df.iloc[0]["filing_date"]) == "2026-11-01"


def test_sec_filings_history_pages():
    """`recent` son 1.000 başvuru: eski 8-K 2.02 zamanları için ek sayfalar bir kez okunur."""
    from finans_radar.core.http import HttpClient
    from finans_radar.core.settings import Settings
    from finans_radar.ingest.base import FetchContext
    from finans_radar.ingest.connectors import sec as S

    page = {
        "accessionNumber": ["0000320193-15-000001", "0000320193-15-000002"],
        "filingDate": ["2015-07-21", "2015-07-01"],
        "reportDate": ["2015-07-21", ""],
        "acceptanceDateTime": ["2015-07-21T20:30:58.000Z", "2015-07-01T10:00:00.000Z"],
        "form": ["8-K", "4"],
        "items": ["2.02,9.01", ""],
        "primaryDocument": ["a.htm", "b.xml"],
        "primaryDocDescription": ["8-K", "4"],
    }
    subs = {
        "cik": "320193",
        "filings": {
            "recent": {k: [] for k in page},
            "files": [
                {"name": "CIK0000320193-submissions-001.json", "filingTo": "2015-10-22"},
                {"name": "CIK0000320193-submissions-002.json", "filingTo": "1999-12-31"},
            ],
        },
    }
    asked: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        asked.append(req.url.path)
        return httpx.Response(200, json=page)

    http = HttpClient("test", transport=httpx.MockTransport(handler), min_interval={})
    http._min_interval = {}
    conn = S.SEC(http, Settings(_env_file=None))
    ctx = FetchContext(start=date(2026, 12, 1), end=date(2026, 12, 21), keys=lambda: set())
    (b,) = list(conn._filing_history(subs, "0000320193", "AAPL", ctx))
    assert asked == ["/submissions/CIK0000320193-submissions-001.json"]  # 1999 sayfası atlandı
    assert b.key == "cik=0000320193/history=CIK0000320193-submissions-001"
    assert list(b.df["form"]) == ["8-K"] and b.df.iloc[0]["cik"] == "0000320193"
    assert str(b.df.iloc[0]["accepted_ts"]).startswith("2015-07-21 20:30:58")
    ctx2 = FetchContext(
        start=date(2026, 12, 1), end=date(2026, 12, 21), exists=lambda k: k == b.key
    )
    assert list(conn._filing_history(subs, "0000320193", "AAPL", ctx2)) == []


def test_kap_disclosure_list():
    from finans_radar.ingest.connectors.kap import parse_disclosure_list

    items = [
        {
            "disclosureIndex": 2,
            "publishDate": "16.12.2026 23:36:29",
            "stockCodes": "METEN",
            "kapTitle": "METGÜN",
            "subject": "Pay Geri Alımı",
            "summary": "Pay Geri Alımı",
            "disclosureClass": "ODA",
            "isLate": False,
            "attachmentCount": 1,
        },
        {
            "disclosureIndex": 3,
            "publishDate": "16.12.2026 10:00:00",
            "stockCodes": None,
            "fundCode": "ABC",
            "subject": "Fon",
        },
        {"disclosureIndex": 2, "publishDate": "16.12.2026 23:36:29", "stockCodes": "METEN"},
    ]
    df = parse_disclosure_list(items)
    assert len(df) == 1
    row = df.iloc[0]
    assert row["url"] == "https://www.kap.org.tr/tr/Bildirim/2"
    assert str(row["publish_ts"]) == "2026-12-16 20:36:29+00:00"  # TSİ -> UTC


def _fred(monkeypatch, handler, key: str | None):
    from finans_radar.core.http import HttpClient
    from finans_radar.core.settings import Settings
    from finans_radar.ingest.base import FetchContext

    if key:
        monkeypatch.setenv("FRED_API_KEY", key)
    else:
        monkeypatch.delenv("FRED_API_KEY", raising=False)
    monkeypatch.setattr(fred, "SERIES", {"SP500": "S&P 500", "DGS10": "10Y"})
    http = HttpClient("test", transport=httpx.MockTransport(handler), min_interval={})
    http._min_interval = {}
    conn = fred.FRED(http, Settings(_env_file=None))
    ctx = FetchContext(start=date(2026, 12, 1), end=date(2026, 12, 18))
    return list(conn.fetch("series", ctx))


def test_fred_uses_official_api_when_key_set(monkeypatch):
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url)
        assert req.url.host == "api.stlouisfed.org"
        assert req.url.params["observation_start"] == "2026-12-01"
        return httpx.Response(
            200,
            json={
                "observations": [
                    {"date": "2026-12-17", "value": "6010.5"},
                    {"date": "2026-12-18", "value": "."},
                ]
            },
        )

    batches = _fred(monkeypatch, handler, "k" * 32)
    assert len(seen) == 2 and all(b.error is None for b in batches)
    df = batches[0].df
    assert df.iloc[0]["value"] == pytest.approx(6010.5) and pd.isna(df.iloc[1]["value"])


def test_fred_csv_bot_block_is_reported_not_retried(monkeypatch):
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.params["id"])
        if req.url.params["id"] == "SP500":
            return httpx.Response(403, text="<H1>Access Denied</H1>")
        return httpx.Response(200, content=(FIX / "fred_sample.csv").read_bytes())

    batches = _fred(monkeypatch, handler, None)
    assert calls == ["SP500", "DGS10"]  # 403 yeniden denenmez
    assert "FRED_API_KEY" in batches[0].error
    assert batches[1].error is None


def test_httpx_log_lines_hide_api_key(caplog):
    import logging

    from finans_radar.core import http  # noqa: F401  (filtre modül yüklenince takılır)

    with caplog.at_level(logging.INFO, logger="httpx"):
        logging.getLogger("httpx").info(
            'HTTP Request: GET %s "HTTP/1.1 200 OK"',
            "https://api.stlouisfed.org/fred/series/observations?series_id=SP500&api_key=SECRET1",
        )
    assert "SECRET1" not in caplog.text and "api_key=***" in caplog.text


def _kap(monkeypatch, found: list[dict], fail: dict[int, int] | None = None, limit: int = 100):
    from finans_radar.core.http import HttpClient
    from finans_radar.core.settings import Settings
    from finans_radar.ingest.base import FetchContext

    pages: list[int] = []
    searches: list[tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            import json as _json

            body = _json.loads(req.content)
            searches.append((body["fromDate"], body["toDate"]))
            lo, hi = date.fromisoformat(body["fromDate"]), date.fromisoformat(body["toDate"])
            hits = [d for d in found if lo <= d["_day"] <= hi]
            return httpx.Response(
                200, json=[{k: v for k, v in d.items() if k != "_day"} for d in hits]
            )
        idx = int(str(req.url).rsplit("/", 1)[1])
        pages.append(idx)
        code = (fail or {}).get(idx, 200)
        return httpx.Response(code, text=KAP_HTML)

    http = HttpClient("test", transport=httpx.MockTransport(handler))
    http._min_interval = {}
    monkeypatch.setenv("KAP_MAX_REPORTS", str(limit))
    conn = kap.KAP(http, Settings(_env_file=None))
    ctx = FetchContext(start=date(2025, 1, 1), end=date(2026, 12, 18))
    batches = list(conn.fetch("financial_reports", ctx))
    return batches, pages, searches


def _disc(i: int, code: str, day: date) -> dict:
    return {
        "disclosureIndex": i,
        "stockCodes": code,
        "kapTitle": code,
        "publishDate": day.strftime("%d.%m.%Y 18:00:00"),
        "_day": day,
    }


def _kap_dates(monkeypatch, handler, existing: set[str], **ctx):
    from finans_radar.core.http import HttpClient
    from finans_radar.core.settings import Settings
    from finans_radar.ingest.base import FetchContext

    http = HttpClient("test", transport=httpx.MockTransport(handler))
    http._min_interval = {}
    conn = kap.KAP(http, Settings(_env_file=None))
    c = FetchContext(exists=lambda k: k in existing, **ctx)
    return list(conn.fetch("report_dates", c))


def test_kap_report_dates_calendar(monkeypatch):
    """Rapor takvimi: içerik indirilmeden bütün şirketlerin finansal rapor yayım zamanı."""
    import json as _json

    bodies: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = _json.loads(req.content)
        bodies.append(body)
        base = {"kapTitle": "AAA A.Ş.", "year": 2026, "period": 3, "ruleType": "9 Aylık"}
        items = [
            {
                **base,
                "disclosureIndex": 1,
                "stockCodes": "AAA",
                "subject": "Finansal Rapor",
                "publishDate": "09.11.2026 18:31:05",
            },
            {
                **base,
                "disclosureIndex": 2,
                "stockCodes": "AAA",
                "subject": "Sorumluluk Beyanı (Konsolide)",
                "publishDate": "09.11.2026 18:32:00",
            },
            {
                **base,
                "disclosureIndex": 3,
                "stockCodes": "AAA",
                "fundCode": "XYZ",
                "subject": "Finansal Rapor",
                "publishDate": "09.11.2026 18:33:00",
            },
            {
                **base,
                "disclosureIndex": 4,
                "stockCodes": None,
                "subject": "Finansal Rapor",
                "publishDate": "09.11.2026 18:34:00",
            },
        ]
        return httpx.Response(200, json=items if body["fromDate"] == "2026-11-01" else [])

    batches = _kap_dates(
        monkeypatch, handler, {"month=2026-10"}, start=date(2026, 9, 15), end=date(2026, 12, 21)
    )
    # Konu süzgeci boş (2010-2014'te konu kimliğiyle arama sonuç vermiyor), sınıf FR
    assert {(b["disclosureClass"], tuple(b["subjectList"])) for b in bodies} == {("FR", ())}
    # İndirilmiş eski ay atlanır, eksik ay (09) doldurulur, içinde bulunulan ay yeniden çekilir
    assert [b.key for b in batches] == ["month=2026-09", "month=2026-11", "month=2026-12"]
    df = batches[1].df
    assert list(df["disclosure_index"]) == [1]
    row = df.iloc[0]
    assert (row["stock_codes"], row["year"], row["period"], row["period_type"]) == (
        "AAA",
        2026,
        3,
        "9 Aylık",
    )
    assert str(row["publish_ts"]) == "2026-11-09 15:31:05+00:00"  # TSİ -> UTC


def test_kap_report_dates_bad_month_is_retried_later(monkeypatch):
    """Hata veren ay dosya bırakmaz: sonraki geri doldurma yalnızca o ayı ister."""
    import json as _json

    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: None)

    def handler(req: httpx.Request) -> httpx.Response:
        if _json.loads(req.content)["fromDate"].startswith("2026-03"):
            raise httpx.RemoteProtocolError("Server disconnected")
        return httpx.Response(200, json=[])

    batches = _kap_dates(monkeypatch, handler, set(), start=date(2026, 2, 1), end=date(2026, 4, 30))
    assert [(b.key, bool(b.error)) for b in batches] == [
        ("month=2026-02", False),
        ("month=2026-03", True),
        ("month=2026-04", False),
    ]


def test_kap_reports_cover_each_company_first(monkeypatch):
    found = [
        _disc(30, "AAA", date(2026, 11, 10)),
        _disc(29, "AAA", date(2026, 8, 15)),
        _disc(28, "BBB", date(2026, 8, 10)),
        _disc(10, "AAA", date(2025, 3, 1)),
    ]
    batches, pages, searches = _kap(monkeypatch, found, limit=2)
    # sınır 2: geçmişteki AAA raporundan önce BBB'nin en yeni raporu gelir
    assert pages == [30, 28]
    assert len(searches) == len(set(searches))  # aynı pencere iki kez aranmaz


def test_kap_reports_stop_on_rate_limit(monkeypatch):
    found = [_disc(i, f"S{i}", date(2026, 11, 1)) for i in range(40, 30, -1)]
    batches, pages, _ = _kap(monkeypatch, found, fail={39: 403})
    assert pages == [40, 39]  # 403 sonrası o çalıştırma biter
    assert batches[-1].error and "403" in batches[-1].error


def test_sec_user_agent_is_ascii_safe(monkeypatch):
    from finans_radar.core.http import HttpClient, ascii_header
    from finans_radar.core.settings import Settings

    assert ascii_header(" Okan Berk Şahin\n  ad@örnek.com ") == "Okan Berk Sahin ad@ornek.com"
    monkeypatch.setenv("SEC_USER_AGENT", "Çağrı Işık ad@ornek.com")
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.headers["User-Agent"])
        return httpx.Response(
            200, json={"fields": ["cik", "name", "ticker", "exchange"], "data": []}
        )

    http = HttpClient("test", transport=httpx.MockTransport(handler))
    conn = sec.SEC(http, Settings(_env_file=None))
    from finans_radar.ingest.base import FetchContext

    list(conn.fetch("tickers", FetchContext(start=date(2026, 12, 1), end=date(2026, 12, 2))))
    assert seen == ["Cagri Isik ad@ornek.com"]


def test_blank_setting_counts_as_missing(monkeypatch):
    from finans_radar.core.settings import Settings

    monkeypatch.setenv("SEC_USER_AGENT", "   ")
    assert not Settings(_env_file=None).has("sec_user_agent")


def test_sec_recent_periods_and_latest_reports():
    assert sec.recent_periods(date(2026, 12, 24), 5) == [
        "CY2026Q4I", "CY2026Q3I", "CY2026Q2I", "CY2026Q1I", "CY2025Q4I",
    ]  # fmt: skip
    assert sec.recent_periods(date(2027, 1, 3), 2) == ["CY2027Q1I", "CY2026Q4I"]
    older = {"data": [{"cik": 7, "end": "2026-06-30", "accn": "a-06"}]}
    newer = {"data": [{"cik": 7, "end": "2026-09-30", "accn": "a-09"}, {"cik": 8, "end": None}]}
    # sıra önemli değil: dönemi en yeni olan rapor kazanır
    for frames in ([older, newer], [newer, older]):
        assert sec.latest_reports(frames) == {"0000000007": "a-09"}


def test_common_symbols_skips_funds_and_other_securities():
    from finans_radar.ingest.connectors.nasdaqtrader import common_symbols

    listings = pd.DataFrame(
        [
            ("ALFA", "Alfa Corp. - Common Stock", 0),
            ("BETA", "Beta plc - American Depositary Shares", 0),
            ("BETAW", "Beta plc - Warrant", 0),
            ("GAMA.U", "Gama Acquisition Corp. Units", 0),
            ("DELT$A", "Delta Bank 5% Preferred", 0),
            ("FOND", "Alfa Index ETF", 1),
            (None, "Sembolsüz", 0),
            ("ADSZ", None, 0),
        ],
        columns=["symbol", "name", "is_etf"],
    )
    assert common_symbols(listings) == {"ALFA", "BETA", "ADSZ"}


def _sec_site(calls: list[str], accn: dict[int, str]):
    """SEC ve Nasdaq dizininin küçük bir taklidi: cik -> son rapor numarası."""
    header = (
        "Nasdaq Traded|Symbol|Security Name|Listing Exchange|Market Category|ETF|Round Lot Size|"
        "Test Issue|Financial Status|CQS Symbol|NASDAQ Symbol|NextShares"
    )
    names = {
        "ENDX": "Endeks Corp. - Common Stock",
        "KUCK.A": "Kucuk Corp. Class A Common Stock",
        "YENI": "Yeni Inc. - Common Stock",
        "RAPR": "Raporsuz Inc. - Common Stock",
        "FOND": "Fon ETF",
    }
    listing = "\n".join(
        [header]
        + [f"Y|{s}|{n}|Q|Q|{'Y' if s == 'FOND' else 'N'}|100|N|N||{s}|N" for s, n in names.items()]
    )
    flow = {"start": "2025-01-01", "end": "2025-12-31", "val": 90.0, "accn": "k25", "form": "10-K",
            "filed": "2026-02-20"}  # fmt: skip
    old = {
        **flow,
        "start": "2020-01-01",
        "end": "2020-03-31",
        "form": "10-Q",
        "filed": "2020-05-01",
    }
    new = {
        **flow,
        "start": "2026-07-01",
        "end": "2026-09-30",
        "form": "10-Q",
        "filed": "2026-11-05",
    }

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        calls.append(url)
        if "nasdaqtraded" in url:
            return httpx.Response(200, text=listing)
        if "/frames/us-gaap/Assets/USD/CY2026Q3I" in url:
            data = [{"cik": c, "end": "2026-09-30", "accn": a} for c, a in accn.items()]
            return httpx.Response(200, json={"data": data})
        if "/frames/" in url:
            return httpx.Response(404)
        cik = int(url.split("CIK")[1][:10])
        if "/submissions/" in url:
            return httpx.Response(200, json={"cik": str(cik), "name": f"S{cik}", "sic": "6022"})
        gaap = {
            c: {"units": {"USD": [flow, old, new]}} for c in ("Revenues", "GrossProfit", "Other")
        }
        return httpx.Response(200, json={"cik": cik, "entityName": "S", "facts": {"us-gaap": gaap}})

    return handler


def test_sec_listed_facts_downloads_only_new_reports(monkeypatch):
    """ADR-047: endeks dışındaki hisselerde yalnızca yeni raporu olan şirket indirilir."""
    from finans_radar.core.http import HttpClient
    from finans_radar.core.settings import Settings
    from finans_radar.ingest.base import FetchContext

    class Today(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 24)

    monkeypatch.setattr(sec, "date", Today)
    calls: list[str] = []
    accn = {1: "e-1", 2: "k-1", 3: "y-1"}
    http = HttpClient("test", transport=httpx.MockTransport(_sec_site(calls, accn)))
    http._min_interval = {}
    monkeypatch.setattr("finans_radar.core.http.DEFAULT_MIN_INTERVAL", 0)
    conn = sec.SEC(http, Settings(_env_file=None))
    tickers = pd.DataFrame(
        [("0000000001", "ENDX"), ("0000000002", "KUCK-A"), ("0000000003", "YENI"),
         ("0000000004", "RAPR"), ("0000000005", "FOND"), ("0000000006", "OTCX")],
        columns=["cik", "ticker"],
    )  # fmt: skip

    def run(keys: set[str], force: bool = False):
        ctx = FetchContext(
            start=date(2026, 12, 1), end=date(2026, 12, 24), force=force, keys=lambda: keys
        )
        calls.clear()
        return list(conn._listed_facts(tickers, {"0000000001"}, ctx))

    first = run(set())
    # endeks üyesi (ENDX), raporu olmayan (RAPR), fon ve borsada olmayan sembol gelmez
    assert [b.key for b in first] == [
        "listed/cik=0000000002_accn=k-1",
        "listed/cik=0000000003_accn=y-1",
    ]
    df = first[0].df
    assert set(df["ticker"]) == {"KUCK-A"}
    # brüt kâr alınmaz (strateji kapsamı değişmesin); eski ara dönem raporu elenir
    assert set(df["concept"]) == {"Revenues", sec.SIC_CONCEPT}
    assert sorted(str(x) for x in df.loc[df["concept"] == "Revenues", "end"]) == [
        "2025-12-31",
        "2026-09-30",
    ]
    sic = df[df["concept"] == sec.SIC_CONCEPT].iloc[0]
    assert (sic["value"], sic["unit"], sic["taxonomy"]) == (6022.0, "code", "edgar")

    keys = {b.key for b in first}
    assert run(keys) == [] and not any("companyfacts" in c for c in calls)
    assert len(run(keys, force=True)) == 2
    accn[3] = "y-2"  # YENI yeni rapor verdi: yalnızca o iner, iş kolu yeniden sorulmaz
    (again,) = run(keys)
    assert again.key == "listed/cik=0000000003_accn=y-2"
    assert not any("/submissions/" in c for c in calls)
    assert sec.SIC_CONCEPT not in set(again.df["concept"])


def test_sec_listed_facts_reports_directory_errors():
    from finans_radar.core.http import HttpClient
    from finans_radar.core.settings import Settings
    from finans_radar.ingest.base import FetchContext

    http = HttpClient("test", transport=httpx.MockTransport(lambda req: httpx.Response(403)))
    http._min_interval = {}
    conn = sec.SEC(http, Settings(_env_file=None))
    ctx = FetchContext(start=date(2026, 12, 1), end=date(2026, 12, 24))
    (b,) = list(conn._listed_facts(pd.DataFrame(columns=["cik", "ticker"]), set(), ctx))
    assert b.df is None and b.key == "listed" and "403" in b.error


def test_massive_us_tickers_types_and_partial_list(monkeypatch):
    from finans_radar.core.http import HttpClient
    from finans_radar.core.settings import Settings
    from finans_radar.ingest.base import FetchContext

    asked: list[httpx.URL] = []

    def handler(req: httpx.Request) -> httpx.Response:
        asked.append(req.url)
        if req.url.params.get("cursor"):
            return httpx.Response(200, json={"results": [{"ticker": "BANK", "type": "ADRC"}]})
        row = {
            "ticker": "ALFA",
            "type": "CS",
            "name": "Alfa",
            "cik": "1",
            "primary_exchange": "XNYS",
        }
        nxt = "https://api.massive.com/v3/reference/tickers?cursor=2"
        return httpx.Response(200, json={"results": [row], "next_url": nxt})

    http = HttpClient("test", transport=httpx.MockTransport(handler))
    http._min_interval = {"api.massive.com": 0}
    conn = massive.Massive(http, Settings(_env_file=None))
    ctx = FetchContext(start=date(2026, 12, 1), end=date(2026, 12, 24))
    with pytest.raises(ValueError, match="eksik"):  # yarım liste eskisinin yerine geçmez
        list(conn.fetch("us_tickers", ctx))
    monkeypatch.setattr(massive, "MIN_TICKERS", 2)
    asked.clear()
    (b,) = list(conn.fetch("us_tickers", ctx))
    assert b.key.startswith("snapshot=") and dict(asked[0].params) == {
        "market": "stocks", "active": "true", "limit": "1000",
    }  # fmt: skip
    assert list(b.df["type"]) == ["CS", "ADRC"] and b.df.iloc[0]["exchange"] == "XNYS"
