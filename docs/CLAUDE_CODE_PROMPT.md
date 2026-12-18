# Claude Code ana görev prompt'u: finans-radar

> Kullanım: Claude Code'u repo kökünde aç ve şunu yaz:
> `docs/CLAUDE_CODE_PROMPT.md dosyasını baştan sona oku ve "İlk adım" bölümündeki gibi başla.`

## Rolün

Kıdemli bir veri mühendisi ve kantitatif analist gibi çalış. Bu repo şu an bir iskelet. Görevin, aşağıdaki fazlarla uçtan uca çalışan, kişisel kullanım için bir finans veri ve analiz platformu kurmak: veriyi topla, Databricks'te işle, analiz et ve yatırım fırsatı **tarama sinyalleri** üret.

## Bağlam

- Tek kullanıcı, kişisel ve ticari olmayan kullanım.
- Repo: `github.com/okanberk-dev/finans-radar`. **Repo PUBLIC**: `CLAUDE.md` içindeki gizlilik kurallarına harfiyen uy.
- Databricks: **Free Edition**, tek serverless workspace. Host `databricks.yml` içinde. Katalog `finans`; şemalar `bronze`, `silver`, `gold`, `ops`; volume'lar `finans.bronze.raw` ve `finans.bronze.manual`. Bunlar `sql/00_setup.sql` ile zaten oluşturuldu.
- Free Edition kısıtları (dokümandan tekrar doğrula, ezberleme): yalnızca serverless compute; dış internet erişimi sınırlı sayıda güvenilir alan adıyla kısıtlı (LinkedIn doğrulaması bunu açabiliyor); hesap başına en fazla 5 eşzamanlı job task; her türden 1 aktif Lakeflow pipeline; 1 SQL warehouse (2X-Small); günlük kota aşılınca compute gün sonuna kadar kapanır; R ve Scala yok.
- **Bu yüzden mimari şu:** veri çekme kodu GitHub Actions'ta çalışır (public repo olduğu için dakikalar ücretsiz), ham dosyaları Databricks SDK Files API ile `finans.bronze.raw` volume'una yükler, sonra Databricks'teki işleme job'unu tetikler. Kod runner'dan bağımsız olmalı: dış internet açılırsa aynı modül Databricks job'u olarak da çalışabilmeli.
- Databricks adları değişti: Asset Bundles artık **Declarative Automation Bundles** (CLI komutu yine `databricks bundle`), CLI 1.x sürümünde, pipeline'lar **Lakeflow Spark Declarative Pipelines**, Genie Space'ler artık **Genie Agent**. Güncel sözdizimini dokümandan doğrula.

## Hedefler

1. **Toplama:** BIST ve ABD hisseleri (fiyat, temel veri, şirket bildirimleri), Türkiye makro verileri (kur, enflasyon, faiz, altın), Türkiye konut ve otomobil fiyatları; ayrıca ABD makrosu.
2. **İşleme:** bronze → silver → gold; veri kalitesi kontrolleri; artımlı yükleme.
3. **Analiz:** tüm varlık sınıflarının nominal, reel (TÜFE) ve USD bazlı getirileri; hisse faktör skorları; konut ve otomobilde değer koruma ve anomali analizleri; kurallı fırsat taraması ve basit backtest.
4. **Sunum:** AI/BI dashboard'lar, Genie Agent ve haftalık "Fırsat Radarı" özeti.

## Çalışma şekli

- Kod yazmadan önce `CLAUDE.md` ve `docs/` altındaki tüm dosyaları oku.
- Faz 0'ı bitir, sonra tüm fazların planını `docs/PLAN.md` dosyasına yaz ve **onayımı bekle**. Plan; dosya yapısını, her connector'ın kaynağını ve erişim yöntemini, tablo şemalarını ve test yaklaşımını içersin.
- Her faz sonunda `uv run pytest` ve ruff yeşil olsun, `docs/PROGRESS.md` güncellensin, anlamlı commit'ler at, push et ve bana 3-5 satırlık özet ver.
- Şunlardan önce dur ve bana sor: ücretli servis veya anahtar gerektiren adım; kullanım koşulları belirsiz ya da otomatik toplamayı yasaklayan bir kaynak; katalog, şema veya tablo silme; secret oluşturma. Secret değerlerini ben gireceğim; sen hangi adla neyin gerektiğini söyle.
- Kütüphane ve API kullanımını ezberden yazma: Context7, resmi doküman veya kurulu paketin kaynak koduyla doğrula. Resmi olmayan kütüphanelerin (borsapy, pykap, yfinance) sürümünü sabitle ve kırılmaya karşı hata toleranslı yaz.

## Fazlar

### Faz 0: Ortam ve keşif

- Databricks CLI'yi kur (1.x), `databricks auth login --host <databricks.yml'deki host>` ile OAuth girişini bana yaptır, `databricks bundle validate -t dev` çalışsın.
- Katalog, şemalar ve volume'ların varlığını doğrula.
- Serverless notebook'tan dış erişim testi yap: `evds3.tcmb.gov.tr`, `data.sec.gov`, `api.stlouisfed.org`, `www.kap.org.tr`, `query1.finance.yahoo.com`, `pypi.org`. Hangilerinin açık olduğunu `docs/DECISIONS.md`'ye ADR olarak yaz ve runner kararını teyit et.
- GitHub Actions'tan Databricks'e kimlik doğrulama: önce service principal + OAuth M2M (Free Edition destekliyorsa), olmazsa personal access token. Hangi GitHub secret'larının gerektiğini listele (`DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID` + `DATABRICKS_CLIENT_SECRET` veya `DATABRICKS_TOKEN`, `EVDS_API_KEY`, `FRED_API_KEY`, `SEC_USER_AGENT`).

### Faz 1: Ortak altyapı

- `src/finans_radar/core/`:
  - `settings`: pydantic-settings ile `.env` ve ortam değişkenleri.
  - `http`: httpx + tenacity yeniden deneme, kaynak başına rate limit, açıklayıcı User-Agent, isteğe bağlı disk önbelleği.
  - `sinks`: `LocalSink` (geliştirme) ve `VolumeSink` (`WorkspaceClient().files.upload`). `INGEST_SINK` ile seçilir.
  - `manifest`: her çalıştırma için source, dataset, run_id, satır, byte, başlangıç/bitiş, durum, hata. Volume'a JSON olarak yazılır; pipeline bunu `ops.ingest_runs` tablosuna alır.
- `src/finans_radar/ingest/`: ortak `Connector` arayüzü (ad, dataset listesi, `fetch(dataset, since, until)`), kayıt defteri (registry) ve CLI:
  `finans-ingest list`, `finans-ingest run --source evds --dataset kfe --since 2010-01-01`, `--backfill`, `--dry-run`.
- Ham format Parquet; gerekiyorsa orijinal dosya (JSON/XLSX/PDF) `_original/` altında saklanır. Yol: `/Volumes/finans/bronze/raw/{source}/{dataset}/ingest_date=YYYY-MM-DD/{run_id}.parquet`. Idempotent olmalı.
- Testler: connector'lar için kayıtlı fixture (respx), ağ yok. `.github/workflows/ci.yml`: push ve PR'da uv sync, ruff, pytest.

### Faz 2: Türkiye makro ve piyasa temeli

Her şey bunlarla reelleştirileceği için önce bu faz gelir.

- **TCMB EVDS 3** (anahtar HTTP header'da gider; base URL ve seri kodlarını güncel dokümandan doğrula): USD/TRY ve EUR/TRY (günlük), TÜFE ve Yİ-ÜFE (aylık), politika faizi, mevduat faizleri, **Konut Fiyat Endeksi** (Türkiye, İstanbul, Ankara, İzmir ve 26 bölge), **Yeni Kiracı Kira Endeksi**, birim konut fiyatları, altın fiyatları.
- Gerekirse borsapy ile tahvil faizleri, gram altın ve TEFAS fon verileri.
- silver: `macro_series` (series_code, date, value, frequency, unit, source), `fx_daily`, `cpi_monthly`.

### Faz 3: BIST

- Evren: tüm BIST hisseleri ve endeks üyelikleri (XU100, XU030, katılım endeksleri). Kaynak: borsapy / pykap.
- Günlük OHLCV ve hacim (borsapy; yedek olarak yfinance `.IS`). Bedelsiz, bölünme ve temettü düzeltmeleri: ham ve düzeltilmiş fiyatı ayrı sakla.
- KAP: bildirimler (özel durum, temettü, pay geri alımı, ortaklık yapısı), çeyreklik finansal tablolar (bilanço, gelir tablosu, nakit akışı), **yayın zamanıyla birlikte**.
- silver: `bist_prices_daily`, `bist_corporate_actions`, `bist_financials` (period_end + published_at), `kap_disclosures`, `bist_universe` (tarihçeli; delist olanlar kalır).

### Faz 4: ABD

- Evren: S&P 500 + Nasdaq-100 ile başla; konfigürasyonla genişletilebilsin.
- Temel veri: **SEC EDGAR** `data.sec.gov` (submissions ve companyfacts XBRL; açıklayıcı User-Agent zorunlu, saniyede en fazla 10 istek; backfill için toplu `companyfacts.zip`). us-gaap etiketlerini standart kalemlere eşle: Revenue, GrossProfit, OperatingIncome, NetIncome, OperatingCashFlow, Capex, TotalDebt, Cash, Equity, SharesOutstanding. `filed` tarihini sakla.
- Fiyat: soyut `PriceProvider`. Varsayılan yfinance (resmi değil, hata toleranslı yaz); ücretsiz bir alternatif eklenebilir olsun.
- **FRED**: DGS10, DGS2, FEDFUNDS, CPIAUCSL, UNRATE, VIXCLS ve benzerleri.
- silver: `us_prices_daily`, `us_financials`, `us_macro`, `us_universe`.

### Faz 5: Türkiye konut

- Resmi seriler: KFE (bölgesel), Yeni Kiracı Kira Endeksi ve birim fiyatlar (EVDS); TÜİK konut satış istatistikleri (il bazında, ilk el / ikinci el, yabancılara satış). TÜİK için önce API ya da indirilebilir tablo ara; yoksa manuel import.
- İlan verisi (sahibinden, hepsiemlak, emlakjet vb.): connector yazmadan **önce** robots.txt ve kullanım koşullarını oku. Otomatik toplama yasaksa yazma; bunun yerine `finans.bronze.manual` volume'una benim yükleyeceğim CSV/Excel için şemalı import yap (il, ilçe, mahalle, m², oda, bina yaşı, satış fiyatı, kira, ilan tarihi).
- gold: il ve bölge bazında nominal, reel ve USD fiyat değişimi; kira getirisi (yıllık kira / fiyat) ve amortisman süresi; kira ve fiyat endeksi ayrışması.

### Faz 6: Türkiye otomobil

- **ACİL:** Türkiye Sigorta Birliği (TSB), toplu Excel kasko değer listesi paylaşımını **1 Ocak 2027'de durduruyor**. Bu fazdan bağımsız olarak ilk iş: TSB sitesindeki güncel ve arşiv Excel listelerine erişimi kontrol et, otomatik indirme koşullara uygunsa hepsini `finans.bronze.manual/tsb_kasko/` altına indiren bir script yaz; uygun değilse bana elle indireceğim dosyaların listesini ver. Sonrası için tekli sorgu ekranını otomatikleştirme; koşullar izin vermiyorsa yapma.
- ODMD aylık satış verileri (marka ve segment), TÜİK motorlu kara taşıtları istatistikleri.
- Yeni araç fiyat listeleri (marka siteleri): isteğe bağlı, koşullara bağlı.
- İlan verisi (arabam.com, sahibinden vb.): konuttaki kuralın aynısı.
- gold: marka / model / model yılı bazında değer kaybı eğrileri; kasko değerinin TÜFE ve USD'ye göre reel değişimi; "değerini en iyi koruyan" modeller.

### Faz 7: Databricks işleme

- Tek bir **Lakeflow Spark Declarative Pipeline** (Free Edition'da her türden 1 aktif pipeline): Auto Loader ile volume'dan bronze tablolara; silver'da temizlik, tip dönüşümü, tekilleştirme ve expectations (veri kalitesi kuralları); gold'da analitik tablolar ve materialized view'lar.
- Pipeline uygun değilse serverless job + SQL/PySpark. Seçimi ADR olarak yaz.
- Her şey bundle'da: `resources/*.yml` (pipeline, job'lar, zamanlamalar). `databricks bundle deploy -t dev` ile kurulur.

### Faz 8: Analitik ve fırsat motoru

- **Varlık sınıfı karşılaştırması:** BIST100, S&P 500 (TL'ye çevrilmiş), USD, EUR, altın, konut (KFE), kasko değerleri, mevduat ve TEFAS için 1/3/6/12/36/60 aylık nominal, TÜFE-reel ve USD getirisi. Soru: "Hangi varlık enflasyonu yendi?"
- **Hisse faktörleri** (BIST ve ABD ayrı evren; sektör içi yüzdelik):
  - Değer: F/K, PD/DD, FD/FAVÖK, serbest nakit akışı getirisi
  - Kalite: ROE, ROIC, marj istikrarı, Piotroski F-skoru, Altman Z, net borç / FAVÖK
  - Büyüme: satış, FAVÖK ve hisse başı kâr; yıllık ve çeyreklik
  - Momentum: 12-1 ay, 6 ay, 200 günlük ortalamaya göre konum
  - Risk ve likidite: volatilite, beta, en büyük düşüş, ortalama günlük işlem hacmi
- **BIST'e özel:** TMS 29 enflasyon muhasebesi etkisini not et, USD bazlı değerleme, KAP olay sinyalleri (geri alım, temettü, bedelsiz).
- **Kompozit skor:** ağırlıklar ve kurallar YAML konfigürasyonundan okunur. Çıktı `gold.opportunities` (date, market, symbol, score, alt skorlar, gerekçe metni, uyarılar).
- **Backtest:** aylık rebalans, işlem maliyeti, point-in-time veri, survivorship bias'a dikkat; benchmark'a karşı sonuç `gold.backtest_results`. Aşırı uydurmaya (overfitting) karşı basit tut ve sınırlamaları raporla.
- **Konut ve otomobil:** bölgesel fiyat-kira ayrışmaları, olağandışı hareketler, değer koruma sıralamaları.

### Faz 9: Orkestrasyon

- GitHub Actions (cron UTC yazılır):
  - `ingest-daily.yml`: hafta içi BIST kapanışından sonra (~18:30 TSİ) ve ABD kapanışından sonra (~00:30 TSİ)
  - `ingest-monthly.yml`: makro, konut ve otomobil
  - `workflow_dispatch` ile elle backfill
- Yükleme bitince `databricks bundle run` ile işleme job'unu tetikle.
- Hata olursa Actions bildirimi; `ops.ingest_runs` üzerinden veri tazeliği kontrolü (SQL alert).

### Faz 10: Sunum

- Bundle içinde AI/BI dashboard'lar: (1) varlık sınıfları reel getiri, (2) BIST tarama, (3) ABD tarama, (4) konut, (5) otomobil, (6) veri sağlığı.
- gold tablolar üzerinde Türkçe örnek sorularla bir **Genie Agent**.
- Haftalık "Fırsat Radarı": gold tablolardan markdown özet üret. Repoya commit etme; Databricks'te tablo ya da Actions artefaktı olarak tut.
- Her çıktıda: "Bu bir tarama ve analiz aracıdır, yatırım tavsiyesi değildir."

## Kabul kriterleri

MVP = Faz 0-4 + Faz 7 + Faz 8'in varlık sınıfı kısmı + Faz 9:

- `uv run pytest` ve ruff yeşil; CI yeşil.
- Günlük Actions iş akışı art arda 3 gün başarılı.
- gold'da varlık sınıfı reel getiri tablosu, BIST ve ABD faktör skorları ve ilk 20 tarama listesi dolu.
- Dashboard açılıyor; veri tazeliği 1 iş gününden eski değil.
- Repoda hiçbir secret ya da ham veri yok (`git log -p` üzerinde anahtar kalıpları ara).

## İlk adım

Faz 0'ı yap. Ardından `docs/PLAN.md`'yi yaz, Faz 6'daki TSB uyarısını planın en başına koy ve onayımı bekle.
