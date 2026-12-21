"""EODHD: BIST (Borsa İstanbul, borsa kodu IS) gün sonu fiyatları, bölünmeler ve temettüler.

Kişisel kullanım planı gerekir (EOD Historical Data). Toplu uç nokta bir borsanın tüm
hisselerini tek istekte verir: /api/eod-bulk-last-day/IS?date=YYYY-MM-DD
Anahtar URL'de gider (api_token); hata mesajlarında maskelenir.

İsteğe bağlıdır (ADR-041): BIST fiyatları ve düzeltmeleri Borsa İstanbul'un ücretsiz bülten
dosyalarından (`bist`) gelir ve pipeline EODHD tablolarını kullanmaz. Anahtar yoksa toplu
zamanlamada sessizce atlanır.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date

import pandas as pd

from finans_radar.core.frames import conform
from finans_radar.core.redact import safe_error
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext, business_days
from finans_radar.ingest.registry import register

API = "https://eodhd.com/api"
EXCHANGE = "IS"

DAILY_SCHEMA = {
    "date": "date",
    "symbol": "string",
    "exchange": "string",
    "open": "double",
    "high": "double",
    "low": "double",
    "close": "double",
    "adjusted_close": "double",
    "volume": "double",
}

SYMBOL_SCHEMA = {
    "symbol": "string",
    "name": "string",
    "country": "string",
    "exchange": "string",
    "currency": "string",
    "type": "string",
    "isin": "string",
}

SPLIT_SCHEMA = {"symbol": "string", "date": "date", "split": "string"}
DIVIDEND_SCHEMA = {"symbol": "string", "date": "date", "dividend": "double", "currency": "string"}


def parse_bulk(payload: list[dict], day: date) -> pd.DataFrame:
    df = pd.DataFrame(payload or []).rename(
        columns={"code": "symbol", "exchange_short_name": "exchange"}
    )
    if not df.empty and "date" not in df.columns:
        df["date"] = day
    return conform(df, DAILY_SCHEMA)


@register
class EODHD(Connector):
    name = "eodhd"
    description = "EODHD: BIST gün sonu fiyatları, bölünmeler, temettüler (ücretli kişisel plan)"
    datasets = {
        "bist_symbols": Dataset(
            "bist_symbols",
            "Borsa İstanbul sembol listesi",
            "weekly",
            requires=("eodhd_api_key",),
            optional=True,
        ),
        "bist_daily": Dataset(
            "bist_daily",
            "Tüm BIST hisselerinin günlük OHLCV'si (toplu uç nokta)",
            "daily",
            lookback_days=7,
            backfill_start=date(2016, 1, 1),
            requires=("eodhd_api_key",),
            optional=True,
        ),
        "bist_splits": Dataset(
            "bist_splits",
            "Bölünme ve bedelsiz sermaye artırımları",
            "daily",
            lookback_days=7,
            backfill_start=date(2016, 1, 1),
            requires=("eodhd_api_key",),
            optional=True,
        ),
        "bist_dividends": Dataset(
            "bist_dividends",
            "Nakit temettüler",
            "daily",
            lookback_days=7,
            backfill_start=date(2016, 1, 1),
            requires=("eodhd_api_key",),
            optional=True,
        ),
    }

    def _params(self, **extra: str) -> dict[str, str]:
        return {"api_token": self.settings.eodhd_api_key.get_secret_value(), "fmt": "json", **extra}

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        if dataset == "bist_symbols":
            payload = self.http.get(
                f"{API}/exchange-symbol-list/{EXCHANGE}", params=self._params()
            ).json()
            df = pd.DataFrame(payload).rename(columns=str.lower).rename(columns={"code": "symbol"})
            yield Batch(conform(df, SYMBOL_SCHEMA), f"snapshot={date.today().isoformat()}")
            return

        kind = {"bist_daily": None, "bist_splits": "splits", "bist_dividends": "dividends"}[dataset]
        for day in sorted(business_days(ctx.start, ctx.end), reverse=True):
            key = f"date={day.isoformat()}"
            if ctx.should_skip(key):
                continue
            params = self._params(date=day.isoformat())
            if kind:
                params["type"] = kind
            try:
                payload = self.http.get(f"{API}/eod-bulk-last-day/{EXCHANGE}", params=params).json()
                if kind is None:
                    df = parse_bulk(payload, day)
                else:
                    df = pd.DataFrame(payload or []).rename(columns={"code": "symbol"})
                    df = conform(df, SPLIT_SCHEMA if kind == "splits" else DIVIDEND_SCHEMA)
                if not df.empty:
                    yield Batch(df, key)
            except Exception as exc:
                yield Batch(None, key, error=safe_error(exc))
