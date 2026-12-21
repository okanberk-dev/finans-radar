"""Pipeline mantığını yerel Parquet verisi üzerinde PySpark ile çalıştırır (Databricks'e gitmeden).

Kullanım:
    LOCAL_RAW_DIR=data/raw python scripts/local_pipeline_check.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

sys.path.insert(0, str(Path(__file__).parents[1] / "pipelines" / "finans_etl"))
import finans_logic as L  # noqa: E402

RAW = Path(os.environ.get("LOCAL_RAW_DIR", "data/raw"))
spark = (
    SparkSession.builder.master("local[2]")
    .config("spark.sql.shuffle.partitions", "4")
    .config("spark.ui.enabled", "false")
    .config("spark.driver.memory", "3g")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("ERROR")

tables: dict[str, DataFrame] = {}


def bronze(source: str, dataset: str) -> bool:
    path = RAW / source / dataset
    if not path.exists():
        return False
    df = (
        spark.read.option("recursiveFileLookup", "true")
        .parquet(str(path))
        .withColumn("_file_path", F.input_file_name())
    )
    tables[f"bronze.{source}_{dataset}"] = df
    return True


def read(name: str) -> DataFrame:
    return tables[name]


def put(name: str, df: DataFrame) -> DataFrame:
    df = df.cache()
    tables[name] = df
    print(f"{name:32s} {df.count():>9,d} satır")
    return df


for src in ["bist", "tcmb", "kap", "fred", "wikipedia", "tsb", "evds", "sec", "massive"]:
    for ds_path in (RAW / src).glob("*") if (RAW / src).exists() else []:
        bronze(src, ds_path.name)

has = lambda name: name in tables  # noqa: E731

if has("bronze.bist_equity_daily"):
    put("silver.bist_equity_daily", L.bist_equity_daily(read))
    put("silver.bist100_ew_index", L.bist100_ew_index(read("silver.bist_equity_daily")))
if has("bronze.bist_indices_daily"):
    put("silver.bist_indices_daily", L.bist_indices_daily(read))
if has("bronze.bist_gold_daily"):
    put("silver.gold_prices_daily", L.gold_prices_daily(read))
if has("bronze.bist_tlref_index"):
    put("silver.tlref_index", L.tlref_index(read))
put("silver.fx_daily", L.fx_daily(read))
put("silver.cpi_monthly", L.cpi_monthly(read))
put("silver.policy_rates", L.policy_rates(read))
if has("bronze.fred_series"):
    put("silver.fred_series", L.fred_series(read))
if has("bronze.kap_financial_reports"):
    put("silver.kap_financial_items", L.kap_financial_items(read))
    put("silver.kap_fundamentals", L.kap_fundamentals(read("silver.kap_financial_items")))
if has("bronze.tsb_kasko_values"):
    put("silver.kasko_values", L.kasko_values(read))
    put("gold.kasko_index", L.kasko_index(read("silver.kasko_values")))
    put(
        "gold.kasko_models",
        L.kasko_models(
            read("silver.kasko_values"), read("silver.cpi_monthly"), read("silver.fx_daily")
        ),
    )
    put("gold.kasko_brand_retention", L.kasko_brand_retention(read("gold.kasko_models")))
if has("bronze.wikipedia_us_universe"):
    put("silver.us_universe", L.us_universe(read))
    if has("bronze.wikipedia_sp500_changes"):
        changes = L.latest_snapshot(read("bronze.wikipedia_sp500_changes"))
        put("silver.sp500_membership", L.sp500_membership(changes, read("silver.us_universe")))

if has("silver.bist_equity_daily"):
    feats = put(
        "gold.bist_features",
        L.price_features(
            read("silver.bist_equity_daily"), "symbol", "trade_date", "adj_close", "traded_value"
        ),
    )
    if has("silver.kap_fundamentals"):
        screen = put("gold.bist_screen", L.bist_screen(feats, read("silver.kap_fundamentals")))
        print(
            screen.where("liquid")
            .orderBy("rank")
            .select(
                "rank",
                "symbol",
                "close",
                F.round("composite_score", 3).alias("score"),
                "pe",
                "pb",
                "reasons",
                "warnings",
            )
            .limit(8)
            .toPandas()
            .to_string()
        )
        print(
            screen.where(F.col("pe").isNotNull())
            .select("symbol", "market_cap", "pe", "pb", "roe", "revenue_growth_real")
            .toPandas()
            .to_string()
        )

usd = L.month_end_values(
    read("silver.fx_daily").where(F.col("currency") == "USD"), "date", "mid", []
)
parts = {"USD/TRY": usd}
if has("silver.gold_prices_daily"):
    parts["Altın (gram, TL)"] = L.month_end_values(
        read("silver.gold_prices_daily"), "date", "try_per_gram", []
    )
if has("gold.kasko_index"):
    parts["Otomobil"] = read("gold.kasko_index").select(
        F.col("list_month").alias("month"), F.col("index_value").alias("value")
    )
assets = put("gold.asset_monthly", L.asset_monthly(parts))
rets = put("gold.asset_returns", L.asset_returns(assets, read("silver.cpi_monthly"), usd))
print(rets.orderBy(F.col("month").desc()).limit(8).toPandas().to_string())

if has("gold.kasko_models"):
    print(
        read("gold.kasko_brand_retention")
        .orderBy(F.col("median_real_12m").desc())
        .limit(8)
        .toPandas()
        .to_string()
    )
spark.stop()
