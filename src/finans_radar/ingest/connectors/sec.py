"""SEC EDGAR: şirket listesi ve XBRL finansal verileri (data.sec.gov).

SEC, iletişim e-postası içeren açıklayıcı bir User-Agent ister (SEC_USER_AGENT)
ve saniyede en fazla 10 istek kabul eder.
Her şirket için son 10-K/10-Q numarası dosya anahtarına girer; yeni bildirim
yoksa companyfacts tekrar indirilmez.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date

import pandas as pd

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext
from finans_radar.ingest.connectors.wikipedia import fetch_us_universe
from finans_radar.ingest.registry import register

log = logging.getLogger(__name__)

TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

CONCEPTS: dict[str, tuple[str, ...]] = {
    "us-gaap": (
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "SalesRevenueNet",
        "CostOfRevenue",
        "GrossProfit",
        "OperatingIncomeLoss",
        "NetIncomeLoss",
        "EarningsPerShareBasic",
        "EarningsPerShareDiluted",
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        "Assets",
        "AssetsCurrent",
        "Liabilities",
        "LiabilitiesCurrent",
        "StockholdersEquity",
        "CashAndCashEquivalentsAtCarryingValue",
        "LongTermDebt",
        "LongTermDebtNoncurrent",
        "LongTermDebtCurrent",
        "ShortTermBorrowings",
        "NetCashProvidedByUsedInOperatingActivities",
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "DepreciationDepletionAndAmortization",
        "InterestExpense",
        "IncomeTaxExpenseBenefit",
        "ResearchAndDevelopmentExpense",
        "PaymentsOfDividends",
        "PaymentsForRepurchaseOfCommonStock",
        "CommonStockDividendsPerShareDeclared",
    ),
    "dei": ("EntityCommonStockSharesOutstanding",),
}

TICKER_SCHEMA = {"cik": "string", "name": "string", "ticker": "string", "exchange": "string"}

FACT_SCHEMA = {
    "cik": "string",
    "ticker": "string",
    "entity_name": "string",
    "taxonomy": "string",
    "concept": "string",
    "unit": "string",
    "start": "date",
    "end": "date",
    "value": "double",
    "accn": "string",
    "fy": "long",
    "fp": "string",
    "form": "string",
    "filed": "date",
    "frame": "string",
}


def parse_tickers(payload: dict) -> pd.DataFrame:
    df = pd.DataFrame(payload["data"], columns=payload["fields"])
    df["cik"] = df["cik"].astype(str).str.zfill(10)
    return conform(df, TICKER_SCHEMA)


def latest_periodic_filing(submissions: dict) -> str | None:
    recent = submissions.get("filings", {}).get("recent", {})
    for form, accn in zip(recent.get("form", []), recent.get("accessionNumber", []), strict=False):
        if form in {"10-K", "10-Q", "10-K/A", "10-Q/A", "20-F", "40-F"}:
            return accn
    return None


def parse_companyfacts(payload: dict, ticker: str | None) -> pd.DataFrame:
    rows = []
    cik = str(payload.get("cik", "")).zfill(10)
    entity = payload.get("entityName")
    facts = payload.get("facts", {})
    for taxonomy, concepts in CONCEPTS.items():
        for concept in concepts:
            node = facts.get(taxonomy, {}).get(concept)
            if not node:
                continue
            for unit, items in node.get("units", {}).items():
                for it in items:
                    rows.append(
                        {
                            "cik": cik,
                            "ticker": ticker,
                            "entity_name": entity,
                            "taxonomy": taxonomy,
                            "concept": concept,
                            "unit": unit,
                            "start": it.get("start"),
                            "end": it.get("end"),
                            "value": it.get("val"),
                            "accn": it.get("accn"),
                            "fy": it.get("fy"),
                            "fp": it.get("fp"),
                            "form": it.get("form"),
                            "filed": it.get("filed"),
                            "frame": it.get("frame"),
                        }
                    )
    return conform(pd.DataFrame(rows), FACT_SCHEMA)


@register
class SEC(Connector):
    name = "sec"
    description = "SEC EDGAR şirket listesi ve XBRL finansalları"
    datasets = {
        "tickers": Dataset(
            "tickers", "SEC şirket-ticker-borsa eşlemesi", "weekly", requires=("sec_user_agent",)
        ),
        "companyfacts": Dataset(
            "companyfacts",
            "S&P 500 + Nasdaq-100 şirketlerinin seçili XBRL kalemleri (filed tarihli)",
            "weekly",
            requires=("sec_user_agent",),
        ),
    }

    def _headers(self) -> dict[str, str]:
        return {"User-Agent": self.settings.sec_user_agent or ""}

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        tickers = parse_tickers(self.http.get(TICKERS_URL, headers=self._headers()).json())
        if dataset == "tickers":
            yield Batch(tickers, f"snapshot={date.today().isoformat()}")
            return

        universe = fetch_us_universe(self.http)
        wanted = set(universe["symbol"].str.replace(".", "-", regex=False))
        targets = tickers[tickers["ticker"].isin(wanted)].drop_duplicates("cik")
        log.info("SEC: %d şirket", len(targets))
        for row in targets.itertuples():
            try:
                subs = self.http.get(
                    SUBMISSIONS_URL.format(cik=row.cik), headers=self._headers()
                ).json()
                accn = latest_periodic_filing(subs) or "none"
                key = f"cik={row.cik}/accn={accn}"
                if ctx.should_skip(key):
                    continue
                facts = self.http.get(FACTS_URL.format(cik=row.cik), headers=self._headers()).json()
                yield Batch(parse_companyfacts(facts, row.ticker), key)
            except Exception as exc:
                yield Batch(None, f"cik={row.cik}", error=f"{type(exc).__name__}: {exc}")
