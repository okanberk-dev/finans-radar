"""FRED (St. Louis Fed): makro ve piyasa serileri.

İki yol (ADR-041):
- `FRED_API_KEY` tanımlıysa resmi API: `https://api.stlouisfed.org/fred/series/observations`
  (ücretsiz anahtar, https://fred.stlouisfed.org/docs/api/api_key.html; dakikada 120 istek).
  Pencere sunucuda süzülür (`observation_start` / `observation_end`), eksik değer ".".
- Anahtar yoksa eski anahtarsız grafik CSV'si: `https://fred.stlouisfed.org/graph/fredgraph.csv`.
  Bu adres Aralık 2026'dan beri Akamai bot korumasının arkasında: istekler ~8-10 sn bekletiliyor
  ve seriden bağımsız, aralıklı olarak 403 "Access Denied" dönüyor (SP500, DJIA, VIXCLS, CPIAUCSL
  ...). Bot koruması aşılmaz (tarayıcı taklidi, çerez, yeniden deneme yok): 403 alan seri o
  çalıştırmada hata olarak kaydedilir ve hata mesajı anahtarı tanımlamayı söyler.

Anahtar URL sorgusunda gider (API böyle istiyor); hata mesajlarında ve httpx log satırlarında
maskelenir (`core/redact.py`).
"""

from __future__ import annotations

import io
from collections.abc import Iterator
from datetime import date

import httpx
import pandas as pd

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext
from finans_radar.ingest.registry import register

API_URL = "https://api.stlouisfed.org/fred/series/observations"
CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
BLOCKED_HINT = (
    "fredgraph.csv Akamai bot korumasıyla reddedildi (403); resmi API için FRED_API_KEY "
    "tanımlayın (ücretsiz)"
)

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


def parse_observations(payload: dict, series_id: str) -> pd.DataFrame:
    """Resmi API yanıtı: {"observations": [{"date": "2026-12-18", "value": "6012.3"}, ...]}."""
    obs = payload.get("observations") or []
    df = pd.DataFrame(
        [{"date": o.get("date"), "value": o.get("value")} for o in obs], columns=["date", "value"]
    )
    df["value"] = df["value"].replace(".", None)
    df["series_id"] = series_id
    return conform(df, SCHEMA)


def is_bot_block(exc: BaseException) -> bool:
    """Akamai'nin 403 "Access Denied" yanıtı (fredgraph.csv)."""
    return (
        isinstance(exc, httpx.HTTPStatusError)
        and exc.response.status_code == 403
        and "fredgraph" in str(exc.request.url)
    )


@register
class FRED(Connector):
    name = "fred"
    description = "FRED makro ve piyasa serileri (FRED_API_KEY varsa resmi API, yoksa CSV)"
    datasets = {
        "series": Dataset(
            "series",
            f"{len(SERIES)} FRED serisi (günlük artımlı, revizyonlar için 120 gün geriye)",
            "daily",
            lookback_days=120,
            backfill_start=date(1950, 1, 1),
        ),
    }

    def _api(self, series_id: str, ctx: FetchContext) -> pd.DataFrame:
        key = self.settings.fred_api_key.get_secret_value()  # type: ignore[union-attr]
        resp = self.http.get(
            API_URL,
            params={
                "series_id": series_id,
                "api_key": key,
                "file_type": "json",
                "observation_start": ctx.start.isoformat(),
                "observation_end": ctx.end.isoformat(),
            },
        )
        return parse_observations(resp.json(), series_id)

    def _csv(self, series_id: str, ctx: FetchContext) -> pd.DataFrame:
        resp = self.http.get(CSV_URL, params={"id": series_id})
        df = parse_fredgraph_csv(resp.content, series_id)
        return df[(df["date"] >= ctx.start) & (df["date"] <= ctx.end)]

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        use_api = self.settings.has("fred_api_key")
        for series_id in SERIES:
            key = f"series={series_id}/window={ctx.start.isoformat()}_{ctx.end.isoformat()}"
            try:
                df = self._api(series_id, ctx) if use_api else self._csv(series_id, ctx)
                yield Batch(df.reset_index(drop=True), key)
            except Exception as exc:
                msg = BLOCKED_HINT if is_bot_block(exc) else f"{type(exc).__name__}: {exc}"
                yield Batch(None, key, error=msg)
