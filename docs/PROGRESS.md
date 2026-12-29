# İlerleme

## 2026-12-29

### Yapay zekâ duraklatıldı (ADR-048)

- Kullanıcı isteğiyle Claude sinyalleri, haftalık özet, yeniden bakış ve haber puanı durdu: `AI_ENABLED` varsayılan kapalı, istek gitmez, harcama yok. Sitede yapay zekâ bölümleri gizli, kayıtlar duruyor.
- **Devam etmek için:** repo sahibi isteyince Coolify `finans-radar-web`'de `AI_ENABLED=1` ve yeniden dağıtım. O zamana kadar yapay zekâ işlerine dokunulmaz.

## 2026-12-24 (on birinci tur)

### Bütün ABD hisseleri adıyla ve bilançosuyla (ADR-047, ADR-042 Değişiklik 5)

- **Liste:** `/abd` şirket adının ilk harfine göre A-Z gezilir; arama ~5.600 hissenin hepsinde ada göre çalışır. Üstteki arama kutusu iki piyasaya bakar, tek karşılık varsa sayfası doğrudan açılır.
- **Bilanço:** `sec.companyfacts` artık endeks dışındaki ~5.000 şirketi de indirir. İlk yük `ops/ingest_request.txt` ile bir kez (~1-1,5 saat), sonra haftada yalnızca yeni rapor verenler.
- **Yeni veri seti:** `massive.us_tickers` (hisse türü; haftalık, ~12 istek).
- **Bulunan ve düzeltilen veri hataları:** genel kurul belgesindeki ölçeksiz kâr (Medtronic), yıllar önce bırakılmış kalemler (Berkshire'ın hisse sayısı), bankalarda faiz gelirini atlayan satış. Yayından sonra bu şirketlerin sayıları ve notları değişir.
- **Karşılığı olmayan hisse açıkça söylenir:** ADR, yatırım fonu, SPAC, dolar dışında raporlayan ve hisse sayısı bilinmeyen şirketlerde karne nedenini sade cümleyle yazar.
- **Değişmeyenler:** strateji testinin evreni, yapay zekânın kapsamı (portföy ve izleme listesi), `sec.filings` kapsamı.
- **Doğrulama:** bağlayıcı gerçek SEC yanıtlarıyla 46 şirkette denendi (ikinci çalıştırmada hiç dosya inmedi); site 5.571 gerçek şirket adıyla 390 ve 1280 px'te denendi, liste sayfası 0,24 sn. Yapay zekâ çağrısı yapılmadı.
- **Yayından sonra bakılacak:** ilk yükün hatasız bitmesi, `us_fundamentals` satır sayısı, `us_screen` notlarının dağılımı.

## 2026-12-24 (onuncu tur)

### Sade görünüm, BIST temettü düzeltmesi, yaklaşan günler (ADR-044, ADR-045, ADR-046)

- **Sade görünüm:** hisse sayfası soru-cevap karnesiyle açılır; listeler, ana sayfa, portföy, varlıklar, "Ya alsaydım?", konut, otomobil, krizler, stratejiler ve hareketler gündelik dile çevrildi. Terimlere dokununca açıklama kutusu açılır (sözlük: 69 terim). Eski sayılar "Bütün sayılar" altında.
- **Yeni bilgi, yeni kaynak olmadan:** sektör, düzenli temettü ve katılım uygunluğu (endeks üyeliklerinden); aynı iş kolundaki şirketler; BIST'te temettü günleri ve son 12 aydaki ödeme sayısı (bültenin işaretinden); sıradaki faiz kararı ve enflasyon günleri, hisselerin beklenen bilanço günü.
- **Bulunan veri hatası:** BIST temettüleri Kasım 2016'dan beri hiçbir getiriye girmiyordu, %25'ten küçük bedelsizler düşüş görünüyordu. Pipeline düzeltildi, 2016'nın gerçek düzeltmeleriyle ölçüldü. **Yayından sonra** BIST getirileri, strateji karneleri ve sıralamalar değişir.
- **Yayını duran otomobil listesi:** TSB listesi 1 Ocak 2027'de duruyor; site eski yılı "son 12 ay" diye göstermez, sayfa listenin hangi ayda kaldığını yazar.
- **Yapay zekâ yalnızca ABD, harcama kısıldı (ADR-040 Değişiklik 3):** BIST koddan kapalı, eski BIST sinyalleri sitede görünmez. Pazar işi yalnızca portföy (20 aday çıktı), Opus `high` → `medium`, özet `xhigh` → `low`, sınırlar yarıya indi. ABD hisse sayfasında "Yapay zekâ ne diyor?"; Claude'un metinleri gündelik dille ve kısa. Testler sahte istemciyle, gerçek çağrı yapılmadı.
- **Yayın öncesi inceleme:** bağımsız bir gözden geçirmenin bulguları doğrulanıp düzeltildi: bilançosu olmayan hissede yapılmamış kıyas, BIST'te "son 12 ay" denen yılbaşından bu yana sayılar, satış önerisi gibi okunan hedef uyarısı, telefonda sıralama yerine açıklama açan sütun başlıkları. Liste sayfaları yayındakinden hafif (satır başına 1,5 KB). Yayındaki kodla kurulan veri klasörü yeni kodla açılıp bütün sayfalar denendi; yeni tablolar gelmeden de çalışıyor.
- **Canlı durum (24.12, salt okuma):** iki uygulama sağlıklı. KAP bilançosu 424 hissede, KAP gecede ~100 rapordan sonra bağlantıyı kesiyor: bilançosu eksik hisseler birkaç gecede tamamlanır, geçmişin dolması aylar sürer.
- **Doğrulama:** site testleri ve PySpark testleri yeşil, ruff temiz; sayfalar 390 ve 1280 px'te ekran görüntüsüyle incelendi.
- **Karar bekleyen:** TSB toplu kasko listesi 1 Ocak 2027'de duruyor; kesin temettü tutarı için KAP bildirimleri ya da EODHD.

## 2026-12-21 (dokuzuncu tur)

### Sinyal üretmeyen stratejiler: kök nedenler ve düzeltmeler (ADR-043, ADR-042 Değişiklik 3)

- **BIST bilanço sonrası kayma:** yeni `kap.report_dates` (rapor takvimi, içerik indirilmeden, 2009-06'dan), `silver.kap_report_dates`, site tablosu `kap_report_dates`. Motor hisse ve dönem başına ilk yayımı kullanır.
- **Massive:** `next_url` imleci kayboluyordu, bölünme ve temettü listeleri 1000 satırda kesikti; düzeltildi, geçmiş `--force` ile yeniden inecek (istek dosyası).
- **Senkron:** yeni sürümün eklediği tablo hemen istenir, gelince stratejiler yeniden derlenir.
- **Çalıştırıcı:** yeniden dağıtımın kestiği zamanlanmış iş açılışta sürer; haftalık `kap-bosluk` işi eksik KAP aylarını doldurur.
- **Görünürlük:** sinyal ya da karar yoksa nedeni meta kaydında (`coverage`) ve `strateji` görevinin çıktısında.
- **Tasarım:** `/sinyaller`, hisse ve portföy kartları sadeleşti: en üstte tek cümlelik sonuç, kural başına tek satır. Hisse ve portföyde yalnızca kanıtı olan kurallar öne çıkar, ötekiler kapalı listede. Teknik ölçüler ve eksik verinin nedeni ekranda değil: `strat_karne`, `docs/STRATEJI_SONUCLAR.md` ve `strateji` görevinin çıktısı. Rozet yalnızca sinyaldir, durum nokta ve yazıdır.
- **AL sepeti hesabı:** kuralın hiç sinyal vermediği pencereler atlanıyordu; belgelendiği gibi artık ölçütte beklenir. Yalnızca birikimli eğri ve yıllık getiri tablosu etkilenir; sinyaller, t, Deflated Sharpe ve durumlar aynı.
- **Doğrulama:** 356 test ve ruff yeşil (yerelde; GitHub Actions hesap kilidi yüzünden çalışmıyor). KAP takvimi gerçek siteden üç ayla denendi. Canlı sonuç yayından sonra `docs/STRATEJI_SONUCLAR.md`'ye yazılacak.
- **Açık kalan:** BIST kârlılık KAP içeriklerinin dolmasını bekler; ABD testi hâlâ yalnızca bugünkü endeks üyeleri.

## 2026-12-21 (sekizinci tur)

### Kalan açıklar: geç kayıt, ABD bilanço ve kârlılık, haber puanı, gizlilik (ADR-042 Değişiklik 2)

- **Canlı durum (kod yazmadan önce):** site 16:13 UTC senkronunda 18.12'yi aldı (Claude sinyali `as_of 2026-12-18`, 10 iş 0,097 USD); günlük çekimde `fred.series` 25 dosya başarılı; `sec_filings` 86.670 satırla geldi. Çalıştırıcıda `massive.us_splits --backfill` isteği 15:47'den beri bitmeden sayfalıyordu (sayfalama döngüsü, aşağıda).
- **Geç kayıt:** işlem günü veride yokken kaydın son tarihi boş kalıyordu; 17.12 kayıtları (21.12'de yazıldı) `late: 0` görünüyordu. Son tarih artık takvimden tahmin edilir (NYSE tatilleri, BIST sabit tatilleri); bu kayıtlar geç sayılır, karneye girmez. Test eklendi.
- **ABD bilanço sonrası kayma:** 8-K madde 2.02 kabul zamanları; `sec.filings` artık eski başvuru sayfalarını da okur (2004-08'den beri, şirket başına bir kez).
- **ABD kârlılık:** `sec_pit` (SEC değerleri `filed` günüyle) ve point-in-time brüt kâr / varlıklar; geç gelen eski yıl düzeltmesi sinyali geri çekmez. Test eklendi.
- **haber_llm:** `web/app/news_llm.py`, Haiku 5.5 Batch, ortak günlük tavan içinde (alt sınır 0,25 USD); varsayılan açık, yalnızca portföy ve izleme listesi; yalnızca ileriye (son 48 saat, açılış anından sonra). Coolify görevi `haber-puani` eklenecek. Tahmini maliyet portföyle ayda ~0,02-0,04 USD, likit evrenle ~0,9 USD.
- **Hayatta kalma yanlılığı:** ücretsiz kaynaklarla giderilemedi; `/sinyaller` sınırlar bölümünde ve ADR'de açıkça yazıldı.
- **Massive:** sayfalama tekrar eden imleçte, aralık dışı sayfada ve 120 sayfada durur.
- **Gizlilik:** belge, yorum ve testlerdeki portföy sembolleri, ağırlıklar ve kişisel alan adı genel örneklerle değişti; Databricks adresi `databricks.yml`, iş akışları ve Dockerfile'dan çıktı (`DATABRICKS_HOST` ortam değişkeni; GitHub'da repo değişkeni gerekir). Eski değerler git geçmişinde duruyor.
- 343 test geçti, ruff temiz.

## 2026-12-21 (yedinci tur)

### Strateji sinyalleri ve ileriye kayan test (ADR-042)

- Literatür notu `docs/STRATEJI_ARASTIRMA.md`; 8 strateji ve parametreleri sonuç görülmeden ADR-042'de sabitlendi.
- `web/app/strategies/`: motor (DuckDB, 15 işlem gününde bir, 5/15/21 gün ufuk, maliyet ve spread, TL / reel TL / USD), istatistikler (Newey-West t, Sharpe, en büyük düşüş, Deflated Sharpe, PBO), son yıllar ayrı test dönemi (2024+), ileriye dönük kayıt ve otomatik puanlama.
- Hesaplar web isteğinde yapılmaz: senkron sonrası ayrı süreç `python -m app.strategies calistir` hazır tabloları yazar. `/strateji` artık Claude isabetini önbellekten okur.
- Site: hisse ve portföy sayfalarında "Strateji sinyalleri" kartı, `/sinyaller` karşılaştırma sayfası.
- Testler: ileriye bakma (gelecekteki veri değişince/kesilince geçmiş sinyaller aynı), haber zamanlaması, istatistikler, maliyet, arındırma, ileriye dönük kayıt, sayfalar.
- Kapalı: `haber_llm` (puanlayıcı yazılmadı); ABD `karlilik` (yayım tarihli brüt kâr yok).
- Gerçek veride ilk sonuç (`docs/STRATEJI_SONUCLAR.md`): hiçbir strateji "Kanıt var" eşiğine ulaşmadı; BIST düşük oynaklık ve trend zayıf kanıt, momentum ve RSI çalışmıyor, ABD'de hiçbiri çalışmıyor (hayatta kalma yanlılığı). Kârlılık ve bilanço sonrası kayma muhtemelen KAP geçmişi kısa olduğu için ölçülemedi. Coolify'a `strateji` görevi eklendi; canlı derleme 21 sn.

## 2026-12-21 (altıncı tur)

### Canlı ortam düzeltmeleri (ADR-041)

- **Claude sinyali:** portföy ağırlığı bütün portföy değerinden; taramada olmayan portföy hisselerine de sinyal.
- **Portföy:** taramada olmayan portföy hisseleri için yedek Tiingo fiyat geçmişi, sembol doğrulaması, veri yokken boş durum sayfası; elle girilen fiyat "kapanış" diye gösterilmez.
- **Anlık fiyat:** Tiingo IEX tek istek, saat/gün/ay payları, 429 yönetimi, plansız kapanış; Portföy, Radar, ABD listesi ve detay sayfasında saatle.
- **Veri:** FRED resmi API (`FRED_API_KEY`), EODHD isteğe bağlı, KAP rapor sırası ve durma kuralı, SEC UA ASCII ve `ifrs-full`, sınıf hisseleri toplamı, bölünme sonrası hisse başı düzeltme, aykırı değerler boş; Tiingo geçmiş işi aylık 400 sembol ve seans dışı; ABD evreni günlük ve yarım liste yazılmaz; temettüler ay ay; bölünmeler günlük.
- **Site:** IFRS raporlayan şirketin detay sayfası eksik alanda çökmez; eksik tablolar saatte bir denenir ve Veri durumu nedeni yazar; 2026 bölünmeleri listesi.
- `kap_news`/`sec_filings`: pipeline kodu doğru; KAP bildirimleri 21.12 13:06 UTC'de ilk kez yüklendi (13:16 güncellemesi), SEC başvuruları `SEC_USER_AGENT` eklenip çalıştırıcı yeniden başlayınca gelir.
- **Canlıda gereken:** çalıştırıcıya `FRED_API_KEY`; çalıştırıcının yeniden başlatılması (`SEC_USER_AGENT` 13:02 açılışında yoktu); sitede `SITE_PASSWORD` için Buildtime kapatılmalı; isteğe bağlı sitede `WATCHLIST_US`.

## 2026-12-21 (beşinci tur)

### Coolify görevleri eklendi; Claude sinyali 2 USD, yalnızca ABD, adaylar Nasdaq'tan (ADR-040 Değişiklik 2)

- Kod zaten `main`'de ve iki uygulamada yayındaydı (df51204). Coolify'a `finans-radar-web` görevleri eklendi: `seans-ici-fiyat` (`*/10 13-21 * * 1-5`) ve `claude-sinyal` (`20 6-18 * * *`); `ops/web_tasks.yml` güncel.
- **İlk ücretli çalışma:** `claude-sinyal` denemek için elle çalıştırıldı; 17 Aralık verisi son kapanmış seanstan bir işlem günü geride olduğu için taze sayıldı ve Batch gitti (portföy hisseleri, 5 aday, 10 BIST 100). Ayrılan en kötü durum 2,97 USD, gerçek maliyet **0,172 USD**. Görev kapatılıp sonuçlar elle toplandı, yeni ayarlar yayına alınınca yeniden açıldı.
- **Kullanıcı kararı:** tavan 2 USD (`AI_DAILY_BUDGET_USD=2`, Coolify); BIST Claude analizinden çıktı (`AI_MARKETS=abd`, varsayılan); sıra önce portföy sonra ABD adayları; adaylar yalnızca Nasdaq'ta listelenen likit hisseler (`AI_CANDIDATE_EXCHANGE=NASDAQ`, sitedeki `us_exchange`). Kuyruktaki 90 BIST 100 işi bir sonraki çalıştırmada düşer. Sunucuda `--kuru` ve `--durum` ile doğrulandı: adaylar CINF, APA, HAS, REGN, FOXA (hepsi Nasdaq).
- Testler: 269 geçti (yeni: varsayılan yalnızca ABD ve BIST kuyruğunun düşmesi, borsa süzgeci); ruff temiz.
- **Bekleyen (yalnızca repo sahibinde olan değerler):** `finans-radar-ingest`'te `DATABRICKS_TOKEN` (tam yetkili PAT), `TIINGO_API_KEY`, `MASSIVE_API_KEY`, `EVDS_API_KEY`, `SEC_USER_AGENT` ("Ad Soyad eposta"), isteğe bağlı `TUIK_API_KEY`; `finans-radar-web`'de `TIINGO_API_KEY`. Bunlar girilmeden veri 17 Aralık'ta kalır; ABD verisi 21 Aralık akşamı eskir ve Claude yeni sinyal üretmez. GitHub Actions hâlâ faturalama kilidinde. Coolify'da kapalı duran geçici `claude-sinyal-kontrol-gecici` görevi silinebilir.

## 2026-12-21 (dördüncü tur)

### Claude sinyali: 3 USD günlük tavan, öncelik kuyruğu, BIST 100 (ADR-040 değişikliği)

- `AI_DAILY_BUDGET_USD=3` Coolify'da `finans-radar-web`'e eklendi; kod yayına alınana kadar etkisiz.
- **Kuyruk:** işler öncelik sırasıyla bekler (ABD portföyü, BIST portföyü, izleme, haftalık özet, ABD adayları, BIST 100). Tavana sığan kısım gönderilir, sonuç gelince açılan bütçeyle sıradakiler bir sonraki saatlik çalıştırmada gider.
- **BIST:** portföydeki BIST hisseleri her gün, BIST 100 üyeleri en uzun süredir incelenmeyenden başlayarak (7 gün içinde incelenen hariç). Ayrı sistem istemi; veri dosyası TL, reel TL ve USD bazında; KAP bildirimi ve bilanço yayım zamanına göre (as_of günü 18.00'den öncekiler); TÜFE yayımlandıktan sonra kullanılır.
- **Site:** BIST satırlarında sinyal kartı; Strateji sayfasında isabet pazar başına (BIST: eşit ağırlıklı sepete göre, getiri üç bazda). Ekran görüntüsüyle denetlendi.
- `--kuru` artık kuyruğun tamamını türlere göre en kötü maliyetiyle ve bugünkü bütçeyle gidecek ilk işi gösterir.
- Testler: 267 geçti (yeni: kuyruk sırası ve bekleme, BIST veri dosyası, TÜFE yayım günü, BIST tazeliği, BIST 100 sırası, iki pazarlı kart ve isabet); ruff temiz.
- **Ücretli çağrı yapılmadı, hiçbir şey çalışmıyor.** Bekleyen: veri anahtarları (Engeller 1), dalın `main`'e alınması ve yeniden dağıtım, sitede `TIINGO_API_KEY`, Coolify'da `seans-ici-fiyat` ve `claude-sinyal` görevleri.

## 2026-12-21 (üçüncü tur)

### Claude ile ABD analizi: kod (ADR-040, plan 1-7)

- **Evren:** silver ABD evreni Nasdaq dizinindeki adi hisselerle genişledi (`LISTED`, sitede "Diğer ABD"); Aralık dizininde 5.576 adi hisse. Endeks etiketleri korunur.
- **Tarama:** `us_screen` tüm evrende; likidite süzgeci (20 günlük ortalama işlem hacmi en az 5 milyon USD, fiyat en az 1 USD), sıra ve yüzdelikler yalnızca likitlerde. `ticker` artık fiyat sembolü, SEC sembolü `sec_ticker`. `/abd` ilk 1.000 hisseyi gösterir, arama tüm listede.
- **Seans içi fiyat:** `web/app/realtime.py` (Tiingo `/iex`, NYSE takvimi, aylık bayt sınırı); portföy fiyatı ve uyarılar buna göre. Ortadan kalkan uyarı 12 saat hatırlanır (ADR-035 değişti).
- **Claude tarama sinyali:** `web/app/ai_signals.py`; günlük Sonnet 5.5 Batch (portföy + yeni AL adayları), Pazar Opus 5.5 Batch (portföy + ilk 20) ve portföy özeti, tetik geçilince yeniden bakış. Önbellekli sistem istemi, JSON şeması, günlük USD tavanı (`AI_DAILY_BUDGET_USD`, varsayılan 0 = istek yok), veri eskiyse istek yok. `--durum`, `--kuru`, `--yeniden SEMBOL`.
- **Site:** portföyde sinyal kartı, izleme listesinde Claude sütunu, haftalık özet; sinyal değişince ve tetik geçilince uyarı. Strateji sayfasında ileriye dönük isabet (21 ve 63 işlem günü, S&P 500'e göre; FRED `SP500` `sp500_daily` olarak senkronlanır).
- **Zamanlama:** `ops/web_tasks.yml` (sitenin Coolify görevleri: bildirim, seans içi fiyat, Claude).
- Testler: 260 geçti (yeni: `test_web_ai_signals.py`, `test_web_realtime.py`, evren ve likidite testleri); ruff temiz.
- **Hiçbir ücretli çağrı yapılmadı, hiçbir şey çalışmıyor.** Bekleyen: `finans-radar-ingest` veri anahtarları (plan Engeller 1); sitede `TIINGO_API_KEY` ve `AI_DAILY_BUDGET_USD`; yeniden dağıtım; Coolify'a `seans-ici-fiyat` ve `claude-sinyal` görevleri; Tiingo `/iex` yanıt boyutunun sunucuda ölçülmesi.

## 2026-12-21 (ikinci tur)

### Claude ile ABD analizi: plan (ADR-040)

- Maliyet pilotu yapıldı (~1,70 USD): Opus 5.5 xhigh hisse başına 32.000 çıktı token'ında metin üretmeden kesildi; Sonnet 5.5 medium tam analizi 0,137 USD'ye yazdı.
- Karma düzen kabul edildi (yalnızca ABD, günlük AL/TUT/SAT, tüm ABD evreni, Tiingo anlık fiyat); tahmini 55-80 USD/ay. Plan ve devam talimatı `docs/AI_ANALIZ_PLANI.md`.
- `ANTHROPIC_API_KEY` Coolify'da `finans-radar-web`'e eklendi; kullanan kod yok, yeniden dağıtım yapılmadı.
- **Bekleyen:** `finans-radar-ingest` veri anahtarları hâlâ girilmemiş; kod yazılmadı.

## 2026-12-21

### Investa tasarım dili (ADR-039)

- Site, Investa fintech kitinin ölçüleriyle yeniden giydirildi:
  - koyu zemin ve kart katmanları, limon yeşili vurgu, Satoshi yazı ailesi;
  - hap biçimli ikonlu menü, ikon düğmeleri (arama, uyarılar, hesap);
  - 12/24/16 piksellik köşeler.
- **Ana sayfa:** "Radar" başlığı altında dört KPI kartı: portföy, uyarılar, yıllık enflasyon, son işlem günü.
- **Portföyüm:**
  - KPI kartları: toplam değer, son gün, kâr/zarar, 12 ayda en iyi ve en zayıf hisse;
  - BIST/ABD sekmeli, açılır satırlı pozisyon listesi;
  - halka dağılım grafiği;
  - analiz kartlarında risk çubuğu;
  - numaralı uyarılar ve "Bulgu" kartları.
- **Giriş sayfası** aynı dile taşındı.
- **Grafikler:** nominal limon, reel turuncu, dolar mavi; kesikli ızgara, degrade alanlar.
- **Kitten bilinçli sapmalar:**
  - soluk metin kontrast için açıldı;
  - kategorik renk sırası renk körlüğü denetimine göre değişti;
  - Investa adı ve logosu kullanılmadı.
- **Denetim:** bütün sayfalar 1440, 390 ve 320 piksel genişlikte ekran görüntüsüyle kontrol edildi; yatay taşma yok.
- 230 test, ruff temiz.

## 2026-12-20 (dördüncü tur)

### Portföyün geçmişi, kriz testi, dengeleme

- **Bu portföy son bir yılda (ADR-037):** bugünkü adetlerle bir yıllık değer eğrisi ve piyasa kıyası (başlangıç = 100), en büyük düşüş, kötü bir gün, beta, oynaklık ve tek cümlelik yorum; hangi hisselerin hesapta olduğu yazılır.
- **Geçmiş krizlerde bu hisseler:** kriz pencerelerinde bugünkü ağırlıklarla getiri, piyasa, en çok düşen hisse ve kapsam.
- **Dengeleme hesabı:** tek hisse sınırını aşan pozisyonda sınıra inmek için satılacak adet ve tutar.
- **3 aylık kırılım uyarısı** ve her kartta son 3 ayın aralığı (dip, zirve, bugünkü yer) ile 200 günlük ortalama.
- Sorgu aracına `abd_sicramalar` (düzeltilmiş ABD serisinde günlük %40'tan büyük sıçramalar) eklendi. Sunucuda çalıştırıldı ve iki hata buldu (ADR-038): bazı 2025 bölünmeleri düzeltmeye girmemiş (NOW, IBKR, TPL) ve Massive'in sembol devirleri Tiingo geçmişini eziyor (BNY). Pipeline'da Tiingo dönemi önceliği ve aylık tam pencere bölünme/temettü işi eklendi; pipeline bir sonraki çalışmasında düzelir.
- Kriz testi işlem hacmi sıfır olan günleri saymaz (işleme kapalı hisse, ör. 2022'de aylarca kapalı kalan bir hisse, pencerede "işlem görüyor" sayılmıyordu). Sorgu aracına `abd_fiyat SYM BAŞ BİTİŞ`.
- Türkçe sayı ekleri ("%26'sı", "%47'sini") okunuşa göre; kriz tablosunda kapsamı düşük satırlar soluk, piyasa sütununun hayatta kalma yanlılığı not edildi.
- 229 test, ruff temiz.

## 2026-12-20 (üçüncü tur)

### Telefona bildirim, portföy analizi

- **Telefon bildirimi (ADR-035):** portföy uyarıları Web Push ile telefona gelir; hiçbir servisten anahtar gerekmez. iPhone'da site ana ekrana eklenip oradan açılınca "Bildirimleri aç" çalışır. Coolify görevi günde iki kez yeni uyarıları tek bildirimde gönderir; aynı durum bir kez bildirilir.
- **Portföy analizi (ADR-036):** etkin hisse sayısı, en büyük iki pozisyon, trend ve oynaklık göstergeleri; hisselerin birlikte hareketi dahil sade cümleli bulgular; her hisse için bir yıllık fiyat grafiği (200 günlük ortalamayla), getiri ve risk ölçüleri ve tarama sinyali.
- **Doğrulama:** zirveden sert düşüşler ve bir bölünme düzeltmesi sunucudaki veride kontrol edildi. Sorgu aracına `abd_aylik SYM` eklendi.
- **Bekleyen:** GitHub Actions hesap faturalama kilidinde (işler başlamıyor). Coolify çalıştırıcısının anahtarları (Databricks tam yetkili erişim anahtarı, EVDS, Tiingo, Massive, TÜİK, SEC iletişim adresi) girilene kadar veri 17 Aralık'ta kalır.
- 222 test, ruff temiz.

## 2026-12-20 (ikinci tur)

### Portföy, uyarılar, ferah tasarım

- **Portföyüm (ADR-032):** `/portfoy` toplam değer (dolar ve TL), son gün değişimi, kâr/zarar, dağılım çubuğu, hisseler tablosu (12 ay, zirveden uzaklık, 200 günlük ortalama), alıştan bu yana getiri üç bazda ve izleme listesi. `/portfoy/duzenle` formu: adet, ortalama maliyet, alış tarihi, zarar-kes, hedef, alım seviyesi, elle son fiyat. Pozisyonlar repoda değil, sitenin kalıcı klasöründe; ilk içerik `PORTFOLIO_SEED` ortam değişkeninden.
- **Uyarılar:** kendi kuralların (zarar-kes, hedef, alım seviyesi, tek hisse sınırı) ve fiyat durumları (200 günlük ortalamanın kesilmesi, zirveden %30+ düşüş, yeni zirve, %7+ günlük hareket). Ana sayfada portföy şeridi. Telefona bildirim için kanal anahtarı bekleniyor.
- **İzleme listesi (ADR-033):** endekslerde olmayan ABD sembolleri çalıştırıcının `WATCHLIST_US` değişkeniyle evrene eklenir; fiyat, geçmiş ve SEC temelleri onlar için de çekilir.
- **Tasarım (ADR-034):** açık üst bant, yedi ana bölüm ve "Diğer" menüsü, 16 piksellik gövde, geniş boşluklar, okunaklı tablolar, karanlık mod. Masaüstü, telefon ve karanlık modda ekran görüntüleriyle denetlendi.
- 213 test, ruff temiz.

## 2026-12-20

### Veri çekme Coolify'da, Çıkarımlar sayfası, bankalar, BIST tarih hatası

- **Çalıştırıcı (ADR-027):** GitHub Actions faturalama kilidinde olduğu için veri çekme, Coolify'daki `finans-radar-ingest` konteynerine taşındı. Zamanlama `ops/schedule.yml`'de; çalıştırıcı açılışta pipeline kodu değişmişse bundle'ı yeniden yükler (`bundle deploy -t prod`), zamanı gelen veri çekme işlerini çalıştırır ve Databricks'teki güncelleme job'unu tetikler. Gizli değerler Coolify ortam değişkenlerinde (repoda değil). **Bekleyen:** ortam değişkenleri girilene kadar çalıştırıcı boşta.
- **Veri kapsamı sayfası:** her tablonun en eski / en yeni tarihi ve yıllara göre hisse sayısı.
- **Çıkarımlar (ADR-029):** `/cikarimlar` veriden kurallı, rakamlı gözlemler üretir: enflasyon yönü, reel faiz, dolar, varlıklar, BIST/ABD reel getiri, genişlik, değerleme, tarama ilk beşi, konut, otomobil, strateji özeti ve veri uyarıları. Sunucudaki gerçek veride çalıştırıldı (`python -m app.insights`).
- **Hata sayfası:** bulunamayan sayfa ve sembolde HTML sayfa ve benzer sembol önerileri; JSON isteyen istemciye JSON.
- **KAP (ADR-028):** gece işi 2000 rapor; geçmiş yaklaşık iki haftada dolar.
- **Bankalar (ADR-030):** BDDK düzeni ayrı etiket listesiyle eşleniyor (HALKB, VAKBN 2026 ve 2017, ALBRK raporlarıyla PySpark üzerinde doğrulandı; VAKBN 2026/9A toplam varlık 6.395 milyar TL). Taramada bankaya özgü olmayan ölçütler boş, banka sayfasında kredi/mevduat tablosu.
- **BIST tarih hatası (ADR-031):** 1-11 Haziran 2020 bültenlerindeki `8.06.2020` tarihi ay-önce okunup 6 Ağustos / 6 Eylül fiyatlarını eziyordu; 2020'de 173 sahte düzeltme sıçraması ve 2020 öncesi bütün düzeltilmiş fiyatlarda yanlış çarpan (THYAO 0,676) çıkıyordu. Bağlayıcı ve `conform` noktalı tarihi gün-önce okuyor; silver günü dosya anahtarından alıyor, yeniden indirme gerekmiyor.
- **Diğer yıllar:** 1999-2002'deki ±%25 sıçramalar (yılda 12-25) tek tek hisselerde ve dağınık; çoğu uzun askıdan sonraki ilk işlem günü (ör. BYSAN mart -> kasım 1999). Aynı güne yığılma yok, sistematik hata görülmedi. Piyasa genelindeki 4 günden uzun boşlukların hepsi bayram tatili; tek istisna 29 Mayıs - 10 Haziran 2020 (ADR-031 ile düzeliyor).
- **Sorgu aracı:** sitede salt-okur `python -m app.query` (yıllık ortanca getiri, hisse yıl sonları, olaylar, boşluklar, sıçramalar, sıçrama günleri).
- **Doğrulanan:** Eylül-Ekim 2026 BIST düşüşü gerçek (resmi bültenlerle: 31.08 -> 30.10.2026 ortanca −%38,9, ilk 30 hisse −%38,5); sitedeki 2026 rakamları doğru.
- 203 test, ruff temiz.

**Bekleyen**

- Coolify'da çalıştırıcının ortam değişkenleri: `DATABRICKS_TOKEN`, `EVDS_API_KEY`, `TIINGO_API_KEY`, `MASSIVE_API_KEY`, `TUIK_API_KEY`, `SEC_USER_AGENT` (EODHD isteğe bağlı). Ardından pipeline tarih düzeltmesiyle çalışınca sunucuda `python -m app.query sicramalar` ve `bist_yillik` ile yeniden bakılacak.

## 2026-12-19 (ikinci tur)

### Olay kayıtlarının kaynak denetimi, yeni sepetler, ABD'de temettü

- **Olay kayıtları (ADR-022):** 111 kaydın tamamı kaynak sayfasıyla cümle cümle karşılaştırıldı. 62 kayıt, kaynağın söylediğiyle sınırlı kalacak biçimde yeniden yazıldı; 11 kaydın kaynağı değiştirildi, 17 kayda ikinci kaynak eklendi (sayfada "+ kaynak" olarak görünür), iki endeks rakamı düzeltildi, doğrulanamayan üçü boşaltıldı. Düzeltilen kayıtlar ikinci kez denetlendi (62'den 60'ı eksiksiz, ikisi yeniden düzeltildi).
- **Strateji testi (ADR-023):** F-skoru sepeti (dokuz ölçütü tam raporlar, eşitlikte düşük PD/DD) ve çok etkenli sepet (momentum, düşük oynaklık, değer sıralarının ortalaması). F-skoru sepeti, sütun veride yokken gizlidir.
- **ABD'de temettü dahil getiri (ADR-026):** pipeline artık Tiingo `div_cash` ve Massive `us_dividends` ile `adj_close`'u nakit temettüye göre de düzeltir; `us_screen`'e son 12 ayın temettü verimi eklendi. Site, sütun veriye gelene kadar "temettüler hariç" notunu korur.
- Site açılışta strateji tablosunu eski sürümle kurulmuşsa (yeni sepeti içermiyorsa) senkronu beklemeden yeniden kurar.
- Bağımlılık: `requires-python` `>=3.11.5` yapıldı; kilit dosyasındaki eski `soupsieve` 2.10 (üç güvenlik bildirimi) düştü, tek sürüm 4.1.5. CI ve veri çekme zaten Python 3.12 kullanıyor.
- 174 test (24'ü yerel PySpark), ruff temiz.

**Bu turda doğrulanamayan**

- Pipeline değişiklikleri (F-skoru, ABD büyüme, temettü) hâlâ yalnızca sentetik veriyle sınandı: GitHub Actions faturalama kilidi sürdüğü için bundle deploy ve pipeline güncellemesi çalışmıyor. Canlı site bu sütunlar gelene kadar eski davranışı gösterir.
- İlk turda eksiksiz çıkan 49 olay kaydı yeniden yazılmadı; denetçi alıntıları örneklemeyle kontrol edildi.

## 2026-12-19

### Geçmişe bakan analizler, strateji testi, pipeline eklemeleri

**Site (web/)**

- **Ya alsaydım?** (`/senaryo`): tek seferlik ya da aylık düzenli alım; hisse, dolar, euro, altın, TL faizi, piyasa vekili, S&P 500, Nasdaq, konut, otomobil. Sonuç nominal TL, reel TL ve dolar olarak; para ağırlıklı yıllık getiri, yolculuk (en büyük düşüş, zararda geçen süre), aynı paranın diğer varlıklardaki karşılığı ve "şans payı" (her ay başlayan pencerelerin dağılımı). Hisse sayfalarında "1, 3, 5, 10 yıl önce 10.000 TL" özeti.
- **Hareketler** (`/hareketler`): dönemin en çok yükselen ve düşenleri (gün, hafta, ay, 3 ay, yıl; BIST ve ABD), piyasanın en sert günleri ve o günlerin kaynaklı açıklamaları, yıllara göre seçilmiş 111 olay.
- **Hisse sayfası:** en sert günler (tavan/taban serileri tek kayıt), o günlerde yayımlanan KAP/SEC bildirimleri, piyasanın aynı günkü hareketi, tarih aralıklı haber arama bağlantısı; en büyük yükseliş ve düşüş dönemleri; grafikte sert gün işaretleri.
- **Strateji testi** (`/strateji`): momentum, düşük oynaklık, değer, dip avcılığı sepetleri piyasaya karşı; işlem maliyeti ayarlanabilir; nominal, reel, dolar; yıl yıl tablo ve son sepet.
- Kavramlar rehberine yeni başlıklar (ya alsaydım, para ağırlıklı getiri, pencere dağılımı, piyasaya göre fark, strateji testi, devir, F-skoru).
- Senkron: `policy_rates` tablosu eklendi; kalıcı hatada yeniden deneme sınırı; DuckDB bellek sınırı; türetilmiş tablolar açılışta kurulur.

**Pipeline**

- ABD büyüme skoru artık nötr değil: SEC verisinden son 12 ay satışının bir yıl öncesine oranı.
- BIST: rapor başına Piotroski F-skoru (`silver.kap_fundamentals`, `gold.bist_screen`).

**Doğrulama**

- 165 test (ağsız; 21'i yerel PySpark), ruff temiz.
- Bağımsız kod incelemesi (ayrı bir oturum; hesap çekirdeği bağımsız yeniden hesapla, sayfalar 600 rastgele istekle sınandı): güvenlik açığı bulunmadı; bulunan sekiz kusur düzeltildi ve her biri için kalıcı test eklendi (askıdan dönen hissenin zararı, bedelsiz sonrası PD/DD, son ayın enflasyonu, tam bir yıllık dönemin yıllıklandırılması, askı üzerinden seri birleştirme, seansı bekleyen taksit, strateji sayfasında geçersiz yıl ve maliyet girdileri).
- Yerel örnek veriyle (632 bin fiyat satırı, 182 bin KAP bildirimi; pipeline mantığından geçirilerek) sayfalar tarayıcıda açılıp ekran görüntüleriyle incelendi; seçilmiş olaylar gerçek sert günlerle eşleşti (ör. 2025-03-19).
- Strateji testinde geleceği görmeme testle sabit: fiyat serisi kesildiğinde önceki ayların sonuçları değişmiyor; değer sepeti bilançoyu yayın gününden önce kullanmıyor.

**Bilinen sınırlar**

- GitHub Actions faturalama kilidi sürdükçe CI, veri çekme ve bundle deploy çalışmaz: pipeline değişiklikleri (ABD büyüme, F-skoru) ancak kilit kalkınca ya da kod workspace'e elle aktarılınca devreye girer. Site o zamana kadar bu sütunları gizler.
- `policy_rates` sitede ilk senkrondan sonra görünür; o zamana kadar TL faizi eğrisi 2019'dan (TLREF) başlar.
- Seçilmiş olayların kaynak denetimi ikinci turda tamamlandı (yukarıda).
- Strateji testi yalnızca BIST içindir; ABD evreni bugünkü endeks üyeleriyle kurulu olduğundan (hayatta kalma yanlılığı) ABD için sepet testi yapılmadı.
- F-skoru etiket eşlemesine dayanır; gerçek KAP raporlarında ilk pipeline güncellemesinden sonra birkaç şirkette elle karşılaştırılmalı.

**Devam listesi** (sırayla)

1. Actions kilidi kalkınca: `deploy.yml` ile bundle deploy, pipeline güncellemesi; `gold.us_screen.revenue_growth`, `gold.us_screen.dividend_yield` ve `silver.kap_fundamentals.f_score` dolu mu kontrol et; birkaç ABD hissesinde `adj_close` getirisini Tiingo'nun `adj_close` sütunuyla karşılaştır (ADR-026).
2. Bankaların KAP tablo düzeni (`banks*` rolleri) için kalem eşlemesi. Gerçek bir banka raporundaki kalem adları görülmeden yazılamaz (kural 10); KAP'a erişim olan bir çalıştırmada örnek rapor indirilmeli.
3. ABD'de tarihsel endeks üyeliği (hayatta kalma yanlılığı giderilince ABD için strateji testi).

## 2026-12-18

### Web sitesi: analiz ve tasarım (2026-12-18 akşam)

- Yeni görsel dil: mürekkep laciverdi, kehribar (reel) ve çelik mavisi (dolar) mercek renkleri, Archivo yazı ailesi; açık ve koyu tema.
- Hisse sayfası: üç mercekli getiri şeridi; fiyat grafiğinde mercek (nominal/reel/dolar), piyasaya karşı karşılaştırma, log ölçek, kriz bantları, 1A–Tümü tarih aralıkları, zirveden uzaklık şeridi ve seçili dönem özeti; risk profili, yıl yıl getiri ısı tablosu, krizlerde davranış, değerleme geçmişi (F/K, PD/DD), KAP/SEC haber akışı.
- Yeni sayfalar: Krizler (BIST ve ABD eşit ağırlıklı endeksler, kriz takvimi), Haberler (KAP, SEC), Rehber (finans bilmeyenler için kavramlar ve reel getiri hesaplayıcı).
- Ana sayfa: "Son 12 ayda enflasyonu kim yendi?", TradingView ile anlık döviz/altın/endeks şeridi, BIST 1998'den bugüne.
- Haber verisi: `kap.disclosures` (2019'dan tüm KAP bildirimleri) ve `sec.filings` bağlayıcıları ile silver tabloları eklendi.
- Pipeline: 14:44'ten beri sürücü bellek hatasıyla düşüyordu. Fiyat özellikleri yalnızca son 430 gün üzerinde, tarama skorlarının yüzdelik sıraları tek pencereyle hesaplanıyor; güncelleme 5 dakikada tamamlandı. Bültende düzeltilmemiş bedelsiz/bölünmeler (5.169 kurumsal işlem günü) ve tarihsiz 586 satır düzeltildi. Kod, Actions kilitli olduğu için workspace'e tarayıcıdan GitHub'daki commit'ten birebir aktarıldı.
- Engel: GitHub hesabı faturalama sorunu nedeniyle kilitli olduğundan 2026-12-18 17:26 TSİ'den beri Actions işleri başlamıyor (veri çekme, deploy). Kilit kalkınca haber backfill'i `ops/ingest_request.txt` ile yeniden tetiklenmeli.

**Tamamlandı**

- Unity Catalog: `finans` kataloğu, `bronze/silver/gold/ops` şemaları, `bronze.raw` ve `bronze.manual` volume'ları.
- Serverless dış erişim testi (ADR-002): yalnızca PyPI, GitHub, FRED açık.
- Veri toplama: 10 connector, idempotent runner, manifest, CLI; tümü canlı denendi (anahtar gerektirenler hariç).
- TSB kasko arşivi: 2020-06 → 2026-12, 140 dosya erişilebilir durumda.
- Lakeflow pipeline: bronze (Auto Loader) → silver → gold → ops; mantık yerel PySpark ile gerçek örnek veride çalıştırıldı.
- GitHub Actions: CI, deploy, zamanlanmış veri çekme.
- Testler: 33 (ağsız; 6'sı yerel PySpark).

**Bekleyen**

- `DATABRICKS_TOKEN` secret'ı (deploy ve volume'a yükleme için).
- İsteğe bağlı anahtarlar: `EVDS_API_KEY`, `MASSIVE_API_KEY`, `SEC_USER_AGENT`, `EODHD_API_KEY`.
- Geçmiş veri yüklemesi (TSB 31 Aralık'tan önce).
- AI/BI dashboard'ları ve Genie Agent (veri yüklendikten sonra).
- Bilinen sınırlar: bankaların KAP tablo düzeni henüz ayrıştırılmıyor. (ABD büyüme skoru ve strateji testi 2026-12-19'da eklendi.)

### Kapsam genişletme (2026-12-18 öğleden sonra)

- BIST pay bülteni 1998-12'ye kadar geriye uzatıldı (eski .xls bültenler, iki seans, YTL dönüşümü). Backfill commit ile başlatıldı.
- KAP finansal raporları 2014'ten aranıyor (yapılandırılmış raporlar 2016 sonundan beri), gecede 800 rapor.
- ABD: Nasdaq sembol dizini (tüm listeler), Tiingo derin geçmiş (anahtar bekleniyor), Massive + Tiingo birleşimi.
- Almanya: DAX/MDAX/SDAX üyeleri ve DAX yıllık kapanışları.
- TÜİK SDMX bağlayıcısı (konut satışları il/ilçe, yapı izinleri, inşaat maliyetleri; anahtar bekleniyor).
- `ops/ingest_request.txt` ile commit'ten tetiklenen paralel veri çekme.
- AI/BI dashboard "Finans Radarı" bundle ile deploy edildi (5 sayfa).

Anahtarlar eklendi (2026-12-18): SEC_USER_AGENT, EVDS_API_KEY, TIINGO_API_KEY, MASSIVE_API_KEY, TUIK_API_KEY. EVDS (15 veri grubu), SEC (515 şirket), Tiingo, Massive ve TÜİK çekimleri başladı.
