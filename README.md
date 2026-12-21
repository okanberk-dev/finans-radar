# finans-radar

BIST ve ABD hisseleri, Türkiye makro verileri, konut ve otomobil fiyatları için Databricks
üzerinde çalışan kişisel veri ve analiz platformu.

> Bu bir tarama ve analiz aracıdır, yatırım tavsiyesi değildir.

## Ne yapıyor

| Alan | Veri | Analiz (gold tabloları) |
|---|---|---|
| BIST | Borsa İstanbul günlük bülteni (1998'den tüm hisseler), endeksler, KAP finansal raporları | `bist_features`, `bist_screen`: değer, kalite, reel büyüme, momentum, risk skorları; Piotroski F-skoru |
| ABD | Massive gün sonu fiyatları, SEC XBRL finansalları, S&P 500 + Nasdaq-100 evreni, FRED | `us_features`, `us_fundamentals`, `us_screen` |
| Makro | TCMB kurları, TÜFE/ÜFE, politika faizi, TLREF, altın (Kıymetli Madenler Piyasası) | `asset_monthly`, `asset_returns`: nominal TL, reel TL ve USD getiri |
| Konut | TCMB konut fiyat ve kira endeksleri (EVDS) | `evds_latest`, varlık karşılaştırmasında "Konut (KFE)" |
| Otomobil | TSB kasko değer listesi (2020'den, model ve model yılı bazında) | `kasko_index`, `kasko_models`, `kasko_brand_retention` |
| Özet | | `opportunities`: likit hisselerde en yüksek skorlu 30'ar hisse ve gerekçeleri |

## Mimari

```mermaid
flowchart LR
  subgraph Kaynaklar
    BIST[Borsa İstanbul dosyaları]
    TCMB[TCMB]
    KAP[KAP]
    TSB[TSB kasko]
    US[SEC / Massive / FRED / Wikipedia]
    EVDS[EVDS]
  end
  Kaynaklar --> GA[GitHub Actions<br/>finans-ingest]
  GA -->|Files API| RAW[(finans.bronze.raw<br/>volume)]
  RAW --> P[Lakeflow pipeline<br/>finans-radar-etl]
  P --> B[(bronze)] --> S[(silver)] --> G[(gold)]
  P --> O[(ops)]
  G --> D[Dashboard / Genie]
```

- Free Edition serverless dış internete kapalı olduğu için veri GitHub Actions'ta çekilir (`docs/DECISIONS.md`, ADR-002).
- Zamanlama (`.github/workflows/ingest.yml`): hafta içi 18:45 TSİ Türkiye verisi, 08:30 TSİ ABD gün sonu, pazar haftalık, ayın 4'ü aylık. Her çalıştırmadan sonra pipeline güncellenir.
- `main` dalına push edilen bundle değişiklikleri `deploy.yml` ile Databricks'e kurulur.

## Kurulum

### GitHub secret'ları (Settings → Secrets and variables → Actions)

| Secret | Gerekli mi | Ne için |
|---|---|---|
| `DATABRICKS_TOKEN` | **Evet** | Databricks → Settings → Developer → Access tokens. Ömrü açıkça seç. |
| `EVDS_API_KEY` | Önerilir | evds3.tcmb.gov.tr → üye ol → Benim Sayfam → API anahtarı (konut ve kira endeksleri) |
| `MASSIVE_API_KEY` | Önerilir | massive.com ücretsiz plan (ABD fiyatları) |
| `SEC_USER_AGENT` | Önerilir | "Ad Soyad eposta@ornek.com" (SEC finansalları) |
| `EODHD_API_KEY` | İsteğe bağlı | Ücretli lisanslı BIST fiyatları |

Eksik anahtarlı veri setleri atlanır, sistem geri kalanıyla çalışır.

### İlk kurulum ve geçmiş verinin yüklenmesi

1. Actions → **Databricks deploy** → Run workflow (pipeline ve job kurulur).
2. Actions → **Veri çekme** → Run workflow, `targets` ve `backfill` ile geçmişi doldur:
   - `tsb` (1 Ocak 2027'den önce!)
   - `bist.equity_daily bist.gold_daily tcmb.fx_daily`
   - `kap.financial_reports` (günde en fazla 120 rapor; birkaç gün sürer)
   - `fred massive evds sec wikipedia`
3. Sonra zamanlanmış çalıştırmalar kendiliğinden devam eder.

### Yerel geliştirme

```bash
cp .env.example .env
pip install -e ".[dev]"          # veya: uv sync --all-extras
pytest -q                        # ağsız testler (PySpark için Java 17+)
finans-ingest list               # kaynaklar ve veri setleri
finans-ingest run bist.equity_daily --start 2026-12-01   # data/raw altına yazar
LOCAL_RAW_DIR=data/raw python scripts/local_pipeline_check.py   # pipeline mantığını yerelde çalıştır
```

## Dokümanlar

- `docs/DATA_SOURCES.md`: kaynaklar, anahtarlar, kullanılmayan kaynaklar ve nedenleri
- `docs/DECISIONS.md`: mimari kararlar
- `docs/PROGRESS.md`: durum
- `docs/CLAUDE_CODE_PROMPT.md`: ilk görev tanımı

## Web sitesi

`web/` klasörü kişisel kullanım için parola korumalı bir site içerir (FastAPI + DuckDB, Coolify'da kişisel bir alan adında). Ortam değişkenleri: `DATABRICKS_HOST`, `DATABRICKS_TOKEN`, `DATABRICKS_WAREHOUSE_ID`, `SITE_USER`, `SITE_PASSWORD`, `SESSION_SECRET`, `SYNC_INTERVAL_HOURS`, `DUCKDB_MEMORY`.

| Sayfa | Ne gösterir |
|---|---|
| Radar, BIST ve ABD tarama | Skorlar, gerekçeler ve uyarılar; hisse detayı (düzeltilmiş fiyat; nominal, reel, dolar getiriler; bilanço geçmişi; değerleme geçmişi) |
| Ya alsaydım? (`/senaryo`) | Geçmişte yapılan tek seferlik ya da düzenli yatırımın bugünkü değeri; aynı paranın dolar, altın, faiz, piyasa, konut ve otomobildeki karşılığı; başlangıç tarihine göre şans payı |
| Hareketler (`/hareketler`) | En çok yükselen ve düşenler; piyasanın en sert günleri ve kaynaklı açıklamaları; hisse sayfalarında sert günlerin KAP/SEC bildirimleri |
| Strateji testi (`/strateji`) | Momentum, düşük oynaklık, değer ve dip avcılığı sepetleri; işlem maliyeti ve enflasyon sonrası, geleceği görmeden |
| Krizler, Varlıklar, Konut, Otomobil, Haberler, Rehber, Veri | Kriz dönemleri, varlık sınıfı karşılaştırmaları, resmi endeksler, kavram açıklamaları, veri sağlığı |

Yöntem ve sınırlar: `docs/DECISIONS.md` ADR-016 – ADR-025. Sitenin testleri sentetik veriyle çalışır (`tests/webdata.py`); yerelde açmak için boş olmayan bir `DATA_DIR` (Parquet tabloları) ve `SITE_USER` / `SITE_PASSWORD` / `SESSION_SECRET` vererek `uvicorn app.main:app --app-dir web` yeterlidir. Veri dosyaları repoya konmaz.
