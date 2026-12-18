"""Pipeline dönüşüm mantığı testleri: yerel PySpark, sentetik veri."""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

pyspark = pytest.importorskip("pyspark")
from pyspark.sql import SparkSession  # noqa: E402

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
    assert out[date(2020, 1, 6)]["source"] == "massive"  # çakışmada Massive
    assert out[date(2020, 1, 6)]["close"] == 2.7
    assert out[date(2020, 1, 2)]["adj_close"] == pytest.approx(2.5)  # 10 / 4
    assert out[date(2020, 1, 3)]["adj_close"] == pytest.approx(2.5)  # bölünme günü düzeltilmez


def test_latest_snapshot_keeps_last_run(spark):
    df = spark.createDataFrame(
        [("DAX", "SAP", ts(1)), ("DAX", "SAP", ts(2)), ("DAX", "ADS", ts(2))],
        "index_code string, symbol string, _ingested_at timestamp",
    )
    assert sorted(r["symbol"] for r in L.latest_snapshot(df).collect()) == ["ADS", "SAP"]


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
