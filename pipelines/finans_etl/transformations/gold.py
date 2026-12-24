"""Gold: analiz ve tarama tabloları. Tarama sinyalidir, yatırım tavsiyesi değildir."""

import finans_logic as L
from pipeline_env import has, read, table
from pyspark import pipelines as dp
from pyspark.sql import functions as F


def mv(name: str, comment: str):
    return dp.materialized_view(name=table(f"gold.{name}"), comment=comment)


HAS_FX = has(("tcmb", "fx_daily"))
HAS_CPI = has(("tcmb", "inflation_monthly"))
HAS_BIST = has(("bist", "equity_daily"))
HAS_KAP = has(("kap", "financial_reports"))
HAS_US = (has(("massive", "us_daily")) or has(("tiingo", "us_history"))) and has(
    ("wikipedia", "us_universe")
)
HAS_SEC = has(("sec", "companyfacts"))
HAS_US_SPLITS = has(("massive", "us_splits")) or has(("tiingo", "us_history"))
HAS_TSB = has(("tsb", "kasko_values"))


def _asset_parts():
    parts = {}
    fx = read("silver.fx_daily")
    usd = L.month_end_values(fx.where(F.col("currency") == "USD"), "date", "mid", [])
    parts["USD/TRY"] = usd
    parts["EUR/TRY"] = L.month_end_values(fx.where(F.col("currency") == "EUR"), "date", "mid", [])
    if has(("bist", "gold_daily")):
        parts["Altın (gram, TL)"] = L.month_end_values(
            read("silver.gold_prices_daily"), "date", "try_per_gram", []
        )
    if HAS_BIST:
        parts["BIST 100 (eşit ağırlık vekil)"] = L.month_end_values(
            read("silver.bist100_ew_index"), "trade_date", "index_value", []
        )
    if has(("bist", "indices_daily")):
        idx = read("silver.bist_indices_daily")
        parts["BIST 100 (resmi)"] = L.month_end_values(
            idx.where((F.col("index_code") == "XU100") & (F.col("index_kind") == "price")),
            "date",
            "close",
            [],
        )
        parts["BIST 100 getiri endeksi"] = L.month_end_values(
            idx.where(
                (F.col("index_kind") == "return")
                & (F.col("currency") == "TRY")
                & F.col("index_code").startswith("XU100")
            ),
            "date",
            "close",
            [],
        )
    if has(("bist", "tlref_index")):
        parts["TLREF (para piyasası)"] = L.month_end_values(
            read("silver.tlref_index"), "date", "close", []
        )
    if has(("fred", "series")):
        fred = read("silver.fred_series")
        for sid, name in (("SP500", "S&P 500 (TL)"), ("NASDAQCOM", "Nasdaq Composite (TL)")):
            m = L.month_end_values(fred.where(F.col("series_id") == sid), "date", "value", [])
            parts[name] = m.join(usd.withColumnRenamed("value", "usd"), "month").select(
                "month", (F.col("value") * F.col("usd")).alias("value")
            )
    if HAS_TSB:
        parts["Otomobil (kasko değer endeksi)"] = read("gold.kasko_index").select(
            F.col("list_month").alias("month"), F.col("index_value").alias("value")
        )
    if has(("evds", "datagroups")):
        evds = read("silver.evds_series")
        parts["Konut (KFE)"] = L.month_end_values(
            evds.where(F.col("series_key") == "TP_KFE_TR"), "date", "value", []
        )
    return parts, usd


if HAS_FX and HAS_CPI:

    @mv("asset_monthly", "Varlık sınıflarının ay sonu değerleri (TL)")
    def asset_monthly():
        parts, _ = _asset_parts()
        return L.asset_monthly(parts)

    @mv("asset_returns", "Varlık getirileri: nominal TL, reel TL (TÜFE) ve USD; 1-60 ay")
    def asset_returns():
        usd = L.month_end_values(
            read("silver.fx_daily").where(F.col("currency") == "USD"), "date", "mid", []
        )
        return L.asset_returns(read("gold.asset_monthly"), read("silver.cpi_monthly"), usd)

    @mv("asset_returns_latest", "Her varlık ve vade için reel getirisi olan en son ayın getirileri")
    def asset_returns_latest():
        from pyspark.sql import Window

        r = read("gold.asset_returns")
        # TÜFE bir ay gecikmeli: reel getirisi hesaplanabilen en son ay tercih edilir
        w = Window.partitionBy("asset", "horizon").orderBy(
            F.col("real_try").isNull().asc(), F.col("month").desc()
        )
        return r.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")


if HAS_BIST:

    @mv("bist_features", "BIST hisseleri: son gün getiri, momentum, oynaklık, düşüş, likidite")
    def bist_features():
        return L.price_features(
            read("silver.bist_equity_daily"), "symbol", "trade_date", "adj_close", "traded_value"
        )

    @mv("bist_screen", "BIST tarama: değer, kalite, büyüme, momentum, risk skorları")
    def bist_screen():
        if HAS_KAP:
            fundamentals = read("silver.kap_fundamentals")
        else:
            fundamentals = (
                read("silver.bist_equity_daily")
                .select("symbol")
                .limit(0)
                .select(
                    "symbol",
                    *[
                        F.lit(None).cast("double").alias(c)
                        for c in (
                            "paid_in_capital",
                            "equity_parent",
                            "total_assets",
                            "cash",
                            "st_debt",
                            "lt_debt_current",
                            "lt_debt",
                            "revenue_ann",
                            "operating_profit_ann",
                            "net_income_parent_ann",
                            "cfo_ann",
                            "capex_ann",
                            "revenue_ytd",
                            "revenue_ytd_prior",
                            "net_income_parent_ytd",
                            "net_income_parent_ytd_prior",
                            "operating_profit_ytd",
                        )
                    ],
                    F.lit(None).cast("date").alias("report_end"),
                    F.lit(None).cast("timestamp").alias("publish_ts"),
                )
            )
        return L.bist_screen(read("gold.bist_features"), fundamentals)


if HAS_US:

    @mv("us_features", "ABD hisseleri: son gün fiyat özellikleri")
    def us_features():
        return L.price_features(
            read("silver.us_prices_daily"), "ticker", "date", "adj_close", "value_traded"
        )


if HAS_SEC:

    @mv("us_fundamentals", "ABD şirketleri: TTM akış kalemleri ve son bilanço (SEC)")
    def us_fundamentals():
        # Hisse başı kalemler bölünmelere göre bugünkü pay bazına çevrilir (ADR-041)
        splits = read("silver.us_splits") if HAS_US_SPLITS else None
        return L.us_fundamentals(read("silver.sec_facts"), splits)


if HAS_US and HAS_SEC:

    @mv("us_screen", "ABD tarama: değer, kalite, büyüme, momentum, risk skorları")
    def us_screen():
        return L.us_screen(
            read("gold.us_features"),
            read("gold.us_fundamentals"),
            read("silver.us_universe"),
            read("silver.us_prices_daily"),
            tickers=read("bronze.sec_tickers") if has(("sec", "tickers")) else None,
        )


if HAS_BIST or (HAS_US and HAS_SEC):

    @mv(
        "opportunities",
        "Fırsat Radarı: likit hisseler arasında en yüksek kompozit skorlu 30'ar hisse",
    )
    def opportunities():
        cols = [
            "market",
            "symbol",
            "name",
            "close",
            "composite_score",
            "rank",
            "value_score",
            "quality_score",
            "growth_score",
            "momentum_score",
            "risk_score",
            "pe",
            "pb",
            "roe",
            "ret_1m",
            "ret_12m",
            "mom_12_1",
            "vol_3m",
            "max_dd_1y",
            "reasons",
            "warnings",
        ]
        frames = []
        if HAS_BIST:
            frames.append(
                read("gold.bist_screen")
                .withColumn("market", F.lit("BIST"))
                .withColumn("as_of", F.col("trade_date"))
            )
        if HAS_US and HAS_SEC:
            frames.append(
                read("gold.us_screen")
                .withColumn("market", F.lit("ABD"))
                .withColumn("as_of", F.col("date"))
            )
        out = None
        for f in frames:
            for c in cols:  # pazarlar arasında eksik metrik -> boş
                if c not in f.columns:
                    f = f.withColumn(c, F.lit(None).cast("double"))
            f = f.where(F.col("liquid") & (F.col("rank") <= 30)).select("as_of", *cols)
            out = f if out is None else out.unionByName(f)
        return out.withColumn("note", F.lit("Tarama sinyalidir, yatırım tavsiyesi değildir."))


if HAS_TSB:

    @mv("kasko_index", "Otomobil değer endeksi: aynı model/yıl için aylık değişimden zincirlenmiş")
    def kasko_index():
        return L.kasko_index(read("silver.kasko_values"))

    if HAS_FX and HAS_CPI:

        @mv("kasko_models", "Son ay araç değerleri ve 12 aylık nominal/reel/USD değişim")
        def kasko_models():
            return L.kasko_models(
                read("silver.kasko_values"), read("silver.cpi_monthly"), read("silver.fx_daily")
            )

        @mv(
            "kasko_brand_retention",
            "Markaların değer koruması: 1-5 yaşındaki modellerde 12 aylık reel değişim",
        )
        def kasko_brand_retention():
            return L.kasko_brand_retention(read("gold.kasko_models"))


if has(("evds", "datagroups")) and HAS_FX and HAS_CPI:

    @mv("evds_latest", "EVDS serilerinin son değeri ve 12 aylık değişimi")
    def evds_latest():
        from pyspark.sql import Window

        s = read("silver.evds_series")
        w = Window.partitionBy("datagroup_code", "series_key").orderBy(F.col("date").desc())
        s = s.withColumn("_rn", F.row_number().over(w))
        last = s.where("_rn = 1").select("datagroup_code", "series_key", "date", "value")
        prev = s.select(
            "datagroup_code",
            "series_key",
            F.col("date").alias("prev_date"),
            F.col("value").alias("value_12m_ago"),
        )
        return (
            last.join(prev, ["datagroup_code", "series_key"], "left")
            .where((F.col("prev_date") == F.add_months("date", -12)) | F.col("prev_date").isNull())
            .dropDuplicates(["datagroup_code", "series_key"])
            .withColumn("chg_12m", F.try_divide(F.col("value"), F.col("value_12m_ago")) - 1)
        )


if has(("evds", "datagroups")) and HAS_FX and HAS_CPI:

    @mv(
        "konut_il",
        "İl bazında konut m² fiyatı, m² kira, brüt kira getirisi; nominal/reel/USD değişim",
    )
    def konut_il():
        return L.housing_by_province(
            read("silver.evds_series"), read("silver.cpi_monthly"), read("silver.fx_daily")
        )

    @mv("konut_il_latest", "İl bazında son çeyrek konut fiyatı, kira getirisi ve 12 aylık değişim")
    def konut_il_latest():
        return L.latest_per(read("gold.konut_il"), ["il_key"])

    @mv("konut_kfe", "TCMB Konut Fiyat Endeksi: bölge bazında aylık, nominal/reel/USD değişim")
    def konut_kfe():
        return L.housing_price_index(
            read("silver.evds_series"), read("silver.cpi_monthly"), read("silver.fx_daily")
        )

    @mv("konut_kfe_latest", "Konut fiyat endeksi: her bölgenin son ayı")
    def konut_kfe_latest():
        return L.latest_per(read("gold.konut_kfe"), ["region_code"])


if has(("tuik", "housing"), ("tuik", "codelists")):

    @mv(
        "konut_satis",
        "TÜİK il bazında aylık konut satışları: ipotekli, ilk el, ikinci el, 12 aylık",
    )
    def konut_satis():
        return L.housing_sales(read("silver.tuik_housing"), read("silver.tuik_codes"))

    @mv("konut_satis_latest", "İl bazında son ay konut satışları ve 12 aylık toplam/değişim")
    def konut_satis_latest():
        return L.latest_per(read("gold.konut_satis"), ["area_code"])
