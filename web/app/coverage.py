"""Veri kapsamı: site kopyasındaki her tablonun ilk ve son tarihi, satır ve varlık sayısı.

"Elimde hangi dönem var, ne kadar güncel?" sorusunun cevabı. /veri sayfasında gösterilir;
sunucuda `python -m app.coverage` ile metin olarak da yazdırılabilir.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from . import config, db

# Tablo -> (okunur ad, tarih sütunu, varlık sütunu). Listede olmayan tablolar için
# sütunlar adlarına bakılarak tahmin edilir.
KNOWN: dict[str, tuple[str, str | None, str | None]] = {
    "bist_prices": ("BIST hisse fiyatları (günlük)", "date", "symbol"),
    "us_prices": ("ABD hisse fiyatları (günlük)", "date", "ticker"),
    "usdtry": ("USD/TRY kuru (günlük)", "date", None),
    "cpi": ("TÜFE endeksi (aylık)", "date", None),
    "policy_rates": ("TCMB faizleri", "date", "rate_type"),
    "kap_fundamentals": ("BIST bilançoları (KAP)", "report_end", "symbol"),
    "kap_news": ("KAP bildirimleri", "publish_ts", "symbol"),
    "kap_report_dates": ("KAP bilanço takvimi", "publish_ts", "symbol"),
    "sec_filings": ("SEC başvuruları", "filing_date", "ticker"),
    "sec_annual": ("SEC yıllık kalemler", None, "ticker"),
    "us_fundamentals": ("ABD temel veriler (son)", None, "ticker"),
    "bist_screen": ("BIST tarama (bugün)", "trade_date", "symbol"),
    "bist_index_members": ("BIST endeks bileşenleri (sektör, temettü)", "date", "symbol"),
    "bist_actions": ("BIST temettü ve bedelsiz günleri", "date", "symbol"),
    "us_screen": ("ABD tarama (bugün)", "date", "ticker"),
    "opportunities": ("Öne çıkanlar listesi", None, "symbol"),
    "asset_returns": ("Varlık getirileri", "month", "asset"),
    "asset_monthly": ("Varlık aylık değerleri", "month", "asset"),
    "kasko_index": ("Kasko endeksi (aylık)", "list_month", None),
    "kasko_models": ("Kasko değerleri (model)", "list_month", "brand"),
    "kasko_brand_retention": ("Kasko marka değer koruma", None, "brand"),
    "konut_kfe": ("Konut fiyat endeksi", None, None),
    "konut_il": ("Konut il verileri", None, None),
    "konut_satis": ("Konut satışları (TÜİK)", None, None),
    "evds_latest": ("EVDS son değerler", None, None),
    "bist_ew": ("BIST piyasa vekili (türetilmiş)", "date", None),
    "us_ew": ("ABD piyasa vekili (türetilmiş)", "date", None),
    "sp500_daily": ("S&P 500 endeksi (FRED, günlük)", "date", None),
    "bt_monthly": ("Strateji testi (türetilmiş)", "month", "strategy"),
    "dax_annual": ("DAX yıllık kapanış", None, None),
}

DATE_CANDIDATES = (
    "date",
    "trade_date",
    "month",
    "list_month",
    "period",
    "report_end",
    "publish_ts",
    "filing_date",
    "year",
    "started_at",
)
ENTITY_CANDIDATES = ("symbol", "ticker", "brand", "asset", "series_id", "province", "il", "region")
SKIP = {"data_freshness", "ingest_runs", "bt_holdings", "de_universe", "us_exchange"}

_cache: dict[str, Any] = {}


def _pick(columns: set[str], preferred: str | None, candidates: tuple[str, ...]) -> str | None:
    if preferred and preferred in columns:
        return preferred
    return next((c for c in candidates if c in columns), None)


def _as_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, int) and 1800 < value < 2200:
        return date(value, 12, 31)
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def table_names() -> list[str]:
    return sorted(p.stem for p in config.DATA_DIR.glob("*.parquet") if p.stem not in SKIP)


def compute(today: date | None = None) -> list[dict[str, Any]]:
    """Her tablo için kapsam satırı; veri yeniden yüklenene kadar önbellekte tutulur."""
    today = today or date.today()
    key = f"{db.generation()}:{today}"
    if _cache.get("key") == key:
        return _cache["rows"]
    out = []
    for name in table_names():
        label, date_pref, entity_pref = KNOWN.get(name, (name, None, None))
        cols = db.columns(name)
        dcol = _pick(cols, date_pref, DATE_CANDIDATES)
        ecol = _pick(cols, entity_pref, ENTITY_CANDIDATES)
        parts = ["count(*) AS n"]
        if dcol:
            parts += [f"min({dcol}) AS first", f"max({dcol}) AS last"]
        if ecol:
            parts.append(f"count(DISTINCT {ecol}) AS entities")
        try:
            r = db.one(f"SELECT {', '.join(parts)} FROM {name}") or {}
        except Exception as exc:  # bozuk ya da yarım dosya sayfayı düşürmesin
            out.append({"name": name, "label": label, "error": f"{type(exc).__name__}"})
            continue
        last = _as_date(r.get("last"))
        out.append(
            {
                "name": name,
                "label": label,
                "rows": r.get("n"),
                "date_col": dcol,
                "first": _as_date(r.get("first")),
                "last": last,
                "entity_col": ecol,
                "entities": r.get("entities"),
                "days_old": (today - last).days if last else None,
            }
        )
    _cache.update(key=key, rows=out)
    return out


def yearly_depth(table: str, date_col: str, entity_col: str) -> list[dict[str, Any]]:
    """Yıl başına varlık ve gün sayısı (ör. hangi yıllarda kaç hissenin fiyatı var)."""
    if not db.has(table) or not {date_col, entity_col} <= db.columns(table):
        return []
    return db.rows(
        f"SELECT year({date_col}) AS year, count(DISTINCT {entity_col}) AS entities, "
        f"count(DISTINCT {date_col}) AS days FROM {table} WHERE {date_col} IS NOT NULL "
        "GROUP BY 1 ORDER BY 1"
    )


def main() -> None:
    db.reload()
    for row in compute():
        if row.get("error"):
            print(f"{row['name']:24s} HATA {row['error']}")
            continue
        first, last = str(row["first"] or ""), str(row["last"] or "")
        span = f"{first:>10} → {last:>10}" if row["date_col"] else " " * 23
        ent = f"{row['entities']} {row['entity_col']}" if row.get("entity_col") else ""
        old = f"{row['days_old']} gün önce" if row["days_old"] is not None else ""
        print(f"{row['name']:24s} {row['rows']:>10,} satır  {span}  {old:>12}  {ent}")
    for table, dcol, ecol in (
        ("bist_prices", "date", "symbol"),
        ("us_prices", "date", "ticker"),
        ("kap_fundamentals", "report_end", "symbol"),
        ("kap_news", "publish_ts", "symbol"),
    ):
        depth = yearly_depth(table, dcol, ecol)
        if depth:
            print(
                f"\n{table} yıllara göre: "
                + ", ".join(f"{d['year']}:{d['entities']}/{d['days']}g" for d in depth)
            )


if __name__ == "__main__":
    main()
