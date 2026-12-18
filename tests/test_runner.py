"""Runner testleri: sahte connector + yerel sink, ağ yok."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date

import pandas as pd

from finans_radar.core.http import HttpClient
from finans_radar.core.settings import Settings
from finans_radar.core.sinks import LocalSink
from finans_radar.ingest import registry
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext, business_days
from finans_radar.ingest.runner import run_dataset


class FakeConnector(Connector):
    name = "fake"
    description = "test"
    datasets = {
        "daily": Dataset("daily", "gün bazlı", "daily", lookback_days=3),
        "needs_key": Dataset("needs_key", "anahtar ister", "daily", requires=("evds_api_key",)),
    }
    calls: list[str] = []

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        for day in business_days(ctx.start, ctx.end):
            key = f"date={day.isoformat()}"
            if ctx.should_skip(key):
                continue
            FakeConnector.calls.append(key)
            if day.day == 16:
                yield Batch(None, key, error="bozuk dosya")
                continue
            yield Batch(pd.DataFrame({"day": [day], "value": [1.0]}), key)


def _setup(monkeypatch, tmp_path):
    monkeypatch.setitem(registry._REGISTRY, "fake", FakeConnector)
    FakeConnector.calls = []
    settings = Settings(_env_file=None, local_raw_dir=tmp_path)
    return settings, LocalSink(tmp_path), HttpClient("test")


def test_run_writes_parquet_manifest_and_is_idempotent(monkeypatch, tmp_path):
    settings, sink, http = _setup(monkeypatch, tmp_path)
    kwargs = dict(
        settings=settings, sink=sink, http=http, start=date(2026, 12, 14), end=date(2026, 12, 18)
    )

    first = run_dataset("fake", "daily", **kwargs)
    assert first.status == "partial"  # 16 Aralık hatalı
    assert len(first.files) == 4
    df = pd.read_parquet(tmp_path / "fake/daily/date=2026-12-14.parquet")
    assert {"_source", "_dataset", "_run_id", "_ingested_at", "_partition_key"} <= set(df.columns)
    manifests = list((tmp_path / "_manifests/fake/daily").glob("*.json"))
    assert json.loads(manifests[0].read_text())["status"] == "partial"

    FakeConnector.calls = []
    second = run_dataset("fake", "daily", **kwargs)
    assert FakeConnector.calls == ["date=2026-12-16"]  # yalnızca eksik gün tekrar denenir
    assert second.rows == 0


def test_missing_key_skips(monkeypatch, tmp_path):
    settings, sink, http = _setup(monkeypatch, tmp_path)
    result = run_dataset("fake", "needs_key", settings=settings, sink=sink, http=http)
    assert result.status == "skipped"
    assert "EVDS_API_KEY" in result.message


def test_all_builtin_connectors_register():
    names = set(registry.all_connectors())
    assert {"bist", "tcmb", "kap", "fred", "sec", "massive", "evds", "tsb", "wikipedia"} <= names
