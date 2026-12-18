"""TÜİK Veri Portalı SDMX REST servisi (resmi API, ücretsiz anahtar).

Belgeler: https://veriportali.tuik.gov.tr/tr/sdmx-web-service-documentation
- Anahtar Veri Portalı'nda SMS doğrulamasıyla oluşturulur (TUIK_API_KEY).
- Token: giris.tuik.gov.tr OIDC token ucu, grant_type=password, client_id=nsi-ws-consumer, api_key.
- Veri akışları: GET {BASE}/dataflow/TR/latest (SDMX-ML 2.1)
- Veri: GET {BASE}/data/TR,{akış},{sürüm}?format=SDMX-CSV
robots.txt tüm botlara (Claude dahil) izin veriyor.

Akışlar kimlikleriyle seçilir (FLOW_GROUPS): konut satışları (il/ilçe), yabancılara satış,
inşaat maliyet ve üretim endeksleri, ilçe nüfusu; ayrıca motorlu taşıt kayıtları.
Her akış ayda bir bütün olarak indirilir.
"""

from __future__ import annotations

import io
import logging
import re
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

# Seçilen veri akışları (katalogdan doğrulandı, 2026-12). Ad araması Türkçe büyük/küçük
# harf ("İ") ve "kiralama" gibi eşleşmeler yüzünden güvenilir değil; kimlikle seçilir.
FLOW_GROUPS: dict[str, tuple[str, ...]] = {
    "housing": (
        "DF_SATIS_SEKLI_DURUMU_ILILCE_V3",  # konut satışları: il/ilçe, ilk el/ikinci el, ipotekli/diğer
        "DF_SATIS_SEKLI_SATIS_DURUMU_V3",  # aynı, Türkiye
        "DF_YABANCILARA_SATILAR_ILILCE_V3",  # yabancılara satış: il/ilçe
        "DF_YABANCILARA_SATIS_V3",
        "DF_UYRUKLARA_GORE_SATISLAR_V3",
        "DF_UYRUKLARA_GORE_ILILCE_V3",
        "DF_CINSIYETE_GORE_SATISLAR_V3",
        "DF_UFE_INSAAT_V1",  # inşaat maliyet endeksi
        "DF_INSAAT_URETIM_ENDEKS_C",  # inşaat üretim endeksi
        "DF_ADNKS_T22",  # il/ilçe nüfusu (kişi başı satış için)
    ),
    "vehicles": ("DF_MOTORLU_KARA_TASIT_",),  # trafiğe kayıt: marka, model yılı, il (önek)
}


def flow_group(dataflow_id: str) -> str | None:
    for group, ids in FLOW_GROUPS.items():
        for ref in ids:
            if dataflow_id == ref or (ref.endswith("_") and dataflow_id.startswith(ref)):
                return group
    return None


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
    "group": "string",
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


def parse_dataflows(xml: bytes) -> pd.DataFrame:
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
                "group": flow_group(flow.get("id") or ""),
            }
        )
    return conform(pd.DataFrame(rows, columns=list(FLOW_SCHEMA)), FLOW_SCHEMA)


def _unique_columns(cols: list[str]) -> list[str]:
    """'FREQ: Frekans' -> 'FREQ'; tekrar eden başlıklara sıra eki."""
    seen: dict[str, int] = {}
    out = []
    for c in cols:
        base = re.sub(r"\.\d+$", "", str(c).split(":")[0].strip().upper())  # pandas: 'X.1'
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.append(base if n == 0 else f"{base}__{n}")
    return out


def parse_sdmx_csv(text: str, dataflow_id: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    df.columns = _unique_columns(list(df.columns))
    if "OBS_VALUE" not in df.columns or "TIME_PERIOD" not in df.columns:
        raise ValueError(f"Beklenmeyen SDMX-CSV başlığı: {text[:300]!r}")
    # 'M: Aylık' biçimindeki değerlerden kodu al
    for c in df.columns:
        if c not in ("OBS_VALUE",):
            df[c] = df[c].str.split(":").str[0].str.strip()
    dims = [c for c in df.columns if c not in NON_DIMENSIONS and "__" not in c]
    out = pd.DataFrame(
        {
            "dataflow_id": dataflow_id,
            "series_key": df[dims].agg(".".join, axis=1) if dims else "",
            "dimensions": df[dims].apply(
                lambda r: ";".join(f"{k}={v}" for k, v in r.items()), axis=1
            )
            if dims
            else "",
            "time_period": df["TIME_PERIOD"],
            "value": pd.to_numeric(df["OBS_VALUE"].str.replace(",", "."), errors="coerce"),
            "obs_status": df["OBS_STATUS"] if "OBS_STATUS" in df.columns else None,
        }
    )
    return conform(out.dropna(subset=["value"]), DATA_SCHEMA)


CODE_SCHEMA = {
    "dsd_id": "string",
    "dimension_id": "string",
    "codelist_id": "string",
    "code_id": "string",
    "name_tr": "string",
    "name_en": "string",
    "parent_id": "string",
}

XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def parse_structure(xml: bytes, dsd_id: str) -> pd.DataFrame:
    """DSD + bağlı kod listeleri: her boyutun kodlarına Türkçe/İngilizce ad."""
    root = etree.fromstring(xml)
    st = f"{{{NS['structure']}}}"
    codelists: dict[str, list[dict]] = {}
    for cl in root.iter(f"{st}Codelist"):
        codes = []
        for code in cl.iter(f"{st}Code"):
            names = {
                n.get(XML_LANG): (n.text or "").strip() for n in code.findall("common:Name", NS)
            }
            parent = code.find(f"{st}Parent/Ref")
            if parent is None:
                parent = code.find(f"{st}Parent/{{*}}Ref")
            codes.append(
                {
                    "code_id": code.get("id"),
                    "name_tr": names.get("tr"),
                    "name_en": names.get("en"),
                    "parent_id": parent.get("id") if parent is not None else None,
                }
            )
        codelists[cl.get("id")] = codes
    rows = []
    for dim in root.iter(f"{st}Dimension"):
        ref = dim.find(f"{st}LocalRepresentation/{st}Enumeration/Ref")
        if ref is None:
            ref = dim.find(f"{st}LocalRepresentation/{st}Enumeration/{{*}}Ref")
        if ref is None or ref.get("id") not in codelists:
            continue
        for code in codelists[ref.get("id")]:
            rows.append(
                {
                    "dsd_id": dsd_id,
                    "dimension_id": dim.get("id"),
                    "codelist_id": ref.get("id"),
                    **code,
                }
            )
    return conform(pd.DataFrame(rows, columns=list(CODE_SCHEMA)), CODE_SCHEMA)


GENERIC_NS = "http://www.sdmx.org/resources/sdmxml/schemas/v2_1/data/generic"
CSV_ACCEPT = "application/vnd.sdmx.data+csv;version=1.0.0"


def parse_sdmx_generic(xml: bytes, dataflow_id: str) -> pd.DataFrame:
    """SDMX-ML 2.1 Generic Data: Series/SeriesKey/Value + Obs/ObsDimension/ObsValue."""
    g = f"{{{GENERIC_NS}}}"
    rows = []
    for _, series in etree.iterparse(io.BytesIO(xml), tag=f"{g}Series", huge_tree=True):
        key = series.find(f"{g}SeriesKey")
        dims = [(v.get("id"), v.get("value")) for v in key] if key is not None else []
        series_key = ".".join(v for _, v in dims)
        dimensions = ";".join(f"{k}={v}" for k, v in dims)
        for obs in series.iterfind(f"{g}Obs"):
            period = obs.find(f"{g}ObsDimension")
            value = obs.find(f"{g}ObsValue")
            status = obs.find(f"{g}Attributes/{g}Value[@id='OBS_STATUS']")
            rows.append(
                (
                    series_key,
                    dimensions,
                    period.get("value") if period is not None else None,
                    value.get("value") if value is not None else None,
                    status.get("value") if status is not None else None,
                )
            )
        series.clear()
    df = pd.DataFrame(
        rows, columns=["series_key", "dimensions", "time_period", "value", "obs_status"]
    )
    df["dataflow_id"] = dataflow_id
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return conform(df.dropna(subset=["value"]), DATA_SCHEMA)


def parse_sdmx_response(content: bytes, dataflow_id: str) -> pd.DataFrame:
    """Servis CSV isteğine rağmen XML dönebiliyor: içeriğe göre ayrıştır."""
    if content.lstrip()[:5] == b"<?xml" or content.lstrip()[:1] == b"<":
        return parse_sdmx_generic(content, dataflow_id)
    return parse_sdmx_csv(content.decode("utf-8-sig"), dataflow_id)


@register
class Tuik(Connector):
    name = "tuik"
    description = "TÜİK SDMX: konut satışları (il/ilçe), inşaat maliyetleri, taşıt kayıtları"
    datasets = {
        "dataflows": Dataset(
            "dataflows", "TÜİK veri akışı kataloğu", "monthly", requires=("tuik_api_key",)
        ),
        "housing": Dataset(
            "housing",
            "Konut satışları (il/ilçe), yabancılara satış, inşaat maliyet/üretim, ilçe nüfusu",
            "monthly",
            requires=("tuik_api_key",),
        ),
        "codelists": Dataset(
            "codelists",
            "Seçili akışların boyut kodları ve adları (il/ilçe, satış türü, marka...)",
            "monthly",
            requires=("tuik_api_key",),
        ),
        "vehicles": Dataset(
            "vehicles",
            "Trafiğe kayıt ve devirler: marka, model yılı, il (motorlu kara taşıtları)",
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
        if dataset == "codelists":
            chosen = flows[flows["group"].notna()].drop_duplicates(["dsd_id", "dsd_version"])
            for row in chosen.itertuples():
                key = f"dsd={row.dsd_id}/month={month}"
                if ctx.should_skip(key):
                    continue
                try:
                    resp = self.http.get(
                        f"{BASE}/datastructure/TR/{row.dsd_id}/{row.dsd_version}",
                        params={"references": "children"},
                        headers=self._auth(),
                    )
                    yield Batch(parse_structure(resp.content, row.dsd_id), key)
                except Exception as exc:
                    yield Batch(None, key, error=f"{type(exc).__name__}: {exc}")
            return
        for row in flows[flows["group"] == dataset].itertuples():
            key = f"dataflow={row.dataflow_id}/month={month}"
            if ctx.should_skip(key):
                continue
            try:
                resp = self.http.get(
                    f"{BASE}/data/TR,{row.dataflow_id},{row.version}",
                    # token kısa ömürlü: her akış için yenisi
                    headers={**self._auth(), "Accept": CSV_ACCEPT},
                )
                yield Batch(parse_sdmx_response(resp.content, row.dataflow_id), key)
            except Exception as exc:
                yield Batch(None, key, error=f"{type(exc).__name__}: {exc}")
