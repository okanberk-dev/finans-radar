"""Endeks bileşen listeleri (Wikipedia, CC BY-SA): S&P 500, Nasdaq-100, DAX, MDAX, SDAX.

S&P 500'e giren ve çıkan şirketlerin tablosu 2026-08'de ayrı sayfaya taşındı
("Historical components of the S&P 500"); 2011'den sonrası yılda 15-30 değişiklikle
eksiksize yakın, öncesi seyrek (ADR-040).
"""

from __future__ import annotations

import io
import logging
import re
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
    # S&P 500 tablosunda var: tarih aralıklı üyelikte sembolü değişmiş üyeler için (ADR-040)
    "date_added": "date",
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


SP500_CHANGES_PAGE = "https://en.wikipedia.org/wiki/Historical_components_of_the_S%26P_500"

CHANGES_SCHEMA = {
    "effective_date": "date",
    "added_symbol": "string",
    "added_name": "string",
    "removed_symbol": "string",
    "removed_name": "string",
    "reason": "string",
}

_SYMBOL_IN_CELL = re.compile(r"[A-Z][A-Z0-9.\-]*")


def _clean_symbol(value: object) -> str | None:
    """'ITT |' -> 'ITT'; boş hücre -> None."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    match = _SYMBOL_IN_CELL.search(str(value).strip().upper())
    return match.group(0) if match else None


def parse_sp500_changes(html: str) -> pd.DataFrame:
    """S&P 500 değişiklik tablosu (id="changes"): yürürlük tarihi, giren ve çıkan şirket."""
    table = pd.read_html(io.StringIO(html), attrs={"id": "changes"})[0]
    if table.shape[1] < 6:
        raise ValueError(f"Değişiklik tablosu beklenen yapıda değil: {list(table.columns)}")
    table = table.iloc[:, :6]
    table.columns = list(CHANGES_SCHEMA)
    for col in ("added_symbol", "removed_symbol"):
        table[col] = table[col].map(_clean_symbol)
    table["effective_date"] = pd.to_datetime(
        table["effective_date"], format="%B %d, %Y", errors="coerce"
    )
    df = conform(table, CHANGES_SCHEMA)
    bad = df["effective_date"].isna()
    if bad.any():
        log.warning("S&P 500 değişikliklerinde tarihi okunamayan %d satır atlandı", int(bad.sum()))
        df = df[~bad].reset_index(drop=True)
    return df


WATCH_CODE = "WATCH"
_TICKER = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def parse_watchlist(text: str | None) -> list[str]:
    """'abcd, WXYZ QRST' -> ['ABCD', 'WXYZ', 'QRST']; geçersiz ve tekrarlananlar atlanır."""
    out: list[str] = []
    for part in re.split(r"[\s,;]+", (text or "").upper()):
        if _TICKER.match(part) and part not in out:
            out.append(part)
    return out


def with_watchlist(universe: pd.DataFrame, watchlist: str | None) -> pd.DataFrame:
    """Endekslerde olmayan izleme listesi sembollerini 'WATCH' koduyla evrene ekler.

    Liste (kişisel portföy) repoda değil, çalıştırıcının ortam değişkenindedir (WATCHLIST_US).
    """
    have = set(universe["symbol"].dropna())
    extra = [t for t in parse_watchlist(watchlist) if t not in have]
    if not extra:
        return universe
    rows = pd.DataFrame({"index_code": WATCH_CODE, "symbol": extra})
    return conform(pd.concat([universe, rows], ignore_index=True), SCHEMA)


def fetch_us_universe(http: HttpClient, watchlist: str | None = None) -> pd.DataFrame:
    frames = []
    for code, url in PAGES.items():
        try:
            frames.append(parse_constituents(http.get(url).text, code))
        except Exception:
            log.exception("%s bileşenleri alınamadı", code)
    if not frames:
        raise RuntimeError("Hiçbir ABD endeks listesi alınamadı")
    return with_watchlist(pd.concat(frames, ignore_index=True), watchlist)


DE_PAGES = {
    "DAX": "https://en.wikipedia.org/wiki/DAX",
    "MDAX": "https://en.wikipedia.org/wiki/MDAX",
    "SDAX": "https://en.wikipedia.org/wiki/SDAX",
}

DE_SCHEMA = {
    "index_code": "string",
    "name": "string",
    "ticker": "string",
    "symbol": "string",
    "sector": "string",
    "location": "string",
}

DAX_ANNUAL_SCHEMA = {"year": "long", "close": "double"}


def _number(text: object) -> float | None:
    cleaned = str(text).replace(",", "").replace("\u2212", "-").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_de_constituents(html: str, index_code: str) -> pd.DataFrame:
    """Bileşen tablosu: şirket adı kolonu olan, en az 25 satırlı ilk tablo."""
    for t in pd.read_html(io.StringIO(html)):
        cols = [snake(c) for c in t.columns.map(str)]
        if len(t) < 25 or any(c.startswith("vte") for c in cols):
            continue
        if not {"company", "name"} & set(cols):
            continue
        t.columns = cols
        df = t.rename(
            columns={
                "company": "name",
                "prime_standard_sector": "sector",
                "industry": "sector",
            }
        )
        if "ticker" not in df.columns and "symbol" in df.columns:
            df["ticker"] = df["symbol"]
        if "ticker" in df.columns:
            df["symbol"] = df["ticker"].astype(str).str.split(".").str[0]
        df["index_code"] = index_code
        return conform(df, DE_SCHEMA)
    raise ValueError(f"{index_code} bileşen tablosu bulunamadı")


def parse_dax_annual(html: str) -> pd.DataFrame:
    """DAX sayfasındaki yıllık kapanışlar (1950'den beri)."""
    for t in pd.read_html(io.StringIO(html)):
        cols = [snake(c) for c in t.columns.map(str)]
        if "year" in cols and "closing_level" in cols:
            t.columns = cols
            df = pd.DataFrame(
                {
                    "year": pd.to_numeric(t["year"], errors="coerce"),
                    "close": t["closing_level"].map(_number),
                }
            ).dropna()
            return conform(df, DAX_ANNUAL_SCHEMA)
    raise ValueError("DAX yıllık kapanış tablosu bulunamadı")


@register
class Wikipedia(Connector):
    name = "wikipedia"
    description = "Endeks bileşenleri: S&P 500, Nasdaq-100, DAX, MDAX, SDAX"
    datasets = {
        "us_universe": Dataset("us_universe", "S&P 500 ve Nasdaq-100 bileşenleri", "weekly"),
        "sp500_changes": Dataset(
            "sp500_changes", "S&P 500'e giren ve çıkan şirketler (yürürlük tarihli)", "weekly"
        ),
        "de_universe": Dataset("de_universe", "DAX, MDAX ve SDAX bileşenleri", "weekly"),
        "dax_annual": Dataset("dax_annual", "DAX yıllık kapanışları (1950'den beri)", "monthly"),
    }

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        key = f"snapshot={date.today().isoformat()}"
        if dataset == "us_universe":
            yield Batch(fetch_us_universe(self.http, self.settings.watchlist_us), key)
        elif dataset == "sp500_changes":
            yield Batch(parse_sp500_changes(self.http.get(SP500_CHANGES_PAGE).text), key)
        elif dataset == "de_universe":
            frames = []
            for code, url in DE_PAGES.items():
                try:
                    frames.append(parse_de_constituents(self.http.get(url).text, code))
                except Exception:
                    log.exception("%s bileşenleri alınamadı", code)
            if not frames:
                raise RuntimeError("Hiçbir Alman endeks listesi alınamadı")
            yield Batch(pd.concat(frames, ignore_index=True), key)
        elif dataset == "dax_annual":
            yield Batch(parse_dax_annual(self.http.get(DE_PAGES["DAX"]).text), key)
