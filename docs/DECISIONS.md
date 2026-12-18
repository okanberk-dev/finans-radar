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

## ADR-011: Commit ile veri çekme istekleri (2026-12-18)

`ops/ingest_request.txt` main'e push edilince `ingest-request.yml` her satırı ayrı ve paralel bir iş olarak çalıştırır (`run ...` / `schedule ...`), sonra pipeline'ı günceller. Böylece backfill'ler tarayıcıya ya da GitHub token'ına gerek kalmadan, izlenebilir şekilde başlatılır. Var olan dosyalar atlandığı için aynı isteği yeniden çalıştırmak güvenlidir.

## ADR-012: ABD fiyatları iki kaynaktan (2026-12-18)

Massive grouped daily tek istekte tüm ABD hisselerini verir ama ücretsiz planda 2 yıl geçmiş var. Tiingo ücretsiz planı 1962'ye kadar geçmiş verir ama saatte 50 istek ve ayda 500 sembol sınırı var. Silver'da ikisi birleşir: çakışan günlerde Massive, öncesinde Tiingo. Bölünme düzeltmesi iki kaynağın bölünme olaylarından (Massive splits + Tiingo splitFactor) yapılır; temettü düzeltmesi yok (fiyat getirisi).

## ADR-013: Almanya kapsamı (2026-12-18)

Ücretsiz ve kurallara uygun toplu Xetra fiyatı ve Alman bilanço verisi bulunamadı (bkz. DATA_SOURCES). Repo sahibinin seçimiyle şimdilik yalnızca DAX/MDAX/SDAX üye listeleri ve DAX yıllık kapanışları alınır. Ücretli bir plan eklenirse EODHD bağlayıcısı XETRA borsa koduyla genişletilir.

## ADR-014: BIST 1998-2015 bültenleri (2026-12-18)

2015-11 sonuna kadar günlük bülten iki seans halinde ayrı .xls dosyalarındadır. Gün sonu satırı: açılış 1. seanstan, kapanış son işlem gören seanstan, en düşük/en yüksek iki seansın min/max'ı, tutar/adet/işlem sayısı toplamı. 1 Ocak 2005 YTL geçişi öncesi değerler çevrilir (fiyat /1.000, tutar /1.000.000, adet /1.000); 2004-12-29 kapanışı ile 2005-01-03 önceki kapanışının eşleşmesiyle doğrulandı. Yalnızca `.E` (pay) ve `.F` (ETF) kodları alınır.

## ADR-015: Pipeline'da volume listesi Files API ile (2026-12-18)

Pipeline, hangi bronze tablolarının tanımlanacağına volume'daki dosyalara bakarak karar verir. Bu kontrol `os.walk` ile FUSE üzerinden yapılıyordu; binlerce dosyalı ve backfill sırasında yazılmakta olan klasörlerde (`bist/equity_daily`, `bist/gold_daily`) FUSE listelemesi 20 sn'den uzun kilitlendi ve güncellemeler saatlerce "Initializing" aşamasında kaldı. Artık Databricks SDK Files API'si ile yalnızca ilk sayfa (20 girdi) okunuyor (~0,2 sn); sonuçlar önbellekte.

## ADR-016: Web sitesi (finans.okanberk.com, Coolify) (2026-12-18)

`web/` klasöründe FastAPI + DuckDB uygulaması. Gold ve gerekli silver tablolarını Databricks SQL Statement API (EXTERNAL_LINKS, ARROW_STREAM) ile birkaç saatte bir sunucudaki kalıcı `/data` klasörüne Parquet olarak kopyalar; sayfalar yalnızca bu kopyayı okur, böylece Free Edition SQL ambarı sayfa açılışlarında uyanmaz. Site e-posta + parola ile giriş sayfası (imzalı, HttpOnly oturum çerezi, 30 gün; IP başına 15 dakikada 8 hatalı deneme sınırı) ile korunur ve arama motorlarına kapalıdır: Borsa İstanbul verisi yeniden dağıtılamaz (ADR-006), site yalnızca repo sahibinin kişisel kullanımı içindir. Sırlar (DATABRICKS_TOKEN, SITE_PASSWORD) yalnızca Coolify ortam değişkenlerindedir; site token'ı Databricks'te yalnızca `sql` kapsamlı (restricted query); repoda veri yoktur.

## ADR-017: Site senkronu büyük tabloları böler (2026-12-18)

Site token'ı yalnızca "restricted query" kapsamlıdır; bu kapsam sonuç parçası uç noktasına (`/result/chunks/N`) GET atamaz (403). İlk yanıt yalnızca ilk parçayı içerdiği için büyük tablolar (BIST ve ABD fiyatları, SEC kalemleri, haberler) eksik iniyordu. Token kapsamını genişletmek yerine sorgu, sonuç tek parçaya sığana kadar `pmod(hash(anahtar), n) = i` ile bölünür ve parçalar tek Parquet dosyasına yazılır. Pipeline'da henüz olmayan tablolar hata sayılmaz (15 dakikalık yeniden deneme döngüsüne girmez).

## ADR-018: Anlık piyasa verisi TradingView bileşenleriyle (2026-12-18)

Anlık ya da gecikmeli fiyatlar sunucuya alınmaz; TradingView'in ücretsiz gömülebilir bileşenleri veriyi doğrudan kullanıcının tarayıcısına getirir (atıf bağlantısı korunur). TradingView'in yayımladığı listeye göre bileşenlerde döviz, altın ve endeks CFD'leri anlık, ABD hisseleri 15 dakika gecikmelidir; Borsa İstanbul bileşenlerde yoktur (BIST:THYAO denemesi "izin reddedildi" döndü). BIST anlık/gecikmeli verisi lisanslı veri dağıtıcılarından ücretli alınabilir; ücretli adım olduğu için repo sahibine sorulmadan eklenmez. Bu nedenle BIST sayfaları son işlem gününün kapanışını gösterir.

## ADR-019: Karşılaştırma endeksi ve kriz takvimi (2026-12-18)

Resmî BIST 100 endeks verisi lisanslı olduğundan site, senkron sonrası yerelde eşit ağırlıklı bir vekil endeks hesaplar: her ay bir önceki ayın en yüksek işlem hacimli 100 hissesi (ABD: 500) eşit ağırlıkla alınır, ay içinde al-tut uygulanır ve aylar zincirlenir (günlük yeniden dengeleme oynak hisselerde yapay getiri ürettiği için terk edildi). ABD için aynı yöntem bugünkü S&P 500 ve Nasdaq-100 üyeleriyle uygulanır (hayatta kalma yanlılığı sayfada belirtilir). Kriz pencereleri `web/app/crises.py` içindedir; başlangıç şokun ilk günü ya da piyasa zirvesi, bitiş piyasa dibi ya da politika yanıtıdır ve yaklaşıktır.

## ADR-020: Bültende düzeltilmemiş kurumsal işlemler (2026-12-18)

Kontrolde 1998-2026 arasında binlerce hisse-günde bedelsiz ya da bölünme sonrası fiyatın %30'dan fazla düştüğü ama bültendeki 'önceki kapanış'ın düzeltilmediği görüldü (ör. 2024'te 116, 1999'da 133); bu günler gerçek kayıp gibi işleniyor, uzun dönem getirileri ve piyasa vekilini aşağı çekiyordu. Günlük fiyat limitleri içinde %25'ten büyük düşüş ya da %45'ten büyük yükseliş mümkün olmadığından, en fazla 10 günlük aradan sonra gelen böyle bir sıçrama kurumsal işlem sayılır ve oran açılışın önceki kapanışa oranıyla alınır (açılış teorik baz fiyata çok yakındır: %185 bedelsizde 47,90 TL'den 16,80 TL'ye). Uzun askı sonrası hareketler düzeltilmez. Ayrıca tarih sütunu boş gelen bültenlerde gün, dosya anahtarından alınır.

Actions kilitliyken (faturalama) pipeline kodu workspace'e tarayıcıdan, GitHub'daki ilgili commit'in dosyalarıyla birebir aktarıldı; kilit kalkınca bundle deploy aynı içeriği yazar.
