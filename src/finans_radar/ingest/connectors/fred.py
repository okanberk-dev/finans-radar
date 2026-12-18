"""FRED (St. Louis Fed): anahtarsız CSV indirme adresi.

https://fred.stlouisfed.org/graph/fredgraph.csv?id=SERIES
"""

from __future__ import annotations

import io
from collections.abc import Iterator
from datetime import date

import pandas as pd

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext
from finans_radar.ingest.registry import register

SERIES: dict[str, str] = {
    "SP500": "S&P 500 endeksi (günlük, son 10 yıl)",
    "NASDAQCOM": "NASDAQ Composite",
    "DJIA": "Dow Jones Industrial Average",
    "VIXCLS": "VIX volatilite endeksi",
    "DGS10": "ABD 10 yıllık tahvil faizi",
    "DGS2": "ABD 2 yıllık tahvil faizi",
    "DGS3MO": "ABD 3 aylık bono faizi",
    "T10Y2Y": "10Y-2Y getiri eğrisi farkı",
    "T10YIE": "10 yıllık başabaş enflasyon beklentisi",
    "FEDFUNDS": "Fed fonlama faizi",
    "CPIAUCSL": "ABD TÜFE",
    "CPILFESL": "ABD çekirdek TÜFE",
    "UNRATE": "ABD işsizlik oranı",
    "PAYEMS": "Tarım dışı istihdam",
    "INDPRO": "Sanayi üretimi",
    "GDPC1": "Reel GSYH",
    "UMCSENT": "Michigan tüketici güveni",
    "BAMLH0A0HYM2": "Yüksek getirili tahvil spreadi",
    "NFCI": "Chicago Fed finansal koşullar endeksi",
    "DTWEXBGS": "Geniş dolar endeksi",
    "DEXUSEU": "USD/EUR",
    "DCOILWTICO": "WTI ham petrol",
    "MORTGAGE30US": "30 yıllık konut kredisi faizi",
    "CSUSHPINSA": "Case-Shiller ABD konut fiyat endeksi",
    "M2SL": "M2 para arzı",
    "TURCPIALLMINMEI": "Türkiye TÜFE (OECD, 1955-2025; 2005 öncesi reel hesap için)",
}

SCHEMA = {"series_id": "string", "date": "date", "value": "double"}


def parse_fredgraph_csv(raw: bytes, series_id: str) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), dtype=str)
    df.columns = ["date", "value"] + list(df.columns[2:])
    df["value"] = df["value"].replace(".", None)
    df["series_id"] = series_id
    return conform(df, SCHEMA)


@register
class FRED(Connector):
    name = "fred"
    description = "FRED makro ve piyasa serileri (anahtarsız CSV)"
    datasets = {
        "series": Dataset(
            "series",
            f"{len(SERIES)} FRED serisi (günlük artımlı, revizyonlar için 120 gün geriye)",
            "daily",
            lookback_days=120,
            backfill_start=date(1950, 1, 1),
        ),
    }

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        for series_id in SERIES:
            key = f"series={series_id}/window={ctx.start.isoformat()}_{ctx.end.isoformat()}"
            try:
                resp = self.http.get(
                    "https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series_id}
                )
                df = parse_fredgraph_csv(resp.content, series_id)
                df = df[(df["date"] >= ctx.start) & (df["date"] <= ctx.end)]
                yield Batch(df.reset_index(drop=True), key)
            except Exception as exc:
                yield Batch(None, key, error=f"{type(exc).__name__}: {exc}")
