"""Veri setlerini çalıştırır, Parquet dosyalarını ve çalıştırma kayıtlarını yazar."""

from __future__ import annotations

import json
import logging
import traceback
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta

import pandas as pd

from finans_radar.core.http import HttpClient
from finans_radar.core.redact import redact
from finans_radar.core.settings import Settings
from finans_radar.core.sinks import Sink, df_to_parquet_bytes
from finans_radar.ingest.base import Connector, FetchContext
from finans_radar.ingest.registry import get_connector

log = logging.getLogger(__name__)

MANIFEST_DIR = "_manifests"


@dataclass
class RunResult:
    source: str
    dataset: str
    run_id: str
    start: str
    end: str
    status: str = "running"  # succeeded | failed | skipped | partial
    rows: int = 0
    files: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    message: str = ""
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    finished_at: str | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2)


def _with_metadata(
    df: pd.DataFrame, source: str, dataset: str, run_id: str, key: str
) -> pd.DataFrame:
    out = df.copy()
    out.attrs = dict(df.attrs)
    out["_source"] = source
    out["_dataset"] = dataset
    out["_partition_key"] = key
    out["_run_id"] = run_id
    out["_ingested_at"] = pd.Timestamp.now(tz="UTC")
    return out


def run_dataset(
    source: str,
    dataset: str,
    *,
    settings: Settings,
    sink: Sink,
    http: HttpClient,
    start: date | None = None,
    end: date | None = None,
    force: bool = False,
    dry_run: bool = False,
    max_errors: int = 25,
) -> RunResult:
    connector_cls = get_connector(source)
    spec = connector_cls.datasets[dataset]
    end = end or date.today()
    start = start or (end - timedelta(days=spec.lookback_days))
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    result = RunResult(source, dataset, run_id, start.isoformat(), end.isoformat())

    missing = [req for req in spec.requires if not settings.has(req)]
    if missing:
        result.status = "skipped"
        result.message = f"Eksik ayar: {', '.join(missing).upper()}"
        result.finished_at = datetime.now(UTC).isoformat()
        log.warning("%s.%s atlandı: %s", source, dataset, result.message)
        return result

    connector: Connector = connector_cls(http, settings)
    prefix = f"{source}/{dataset}"
    existing: set[str] | None = None

    def listing() -> set[str]:
        # Klasör bir kez listelenir; her anahtar için ayrı istek atılmaz
        nonlocal existing
        if existing is None:
            existing = sink.list_files(prefix)
        return existing

    def exists(key: str) -> bool:
        return f"{key}.parquet" in listing()

    def keys() -> set[str]:
        return {f.removesuffix(".parquet") for f in listing() if f.endswith(".parquet")}

    ctx = FetchContext(start=start, end=end, exists=exists, force=force, keys=keys)

    try:
        for batch in connector.fetch(dataset, ctx):
            try:
                if batch.error:
                    result.errors.append(redact(f"{batch.key}: {batch.error}"))
                    if len(result.errors) >= max_errors:
                        raise RuntimeError(f"Çok fazla hata ({len(result.errors)}), durduruldu")
                    continue
                if batch.df is None or batch.df.empty:
                    continue
                df = _with_metadata(batch.df, source, dataset, run_id, batch.key)
                rel_path = f"{prefix}/{batch.key}.parquet"
                if not dry_run:
                    sink.write_bytes(rel_path, df_to_parquet_bytes(df))
                result.rows += len(df)
                result.files.append(rel_path)
                log.info("%s: %d satır", rel_path, len(df))
            except Exception as exc:  # tek bir dosyanın hatası tüm çalıştırmayı durdurmasın
                result.errors.append(redact(f"{batch.key}: {type(exc).__name__}: {exc}"))
                log.error("Batch hatası: %s", redact(f"{batch.key}: {exc}"))
                if len(result.errors) >= max_errors:
                    raise
    except Exception as exc:
        result.errors.append(
            redact(f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=5)}")
        )
        log.error("%s.%s başarısız: %s", source, dataset, redact(f"{type(exc).__name__}: {exc}"))

    if result.errors and not result.files:
        result.status = "failed"
    elif result.errors:
        result.status = "partial"
    else:
        result.status = "succeeded"
        if not result.files:
            result.message = "Yeni veri yok"
    result.finished_at = datetime.now(UTC).isoformat()

    if not dry_run:
        try:
            sink.write_bytes(
                f"{MANIFEST_DIR}/{source}/{dataset}/{run_id}.json",
                result.to_json().encode("utf-8"),
            )
        except Exception:
            log.exception("Manifest yazılamadı")
    return result
