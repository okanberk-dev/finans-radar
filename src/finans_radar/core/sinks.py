"""Ham dosyaların yazıldığı hedefler: yerel disk veya Unity Catalog volume."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Protocol

import pandas as pd

from finans_radar.core.settings import Settings


class Sink(Protocol):
    root: str

    def write_bytes(self, rel_path: str, data: bytes) -> str: ...

    def exists(self, rel_path: str) -> bool: ...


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


def get_sink(settings: Settings) -> Sink:
    if settings.ingest_sink == "volume":
        return VolumeSink(settings.raw_volume_path)
    return LocalSink(settings.local_raw_dir)


def df_to_parquet_bytes(df: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    df.to_parquet(buffer, index=False, engine="pyarrow", compression="zstd")
    return buffer.getvalue()
