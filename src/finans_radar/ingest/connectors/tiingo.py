"""Tiingo: ABD hisselerinin uzun geçmişli günlük fiyatları (ücretsiz hesap, kişisel kullanım).

Ücretsiz plan sınırları: saatte 50, günde 1000 istek, ayda 500 farklı sembol.
Günlük güncelleme Massive'den gelir (tek istekte tüm hisseler); Tiingo yalnızca
derin geçmiş içindir: her sembolün tüm geçmişi tek istekte, ayda bir kez indirilir.
Evren: Nasdaq-100 + S&P 500 (Wikipedia), aylık sembol sınırının altında kalacak şekilde.
Anahtar `Authorization: Token ...` başlığında gider, URL'de görünmez.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date

import pandas as pd

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext
from finans_radar.ingest.connectors.wikipedia import WATCH_CODE, fetch_us_universe
from finans_radar.ingest.registry import register

log = logging.getLogger(__name__)

BASE = "https://api.tiingo.com/tiingo/daily"
MAX_SYMBOLS_PER_MONTH = 480  # 500 sınırının altında pay
HISTORY_START = "1962-01-01"

PRICE_SCHEMA = {
    "symbol": "string",
    "date": "date",
    "open": "double",
    "high": "double",
    "low": "double",
    "close": "double",
    "volume": "double",
    "adj_open": "double",
    "adj_high": "double",
    "adj_low": "double",
    "adj_close": "double",
    "adj_volume": "double",
    "div_cash": "double",
    "split_factor": "double",
}


def tiingo_symbol(symbol: str) -> str:
    """Wikipedia 'BRK.B' -> Tiingo 'BRK-B'."""
    return symbol.strip().upper().replace(".", "-")


def parse_prices(payload: list[dict], symbol: str) -> pd.DataFrame:
    df = pd.DataFrame(payload)
    if df.empty:
        return conform(pd.DataFrame(columns=list(PRICE_SCHEMA)), PRICE_SCHEMA)
    df = df.rename(
        columns={
            "adjOpen": "adj_open",
            "adjHigh": "adj_high",
            "adjLow": "adj_low",
            "adjClose": "adj_close",
            "adjVolume": "adj_volume",
            "divCash": "div_cash",
            "splitFactor": "split_factor",
        }
    )
    df["date"] = pd.to_datetime(df["date"].str[:10])
    df["symbol"] = symbol
    return conform(df, PRICE_SCHEMA)


def pick_universe(universe: pd.DataFrame, limit: int = MAX_SYMBOLS_PER_MONTH) -> list[str]:
    """Önce izleme listesi, sonra Nasdaq-100 ve S&P 500; tekrarsız, sınır kadar."""
    order = {WATCH_CODE: -1, "NDX100": 0, "SP500": 1}
    u = universe.assign(_o=universe["index_code"].map(order).fillna(9)).sort_values(
        ["_o", "symbol"]
    )
    seen: list[str] = []
    for s in u["symbol"].dropna():
        t = tiingo_symbol(s)
        if t not in seen:
            seen.append(t)
        if len(seen) >= limit:
            break
    return seen


@register
class Tiingo(Connector):
    name = "tiingo"
    description = "Tiingo: ABD hisseleri için 1962'ye kadar günlük fiyat (Nasdaq-100 + S&P 500)"
    datasets = {
        "us_history": Dataset(
            "us_history",
            "Sembol başına tüm geçmiş günlük fiyat (ayda bir yenilenir)",
            "monthly",
            requires=("tiingo_api_key",),
        )
    }

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        key = self.settings.tiingo_api_key.get_secret_value()  # type: ignore[union-attr]
        headers = {"Authorization": f"Token {key}", "Content-Type": "application/json"}
        month = date.today().strftime("%Y-%m")
        done = 0
        for symbol in pick_universe(fetch_us_universe(self.http, self.settings.watchlist_us)):
            batch_key = f"symbol={symbol}/month={month}"
            if ctx.should_skip(batch_key):
                continue
            if done >= self.settings.tiingo_max_symbols:
                log.info("Tiingo: çalıştırma sınırına ulaşıldı (%d)", done)
                break
            done += 1
            try:
                resp = self.http.get(
                    f"{BASE}/{symbol}/prices",
                    params={"startDate": HISTORY_START},
                    headers=headers,
                    allow_404=True,
                )
                if resp is None:
                    continue  # Tiingo'da olmayan sembol
                yield Batch(parse_prices(resp.json(), symbol), batch_key)
            except Exception as exc:
                yield Batch(None, batch_key, error=f"{type(exc).__name__}: {exc}")
