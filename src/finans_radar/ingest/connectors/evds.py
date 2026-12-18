"""TCMB EVDS 3 resmi API'si (anahtar gerekli, ücretsiz).

Uç nokta: https://evds3.tcmb.gov.tr/igmevdsms-dis/ ; anahtar `key` HTTP başlığında gider.
Seri kodlarını ezberlemek yerine veri grupları katalogdan ada göre bulunur
(ör. "Konut Fiyat Endeksi"), sonra her grubun tüm serileri indirilir.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date

import pandas as pd

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext
from finans_radar.ingest.registry import register

log = logging.getLogger(__name__)

API = "https://evds3.tcmb.gov.tr/igmevdsms-dis"

# Katalogda veri grubu adında aranacak ifadeler (küçük harf)
DATAGROUP_KEYWORDS = (
    "konut fiyat endeksi",
    "kira endeksi",
    "birim fiyat",
    "birim kira",
    "konut satış",
    "ticari gayrimenkul",
    "mevduat faiz",
    "kredi faiz",
)

CATALOG_SCHEMA = {
    "datagroup_code": "string",
    "datagroup_name": "string",
    "category_id": "string",
    "frequency": "string",
    "start_date": "string",
    "end_date": "string",
}

SERIES_SCHEMA = {
    "datagroup_code": "string",
    "series_key": "string",
    "period": "string",
    "value": "double",
}


def parse_datagroup_items(payload: dict, datagroup: str) -> pd.DataFrame:
    items = payload.get("items") or []
    if not items:
        return conform(pd.DataFrame(), SERIES_SCHEMA)
    df = pd.DataFrame(items).drop(columns=["UNIXTIME"], errors="ignore")
    df = df.melt(id_vars=["Tarih"], var_name="series_key", value_name="value")
    df = df.rename(columns={"Tarih": "period"})
    df["datagroup_code"] = datagroup
    return conform(df.dropna(subset=["value"]), SERIES_SCHEMA)


@register
class EVDS(Connector):
    name = "evds"
    description = "TCMB EVDS 3: konut fiyat/kira endeksleri, faizler"
    datasets = {
        "catalog": Dataset(
            "catalog", "EVDS veri grubu kataloğu", "monthly", requires=("evds_api_key",)
        ),
        "datagroups": Dataset(
            "datagroups",
            "Konut, kira ve faiz veri gruplarının tüm serileri (2010'dan)",
            "weekly",
            requires=("evds_api_key",),
        ),
    }

    def _headers(self) -> dict[str, str]:
        return {"key": self.settings.evds_api_key.get_secret_value()}

    def catalog(self) -> pd.DataFrame:
        payload = self.http.get(
            f"{API}/datagroups/mode=0&type=json", headers=self._headers()
        ).json()
        df = pd.DataFrame(payload).rename(
            columns={
                "DATAGROUP_CODE": "datagroup_code",
                "DATAGROUP_NAME": "datagroup_name",
                "CATEGORY_ID": "category_id",
                "FREQUENCY_STR": "frequency",
                "START_DATE": "start_date",
                "END_DATE": "end_date",
            }
        )
        return conform(df, CATALOG_SCHEMA)

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        catalog = self.catalog()
        if dataset == "catalog":
            yield Batch(catalog, f"snapshot={date.today().isoformat()}")
            return
        names = catalog["datagroup_name"].fillna("").str.lower()
        mask = pd.Series(False, index=catalog.index)
        for kw in DATAGROUP_KEYWORDS:
            mask |= names.str.contains(kw, regex=False)
        groups = catalog.loc[mask, "datagroup_code"].dropna().unique()
        log.info("EVDS: %d veri grubu seçildi", len(groups))
        for code in groups:
            key = f"datagroup={code}"
            try:
                url = (
                    f"{API}/datagroup={code}&startDate=01-01-2010"
                    f"&endDate={date.today():%d-%m-%Y}&type=json"
                )
                payload = self.http.get(url, headers=self._headers()).json()
                yield Batch(parse_datagroup_items(payload, code), key)
            except Exception as exc:
                yield Batch(None, key, error=f"{type(exc).__name__}: {str(exc)[:200]}")
