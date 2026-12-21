"""Yerel Parquet kopyaları üzerinde DuckDB sorguları."""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

import duckdb

from . import config

log = logging.getLogger(__name__)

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
    _portfolio_overlay(conn)
    return conn


def _portfolio_overlay(conn: duckdb.DuckDBPyConnection) -> None:
    """Portföy hisselerinin yedek fiyat geçmişi (pfhistory, ADR-041) us_prices görünümüne eklenir.

    Yalnızca pipeline'ın hiç kapsamadığı semboller ve pipeline'ın son gününe kadar: pipeline
    hisseyi kapsamaya başlayınca yedek devreden çıkar; piyasanın son günü yedek yüzünden ilerlemez.
    """
    base, pf = config.DATA_DIR / "us_prices.parquet", config.DATA_DIR / "pf_prices.parquet"
    if not (base.exists() and pf.exists()):
        return
    b, p = base.as_posix(), pf.as_posix()
    try:
        extra = [
            r[0]
            for r in conn.execute(
                f"SELECT DISTINCT ticker FROM read_parquet('{p}') "
                f"EXCEPT SELECT DISTINCT ticker FROM read_parquet('{b}')"
            ).fetchall()
            if r[0] and re.fullmatch(r"[A-Z0-9.\-]{1,12}", r[0])
        ]
        last = conn.execute(f"SELECT max(date)::DATE FROM read_parquet('{b}')").fetchone()
        if not extra or not last or last[0] is None:
            return
        listed = ", ".join(f"'{t}'" for t in sorted(extra))
        conn.execute(
            f"CREATE OR REPLACE VIEW us_prices AS SELECT * FROM read_parquet('{b}') "
            "UNION ALL BY NAME SELECT ticker, date, close, adj_close, value_traded "
            f"FROM read_parquet('{p}') WHERE ticker IN ({listed}) "
            f"AND date <= DATE '{last[0].isoformat()}'"
        )
    except duckdb.Error:
        log.exception("portföy fiyat yedeği eklenemedi")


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
