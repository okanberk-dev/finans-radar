"""Yerel Parquet kopyaları üzerinde DuckDB sorguları."""

from __future__ import annotations

import threading
from typing import Any

import duckdb

from . import config

_conn: duckdb.DuckDBPyConnection | None = None
_lock = threading.Lock()
_generation = 0


def generation() -> int:
    """Her yeniden yüklemede artar; veriden türetilen önbellekler bununla geçersizlenir."""
    return _generation


def _build() -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(database=":memory:")
    conn.execute("SET threads TO 2")
    # Konteyner belleği sınırlı: büyük türetme sorguları diske taşabilsin
    conn.execute(f"SET memory_limit = '{config.DUCKDB_MEMORY}'")
    conn.execute(f"SET temp_directory = '{(config.DATA_DIR / '.duckdb_tmp').as_posix()}'")
    for path in sorted(config.DATA_DIR.glob("*.parquet")):
        name = path.stem
        conn.execute(
            f"CREATE OR REPLACE VIEW {name} AS SELECT * FROM read_parquet('{path.as_posix()}')"
        )
    return conn


def reload() -> None:
    global _conn, _generation
    with _lock:
        _conn = _build()
        _generation += 1


def has(*tables: str) -> bool:
    return all((config.DATA_DIR / f"{t}.parquet").exists() for t in tables)


def columns(table: str) -> set[str]:
    """Tablonun sütun adları; tablo yoksa boş küme."""
    if not has(table):
        return set()
    return {r["column_name"] for r in rows(f"DESCRIBE {table}")}


def rows(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    global _conn
    with _lock:
        if _conn is None:
            _conn = _build()
        cur = _conn.cursor()
    try:
        rel = cur.execute(sql, params or [])
        cols = [d[0] for d in rel.description]
        return [dict(zip(cols, r, strict=True)) for r in rel.fetchall()]
    finally:
        cur.close()


def execute(sql: str) -> None:
    global _conn
    with _lock:
        if _conn is None:
            _conn = _build()
        cur = _conn.cursor()
    try:
        cur.execute(sql)
    finally:
        cur.close()


def one(sql: str, params: list[Any] | None = None) -> dict[str, Any] | None:
    r = rows(sql, params)
    return r[0] if r else None
