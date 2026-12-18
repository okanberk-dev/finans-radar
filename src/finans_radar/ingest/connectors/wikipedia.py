"""ABD hisse evreni: S&P 500 ve Nasdaq-100 bileşen listeleri (Wikipedia, CC BY-SA)."""

from __future__ import annotations

import io
import logging
from collections.abc import Iterator
from datetime import date

import pandas as pd

from finans_radar.core.frames import conform, snake
from finans_radar.core.http import HttpClient
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext
from finans_radar.ingest.registry import register

log = logging.getLogger(__name__)

PAGES = {
    "SP500": "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
    "NDX100": "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies",
}

SCHEMA = {
    "index_code": "string",
    "symbol": "string",
    "name": "string",
    "sector": "string",
    "sub_industry": "string",
    "cik": "string",
}


def _pick_table(tables: list[pd.DataFrame]) -> pd.DataFrame:
    for t in tables:
        cols = {snake(c) for c in t.columns.map(str)}
        if cols & {"symbol", "ticker"} and len(t) > 50:
            return t
    raise ValueError("Bileşen tablosu bulunamadı")


def parse_constituents(html: str, index_code: str) -> pd.DataFrame:
    table = _pick_table(pd.read_html(io.StringIO(html)))
    table.columns = [snake(c) for c in table.columns.map(str)]
    df = table.rename(
        columns={
            "ticker": "symbol",
            "security": "name",
            "company": "name",
            "gics_sector": "sector",
            "icb_industry": "sector",
            "gics_sub_industry": "sub_industry",
            "icb_subsector": "sub_industry",
        }
    )
    df["index_code"] = index_code
    if "cik" in df.columns:
        df["cik"] = df["cik"].astype(str).str.replace(r"\D", "", regex=True).str.zfill(10)
    return conform(df, SCHEMA)


def fetch_us_universe(http: HttpClient) -> pd.DataFrame:
    frames = []
    for code, url in PAGES.items():
        try:
            frames.append(parse_constituents(http.get(url).text, code))
        except Exception:
            log.exception("%s bileşenleri alınamadı", code)
    if not frames:
        raise RuntimeError("Hiçbir ABD endeks listesi alınamadı")
    return pd.concat(frames, ignore_index=True)


@register
class Wikipedia(Connector):
    name = "wikipedia"
    description = "ABD hisse evreni (S&P 500 ve Nasdaq-100 bileşenleri)"
    datasets = {
        "us_universe": Dataset("us_universe", "S&P 500 ve Nasdaq-100 bileşenleri", "weekly")
    }

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        yield Batch(fetch_us_universe(self.http), f"snapshot={date.today().isoformat()}")
