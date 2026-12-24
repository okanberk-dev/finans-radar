"""Pipeline dönüşüm mantığı testleri: yerel PySpark, sentetik veri."""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

pyspark = pytest.importorskip("pyspark")
from pyspark.sql import SparkSession  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

sys.path.insert(0, str(Path(__file__).parents[1] / "pipelines" / "finans_etl"))
import finans_logic as L  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    s = (
        SparkSession.builder.master("local[1]")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    yield s
    s.stop()


def ts(day: int) -> datetime:
    return datetime(2026, 12, 18, 10, day)


def test_bist_adjustment_for_bonus_issue(spark):
    cols = (
        "trade_date date, code string, symbol string, name string, market string, market_group string, "
        "instrument_group string, open double, high double, low double, close double, prev_close double, "
        "vwap double, traded_value double, traded_volume double, num_trades double, in_bist100 long, "
        "in_bist30 long, in_participation_all long, _ingested_at timestamp"
    )
    rows = [
        (
            date(2026, 1, 5),
            "X.E",
            "X",
            "X AS",
            "Z",
            None,
            "EQT",
            99.0,
            101.0,
            98.0,
            100.0,
            98.0,
            100.0,
            1e6,
            1e4,
            10.0,
            1,
            0,
            0,
            ts(1),
        ),
        # 100% bedelsiz: önceki kapanış 100 -> baz 50
        (
            date(2026, 1, 6),
            "X.E",
            "X",
            "X AS",
            "Z",
            None,
            "EQT",
            50.0,
            53.0,
            50.0,
            52.0,
            50.0,
            51.0,
            1e6,
            2e4,
            10.0,
            1,
            0,
            0,
            ts(1),
        ),
        # aynı gün daha eski kayıt: tekilleştirmede atılmalı
        (
            date(2026, 1, 6),
            "X.E",
            "X",
            "X AS",
            "Z",
            None,
            "EQT",
            0.0,
            0.0,
            0.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1,
            0,
            0,
            ts(0),
        ),
        (
            date(2026, 1, 7),
            "X.E",
            "X",
            "X AS",
            "Z",
            None,
            "EQT",
            52.0,
            55.0,
            52.0,
            54.0,
            52.0,
            53.0,
            1e6,
            2e4,
            10.0,
            1,
            0,
            0,
            ts(1),
        ),
        (
            date(2026, 1, 7),
            "X.AOF",
            "X",
            "X AOF",
            "Z",
            None,
            "AOF",
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0,
            0,
            0,
            ts(1),
        ),
    ]
    bronze = spark.createDataFrame(rows, cols)
    out = {
        r["trade_date"]: r
        for r in L.bist_equity_daily({"bronze.bist_equity_daily": bronze}.get).collect()
    }
    assert len(out) == 3
    assert out[date(2026, 1, 5)]["adj_close"] == pytest.approx(50.0)
    assert out[date(2026, 1, 6)]["adj_close"] == pytest.approx(52.0)
    assert out[date(2026, 1, 6)]["corporate_action_day"] is True
    assert out[date(2026, 1, 7)]["adj_factor"] == pytest.approx(1.0)


def test_cpi_chain(spark):
    df = spark.createDataFrame(
        [
            (date(2026, 1, 1), "tufe", 30.0, 10.0, ts(1)),
            (date(2026, 2, 1), "tufe", 31.0, 10.0, ts(1)),
        ],
        "date date, index_type string, yoy_pct double, mom_pct double, _ingested_at timestamp",
    )
    out = {
        r["date"]: r["index_level"]
        for r in L.cpi_monthly({"bronze.tcmb_inflation_monthly": df}.get).collect()
    }
    assert out[date(2026, 1, 1)] == pytest.approx(110.0)
    assert out[date(2026, 2, 1)] == pytest.approx(121.0)


def test_bist_trade_date_comes_from_file_key(spark):
    """Gün/ay karışık okunmuş bülten (8 Haziran -> 6 Ağustos) gerçek 6 Ağustos'u ezmemeli."""
    cols = (
        "trade_date date, code string, symbol string, name string, market string, market_group string, "
        "instrument_group string, open double, high double, low double, close double, prev_close double, "
        "vwap double, traded_value double, traded_volume double, num_trades double, in_bist100 long, "
        "in_bist30 long, in_participation_all long, _ingested_at timestamp, _partition_key string, "
        "_file_path string"
    )

    def row(col_date, key, close, prev, ingested, path_only=False):
        k = None if path_only else f"date={key}"
        path = f"/Volumes/finans/bronze/raw/bist/equity_daily/date={key}.parquet"
        return (
            col_date, "X.E", "X", "X AS", "Z", None, "EQT", close, close, close, close, prev,
            close, 1e6, 1e4, 10.0, 1, 0, 0, ingested, k, path,
        )  # fmt: skip

    rows = [
        row(date(2020, 6, 5), "2020-06-05", 12.5, 12.4, ts(1)),
        # 8 Haziran bülteni, tarih sütunu 6 Ağustos okunmuş ve sonradan yüklenmiş
        row(date(2020, 8, 6), "2020-06-08", 12.64, 12.5, ts(9)),
        row(date(2020, 8, 5), "2020-08-05", 10.83, 12.64, ts(2)),
        # anahtarı olmayan eski dosya: gün dosya yolundan
        row(date(2020, 8, 6), "2020-08-06", 10.22, 10.83, ts(2), path_only=True),
        row(date(2020, 8, 7), "2020-08-07", 10.75, 10.22, ts(2)),
    ]
    out = L.bist_equity_daily({"bronze.bist_equity_daily": spark.createDataFrame(rows, cols)}.get)
    got = {r["trade_date"]: r for r in out.collect()}
    assert sorted(got) == [
        date(2020, 6, 5),
        date(2020, 6, 8),
        date(2020, 8, 5),
        date(2020, 8, 6),
        date(2020, 8, 7),
    ]
    assert got[date(2020, 8, 6)]["close"] == pytest.approx(10.22)
    assert got[date(2020, 6, 8)]["close"] == pytest.approx(12.64)
    # Sahte kurumsal işlem yok: geçmiş fiyatlar düzeltilmeden kalır
    assert not any(r["corporate_action_day"] for r in got.values())
    assert got[date(2020, 6, 5)]["adj_close"] == pytest.approx(12.5)


def test_kap_items_and_fundamentals(spark):
    base = (
        1,
        "TEST, TST2",
        "Test AŞ",
        datetime(2026, 11, 10, 15),
        2026,
        3,
        "9 Aylık",
        "TL",
        1e6,
        "Konsolide",
    )
    cols = (
        "disclosure_index long, stock_codes string, company string, publish_ts timestamp, year long, "
        "period long, period_type string, currency string, scale double, consolidation string, "
        "role string, row_no long, label string, col_no long, col_header string, value double, "
        "_ingested_at timestamp"
    )
    rows = [
        (
            *base,
            "general_role_210015",
            5,
            "Ödenmiş Sermaye",
            0,
            "Cari Dönem 30.09.2026",
            100.0,
            ts(1),
        ),
        (
            *base,
            "general_role_210015",
            6,
            "Ana Ortaklığa Ait Özkaynaklar",
            0,
            "Cari Dönem 30.09.2026",
            1000.0,
            ts(1),
        ),
        (
            *base,
            "general_role_310003",
            1,
            "Hasılat",
            0,
            "Cari Dönem 01.01.2026 - 30.09.2026",
            900.0,
            ts(1),
        ),
        (
            *base,
            "general_role_310003",
            1,
            "Hasılat",
            1,
            "Önceki Dönem 01.01.2025 - 30.09.2025",
            600.0,
            ts(1),
        ),
        (
            *base,
            "general_role_310003",
            1,
            "Hasılat",
            2,
            "Cari Dönem 3 Aylık 01.07.2026 - 30.09.2026",
            350.0,
            ts(1),
        ),
        (
            *base,
            "general_role_310003",
            9,
            "Ana Ortaklık Payları",
            0,
            "Cari Dönem 01.01.2026 - 30.09.2026",
            90.0,
            ts(1),
        ),
        # ikinci 'Ana Ortaklık Payları' (kapsamlı gelir): atılmalı
        (
            *base,
            "general_role_310003",
            20,
            "Ana Ortaklık Payları",
            0,
            "Cari Dönem 01.01.2026 - 30.09.2026",
            5.0,
            ts(1),
        ),
    ]
    bronze = spark.createDataFrame(rows, cols)
    items = L.kap_financial_items({"bronze.kap_financial_reports": bronze}.get)
    assert set(r["symbol"] for r in items.collect()) == {"TEST", "TST2"}
    fund = {r["symbol"]: r for r in L.kap_fundamentals(items).collect()}["TEST"]
    assert fund["paid_in_capital"] == pytest.approx(100e6)
    assert fund["revenue_ytd"] == pytest.approx(900e6)
    assert fund["revenue_ytd_prior"] == pytest.approx(600e6)
    assert fund["revenue_q"] == pytest.approx(350e6)
    assert fund["ytd_months"] == 9
    assert fund["revenue_ann"] == pytest.approx(1200e6)
    assert fund["net_income_parent_ytd"] == pytest.approx(90e6)
    assert fund["report_end"] == date(2026, 9, 30)
    # Bilançoda önceki dönem kolonu yok: karşılaştırmalı ölçütler boş, skor eldekilerle
    assert fund["paid_in_capital_prior"] is None
    assert fund["f_profit"] == 1 and fund["f_roa_up"] is None
    assert (fund["f_score"], fund["f_score_n"]) == (1, 1)


KAP_BRONZE_COLS = (
    "disclosure_index long, stock_codes string, company string, publish_ts timestamp, year long, "
    "period long, period_type string, currency string, scale double, consolidation string, "
    "role string, row_no long, label string, col_no long, col_header string, value double, "
    "_ingested_at timestamp"
)
BANK_BS_HEADERS = (
    "Cari Dönem 30.09.2026",
    "Önceki Dönem 31.12.2025",
    "TP TC",
    "YP FC",
    "Toplam Total",
    "TP TC",
)
BANK_IS_HEADERS = (
    "Cari Dönem 01.01.2026 - 30.09.2026",
    "Önceki Dönem 01.01.2025 - 30.09.2025",
    "Cari Dönem 3 Aylık 01.07.2026 - 30.09.2026",
    "Önceki Dönem 3 Aylık 01.07.2025 - 30.09.2025",
)


def _bank_rows(index, symbol, role_prefix, bs, inc, year=2026):
    """KAP'taki gibi düzleşmiş başlıklı banka raporu satırları.

    bs: {etiket: (cari TP, cari YP, önceki TP, önceki YP)}; toplam kolonları (2 ve 5) üretilir.
    inc: {etiket: (cari YTD, önceki YTD)}.
    """
    base = (
        index,
        symbol,
        f"{symbol} Bankası",
        datetime(year, 11, 5, 18),
        year,
        3,
        "9 Aylık",
        "TL",
        1e6,
        "Konsolide",
    )
    rows = []
    for r, (label, (ct, cy, pt, py)) in enumerate(bs.items()):
        for c, v in enumerate((ct, cy, ct + cy, pt, py, pt + py)):
            rows.append(
                (*base, f"{role_prefix}_role_210011", r, label, c, BANK_BS_HEADERS[c], v, ts(1))
            )
    for r, (label, (cur, prior)) in enumerate(inc.items()):
        for c, v in enumerate((cur, prior, cur / 3, prior / 3)):
            rows.append(
                (*base, f"{role_prefix}_role_310017", r, label, c, BANK_IS_HEADERS[c], v, ts(1))
            )
    return rows


def test_kap_bank_layout(spark):
    rows = _bank_rows(
        10,
        "BANKA",
        "banks",
        {
            "Krediler": (300.0, 100.0, 250.0, 90.0),
            "VARLIKLAR TOPLAMI": (900.0, 500.0, 800.0, 400.0),
            "MEVDUAT": (500.0, 300.0, 450.0, 250.0),
            "ÖZKAYNAKLAR": (110.0, 10.0, 100.0, 5.0),
            "Ödenmiş Sermaye": (10.0, 0.0, 10.0, 0.0),
            "Azınlık Payları": (20.0, 0.0, 15.0, 0.0),
        },
        {
            "FAALİYET BRÜT KÂRI": (90.0, 60.0),
            "NET FAALİYET KARI (ZARARI)": (36.0, 30.0),
            "DÖNEM NET KARI VEYA ZARARI": (30.0, 24.0),
            "Grubun Karı (Zararı)": (27.0, 21.0),
        },
    )
    # 2018 öncesi düzen: 'Krediler' adlı küçük alt kalem 'KREDİLER VE ALACAKLAR'dan önce gelir
    rows += _bank_rows(
        11,
        "ESKI",
        "banks",
        {
            "Krediler": (0.0, 0.0, 0.0, 0.0),
            "KREDİLER VE ALACAKLAR": (60.0, 20.0, 50.0, 10.0),
            "AKTİF TOPLAMI": (150.0, 50.0, 120.0, 40.0),
            "ÖZKAYNAKLAR": (25.0, 0.0, 20.0, 0.0),
        },
        {"NET DÖNEM KARI (ZARARI)": (6.0, 3.0)},
    )
    # Katılım bankası: rol adı 'par-banks', mevduat yerine katılım fonu
    rows += _bank_rows(
        12,
        "KATIL",
        "par-banks",
        {"VARLIKLAR TOPLAMI": (100.0, 50.0, 90.0, 40.0), "KATILIM FONU": (70.0, 30.0, 60.0, 20.0)},
        {"Grubun Karı (Zararı)": (3.0, 2.0)},
    )
    bronze = spark.createDataFrame(rows, KAP_BRONZE_COLS)
    items = L.kap_financial_items({"bronze.kap_financial_reports": bronze}.get)
    # TP / YP kolonları alınmaz: bilanço kalemi başına yalnızca cari ve önceki toplam
    kinds = {r["col_kind"] for r in items.where("statement = 'BS'").collect()}
    assert kinds == {"balance_current", "balance_prior"}
    f = {r["symbol"]: r for r in L.kap_fundamentals(items).collect()}

    b = f["BANKA"]
    assert b["layout"] == "bank"
    assert b["total_assets"] == pytest.approx(1400e6)  # 900 + 500 (toplam kolonu)
    assert b["total_assets_prior"] == pytest.approx(1200e6)
    assert b["loans"] == pytest.approx(400e6) and b["deposits"] == pytest.approx(800e6)
    assert b["equity_total"] == pytest.approx(120e6)
    assert b["equity_parent"] == pytest.approx(100e6)  # özkaynaklar - azınlık payları
    assert b["paid_in_capital"] == pytest.approx(10e6)
    assert b["revenue_ytd"] == pytest.approx(90e6) and b["revenue_ytd_prior"] == pytest.approx(60e6)
    assert b["operating_profit_ytd"] == pytest.approx(36e6)
    assert b["net_income_parent_ytd"] == pytest.approx(27e6)
    assert b["net_income_parent_ann"] == pytest.approx(36e6)
    assert b["report_end"] == date(2026, 9, 30)
    # F-skoru sanayi şirketleri için: bankada boş
    assert b["f_score"] is None and b["f_score_n"] is None and b["f_profit"] is None

    old = f["ESKI"]
    assert old["loans"] == pytest.approx(80e6)
    assert old["total_assets"] == pytest.approx(200e6)
    # Grup kârı satırı yoksa net kâr
    assert old["net_income_parent_ytd"] == pytest.approx(6e6)
    assert old["equity_parent"] == pytest.approx(25e6)

    par = f["KATIL"]
    assert par["layout"] == "bank" and par["deposits"] == pytest.approx(100e6)
    assert par["total_assets"] == pytest.approx(150e6)

    # Taramada banka: F/K ve PD/DD var; borç, nakit akışı ve marj ölçütleri boş
    px = _price_series(spark, {"BANKA": 0.001}).withColumn("symbol", F.lit("BANKA"))
    feats = L.price_features(px, "symbol", "trade_date", "adj_close", "traded_value")
    scr = L.bist_screen(feats, L.kap_fundamentals(items)).collect()[0]
    assert scr["pb"] is not None and scr["pe"] is not None and scr["roe"] is not None
    assert scr["net_debt"] is None and scr["ev_ebit"] is None
    assert scr["debt_to_equity"] is None and scr["fcf_yield"] is None and scr["op_margin"] is None
    assert scr["revenue_growth_real"] == pytest.approx(0.5)


def _price_series(spark, symbols: dict[str, float], days: int = 300):
    rows = []
    start = date(2025, 1, 1)
    for sym, growth in symbols.items():
        price = 10.0
        for i in range(days):
            price *= 1 + growth + (0.01 if i % 2 else -0.01)
            rows.append((start + timedelta(days=i), sym, f"{sym} AS", price, price, 2e7, 1))
    return spark.createDataFrame(
        rows,
        "trade_date date, symbol string, name string, close double, adj_close double, "
        "traded_value double, in_bist100 long",
    )


def test_price_features_and_screen(spark):
    px = _price_series(spark, {"UP": 0.003, "FLAT": 0.0, "DOWN": -0.002})
    feats = L.price_features(px, "symbol", "trade_date", "adj_close", "traded_value")
    f = {r["symbol"]: r for r in feats.collect()}
    assert len(f) == 3
    assert f["UP"]["ret_12m"] > f["FLAT"]["ret_12m"] > f["DOWN"]["ret_12m"]
    assert f["UP"]["mom_12_1"] is not None and f["UP"]["vol_3m"] > 0
    fund = spark.createDataFrame(
        [
            (
                "UP",
                date(2026, 9, 30),
                datetime(2026, 11, 1),
                1e6,
                5e8,
                None,
                1e7,
                0.0,
                0.0,
                0.0,
                1e9,
                1e8,
                5e7,
                6e7,
                -1e7,
                7.5e8,
                6e8,
                3.75e7,
                3e7,
                7.5e7,
            )
        ],
        "symbol string, report_end date, publish_ts timestamp, paid_in_capital double, equity_parent double, "
        "total_assets double, cash double, st_debt double, lt_debt_current double, lt_debt double, "
        "revenue_ann double, operating_profit_ann double, net_income_parent_ann double, cfo_ann double, "
        "capex_ann double, revenue_ytd double, revenue_ytd_prior double, net_income_parent_ytd double, "
        "net_income_parent_ytd_prior double, operating_profit_ytd double",
    )
    screen = {r["symbol"]: r for r in L.bist_screen(feats, fund).collect()}
    up = screen["UP"]
    assert up["market_cap"] == pytest.approx(up["close"] * 1e6)
    assert up["pe"] == pytest.approx(up["market_cap"] / 5e7)
    assert up["revenue_growth_real"] == pytest.approx(0.25)
    assert up["rank"] == 1
    assert "bilanço verisi yok" in screen["FLAT"]["warnings"]


def test_asset_returns_real_and_usd(spark):
    assets = spark.createDataFrame(
        [(date(2026, 1, 1), "A", 100.0), (date(2026, 2, 1), "A", 120.0)],
        "month date, asset string, value double",
    )
    cpi = spark.createDataFrame(
        [(date(2026, 1, 1), "tufe", 100.0), (date(2026, 2, 1), "tufe", 110.0)],
        "date date, index_type string, index_level double",
    )
    usd = spark.createDataFrame(
        [(date(2026, 1, 1), 40.0), (date(2026, 2, 1), 44.0)], "month date, value double"
    )
    r = [x for x in L.asset_returns(assets, cpi, usd).collect() if x["horizon"] == 1][0]
    assert r["nominal_try"] == pytest.approx(0.20)
    assert r["real_try"] == pytest.approx(1.2 / 1.1 - 1)
    assert r["usd"] == pytest.approx(1.2 / 1.1 - 1)


def test_kasko_latest_release_and_index(spark):
    cols = (
        "release string, list_period string, brand_code string, type_code string, brand string, "
        "model string, model_year long, value_try double, _ingested_at timestamp"
    )
    rows = [
        ("202610R1", "Ekim 2026", "1", "10", "A", "M1", 2024, 100.0, ts(1)),
        ("202610R1", "Ekim 2026", "1", "11", "A", "M2", 2024, 200.0, ts(1)),
        ("202611R1", "Kasım 2026", "1", "10", "A", "M1", 2024, 105.0, ts(1)),
        ("202611R2", "Kasım 2026", "1", "10", "A", "M1", 2024, 110.0, ts(1)),
        ("202611R2", "Kasım 2026", "1", "11", "A", "M2", 2024, 220.0, ts(1)),
    ]
    values = L.kasko_values({"bronze.tsb_kasko_values": spark.createDataFrame(rows, cols)}.get)
    nov = [r for r in values.collect() if r["list_month"] == date(2026, 11, 1)]
    assert {r["release_no"] for r in nov} == {2}
    idx = {r["list_month"]: r["index_value"] for r in L.kasko_index(values).collect()}
    assert idx[date(2026, 11, 1)] == pytest.approx(110.0)


def test_us_prices_merge_massive_tiingo_and_splits(spark):
    tiingo = spark.createDataFrame(
        [
            ("BRK-B", date(2020, 1, 2), 10.0, 11.0, 9.0, 10.0, 100.0, 1.0, ts(1)),
            ("BRK-B", date(2020, 1, 3), 2.6, 2.7, 2.4, 2.5, 400.0, 4.0, ts(1)),  # 4:1 bölünme
            ("BRK-B", date(2020, 1, 6), 2.6, 2.7, 2.5, 2.6, 400.0, 1.0, ts(1)),
        ],
        "symbol string, date date, open double, high double, low double, close double, "
        "volume double, split_factor double, _ingested_at timestamp",
    )
    massive = spark.createDataFrame(
        [
            ("BRK.B", date(2020, 1, 6), 2.6, 2.8, 2.5, 2.7, 500.0, ts(2)),
            ("BRK.B", date(2020, 1, 7), 2.7, 2.9, 2.6, 2.8, 500.0, ts(2)),
        ],
        "ticker string, date date, open double, high double, low double, close double, "
        "volume double, _ingested_at timestamp",
    )
    universe = spark.createDataFrame([("BRK.B",)], "symbol string")
    raw = L.us_prices_raw(massive, tiingo)
    splits = L.us_split_events(None, tiingo)
    out = {r["date"]: r for r in L.us_prices(raw, universe, splits).collect()}
    assert len(out) == 4
    assert out[date(2020, 1, 6)]["source"] == "tiingo"  # Tiingo'nun kapsadığı günde Tiingo
    assert out[date(2020, 1, 6)]["close"] == 2.6
    assert out[date(2020, 1, 7)]["source"] == "massive"  # son Tiingo gününden sonra Massive
    assert out[date(2020, 1, 2)]["adj_close"] == pytest.approx(2.5)  # 10 / 4
    assert out[date(2020, 1, 3)]["adj_close"] == pytest.approx(2.5)  # bölünme günü düzeltilmez


def test_us_prices_ticker_reuse_and_split_sources(spark):
    """Sembol devri: Massive'in Tiingo dönemindeki satırları (başka bir menkul kıymet) atılır."""
    tiingo = spark.createDataFrame(
        [
            ("BBB", date(2025, 1, 2), 80.0, 80.0, 80.0, 80.0, 10.0, 1.0, ts(1)),
            ("BBB", date(2025, 1, 3), 82.0, 82.0, 82.0, 82.0, 10.0, 1.0, ts(1)),
        ],
        "symbol string, date date, open double, high double, low double, close double, "
        "volume double, split_factor double, _ingested_at timestamp",
    )
    massive = spark.createDataFrame(
        [
            ("BBB", date(2025, 1, 2), 10.0, 10.0, 10.0, 10.0, 5.0, ts(2)),  # eski sahibi: fon
            ("BBB", date(2025, 1, 3), 10.1, 10.1, 10.1, 10.1, 5.0, ts(2)),
            ("BBB", date(2025, 1, 6), 84.0, 84.0, 84.0, 84.0, 10.0, ts(2)),
            ("CCC", date(2025, 1, 6), 50.0, 50.0, 50.0, 50.0, 10.0, ts(2)),  # Tiingo'da yok
            ("CCC", date(2025, 1, 7), 10.0, 10.0, 10.0, 10.0, 50.0, ts(2)),  # 5:1 bölünme
        ],
        "ticker string, date date, open double, high double, low double, close double, "
        "volume double, _ingested_at timestamp",
    )
    massive_splits = spark.createDataFrame(
        [
            (
                "BBB",
                date(2025, 1, 3),
                1.0,
                10.0,
                ts(2),
            ),  # fonun Tiingo dönemindeki işlemi: yok sayılır
            ("CCC", date(2025, 1, 7), 1.0, 5.0, ts(2)),
        ],
        "ticker string, execution_date date, split_from double, split_to double, "
        "_ingested_at timestamp",
    )
    raw = L.us_prices_raw(massive, tiingo)
    splits = L.us_split_events(massive_splits, tiingo)
    assert {(r["ticker"], r["execution_date"]) for r in splits.collect()} == {
        ("CCC", date(2025, 1, 7))
    }
    out = {(r["ticker"], r["date"]): r for r in L.us_prices(raw, None, splits).collect()}
    assert [out[("BBB", date(2025, 1, d))]["close"] for d in (2, 3, 6)] == [80.0, 82.0, 84.0]
    assert out[("BBB", date(2025, 1, 2))]["adj_close"] == pytest.approx(80.0)
    assert out[("CCC", date(2025, 1, 6))]["adj_close"] == pytest.approx(10.0)  # 50 / 5


def _us_div_inputs(spark):
    """T: Tiingo 2020-01-07'ye kadar, Massive sonrasını kapsar; 1 Ocak'ta 2:1 bölünme yok."""
    tiingo = spark.createDataFrame(
        [
            ("AAA", date(2020, 1, 2), 100.0, 100.0, 100.0, 100.0, 10.0, 0.0, 1.0, ts(1)),
            ("AAA", date(2020, 1, 3), 98.0, 98.0, 98.0, 98.0, 10.0, 2.0, 1.0, ts(1)),  # 2 $ temettü
            ("AAA", date(2020, 1, 6), 98.0, 98.0, 98.0, 98.0, 10.0, 0.0, 1.0, ts(1)),
            ("AAA", date(2020, 1, 7), 49.0, 49.0, 49.0, 49.0, 20.0, 0.0, 2.0, ts(1)),  # 2:1 bölünme
        ],
        "symbol string, date date, open double, high double, low double, close double, "
        "volume double, div_cash double, split_factor double, _ingested_at timestamp",
    )
    massive = spark.createDataFrame(
        [
            ("AAA", date(2020, 1, 8), 49.0, 49.0, 49.0, 49.0, 20.0, ts(2)),
            ("AAA", date(2020, 1, 9), 48.5, 48.5, 48.5, 48.5, 20.0, ts(2)),
        ],
        "ticker string, date date, open double, high double, low double, close double, "
        "volume double, _ingested_at timestamp",
    )
    massive_div = spark.createDataFrame(
        [
            # Tiingo'nun zaten verdiği temettü: ikinci kez sayılmamalı
            ("AAA", date(2020, 1, 3), date(2020, 1, 20), 2.0, "USD", 4, "CD", ts(2)),
            # Tiingo verisinden sonraki temettü, iki pencerede iki kez gelmiş (aynı kayıt)
            ("AAA", date(2020, 1, 9), date(2020, 1, 25), 0.49, "USD", 4, "CD", ts(2)),
            ("AAA", date(2020, 1, 9), date(2020, 1, 25), 0.49, "USD", 4, "CD", ts(3)),
            # aynı gün özel temettü: toplanır
            ("AAA", date(2020, 1, 9), date(2020, 1, 25), 0.49, "USD", 0, "SC", ts(2)),
            # dolar dışı ve fiyat günü olmayan kayıtlar yok sayılır
            ("AAA", date(2020, 1, 8), date(2020, 1, 25), 5.0, "CAD", 4, "CD", ts(2)),
            ("AAA", date(2020, 1, 11), date(2020, 1, 25), 1.0, "USD", 4, "CD", ts(2)),
        ],
        "ticker string, ex_dividend_date date, pay_date date, cash_amount double, "
        "currency string, frequency long, dividend_type string, _ingested_at timestamp",
    )
    return tiingo, massive, massive_div


def test_us_dividend_events_do_not_double_count(spark):
    tiingo, _, massive_div = _us_div_inputs(spark)
    ev = {
        (r["ticker"], r["ex_date"]): r["cash"]
        for r in L.us_dividend_events(massive_div, tiingo).collect()
    }
    assert ev == {
        ("AAA", date(2020, 1, 3)): pytest.approx(2.0),  # yalnızca Tiingo'dan
        ("AAA", date(2020, 1, 9)): pytest.approx(0.98),  # olağan + özel, yinelenen tek sayılır
        ("AAA", date(2020, 1, 11)): pytest.approx(1.0),
    }
    assert L.us_dividend_events(None, None) is None
    only_massive = L.us_dividend_events(massive_div, None).collect()
    assert {r["ex_date"] for r in only_massive} == {
        date(2020, 1, 3),
        date(2020, 1, 9),
        date(2020, 1, 11),
    }


def test_us_prices_total_return_adjustment(spark):
    tiingo, massive, massive_div = _us_div_inputs(spark)
    raw = L.us_prices_raw(massive, tiingo)
    splits = L.us_split_events(None, tiingo)
    div_events = L.us_dividend_events(massive_div, tiingo)
    out = {r["date"]: r for r in L.us_prices(raw, None, splits, div_events).collect()}
    assert len(out) == 6
    f1 = 1 - 2.0 / 100.0  # 3 Ocak temettüsü, önceki kapanış 100
    f2 = 1 - 0.98 / 49.0  # 9 Ocak temettüsü, önceki kapanış 49
    # son gün düzeltilmez
    assert out[date(2020, 1, 9)]["adj_close"] == pytest.approx(48.5)
    assert out[date(2020, 1, 9)]["tr_factor"] == pytest.approx(1.0)
    assert out[date(2020, 1, 8)]["adj_close"] == pytest.approx(49.0 * f2)
    assert out[date(2020, 1, 3)]["adj_close"] == pytest.approx(98.0 / 2 * f2)
    assert out[date(2020, 1, 2)]["adj_close"] == pytest.approx(100.0 / 2 * f1 * f2)
    assert out[date(2020, 1, 2)]["tr_factor"] == pytest.approx(f1 * f2)
    # günlük getiri = fiyat değişimi + temettü: 3 Ocak'ta 100 -> 98 + 2 = %0
    r = out[date(2020, 1, 3)]["adj_close"] / out[date(2020, 1, 2)]["adj_close"] - 1
    assert r == pytest.approx(0.0, abs=1e-12)
    # 9 Ocak: temettü, temettüsüz fiyattan (49 - 0,98) yeniden yatırılmış sayılır
    r = out[date(2020, 1, 9)]["adj_close"] / out[date(2020, 1, 8)]["adj_close"] - 1
    assert r == pytest.approx(48.5 / (49.0 - 0.98) - 1)
    # div_cash bugünkü pay sayısına göre: bölünme öncesi 2 $ -> 1 $
    assert out[date(2020, 1, 3)]["div_cash"] == pytest.approx(1.0)
    assert out[date(2020, 1, 9)]["div_cash"] == pytest.approx(0.98)
    assert out[date(2020, 1, 8)]["div_cash"] is None
    # adj_close / tr_factor yalnızca bölünme düzeltmeli fiyattır
    plain = {r["date"]: r for r in L.us_prices(raw, None, splits).collect()}
    for d, row in out.items():
        assert row["adj_close"] / row["tr_factor"] == pytest.approx(plain[d]["adj_close"])
        assert plain[d]["tr_factor"] == 1.0 and plain[d]["div_cash"] is None
    # son 12 ayın temettü verimi: (1 + 0,98) / 48,5
    dy = L.us_dividend_yield(spark.createDataFrame(list(out.values()))).collect()
    assert dy[0]["symbol"] == "AAA"
    assert dy[0]["dividend_yield"] == pytest.approx(1.98 / 48.5)


def test_us_prices_ignores_implausible_dividend(spark):
    px = spark.createDataFrame(
        [
            ("BBB", date(2020, 1, 2), 10.0, 100.0),
            ("BBB", date(2020, 1, 3), 10.0, 100.0),
            ("BBB", date(2020, 1, 6), 10.0, 100.0),
        ],
        "ticker string, date date, close double, volume double",
    )
    divs = spark.createDataFrame(
        [
            ("BBB", date(2020, 1, 2), 1.0),  # ilk gün: önceki kapanış yok
            ("BBB", date(2020, 1, 3), 10.0),  # fiyatın tamamı kadar: veri hatası
        ],
        "ticker string, ex_date date, cash double",
    )
    out = L.us_prices(px, None, None, divs).collect()
    assert all(r["adj_close"] == pytest.approx(10.0) and r["tr_factor"] == 1.0 for r in out)
    assert all(r["div_cash"] is None for r in out)


def test_latest_snapshot_keeps_last_run(spark):
    df = spark.createDataFrame(
        [("DAX", "SAP", ts(1)), ("DAX", "SAP", ts(2)), ("DAX", "ADS", ts(2))],
        "index_code string, symbol string, _ingested_at timestamp",
    )
    assert sorted(r["symbol"] for r in L.latest_snapshot(df).collect()) == ["ADS", "SAP"]


def test_us_screen_liquidity_filter(spark):
    days = [date(2025, 1, 1) + timedelta(days=i) for i in range(300)]
    # (sembol, kapanış, günlük işlem hacmi $): son 20 günün ortalaması süzgece girer
    spec = {"BIG": (50.0, 2e7), "THIN": (50.0, 1e6), "PENNY": (0.5, 5e7), "LATE": (20.0, 1e6)}
    rows = []
    for sym, (close, value) in spec.items():
        for i, d in enumerate(days):
            v = value
            if sym == "LATE" and i >= len(days) - 20:
                v = 1e7  # yalnızca son 20 günde hacim artmış: 3 aylık ortalama değil 20 gün sayılır
            rows.append((sym, d, close * (1 + 0.001 * i), v))
    px = spark.createDataFrame(rows, "ticker string, date date, close double, value_traded double")
    px = px.withColumn("adj_close", F.col("close"))
    feats = L.price_features(px, "ticker", "date", "adj_close", "value_traded")
    f = {r["ticker"]: r for r in feats.collect()}
    assert f["LATE"]["avg_value_20d"] == pytest.approx(1e7)
    assert f["LATE"]["avg_value_3m"] < 5e6
    universe = spark.createDataFrame(
        [("LISTED", s, s, None) for s in spec],
        "index_code string, symbol string, name string, sector string",
    )
    empty = L.us_fundamentals(_us_facts(spark))  # bu sembollerde temel veri yok
    screen = {r["symbol"]: r for r in L.us_screen(feats, empty, universe).collect()}
    assert screen["BIG"]["liquid"] and screen["LATE"]["liquid"]
    assert not screen["THIN"]["liquid"] and not screen["PENNY"]["liquid"]
    assert {screen["BIG"]["rank"], screen["LATE"]["rank"]} == {1, 2}
    assert screen["THIN"]["rank"] is None and screen["PENNY"]["rank"] is None
    assert "düşük likidite" in screen["PENNY"]["warnings"]
    # SEC verisi olmayan hissede de site sembolü (ticker) dolu: sitedeki aramalar bununla
    assert all(r["ticker"] == s and r["sec_ticker"] is None for s, r in screen.items())
    # eşik parametreyle değişir
    loose = L.us_screen(feats, empty, universe, min_value_usd=5e5, min_close_usd=0.1)
    assert all(r["liquid"] for r in loose.collect())


US_LISTING_COLS = "symbol string, name string, exchange string, is_etf long"


def test_us_common_stocks_filter(spark):
    rows = [
        ("A", "Agilent Technologies, Inc. Common Stock", "NYSE", 0),
        ("AA", "Alcoa Corporation Common Stock ", "NYSE", 0),
        ("AGM.A", "Federal Agricultural Mortgage Corporation Common Stock", "NYSE", 0),
        ("GOOG", "Alphabet Inc. - Class C Capital Stock", "NASDAQ", 0),
        (
            "WDH",
            "Waterdrop Inc. American Depositary Shares (each representing the right to "
            "receive 10 Class A Ordinary Shares)",
            "NYSE",
            0,
        ),
        ("OBAI", "Our Bond, Inc. - Common Stock", "NASDAQ", 0),
        ("BNS", "Bank Nova Scotia Halifax Pfd 3 Ordinary Shares", "NYSE", 0),
        # adi hisse olmayanlar
        ("SPY", "SPDR S&P 500 ETF Trust", "NYSE Arca", 1),
        (
            "ABR$D",
            "Arbor Realty Trust 6.375% Series D Cumulative Redeemable Preferred Stock",
            "NYSE",
            0,
        ),
        ("MET$E", "MetLife, Inc. Depositary Shares ", "NYSE", 0),
        (
            "AAC.U",
            "Ares Acquisition Corporation III Units, each consisting of one Class A "
            "ordinary share and one-tenth of one redeemable warrant",
            "NYSE",
            0,
        ),
        ("AAC.W", "Ares Acquisition Corporation III Redeemable warrants", "NYSE", 0),
        (
            "GLED.R",
            "GalaxyEdge Acquisition Corporation Rights to receive one-fourth (1/4) of one "
            "ordinary share",
            "NASDAQ",
            0,
        ),
        ("HAVAR", "Harvard Ave Acquisition Corporation - Rights", "NASDAQ", 0),
        ("ARMAW", "Armada Acquisition Corp. III - Warrant", "NASDAQ", 0),
        ("ARMAU", "Armada Acquisition Corp. III - Units", "NASDAQ", 0),
        (
            "ABLLL",
            "Abacus Global Management, Inc. 9.875% Fixed Rate Senior Notes due 2028",
            "NASDAQ",
            0,
        ),
        ("ARCC", "Ares Capital Corporation - Closed End Fund", "NASDAQ", 0),
        ("ATMP", "iPath Select MLP ETN", "NYSE Arca", 0),
    ]
    out = {
        r["symbol"]: r
        for r in L.us_common_stocks(spark.createDataFrame(rows, US_LISTING_COLS)).collect()
    }
    assert sorted(out) == ["A", "AA", "AGM.A", "BNS", "GOOG", "OBAI", "WDH"]
    assert out["A"]["name"] == "Agilent Technologies, Inc."
    assert out["AA"]["name"] == "Alcoa Corporation"
    assert out["OBAI"]["name"] == "Our Bond, Inc."
    assert out["GOOG"]["name"] == "Alphabet Inc. - Class C Capital Stock"


def test_us_universe_adds_listed_common_stocks(spark):
    idx = spark.createDataFrame(
        [
            ("SP500", "AAPL", "Apple Inc.", "Information Technology", "0000320193", ts(1)),
            ("NDX100", "AAPL", "Apple Inc.", "Information Technology", "0000320193", ts(1)),
            ("WATCH", "OBAI", None, None, None, ts(1)),
        ],
        "index_code string, symbol string, name string, sector string, cik string, "
        "_ingested_at timestamp",
    )
    listings = spark.createDataFrame(
        [
            ("AAPL", "Apple Inc. - Common Stock", "NASDAQ", 0),
            ("OBAI", "Our Bond, Inc. - Common Stock", "NASDAQ", 0),
            ("ZETA", "Zeta Global Holdings Corp. Class A Common Stock", "NYSE", 0),
            ("QQQ", "Invesco QQQ Trust, Series 1", "NASDAQ", 1),
        ],
        US_LISTING_COLS,
    )
    tables = {"bronze.wikipedia_us_universe": idx}
    only_idx = L.us_universe(tables.__getitem__)
    assert only_idx.count() == 3
    uni = L.us_universe(tables.__getitem__, listings)
    got = sorted((r["index_code"], r["symbol"]) for r in uni.collect())
    # endeks etiketleri korunur; endekste ya da izleme listesinde olan dizinden ayrıca eklenmez
    assert got == [("LISTED", "ZETA"), ("NDX100", "AAPL"), ("SP500", "AAPL"), ("WATCH", "OBAI")]
    zeta = uni.where("symbol = 'ZETA'").first()
    assert zeta["name"] == "Zeta Global Holdings Corp. Class A"
    assert zeta["sector"] is None and zeta["cik"] is None


def test_sdmx_period_start(spark):
    df = spark.createDataFrame(
        [("2026-11",), ("2026-Q3",), ("2026-S2",), ("2026",), ("2026-11-30",), ("",)],
        "time_period string",
    )
    got = [r["d"] for r in df.select(L.sdmx_period_start().alias("d")).collect()]
    assert got == [
        date(2026, 11, 1),
        date(2026, 7, 1),
        date(2026, 7, 1),
        date(2026, 1, 1),
        date(2026, 11, 30),
        None,
    ]


def test_cpi_chain_with_oecd_prefix(spark):
    tcmb = spark.createDataFrame(
        [
            (date(2005, 1, 1), "tufe", 9.0, 10.0, ts(1)),
            (date(2005, 2, 1), "tufe", 9.0, 10.0, ts(1)),
        ],
        "date date, index_type string, yoy_pct double, mom_pct double, _ingested_at timestamp",
    )
    fred = spark.createDataFrame(
        [
            ("TURCPIALLMINMEI", date(2004, 11, 1), 50.0),
            ("TURCPIALLMINMEI", date(2004, 12, 1), 100.0),  # +%100
            ("TURCPIALLMINMEI", date(2005, 1, 1), 999.0),  # TCMB varken kullanılmaz
        ],
        "series_id string, date date, value double",
    )
    out = {
        r["date"]: (r["index_level"], r["source"])
        for r in L.cpi_monthly({"bronze.tcmb_inflation_monthly": tcmb}.get, fred).collect()
    }
    assert out[date(2004, 12, 1)] == (pytest.approx(200.0), "oecd")
    assert out[date(2005, 1, 1)] == (pytest.approx(220.0), "tcmb")
    assert date(2004, 11, 1) not in out  # ilk OECD ayının değişimi bilinmiyor


def _defl(spark):
    cpi = spark.createDataFrame(
        [(date(2025, 7, 1), "tufe", 100.0), (date(2026, 7, 1), "tufe", 130.0)],
        "date date, index_type string, index_level double",
    )
    fx = spark.createDataFrame(
        [(date(2025, 7, 31), "USD", 40.0), (date(2026, 7, 31), "USD", 50.0)],
        "date date, currency string, mid double",
    )
    return cpi, fx


def test_housing_by_province(spark):
    evds = spark.createDataFrame(
        [
            ("bie_birimfiyat", "TP_BIRIMFIYAT_IST", date(2025, 7, 1), 50000.0),
            ("bie_birimfiyat", "TP_BIRIMFIYAT_IST", date(2026, 7, 1), 65000.0),
            ("bie_bk", "TP_BK_ISTANBUL", date(2026, 7, 1), 325.0),
        ],
        "datagroup_code string, series_key string, date date, value double",
    )
    cpi, fx = _defl(spark)
    out = {r["month"]: r for r in L.housing_by_province(evds, cpi, fx).collect()}
    r = out[date(2026, 7, 1)]
    assert r["il"] == "İstanbul"
    assert r["gross_yield"] == pytest.approx(325 * 12 / 65000)
    assert r["chg_12m_nominal"] == pytest.approx(0.30)
    assert r["chg_12m_real"] == pytest.approx(0.0)  # %30 fiyat, %30 enflasyon
    assert r["chg_12m_usd"] == pytest.approx(1.3 / 1.25 - 1)
    latest = L.latest_per(L.housing_by_province(evds, cpi, fx), ["il_key"]).collect()
    assert len(latest) == 1 and latest[0]["month"] == date(2026, 7, 1)


def test_housing_price_index_regions(spark):
    evds = spark.createDataFrame(
        [
            ("bie_kfe", "TP_KFE_TR10", date(2025, 7, 1), 100.0),
            ("bie_kfe", "TP_KFE_TR10", date(2026, 7, 1), 120.0),
        ],
        "datagroup_code string, series_key string, date date, value double",
    )
    cpi, fx = _defl(spark)
    r = [
        x for x in L.housing_price_index(evds, cpi, fx).collect() if x["month"] == date(2026, 7, 1)
    ][0]
    assert r["region"] == "İstanbul" and r["chg_12m_real"] == pytest.approx(1.2 / 1.3 - 1)


def test_housing_sales(spark):
    rows = []
    for m in range(1, 25):
        d = date(2025 + (m - 1) // 12, (m - 1) % 12 + 1, 1)
        base = "FREQ=M;INDICATOR=MII_KSS;REF_AREA=TR100;"
        rows += [
            (
                L.SALES_FLOW,
                base + "SATIS_TURU=_T;KONUT_ISYERI_GSTERGE=2",
                d,
                100.0 * (1 + (m > 12)),
            ),
            (L.SALES_FLOW, base + "SATIS_TURU=1;KONUT_ISYERI_GSTERGE=2", d, 20.0),
            (L.SALES_FLOW, base + "SATIS_TURU=2;KONUT_ISYERI_GSTERGE=3", d, 30.0),
        ]
    tuik = spark.createDataFrame(
        rows, "dataflow_id string, dimensions string, period_start date, value double"
    )
    codes = spark.createDataFrame(
        [("REF_AREA", "TR100", "İstanbul")], "dimension_id string, code_id string, name_tr string"
    )
    out = {r["month"]: r for r in L.housing_sales(tuik, codes).collect()}
    last = out[date(2026, 12, 1)]
    assert last["area"] == "İstanbul" and last["sales"] == 200
    assert last["sales_12m"] == 2400 and last["sales_12m_chg"] == pytest.approx(1.0)
    assert last["mortgage_share_12m"] == pytest.approx(240 / 2400)
    assert last["first_hand_share_12m"] == pytest.approx(360 / 2400)
    assert out[date(2025, 6, 1)]["sales_12m"] is None  # 12 ay dolmadan yok


def test_bist_duplicate_rows_and_noise_ratios(spark):
    cols = (
        "trade_date date, code string, symbol string, name string, market string, market_group string, "
        "instrument_group string, open double, high double, low double, close double, prev_close double, "
        "vwap double, traded_value double, traded_volume double, num_trades double, in_bist100 long, "
        "in_bist30 long, in_participation_all long, _ingested_at timestamp"
    )

    def row(d, code, close, prev, value):
        return (
            d,
            code,
            "Y",
            "Y AS",
            "Z",
            None,
            "EQT",
            close,
            close,
            close,
            close,
            prev,
            close,
            value,
            1.0,
            1.0,
            1,
            0,
            0,
            ts(1),
        )

    rows = [
        row(date(2026, 1, 5), "Y.E", 70.0, 70.0, 1e9),
        # aynı gün ikinci satır (toptan işlem): küçük hacim, anlamsız baz fiyat
        row(date(2026, 1, 6), "Y.E", 71.0, 70.0, 1e9),
        row(date(2026, 1, 6), "Y.HE", 70.5, 6.9, 3e4),
        # askı sonrası referans fiyat %8 yukarıda: düzeltme sayılmaz
        row(date(2026, 1, 20), "Y.E", 77.0, 76.7, 1e9),
    ]
    df = spark.createDataFrame(rows, cols)
    out = {
        r["trade_date"]: r
        for r in L.bist_equity_daily({"bronze.bist_equity_daily": df}.get).collect()
    }
    assert len(out) == 3
    assert out[date(2026, 1, 6)]["close"] == 71.0
    assert out[date(2026, 1, 5)]["adj_close"] == pytest.approx(70.0)
    assert not any(r["corporate_action_day"] for r in out.values())


def test_kap_disclosures_explode(spark):
    df = spark.createDataFrame(
        [(1, "AKBNK, AKGRT", "Özel durum", ts(1)), (1, "AKBNK, AKGRT", "Özel durum", ts(2))],
        "disclosure_index long, stock_codes string, subject string, _ingested_at timestamp",
    )
    out = sorted(r["symbol"] for r in L.kap_disclosures(df).collect())
    assert out == ["AKBNK", "AKGRT"]


def test_kap_report_dates_first_publication(spark):
    df = spark.createDataFrame(
        [
            (1, "AAA, BBB", 2026, 3, ts(5), ts(20)),
            (1, "AAA, BBB", 2026, 3, ts(5), ts(21)),  # aynı bildirim iki dosyada
            (2, "AAA", 2026, 3, ts(9), ts(20)),  # düzeltme: ilk yayım değişmez
            (3, "AAA", 2026, 4, ts(11), ts(20)),
            (4, "AAA", 2026, 4, None, ts(20)),  # zamanı okunamayan bildirim kullanılmaz
        ],
        "disclosure_index long, stock_codes string, year long, period long, "
        "publish_ts timestamp, _ingested_at timestamp",
    )
    out = {
        (r["symbol"], r["disclosure_index"]): r["first_publish_ts"]
        for r in L.kap_report_dates(df).collect()
    }
    assert out == {("AAA", 1): ts(5), ("BBB", 1): ts(5), ("AAA", 2): ts(5), ("AAA", 3): ts(11)}


def test_bist_missing_trade_date_from_file_key(spark):
    cols = (
        "trade_date date, code string, symbol string, name string, market string, market_group string, "
        "instrument_group string, open double, high double, low double, close double, prev_close double, "
        "vwap double, traded_value double, traded_volume double, num_trades double, in_bist100 long, "
        "in_bist30 long, in_participation_all long, _partition_key string, _ingested_at timestamp"
    )
    base = (
        "X.E",
        "X",
        "X AS",
        "Z",
        None,
        "EQT",
        10.0,
        10.0,
        10.0,
        10.0,
        10.0,
        10.0,
        1e6,
        1e4,
        10.0,
        0,
        0,
        0,
    )
    rows = [
        (date(2025, 5, 5), *base, "date=2025-05-05", ts(1)),
        (None, *base, "date=2025-05-06", ts(1)),
    ]
    df = spark.createDataFrame(rows, cols)
    out = L.bist_equity_daily(lambda name: df).orderBy("trade_date").collect()
    assert [r["trade_date"] for r in out] == [date(2025, 5, 5), date(2025, 5, 6)]


def test_bist_missed_bonus_issue_detected_from_price_jump(spark):
    cols = (
        "trade_date date, code string, symbol string, name string, market string, market_group string, "
        "instrument_group string, open double, high double, low double, close double, prev_close double, "
        "vwap double, traded_value double, traded_volume double, num_trades double, in_bist100 long, "
        "in_bist30 long, in_participation_all long, _ingested_at timestamp"
    )

    def row(d, open_, close, prev):
        return (
            d,
            "D.E",
            "D",
            "D AS",
            "Z",
            None,
            "EQT",
            open_,
            close,
            close,
            close,
            prev,
            close,
            1e6,
            1.0,
            1.0,
            0,
            0,
            0,
            ts(1),
        )

    rows = [
        row(date(2024, 1, 23), 47.0, 47.9, 47.0),
        # %185 bedelsiz; bülten 'önceki kapanış'ı düzeltmemiş (47,90)
        row(date(2024, 1, 24), 16.8, 16.72, 47.9),
        row(date(2024, 1, 25), 16.7, 17.0, 16.72),
        # uzun askıdan sonra sert düşüş gerçek fiyat hareketidir: düzeltilmez
        row(date(2024, 3, 1), 9.0, 9.0, 17.0),
    ]
    df = spark.createDataFrame(rows, cols)
    out = {r["trade_date"]: r for r in L.bist_equity_daily(lambda name: df).collect()}
    assert out[date(2024, 1, 24)]["corporate_action_day"]
    # bedelsiz öncesi kapanış teorik baza çekilir: 47,90 x 16,80 / 47,90 = 16,80
    assert out[date(2024, 1, 23)]["adj_close"] == pytest.approx(16.8 * (9.0 / 17.0) / (9.0 / 17.0))
    assert not out[date(2024, 3, 1)]["corporate_action_day"]
    assert out[date(2024, 3, 1)]["adj_close"] == pytest.approx(9.0)


ACTION_COLS = (
    "trade_date date, code string, symbol string, name string, market string, market_group string, "
    "instrument_group string, open double, high double, low double, close double, prev_close double, "
    "vwap double, traded_value double, traded_volume double, num_trades double, in_bist100 long, "
    "in_bist30 long, in_participation_all long, corporate_action string, _ingested_at timestamp"
)


def _action_row(day, symbol, open_, close, prev_close, code=None):
    return (
        day, f"{symbol}.E", symbol, symbol, "Z", None, "EQT", open_, close, close, close, prev_close,
        close, 1e6, 1e4, 10.0, 0, 0, 0, code, ts(1),
    )  # fmt: skip


def test_bist_flagged_action_days_are_adjusted_from_the_open(spark):
    """Bülten 2016 sonbaharından beri temettü gününde önceki kapanışı düzeltmiyor (ADR-045)."""
    d1, d2, d3 = date(2026, 6, 2), date(2026, 6, 3), date(2026, 6, 4)
    rows = []
    # Piyasa (işaretsiz paylar) 3 Haziran'da %2 yukarıda açılır
    for i in range(5):
        rows += [
            _action_row(d1, f"M{i}", 10.0, 10.0, 10.0),
            _action_row(d2, f"M{i}", 10.2, 10.3, 10.0),
            _action_row(d3, f"M{i}", 10.3, 10.3, 10.3),
        ]
    flagged = {
        "TEM": ("06", 95.0, 96.0),  # nakit temettü: açılış 95, piyasa payı ayıklanınca 95/102
        "ZAM": ("06", 103.0, 104.0),  # temettüye rağmen yukarı açıldı: düzeltme 1'i aşmaz
        "BDZ": ("03", 86.0, 87.0),  # küçük bedelsiz: %25 eşiğinin altında kalıyordu
        "IKI": ("01-03", 60.0, 61.0),  # bedelli ve bedelsiz birlikte
        "AZL": ("04", 97.0, 98.0),  # fiyatı düşürmeyen işlem: %3 düşüş gerçektir
        "DUS": (None, 90.0, 91.0),  # işaretsiz düşüş gerçektir
    }
    for sym, (code, open_, close) in flagged.items():
        rows += [
            _action_row(d1, sym, 100.0, 100.0, 100.0, ""),
            _action_row(d2, sym, open_, close, 100.0, code),
            _action_row(d3, sym, close, close, close),
        ]
    # Bülten düzeltilmiş baz fiyatı verdiyse (2016 Ağustos'a kadar) o kullanılır
    rows += [
        _action_row(d1, "ESK", 100.0, 100.0, 100.0),
        _action_row(d2, "ESK", 97.0, 97.0, 94.0, "06"),
        _action_row(d3, "ESK", 97.0, 97.0, 97.0),
    ]
    df = spark.createDataFrame(rows, ACTION_COLS)
    out = {
        (r["symbol"], r["trade_date"]): r
        for r in L.bist_equity_daily({"bronze.bist_equity_daily": df}.get).collect()
    }
    ratio = {s: out[(s, d2)]["adj_ratio"] for s in (*flagged, "ESK", "M0")}
    assert ratio["TEM"] == pytest.approx(95.0 / 102.0)
    assert ratio["ZAM"] == pytest.approx(1.0)
    assert ratio["BDZ"] == pytest.approx(86.0 / 102.0)
    assert ratio["IKI"] == pytest.approx(60.0 / 102.0)
    assert ratio["AZL"] == ratio["DUS"] == ratio["M0"] == pytest.approx(1.0)
    assert ratio["ESK"] == pytest.approx(0.94)
    # Geçmiş fiyat düzeltilir, işlem gününün kendisi değişmez
    assert out[("TEM", d1)]["adj_close"] == pytest.approx(100.0 * 95.0 / 102.0)
    assert out[("TEM", d2)]["adj_close"] == pytest.approx(96.0)
    # İşaret, fiyat düşmese de görünür; boş kod işaret sayılmaz
    assert out[("ZAM", d2)]["corporate_action_day"] and out[("ZAM", d2)]["corporate_action"] == "06"
    assert not out[("AZL", d2)]["corporate_action_day"]
    assert out[("TEM", d1)]["corporate_action"] is None
    assert not out[("DUS", d2)]["corporate_action_day"]


def test_rank_columns_matches_pct_rank(spark):
    df = spark.createDataFrame(
        [
            ("A", True, 1.0, None),
            ("B", True, 3.0, 5.0),
            ("C", True, 2.0, None),
            ("D", False, 9.0, 1.0),
        ],
        "symbol string, liquid boolean, x double, y double",
    )
    got = {
        r["symbol"]: (r["_pr_x"], r["_pr_y"])
        for r in L.rank_columns(df, "symbol", ["x", "y"], ["liquid"]).collect()
    }
    ref = {
        r["symbol"]: (r["px"], r["py"])
        for r in df.select(
            "symbol",
            L.pct_rank("x", ["liquid"]).alias("px"),
            L.pct_rank("y", ["liquid"]).alias("py"),
        ).collect()
    }
    assert got == ref
    assert got["B"] == (1.0, 0.5) and got["A"][1] is None


F_COLS = (
    "symbol string, net_income_ytd double, net_income_ytd_prior double, "
    "net_income_parent_ytd double, net_income_parent_ytd_prior double, cfo_ytd double, "
    "total_assets double, total_assets_prior double, lt_debt double, lt_debt_prior double, "
    "current_assets double, current_assets_prior double, current_liabilities double, "
    "current_liabilities_prior double, paid_in_capital double, paid_in_capital_prior double, "
    "share_issue_ytd double, gross_profit_ytd double, gross_profit_ytd_prior double, "
    "revenue_ytd double, revenue_ytd_prior double"
)


def _f_row(symbol: str, **over) -> tuple:
    """Dokuz ölçütün hepsini geçen şirket; `over` ile tek tek bozulur."""
    row = {
        "net_income_ytd": 120.0,
        "net_income_ytd_prior": 80.0,
        "net_income_parent_ytd": 110.0,
        "net_income_parent_ytd_prior": 75.0,
        "cfo_ytd": 150.0,
        "total_assets": 1000.0,
        "total_assets_prior": 900.0,
        "lt_debt": 100.0,
        "lt_debt_prior": 120.0,
        "current_assets": 400.0,
        "current_assets_prior": 300.0,
        "current_liabilities": 200.0,
        "current_liabilities_prior": 200.0,
        "paid_in_capital": 50.0,
        "paid_in_capital_prior": 50.0,
        "share_issue_ytd": None,
        "gross_profit_ytd": 330.0,
        "gross_profit_ytd_prior": 240.0,
        "revenue_ytd": 1100.0,
        "revenue_ytd_prior": 900.0,
    }
    row.update(over)
    return (symbol, *row.values())


def test_piotroski_f_score(spark):
    rows = [
        _f_row("TAM"),
        # zarar, negatif nakit akışı, artan borç, bedelli artırım: dört ölçüt düşer
        _f_row(
            "ZAYIF",
            net_income_ytd=-10.0,
            cfo_ytd=-20.0,
            lt_debt=200.0,
            share_issue_ytd=40.0,
            paid_in_capital=80.0,
        ),
        # bedelsiz artırım: sermaye artar ama nakit girmez, seyrelme sayılmaz
        _f_row("BEDELSIZ", paid_in_capital=100.0),
        # uzun vadeli borcu hiç olmayan şirket kaldıraç ölçütünü geçer
        _f_row("BORCSUZ", lt_debt=None, lt_debt_prior=None),
        # önceki dönem kolonu olmayan rapor: karşılaştırmalı ölçütler değerlendirilemez
        _f_row(
            "EKSIK",
            net_income_ytd_prior=None,
            net_income_parent_ytd_prior=None,
            total_assets_prior=None,
            current_assets_prior=None,
            current_liabilities_prior=None,
            gross_profit_ytd_prior=None,
            revenue_ytd_prior=None,
            lt_debt_prior=None,
        ),
    ]
    out = {r["symbol"]: r for r in L.piotroski(spark.createDataFrame(rows, F_COLS)).collect()}
    assert (out["TAM"]["f_score"], out["TAM"]["f_score_n"]) == (9, 9)
    weak = out["ZAYIF"]
    assert weak["f_profit"] == 0 and weak["f_cfo"] == 0
    assert weak["f_roa_up"] == 0 and weak["f_leverage"] == 0 and weak["f_no_issue"] == 0
    # nakit akışı (-20) zarardan (-10) da kötü: tahakkuk ölçütü de düşer
    assert weak["f_accrual"] == 0
    assert (weak["f_score"], weak["f_score_n"]) == (3, 9)
    assert out["BEDELSIZ"]["f_no_issue"] == 1 and out["BEDELSIZ"]["f_score"] == 9
    assert out["BORCSUZ"]["f_leverage"] == 1
    miss = out["EKSIK"]
    assert miss["f_roa_up"] is None and miss["f_liquidity"] is None and miss["f_leverage"] is None
    assert (miss["f_score"], miss["f_score_n"]) == (4, 4)


SEC_COLS = (
    "cik string, ticker string, entity_name string, concept string, unit string, start date, "
    "end date, value double, accn string, form string, filed date, duration_days int"
)


def _sec_flow(cik, concept, start, end, value, form, filed, unit="USD"):
    return (
        cik,
        f"T{cik}",
        f"Şirket {cik}",
        concept,
        unit,
        start,
        end,
        value,
        f"{cik}-{filed}",
        form,
        filed,
        (end - start).days,
    )


def _sec_stock(cik, concept, end, value, filed, unit=None):
    unit = unit or ("shares" if concept.startswith("Entity") else "USD")
    return (
        cik,
        f"T{cik}",
        f"Şirket {cik}",
        concept,
        unit,
        None,
        end,
        value,
        "x",
        "10-K",
        filed,
        None,
    )


def _us_facts(spark):
    d = date
    rows = [
        # 1: iki mali yıl + yıl içi 6 aylık dönem (bu yıl, geçen yıl, iki yıl önce)
        _sec_flow("1", "Revenues", d(2023, 1, 1), d(2023, 12, 31), 800.0, "10-K", d(2024, 2, 1)),
        _sec_flow("1", "Revenues", d(2024, 1, 1), d(2024, 12, 31), 1000.0, "10-K", d(2025, 2, 1)),
        _sec_flow("1", "Revenues", d(2023, 1, 1), d(2023, 6, 30), 380.0, "10-Q", d(2023, 8, 1)),
        _sec_flow("1", "Revenues", d(2024, 1, 1), d(2024, 6, 30), 450.0, "10-Q", d(2024, 8, 1)),
        _sec_flow("1", "Revenues", d(2025, 1, 1), d(2025, 6, 30), 600.0, "10-Q", d(2025, 8, 1)),
        _sec_flow(
            "1", "NetIncomeLoss", d(2023, 1, 1), d(2023, 12, 31), 80.0, "10-K", d(2024, 2, 1)
        ),
        _sec_flow(
            "1", "NetIncomeLoss", d(2024, 1, 1), d(2024, 12, 31), 100.0, "10-K", d(2025, 2, 1)
        ),
        _sec_stock("1", "StockholdersEquity", d(2025, 6, 30), 500.0, d(2025, 8, 1)),
        _sec_stock("1", "EntityCommonStockSharesOutstanding", d(2025, 7, 20), 100.0, d(2025, 8, 1)),
        # 2: yalnızca yıllık raporlar, satışlar geriliyor
        _sec_flow("2", "Revenues", d(2023, 1, 1), d(2023, 12, 31), 500.0, "10-K", d(2024, 2, 1)),
        _sec_flow("2", "Revenues", d(2024, 1, 1), d(2024, 12, 31), 450.0, "10-K", d(2025, 2, 1)),
        _sec_stock("2", "StockholdersEquity", d(2024, 12, 31), 300.0, d(2025, 2, 1)),
        _sec_stock("2", "EntityCommonStockSharesOutstanding", d(2025, 1, 20), 50.0, d(2025, 2, 1)),
        # 3: tek mali yıl: büyüme hesaplanamaz
        _sec_flow("3", "Revenues", d(2024, 1, 1), d(2024, 12, 31), 200.0, "10-K", d(2025, 2, 1)),
        # 4: iki yıl önceki ara dönem yok: son mali yılın bir öncekine oranı kullanılır
        _sec_flow("4", "Revenues", d(2023, 1, 1), d(2023, 12, 31), 100.0, "10-K", d(2024, 2, 1)),
        _sec_flow("4", "Revenues", d(2024, 1, 1), d(2024, 12, 31), 150.0, "10-K", d(2025, 2, 1)),
        _sec_flow("4", "Revenues", d(2024, 1, 1), d(2024, 6, 30), 70.0, "10-Q", d(2024, 8, 1)),
        _sec_flow("4", "Revenues", d(2025, 1, 1), d(2025, 6, 30), 90.0, "10-Q", d(2025, 8, 1)),
    ]
    return spark.createDataFrame(rows, SEC_COLS)


def test_us_fundamentals_growth(spark):
    fund = {r["cik"]: r for r in L.us_fundamentals(_us_facts(spark)).collect()}
    one = fund["1"]
    # TTM = 1000 + 600 - 450; bir yıl önceki TTM = 800 + 450 - 380
    assert one["revenue_ttm"] == pytest.approx(1150.0)
    assert one["revenue_ttm_prior"] == pytest.approx(870.0)
    assert one["revenue_growth"] == pytest.approx(1150 / 870 - 1)
    assert one["net_income_ttm"] == pytest.approx(100.0)
    assert one["net_income_growth"] == pytest.approx(0.25)
    assert fund["2"]["revenue_growth"] == pytest.approx(-0.10)
    assert fund["3"]["revenue_ttm"] == pytest.approx(200.0)
    assert fund["3"]["revenue_growth"] is None
    four = fund["4"]
    assert four["revenue_ttm"] == pytest.approx(170.0)
    assert four["revenue_ttm_prior"] is None
    assert four["revenue_growth"] == pytest.approx(0.5)


def test_us_screen_growth_score(spark):
    fund = L.us_fundamentals(_us_facts(spark))
    days = [date(2025, 1, 1) + timedelta(days=i) for i in range(300)]
    px = spark.createDataFrame(
        [(f"T{c}", d, 10.0 + i * 0.01, 1e7) for c in "123" for i, d in enumerate(days)],
        "ticker string, date date, adj_close double, value_traded double",
    ).withColumn("close", pyspark.sql.functions.col("adj_close"))
    feats = L.price_features(px, "ticker", "date", "adj_close", "value_traded")
    universe = spark.createDataFrame(
        [("sp500", f"T{c}", f"Şirket {c}", "Teknoloji") for c in "123"],
        "index_code string, symbol string, name string, sector string",
    )
    screen = {r["symbol"]: r for r in L.us_screen(feats, fund, universe).collect()}
    assert screen["T1"]["revenue_growth"] > screen["T2"]["revenue_growth"]
    assert screen["T1"]["growth_score"] == pytest.approx(1.0)
    assert screen["T2"]["growth_score"] == pytest.approx(0.0)
    # büyümesi hesaplanamayan şirket nötrün biraz altında kalır, ödüllendirilmez
    assert screen["T3"]["growth_score"] == pytest.approx(L.MISSING_SCORE)
    assert screen["T1"]["market_cap"] == pytest.approx(screen["T1"]["close"] * 100)
    assert screen["T1"]["ticker"] == "T1" and screen["T1"]["sec_ticker"] == "T1"
    assert "f_score" not in screen["T1"].asDict()
    assert "dividend_yield" not in screen["T1"].asDict()
    # fiyat tablosu verilince son 12 ayın temettü verimi eklenir; skorlar değişmez
    F = pyspark.sql.functions
    full = px.withColumn(
        "div_cash",
        F.when((F.col("ticker") == "T1") & (F.col("date") == days[-10]), F.lit(0.5)),
    )
    with_dy = {r["symbol"]: r for r in L.us_screen(feats, fund, universe, full).collect()}
    assert with_dy["T1"]["dividend_yield"] == pytest.approx(0.5 / with_dy["T1"]["close"])
    assert with_dy["T2"]["dividend_yield"] == 0.0
    assert with_dy["T1"]["composite_score"] == pytest.approx(screen["T1"]["composite_score"])


BRONZE_SEC_COLS = (
    "cik string, ticker string, entity_name string, taxonomy string, concept string, "
    "unit string, start date, end date, value double, accn string, fy long, fp string, "
    "form string, filed date, frame string, _ingested_at timestamp"
)


def test_sec_facts_sums_share_classes(spark):
    """Çok sınıflı şirketin kapak hisse sayısı sınıflar toplanarak tek satır olur (ADR-041)."""
    from datetime import datetime

    t0, t1 = datetime(2026, 11, 1), datetime(2026, 11, 2)
    end, filed = date(2026, 10, 20), date(2026, 11, 1)
    base = ("1", "FOXA", "Fox", "dei", "EntityCommonStockSharesOutstanding", "shares", None, end)
    rows = [
        (*base, 230.0, "a1", 2027, "Q1", "10-Q", filed, None, t0),  # A sınıfı
        (*base, 235.0, "a1", 2027, "Q1", "10-Q", filed, None, t0),  # B sınıfı
        (*base, 235.0, "a1", 2027, "Q1", "10-Q", filed, None, t1),  # aynı dosya yeniden alındı
        ("1", "FOXA", "Fox", "us-gaap", "Assets", "USD", None, end, 9.0, "a1", 2027, "Q1",
         "10-Q", filed, None, t0),
        ("1", "FOXA", "Fox", "us-gaap", "Assets", "USD", None, end, 9.0, "a1", 2027, "Q1",
         "10-Q", filed, None, t1),
    ]  # fmt: skip
    df = spark.createDataFrame(rows, BRONZE_SEC_COLS)
    out = {r["concept"]: r for r in L.sec_facts({"bronze.sec_companyfacts": df}.get).collect()}
    assert len(out) == 2
    assert out["EntityCommonStockSharesOutstanding"]["value"] == pytest.approx(465.0)
    assert out["EntityCommonStockSharesOutstanding"]["form"] == "10-Q"
    assert out["Assets"]["value"] == pytest.approx(9.0)


def _split_facts(spark):
    d = date
    rows = [
        # Örnek: 8:1 bölünme 20.11.2026; rapor 05.11.2026'da (bölünmeden önce) verildi
        _sec_flow("9", "EarningsPerShareDiluted", d(2025, 7, 1), d(2026, 6, 30), 40.0, "10-K",
                  d(2026, 8, 20)),
        _sec_flow("9", "NetIncomeLoss", d(2025, 7, 1), d(2026, 6, 30), 6000.0, "10-K",
                  d(2026, 8, 20)),
        _sec_flow("9", "Revenues", d(2025, 7, 1), d(2026, 6, 30), 20000.0, "10-K", d(2026, 8, 20)),
        _sec_stock("9", "EntityCommonStockSharesOutstanding", d(2026, 10, 28), 150.0,
                   d(2026, 11, 5)),
        _sec_stock("9", "StockholdersEquity", d(2026, 10, 2), 9000.0, d(2026, 11, 5)),
        # bölünmeden sonra verilmiş rapor zaten yeni bazda: düzeltilmez
        _sec_flow("8", "EarningsPerShareDiluted", d(2025, 7, 1), d(2026, 6, 30), 2.0, "10-K",
                  d(2026, 12, 10)),
        _sec_stock("8", "EntityCommonStockSharesOutstanding", d(2026, 12, 1), 1000.0,
                   d(2026, 12, 10)),
    ]  # fmt: skip
    return spark.createDataFrame(rows, SEC_COLS)


def test_us_fundamentals_split_adjusts_per_share_values(spark):
    splits = spark.createDataFrame(
        [("T9", date(2026, 11, 20), 8.0), ("T8", date(2026, 11, 20), 4.0)],
        "ticker string, execution_date date, ratio double",
    )
    raw = {r["cik"]: r for r in L.us_fundamentals(_split_facts(spark)).collect()}
    adj = {r["cik"]: r for r in L.us_fundamentals(_split_facts(spark), splits).collect()}
    assert raw["9"]["eps_diluted_ttm"] == pytest.approx(40.0)
    assert adj["9"]["eps_diluted_ttm"] == pytest.approx(5.0)
    assert adj["9"]["shares_out"] == pytest.approx(1200.0)
    # tutarlar (net kâr, özkaynak) bölünmeden etkilenmez
    assert adj["9"]["net_income_ttm"] == pytest.approx(6000.0)
    assert adj["9"]["equity"] == pytest.approx(9000.0)
    assert adj["8"]["eps_diluted_ttm"] == pytest.approx(2.0)
    assert adj["8"]["shares_out"] == pytest.approx(1000.0)


def _screen_one(spark, fund, close=50.0, symbols=("T9",)):
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(300)]
    px = spark.createDataFrame(
        [(s, dd, close, 1e8) for s in symbols for dd in days],
        "ticker string, date date, adj_close double, value_traded double",
    ).withColumn("close", F.col("adj_close"))
    feats = L.price_features(px, "ticker", "date", "adj_close", "value_traded")
    universe = spark.createDataFrame(
        [("SP500", s, s, None) for s in symbols],
        "index_code string, symbol string, name string, sector string",
    )
    return {r["symbol"]: r for r in L.us_screen(feats, fund, universe).collect()}


def test_us_screen_after_split_uses_consistent_per_share_values(spark):
    splits = spark.createDataFrame(
        [("T9", date(2026, 11, 20), 8.0)], "ticker string, execution_date date, ratio double"
    )
    # bölünme sonrası fiyat 50 $: düzeltmesiz F/K 50/40 = 1,25 (anlamsız), düzeltilmiş 50/5 = 10
    fixed = _screen_one(spark, L.us_fundamentals(_split_facts(spark), splits))["T9"]
    assert fixed["pe"] == pytest.approx(10.0)
    assert fixed["market_cap"] == pytest.approx(50.0 * 1200)
    stale = _screen_one(spark, L.us_fundamentals(_split_facts(spark)))["T9"]
    assert stale["market_cap"] == pytest.approx(50.0 * 150)  # tutarlı ama eski bazda
    assert stale["pe"] == pytest.approx(1.25)


def test_us_screen_blanks_inconsistent_sec_values(spark):
    d = date
    rows = [
        # BRK benzeri: EPS A sınıfı başına (hisse sayısı × EPS net kârın çok üstünde)
        _sec_flow("7", "EarningsPerShareDiluted", d(2025, 1, 1), d(2025, 12, 31), 40000.0,
                  "10-K", d(2026, 2, 20)),
        _sec_flow("7", "NetIncomeLoss", d(2025, 1, 1), d(2025, 12, 31), 6e10, "10-K",
                  d(2026, 2, 20)),
        _sec_flow("7", "Revenues", d(2025, 1, 1), d(2025, 12, 31), 3e11, "10-K", d(2026, 2, 20)),
        _sec_stock("7", "EntityCommonStockSharesOutstanding", d(2026, 2, 10), 1.3e9,
                   d(2026, 2, 20)),
        _sec_stock("7", "StockholdersEquity", d(2025, 12, 31), 6.5e11, d(2026, 2, 20)),
        # net kâr hasılatın 10 katı: ölçek hatası
        _sec_flow("6", "NetIncomeLoss", d(2025, 1, 1), d(2025, 12, 31), 1e10, "10-K",
                  d(2026, 2, 20)),
        _sec_flow("6", "Revenues", d(2025, 1, 1), d(2025, 12, 31), 1e9, "10-K", d(2026, 2, 20)),
        _sec_stock("6", "StockholdersEquity", d(2025, 12, 31), 5e9, d(2026, 2, 20)),
        _sec_stock("6", "EntityCommonStockSharesOutstanding", d(2026, 2, 10), 1e8, d(2026, 2, 20)),
    ]  # fmt: skip
    fund = L.us_fundamentals(spark.createDataFrame(rows, SEC_COLS))
    s = _screen_one(spark, fund, close=500.0, symbols=("T7", "T6"))
    brk = s["T7"]
    assert brk["market_cap"] is None and brk["pe"] is None and brk["pb"] is None
    assert brk["roe"] == pytest.approx(6e10 / 6.5e11)  # hisse sayısına bağlı olmayan kalır
    assert "SEC hisse sayısı/EPS tutarsız" in brk["warnings"]
    bad = s["T6"]
    assert bad["roe"] is None and bad["earnings_yield"] is None
    assert "SEC kâr verisi tutarsız" in bad["warnings"]
    # eksik oran skora eksik veri gibi girer (uç değer değil)
    assert bad["value_score"] <= 0.5


def test_us_fundamentals_ifrs_and_units(spark):
    d = date
    rows = [
        # 20-F veren IFRS şirketi: ifrs-full kavramları
        _sec_flow("5", "Revenue", d(2025, 1, 1), d(2025, 12, 31), 500.0, "20-F", d(2026, 4, 1)),
        _sec_flow("5", "ProfitLossAttributableToOwnersOfParent", d(2025, 1, 1), d(2025, 12, 31),
                  -50.0, "20-F", d(2026, 4, 1)),
        _sec_stock("5", "EquityAttributableToOwnersOfParent", d(2025, 12, 31), 900.0,
                   d(2026, 4, 1)),
    ]  # fmt: skip
    eur = list(_sec_flow("4", "Revenues", d(2025, 1, 1), d(2025, 12, 31), 7.0, "20-F",
                         d(2026, 4, 1)))  # fmt: skip
    eur[4] = "EUR"
    df = spark.createDataFrame([*rows, tuple(eur)], SEC_COLS)
    out = {r["cik"]: r for r in L.us_fundamentals(df).collect()}
    assert out["5"]["revenue_ttm"] == pytest.approx(500.0)
    assert out["5"]["net_income_ttm"] == pytest.approx(-50.0)
    assert out["5"]["equity"] == pytest.approx(900.0)
    assert "4" not in out or out["4"]["revenue_ttm"] is None  # dolar dışı tutar alınmaz


# ---------------------------------------------------------------- bütün ABD hisseleri (ADR-047)
def test_us_common_stock_filter_matches_connector():
    from finans_radar.ingest.connectors import nasdaqtrader

    assert nasdaqtrader.NON_COMMON_SYMBOL == L.US_NON_COMMON_SYMBOL
    assert nasdaqtrader.NON_COMMON_NAME == L.US_NON_COMMON_NAME


def test_us_universe_cleans_names_and_marks_depositary_shares(spark):
    idx = spark.createDataFrame(
        [("NDX100", "ARM", "Arm Holdings", "Information Technology", None, ts(1))],
        "index_code string, symbol string, name string, sector string, cik string, "
        "_ingested_at timestamp",
    )
    names = {
        "ARM": "Arm Holdings plc - American Depositary Shares",  # bire bir olduğu biliniyor
        "BIRX": "Birx SA - American Depositary Shares, each representing one ordinary share",
        "ONXX": "Onxx Ltd - American Depositary Shares, each representing ten shares",
        "ORAN": "Oransiz AG - American Depository Receipts",
        "KISA": "Kisa Inc. - ADS, each representing 1.25 ordinary shares",
        "DEVB": "Dev Bank plc Common Stock",  # adı söylemiyor, türü söylüyor
        "ADSE": "ADS-TEC ENERGY PLC - Ordinary Shares",
        "CLSB": "Sinifli Inc. Class B Common Stock, par value $0.01 per share",
        "OYSZ": "Oysuz Corp. - Class A Non-Voting Common Stock",
        "FONX": "Fonx Municipal Income Trust Common Shares of Beneficial Interest",
    }
    listings = spark.createDataFrame(
        [(sym, name, "NYSE", 0) for sym, name in names.items()], US_LISTING_COLS
    )
    types = spark.createDataFrame(
        [("DEVB", "CS", ts(1)), ("DEVB", "ADRC", ts(2)), ("CLSB", "CS", ts(2)),
         ("BIRX", "ADRC", ts(2)), ("FONX", "FUND", ts(2))],
        "ticker string, type string, _ingested_at timestamp",
    )  # fmt: skip
    read = {"bronze.wikipedia_us_universe": idx}.__getitem__

    got = {r["symbol"]: r for r in L.us_universe(read, listings, types).collect()}
    assert {s for s, r in got.items() if r["ads"]} == {"ONXX", "ORAN", "KISA", "DEVB"}
    assert {s for s, r in got.items() if r["fund"]} == {"FONX"}
    assert {s: got[s]["name"] for s in names if s != "ARM"} == {
        "BIRX": "Birx SA", "ONXX": "Onxx Ltd", "ORAN": "Oransiz AG", "KISA": "Kisa Inc.",
        "DEVB": "Dev Bank plc", "ADSE": "ADS-TEC ENERGY PLC", "CLSB": "Sinifli Inc. Class B",
        "OYSZ": "Oysuz Corp. - Class A", "FONX": "Fonx Municipal Income Trust",
    }  # fmt: skip
    # tür listesi henüz yoksa yalnızca adlara bakılır
    got = {r["symbol"]: r for r in L.us_universe(read, listings).collect()}
    assert {s for s, r in got.items() if r["ads"]} == {"ONXX", "ORAN", "KISA"}


def test_sec_facts_ignores_proxy_statements_and_impossible_dates(spark):
    """Genel kurul belgesindeki ölçeksiz kâr 10-K'nınkinin yerine geçmez; yıl etiketi korunur."""
    y0, y1 = date(2025, 4, 26), date(2026, 4, 24)
    who = ("1", "OLCK", "Ölçek", "us-gaap", "NetIncomeLoss", "USD")
    rows = [
        (*who, y0, y1, 4.8e9, "k", 2026, "FY", "10-K", date(2026, 6, 18), None, ts(1)),
        (*who, y0, y1, 4801.0, "p", None, None, "DEF 14A", date(2026, 8, 17), "CY2025", ts(1)),
        # dönem sonu verildiği günden sonra: yanlış yazılmış tarih
        (*who, date(2026, 8, 1), date(2026, 10, 31), 7.0, "q", 2027, "Q2", "10-Q",
         date(2026, 9, 1), None, ts(1)),
    ]  # fmt: skip
    df = spark.createDataFrame(rows, BRONZE_SEC_COLS)
    (only,) = L.sec_facts({"bronze.sec_companyfacts": df}.get).collect()
    assert only["value"] == pytest.approx(4.8e9) and only["form"] == "10-K"
    assert only["frame"] == "CY2025"


def _year(cik, concept, year, value, **kw):
    return _sec_flow(
        cik,
        concept,
        date(year, 1, 1),
        date(year, 12, 31),
        value,
        "10-K",
        date(year + 1, 2, 20),
        **kw,
    )


def test_us_fundamentals_drops_items_the_company_stopped_reporting(spark):
    rows = [
        _year("1", "NetIncomeLoss", 2025, 900.0),
        _year("1", "EarningsPerShareDiluted", 2019, 1.21),  # altı yıl önce bırakılmış
        _sec_stock("1", "StockholdersEquity", date(2025, 12, 31), 700.0, date(2026, 2, 20)),
        _sec_stock("1", "CashAndCashEquivalentsAtCarryingValue", date(2017, 12, 31), 5.0,
                   date(2018, 2, 20)),
        _sec_stock("1", "EntityCommonStockSharesOutstanding", date(2011, 2, 17), 9.0,
                   date(2011, 2, 28)),
        # yılda bir verilen kalem güncel sayılır
        _sec_stock("1", "LongTermDebt", date(2024, 12, 31), 40.0, date(2025, 2, 20)),
    ]  # fmt: skip
    (r,) = L.us_fundamentals(spark.createDataFrame(rows, SEC_COLS)).collect()
    assert r["net_income_ttm"] == pytest.approx(900.0) and r["equity"] == pytest.approx(700.0)
    assert r["eps_diluted_ttm"] is None and r["shares_out"] is None and r["cash"] is None
    assert r["lt_debt"] == pytest.approx(40.0)


def test_us_fundamentals_uses_interest_income_for_lenders(spark):
    contract = "RevenueFromContractWithCustomerExcludingAssessedTax"
    rows = [
        # banka: komisyon 20, faiz geliri 500
        _year("1", contract, 2025, 20.0),
        _year("1", contract, 2024, 40.0),
        _year("1", "InterestAndDividendIncomeOperating", 2025, 500.0),
        _year("1", "InterestAndDividendIncomeOperating", 2024, 400.0),
        # mağaza zinciri: satış 900, kredi kartı faizi 30
        _year("2", contract, 2025, 900.0),
        _year("2", "InterestAndDividendIncomeOperating", 2025, 30.0),
        # toplam gelir verildiyse o kullanılır
        _year("3", "Revenues", 2025, 70.0),
        _year("3", "InterestIncomeOperating", 2025, 60.0),
    ]
    out = {r["cik"]: r for r in L.us_fundamentals(spark.createDataFrame(rows, SEC_COLS)).collect()}
    assert out["1"]["revenue_ttm"] == pytest.approx(500.0)
    assert out["1"]["revenue_growth"] == pytest.approx(0.25)
    assert out["2"]["revenue_ttm"] == pytest.approx(900.0)
    assert out["3"]["revenue_ttm"] == pytest.approx(70.0)


def test_us_sic_sector_order(spark):
    """İlk uyan aralık geçerli: özel kodlar genişlerden önce."""
    want = {
        6770: "Blank Check", 6798: "Real Estate", 6022: "Financials", 6324: "Health Care",
        2834: "Health Care", 2844: "Consumer Staples", 2860: "Materials", 1311: "Energy",
        3674: "Information Technology", 3826: "Health Care", 3812: "Industrials",
        7370: "Communication Services", 7372: "Information Technology", 4911: "Utilities",
        5812: "Consumer Discretionary", 0: None,
    }  # fmt: skip
    df = spark.createDataFrame([(k,) for k in want], "sic int")
    got = {
        r["sic"]: r["s"]
        for r in df.select("sic", L.us_sic_sector(F.col("sic")).alias("s")).collect()
    }
    assert got == want


def test_us_screen_covers_listed_companies(spark):
    """Endeks dışı hisse: sektör iş kolundan, ikinci sınıf aynı bilançodan, nedenler uyarıda."""

    def company(cik, sic, shares=100.0, eps=2.0, net=200.0, rev=1000.0, unit="USD"):
        filed = date(2026, 2, 20)
        rows = [
            _sec_stock(cik, L.US_SIC_CONCEPT, None, float(sic), filed, unit="code"),
            _sec_stock(cik, "StockholdersEquity", date(2025, 12, 31), 500.0, filed, unit=unit),
        ]
        if rev is not None:
            rows.append(_year(cik, "Revenues", 2025, rev, unit=unit))
        if net is not None:
            rows.append(_year(cik, "NetIncomeLoss", 2025, net, unit=unit))
        if eps is not None:
            rows.append(_year(cik, "EarningsPerShareDiluted", 2025, eps, unit=f"{unit}/shares"))
        if shares is not None:
            rows.append(
                _sec_stock(cik, "EntityCommonStockSharesOutstanding", date(2026, 2, 1), shares,
                           filed, unit="shares")
            )  # fmt: skip
        return rows

    rows = [
        *company("1", 2834),  # olağan şirket
        *company("2", 3674, shares=None),  # kapakta hisse sayısı yok: net kâr / hisse başı kâr
        *company("3", 7372),  # oranı bilinmeyen depo sertifikası
        *company("4", 6770, shares=None, eps=None, net=5.0, rev=None),  # birleşme şirketi
        *company("5", 6770),  # birleşmesini tamamlamış: kodu eski, satışı var
        *company("6", 2834, unit="EUR"),  # avro ile raporlayan
        *company("7", 3674, shares=None, eps=None),  # hisse sayısı hiç bilinmiyor
        *company("8", 2834, net=-5000.0, eps=-50.0, rev=1000.0),  # satışından çok zarar eden
        *company("9", 6022, net=4000.0, eps=40.0, rev=1000.0),  # satış kalemi yalnızca komisyon
    ]
    fund = L.us_fundamentals(spark.createDataFrame(rows, SEC_COLS))
    syms = [f"T{i}" for i in range(1, 10)] + ["T1.B", "TX", "FONX"]
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(300)]
    px = spark.createDataFrame(
        [(s, dd, 50.0, 1e8) for s in syms for dd in days],
        "ticker string, date date, adj_close double, value_traded double",
    ).withColumn("close", F.col("adj_close"))
    feats = L.price_features(px, "ticker", "date", "adj_close", "value_traded")
    uni = spark.createDataFrame(
        [("LISTED", s, s, None, s == "T3" or None, s == "FONX" or None) for s in syms],
        "index_code string, symbol string, name string, sector string, ads boolean, fund boolean",
    )
    tickers = spark.createDataFrame(
        [("1", "T1", ts(1)), ("1", "T1-B", ts(1)), ("99", "TX", ts(1))],
        "cik string, ticker string, _ingested_at timestamp",
    )
    s = {r["symbol"]: r for r in L.us_screen(feats, fund, uni, tickers=tickers).collect()}
    assert len(s) == len(syms)
    assert s["T1"]["sector"] == "Health Care" and s["T1"]["warnings"] == ""
    assert s["T1"]["pe"] == pytest.approx(25.0) and s["T1"]["market_cap"] == pytest.approx(5000.0)
    # ikinci sınıf hisse aynı bilançoyu alır; bilançosu olmayan yine listede
    assert s["T1.B"]["pe"] == pytest.approx(25.0) and s["T1.B"]["equity"] == pytest.approx(500.0)
    assert s["TX"]["warnings"] == "bilanço verisi yok" and s["TX"]["sector"] is None
    assert (s["FONX"]["sector"], s["FONX"]["warnings"]) == ("Fund", L.US_FUND_NOTE)
    assert s["T2"]["shares_out"] == pytest.approx(100.0) and s["T2"]["pb"] == pytest.approx(10.0)
    ads = s["T3"]
    assert ads["pe"] is None and ads["market_cap"] is None and ads["earnings_yield"] is None
    assert ads["roe"] == pytest.approx(0.4) and ads["warnings"] == L.US_ADS_NOTE
    assert s["T4"]["sector"] == "Blank Check" and s["T4"]["warnings"] == L.US_SPAC_NOTE
    assert s["T5"]["sector"] is None and s["T5"]["warnings"] == ""
    assert s["T6"]["warnings"] == "bilanço verisi yok, dolar dışında raporluyor (EUR)"
    assert s["T7"]["warnings"] == L.US_SHARES_NOTE and s["T7"]["roe"] == pytest.approx(0.4)
    assert "tutarsız" not in s["T8"]["warnings"] and s["T8"]["earnings_yield"] == pytest.approx(
        -1.0
    )
    assert "tutarsız" not in s["T9"]["warnings"] and s["T9"]["pe"] == pytest.approx(1.25)
    # fon ve birleşme şirketi listede kalır, not ve sıra almaz; ötekilerin sırası boşluksuzdur
    scores = [f"{c}_score" for c in ("value", "quality", "growth", "momentum", "risk")]
    for sym in ("FONX", "T4"):
        assert [s[sym][c] for c in (*scores, "composite_score", "rank")] == [None] * 7
    ranks = sorted(r["rank"] for k, r in s.items() if k not in ("FONX", "T4"))
    assert ranks == list(range(1, len(syms) - 1))


def test_us_screen_skips_companies_that_stopped_filing(spark):
    rows = [
        _year("1", "NetIncomeLoss", 2025, 10.0),
        _year("2", "NetIncomeLoss", 2021, 10.0),  # dört yıldır rapor yok
    ]
    fund = L.us_fundamentals(spark.createDataFrame(rows, SEC_COLS))
    assert [r["cik"] for r in L.us_current_only(fund).collect()] == ["1"]
