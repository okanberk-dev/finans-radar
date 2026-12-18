# Mimari kararlar (ADR)

Yeni bir karar alındığında en alta ekle: bağlam, karar, sonuçlar.

## ADR-001: Databricks Free Edition (2026-12-18)

**Bağlam:** Kişisel, ticari olmayan proje.
**Karar:** Databricks Free Edition. Workspace: `https://dbc-4bc93b36-5be8.cloud.databricks.com`.
**Sonuçlar:** Yalnızca serverless; günlük kota; her türden 1 aktif Lakeflow pipeline; en fazla 5 eşzamanlı job task; 1 adet 2X-Small SQL warehouse. Databricks Free Edition verileriyle model eğitebilir: workspace'e kişisel veri konmaz.

## ADR-002: Veri çekme GitHub Actions'ta (2026-12-18, test edildi)

**Bağlam:** Serverless notebook'tan yapılan erişim testinde yalnızca PyPI, GitHub ve FRED'e ulaşılabildi; EVDS, TCMB, KAP, SEC, Borsa İstanbul, TSB ve TÜİK kapalı.
**Karar:** `finans-ingest` GitHub Actions'ta çalışır, Parquet dosyalarını Databricks SDK Files API ile `finans.bronze.raw` volume'una yükler, ardından `finans-radar-refresh` job'unu tetikler.
**Sonuçlar:** GitHub'da `DATABRICKS_TOKEN` secret'ı gerekir. Token ömrünü açıkça seç (belirtilmezse 14 gün olabiliyor).

## ADR-003: Unity Catalog düzeni (2026-12-18)

Katalog `finans`; şemalar `bronze`, `silver`, `gold`, `ops`; volume'lar `bronze.raw` ve `bronze.manual`.

## ADR-004: Public repo kuralları (2026-12-18)

Secret, kişisel bilgi ve kaynak verisi commit edilmez. Testler sahte örnek verilerle çalışır.

## ADR-005: TSB kasko arşivi otomatik indirilir (2026-12-18)

TSB'de robots.txt ve otomatik erişimi yasaklayan koşul yok; dosyalar herkese açık "Dosyayı İndir" bağlantısıyla sunuluyor. Art arda çok istekte geçici kısıtlama var, bu yüzden istekler arası 2 sn. Toplu paylaşım 1 Ocak 2027'de duruyor; 2020-06'dan itibaren tüm yayınlar alınır.

## ADR-006: Borsa İstanbul açık veri dosyaları (2026-12-18)

**Bağlam:** Borsa İstanbul'un "Telif Hakkı ve Çekince İhbarı" sayfası, sitedeki bilgilerin yalnızca bilgi edinme amacıyla kullanılabileceğini ve önceden yazılı izin olmadan "ileride kullanılmak üzere saklanamayacağını" belirtiyor. Ücretsiz ve otomatik erişime açık başka bir BIST hisse fiyatı kaynağı bulunamadı.
**Karar:** Repo sahibi, bu dosyaların kişisel ve ticari olmayan analiz için kullanılmasına karar verdi. Veri yalnızca özel Databricks volume'unda tutulur; repoya, dashboard paylaşımına veya başka yere konmaz.
**Alternatif:** EODHD kişisel plan (`eodhd` connector'ı) lisanslı ikinci kaynak olarak hazır.

## ADR-007: Pipeline tasarımı (2026-12-18)

- Tek Lakeflow pipeline (`finans-radar-etl`): bronze (Auto Loader, streaming table) → silver ve gold (materialized view) → ops.
- Dönüşüm mantığı `pipelines/finans_etl/finans_logic.py` içinde, dekoratörlerden bağımsız; yerelde PySpark ile test edilir (`tests/test_transforms.py`, `scripts/local_pipeline_check.py`).
- Pipeline fonksiyonlarında action (first/collect) yok; ANSI modu için `try_to_date` ve `try_divide`.
- Bir kaynağın volume klasörü yoksa ilgili tablolar tanımlanmaz (anahtar eklenince kendiliğinden devreye girer).
- Bronze dosyaları deterministik anahtarla yazılır (`date=...`, `release=...`, `disclosure=...`); Auto Loader `allowOverwrites` açık, tekilleştirme silver'da `_ingested_at` ile.

## ADR-008: BIST fiyat düzeltmesi ve temel veriler (2026-12-18)

- Düzeltilmiş kapanış, bültendeki "önceki kapanış" (kurumsal işlem gününde düzeltilmiş baz fiyat) ile bir önceki kapanışın oranından türetilir; temettü ve bedelsizler otomatik yakalanır.
- KAP raporları TMS 29'a göre hazırlandığı için gelir/kâr kalemleri yıllıklandırılmış YTD ile kullanılır (YTD × 12 / ay); büyüme, aynı rapordaki cari ve önceki dönem YTD kolonlarından hesaplanır (aynı satın alma gücü, yani reel büyüme).
- Piyasa değeri = kapanış × ödenmiş sermaye (BIST'te pay nominali 1 TL).

## ADR-009: İlan siteleri kullanılmaz (2026-12-18)

sahibinden Claude ajanlarını robots.txt'te engelliyor; hepsiemlak ve emlakjet koşulları robotları açıkça yasaklıyor; arabam.com veritabanını FSEK kapsamında koruyor. Konut ve otomobil analizleri resmi endekslere (TCMB KFE/YKKE, TSB kasko değerleri) dayanır.

## ADR-010: Tarama skoru (2026-12-18)

Likit hisseler (3 aylık ortalama işlem hacmi BIST'te ≥ 10 milyon TL) arasında yüzdelik sıralar: değer %25, kalite %25, büyüme %15, momentum %25, risk %10. Verisi olmayan metrik 0,4 alır (eksik veri ödüllendirilmesin). Çıktı tarama sinyalidir, yatırım tavsiyesi değildir.
