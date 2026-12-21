"""Ops: veri çekme çalıştırma kayıtları ve veri tazeliği."""

from pipeline_env import RAW_ROOT, has, read, spark, table
from pyspark import pipelines as dp
from pyspark.sql import functions as F


@dp.materialized_view(name=table("ops.ingest_runs"), comment="finans-ingest çalıştırma kayıtları")
def ingest_runs():
    return (
        spark.read.option("multiLine", "true")
        .option("recursiveFileLookup", "true")
        .json(f"{RAW_ROOT}/_manifests/")
        .withColumn("started_at", F.to_timestamp("started_at"))
        .withColumn("finished_at", F.to_timestamp("finished_at"))
        .withColumn("error_count", F.size("errors"))
        .drop("errors", "files")
    )


_FRESHNESS = [
    (("bist", "equity_daily"), "silver.bist_equity_daily", "trade_date"),
    (("bist", "gold_daily"), "silver.gold_prices_daily", "date"),
    (("tcmb", "fx_daily"), "silver.fx_daily", "date"),
    (("tcmb", "inflation_monthly"), "silver.cpi_monthly", "date"),
    (("fred", "series"), "silver.fred_series", "date"),
    (("kap", "financial_reports"), "silver.kap_fundamentals", "report_end"),
    (("kap", "report_dates"), "silver.kap_report_dates", "publish_ts"),
    (("tsb", "kasko_values"), "silver.kasko_values", "list_month"),
    (("massive", "us_daily"), "silver.us_prices_daily", "date"),
    (("evds", "datagroups"), "silver.evds_series", "date"),
]


@dp.materialized_view(name=table("ops.data_freshness"), comment="Her tablonun en son veri tarihi")
def data_freshness():
    out = None
    for pair, name, col in _FRESHNESS:
        if not has(pair):
            continue
        df = (
            read(name)
            .agg(F.max(col).cast("date").alias("latest_date"))
            .withColumn("table_name", F.lit(name))
        )
        out = df if out is None else out.unionByName(df)
    if out is None:
        out = spark.createDataFrame([], "latest_date date, table_name string")
    return out.withColumn("days_old", F.datediff(F.current_date(), "latest_date"))
