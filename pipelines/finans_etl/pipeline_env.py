"""Pipeline ortam ayarları ve veri seti varlık kontrolü (pipeline kök klasöründe; sys.path'te)."""

from __future__ import annotations

import functools
import itertools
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
    ("kap", "disclosures"),
    ("kap", "report_dates"),
    ("fred", "series"),
    ("wikipedia", "us_universe"),
    ("wikipedia", "de_universe"),
    ("wikipedia", "dax_annual"),
    ("nasdaqtrader", "us_listings"),
    ("tiingo", "us_history"),
    ("sec", "tickers"),
    ("sec", "companyfacts"),
    ("sec", "filings"),
    ("massive", "us_daily"),
    ("massive", "us_splits"),
    ("massive", "us_dividends"),
    ("massive", "us_tickers"),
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
@functools.lru_cache(maxsize=1)
def _files_api():
    """Databricks SDK Files API; yerel testlerde (SDK kimliği yoksa) None."""
    try:
        from databricks.sdk import WorkspaceClient

        return WorkspaceClient().files
    except Exception:
        return None


def _entries(path: str) -> list[tuple[str, bool]] | None:
    """Klasörün ilk birkaç girdisi (ad, klasör mü). Yoksa None.

    Volume'u FUSE üzerinden listelemek (os.listdir/os.walk) binlerce dosyalı ve yazılmakta olan
    klasörlerde dakikalarca kilitleniyor ve pipeline başlangıcını saatlerce bekletiyordu (ADR-015).
    Files API ilk sayfayı ~0,2 sn'de döndürür; yalnızca ilk sayfa okunur.
    """
    api = _files_api()
    try:
        if api is not None:
            it = api.list_directory_contents(path, page_size=20)
            return [(e.name, bool(e.is_directory)) for e in itertools.islice(it, 20)]
        return [(n, os.path.isdir(f"{path}/{n}")) for n in sorted(os.listdir(path))[:20]]
    except Exception:
        return None


@functools.cache
def available(source: str, dataset: str) -> bool:
    """Veri setinde en az bir parquet var mı? (en fazla üç seviye, her seviyede ilk alt klasör)"""
    path = f"{RAW_ROOT}/{source}/{dataset}"
    for _ in range(3):
        entries = _entries(path)
        if not entries:
            return False
        if any(name.endswith(".parquet") and not is_dir for name, is_dir in entries):
            return True
        subdirs = sorted(name.rstrip("/") for name, is_dir in entries if is_dir and "=" in name)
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
