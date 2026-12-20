"""DataFrame yardımcıları: kolon adlarını sadeleştirme ve tip sabitleme.

Bronze katmanında Auto Loader'ın tip çakışması yaşamaması için her veri setinin
kolon tipleri connector içinde sabitlenir.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping

import pandas as pd

_TR_MAP = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")

# Desteklenen mantıksal tipler
DTYPES = {
    "string": "string",
    "double": "float64",
    "long": "Int64",
    "date": "date",
    "timestamp": "timestamp",
}


def snake(name: str) -> str:
    """'KAPANIS FIYATI' -> 'kapanis_fiyati', 'A.O.F' -> 'a_o_f'."""
    text = str(name).translate(_TR_MAP)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^0-9a-zA-Z]+", "_", text).strip("_").lower()
    return re.sub(r"_+", "_", text)


def to_number(series: pd.Series) -> pd.Series:
    """Sayıya çevir; boş, '-', ' ' gibi değerler NaN olur."""
    if pd.api.types.is_numeric_dtype(series):
        return series.astype("float64")
    cleaned = series.astype("string").str.strip().replace({"": None, "-": None, "nan": None})
    return pd.to_numeric(cleaned, errors="coerce").astype("float64")


DOTTED_DATE = r"^\d{1,2}\.\d{1,2}\.\d{4}(?:\D|$)"


def to_datetime(series: pd.Series, utc: bool = False) -> pd.Series:
    """Tarih/zaman ayrıştırma. Noktalı biçim ('8.06.2020', '08.06.2020 18:30') Türkiye'de her zaman
    gün-önce yazılır; pandas'ın tahmini bunu ay-önce okuyup 8 Haziran'ı 6 Ağustos yapıyordu.
    """
    if pd.api.types.is_datetime64_any_dtype(series):
        return pd.to_datetime(series, errors="coerce", utc=utc)
    text = series.astype("string").str.strip()
    dotted = text.str.match(DOTTED_DATE).fillna(False).astype(bool)
    if not dotted.any():
        return pd.to_datetime(series, errors="coerce", utc=utc)
    rest = pd.to_datetime(series.where(~dotted), errors="coerce", utc=utc)
    day_first = pd.to_datetime(
        text.where(dotted), errors="coerce", utc=utc, dayfirst=True, format="mixed"
    )
    return rest.where(~dotted, day_first)


def conform(df: pd.DataFrame, schema: Mapping[str, str]) -> pd.DataFrame:
    """Şemadaki kolonları verilen sırada ve tipte döndürür; eksik kolonlar boş eklenir."""
    out = pd.DataFrame(index=df.index)
    for col, kind in schema.items():
        series = df[col] if col in df.columns else pd.Series([None] * len(df), index=df.index)
        if kind == "string":
            out[col] = series.astype("string").str.strip().replace({"": pd.NA})
        elif kind == "double":
            out[col] = to_number(series)
        elif kind == "long":
            out[col] = to_number(series).round().astype("Int64")
        elif kind == "date":
            out[col] = to_datetime(series).dt.date
        elif kind == "timestamp":
            out[col] = to_datetime(series, utc=True)
        else:
            raise ValueError(f"Bilinmeyen tip: {kind}")
    out = out.reset_index(drop=True)
    # Parquet'e yazarken açık Arrow tipleri için (tamamen boş kolonlar 'null' tipine düşmesin)
    out.attrs["logical_types"] = dict(schema)
    return out
