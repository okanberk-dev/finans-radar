"""Ham dosyaların yazıldığı hedefler: yerel disk veya Unity Catalog volume."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Protocol

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from finans_radar.core.settings import Settings


class Sink(Protocol):
    root: str

    def write_bytes(self, rel_path: str, data: bytes) -> str: ...

    def exists(self, rel_path: str) -> bool: ...

    def list_files(self, rel_dir: str) -> set[str]:
        """rel_dir altındaki tüm dosyaların rel_dir'e göre yolları (alt klasörler dahil)."""
        ...


class LocalSink:
    def __init__(self, root: Path | str) -> None:
        self.root = str(root)
        self._root = Path(root)

    def write_bytes(self, rel_path: str, data: bytes) -> str:
        path = self._root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        return str(path)

    def exists(self, rel_path: str) -> bool:
        return (self._root / rel_path).exists()

    def list_files(self, rel_dir: str) -> set[str]:
        base = self._root / rel_dir
        if not base.exists():
            return set()
        return {str(p.relative_to(base)) for p in base.rglob("*") if p.is_file()}


class VolumeSink:
    """Databricks SDK Files API ile /Volumes/... altına yazar.

    Kimlik doğrulama SDK'nın standart yollarıyla yapılır
    (DATABRICKS_HOST + DATABRICKS_TOKEN veya OAuth ortam değişkenleri).
    """

    def __init__(self, root: str, client: object | None = None) -> None:
        self.root = root.rstrip("/")
        if client is None:
            from databricks.sdk import WorkspaceClient

            client = WorkspaceClient()
        self._w = client

    def _full(self, rel_path: str) -> str:
        return f"{self.root}/{rel_path.lstrip('/')}"

    def write_bytes(self, rel_path: str, data: bytes) -> str:
        path = self._full(rel_path)
        self._w.files.upload(path, io.BytesIO(data), overwrite=True)
        return path

    def exists(self, rel_path: str) -> bool:
        from databricks.sdk.errors import NotFound

        try:
            self._w.files.get_metadata(self._full(rel_path))
            return True
        except NotFound:
            return False

    def list_files(self, rel_dir: str) -> set[str]:
        from databricks.sdk.errors import NotFound

        base = self._full(rel_dir).rstrip("/")
        found: set[str] = set()
        pending = [base]
        try:
            while pending:
                current = pending.pop()
                for entry in self._w.files.list_directory_contents(current):
                    if entry.is_directory:
                        pending.append(entry.path.rstrip("/"))
                    else:
                        found.add(entry.path[len(base) + 1 :])
        except NotFound:
            return set()
        return found


def get_sink(settings: Settings) -> Sink:
    if settings.ingest_sink == "volume":
        return VolumeSink(settings.raw_volume_path)
    return LocalSink(settings.local_raw_dir)


_ARROW_TYPES = {
    "string": pa.string(),
    "double": pa.float64(),
    "long": pa.int64(),
    "date": pa.date32(),
    "timestamp": pa.timestamp("us", tz="UTC"),
}


def arrow_schema(df: pd.DataFrame) -> pa.Schema:
    """conform() ile belirlenen mantıksal tipleri Arrow şemasına çevirir; kalanları çıkarır."""
    inferred = pa.Schema.from_pandas(df, preserve_index=False)
    logical = df.attrs.get("logical_types", {})
    fields = []
    for field in inferred:
        if field.name in logical:
            fields.append(pa.field(field.name, _ARROW_TYPES[logical[field.name]]))
        elif pa.types.is_null(field.type):
            fields.append(pa.field(field.name, pa.string()))
        elif pa.types.is_timestamp(field.type):
            fields.append(pa.field(field.name, pa.timestamp("us", tz="UTC")))
        else:
            fields.append(field)
    return pa.schema(fields)


def df_to_parquet_bytes(df: pd.DataFrame) -> bytes:
    table = pa.Table.from_pandas(df, schema=arrow_schema(df), preserve_index=False)
    buffer = io.BytesIO()
    pq.write_table(table, buffer, compression="zstd")
    return buffer.getvalue()
