"""Türkiye Sigorta Birliği kasko değer listesi (tsb.org.tr).

Dosyalar: https://www.tsb.org.tr/content/InsuranceExcelFiles/YYYYMMR{n}.xlsx
(ayda 1-3 yayın). TSB toplu Excel paylaşımını 1 Ocak 2027'de durduruyor; bu tarihten
sonra yeni dosya gelmeyecek, arşiv bu connector ile volume'a alınmış olmalı.
TSB_LOCAL_DIR ayarlanırsa o klasör ham Excel arşividir: dosya orada varsa oradan okunur,
yoksa siteden indirilip oraya da yazılır (ADR-039).
"""

from __future__ import annotations

import io
import logging
from collections.abc import Iterator
from datetime import date

import pandas as pd

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext, month_starts
from finans_radar.ingest.registry import register

log = logging.getLogger(__name__)

URL = "https://www.tsb.org.tr/content/InsuranceExcelFiles/{name}.xlsx"

SCHEMA = {
    "release": "string",
    "list_period": "string",
    "brand_code": "string",
    "type_code": "string",
    "brand": "string",
    "model": "string",
    "model_year": "long",
    "value_try": "double",
}


def parse_kasko_excel(xlsx: bytes, release: str) -> pd.DataFrame:
    raw = pd.read_excel(io.BytesIO(xlsx), sheet_name=0, header=None, dtype=object)
    period = str(raw.iat[0, 0]).strip() if pd.notna(raw.iat[0, 0]) else None
    header_row = next(
        i
        for i in range(min(10, len(raw)))
        if str(raw.iat[i, 0]).strip().lower().startswith("marka")
    )
    header = [str(c).strip() for c in raw.iloc[header_row]]
    data = raw.iloc[header_row + 1 :].copy()
    data.columns = header
    base = {"brand_code": header[0], "type_code": header[1], "brand": header[2], "model": header[3]}
    year_cols = [c for c in header[4:] if c.replace(".0", "").isdigit()]
    data = data.rename(columns={v: k for k, v in base.items()})
    # Kodu olmayan satırın hangi araca ait olduğu bilinemez (202406R4'te on binlerce var)
    orphan = data["brand_code"].isna() | data["type_code"].isna()
    if orphan.any():
        log.warning("%s: marka/tip kodu olmayan %d satır atlandı", release, int(orphan.sum()))
        data = data[~orphan]
    long = data.melt(
        id_vars=list(base), value_vars=year_cols, var_name="model_year", value_name="value_try"
    )
    long["model_year"] = long["model_year"].str.replace(".0", "", regex=False)
    long["value_try"] = pd.to_numeric(long["value_try"], errors="coerce")
    long = long[long["value_try"] > 0]
    for col in ("brand_code", "type_code"):
        long[col] = long[col].map(lambda v: str(int(v)) if isinstance(v, float) else str(v))
    long["release"] = release
    long["list_period"] = period
    return conform(long, SCHEMA)


@register
class TSB(Connector):
    name = "tsb"
    description = "TSB kasko değer listesi (marka/model/model yılı bazında araç değerleri)"
    datasets = {
        "kasko_values": Dataset(
            "kasko_values",
            "Aylık kasko değer listesi yayınları (2020'den)",
            "daily",
            lookback_days=45,
            backfill_start=date(2020, 1, 1),
        ),
    }

    def _load(self, name: str) -> bytes | None:
        archive = self.settings.tsb_local_dir
        path = archive / f"{name}.xlsx" if archive else None
        if path is not None and path.exists():
            return path.read_bytes()
        resp = self.http.get(URL.format(name=name), allow_404=True)
        if resp is None:
            return None
        if path is not None:
            # TSB 1 Ocak 2027'den sonra dosya vermeyebilir: indirilen her yayının kopyası kalır
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_bytes(resp.content)
            tmp.replace(path)
        return resp.content

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        for month in sorted(month_starts(ctx.start, ctx.end), reverse=True):
            for n in range(1, 5):
                release = f"{month:%Y%m}R{n}"
                key = f"release={release}"
                if ctx.should_skip(key):
                    continue
                try:
                    content = self._load(release)
                    if content is None:
                        break  # bu ay için başka yayın yok
                    yield Batch(parse_kasko_excel(content, release), key)
                except Exception as exc:
                    yield Batch(None, key, error=f"{type(exc).__name__}: {exc}")
