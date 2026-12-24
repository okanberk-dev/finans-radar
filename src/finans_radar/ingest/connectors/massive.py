"""Massive (eski adıyla Polygon.io): ABD hisse gün sonu fiyatları, bölünmeler, temettüler.

Ücretsiz plan: dakikada 5 istek, 2 yıl geçmiş, yalnızca gün sonu. O günün verisi
ancak ABD saatiyle gece yarısından sonra açılır. Anahtar Authorization başlığında
gönderilir (URL'de görünmez, log'lara sızmaz).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date, timedelta

import pandas as pd

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext, business_days
from finans_radar.ingest.registry import register

API = "https://api.massive.com"
# Bir uçta en çok bu kadar sayfa (1000 satırlık); bir ayın temettüleri ya da iki yılın bölünmeleri
# bunun çok altındadır, sınır yalnızca beklenmeyen döngüyü keser
MAX_PAGES = 120

log = logging.getLogger(__name__)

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


TICKER_SCHEMA = {
    "ticker": "string",
    "type": "string",
    "name": "string",
    "cik": "string",
    "exchange": "string",
}
# Türün anlamı: CS adi hisse, ADRC yabancı hisse sertifikası (ADR), FUND kapalı uçlu fon, ETF...
# (massive.com "Ticker Types"). Liste ~12 bin satırdır; yarım gelen liste eskisinin yerine geçmesin.
MIN_TICKERS = 5000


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
        # Günlük: bölünme fiyatı aynı gün düşürür ve hisse başı temel verileri değiştirir; haftalık
        # çekimde bir 8:1 bölünme (20.11.2026) gibi bir olay bir haftaya kadar eksik kalabiliyordu.
        # Son 30 günün bölünmeleri tek sayfadır (ADR-041).
        "us_splits": Dataset(
            "us_splits",
            "Hisse bölünmeleri",
            "daily",
            lookback_days=30,
            backfill_start=date.today() - timedelta(days=725),
            requires=("massive_api_key",),
        ),
        "us_dividends": Dataset(
            "us_dividends",
            "Nakit temettüler (aylık dosyalar; tamamlanmış eski aylar yeniden indirilmez)",
            "weekly",
            lookback_days=14,
            backfill_start=date.today() - timedelta(days=725),
            requires=("massive_api_key",),
        ),
        "us_tickers": Dataset(
            "us_tickers",
            "İşlem gören ABD hisselerinin türü: adi hisse, ADR, fon (~12 sayfa, ~3 dakika)",
            "weekly",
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

    def _paginate(
        self,
        path: str,
        params: dict | None,
        date_field: str | None = None,
        max_pages: int = MAX_PAGES,
    ) -> Iterator[dict]:
        """`next_url` ile sayfalar; sonsuz döngüye karşı üç koruma (2026-12-21).

        21 Aralık'ta iki yıllık bölünme geri doldurması saatlerce aynı uca istek attı (dakikada 5
        istek sınırında ~12 sn arayla, binlerce sayfa): iki yılın bölünmeleri birkaç sayfadır.
        Kök neden imlecin kaybolmasıydı (aşağıda `params = None`, ADR-043); korumalar kalır.
        Bu yüzden (1) daha önce görülen `next_url` tekrar gelirse, (2) `date_field` verildiyse
        sayfadaki hiçbir satır istenen tarih aralığında değilse (süzgeç uygulanmıyor demektir),
        (3) `max_pages` aşılırsa sayfalama durur ve uyarı yazılır.
        """
        lo = (params or {}).get(f"{date_field}.gte") if date_field else None
        hi = (params or {}).get(f"{date_field}.lte") if date_field else None
        url: str | None = f"{API}{path}"
        seen: set[str] = set()
        pages = 0
        while url:
            resp = self.http.get(url, params=params, headers=self._headers())
            payload = resp.json()
            rows = payload.get("results") or []
            pages += 1
            if date_field and rows and (lo or hi):
                inside = [
                    r
                    for r in rows
                    if (v := str(r.get(date_field) or ""))
                    and (not lo or v >= lo)
                    and (not hi or v <= hi)
                ]
                if not inside:
                    log.warning(
                        "massive %s: sayfada aralıkta satır yok, durdu (%d. sayfa)", path, pages
                    )
                    return
                rows = inside
            yield from rows
            nxt = payload.get("next_url")
            if not nxt:
                return
            if nxt in seen:
                log.warning(
                    "massive %s: aynı next_url tekrar geldi, durdu (%d. sayfa)", path, pages
                )
                return
            if pages >= max_pages:
                log.warning("massive %s: %d sayfa sınırı, durdu", path, max_pages)
                return
            seen.add(nxt)
            url = nxt
            # next_url imleci kendi sorgusundadır. None olmalı: httpx boş sözlükte URL'deki sorguyu
            # siler, imleç kaybolur ve ikinci sayfa süzgeçsiz listenin başı olur (21.12.2026'ya
            # kadar her liste bu yüzden ilk 1000 satırda kesiliyordu, ADR-043)
            params = None

    def _fetch_us_tickers(self, ctx: FetchContext) -> Iterator[Batch]:
        """Türler (ADR-047): bir ADR birden çok hisseyi temsil edebilir, F/K'sı ayrı ele alınır."""
        key = f"snapshot={date.today().isoformat()}"
        if ctx.should_skip(key):
            return
        rows = list(
            self._paginate(
                "/v3/reference/tickers", {"market": "stocks", "active": "true", "limit": 1000}
            )
        )
        if len(rows) < MIN_TICKERS:
            raise ValueError(f"hisse listesi eksik geldi: {len(rows)} satır")
        df = pd.DataFrame(rows).rename(columns={"primary_exchange": "exchange"})
        yield Batch(conform(df, TICKER_SCHEMA), key)

    def _fetch_us_splits(self, ctx: FetchContext) -> Iterator[Batch]:
        rows = list(
            self._paginate(
                "/v3/reference/splits",
                {
                    "execution_date.gte": ctx.start.isoformat(),
                    "execution_date.lte": ctx.end.isoformat(),
                    "limit": 1000,
                },
                date_field="execution_date",
            )
        )
        yield Batch(
            conform(pd.DataFrame(rows), SPLIT_SCHEMA),
            f"window={ctx.start.isoformat()}_{ctx.end.isoformat()}",
        )

    def _fetch_us_dividends(self, ctx: FetchContext) -> Iterator[Batch]:
        """Temettüler takvim ayı ayı (yeniden eskiye).

        Uç bütün ABD'yi sayfalar ve ücretsiz plan dakikada 5 istek verir: iki yıllık aylık geri
        doldurma her ay ~3 saat sürüp kuyruğu tıkıyordu. Artık tamamlanmış ve
        daha önce indirilmiş aylar (ya da onları kapsayan eski `window=` dosyaları) atlanır; son
        iki ay her çalıştırmada yeniden çekilir (düzeltmeler için). Temettüler pipeline'da
        (ticker, ex_dividend_date, tutar, tür) ile tekilleşir.
        """
        today = date.today()
        keys = ctx.keys()
        for lo, hi, month_end in month_windows(ctx.start, ctx.end):
            done = hi == month_end and month_end < today - timedelta(days=RECENT_DAYS)
            key = f"month={lo:%Y-%m}" if hi == month_end else f"month={lo:%Y-%m}/to={hi}"
            if done and not ctx.force and covered(keys, lo, month_end):
                continue
            try:
                rows = list(
                    self._paginate(
                        "/v3/reference/dividends",
                        {
                            "ex_dividend_date.gte": lo.isoformat(),
                            "ex_dividend_date.lte": hi.isoformat(),
                            "limit": 1000,
                        },
                        date_field="ex_dividend_date",
                    )
                )
            except Exception as exc:
                yield Batch(None, key, error=f"{type(exc).__name__}: {str(exc)[:200]}")
                continue
            yield Batch(conform(pd.DataFrame(rows), DIVIDEND_SCHEMA), key)


# Bu kadar günden yeni biten aylar her çalıştırmada yeniden çekilir
RECENT_DAYS = 35


def month_windows(start: date, end: date) -> list[tuple[date, date, date]]:
    """[start, end] aralığına değen takvim ayları, yeniden eskiye: (ay başı, üst sınır, ay sonu).

    Ay her zaman başından alınır (start ayın ortasında olsa da) ki dosya ayın tamamını tutsun;
    üst sınır ay sonu ya da end.
    """
    out = []
    lo = date(end.year, end.month, 1)
    while lo >= date(start.year, start.month, 1):
        nxt = date(lo.year + (lo.month == 12), lo.month % 12 + 1, 1)
        month_end = nxt - timedelta(days=1)
        out.append((lo, min(month_end, end), month_end))
        lo = date(lo.year - (lo.month == 1), (lo.month - 2) % 12 + 1, 1)
    return out


def covered(keys: set[str], lo: date, month_end: date) -> bool:
    """Ay daha önce tam indirildi mi: `month=YYYY-MM` ya da ayı kapsayan eski `window=A_B`."""
    if f"month={lo:%Y-%m}" in keys:
        return True
    for k in keys:
        if k.startswith("window="):
            try:
                a, b = (date.fromisoformat(x) for x in k.removeprefix("window=").split("_"))
            except ValueError:
                continue
            if a <= lo and b >= month_end:
                return True
    return False
