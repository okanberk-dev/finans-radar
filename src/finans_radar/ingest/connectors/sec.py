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
from finans_radar.core.http import ascii_header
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
    # 20-F veren yabancı şirketler (ör. 20-F veren bir teknoloji şirketi) IFRS ile raporlar; us-gaap alanları boş kalır (ADR-041)
    "ifrs-full": (
        "Revenue",
        "RevenueFromContractsWithCustomers",
        "GrossProfit",
        "ProfitLossFromOperatingActivities",
        "ProfitLoss",
        "ProfitLossAttributableToOwnersOfParent",
        "BasicEarningsLossPerShare",
        "DilutedEarningsLossPerShare",
        "Assets",
        "CurrentAssets",
        "Liabilities",
        "CurrentLiabilities",
        "Equity",
        "EquityAttributableToOwnersOfParent",
        "CashAndCashEquivalents",
        "NoncurrentPortionOfNoncurrentBorrowings",
        "LongtermBorrowings",
        "CashFlowsFromUsedInOperatingActivities",
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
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


FILING_FORMS = {
    "8-K",
    "8-K/A",
    "10-K",
    "10-K/A",
    "10-Q",
    "20-F",
    "6-K",
    "DEF 14A",
    "S-1",
    "SC 13D",
    "SC 13G",
}
FILING_SCHEMA = {
    "cik": "string",
    "ticker": "string",
    "accession": "string",
    "form": "string",
    "filing_date": "date",
    "report_date": "date",
    "accepted_ts": "timestamp",
    "items": "string",
    "description": "string",
    "url": "string",
}


# 8-K madde 2.02 (bilanço açıklaması) Ağustos 2004'te başladı; strateji testi 2005'ten (ADR-042)
FILINGS_SINCE = "2004-08-01"
SUBMISSIONS_PAGE_URL = "https://data.sec.gov/submissions/{name}"


def parse_filings(
    submissions: dict, ticker: str | None, since: str = FILINGS_SINCE, cik: str | None = None
) -> pd.DataFrame:
    """submissions.filings.recent: önemli formlar (8-K, 10-K, 10-Q, ...) ve EDGAR bağlantısı.

    Eski başvuru sayfaları (`filings.files`, ör. CIK...-submissions-001.json) aynı sütunları
    `recent` sarmalayıcısı olmadan taşır; `cik` verilerek aynı fonksiyonla okunur.
    """
    if cik is None:
        cik = str(submissions.get("cik", "")).zfill(10)
        recent = submissions.get("filings", {}).get("recent", {})
    else:
        recent = submissions
    df = pd.DataFrame(recent)
    if df.empty:
        return conform(pd.DataFrame(columns=list(FILING_SCHEMA)), FILING_SCHEMA)
    df = df[df["form"].isin(FILING_FORMS) & (df["filingDate"] >= since)]
    acc_nodash = df["accessionNumber"].str.replace("-", "", regex=False)
    out = pd.DataFrame(
        {
            "cik": cik,
            "ticker": ticker,
            "accession": df["accessionNumber"],
            "form": df["form"],
            "filing_date": pd.to_datetime(df["filingDate"], errors="coerce"),
            "report_date": pd.to_datetime(df.get("reportDate"), errors="coerce"),
            "accepted_ts": pd.to_datetime(df.get("acceptanceDateTime"), errors="coerce", utc=True),
            "items": df.get("items"),
            "description": df.get("primaryDocDescription"),
            "url": "https://www.sec.gov/Archives/edgar/data/"
            + str(int(cik or 0))
            + "/"
            + acc_nodash
            + "/"
            + df["primaryDocument"].fillna(""),
        }
    )
    return conform(out, FILING_SCHEMA)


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
        "filings": Dataset(
            "filings",
            "Önemli SEC başvuruları (8-K gelişme bildirimleri, 10-K, 10-Q): tarih, kalemler, bağlantı",
            "daily",
            requires=("sec_user_agent",),
        ),
    }

    def _headers(self) -> dict[str, str]:
        # Ad ya da e-postada Türkçe harf olabilir; başlık ASCII'ye çevrilir (ADR-041)
        return {"User-Agent": ascii_header(self.settings.sec_user_agent)}

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        tickers = parse_tickers(self.http.get(TICKERS_URL, headers=self._headers()).json())
        if dataset == "tickers":
            yield Batch(tickers, f"snapshot={date.today().isoformat()}")
            return

        universe = fetch_us_universe(self.http, self.settings.watchlist_us)
        wanted = set(universe["symbol"].str.replace(".", "-", regex=False))
        targets = tickers[tickers["ticker"].isin(wanted)].drop_duplicates("cik")
        log.info("SEC: %d şirket", len(targets))
        for row in targets.itertuples():
            try:
                subs = self.http.get(
                    SUBMISSIONS_URL.format(cik=row.cik), headers=self._headers()
                ).json()
                if dataset == "filings":
                    filings = parse_filings(subs, row.ticker)
                    latest = filings["accession"].max() if len(filings) else "none"
                    key = f"cik={row.cik}/latest={latest}"
                    if not ctx.should_skip(key):
                        yield Batch(filings, key)
                    yield from self._filing_history(subs, row.cik, row.ticker, ctx)
                    continue
                accn = latest_periodic_filing(subs) or "none"
                key = f"cik={row.cik}/accn={accn}"
                if ctx.should_skip(key):
                    continue
                facts = self.http.get(FACTS_URL.format(cik=row.cik), headers=self._headers()).json()
                yield Batch(parse_companyfacts(facts, row.ticker), key)
            except Exception as exc:
                yield Batch(None, f"cik={row.cik}", error=f"{type(exc).__name__}: {exc}")

    def _filing_history(
        self, subs: dict, cik: str, ticker: str | None, ctx: FetchContext
    ) -> Iterator[Batch]:
        """`recent` dışında kalan eski başvuru sayfaları (bir kez; içerikleri değişmez).

        `recent` son 1.000 başvuruyu tutar; çok başvuru veren şirkette bu yalnızca birkaç yıldır.
        ABD bilanço sonrası kayma testi (ADR-042) 2005'ten beri 8-K madde 2.02 zamanlarını ister.
        `FILINGS_SINCE`'ten önce biten sayfalar indirilmez.
        """
        for page in subs.get("filings", {}).get("files") or []:
            name = page.get("name") or ""
            if not name or str(page.get("filingTo") or "9999") < FILINGS_SINCE:
                continue
            key = f"cik={cik}/history={name.removesuffix('.json')}"
            if ctx.should_skip(key):
                continue
            try:
                data = self.http.get(
                    SUBMISSIONS_PAGE_URL.format(name=name), headers=self._headers()
                ).json()
                yield Batch(parse_filings(data, ticker, cik=cik), key)
            except Exception as exc:
                yield Batch(None, key, error=f"{type(exc).__name__}: {exc}")
