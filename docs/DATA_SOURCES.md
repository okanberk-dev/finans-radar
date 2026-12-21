# Veri kaynakları

Durum: 18 Aralık 2026. Her kaynak `finans-ingest list` ile görülebilir. Erişim ve koşul notları
connector dosyalarının başında da yazılıdır.

| Connector | Veri setleri | Kaynak | Anahtar | Not |
|---|---|---|---|---|
| `bist` | `equity_daily`, `indices_daily`, `index_members`, `gold_daily`, `tlref_index` | Borsa İstanbul açık veri dosyaları (`/data/thb`, `/datum/PayEndeksleri.zip`, `/data/kmpbltn`, ...) | Yok | Hisseler 1998-12'den (2015-11'e kadar iki seanslı .xls bültenler birleştirilir, 2005 öncesi fiyatlar YTL'ye çevrilir: fiyat/1.000, tutar/1.000.000, adet/1.000); bültenin günü dosya adından alınır, bazı bültenlerin tarih sütunu `8.06.2020` biçiminde (ADR-031); altın 2018-07'den; TLREF 2019'dan. Telif notu saklamayı kısıtlıyor: repo sahibinin kararıyla yalnızca kişisel kullanım, veri yalnızca özel Databricks volume'unda (ADR-006). |
| `tcmb` | `fx_daily`, `inflation_monthly`, `policy_rates` | tcmb.gov.tr (günlük kur XML'i, enflasyon ve faiz HTML tabloları) | Yok | Kur 1997'den (2005 öncesi eski TL /1.000.000); TÜFE 2005'ten, öncesi FRED'deki OECD serisiyle (TURCPIALLMINMEI) zincirlenir. robots.txt yalnızca arama sonuçlarını kapatıyor. |
| `kap` | `companies`, `financial_reports` | kap.org.tr (şirket listesi Excel'i, bildirim arama API'si, bildirim sayfaları) | Yok | KAP yoğun trafiğin sözleşmeli API'den gelmesini istiyor: istekler arası 3 sn, gecede en fazla 2000 rapor (ADR-028), geçmiş kademeli dolar (yapılandırılmış raporlar 2016 sonundan beri var; arama 2014'ten aylık pencerelerle). Bankalar BDDK düzeniyle ayrı etiket listesinden eşlenir (ADR-030). |
| `tsb` | `kasko_values` | tsb.org.tr Excel dosyaları (`YYYYMMR{n}.xlsx`) | Yok | 2020-04'ten. **Toplu Excel paylaşımı 1 Ocak 2027'de duruyor**; arşiv 18 Aralık'ta volume'a alındı, ham Excel'ler çalıştırıcının kalıcı diskinde de tutulur (`TSB_LOCAL_DIR`, ADR-039). 202406R4'te kodsuz satırlar atlanır. |
| `fred` | `series` | fred.stlouisfed.org anahtarsız CSV | Yok | 25 seri. SP500, VIX ve ICE BofA serileri yalnızca kişisel kullanım içindir. |
| `wikipedia` | `us_universe`, `sp500_changes` | S&P 500 ve Nasdaq-100 bileşen listeleri; "Historical components of the S&P 500" değişiklik tablosu | Yok | CC BY-SA. Çalıştırıcının `WATCHLIST_US` değişkenindeki semboller `WATCH` koduyla eklenir (kişisel izleme listesi, ADR-033). Değişiklik tablosu 2026-08'de ayrı sayfaya taşındı; 2011'den sonrası eksiksize yakın, öncesi seyrek (ADR-040). |
| `sec` | `tickers`, `companyfacts` | data.sec.gov | `SEC_USER_AGENT` | İletişim e-postası içeren User-Agent zorunlu; saniyede en fazla 10 istek. |
| `massive` | `us_daily`, `us_splits`, `us_dividends` | Massive (eski Polygon.io) ücretsiz plan | `MASSIVE_API_KEY` | Dakikada 5 istek, 2 yıl geçmiş, gün sonu. Yahoo'nun veri adresleri robots.txt ile kapalı olduğu için yfinance kullanılmıyor. |
| `evds` | `catalog`, `datagroups` | TCMB EVDS 3 resmi API | `EVDS_API_KEY` | Konut fiyat endeksi, yeni kiracı kira endeksi, birim fiyatlar, faizler. Veri grupları katalogdan ada göre bulunur. |
| `eodhd` | `bist_symbols`, `bist_daily`, `bist_splits`, `bist_dividends` | EODHD kişisel plan (ücretli) | `EODHD_API_KEY` | İsteğe bağlı ikinci BIST fiyat kaynağı. |
| `nasdaqtrader` | `us_listings` | nasdaqtrader.com sembol dizini (`nasdaqtraded.txt`) | Yok | ABD'de işlem gören tüm hisse ve ETF'ler, borsa ve Nasdaq katmanı. robots.txt yok, dosya herkese açık yayımlanıyor. |
| `tiingo` | `us_history` | api.tiingo.com günlük fiyat | `TIINGO_API_KEY` (ücretsiz hesap) | Nasdaq-100 + S&P 500, 1962'ye kadar. Ücretsiz plan: saatte 50, günde 1000 istek, ayda 500 sembol; kişisel kullanım, paylaşım yok. Gece kademeli dolar (çalıştırma başına 240 sembol). |
| `tuik` | `dataflows`, `housing` | TÜİK Veri Portalı SDMX REST (nsiws.tuik.gov.tr) | `TUIK_API_KEY` (Veri Portalı'nda SMS doğrulamasıyla, ücretsiz) | Akışlar kimlikle seçilir: konut satışları (il/ilçe, ilk el/ikinci el, ipotekli), yabancılara satış (il/ilçe), inşaat maliyet ve üretim endeksi, ilçe nüfusu, motorlu taşıt kayıtları (marka, model yılı, il). Servis `format` parametresine rağmen SDMX-ML Generic Data (XML) döndürebiliyor; ikisi de ayrıştırılır. robots.txt tüm botlara izin veriyor. |
| `wikipedia` (ek) | `de_universe`, `dax_annual` | en.wikipedia.org DAX, MDAX, SDAX sayfaları | Yok | Almanya için yalnızca üye listeleri ve 1950'den DAX yıllık kapanışları (CC BY-SA). TecDAX sayfasında tablo yok. |

## Haberler ve olay açıklamaları (site)

- **Şirket haberleri:** yalnızca KAP bildirimleri (`kap.disclosures`) ve SEC bildirimleri (`sec.filings`); sert fiyat hareketlerinin altında, yayın zamanına göre listelenir.
- **Seçilmiş piyasa olayları:** `web/app/events.py` içinde elle derlenmiş, her biri kaynak bağlantılı kısa özetler (Türkiye ve ABD). Metinler kendi cümlelerimizdir; haber sitelerinden metin kopyalanmaz, sayfalar otomatik taranmaz. Kaynak denetimi için 111 bağlantı bir kez, saniyede en çok bir istekle ve açıklayıcı User-Agent ile indirildi; 403 veren siteler (CNBC, UPI, Gazete Oksijen) zorlanmadı, o kayıtların kaynağı değiştirildi. İndirilen sayfalar repoda tutulmaz. Resmi endeks rakamlarının sağlaması için FRED `SP500` serisi (anahtarsız CSV), Wikipedia'daki S&P 500 en büyük günlük değişimler tablosu ve Endeks24'ün BIST 100 tablosu kullanıldı (ADR-022).
- **Haber araması:** olayların yanındaki "haberlerde ara" bağlantısı, tarih aralığı verilmiş bir Google Haberler aramasını kullanıcının tarayıcısında açar. Site arama sonuçlarını çekmez ve saklamaz (ADR-022).

## Kullanılmayan kaynaklar

- **Almanya günlük fiyatları:** Deutsche Börse açık veri seti (AWS, `deutsche-boerse-xetra-pds`) artık güncellenmiyor; Börse Frankfurt sitesinin API'si bot korumalı başlıklar istiyor. Ücretsiz ve kurallara uygun toplu Xetra fiyatı yok. Seçenekler ücretli: EODHD All World (19,99 $/ay, bağlayıcısı hazır), Twelve Data Grow (29 $/ay). Repo sahibi şimdilik ücretsiz kısmı seçti.
- **Alman şirket bilançoları:** filings.xbrl.org ESEF deposunda Almanya yok (Almanya ESEF raporlarını Unternehmensregister'a veriyor, toplu erişim yok).
- **archive.org üzerinden ilan siteleri:** sahibinden, hepsiemlak, emlakjet ve arabam'ın otomatik erişim yasağını arşiv kopyaları üzerinden aşmak yasağın etrafından dolaşmak olur; ayrıca kopyalar mahalle analizi için çok seyrek. Kullanılmaz (ADR-009).
- **Mahalle bazında piyasa fiyatı:** Resmi ve ücretsiz toplu kaynak yok. Emlak vergisi arsa m² birim değerleri sokak bazında belirleniyor ama her belediye ayrı sorgu ekranında yayımlıyor, toplu veri yok. Endeksa/REIDIN ticari. En ince resmi düzey: TÜİK ilçe satış adetleri ve TCMB il/bölge konut fiyat endeksi (EVDS).

| Kaynak | Neden |
|---|---|
| sahibinden.com | robots.txt Claude ajanlarını (ClaudeBot, Claude-User, anthropic-ai) adıyla tamamen engelliyor; bot koruması var. |
| hepsiemlak | Kullanım koşulları yazılı izin olmadan robot, örümcek veya otomatik araçla içerik izlemeyi ve kopyalamayı yasaklıyor. |
| emlakjet | Kullanım koşulları 6.2: robot, crawler, veri madenciliği ve ekran kazıma yazılımları yasak. |
| arabam.com | Arama sayfaları robots.txt ile kapalı; üyelik sözleşmesi veritabanının FSEK kapsamında korunduğunu belirtiyor. |
| TradingView, Yahoo Finance, İş Yatırım (`/_layouts/`), doviz.com API, Stooq | robots.txt ya da koşullar otomatik erişimi kapatıyor veya bot doğrulaması var. Bu yüzden borsapy ve yfinance da kullanılmıyor. |
| TÜİK veri portalı | Bu ortamdan erişilemedi; konut satışları EVDS üzerinden alınacak. |
| GDELT haber API'si | Bu ortamdan erişilemedi; Türkçe kapsamı sınırlı. Haberler için KAP/SEC bildirimleri ve arama bağlantıları kullanılır (ADR-022). |
| Haber siteleri (otomatik tarama) | Telifli içerik; kullanım koşulları otomatik kopyalamaya izin vermiyor. Yalnızca bağlantı verilir. |
| Databricks'ten doğrudan çekme | Free Edition serverless'ta yalnızca PyPI, GitHub ve FRED'e erişim var (18.12.2026 testi). |

## Genel kurallar

- Açıklayıcı User-Agent, alan adı başına hız sınırı, üstel geri çekilmeli yeniden deneme (`core/http.py`).
- Gün bazlı dosyalar daha önce indirildiyse tekrar istenmez (idempotent; `--force` ile zorlanır).
- Anahtarlar hata mesajlarında ve log'larda maskelenir (`core/redact.py`).
- Kaynak verisi repoya konmaz; testler sahte örneklerle çalışır.
