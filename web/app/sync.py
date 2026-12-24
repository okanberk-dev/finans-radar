"""Databricks gold/silver tablolarını yerel Parquet dosyalarına senkronlar.

Sayfalar yalnızca yerel kopyayı okur; Databricks SQL ambarı sayfa açılışlarında uyanmaz
(Free Edition günlük kotası). Senkron arka planda SYNC_INTERVAL_HOURS'ta bir çalışır.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import UTC, datetime

import pyarrow as pa
import pyarrow.parquet as pq

from . import analytics, backtest, config, db
from .databricks import NeedsSplit, is_missing_column, is_missing_table, query_arrow

log = logging.getLogger(__name__)

C = config.CATALOG

# Büyük sonuçlar tek parçaya sığacak şekilde bu anahtarın özetine göre bölünür
SPLIT_KEYS = {
    "bist_prices": "symbol",
    "us_prices": "ticker",
    "sec_annual": "ticker",
    "sec_pit": "ticker",
    "kap_news": "symbol",
    "sec_filings": "ticker",
    "kasko_models": "brand",
}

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
        # Satışını başka adla bildirenler: aracı kurum, elektrik şirketi, banka ve fonlar (ADR-047)
        "'RevenueFromContractWithCustomerIncludingAssessedTax', 'RevenuesNetOfInterestExpense', "
        "'RegulatedAndUnregulatedOperatingRevenue', 'InterestAndDividendIncomeOperating', "
        "'InterestIncomeOperating', 'GrossInvestmentIncomeOperating', "
        "'StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest', "
        "'NetCashProvidedByUsedInOperatingActivities', 'PaymentsToAcquirePropertyPlantAndEquipment', "
        "'StockholdersEquity', 'Assets', 'LongTermDebtNoncurrent', "
        "'CashAndCashEquivalentsAtCarryingValue', "
        # IFRS ile raporlayan 20-F şirketleri (ADR-041)
        "'Revenue', 'RevenueFromContractsWithCustomers', 'ProfitLossFromOperatingActivities', "
        "'ProfitLossAttributableToOwnersOfParent', 'ProfitLoss', "
        "'CashFlowsFromUsedInOperatingActivities', "
        "'PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities', "
        "'EquityAttributableToOwnersOfParent', 'Equity', 'CashAndCashEquivalents', "
        "'NoncurrentPortionOfNoncurrentBorrowings') GROUP BY 1, 2, 3"
    ),
    # SEC: her değer verildiği başvurunun `filed` günüyle (point-in-time). Aynı dönemin sonradan
    # düzeltilmiş değeri ayrı satırdır; strateji testi bir günde yalnızca o güne kadar verilmiş
    # değerleri kullanır (ADR-042 Değişiklik 2, `karlilik` ABD). Yıllık akışlar (340-390 gün) ve
    # dönem sonu varlıklar. Brüt kârı da satış maliyeti de bilinmeyen şirkete sinyal çıkmaz; öteki
    # ~5.000 ABD şirketinde bu kalemler bilerek indirilmez, stratejinin kapsamı aynı kalır (ADR-047).
    "sec_pit": (
        f"SELECT ticker, concept, `start`, `end`, max(value) AS value, filed, "
        f"max(form) AS form FROM {C}.silver.sec_facts "
        "WHERE unit = 'USD' AND ticker IS NOT NULL AND filed IS NOT NULL AND ("
        "(concept = 'Assets' AND `start` IS NULL) OR (duration_days BETWEEN 340 AND 390 AND "
        "concept IN ('GrossProfit', 'Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax', "
        "'SalesRevenueNet', 'CostOfRevenue', 'Revenue', 'RevenueFromContractsWithCustomers'))) "
        f"AND cik IN (SELECT cik FROM {C}.silver.sec_facts "
        "WHERE concept IN ('GrossProfit', 'CostOfRevenue')) "
        "GROUP BY ticker, concept, `start`, `end`, filed"
    ),
    "cpi": f"SELECT date, index_level FROM {C}.silver.cpi_monthly WHERE index_type = 'tufe'",
    "usdtry": f"SELECT date, mid FROM {C}.silver.fx_daily WHERE currency = 'USD'",
    # TL faizi vekili için (TLREF öncesi dönem): TCMB gecelik ve politika faizi
    "policy_rates": f"SELECT date, rate_type, borrowing, lending FROM {C}.silver.policy_rates",
    "evds_latest": f"SELECT * FROM {C}.gold.evds_latest",
    # Son 400 günün bölünmeleri: detay sayfasında not ve Veri sayfasında 2026 bölünmeleri
    # denetimi (hisse başı SEC değerleri bölünmeye göre düzeltilir, ADR-041)
    "us_splits": (
        f"SELECT ticker, execution_date, ratio FROM {C}.silver.us_splits "
        "WHERE execution_date >= date_sub(current_date(), 400)"
    ),
    # Ad: taramada olmayan portföy hisselerinin şirket adı ve sembol doğrulaması (ADR-041)
    "us_exchange": f"SELECT symbol, exchange, name FROM {C}.silver.us_listings",
    # Claude sinyallerinin ileriye dönük isabeti için ölçüt (ADR-040): S&P 500 fiyat endeksi
    "sp500_daily": (
        f"SELECT date, value AS close FROM {C}.silver.fred_series "
        "WHERE series_id = 'SP500' AND value IS NOT NULL"
    ),
    "de_universe": f"SELECT * FROM {C}.silver.de_universe",
    "dax_annual": f"SELECT * FROM {C}.silver.dax_annual",
    # Haber akışı: KAP bildirimleri ve SEC başvuruları
    "kap_news": (
        f"SELECT disclosure_index, publish_ts, symbol, company, subject, summary, "
        f"disclosure_class, disclosure_type, disclosure_category, is_late, url "
        f"FROM {C}.silver.kap_disclosures"
    ),
    # Finansal rapor takvimi: hisse ve dönem başına ilk yayım zamanı, içerik indirilmeden bütün
    # şirketler (bilanço sonrası kayma stratejisi, ADR-043)
    "kap_report_dates": (
        f"SELECT symbol, year, period, min(first_publish_ts) AS publish_ts, "
        f"count(DISTINCT disclosure_index) AS filings "
        f"FROM {C}.silver.kap_report_dates GROUP BY symbol, year, period"
    ),
    # Endeks bileşenleri, son gün: sektör, düzenli temettü ve katılım uygunluğu buradan (ADR-044)
    "bist_index_members": (
        f"SELECT symbol, index_code, date FROM {C}.silver.bist_index_members "
        f"WHERE date = (SELECT max(date) FROM {C}.silver.bist_index_members)"
    ),
    # Temettü, bedelsiz ve bedelli günleri: bültenin işareti ve o günün düzeltme oranı (ADR-045)
    "bist_actions": (
        f"SELECT symbol, trade_date AS date, corporate_action AS code, adj_ratio AS ratio "
        f"FROM {C}.silver.bist_equity_daily WHERE corporate_action IS NOT NULL"
    ),
    "sec_filings": (
        f"SELECT ticker, form, filing_date, report_date, accepted_ts, items, description, url "
        f"FROM {C}.silver.sec_filings"
    ),
}

# Databricks'te henüz olmayan tablo için Veri durumu sayfasındaki açıklama (ADR-041)
MISSING_NOTES: dict[str, str] = {
    "kap_news": (
        "KAP bildirimleri (kap.disclosures) volume'a ilk kez yüklendikten sonraki pipeline "
        "çalışmasında üretilir. 18-21 Aralık'ta veri çekme durduğu için hiç yüklenmemişti; "
        "çalıştırıcı 21 Aralık'ta ilk ayı yükledi, 2019'dan geçmiş istek dosyasıyla doluyor."
    ),
    "kap_report_dates": (
        "KAP finansal rapor takvimi (kap.report_dates, ADR-043) istek dosyasıyla 2009'dan "
        "indirilir; ilk pipeline çalışmasından sonra gelir. Gelene kadar BIST bilanço sonrası "
        "kayma stratejisi yalnızca içeriği indirilmiş raporları görür."
    ),
    "bist_index_members": (
        "Borsa İstanbul endeks bileşenleri (bist.index_members) günlük işle gelir; hisselerin "
        "sektörü, temettü düzeni ve katılım uygunluğu bu tablodan okunur (ADR-044)."
    ),
    "bist_actions": (
        "Temettü ve bedelsiz günleri (borsanın günlük bülteninden) pipeline'ın ADR-045 sürümünün "
        "ilk çalışmasından sonra gelir. Gelene kadar BIST getirileri temettüleri içermez."
    ),
    "sec_filings": (
        "SEC başvuruları çalıştırıcıda SEC_USER_AGENT (ad ve e-posta) tanımlıyken günlük işte "
        "çekilir; değer boşken sec.filings atlanıyordu. Ayar eklendikten sonra çalıştırıcı "
        "yeniden başlatılınca ilk günlük işte gelir."
    ),
    "sp500_daily": "FRED SP500 serisi için çalıştırıcıda FRED_API_KEY gerekir (ADR-041).",
    "us_splits": (
        "Bölünme tablosu (silver.us_splits) pipeline'ın ADR-041 sürümüyle gelir; Massive bölünme "
        "ya da Tiingo geçmiş verisi yüklendikten sonraki ilk çalışmada üretilir."
    ),
}
# Eksik tablolar yalnızca kendileri için bu aralıkla yeniden denenir (tam senkron beklenmez)
MISSING_RETRY_HOURS = 1.0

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


MAX_PARTS = 256


def _download(name: str, sql: str) -> int:
    """Tabloyu indirip Parquet olarak yazar; büyükse anahtara göre bölerek indirir."""
    tmp = config.DATA_DIR / f"{name}.parquet.tmp"
    try:
        table = query_arrow(sql)
        pq.write_table(table, tmp, compression="zstd")
        tmp.replace(config.DATA_DIR / f"{name}.parquet")
        return table.num_rows
    except NeedsSplit as exc:
        key = SPLIT_KEYS.get(name)
        if not key:
            raise
        parts = max(2, exc.chunks * 2)
    while parts <= MAX_PARTS:
        try:
            rows = _download_parts(sql, key, parts, tmp)
            tmp.replace(config.DATA_DIR / f"{name}.parquet")
            log.info("senkron %s: %d parçada indirildi", name, parts)
            return rows
        except NeedsSplit:
            parts *= 2
    raise RuntimeError(f"{name}: {MAX_PARTS} parçaya bölünce de sığmadı")


def _download_parts(sql: str, key: str, parts: int, tmp) -> int:  # type: ignore[no-untyped-def]
    writer: pq.ParquetWriter | None = None
    schema: pa.Schema | None = None
    rows = 0
    try:
        for i in range(parts):
            part = query_arrow(f"SELECT * FROM ({sql}) WHERE pmod(hash({key}), {parts}) = {i}")
            if part.num_rows == 0:
                continue
            if writer is None:
                schema = part.schema
                writer = pq.ParquetWriter(tmp, schema, compression="zstd")
            writer.write_table(part.cast(schema))
            rows += part.num_rows
    finally:
        if writer is not None:
            writer.close()
    if writer is None:  # hiç satır yok
        pq.write_table(query_arrow(f"SELECT * FROM ({sql}) LIMIT 0"), tmp)
    return rows


def build_local() -> None:
    """Yerel kopyadan türetilen tablolar: piyasa sepetleri ve strateji testi (Databricks'e gitmez)."""
    for step in (analytics.build_derived, backtest.build):
        try:
            step()
            db.reload()
        except Exception:
            log.exception("türetilmiş tablolar: %s", step.__module__)
    spawn_strategies()


def spawn_strategies(only_stale: bool = False) -> None:
    """Strateji sinyalleri (ADR-042) ayrı süreçte: kendi bellek sınırı, site isteği beklemez."""
    try:
        from .strategies import build as strategy_build

        if os.environ.get("STRATEGY_BUILD", "1").strip() in ("0", "false", "hayir"):
            return
        if not only_stale or strategy_build.stale():
            strategy_build.spawn()
    except Exception:
        log.exception("strateji derleyicisi başlatılamadı")


def sync_all(names: list[str] | None = None) -> dict:
    """Tüm tabloları (ya da yalnızca `names`) indirir; hata veren tablo eski kopyasıyla kalır."""
    if not config.databricks_configured():
        return {"error": "Databricks bağlantısı tanımlı değil"}
    if not _lock.acquire(blocking=False):
        return {"error": "Senkron zaten çalışıyor"}
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        meta = read_meta()
        tables = meta.setdefault("tables", {})
        partial = names is not None
        if partial:
            meta["missing_checked_at"] = datetime.now(UTC).isoformat()
        else:
            meta["started_at"] = datetime.now(UTC).isoformat()
        for name, sql in TABLES.items():
            if partial and name not in names:
                continue
            t0 = time.monotonic()
            try:
                rows = _download(name, sql)
                tables[name] = {
                    "rows": rows,
                    "synced_at": datetime.now(UTC).isoformat(),
                    "seconds": round(time.monotonic() - t0, 1),
                    "error": None,
                }
                log.info("senkron %s: %d satır", name, rows)
            except Exception as exc:
                # Yeni sütunu bekleyen tablo (bist_actions) da pipeline çalışana kadar "henüz yok" sayılır
                if is_missing_table(exc) or (name in MISSING_NOTES and is_missing_column(exc)):
                    # Tablo pipeline'da henüz üretilmedi: hata sayılmaz; missing_due saatte bir yalnızca
                    # eksik tabloları yeniden dener
                    tables[name] = {**tables.get(name, {}), "error": None, "missing": True}
                    log.info("senkron %s: tablo henüz yok", name)
                    continue
                log.warning("senkron %s başarısız: %s", name, exc)
                prev = tables.get(name, {})
                tables[name] = {**prev, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        if partial:
            # Eksik tablo denemesi: bir tablo geldiyse yeniden yüklenir ve stratejiler yeniden
            # derlenir (ör. karlilik ABD için sec_pit); piyasa sepetleri tam senkronu bekler
            arrived = [n for n in names if (t := tables.get(n)) and _present(t)]
            if arrived:
                db.reload()
            _write_meta(meta)
            if arrived:
                spawn_strategies(only_stale=True)
            return meta
        db.reload()
        build_local()
        failed = sorted(n for n, t in tables.items() if t.get("error"))
        # Aynı tablolar üst üste hata veriyorsa kısa aralıklı denemeyi bırak (Free Edition kotası)
        meta["error_streak"] = meta.get("error_streak", 0) + 1 if failed else 0
        meta["finished_at"] = datetime.now(UTC).isoformat()
        _write_meta(meta)
        return meta
    finally:
        _lock.release()


RETRY_MINUTES = 15
MAX_QUICK_RETRIES = 4


def retry_hours(meta: dict) -> float:
    """Bir sonraki senkrona kadar beklenecek süre (saat).

    Hatalı tablo varsa (ör. kimlik bilgisi yeni eklendi) kısa aralıkla yeniden denenir; ama
    hata kalıcıysa her 15 dakikada ambarı uyandırmak günlük kotayı tüketir. Bu yüzden art arda
    en çok ``MAX_QUICK_RETRIES`` kısa deneme yapılır, sonra olağan aralığa dönülür.
    """
    had_errors = any(t.get("error") for t in meta.get("tables", {}).values())
    if had_errors and meta.get("error_streak", 0) <= MAX_QUICK_RETRIES:
        return RETRY_MINUTES / 60
    return float(config.SYNC_INTERVAL_HOURS)


def _present(entry: dict) -> bool:
    return not entry.get("missing") and not entry.get("error")


def missing_due(meta: dict, now: datetime | None = None) -> list[str]:
    """Databricks'te henüz olmayan tablolar, son denemeden MISSING_RETRY_HOURS geçtiyse.

    Tam senkron SYNC_INTERVAL_HOURS'ta bir; pipeline yeni bir tablo üretince (ör. kap_news)
    sitenin onu görmesi saatler sürmesin. Yalnızca eksik tablolar sorgulanır. Yeni sürümün
    eklediği ve hiç denenmemiş tablo beklemeden istenir (21.12.2026: sec_pit sonraki tam
    senkronu saatlerce bekledi, ADR-043)."""
    tables = meta.get("tables", {})
    if not tables:
        return []  # ilk tam senkron henüz yapılmadı
    new = [n for n in TABLES if n not in tables]
    if new:
        return new
    names = [n for n, t in tables.items() if t.get("missing") and n in TABLES]
    if not names:
        return []
    now = now or datetime.now(UTC)
    last = meta.get("missing_checked_at") or meta.get("finished_at")
    if last and (now - datetime.fromisoformat(last)).total_seconds() < MISSING_RETRY_HOURS * 3600:
        return []
    return names


def _due() -> bool:
    meta = read_meta()
    finished = meta.get("finished_at")
    if not finished:
        return True
    age_h = (datetime.now(UTC) - datetime.fromisoformat(finished)).total_seconds() / 3600
    return age_h >= retry_hours(meta)


def start_background() -> None:
    def loop() -> None:
        first = True
        while True:
            try:
                # Yeni sürüm yeni bir türetilmiş tablo getirdiyse bir sonraki senkronu beklemeden kur
                if first and db.has("bist_prices") and backtest.stale():
                    build_local()
                elif first and db.has("bist_prices"):
                    spawn_strategies(only_stale=True)
                meta = read_meta()
                failed = any(t.get("error") for t in meta.get("tables", {}).values())
                # Açılışta önceki senkron hatalıysa (ör. ortam değişkeni düzeltildi) hemen dene
                if _due() or (first and failed):
                    sync_all()
                elif names := missing_due(meta):
                    sync_all(names)
            except Exception:
                log.exception("senkron döngüsü")
            first = False
            time.sleep(300)

    threading.Thread(target=loop, name="sync", daemon=True).start()
