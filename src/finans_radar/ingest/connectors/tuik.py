"""TÜİK Veri Portalı SDMX REST servisi (resmi API, ücretsiz anahtar).

Belgeler: https://veriportali.tuik.gov.tr/tr/sdmx-web-service-documentation
- Anahtar Veri Portalı'nda SMS doğrulamasıyla oluşturulur (TUIK_API_KEY).
- Token: giris.tuik.gov.tr OIDC token ucu, grant_type=password, client_id=nsi-ws-consumer, api_key.
- Veri akışları: GET {BASE}/dataflow/TR/latest (SDMX-ML 2.1)
- Veri: GET {BASE}/data/TR,{akış},{sürüm}?format=SDMX-CSV
robots.txt tüm botlara (Claude dahil) izin veriyor.

Konut ve inşaat ile ilgili akışlar adlarına göre seçilir: konut satışları (il/ilçe),
yapı izinleri, inşaat maliyet endeksi, kira vb. Her akış ayda bir bütün olarak indirilir.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Iterator
from datetime import date

import pandas as pd
from lxml import etree

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext
from finans_radar.ingest.registry import register

log = logging.getLogger(__name__)

BASE = "https://nsiws.tuik.gov.tr/rest"
TOKEN_URL = "https://giris.tuik.gov.tr/realms/web/protocol/openid-connect/token"
CLIENT_ID = "nsi-ws-consumer"

# Akış adlarında (Türkçe, küçük harf) aranacak ifadeler
FLOW_KEYWORDS = (
    "konut",
    "kira",
    "yapı izin",
    "yapı kullanma",
    "inşaat",
    "bina",
    "gayrimenkul",
    "tapu",
)

NS = {
    "structure": "http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure",
    "common": "http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common",
}

FLOW_SCHEMA = {
    "dataflow_id": "string",
    "version": "string",
    "name_tr": "string",
    "name_en": "string",
    "dsd_id": "string",
    "dsd_version": "string",
    "selected": "long",
}

DATA_SCHEMA = {
    "dataflow_id": "string",
    "series_key": "string",
    "dimensions": "string",
    "time_period": "string",
    "value": "double",
    "obs_status": "string",
}

NON_DIMENSIONS = {"DATAFLOW", "TIME_PERIOD", "OBS_VALUE", "OBS_STATUS", "OBS_FLAG", "OBS_CONF"}


def parse_dataflows(xml: bytes, keywords: tuple[str, ...] = FLOW_KEYWORDS) -> pd.DataFrame:
    root = etree.fromstring(xml)
    rows = []
    for flow in root.iter(f"{{{NS['structure']}}}Dataflow"):
        names = {
            n.get("{http://www.w3.org/XML/1998/namespace}lang"): (n.text or "").strip()
            for n in flow.findall("common:Name", NS)
        }
        ref = flow.find("structure:Structure/Ref", NS)
        if ref is None:
            ref = flow.find("structure:Structure/{*}Ref", NS)
        name_tr = names.get("tr", "")
        rows.append(
            {
                "dataflow_id": flow.get("id"),
                "version": flow.get("version"),
                "name_tr": name_tr,
                "name_en": names.get("en"),
                "dsd_id": ref.get("id") if ref is not None else None,
                "dsd_version": ref.get("version") if ref is not None else None,
                "selected": int(any(k in name_tr.lower() for k in keywords)),
            }
        )
    return conform(pd.DataFrame(rows, columns=list(FLOW_SCHEMA)), FLOW_SCHEMA)


def parse_sdmx_csv(text: str, dataflow_id: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    dims = [c for c in df.columns if c.upper() not in NON_DIMENSIONS]
    out = pd.DataFrame(
        {
            "dataflow_id": dataflow_id,
            "series_key": df[dims].agg(".".join, axis=1) if dims else "",
            "dimensions": df[dims].apply(
                lambda r: ";".join(f"{k}={v}" for k, v in r.items()), axis=1
            )
            if dims
            else "",
            "time_period": df.get("TIME_PERIOD"),
            "value": pd.to_numeric(df.get("OBS_VALUE"), errors="coerce"),
            "obs_status": df.get("OBS_STATUS"),
        }
    )
    return conform(out.dropna(subset=["value"]), DATA_SCHEMA)


@register
class Tuik(Connector):
    name = "tuik"
    description = "TÜİK SDMX: konut satışları (il/ilçe), yapı izinleri, inşaat maliyetleri"
    datasets = {
        "dataflows": Dataset(
            "dataflows", "TÜİK veri akışı kataloğu", "monthly", requires=("tuik_api_key",)
        ),
        "housing": Dataset(
            "housing",
            "Konut, kira, yapı izni ve inşaat akışlarının tüm gözlemleri",
            "monthly",
            requires=("tuik_api_key",),
        ),
    }

    def _token(self) -> str:
        key = self.settings.tuik_api_key.get_secret_value()  # type: ignore[union-attr]
        resp = self.http.post(
            TOKEN_URL,
            data={"grant_type": "password", "client_id": CLIENT_ID, "api_key": key},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        return resp.json()["access_token"]

    def _flows(self, headers: dict[str, str]) -> pd.DataFrame:
        return parse_dataflows(self.http.get(f"{BASE}/dataflow/TR/latest", headers=headers).content)

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token()}"}

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        flows = self._flows(self._auth())
        month = date.today().strftime("%Y-%m")
        if dataset == "dataflows":
            yield Batch(flows, f"snapshot={date.today().isoformat()}")
            return
        for row in flows[flows["selected"] == 1].itertuples():
            key = f"dataflow={row.dataflow_id}/month={month}"
            if ctx.should_skip(key):
                continue
            try:
                resp = self.http.get(
                    f"{BASE}/data/TR,{row.dataflow_id},{row.version}",
                    params={"format": "SDMX-CSV"},
                    headers=self._auth(),  # token kısa ömürlü: her akış için yenisi
                )
                yield Batch(parse_sdmx_csv(resp.text, row.dataflow_id), key)
            except Exception as exc:
                yield Batch(None, key, error=f"{type(exc).__name__}: {exc}")
