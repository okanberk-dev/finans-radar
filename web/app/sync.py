"""Databricks gold/silver tablolarını yerel Parquet dosyalarına senkronlar.

Sayfalar yalnızca yerel kopyayı okur; Databricks SQL ambarı sayfa açılışlarında uyanmaz
(Free Edition günlük kotası). Senkron arka planda SYNC_INTERVAL_HOURS'ta bir çalışır.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import UTC, datetime

import pyarrow.parquet as pq

from . import config, db
from .databricks import query_arrow

log = logging.getLogger(__name__)

C = config.CATALOG

# yerel ad -> SQL
TABLES: dict[str, str] = {
    "opportunities": f"SELECT * FROM {C}.gold.opportunities",
    "bist_screen": f"SELECT * FROM {C}.gold.bist_screen",
    "us_screen": f"SELECT * EXCEPT (indices), array_join(indices, ', ') AS indices FROM {C}.gold.us_screen",
    "asset_returns": f"SELECT * FROM {C}.gold.asset_returns",
    "asset_monthly": f"SELECT * FROM {C}.gold.asset_monthly",
    "kasko_index": f"SELECT list_month, index_value, pairs FROM {C}.gold.kasko_index",
    "kasko_brand_retention": f"SELECT * FROM {C}.gold.kasko_brand_retention",
    "kasko_models": f"SELECT brand, model, model_year, age_years, value_try, chg_12m_nominal, chg_12m_real, chg_12m_usd, list_month FROM {C}.gold.kasko_models",
    "konut_il": f"SELECT * FROM {C}.gold.konut_il",
    "konut_kfe": f"SELECT * FROM {C}.gold.konut_kfe",
    "konut_satis": f"SELECT * FROM {C}.gold.konut_satis",
    "data_freshness": f"SELECT * FROM {C}.ops.data_freshness",
    "ingest_runs": f"SELECT * FROM {C}.ops.ingest_runs ORDER BY started_at DESC LIMIT 400",
    "bist_prices": (
        f"SELECT symbol, trade_date AS date, close, adj_close, traded_value, corporate_action_day "
        f"FROM {C}.silver.bist_equity_daily"
    ),
    "kap_fundamentals": f"SELECT * FROM {C}.silver.kap_fundamentals",
    "us_prices": f"SELECT ticker, date, close, adj_close, value_traded FROM {C}.silver.us_prices_daily",
    "us_fundamentals": f"SELECT * FROM {C}.gold.us_fundamentals",
    # SEC: yıllık (CY2023) akış kalemleri ve yıl sonu (CY2023Q4I) bilanço kalemleri
    "sec_annual": (
        f"SELECT ticker, concept, frame, max_by(value, filed) AS value FROM {C}.silver.sec_facts "
        "WHERE unit = 'USD' AND (frame RLIKE '^CY[0-9]{4}$' OR frame RLIKE '^CY[0-9]{4}Q4I$') "
        "AND concept IN ('Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax', "
        "'SalesRevenueNet', 'NetIncomeLoss', 'OperatingIncomeLoss', "
        "'NetCashProvidedByUsedInOperatingActivities', 'PaymentsToAcquirePropertyPlantAndEquipment', "
        "'StockholdersEquity', 'Assets', 'LongTermDebtNoncurrent', "
        "'CashAndCashEquivalentsAtCarryingValue') GROUP BY 1, 2, 3"
    ),
    "cpi": f"SELECT date, index_level FROM {C}.silver.cpi_monthly WHERE index_type = 'tufe'",
    "usdtry": f"SELECT date, mid FROM {C}.silver.fx_daily WHERE currency = 'USD'",
    "evds_latest": f"SELECT * FROM {C}.gold.evds_latest",
    "de_universe": f"SELECT * FROM {C}.silver.de_universe",
    "dax_annual": f"SELECT * FROM {C}.silver.dax_annual",
}

META_FILE = "_sync.json"
_lock = threading.Lock()


def read_meta() -> dict:
    path = config.DATA_DIR / META_FILE
    if path.exists():
        try:
            return json.loads(path.read_text())
        except ValueError:
            return {}
    return {}


def _write_meta(meta: dict) -> None:
    tmp = config.DATA_DIR / f"{META_FILE}.tmp"
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    tmp.replace(config.DATA_DIR / META_FILE)


def sync_all() -> dict:
    """Tüm tabloları indirir; hata veren tablo eski kopyasıyla kalır."""
    if not config.databricks_configured():
        return {"error": "Databricks bağlantısı tanımlı değil"}
    if not _lock.acquire(blocking=False):
        return {"error": "Senkron zaten çalışıyor"}
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        meta = read_meta()
        tables = meta.setdefault("tables", {})
        meta["started_at"] = datetime.now(UTC).isoformat()
        for name, sql in TABLES.items():
            t0 = time.monotonic()
            try:
                table = query_arrow(sql)
                tmp = config.DATA_DIR / f"{name}.parquet.tmp"
                pq.write_table(table, tmp, compression="zstd")
                tmp.replace(config.DATA_DIR / f"{name}.parquet")
                tables[name] = {
                    "rows": table.num_rows,
                    "synced_at": datetime.now(UTC).isoformat(),
                    "seconds": round(time.monotonic() - t0, 1),
                    "error": None,
                }
                log.info("senkron %s: %d satır", name, table.num_rows)
            except Exception as exc:  # tablo henüz yoksa ya da sorgu hatası
                log.warning("senkron %s başarısız: %s", name, exc)
                prev = tables.get(name, {})
                tables[name] = {**prev, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        meta["finished_at"] = datetime.now(UTC).isoformat()
        _write_meta(meta)
        db.reload()
        return meta
    finally:
        _lock.release()


RETRY_MINUTES = 15


def _due() -> bool:
    meta = read_meta()
    finished = meta.get("finished_at")
    if not finished:
        return True
    age_h = (datetime.now(UTC) - datetime.fromisoformat(finished)).total_seconds() / 3600
    had_errors = any(t.get("error") for t in meta.get("tables", {}).values())
    # Hatalı tablo varsa (ör. kimlik bilgisi yeni eklendi) kısa aralıkla yeniden dene
    return age_h >= (RETRY_MINUTES / 60 if had_errors else config.SYNC_INTERVAL_HOURS)


def start_background() -> None:
    def loop() -> None:
        first = True
        while True:
            try:
                meta = read_meta()
                failed = any(t.get("error") for t in meta.get("tables", {}).values())
                # Açılışta önceki senkron hatalıysa (ör. ortam değişkeni düzeltildi) hemen dene
                if _due() or (first and failed):
                    sync_all()
            except Exception:
                log.exception("senkron döngüsü")
            first = False
            time.sleep(300)

    threading.Thread(target=loop, name="sync", daemon=True).start()
