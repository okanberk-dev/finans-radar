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
        batches: list[pa.RecordBatch] = []
        links = (body.get("result") or {}).get("external_links") or []
        for link in links:
            batches.extend(_read_chunk(link["external_link"]))
        next_index = links[-1].get("next_chunk_index") if links else (0 if total else None)
        while next_index is not None and next_index < total:
            chunk = c.get(f"/api/2.0/sql/statements/{sid}/result/chunks/{next_index}").json()
            chunk_links = chunk.get("external_links") or []
            for link in chunk_links:
                batches.extend(_read_chunk(link["external_link"]))
            next_index = chunk_links[-1].get("next_chunk_index") if chunk_links else None

    if batches:
        return pa.Table.from_batches(batches)
    # Boş sonuç: şemadan boş tablo
    cols = [col["name"] for col in schema.get("columns", [])]
    return pa.table({name: pa.array([], type=pa.string()) for name in cols})
