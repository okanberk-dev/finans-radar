"""Tiingo: ABD hisselerinin uzun geçmişli günlük fiyatları (ücretsiz hesap, kişisel kullanım).

Ücretsiz plan sınırları: saatte 50, günde 1000 istek, ayda 500 farklı sembol. Aynı anahtar sitenin
anlık fiyat görevinde de kullanılır (ADR-041), bu yüzden:
- ayda en fazla TIINGO_MONTHLY_SYMBOLS (400) farklı sembol; kalan pay siteye,
- saatte en fazla 40 istek (istekler arası 90 sn),
- New York seansında (hafta içi 13:00-21:30 UTC) istek atılmaz, çalıştırma orada biter.
Günlük güncelleme Massive'den gelir (tek istekte tüm hisseler); Tiingo yalnızca derin geçmiş
içindir: izleme listesi her ay yenilenir, endeks hisselerinin geçmişi bir kez indirilir (sonrasını
Massive tamamlar), bütçe kalırsa en eski indirilenler yenilenir.
Evren: izleme listesi + Nasdaq-100 + S&P 500 (Wikipedia).
Anahtar `Authorization: Token ...` başlığında gider, URL'de görünmez.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, date, datetime, time

import pandas as pd

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext
from finans_radar.ingest.connectors.wikipedia import WATCH_CODE, fetch_us_universe
from finans_radar.ingest.registry import register

log = logging.getLogger(__name__)

BASE = "https://api.tiingo.com/tiingo/daily"
MAX_SYMBOLS_PER_MONTH = 480  # 500 sınırının altında pay
# New York seansı ve öncesi (yaz 13:30-20:00, kış 14:30-21:00 UTC): kota anlık fiyat görevinin
SESSION_RESERVED_UTC = (time(13, 0), time(21, 30))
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


def us_session_reserved(now: datetime) -> bool:
    """Hafta içi New York seansı penceresi: Tiingo kotası sitenin anlık fiyat görevine bırakılır.

    Yaz ve kış saatinin ikisini de kapsayan geniş pencere; tatil günleri de dahil (basit ve
    güvenli taraf: geçmiş işi zaten gece çalışır).
    """
    now = now.astimezone(UTC)
    start, end = SESSION_RESERVED_UTC
    return now.weekday() < 5 and start <= now.time() < end


def _fetched_months(keys: set[str]) -> dict[str, str]:
    """`symbol=X/month=YYYY-MM` anahtarlarından sembol -> en son indirildiği ay."""
    out: dict[str, str] = {}
    for key in keys:
        parts = dict(p.split("=", 1) for p in key.split("/") if "=" in p)
        sym, month = parts.get("symbol"), parts.get("month")
        if sym and month and month > out.get(sym, ""):
            out[sym] = month
    return out


def plan_symbols(
    universe: pd.DataFrame, keys: set[str], month: str, budget: int, force: bool = False
) -> list[str]:
    """Bu ay indirilecek semboller, öncelik sırasıyla; aylık farklı sembol bütçesini aşmaz.

    1. izleme listesi (WATCH: portföy ve takip edilen hisseler) her ay yenilenir,
    2. endeks sembollerinden hiç indirilmemiş olanlar (derin geçmiş bir kez yeter),
    3. bütçe kalırsa en uzun süredir yenilenmeyen endeks sembolleri.
    Bu ay zaten indirilen semboller bütçeye sayılır ve (force değilse) yeniden indirilmez.
    """
    fetched = _fetched_months(keys)
    this_month = {s for s, m in fetched.items() if m == month}
    room = max(0, budget - len(this_month))
    ordered = pick_universe(universe, limit=len(universe) + 1)
    watch = {
        tiingo_symbol(s)
        for s in universe.loc[universe["index_code"] == WATCH_CODE, "symbol"].dropna()
    }
    first = [s for s in ordered if s in watch]
    new = [s for s in ordered if s not in watch and s not in fetched]
    stale = sorted(
        (s for s in ordered if s not in watch and s in fetched and fetched[s] != month),
        key=lambda s: fetched[s],
    )
    plan: list[str] = []
    added = 0  # bu ay ilk kez istenecek semboller
    for s in dict.fromkeys(first + new + stale):
        if s in this_month:
            if force:
                plan.append(s)  # bütçeye zaten sayıldı
        elif added < room:
            plan.append(s)
            added += 1
    return plan


@register
class Tiingo(Connector):
    name = "tiingo"
    description = "Tiingo: ABD hisseleri için 1962'ye kadar günlük fiyat (Nasdaq-100 + S&P 500)"
    datasets = {
        "us_history": Dataset(
            "us_history",
            "Sembol başına tüm geçmiş günlük fiyat (izleme listesi ayda bir yenilenir)",
            "monthly",
            requires=("tiingo_api_key",),
        )
    }

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        key = self.settings.tiingo_api_key.get_secret_value()  # type: ignore[union-attr]
        headers = {"Authorization": f"Token {key}", "Content-Type": "application/json"}
        month = date.today().strftime("%Y-%m")
        budget = min(self.settings.tiingo_monthly_symbols, MAX_SYMBOLS_PER_MONTH)
        universe = fetch_us_universe(self.http, self.settings.watchlist_us)
        plan = plan_symbols(universe, ctx.keys(), month, budget, force=ctx.force)
        log.info("Tiingo: bu çalıştırmada %d sembol aday (aylık bütçe %d)", len(plan), budget)
        done = 0
        for symbol in plan:
            if done >= self.settings.tiingo_max_symbols:
                log.info("Tiingo: çalıştırma sınırına ulaşıldı (%d)", done)
                break
            if us_session_reserved(datetime.now(UTC)):
                log.warning("Tiingo: New York seansı, kota anlık fiyat görevine kaldı; durdu")
                break
            done += 1
            batch_key = f"symbol={symbol}/month={month}"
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
