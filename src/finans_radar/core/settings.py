"""Uygulama ayarları: ortam değişkenleri ve .env dosyasından okunur."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_USER_AGENT = "finans-radar/0.1 (+https://github.com/okanberk-dev/finans-radar)"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Ham dosyaların yazılacağı yer
    ingest_sink: Literal["local", "volume"] = "local"
    local_raw_dir: Path = Path("data/raw")
    raw_volume_path: str = "/Volumes/finans/bronze/raw"

    # HTTP
    user_agent: str = DEFAULT_USER_AGENT
    http_timeout: float = 60.0

    # İsteğe bağlı anahtarlar: yoksa ilgili veri setleri atlanır
    evds_api_key: SecretStr | None = None
    massive_api_key: SecretStr | None = None
    # EODHD kişisel plan: BIST (ve ABD) gün sonu fiyatları
    eodhd_api_key: SecretStr | None = None
    # TÜİK Veri Portalı API anahtarı (SMS doğrulamalı, ücretsiz): konut satışları, yapı izinleri
    tuik_api_key: SecretStr | None = None
    # Tiingo ücretsiz hesap: ABD hisselerinin 1962'ye kadar günlük fiyatları (kişisel kullanım)
    tiingo_api_key: SecretStr | None = None
    # Tiingo: tek çalıştırmada en fazla kaç sembol (saatte 50 istek sınırı)
    tiingo_max_symbols: int = 240
    # Tiingo ücretsiz plan ayda 500 farklı sembol; site (anlık fiyat, portföy geçmişi) için pay
    tiingo_monthly_symbols: int = 400
    # FRED resmi API anahtarı (ücretsiz). Yoksa anahtarsız grafik CSV'si denenir; o adres Akamai
    # bot korumasıyla aralıklı 403 veriyor (ADR-041)
    fred_api_key: SecretStr | None = None
    # SEC, iletişim e-postası içeren bir User-Agent ister: "Ad Soyad eposta@ornek.com"
    sec_user_agent: str | None = None

    # Endekslerde olmayıp fiyatı izlenecek ABD sembolleri (kişisel portföy; yalnızca ortam
    # değişkeninde durur): "ABCD,WXYZ"
    watchlist_us: str = ""
    # KAP: tek çalıştırmada en fazla kaç finansal rapor indirilsin (backfill kademeli ilerler)
    kap_max_reports: int = 120
    # TSB kasko Excel'lerini HTTP yerine bu klasörden oku (arşiv kopyası için)
    tsb_local_dir: Path | None = None

    def has(self, name: str) -> bool:
        value = getattr(self, name, None)
        if isinstance(value, SecretStr):
            return bool(value.get_secret_value().strip())
        if isinstance(value, str):
            return bool(value.strip())
        return bool(value)


@lru_cache
def get_settings() -> Settings:
    return Settings()
