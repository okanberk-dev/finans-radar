# finans-radar: Claude Code talimatları

Kişisel ve ticari olmayan bir finans veri ve analiz platformu: BIST ve ABD hisseleri, Türkiye makro verileri, Türkiye konut ve otomobil fiyatları. Databricks Free Edition (yalnızca serverless) üzerinde bronze / silver / gold (medallion) mimarisi.

## Önce oku

- `docs/CLAUDE_CODE_PROMPT.md`: ana görev, fazlar, kabul kriterleri
- `docs/DATA_SOURCES.md`: kaynaklar, erişim yöntemi, limitler, kullanım koşulu notları
- `docs/DECISIONS.md`: alınmış kararlar (ADR). Yeni bir mimari karar alınca buraya ekle.
- `docs/PROGRESS.md`: her faz sonunda güncelle (yoksa oluştur)

## Komutlar

```bash
uv sync --all-extras                       # bağımlılıklar
uv run pytest                              # testler (ağa çıkmaz)
uv run ruff check . && uv run ruff format --check .
databricks auth login --host "$DATABRICKS_HOST"   # OAuth ile yerel giriş
databricks bundle validate -t dev
databricks bundle deploy -t dev
databricks bundle run -t dev <resource_key>
```

## Yapı

```
databricks.yml            Declarative Automation Bundle (eski adı Databricks Asset Bundles)
resources/                job, pipeline, dashboard tanımları (*.yml)
sql/00_setup.sql          katalog, şema ve volume kurulumu (workspace'te çalıştırıldı)
src/finans_radar/
  core/                   ayarlar, HTTP istemcisi, raw writer, manifest
  ingest/                 kaynak başına connector'lar + CLI
  transform/              Lakeflow pipeline kaynak kodu (bronze -> silver -> gold)
  analytics/              faktörler, skorlar, reel getiri, backtest
tests/                    pytest; fixture'lar tests/fixtures altında
.github/workflows/        CI ve zamanlanmış veri çekme
```

## Databricks hedefi

- Katalog `finans`. Şemalar: `bronze`, `silver`, `gold`, `ops`.
- Volume'lar: `finans.bronze.raw` (otomatik ham dosyalar), `finans.bronze.manual` (elle yüklenen CSV/Excel).
- Ham dosya yolu: `/Volumes/finans/bronze/raw/{source}/{dataset}/ingest_date=YYYY-MM-DD/{run_id}.parquet`

## Kurallar

1. **Repo public.** API anahtarı, token, e-posta, `.env`, ham veri, `*.parquet`, `*.xlsx`, `*.csv` veri dosyası asla commit edilmez. Gizli değerler yalnızca GitHub Actions secrets ve Databricks secret scope'ta durur.
2. **Free Edition sınırları:** yalnızca serverless; dış internet erişimi sınırlı alan adlarıyla kısıtlı; hesap başına en fazla 5 eşzamanlı job task; her türden 1 aktif Lakeflow pipeline; 1 SQL warehouse (2X-Small); günlük kota aşılırsa compute gün sonuna kadar kapanır. Artımlı yükle, gereksiz full refresh yapma.
3. **Veri çekme runner'dan bağımsızdır:** varsayılan olarak GitHub Actions'ta çalışır ve dosyaları Databricks SDK Files API ile volume'a yükler. Aynı kod ileride Databricks job olarak da çalışabilmeli.
4. **Idempotent ingestion:** aynı gün iki kez çalışınca veri çoğalmaz; backfill parametreyle yapılır.
5. **Unit testler ağa çıkmaz;** kayıtlı fixture kullanılır.
6. **Kullanım koşulları:** bir site için connector yazmadan önce robots.txt ve kullanım koşullarını kontrol et. Otomatik toplama yasaksa yazma, `docs/DATA_SOURCES.md`'ye not düş ve manuel import yolunu kullan. Rate limit ve açıklayıcı User-Agent zorunlu.
7. **Point-in-time doğruluk:** temel veriler yayın tarihine (KAP yayın zamanı, SEC `filed` tarihi) göre kullanılır. Geleceği gören (look-ahead) hesap yok; delist olmuş hisseler evrenden silinmez.
8. **TRY analizleri her zaman üç bazda:** nominal TL, TÜFE ile reel TL ve USD bazlı.
9. **API'leri ezberden yazma.** Kütüphane ve Databricks API'lerini Context7, resmi doküman veya `pip show` / kaynak koduyla doğrula. Databricks CLI 1.x sürümünde; Lakeflow, Genie Agent gibi adlar değişti.
10. **Yatırım tavsiyesi değildir.** Dashboard ve raporlarda bu not bulunur; çıktı "tarama sinyali" olarak adlandırılır.
11. Küçük ve anlamlı commit'ler. Her faz sonunda testler ve ruff yeşil olmalı, `docs/PROGRESS.md` güncellenmeli.
12. Şunlardan önce dur ve sor: ücretli servis veya anahtar gerektiren adım, kullanım koşulu belirsiz kaynak, katalog/şema/tablo silme, secret oluşturma.
