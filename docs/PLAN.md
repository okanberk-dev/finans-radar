# finans-radar: uygulama planı

> **Durum: ONAY BEKLİYOR** · 18 Aralık 2026 · Faz 0 kısmen tamamlandı (Databricks girişi bekliyor, bkz. bölüm 2)
>
> Bu bir tarama ve analiz aracıdır, yatırım tavsiyesi değildir.

## 0. ACİL: TSB kasko değer listesi arşivi (son gün 31 Aralık 2026)

TSB sayfasındaki duyuru: "Kasko Değer Listesi kapsamındaki toplu Excel liste paylaşımı, 1 Ocak 2027 tarihi itibarıyla durdurulacaktır. Bu tarihten itibaren araç kasko değer sorgulamaları, tekli sorgulama ekranı üzerinden gerçekleştirilebilecektir."

**Erişim kontrolü (18 Aralık 2026):**

- `https://www.tsb.org.tr/robots.txt` yok (404). Kullanım koşulları sayfası yok; yalnızca çerez aydınlatma ve KVKK metinleri var, otomatik erişimle ilgili hüküm içermiyorlar. Alt bilgide "Tüm hakları ... Birliğine aittir" notu var.
- Dosyalar sayfada herkese açık "Dosyayı İndir" bağlantısıyla sunuluyor. Sayfa bunun için iki açık uç nokta kullanıyor: ay listesi ve (yıl, ay) için dosya bağlantısı. Dosya adları tahmin edilemiyor (`202611R3.xlsx` gibi, sondaki sayı revizyon).
- Sitede bot koruması var. Aralıksız yaklaşık 10 istekten sonra bir isteğim "erişiminiz geçici olarak kısıtlanmıştır" yanıtı aldı; 5 saniye aralıkla sorun çıkmadı.
- Arşiv arayüzü son 5 yılı (2022-2026) gösteriyor, ama aynı uç nokta daha eski yılların bağlantısını da veriyor ve dosyalar yerinde duruyor.

**Karar (ADR-005):** otomatik indirme koşullara uygun: yasaklayan bir kural yok, hacim çok düşük (ayda bir dosya), kullanım kişisel ve koruma aşılmıyor. Script yazıldı ve test edildi:

```bash
uv run python -m finans_radar.ingest.tsb_kasko_archive --target volume
```

```bash
uv run python -m finans_radar.ingest.tsb_kasko_archive --target local --out data/manual/tsb_kasko
```

- İstekler sıralı ve 5 saniye aralıklı. Var olan dosya yeniden indirilmez. Her dosya için `_meta/<ad>.json` içinde kaynak adresi, boyut, SHA-256 ve indirme zamanı tutulur.
- Site isteği reddederse script korumayı aşmaya çalışmaz; durur, çıkış kodu 2 verir ve elle indirilecek dönemleri listeler.
- Hiç listesi olmayan bir yıla gelince geriye gitmeyi bırakır.

**Bu oturumdaki canlı çalıştırma:** sürüyor; dosyalar oturumun geçici klasörüne iniyor (Aralık 2026'dan geriye; 2023'e kadar 44 dosya, engellenme yok). Sonuç bitince buraya yazılacak.

**Dosya biçimi:** tek sayfa (`Smarka`); 1. satır dönem ("Aralık 2026"), 2. satır başlık: `Marka Kodu, Tip Kodu, Marka Adı, Tip Adı` ve 15 model yılı kolonu (2026 → 2012); yaklaşık 28 bin satır; değer yoksa `0`.

**Kalan iş:** dosyaların kalıcı yeri `finans.bronze.manual/tsb_kasko/`. Bunun için Databricks girişi gerekiyor (bölüm 1, K1). Giriş sağlanınca aynı komutu `--target volume` ile bu oturumdan çalıştırırım; istersen kendi bilgisayarından da çalıştırabilirsin.

**2027 sonrası:** tekli sorgu ekranı otomatikleştirilmeyecek (koşul yok, bot koruması var, hacim binlerce sorgu olurdu). Gerekirse elle sorgulanan küçük bir model sepeti `bronze.manual` üzerinden alınır.

## 1. Kararını bekleyen konular

Araştırma sırasında birkaç kaynağın kullanım koşulları, `CLAUDE.md` kural 6 ve 12'ye göre senin kararını gerektiriyor. Her biri için önerim ilk sırada.

| # | Konu | Bulgu | Seçenekler (önerim ilk sırada) |
|---|---|---|---|
| K1 | Bu bulut oturumunda Databricks girişi | `databricks auth login --use-device-code` bu workspace'te kapalı ("device code login is not enabled for this host"); oturumda tarayıcı yok | (a) Kısa ömürlü (ör. 7 gün) bir personal access token'ı güvenli forma girmen: token sohbete yazılmaz, ben değerini görmem, proxy isteğe ekler. Dikkat: bu oturumun ortamı kuruluş genelinde paylaşılıyor; token o ortamı kullanan tüm oturumlara eklenir. Önce yalnızca sana ait bir ortam oluşturup oturumu oraya taşımayı öneririm; (b) Faz 0 komutlarını kendi bilgisayarında çalıştırıp çıktıyı iletmen; (c) bilgisayarını Remote Control ile bu oturuma bağlaman |
| K2 | BIST fiyat kaynağı | borsapy fiyatı TradingView'den alıyor; TradingView koşulları otomatik erişimi yasaklıyor. Ayrıca borsapy'nin güncel sürümleri PyPI'de bulunmayan `tradingview-screener` paketine bağlı, kurulamıyor. Borsa İstanbul'un kendi verisi ücretli ve saklanması izne bağlı | (a) Yalnızca yfinance `.IS` (Yahoo: "kişisel kullanım", resmi değil, tanıtıcı User-Agent kullanılamıyor) + manuel import yedeği; (b) BIST fiyatını tamamen manuel import ile almak; (c) borsapy: **önermiyorum**, kural 6'ya aykırı |
| K3 | KAP bildirimleri ve finansal tablolar | KAP'ın resmi REST API'si Borsa İstanbul ile veri dağıtım sözleşmesi istiyor. KAP, "yüksek yoğunluklu taleplerin" siteden değil API'den karşılanmasını istiyor. robots.txt ve koşul sayfası yok. Alternatif İş Yatırım uç noktası robots.txt ile kapalı | (a) KAP sitesinin açık uç noktalarını **düşük hacimle** kullanmak: günde birkaç sorgu, 3-5 sn aralık, geçmiş için günlere yayılmış yavaş backfill; (b) yalnızca manuel import; (c) sözleşmeli API (ücretli, kapsam dışı) |
| K4 | BIST evreni ve endeks üyeliği | Borsa İstanbul'un güncel endeks bileşenleri CSV'si herkese açık, ama telif notu içeriğin izinsiz "ileride kullanılmak üzere saklanamayacağını" söylüyor | (a) Şirket listesi ve endeks üyeliğini KAP'tan almak (Faz 3'te doğrulanacak), CSV'yi kullanmamak; (b) CSV'yi günde bir kez arşivlemek (senin onayınla); (c) Borsa İstanbul'dan yazılı izin istemek |
| K5 | ABD fiyat kaynağı | yfinance çalışıyor (1.9.0). Anahtarsız alternatif kalmadı (Stooq robots.txt ile kapalı). Tiingo ücretsiz anahtarla kişisel kullanıma açık, ama ayda 500 sembol sınırı var | (a) Varsayılan yfinance, ikinci sağlayıcı olarak Tiingo (çapraz doğrulama ve boşluk doldurma; `TIINGO_API_KEY` isteğe bağlı); (b) yalnızca yfinance |
| K6 | Konut ve otomobil ilan siteleri | emlakjet ve arabam.com koşulları otomatik toplamayı açıkça yasaklıyor; sahibinden ve hepsiemlak otomatik istemcileri engelliyor | Connector yazılmayacak. Kişisel veri kolonu içermeyen şemalı manuel import (bölüm 6.6). Not: aynı koşullar ilanların elle toplu derlenmesini de yasaklıyor; manuel yol küçük kişisel örnekler içindir, analizler resmi endekslere dayanır |
| K7 | TSB arşivinde eski yıllar | Arayüz 5 yıl gösteriyor; uç nokta daha eskileri de veriyor | (a) Erişilebilen tüm yılları indirmek (canlı çalıştırma böyle yapıldı); (b) yalnızca arayüzdeki 5 yıl: eski dosyaları silerim |
| K8 | ODMD, OSD, BETAM rapor dosyaları | robots.txt ve koşul sayfası yok; basına ve kamuoyuna açık aylık rapor dosyaları | (a) Ayda birkaç istekle otomatik indirme, kaynak gösterimi, repoya koymama; (b) manuel import |
| K9 | FRED'deki telifli seriler | SP500, VIXCLS ve ICE BofA serileri "yalnızca kişisel kullanım"; SP500 yalnızca 10 yıl, BofA yalnızca 3 yıl veriyor | Bu seriler yalnızca özel dashboard'da kullanılır, dışarı aktarılmaz. S&P 500 getirisi için endeks yerine fiyat sağlayıcıdan toplam getirili bir ETF serisi kullanılır |
| K10 | TEFAS fon fiyatları | Site tarayıcı olmayan istemcileri WAF ile reddediyor; robots.txt ve koşullar okunamadı; resmi API belgesi yok; SPK'nın web servisi erişilemedi | (a) TEFAS şimdilik kapsam dışı, fon getirisi gerekirse manuel dışa aktarma; (b) senin onayınla düşük hacimli otomasyon |
| K11 | TÜİK verisi | Resmi SDMX API'si var, ama anahtar için Türk telefon numarasıyla SMS doğrulaması gerekiyor. Anahtarsız toplu indirme uç noktası da çalışıyor (belgelenmemiş, dosyanın tamamını veriyor, il bazında konut satışı ~34 MB) | (a) Önce EVDS (konut satışlarının çoğu orada da var); EVDS'de olmayanlar (yabancılara satış, taşıt kayıtları) için anahtarsız toplu dosya, ayda bir; (b) SDMX anahtarı alırsan resmi API |

Ek not (karar gerektirmez): **1 haftalık repo faizinin EVDS'de serisi bulunamadı.** Yedek: TCMB sitesindeki resmi HTML tablosu (robots.txt yalnızca arama sonuçlarını kapatıyor). Gösterge tahvil faizi geçmişi için ücretsiz ve izinli bir kaynak bulunamadı; varlık sınıfı karşılaştırmasında mevduat faizi kullanılacak.

## 2. Faz 0 durumu

| Adım | Durum | Not |
|---|---|---|
| Databricks CLI 1.x | Tamam | v1.32.0 kuruldu (resmi kurulum betiğindeki sürüm) |
| OAuth girişi | **Bekliyor (K1)** | Cihaz kodu akışı bu workspace'te kapalı |
| `databricks bundle validate -t dev` | **Bekliyor** | Bundle okunuyor; tek hata kimlik doğrulama eksikliği |
| Katalog, şema ve volume doğrulaması | **Bekliyor** | Giriş sonrası tek komutluk iş |
| Serverless dış erişim testi | **Bekliyor** | `scripts/phase0/run_net_probe.sh` hazır: 12 alan adını tek seferlik serverless job ile dener |
| Runner kararının teyidi (ADR-002) | **Bekliyor** | Test sonucuna göre güncellenecek |
| GitHub Actions kimlik doğrulama | Araştırıldı | Aşağıda |
| Gerekli secret listesi | Tamam | Bölüm 10 |

**Free Edition sınırları (resmi doküman, 16 Kasım 2026 güncellemesi):** yalnızca serverless; dış erişim "sınırlı sayıda güvenilir alan adı" ile kısıtlı ve liste yayımlanmıyor; hesap başına en fazla 5 eşzamanlı job task; pipeline türü başına 1 aktif pipeline; 1 adet 2X-Small SQL warehouse; kota aşılınca compute gün sonuna kadar (aşırı durumda ay sonuna kadar) kapanır; R ve Scala yok; hesap konsolu ve hesap düzeyi API yok; ticari kullanım yasak; etkin olmayan hesaplar silinebilir.

Prompt'taki iki varsayım dokümanla örtüşmüyor:

- **LinkedIn doğrulamasının dış interneti açtığı yazmıyor.** Güncel sayfa yalnızca "doğrulamadan sonra AI Runtime'a sınırlı erişim" diyor. Bu yüzden runner kararı (GitHub Actions) daha da sağlamlaşıyor.
- **GitHub OIDC (secret'sız federasyon) büyük olasılıkla kullanılamaz:** federasyon politikası hesap konsolu gerektiriyor, Free Edition'da hesap konsolu yok.

**GitHub Actions kimlik doğrulama sırası:**

1. Service principal + OAuth M2M (`DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET`). Dokümana göre workspace yöneticisi hesap konsolu olmadan oluşturabiliyor; Free Edition'da çalışıp çalışmadığı girişten sonra `databricks service-principals list` ile doğrulanacak.
2. Olmazsa personal access token (`DATABRICKS_TOKEN`).

Dikkat: Databricks token ve OAuth secret ömürlerini kısaltıyor: ömür verilmezse 14 gün (17 Aralık 2026 ve sonrasında açılan hesaplarda hemen, eski hesaplarda 15 Mart 2027'den itibaren); 15 Mart 2027'den itibaren en fazla 1 yıl; 90 gün kullanılmayan iptal ediliyor. Secret oluştururken ömrü açıkça seçmek ve yenileme tarihini `docs/PROGRESS.md`'ye yazmak gerekiyor.

## 3. Mimari

```mermaid
flowchart LR
  subgraph GA[GitHub Actions]
    ING[finans-ingest<br/>connector'lar]
  end
  SRC[Kaynaklar] --> ING
  ING -->|Files API| RAW[(bronze.raw volume<br/>Parquet + manifest)]
  MAN[Elle yüklenen dosyalar] --> MV[(bronze.manual volume)]
  RAW --> P[Lakeflow pipeline finans_etl<br/>bronze → silver → gold temel]
  MV --> P
  P --> J[Serverless job: analytics<br/>faktörler, skor, backtest]
  J --> GOLD[(finans.gold)]
  P --> GOLD
  P --> OPS[(finans.ops)]
  GOLD --> D[AI/BI dashboard'lar]
  GOLD --> G[Genie Agent]
  GOLD --> R[Haftalık Fırsat Radarı]
  OPS --> A[SQL alert: veri tazeliği]
```

İlkeler:

- **Runner'dan bağımsız ingest.** Connector'lar yalnızca `Settings`, `HttpClient` ve `Sink` soyutlamalarını bilir. Aynı CLI GitHub Actions'ta, yerelde ve (dış erişim açılırsa) Databricks job'unda çalışır.
- **Durumsuz ve örtüşen pencereler.** Günlük çalıştırma son N günü yeniden çeker (ör. fiyatlarda 10 gün, aylık serilerde 3 ay). Durum deposu yok; tekilleştirme silver'da doğal anahtarla yapılır. Backfill yalnızca `--backfill` ya da `--since` ile.
- **İki katmanlı idempotency (ADR-008).** (1) Yüklemeden önce dosya içeriğinin SHA-256'sı aynı gün aynı dataset için daha önce yüklenmişse dosya yazılmaz, manifest `skipped_duplicate` olur. (2) Silver tablolar doğal anahtar ve `_ingested_at` sırasıyla AUTO CDC (SCD1) ile beslenir; aynı kayıt iki kez gelse de çoğalmaz.
- **Ham veri değişmeden saklanır.** Ham Parquet, kaynağın alan adlarıyla ve uzun (tidy) biçimde yazılır; yeni seri eklemek şemayı değiştirmez. Orijinal yanıt (JSON, XLSX, PDF) gerekiyorsa `_original/` altında durur.
- **Point-in-time.** Her temel veri satırı yayın zamanını taşır (`published_at`, `filed`). Gold katmanında "as-of" birleştirmeler yalnızca o tarihte bilinen veriyi kullanır. TÜFE de yayın tarihiyle tutulur.
- **TRY analizleri üç bazda:** nominal TL, TÜFE ile reel TL, USD.
- **İşleme iki parça (ADR-007).** Tek Lakeflow pipeline bronze, silver ve SQL ile ifade edilebilen gold tabloları üretir. Faktör skorları, kompozit skor ve backtest saf pandas ile yazılır (yerelde test edilebilir) ve serverless job olarak çalışıp gold'a yazar.

## 4. Dosya yapısı

```
databricks.yml                 bundle; dev hedefi (ileride Actions için prod hedefi)
resources/
  pipeline.yml                 finans_etl (Lakeflow Spark Declarative Pipeline, serverless)
  jobs.yml                     process_daily, process_monthly, analytics, weekly_radar
  dashboards.yml               6 AI/BI dashboard
  alerts.yml                   veri tazeliği (SQL alert v2)
  genie.yml                    Genie Agent
config/
  evds_series.yml              EVDS seri kataloğu (kod, ad, frekans, birim)
  fred_series.yml
  universe.yml                 ABD evren kaynakları, BIST endeksleri
  us_gaap_map.yml              us-gaap etiketi -> standart kalem (sıralı yedekler)
  asset_classes.yml            varlık sınıfı tanımları
  scoring.yml                  faktör ağırlıkları ve kurallar
src/finans_radar/
  core/        settings.py  http.py  sinks.py  raw.py  manifest.py
  ingest/      base.py  registry.py  __main__.py (CLI)
               evds.py  fred.py  sec_edgar.py  us_universe.py
               prices/ (base.py  yfinance_provider.py  tiingo_provider.py)
               kap.py  bist_universe.py  tuik.py  odmd.py
               tsb_kasko_archive.py  manual/ (schemas.py  validate.py)
  transform/   bronze/  silver/  gold/  ops/     (pipeline kaynak kodu; yalnızca pyspark'a bağlı)
  analytics/   returns.py  fundamentals.py  factors/  scoring.py  backtest.py
               housing.py  autos.py  radar.py  jobs.py (job giriş noktaları)
dashboards/                    *.lvdash.json
scripts/phase0/                net_probe.py  run_net_probe.sh
tests/                         birim testleri; fixtures/{kaynak}/ altında kayıtlı yanıtlar
.github/workflows/             ci.yml  ingest-daily.yml  ingest-monthly.yml  backfill.yml  deploy.yml
```

Bağımlılıklar ayrılacak: çekirdek (pandas, numpy, pyyaml), `ingest` (httpx, tenacity, pyarrow, pydantic-settings, databricks-sdk), `sources` (sürümü sabitlenmiş yfinance ve onaylanan diğerleri), `spark` (yerel pyspark, yalnızca dönüşüm testleri), `dev`. Böylece Databricks'teki analytics job'u ingest bağımlılıklarını kurmaz.

## 5. Connector kataloğu

İşaretler: **R** resmi, **U** resmi olmayan (sürüm sabit, hata toleranslı), **M** manuel.

| Kaynak | Dataset'ler | Erişim yöntemi | Kimlik | Hız sınırı (bizim) | Sıklık | Koşul durumu | Faz |
|---|---|---|---|---|---|---|---|
| TCMB EVDS 3 (R) | kurlar, TÜFE (2003=100 ve 2025=100), Yİ-ÜFE, TCMB fonlama maliyeti, mevduat faizleri, KFE, YKKE, birim fiyatlar, konut satışları, altın, BIST100 | REST: `https://evds3.tcmb.gov.tr/igmevdsms-dis/series=A-B&startDate=GG-AA-YYYY&endDate=...&type=json`; istek başına en çok 1000 gözlem, uzun aralıklar parçalanır; seri kataloğu `config/evds_series.yml` | `EVDS_API_KEY` (HTTP header) | 1 istek/sn | günlük ve aylık | Açık | 2 |
| FRED (R) | DGS10, DGS2, DGS3MO, DFF, FEDFUNDS, CPIAUCSL, CPILFESL, UNRATE, VIXCLS, T10Y2Y, DTWEXBGS, DEXUSEU | `GET api.stlouisfed.org/fred/series/observations`; revizyonlu serilerde `realtime_*` ile ilk yayın değeri | `FRED_API_KEY` (sorgu parametresi; log ve önbellekte gizlenir) | 1 istek/sn (sınır 120/dk) | günlük | Açık; atıf notu zorunlu; K9 | 4 |
| SEC EDGAR (R) | `company_tickers`, `submissions`, `companyfacts`; backfill için `companyfacts.zip` | `data.sec.gov` JSON; toplu zip `www.sec.gov/Archives/edgar/daily-index/xbrl/` | `SEC_USER_AGENT` (ad ve e-posta; secret) | 5 istek/sn (sınır 10/sn) | günlük artımlı, backfill bir kez | Açık | 4 |
| Wikipedia (MediaWiki API) | S&P 500 ve Nasdaq-100 güncel bileşenler ve değişiklik tabloları | `w/api.php?action=parse&prop=wikitext` | tanıtıcı User-Agent | günde 4 istek | günlük | CC BY-SA 4.0, atıf | 4 |
| yfinance (U) | ABD günlük OHLCV, temettü, bölünme; BIST `.IS` (K2) | `yf.download(auto_adjust=False, actions=True)`; BIST ve ABD ayrı, küçük gruplar, `threads=False`, kendi geri çekilmemiz | yok | grup başına 2 sn | günlük | Resmi değil; kişisel kullanım; tanıtıcı User-Agent mümkün değil (ADR'de istisna) | 3, 4 |
| Tiingo (R, isteğe bağlı) | ABD günlük düzeltilmiş fiyat | `api.tiingo.com/tiingo/daily/{ticker}/prices` | `TIINGO_API_KEY` | saatte 50 istek | haftalık çapraz kontrol | Ücretsiz katman, kişisel kullanım (K5) | 4 |
| KAP sitesi (R, K3) | şirket listesi, bildirim listesi, finansal rapor bildirimleri | `POST kap.org.tr/tr/api/disclosure/members/byCriteria`; rapor sayfası `tr/Bildirim/{id}` | yok | 1 istek/4 sn | günlük; backfill günlere yayılır | Kararına bağlı | 3 |
| Borsa İstanbul CSV (R, K4) | endeks bileşenleri (86 endeks, güncel durum) | `borsaistanbul.com/datum/hisse_endeks_ds.csv` | yok | günde 1 istek | günlük | Kararına bağlı | 3 |
| TÜİK (R, K11) | yabancılara konut satışı, motorlu kara taşıtı kayıtları (EVDS'de olmayanlar) | toplu dosya: `veriportali.tuik.gov.tr/api/tr/dataflows/{ID},1.0/file/csv`; anahtar gelirse SDMX `nsiws.tuik.gov.tr/rest/` | yok (SDMX için anahtar) | ayda dataset başına 1 istek | aylık | Kaynak gösterilerek serbest; robots.txt her şeye izin veriyor | 5, 6 |
| TEFAS (R, K10) | fon fiyatları | şimdilik yok (manuel) | — | — | — | Belirsiz: WAF, koşullar okunamadı | kararına bağlı |
| ODMD (R, K8) | perakende satışlar XLSX (marka × otomobil / hafif ticari × yerli / ithal), basın bülteni PDF (segment, gövde, motor) | liste sayfasından dosya kimliği; adresler kurulamıyor, liste sayfası ayrıştırılır | yok | 1 istek/5 sn | aylık | robots.txt ve koşul yok; düşük hacim | 6 |
| OSD (R, K8) | aylık değerlendirme raporu PDF | liste sayfası + PDF | yok | 1 istek/5 sn | aylık | Aynı | 6 (isteğe bağlı) |
| BETAM–sahibindex (R, K8) | aylık satılık ve kiralık konut raporu | DOCX; tablo sayısı az, çoğu grafik | yok | ayda 2 istek | aylık | Aynı | 5 (isteğe bağlı) |
| TSB kasko arşivi (R) | aylık Excel listeleri | `tsb_kasko_archive` | yok | 1 istek/5 sn | bir kez (31 Aralık 2026'ya kadar) | ADR-005 | hemen |
| Manuel import (M) | `konut_ilan`, `oto_ilan`, `tsb_kasko`, gerekirse `bist_prices`, `bist_financials` | `bronze.manual` volume'una elle yükleme; şema doğrulaması | — | — | elle | — | 3, 5, 6 |

Kapsam dışı bırakılanlar ve nedeni `docs/DATA_SOURCES.md`'de: borsapy ve pykap (çalışma zamanı bağımlılığı olmayacak; yalnızca uç nokta referansı), İş Yatırım, TradingView, Stooq, REIDIN, Endeksa, ilan siteleri.

## 6. Tablo şemaları

Tüm ham Parquet dosyaları şu kolonları taşır: `_source`, `_dataset`, `_run_id`, `_ingested_at` (UTC). Bronze tablolar bunlara `_source_file` ve `_file_mtime` ekler. Bronze: her dataset ailesi için Auto Loader ile beslenen, yalnızca ekleme yapılan bir streaming table (`bronze.evds_observations`, `bronze.sec_companyfacts` gibi). Aşağıda silver, gold ve ops şemaları var; anahtarlar **kalın**.

### 6.1 ops

- `ops.ingest_runs`: **run_id**, source, dataset, since, until, status (`success`, `empty`, `failed`, `skipped_duplicate`), rows, bytes, content_sha256, file_path, started_at, finished_at, error, runner (`github`, `databricks`, `local`), git_sha.
- `ops.data_freshness` (materialized view): **source, dataset**, last_success_at, last_data_date, expected_lag_days, is_stale.
- `ops.expectation_results`: pipeline olay günlüğünden kural bazında geçen ve düşen satır sayıları.

### 6.2 Makro (silver)

- `macro_series`: **source, series_code, date**, value, frequency (`D`, `W`, `M`, `Q`, `A`), unit, series_name, available_from.
- `fx_daily`: **pair, date** (`USDTRY`, `EURTRY`), rate_buy, rate_sell, rate_mid, source. Gold tarafında tatil günleri son değerle doldurulmuş takvim görünümü.
- `cpi_monthly`: **index_code, period**, index_value, base_year, mom, yoy, available_from (yayın günü; look-ahead'i önlemek için).
- `gold_prices_daily`: **instrument, date**, price, currency, source.
- `tefas_fund_prices` (isteğe bağlı): **fund_code, date**, price, shares, investors, aum.

### 6.3 BIST (silver)

- `bist_universe` (SCD2): **symbol, valid_from**, valid_to, isin, company_name, kap_member_id, sector, market, listing_date, delisting_date, is_active. Delist olanlar silinmez.
- `bist_index_membership` (SCD2): **index_code, symbol, valid_from**, valid_to. Geçmiş üyelik ücretsiz kaynaklarda yok; ilk anlık görüntüden itibaren birikir.
- `bist_prices_daily`: **symbol, date**, open, high, low, close (ham), adj_close, adj_factor, volume, source.
- `bist_corporate_actions`: **symbol, action_date, action_type** (`cash_dividend`, `bonus_issue`, `rights_issue`, `split`), ratio, amount_per_share_gross, amount_per_share_net, announced_at, kap_disclosure_id.
- `bist_financials` (uzun biçim): **symbol, period_end, statement, item_code, published_at**, item_name, value, currency, fiscal_year, period_months, consolidated, inflation_adjusted (TMS 29), kap_disclosure_id.
- `kap_disclosures`: **disclosure_id**, published_at, symbols, company, disclosure_class, disclosure_type, category, subject, summary, year, period, attachment_count, is_late, url.

### 6.4 ABD (silver)

- `us_universe` (SCD2): **cik, valid_from**, valid_to, symbol, company_name, exchange, gics_sector, gics_sub_industry.
- `us_index_membership`: **index_code, cik, start_date**, end_date, symbol. Wikipedia değişiklik tablolarından; çıkarılanlar silinmez.
- `us_prices_daily`: **symbol, date**, open, high, low, close, adj_close, volume, dividend, split_ratio, source.
- `us_financials`: **cik, item, period_start, period_end, accession**, value, unit, tag (orijinal us-gaap etiketi), form, fiscal_year, fiscal_period, filed, accepted_at. Tüm sürümler saklanır; "as-of" sorgular `filed <= tarih` ile en son sürümü alır.
- `us_macro`: **series_id, date, realtime_start**, realtime_end, value.

### 6.5 Konut ve otomobil (silver)

- `housing_price_index`: **index_type, region_code, period** (`KFE`, `YKKE`, `unit_price`), region_name, value, base.
- `housing_sales`: **province, period**, total, first_hand, second_hand, mortgaged, to_foreigners.
- `tsb_kasko_values`: **list_period, brand_code, type_code, model_year**, revision, brand_name, type_name, value_try.
- `odmd_sales_monthly`: **period, brand, vehicle_class, origin**, units. `odmd_segment_monthly`: **period, segment, body_type**, units.
- `vehicle_registrations`: **period, vehicle_type**, count (TÜİK).

### 6.6 Manuel import şemaları (kişisel veri yok)

- `konut_ilan`: kayit_id (yerel UUID), kaynak, ilan_turu (`satilik`, `kiralik`), konut_tipi, il, ilce, mahalle, brut_m2, net_m2, oda_sayisi, bina_yasi, kat, isitma, satis_fiyati, kira, para_birimi, ilan_tarihi, gozlem_tarihi.
- `oto_ilan`: kayit_id, kaynak, marka, seri, model, paket, model_yili, km, yakit, vites, kasa_tipi, renk, hasar_durumu, tramer_tutari, fiyat, para_birimi, il, ilan_tarihi, gozlem_tarihi.
- Yükleyici yalnızca izinli kolonları kabul eder. Ad, telefon, e-posta, ilan numarası, ilan adresi, açıklama metni, açık adres, plaka ve şasi numarası kolonları reddedilir; değerlerde telefon, e-posta ve plaka kalıbı taranır.

### 6.7 gold

- `asset_class_returns`: **as_of_month, asset_class, horizon_months** (1, 3, 6, 12, 36, 60), return_nominal_try, return_real_try, return_usd, cpi_change, usdtry_change, beat_inflation.
- `asset_class_index_monthly`: **asset_class, month**, level_try, level_real_try, level_usd (başlangıç 100).
- `equity_fundamentals_pit`: **market, symbol, as_of_date**, revenue_ttm, ebitda_ttm, net_income_ttm, fcf_ttm, equity, total_debt, cash, shares_outstanding, known_at.
- `factor_scores`: **date, market, symbol**, sector, ham metrikler (pe, pb, ev_ebitda, fcf_yield, roe, roic, margin_stability, piotroski_f, altman_z, net_debt_ebitda, büyüme oranları, mom_12_1, mom_6, dist_200dma, vol_1y, beta_1y, max_drawdown_1y, adv_20d), sektör içi yüzdelikler (value, quality, growth, momentum, risk), composite_score, data_flags.
- `opportunities`: **date, market, symbol**, score, alt skorlar, rank, rationale, warnings, ruleset_version.
- `kap_event_signals`: **date, symbol, event_type** (`buyback`, `dividend`, `bonus_issue`), details.
- `backtest_results`: **run_id, rebalance_date**, strategy, market, portfolio_return, benchmark_return, turnover, cost, cumulative değerler, drawdown. `backtest_summary`: CAGR, volatilite, Sharpe, en büyük düşüş, sınırlamalar metni.
- `housing_region_metrics`: **region_code, period**, nominal, reel ve USD değişim (1-60 ay), kira endeksi değişimi, fiyat-kira ayrışması, brüt kira getirisi, amortisman süresi, anomaly_z.
- `auto_depreciation_curves`: **brand, model, model_year, list_period**, age, value_try, value_real_try, value_usd, retention_pct. `auto_value_retention_ranking`.
- `weekly_radar`: **week**, markdown.

## 7. Fazlar

Her faz sonunda: `uv run pytest` ve ruff yeşil, `docs/PROGRESS.md` güncel, anlamlı commit'ler, push ve 3-5 satırlık özet.

**Faz 0 (kalan):** K1 kararından sonra `bundle validate`, katalog/şema/volume doğrulaması, serverless dış erişim testi, ADR-002'nin güncellenmesi, service principal desteğinin doğrulanması, TSB arşivinin volume'a yazılması.

**Faz 1: ortak altyapı.**
- `core.settings` (pydantic-settings; anahtarlar `SecretStr`), `core.http` (httpx + tenacity; kaynak başına hız sınırı; `Retry-After` desteği; tanıtıcı User-Agent; yalnızca geliştirme için disk önbelleği; log ve önbellekte anahtar gizleme), `core.sinks` (`LocalSink`, `VolumeSink`; `INGEST_SINK` ile seçilir), `core.raw` (yol kurma, Parquet yazma, `_original/`), `core.manifest`.
- `ingest.base.Connector` (ad, dataset listesi, `fetch(dataset, since, until)`), kayıt defteri, CLI: `finans-ingest list`, `run --source --dataset --since --until --backfill --dry-run`.
- TSB script'i ortak `Sink`'e taşınır. `.github/workflows/ci.yml`: uv sync, ruff, pytest.
- Kabul: örnek connector ile uçtan uca yerel çalışma; aynı girdiyle ikinci çalıştırma dosya üretmez; CI yeşil.

**Faz 2: Türkiye makro ve piyasa temeli.** EVDS connector'ı ve seri kataloğu; 1 haftalık repo için TCMB HTML tablosu; isteğe bağlı TEFAS (K10). İki bulgu tasarımı etkiliyor: (1) TÜFE Ocak 2026'da 2025=100 bazına geçti; eski bazda yalnızca genel endeks sürüyor, reel getiriler genel endeks üzerinden zincirlenir. (2) KFE ve YKKE'de Türkiye + 19 bölge var (doğu ve orta Anadolu NUTS-1 düzeyinde birleşik), 26 bölge değil. Pipeline iskeleti bu fazda kurulur (Faz 7'den öne alınan dikey dilim): bronze Auto Loader, `silver.macro_series`, `fx_daily`, `cpi_monthly`, `ops.ingest_runs`. Kabul: seriler 2010'dan bugüne silver'da; ikinci çalıştırma satır sayısını değiştirmez.

**Faz 3: BIST (K2, K3, K4 kararlarına bağlı).** Evren ve endeks üyeliği anlık görüntüleri (SCD2), günlük fiyatlar (ham ve düzeltilmiş ayrı), KAP bildirimleri ve finansal rapor yayın zamanları, kurumsal işlemler. Kararlar gelmezse Faz 4 öne alınır.

**Faz 4: ABD.** Evren (Wikipedia güncel listeler ve değişiklik tabloları, CIK anahtarı), SEC companyfacts (backfill toplu zip ile, günlük artımlı API ile), us-gaap eşlemesi (`config/us_gaap_map.yml`, sıralı yedekler; kapsama oranı ilk yüklemede ölçülür), `PriceProvider` soyutlaması (yfinance varsayılan, Tiingo ikinci), FRED.

**Faz 5: Türkiye konut.** KFE, YKKE ve birim fiyatlar (EVDS), TÜİK konut satışları, manuel `konut_ilan` importu. Gold: bölge bazında nominal, reel ve USD değişim, kira getirisi, amortisman süresi, fiyat-kira ayrışması.

**Faz 6: Türkiye otomobil.** TSB Excel arşivinin ayrıştırılması (`tsb_kasko_values`), ODMD satışları, TÜİK taşıt istatistikleri, manuel `oto_ilan` importu. Gold: değer kaybı eğrileri, reel ve USD kasko değeri, değer koruma sıralaması.

**Faz 7: Databricks işleme.** Pipeline'ın tamamlanması: tüm silver tablolar, veri kalitesi kuralları (`expect_or_drop`, kritik anahtarlarda `expect_or_fail`), SQL ile ifade edilen gold materialized view'lar, `ops` tabloları. Tüm kaynaklar `resources/*.yml` içinde; `databricks bundle deploy -t dev` ile kurulur. Kota için: tetiklemeli çalışma, günde en çok iki güncelleme, full refresh yok.

**Faz 8: analitik ve fırsat motoru.** Önce varlık sınıfı karşılaştırması (MVP), sonra faktörler, kompozit skor (`config/scoring.yml`), `gold.opportunities`, backtest (aylık rebalans, işlem maliyeti, point-in-time, sınırlamalar raporu), konut ve otomobil anomalileri. BIST'te TMS 29 etkisi `data_flags` ve gerekçe metninde belirtilir.

**Faz 9: orkestrasyon.** `ingest-daily.yml`: BIST için hafta içi 15:30 UTC (18:30 TSİ); ABD için 22:30 UTC (01:30 TSİ). ABD kapanışı kış saatinde 21:00 UTC olduğundan 00:30 TSİ yerine bir saat sonrasını öneriyorum. `ingest-monthly.yml`, `backfill.yml` (`workflow_dispatch`). Yükleme bitince işleme job'u tetiklenir. Hata olursa Actions bildirimi; `ops.data_freshness` üzerinde SQL alert. Zamanlanmış iş akışları yalnızca varsayılan dalda çalıştığı için bu fazda `main`'e birleştirme gerekir.

**Faz 10: sunum.** Altı AI/BI dashboard, Türkçe örnek sorularla Genie Agent (`genie_agents` bundle kaynağı), haftalık Fırsat Radarı (`gold.weekly_radar` tablosu; repoya yazılmaz). Her çıktıda yatırım tavsiyesi olmadığı notu.

**MVP yolu:** Faz 0 → 1 → 2 → 3 ve 4 → 7 → 8 (varlık sınıfları, ardından faktör skorları ve ilk 20 listesi) → 9. Not: kabul kriterleri faktör skorlarını da istediği için MVP, Faz 8'in yalnızca varlık sınıfı kısmıyla tamamlanmıyor; faktör skorlarını MVP yoluna dahil ettim.

## 8. Test yaklaşımı

- **Önce test.** Her davranış için önce başarısız test, sonra kod. TSB script'i böyle yazıldı (16 test).
- **Ağ yok.** httpx kullanan connector'lar respx ile, `tests/fixtures/{kaynak}/` altındaki kırpılmış gerçek yanıtlarla test edilir. Kütüphane arkasındaki kaynaklar (yfinance) ince bir adaptörün arkasına alınır; adaptör sahte nesneyle, ayrıştırma kayıtlı tablolarla test edilir.
- **Fixture'lar küçük ve anonim.** Ham veri dosyası commit edilmez; fixture'lar birkaç satırlık JSON ya da `tests/fixtures/**/*.csv`.
- **Dönüşümler.** Silver ve gold mantığı `DataFrame -> DataFrame` işlevleri olarak yazılır ve yerel pyspark ile test edilir (`spark` işaretli testler; CI'da ayrı adım).
- **Analitik.** Saf pandas; elle hesaplanmış beklenen değerler. Point-in-time testleri: geleceğe veri eklemek geçmiş tarihli sonucu değiştirmemeli; delist olmuş hisse evrende kalmalı.
- **İdempotency testleri.** Aynı girdiyle iki çalıştırma tek dosya ve tek satır kümesi üretmeli.
- **Gizlilik testi.** CI'da `git log -p` ve çalışma ağacı üzerinde anahtar kalıbı ve veri uzantısı taraması.
- **Canlı duman testleri.** Ayrı, elle tetiklenen bir iş akışı; birim testlerine dahil değil.

## 9. Riskler ve sınırlamalar

- **Free Edition:** günlük kota, tek pipeline, yayımlanmayan dış erişim listesi, kısalan token ömürleri, etkin olmayan hesabın silinmesi riski.
- **Resmi olmayan kaynaklar:** Yahoo, GitHub Actions IP'lerini sınırlayabilir; duman testinde bir BIST günlük çubuğu eksik geldi. KAP'ın `www` adresi bu ortamdan WAF hatası (HTTP 666) döndürdü; Actions'tan davranışı Faz 1 sonunda denenecek.
- **Survivorship:** BIST için geçmiş endeks üyeliği ve delist olmuş hisselerin fiyat geçmişi ücretsiz kaynaklarda yok; backtest raporunda sınırlama olarak yazılacak. ABD'de üyelik geçmişi Wikipedia'dan gelir, delist olmuş hisselerin fiyatı çoğunlukla yok.
- **TMS 29:** 2024'ten itibaren BIST finansalları enflasyon düzeltmeli; dönemler arası büyüme oranları doğrudan karşılaştırılamaz.
- **TÜFE yayın gecikmesi:** bir ayın TÜFE'si izleyen ayın başında yayımlanır; backtest'te yayın tarihi kullanılır.
- **GitHub Actions:** cron gecikebilir; public repoda 60 gün hareketsizlikte zamanlanmış iş akışları durur.
- **Bağımlılık güvenliği:** borsapy'nin eksik bağımlılığının adı PyPI'de boşta; borsapy'yi bağımlılıklardan çıkarmayı öneriyorum.

## 10. Gerekli secret'lar ve senin yapacakların

GitHub Actions secret'ları (değerleri sen girersin; repoya ya da sohbete yazılmaz):

| Secret | Ne için | Ne zaman |
|---|---|---|
| `DATABRICKS_HOST` | Workspace adresi | Faz 1 |
| `DATABRICKS_CLIENT_ID` ve `DATABRICKS_CLIENT_SECRET` | Service principal (OAuth M2M); Free Edition desteklemiyorsa yerine `DATABRICKS_TOKEN` | Faz 1 |
| `EVDS_API_KEY` | TCMB EVDS 3 | Faz 2 |
| `SEC_USER_AGENT` | SEC'in istediği "Ad Soyad e-posta" | Faz 4 |
| `FRED_API_KEY` | FRED | Faz 4 |
| `TIINGO_API_KEY` | İkinci ABD fiyat sağlayıcı (isteğe bağlı, K5) | Faz 4 |
| `FINANS_USER_AGENT` | İsteklerdeki tanıtıcı User-Agent'a iletişim bilgisi eklemek istersen (isteğe bağlı) | Faz 1 |

Senden beklediklerim: bölüm 1'deki kararlar (en acili K1, çünkü TSB arşivinin kalıcı yere yazılması buna bağlı) ve bu planın onayı.
