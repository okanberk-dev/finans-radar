# Mimari kararlar (ADR)

Yeni bir karar alındığında en alta ekle: bağlam, karar, sonuçlar.

## ADR-001: Databricks Free Edition kullanılacak (2026-12-18)

**Bağlam:** Kişisel, ticari olmayan proje; bütçe yok.
**Karar:** Databricks Free Edition. Workspace: `https://dbc-4bc93b36-5be8.cloud.databricks.com`.
**Sonuçlar:** Yalnızca serverless; günlük kullanım kotası; her türden 1 aktif Lakeflow pipeline; en fazla 5 eşzamanlı job task; 1 adet 2X-Small SQL warehouse. Databricks, Free Edition'daki verilerle model eğitme hakkını saklı tutuyor; bu yüzden workspace'e kişisel veri konmaz, yalnızca piyasa ve kamu verisi.

## ADR-002: Veri çekme GitHub Actions'ta çalışacak (2026-12-18)

**Bağlam:** Free Edition'da dış internet erişimi sınırlı sayıda güvenilir alan adıyla kısıtlı (LinkedIn doğrulamasıyla açılabiliyor). Repo public olduğundan GitHub Actions dakikaları ücretsiz.
**Karar:** Connector'lar GitHub Actions'ta çalışır, ham Parquet dosyalarını Databricks SDK Files API ile `finans.bronze.raw` volume'una yükler, ardından Databricks işleme job'unu tetikler. Kod runner'dan bağımsız yazılır.
**Sonuçlar:** Faz 0'da serverless'tan hangi alan adlarına erişilebildiği test edilip bu ADR güncellenecek.

## ADR-003: Unity Catalog düzeni (2026-12-18)

**Karar:** Katalog `finans`; şemalar `bronze`, `silver`, `gold`, `ops`; volume'lar `finans.bronze.raw` (otomatik) ve `finans.bronze.manual` (elle yüklenen). `sql/00_setup.sql` ile oluşturuldu ve doğrulandı.

## ADR-004: Public repo kuralları (2026-12-18)

**Karar:** Repo public. Secret, kişisel bilgi ve veri dosyası commit edilmez; `.gitignore` veri uzantılarını dışlar. Gizli değerler GitHub Actions secrets ve Databricks secret scope'ta tutulur.

## ADR-005: TSB kasko arşivi otomatik indirilecek (2026-12-18)

**Bağlam:** TSB toplu Excel paylaşımını 1 Ocak 2027'de durduruyor. `tsb.org.tr` üzerinde robots.txt (404) ve kullanım koşulları sayfası yok; çerez ve KVKK metinleri otomatik erişimle ilgili hüküm içermiyor. Dosyalar sayfada herkese açık "Dosyayı İndir" bağlantısıyla sunuluyor. Sitede hız sınırı uygulayan bir WAF var: aralıksız yaklaşık 10 istekten sonra "erişiminiz geçici olarak kısıtlanmıştır" yanıtı geldi; 5 saniye aralıkla sorun çıkmadı.
**Karar:** `finans_radar.ingest.tsb_kasko_archive` sayfanın kendi kullandığı açık uç noktalardan (`/InsuranceData/GetMonthList`, `/InsuranceData/GetInsuranceDataArchiveFile`) arşiv bağlantılarını alır ve dosyaları 5 sn aralıkla tek tek indirir. Koruma aşılmaz: engellenince durur ve elle indirilecek dönemleri listeler. Hedef `finans.bronze.manual/tsb_kasko/`. 2027 sonrası tekli sorgu ekranı otomatikleştirilmez.
**Sonuçlar:** Arayüz 5 yıl gösteriyor, uç nokta daha eski yılları da veriyor; tüm erişilebilen yıllar indirilir (PLAN K7). Dosyalar repoya girmez.

## ADR-006: Free Edition doğrulamaları ve GitHub Actions kimlik doğrulama sırası (2026-12-18, Faz 0 bitince güncellenecek)

**Bağlam:** Resmi "Free Edition limitations" sayfası (16 Kasım 2026): yalnızca serverless; dış erişim yayımlanmayan bir güvenilir alan adı listesiyle kısıtlı; hesap konsolu ve hesap düzeyi API yok. LinkedIn doğrulamasının yalnızca AI Runtime'a sınırlı erişim verdiği yazıyor; dış interneti açtığı belirtilmiyor. GitHub OIDC federasyon politikası hesap yöneticisi ve hesap konsolu gerektiriyor.
**Karar:** ADR-002 (ingest GitHub Actions'ta) korunuyor. Actions kimlik doğrulama sırası: (1) workspace düzeyinde service principal + OAuth M2M, (2) olmazsa PAT. GitHub OIDC denenmeyecek. Secret ve token'lar açık ömürle oluşturulur (ömür verilmeyen yeni kimlik bilgileri 14 günde, 90 gün kullanılmayanlar hemen iptal ediliyor).
**Sonuçlar:** Serverless dış erişim testi (`scripts/phase0/run_net_probe.sh`) ve service principal desteği Databricks girişi sağlanınca doğrulanıp bu ADR güncellenecek.

## ADR-007: İşleme = tek Lakeflow pipeline + Python analitik job (öneri, 2026-12-18)

**Bağlam:** Free Edition'da pipeline türü başına 1 aktif pipeline var. Faktör skorları, kompozit skor ve backtest pencere ve sıralama ağırlıklı, yerelde test edilmesi gereken mantık.
**Karar:** `finans_etl` adlı tek serverless Lakeflow Spark Declarative Pipeline (`from pyspark import pipelines as dp`) bronze (Auto Loader), silver (AUTO CDC ile tekilleştirme, expectations) ve SQL ile ifade edilebilen gold tabloları üretir; tek pipeline birden çok şemaya tam nitelikli adlarla yayın yapar. Analitik ayrı bir serverless job'da saf pandas ile çalışıp gold'a yazar. Tetiklemeli çalışma; full refresh yok.
**Sonuçlar:** Analitik kodu Databricks olmadan test edilebilir. Plan onaylanınca kesinleşir.

## ADR-008: İki katmanlı idempotency (öneri, 2026-12-18)

**Karar:** (1) Volume'a yazmadan önce içerik SHA-256'sı aynı gün aynı dataset için daha önce yüklenmişse dosya yazılmaz, manifest `skipped_duplicate` olur. (2) Silver tablolar doğal anahtar ve `_ingested_at` sırasıyla AUTO CDC (SCD1) ile beslenir. Connector'lar durumsuzdur ve örtüşen pencereler çeker; backfill parametreyledir.

## ADR-009: Resmi olmayan kütüphaneler çalışma zamanı bağımlılığı olmayacak (öneri, 2026-12-18)

**Bağlam:** borsapy'nin 0.6 ve sonraki sürümleri PyPI'de artık bulunmayan `tradingview-screener` paketine bağlı (kurulamıyor); fiyatları TradingView'den, finansalları İş Yatırım'dan alıyor ve ikisinin koşulları ya da robots.txt'si otomatik erişimi yasaklıyor; sabit tarayıcı User-Agent kullanıyor, TEFAS için TLS doğrulamasını kapatıyor. pykap kimlik bildirmeyen User-Agent ve hız sınırı olmadan çalışıyor.
**Karar:** borsapy ve pykap yalnızca uç nokta referansı olarak kullanılır; gerekli çağrılar kendi `HttpClient`'ımızla yeniden yazılır. yfinance tek istisnadır (fiyat), sürümü sabitlenir ve tanıtıcı User-Agent gönderememesi bilinen istisna olarak kaydedilir. Plan onaylanınca `sources` ekstrasından borsapy ve pykap çıkarılır.
