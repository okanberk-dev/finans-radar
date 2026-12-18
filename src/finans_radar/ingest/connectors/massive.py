"""Massive (eski adıyla Polygon.io): ABD hisse gün sonu fiyatları, bölünmeler, temettüler.

Ücretsiz plan: dakikada 5 istek, 2 yıl geçmiş, yalnızca gün sonu. O günün verisi
ancak ABD saatiyle gece yarısından sonra açılır. Anahtar Authorization başlığında
gönderilir (URL'de görünmez, log'lara sızmaz).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta

import pandas as pd

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext, business_days
from finans_radar.ingest.registry import register

API = "https://api.massive.com"

DAILY_SCHEMA = {
    "date": "date",
    "ticker": "string",
    "open": "double",
    "high": "double",
    "low": "double",
    "close": "double",
    "volume": "double",
    "vwap": "double",
    "transactions": "double",
}

SPLIT_SCHEMA = {
    "ticker": "string",
    "execution_date": "date",
    "split_from": "double",
    "split_to": "double",
}

DIVIDEND_SCHEMA = {
    "ticker": "string",
    "ex_dividend_date": "date",
    "pay_date": "date",
    "cash_amount": "double",
    "currency": "string",
    "frequency": "long",
    "dividend_type": "string",
}


def parse_grouped(payload: dict, day: date) -> pd.DataFrame:
    results = payload.get("results") or []
    df = pd.DataFrame(results).rename(
        columns={
            "T": "ticker",
            "o": "open",
            "h": "high",
            "l": "low",
            "c": "close",
            "v": "volume",
            "vw": "vwap",
            "n": "transactions",
        }
    )
    df["date"] = day
    return conform(df, DAILY_SCHEMA)


@register
class Massive(Connector):
    name = "massive"
    description = "Massive (Polygon) ABD hisse fiyatları, bölünmeler ve temettüler"
    datasets = {
        "us_daily": Dataset(
            "us_daily",
            "Tüm ABD hisselerinin günlük OHLCV'si (grouped daily, düzeltilmemiş)",
            "daily",
            lookback_days=7,
            backfill_start=date.today() - timedelta(days=725),
            requires=("massive_api_key",),
        ),
        "us_splits": Dataset(
            "us_splits",
            "Hisse bölünmeleri",
            "weekly",
            lookback_days=60,
            backfill_start=date.today() - timedelta(days=725),
            requires=("massive_api_key",),
        ),
        "us_dividends": Dataset(
            "us_dividends",
            "Nakit temettüler",
            "weekly",
            lookback_days=60,
            backfill_start=date.today() - timedelta(days=725),
            requires=("massive_api_key",),
        ),
    }

    def _headers(self) -> dict[str, str]:
        key = (
            self.settings.massive_api_key.get_secret_value()
            if self.settings.massive_api_key
            else ""
        )
        return {"Authorization": f"Bearer {key}"}

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        return getattr(self, f"_fetch_{dataset}")(ctx)

    def _fetch_us_daily(self, ctx: FetchContext) -> Iterator[Batch]:
        # Ücretsiz planda içinde bulunulan gün yok: en geç dün
        end = min(ctx.end, date.today() - timedelta(days=1))
        for day in sorted(business_days(ctx.start, end), reverse=True):
            key = f"date={day.isoformat()}"
            if ctx.should_skip(key):
                continue
            try:
                resp = self.http.get(
                    f"{API}/v2/aggs/grouped/locale/us/market/stocks/{day.isoformat()}",
                    params={"adjusted": "false", "include_otc": "false"},
                    headers=self._headers(),
                )
                df = parse_grouped(resp.json(), day)
                if not df.empty:  # tatil günlerinde sonuç boş gelir
                    yield Batch(df, key)
            except Exception as exc:
                yield Batch(None, key, error=f"{type(exc).__name__}: {str(exc)[:200]}")

    def _paginate(self, path: str, params: dict) -> Iterator[dict]:
        url: str | None = f"{API}{path}"
        while url:
            resp = self.http.get(url, params=params, headers=self._headers())
            payload = resp.json()
            yield from payload.get("results") or []
            url = payload.get("next_url")
            params = {}  # next_url sorgu parametrelerini zaten içerir

    def _fetch_us_splits(self, ctx: FetchContext) -> Iterator[Batch]:
        rows = list(
            self._paginate(
                "/v3/reference/splits",
                {
                    "execution_date.gte": ctx.start.isoformat(),
                    "execution_date.lte": ctx.end.isoformat(),
                    "limit": 1000,
                },
            )
        )
        yield Batch(
            conform(pd.DataFrame(rows), SPLIT_SCHEMA),
            f"window={ctx.start.isoformat()}_{ctx.end.isoformat()}",
        )

    def _fetch_us_dividends(self, ctx: FetchContext) -> Iterator[Batch]:
        rows = list(
            self._paginate(
                "/v3/reference/dividends",
                {
                    "ex_dividend_date.gte": ctx.start.isoformat(),
                    "ex_dividend_date.lte": ctx.end.isoformat(),
                    "limit": 1000,
                },
            )
        )
        yield Batch(
            conform(pd.DataFrame(rows), DIVIDEND_SCHEMA),
            f"window={ctx.start.isoformat()}_{ctx.end.isoformat()}",
        )
