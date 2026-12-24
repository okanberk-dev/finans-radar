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
databricks.yml               Declarative Automation Bundle (dev ve prod hedefleri)
resources/                   pipeline.yml, jobs.yml (ve dashboard tanımları)
pipelines/finans_etl/
  finans_logic.py            dönüşüm mantığı (dekoratörsüz, yerelde test edilir)
  pipeline_env.py            katalog/volume ayarları, veri seti varlık kontrolü
  transformations/           bronze.py, silver.py, gold.py, ops.py (pipeline kaynakları)
sql/00_setup.sql             katalog, şema ve volume kurulumu (workspace'te çalıştırıldı)
src/finans_radar/
  core/                      ayarlar, HTTP istemcisi, sink'ler, tip sabitleme, maskeleme
  ingest/                    Connector arayüzü, runner, CLI; connectors/ altında kaynaklar
scripts/local_pipeline_check.py  pipeline mantığını yerel veride çalıştırır
web/app/                     site (FastAPI + DuckDB): main.py sayfalar, sync.py Databricks kopyası,
                             plain.py karne, glossary.py terim sözlüğü, sectors.py + payouts.py sektör ve temettü,
                             search.py şirket adıyla arama ve A-Z,
                             agenda.py yaklaşan önemli günler,
                             whatif.py + curves.py + scenario.py "Ya alsaydım?", moves.py + events.py
                             sert hareketler ve olaylar, backtest.py strateji testi
tests/                       pytest (ağsız); test_transforms.py yerel PySpark kullanır;
                             test_web_*.py siteyi tests/webdata.py sentetik verisiyle sınar
.github/workflows/           ci.yml, deploy.yml, ingest.yml
```

## Databricks hedefi

- Katalog `finans`. Şemalar: `bronze`, `silver`, `gold`, `ops`.
- Volume'lar: `finans.bronze.raw` (otomatik ham dosyalar), `finans.bronze.manual` (elle yüklenen CSV/Excel).
- Ham dosya yolu: `/Volumes/finans/bronze/raw/{source}/{dataset}/{anahtar}.parquet`; anahtar deterministiktir
  (`date=2026-12-17`, `release=202612R1`, `disclosure=1712832`, `snapshot=2026-12-18`).
- Çalıştırma kayıtları: `/Volumes/finans/bronze/raw/_manifests/{source}/{dataset}/{run_id}.json`
- Tablolar: `finans.bronze.{source}_{dataset}`, `finans.silver.*`, `finans.gold.*`, `finans.ops.*`

## Kurallar

1. **Repo public.** API anahtarı, token, e-posta, `.env`, ham veri, `*.parquet`, `*.xlsx`, `*.csv` veri dosyası asla commit edilmez. Gizli değerler yalnızca GitHub Actions secrets ve Databricks secret scope'ta durur.
2. **Free Edition sınırları:** yalnızca serverless; dış internet erişimi sınırlı alan adlarıyla kısıtlı; hesap başına en fazla 5 eşzamanlı job task; her türden 1 aktif Lakeflow pipeline; 1 SQL warehouse (2X-Small); günlük kota aşılırsa compute gün sonuna kadar kapanır. Artımlı yükle, gereksiz full refresh yapma.
3. **Veri çekme GitHub Actions'ta çalışır** (Free Edition serverless dış internete kapalı, bkz. ADR-002) ve dosyaları Databricks SDK Files API ile volume'a yükler.
4. **Idempotent ingestion:** aynı gün iki kez çalışınca veri çoğalmaz; backfill parametreyle yapılır.
5. **Unit testler ağa çıkmaz;** kayıtlı fixture kullanılır.
6. **Kullanım koşulları:** bir site için connector yazmadan önce robots.txt ve kullanım koşullarını kontrol et; bot korumasını aşan kod yazılmaz. Kararları `docs/DATA_SOURCES.md` ve `docs/DECISIONS.md`'ye yaz. Rate limit ve açıklayıcı User-Agent zorunlu.
7. **Point-in-time doğruluk:** temel veriler yayın tarihine (KAP yayın zamanı, SEC `filed` tarihi) göre kullanılır. Geleceği gören (look-ahead) hesap yok; delist olmuş hisseler evrenden silinmez.
8. **TRY analizleri her zaman üç bazda:** nominal TL, TÜFE ile reel TL ve USD bazlı.
9. **Pipeline kodu:** dönüşümler `finans_logic.py`'de; pipeline fonksiyonlarında action (first/collect) yok; ANSI modu için `to_date_safe` ve `div` kullan. Yeni mantığa `tests/test_transforms.py`'de test ekle.
10. **API'leri ezberden yazma.** Kütüphane ve Databricks API'lerini Context7, resmi doküman veya `pip show` / kaynak koduyla doğrula. Databricks CLI 1.x sürümünde; Lakeflow, Genie Agent gibi adlar değişti.
11. **Yatırım tavsiyesi değildir.** Dashboard ve raporlarda bu not bulunur; çıktı "tarama sinyali" olarak adlandırılır.
12. Küçük ve anlamlı commit'ler. Her faz sonunda testler ve ruff yeşil olmalı, `docs/PROGRESS.md` güncellenmeli.
13. Şunlardan önce dur ve sor: ücretli servis veya anahtar gerektiren adım, kullanım koşulu belirsiz kaynak, katalog/şema/tablo silme, secret oluşturma.
