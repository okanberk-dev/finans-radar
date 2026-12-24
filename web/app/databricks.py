"""Databricks SQL Statement Execution API ile sorgu sonucu -> Arrow tablosu.

EXTERNAL_LINKS + ARROW_STREAM: büyük sonuçlar parçalar halinde önceden imzalı adreslerden
indirilir. Belgeye göre bu adreslere Authorization başlığı gönderilmez.
"""

from __future__ import annotations

import io
import logging
import time

import httpx
import pyarrow as pa
import pyarrow.ipc as ipc

from . import config

log = logging.getLogger(__name__)


class DatabricksError(RuntimeError):
    pass


class NeedsSplit(DatabricksError):
    """Sonuç birden çok parçaya bölündü ve sonraki parçalar alınamıyor.

    Yalnızca "Restricted query" kapsamlı belirteç parça uç noktasına GET atamaz (403);
    çağıran taraf sorguyu daha küçük parçalara bölerek yeniden çalıştırır.
    """

    def __init__(self, chunks: int, rows: int | None):
        super().__init__(f"Sonuç {chunks} parça ({rows} satır); sorgu bölünmeli")
        self.chunks = chunks
        self.rows = rows


def _client() -> httpx.Client:
    return httpx.Client(
        base_url=config.DATABRICKS_HOST,
        headers={"Authorization": f"Bearer {config.DATABRICKS_TOKEN}"},
        timeout=httpx.Timeout(120.0, connect=20.0),
    )


def _read_chunk(url: str) -> list[pa.RecordBatch]:
    # Önceden imzalı adres: kimlik bilgisi göndermeden indir
    resp = httpx.get(url, timeout=300.0)
    resp.raise_for_status()
    reader = ipc.open_stream(io.BytesIO(resp.content))
    return list(reader)


def is_missing_table(exc: Exception) -> bool:
    text = str(exc)
    return "TABLE_OR_VIEW_NOT_FOUND" in text or "SCHEMA_NOT_FOUND" in text


def is_missing_column(exc: Exception) -> bool:
    return "UNRESOLVED_COLUMN" in str(exc)


def query_arrow(sql: str, max_wait_s: int = 900) -> pa.Table:
    with _client() as c:
        r = c.post(
            "/api/2.0/sql/statements",
            json={
                "statement": sql,
                "warehouse_id": config.DATABRICKS_WAREHOUSE_ID,
                "disposition": "EXTERNAL_LINKS",
                "format": "ARROW_STREAM",
                "wait_timeout": "30s",
                "on_wait_timeout": "CONTINUE",
            },
        )
        if r.status_code >= 400:
            raise DatabricksError(f"HTTP {r.status_code}: {r.text[:400]}")
        body = r.json()
        sid = body["statement_id"]
        started = time.monotonic()
        while body["status"]["state"] in ("PENDING", "RUNNING"):
            if time.monotonic() - started > max_wait_s:
                c.post(f"/api/2.0/sql/statements/{sid}/cancel")
                raise DatabricksError(f"Sorgu zaman aşımı: {sql[:80]}")
            time.sleep(3)
            body = c.get(f"/api/2.0/sql/statements/{sid}").json()
        state = body["status"]["state"]
        if state != "SUCCEEDED":
            err = body["status"].get("error", {}).get("message", state)
            raise DatabricksError(f"{state}: {err[:500]}")

        manifest = body.get("manifest", {})
        schema = manifest.get("schema", {})
        total = manifest.get("total_chunk_count", 0) or 0
        expected_rows = manifest.get("total_row_count")
        batches: list[pa.RecordBatch] = []
        links = (body.get("result") or {}).get("external_links") or []
        for link in links:
            batches.extend(_read_chunk(link["external_link"]))
        next_link = links[-1].get("next_chunk_internal_link") if links else None
        next_index = links[-1].get("next_chunk_index") if links else None
        while next_index is not None and next_index < total:
            path = next_link or f"/api/2.0/sql/statements/{sid}/result/chunks/{next_index}"
            resp = c.get(path)
            if resp.status_code == 403:
                raise NeedsSplit(total, expected_rows)
            if resp.status_code >= 400:
                raise DatabricksError(
                    f"Parça {next_index}: HTTP {resp.status_code}: {resp.text[:300]}"
                )
            chunk = resp.json()
            chunk_links = chunk.get("external_links") or []
            if not chunk_links:
                raise DatabricksError(f"Parça {next_index} boş döndü: {str(chunk)[:300]}")
            for link in chunk_links:
                batches.extend(_read_chunk(link["external_link"]))
            next_link = chunk_links[-1].get("next_chunk_internal_link")
            next_index = chunk_links[-1].get("next_chunk_index")

    got = sum(b.num_rows for b in batches)
    if expected_rows is not None and got != expected_rows:
        raise DatabricksError(f"Eksik sonuç: {got} / {expected_rows} satır")
    if batches:
        return pa.Table.from_batches(batches)
    # Boş sonuç: şemadan boş tablo
    cols = [col["name"] for col in schema.get("columns", [])]
    return pa.table({name: pa.array([], type=pa.string()) for name in cols})
