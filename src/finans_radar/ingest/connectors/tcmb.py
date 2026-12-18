"""TCMB: günlük gösterge döviz kurları, enflasyon ve politika faizi (tcmb.gov.tr).

Kurlar: https://www.tcmb.gov.tr/kurlar/YYYYMM/DDMMYYYY.xml (hafta sonu ve tatilde dosya yok).
Enflasyon ve faiz: tcmb.gov.tr üzerindeki resmi HTML tabloları.
robots.txt yalnızca arama sonuçlarını kapatıyor.
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from datetime import date, datetime

import pandas as pd

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext, business_days
from finans_radar.ingest.registry import register

FX_SCHEMA = {
    "date": "date",
    "currency": "string",
    "unit": "double",
    "name": "string",
    "forex_buying": "double",
    "forex_selling": "double",
    "banknote_buying": "double",
    "banknote_selling": "double",
    "cross_rate_usd": "double",
}

INFLATION_SCHEMA = {
    "date": "date",
    "index_type": "string",
    "yoy_pct": "double",
    "mom_pct": "double",
}

TCMB = "https://www.tcmb.gov.tr/wps/wcm/connect"
INFLATION_URLS = {
    "tufe": f"{TCMB}/tr/tcmb+tr/main+menu/istatistikler/enflasyon+verileri",
    "ufe": f"{TCMB}/TR/TCMB+TR/Main+Menu/Istatistikler/Enflasyon+Verileri/Uretici+Fiyatlari",
}
_RATES = (
    f"{TCMB}/TR/TCMB+TR/Main+Menu/Temel+Faaliyetler/Para+Politikasi/Merkez+Bankasi+Faiz+Oranlari"
)
RATE_URLS = {
    "policy": f"{_RATES}/1+Hafta+Repo",
    "overnight": f"{_RATES}/faiz-oranlari",
    "late_liquidity": f"{_RATES}/Gec+Likidite+Penceresi+%28LON%29",
}

RATE_SCHEMA = {
    "date": "date",
    "rate_type": "string",
    "borrowing": "double",
    "lending": "double",
}


def _num(value: object) -> str | None:
    """'30,08' / '30.08' / '-' -> '30.08' / None."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip().replace(",", ".")
    return None if text in {"", "-", "nan"} else text


def _tables(html: str) -> list[pd.DataFrame]:
    # thousands=None: '30.08' gibi değerler binlik ayraç sanılmasın
    return pd.read_html(io.StringIO(html), thousands=None, keep_default_na=False)


def parse_tufe_html(html: str) -> pd.DataFrame:
    table = max(_tables(html), key=len).astype(str)
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(table.iloc[:, 0].str.strip(), format="%m-%Y", errors="coerce"),
            "yoy_pct": table.iloc[:, 1].map(_num),
            "mom_pct": table.iloc[:, 2].map(_num),
        }
    )
    df["index_type"] = "tufe"
    return conform(df[df["date"].notna()], INFLATION_SCHEMA)


def parse_ufe_html(html: str) -> pd.DataFrame:
    """Kolonlar: Ay-Yıl, yıllık ÜFE, yıllık Yİ-ÜFE, aylık ÜFE, aylık Yİ-ÜFE."""
    table = max(_tables(html), key=len).astype(str)
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(table.iloc[:, 0].str.strip(), format="%m-%Y", errors="coerce"),
            "yoy_pct": table.iloc[:, 2].map(_num),
            "mom_pct": table.iloc[:, 4].map(_num),
        }
    )
    df["index_type"] = "yi_ufe"
    return conform(df[df["date"].notna()], INFLATION_SCHEMA)


def _parse_tr_date(text: str) -> date | None:
    text = text.strip()
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def parse_rate_html(html: str, rate_type: str) -> pd.DataFrame:
    table = max(_tables(html), key=len).astype(str)
    rows = []
    for _, row in table.iterrows():
        day = _parse_tr_date(re.sub(r"\s+", "", row.iloc[0]))
        if day is None:
            continue  # başlık satırları
        rows.append({"date": day, "borrowing": _num(row.iloc[1]), "lending": _num(row.iloc[2])})
    df = pd.DataFrame(rows)
    df["rate_type"] = rate_type
    return conform(df, RATE_SCHEMA)


REDENOMINATION_DAY = date(2005, 1, 1)


def parse_fx_xml(raw: bytes) -> pd.DataFrame:
    root = ET.fromstring(raw)
    day = datetime.strptime(root.attrib["Tarih"], "%d.%m.%Y").date()
    rows = []
    for cur in root.findall("Currency"):

        def text(tag: str, cur: ET.Element = cur) -> str | None:
            el = cur.find(tag)
            return el.text.strip() if el is not None and el.text else None

        rows.append(
            {
                "date": day,
                "currency": cur.attrib.get("CurrencyCode") or cur.attrib.get("Kod"),
                "unit": text("Unit"),
                "name": text("CurrencyName"),
                "forex_buying": text("ForexBuying"),
                "forex_selling": text("ForexSelling"),
                "banknote_buying": text("BanknoteBuying"),
                "banknote_selling": text("BanknoteSelling"),
                "cross_rate_usd": text("CrossRateUSD"),
            }
        )
    df = conform(pd.DataFrame(rows), FX_SCHEMA)
    if day < REDENOMINATION_DAY:  # 2005 öncesi eski TL: 1 YTL = 1.000.000 TL
        for col in ("forex_buying", "forex_selling", "banknote_buying", "banknote_selling"):
            df[col] = df[col] / 1_000_000
    return df


@register
class TCMB(Connector):
    name = "tcmb"
    description = "TCMB gösterge kurları, TÜFE/ÜFE ve politika faizi"
    datasets = {
        "fx_daily": Dataset(
            "fx_daily",
            "TCMB günlük gösterge döviz kurları (tüm para birimleri)",
            "daily",
            lookback_days=10,
            backfill_start=date(1997, 1, 1),
        ),
        "inflation_monthly": Dataset(
            "inflation_monthly", "TÜFE ve Yİ-ÜFE yıllık/aylık değişim (%)", "weekly"
        ),
        "policy_rates": Dataset("policy_rates", "Politika faizi ve gecelik faiz geçmişi", "weekly"),
    }

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        return getattr(self, f"_fetch_{dataset}")(ctx)

    def _fetch_fx_daily(self, ctx: FetchContext) -> Iterator[Batch]:
        for day in sorted(business_days(ctx.start, ctx.end), reverse=True):
            key = f"date={day.isoformat()}"
            if ctx.should_skip(key):
                continue
            url = f"https://www.tcmb.gov.tr/kurlar/{day:%Y%m}/{day:%d%m%Y}.xml"
            try:
                resp = self.http.get(url, allow_404=True)
                if resp is None:
                    continue
                yield Batch(parse_fx_xml(resp.content), key)
            except Exception as exc:
                yield Batch(None, key, error=f"{type(exc).__name__}: {exc}")

    def _fetch_inflation_monthly(self, ctx: FetchContext) -> Iterator[Batch]:
        tufe = parse_tufe_html(self.http.get(INFLATION_URLS["tufe"]).text)
        ufe = parse_ufe_html(self.http.get(INFLATION_URLS["ufe"]).text)
        df = pd.concat([tufe, ufe], ignore_index=True)
        yield Batch(df, f"snapshot={date.today().isoformat()}")

    def _fetch_policy_rates(self, ctx: FetchContext) -> Iterator[Batch]:
        frames = []
        for rate_type, url in RATE_URLS.items():
            try:
                frames.append(parse_rate_html(self.http.get(url).text, rate_type))
            except Exception as exc:
                yield Batch(None, f"rate={rate_type}", error=f"{type(exc).__name__}: {exc}")
        if frames:
            yield Batch(
                pd.concat(frames, ignore_index=True), f"snapshot={date.today().isoformat()}"
            )
