"""Pipeline ortam ayarları ve veri seti varlık kontrolü (pipeline kök klasöründe; sys.path'te)."""

from __future__ import annotations

import functools
import os

from pyspark.sql import DataFrame, SparkSession

spark = SparkSession.getActiveSession() or SparkSession.builder.getOrCreate()

CATALOG = spark.conf.get("finans.catalog", "finans")
RAW_ROOT = spark.conf.get("finans.raw_root", f"/Volumes/{CATALOG}/bronze/raw").rstrip("/")

# Volume'da klasörü olan (yani en az bir kez veri yazılmış) kaynak/veri setleri bronze'a alınır
BRONZE_DATASETS: list[tuple[str, str]] = [
    ("bist", "equity_daily"),
    ("bist", "indices_daily"),
    ("bist", "index_members"),
    ("bist", "gold_daily"),
    ("bist", "tlref_index"),
    ("tcmb", "fx_daily"),
    ("tcmb", "inflation_monthly"),
    ("tcmb", "policy_rates"),
    ("kap", "companies"),
    ("kap", "financial_reports"),
    ("fred", "series"),
    ("wikipedia", "us_universe"),
    ("wikipedia", "de_universe"),
    ("wikipedia", "dax_annual"),
    ("nasdaqtrader", "us_listings"),
    ("tiingo", "us_history"),
    ("sec", "tickers"),
    ("sec", "companyfacts"),
    ("massive", "us_daily"),
    ("massive", "us_splits"),
    ("massive", "us_dividends"),
    ("eodhd", "bist_symbols"),
    ("eodhd", "bist_daily"),
    ("eodhd", "bist_splits"),
    ("eodhd", "bist_dividends"),
    ("evds", "catalog"),
    ("evds", "datagroups"),
    ("tsb", "kasko_values"),
    ("tuik", "dataflows"),
    ("tuik", "housing"),
    ("tuik", "vehicles"),
    ("tuik", "codelists"),
]


@functools.cache
def available(source: str, dataset: str) -> bool:
    """Veri setinde en az bir parquet var mı?

    os.walk volume (FUSE) üzerinde her girdiye stat attığı için binlerce dosyalı klasörlerde
    pipeline başlangıcını saatlerce uzatabiliyor. Bu yüzden yalnızca isim listesi (listdir) ve
    en fazla iki seviye, her seviyede tek alt klasör.
    """
    path = f"{RAW_ROOT}/{source}/{dataset}"
    for _ in range(3):
        try:
            names = os.listdir(path)
        except OSError:
            return False
        if any(n.endswith(".parquet") for n in names):
            return True
        subdirs = sorted(n for n in names if "=" in n and not n.endswith(".parquet"))
        if not subdirs:
            return False
        path = f"{path}/{subdirs[0]}"
    return False


def has(*pairs: tuple[str, str]) -> bool:
    return all(available(s, d) for s, d in pairs)


def read(name: str) -> DataFrame:
    """'silver.fx_daily' -> '<katalog>.silver.fx_daily' (aynı pipeline'daki tablolar bağımlılık olur)."""
    return spark.read.table(f"{CATALOG}.{name}")


def table(name: str) -> str:
    return f"{CATALOG}.{name}"
