"""Site ayarları (ortam değişkenleri, Coolify'da tanımlanır)."""

from __future__ import annotations

import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
DATABRICKS_HOST = os.environ.get("DATABRICKS_HOST", "").rstrip("/")
DATABRICKS_TOKEN = os.environ.get(
    "DATABRICKS_TOKEN", ""
).strip()  # yapıştırmada kalan boşluk/satır sonu
DATABRICKS_WAREHOUSE_ID = os.environ.get("DATABRICKS_WAREHOUSE_ID", "").strip()
CATALOG = os.environ.get("FINANS_CATALOG", "finans")
SYNC_INTERVAL_HOURS = float(os.environ.get("SYNC_INTERVAL_HOURS", "6"))
# DuckDB bellek sınırı (konteyner sınırının altında kalmalı; aşan sorgular diske taşar)
DUCKDB_MEMORY = os.environ.get("DUCKDB_MEMORY", "640MB")

# Site kişisel kullanım içindir (BIST verisi yeniden dağıtılamaz): parola zorunlu
SITE_USER = os.environ.get("SITE_USER", "").strip()
SITE_PASSWORD = os.environ.get("SITE_PASSWORD", "")
# İsteğe bağlı: oturum imza sırrı (yoksa /data/.session_secret içinde üretilir)
SESSION_SECRET = os.environ.get("SESSION_SECRET", "")

# Kişisel portföyün ilk içeriği (JSON); yalnızca /data/portfolio.json yoksa bir kez okunur.
# Pozisyonlar repoya yazılmaz, Coolify ortam değişkeninde ve kalıcı veri klasöründe durur.
PORTFOLIO_SEED = os.environ.get("PORTFOLIO_SEED", "")

DISCLAIMER = "Tarama ve analiz aracıdır, yatırım tavsiyesi değildir."
USER_AGENT = "finans-radar/0.1 (+https://github.com/okanberk-dev/finans-radar)"

# Seans içi ABD fiyatları (Tiingo IEX, ücretsiz plan; ADR-040)
TIINGO_API_KEY = os.environ.get("TIINGO_API_KEY", "").strip()
REALTIME_INTERVAL_MIN = float(os.environ.get("REALTIME_INTERVAL_MIN", "10"))
REALTIME_MONTHLY_MB = float(os.environ.get("REALTIME_MONTHLY_MB", "900"))
# Anahtar ingest'teki Tiingo geçmiş işiyle ortak (ADR-041). Ücretsiz plan: saatte 50, günde 1000
# istek, ayda 500 farklı sembol. Geçmiş işi saatte 40 istek ve ayda 400 sembol kullanır; site
# (anlık fiyat + portföy fiyat geçmişi) kalan payla sınırlanır.
REALTIME_MAX_PER_HOUR = int(os.environ.get("REALTIME_MAX_PER_HOUR", "10") or 0)
REALTIME_MAX_PER_DAY = int(os.environ.get("REALTIME_MAX_PER_DAY", "150") or 0)
REALTIME_MAX_SYMBOLS = int(os.environ.get("REALTIME_MAX_SYMBOLS", "80") or 0)
# Anlık fiyatı izlenen ABD listesinin başı (portföy ve Radar'dan sonra, sıralamadaki ilk N)
REALTIME_LIST_SYMBOLS = int(os.environ.get("REALTIME_LIST_SYMBOLS", "30") or 0)
# İsteğe bağlı: ingest'teki WATCHLIST_US ile aynı değer. Bu hisselerin detay sayfası veri yokken de
# açılır ve fiyat geçmişi eksikse Tiingo'dan tamamlanır.
WATCHLIST_US = os.environ.get("WATCHLIST_US", "")

# Claude ile tarama sinyali (ADR-040). Anahtar yalnızca Coolify ortam değişkenindedir.
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
# İstanbul gününe göre harcama tavanı (USD). 0 ya da boş: Claude'a hiç istek gönderilmez.
AI_DAILY_BUDGET_USD = float(os.environ.get("AI_DAILY_BUDGET_USD", "0") or 0)
# Claude'un incelediği pazarlar, virgülle ("abd", "bist"). Varsayılan yalnızca ABD: BIST
# (portföy ve BIST 100) repo sahibinin kararıyla şimdilik kapalı (ADR-040, 2026-12-21).
AI_MARKETS = tuple(
    m
    for m in (x.strip().lower() for x in os.environ.get("AI_MARKETS", "abd").split(","))
    if m in ("abd", "bist")
)
# ABD adaylarının (portföy dışı) listelendiği borsa, Nasdaq sembol dizinindeki adıyla
# (NASDAQ, NYSE, ...). Boş: bütün ABD evreni. Portföy ve izleme listesi bundan etkilenmez.
AI_CANDIDATE_EXCHANGE = os.environ.get("AI_CANDIDATE_EXCHANGE", "NASDAQ").strip().upper()
# Günlük işte "AL adayı ilk 20"ye yeni girenlerden en fazla bu kadarı incelenir
AI_MAX_CANDIDATES = int(os.environ.get("AI_MAX_CANDIDATES", "5") or 0)
# Seans içi tetik seviyesi aşılınca yapılan yeniden değerlendirmenin günlük sınırı
AI_MAX_RELOOKS = int(os.environ.get("AI_MAX_RELOOKS", "2") or 0)


def databricks_configured() -> bool:
    return bool(DATABRICKS_HOST and DATABRICKS_TOKEN and DATABRICKS_WAREHOUSE_ID)
