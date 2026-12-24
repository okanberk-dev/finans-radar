"""Nasdaq Trader sembol dizini: ABD'de işlem gören tüm menkul kıymetler.

nasdaqtraded.txt Nasdaq'ın herkese açık yayımladığı, gün içinde güncellenen '|' ayraçlı
dosyadır (NASDAQ, NYSE, NYSE American, Arca, Cboe listeleri). Son satır dosya oluşturma
zamanıdır ve atılır. Test hisseleri elenir.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterator
from datetime import date

import pandas as pd

from finans_radar.core.frames import conform, snake
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext
from finans_radar.ingest.registry import register

URL = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt"

EXCHANGES = {
    "Q": "NASDAQ",
    "N": "NYSE",
    "A": "NYSE American",
    "P": "NYSE Arca",
    "Z": "Cboe BZX",
    "V": "IEX",
}
NASDAQ_TIERS = {"Q": "Global Select", "G": "Global Market", "S": "Capital Market"}

SCHEMA = {
    "symbol": "string",
    "name": "string",
    "exchange": "string",
    "nasdaq_tier": "string",
    "is_etf": "long",
    "round_lot": "long",
    "financial_status": "string",
    "cqs_symbol": "string",
}


# Adi hisse olmayanlar; pipeline'daki `us_common_stocks` ile aynı süzgeç (eşitliğini test sınar).
# Oradaki açıklama: varant, rüçhan, birim, imtiyazlı, borçlanma aracı, sertifika, fon.
NON_COMMON_SYMBOL = r"\$|\.(U|W|WS|R|RT|WI)$"
NON_COMMON_NAME = (
    r"(?i)\bwarrants?\b|\brights?\b(?! to receive)|\bunits?\b(?! corp)|\bpreferred\b"
    r"|\bpreference\b|\bpfd\b(?!.*ordinary)|\bnotes?\b|\bdebentures?\b|\bbonds?\b(?!,? inc)"
    r"|\betns?\b|exchange traded notes?|\bcertificates?\b|\bcerts\b|\bfund\b|\d%"
)


def common_symbols(listings: pd.DataFrame) -> set[str]:
    """Dizindeki adi hisselerin (ADS'ler dahil) sembolleri."""
    symbol, name = re.compile(NON_COMMON_SYMBOL), re.compile(NON_COMMON_NAME)
    rows = zip(listings["symbol"], listings["name"], listings["is_etf"], strict=True)
    return {
        str(s)
        for s, n, etf in rows
        if not pd.isna(s)
        and etf != 1
        and not symbol.search(str(s))
        and not name.search("" if pd.isna(n) else str(n))
    }


def parse_nasdaqtraded(text: str) -> pd.DataFrame:
    lines = [ln for ln in text.splitlines() if ln and not ln.startswith("File Creation Time")]
    df = pd.read_csv(io.StringIO("\n".join(lines)), sep="|", dtype=str, keep_default_na=False)
    df.columns = [snake(c) for c in df.columns]
    df = df[df["test_issue"] == "N"]
    out = pd.DataFrame(
        {
            "symbol": df["symbol"].str.strip(),
            "name": df["security_name"].str.strip(),
            "exchange": df["listing_exchange"].map(EXCHANGES).fillna(df["listing_exchange"]),
            "nasdaq_tier": df["market_category"].map(NASDAQ_TIERS),
            "is_etf": (df["etf"] == "Y").astype(int),
            "round_lot": pd.to_numeric(df["round_lot_size"], errors="coerce"),
            "financial_status": df.get("financial_status"),
            "cqs_symbol": df.get("cqs_symbol"),
        }
    )
    return conform(out, SCHEMA)


@register
class NasdaqTrader(Connector):
    name = "nasdaqtrader"
    description = "ABD'de işlem gören tüm hisse ve ETF'ler (Nasdaq sembol dizini)"
    datasets = {
        "us_listings": Dataset(
            # Günlük: yeni listelenen hisse ertesi gün evrene (LISTED) girer
            "us_listings",
            "Tüm ABD listeleri: borsa, Nasdaq katmanı, ETF bayrağı",
            "daily",
        )
    }

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        df = parse_nasdaqtraded(self.http.get(URL).text)
        yield Batch(df, f"snapshot={date.today().isoformat()}")
