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

## ADR-021: "Ya alsaydım?" senaryoları (2026-12-19)

Soru: geçmişte bir tarihte yatırılan (ya da her ay düzenli yatırılan) para bugün ne olurdu, aynı para başka yerde dursa ne olurdu? Hesap `web/app/whatif.py` içindedir ve veritabanına dokunmaz; yalnızca fiyat eğrileri üzerinde çalışır.

- **Tek nakit akışı, bütün alternatiflere:** senaryo bir nakit akışı listesidir (tek seferlik ya da aylık). Aynı liste hisseye, dolara, altına, TL faizine, piyasa vekiline, konuta ve otomobile uygulanır; karşılaştırma böylece adildir. Karşılaştırma tabanları "nakitte beklese" ve "enflasyon kadar artsa" satırlarıdır, sıralamaya rakip olarak girmez.
- **İşlem günü:** alım, istenen tarihte işlem yoksa sonraki ilk işlem gününün kapanışından yapılır (geçmiş günün fiyatıyla alınmaz). Hisse bir tarihte yoksa o alternatif karşılaştırılmaz; işlem görmeyi bırakan hissede değer son işlem gününde donar.
- **Üç baz (kural 8):** nominal TL, TÜFE ile reel TL ve dolar. TÜFE ayın açıklanan değeri o ay boyunca geçerli sayılır (basamak); reel tutarlar verinin son gününün parasına çevrilir.
- **Son ayın enflasyonu tahmindir:** TÜFE bir ay gecikmeyle açıklanır. Tahmin yapılmazsa bugüne kadarki her reel getiri bir ay eksik enflasyonla hesaplanır (başlangıç günü kendi ayının, bitiş günü bir önceki ayın endeksini kullanır) ve bir yıllık reel getiri yaklaşık bir aylık enflasyon kadar yüksek çıkar. Bu yüzden henüz açıklanmamış aylar (en çok üç) son aylık artış hızı sürdürülerek doldurulur; resmî veri gelince tahmin yerini ona bırakır. Hangi ayın resmî olduğu sayfada yazar. Hisse sayfasındaki reel mercek ve strateji testi aynı eğriyi kullanır. Ana sayfadaki yıllık enflasyon ve varlık tabloları yalnızca resmî veriyle hesaplanır.
- **Yıllık getiri para ağırlıklıdır (XIRR, ikiye bölme):** düzenli alımda her taksit farklı süre yatırımda kaldığından basit ortalama yanıltır. Bir takvim yılından kısa dönem yıllıklandırılmaz.
- **Seansı bekleyen taksit nakittir:** hafta sonu yatırılan taksit ilk seansta alınır; o güne kadar tutarıyla (nakit olarak) değere dahildir. Aksi halde "yatırılan" tutara girip değere girmez ve getiriyi düşük gösterirdi.
- **Düzenli alım:** varsayılan olarak taksit enflasyona endekslidir (her ay aynı satın alma gücü); istenirse TL olarak sabit tutulur.
- **TL faizi:** 2019'dan itibaren TLREF endeksi. Öncesi için TCMB faizlerinden bileşik bir vekil kurulur (2010-05-20'ye kadar gecelik borçlanma, sonrasında bir hafta vadeli repo/politika faizi) ve TLREF'in ilk değerine zincirlenir. Stopaj ve mevduat faizi farkı yoktur; sayfada belirtilir.
- **Aylık seriler** (konut endeksi, kasko endeksi) ay sonuna oturtulur ve ay içinde geometrik aradeğerlenir.
- **Şans payı:** aynı varlıkta her ay başlayan 1, 3, 5, 10 yıllık pencerelerin reel getiri dağılımı (en kötü, alt %10, ortanca, üst %10, en iyi; enflasyonu ve doları yenenlerin oranı) gösterilir; tek bir başlangıç tarihinin sonucu genellenmesin diye.
- Hisse fiyatı bedelsiz ve bölünmeye göre düzeltilmiştir; BIST'te bültenin düzeltilmiş kapanışı kullanılır, ABD'de temettü, pipeline'ın ADR-026 sürümü devreye girene kadar dahil değildir (sayfadaki not veriye göre değişir).

## ADR-022: Sert hareketler ve haberleri (2026-12-19)

- **Sıralama ham getiriyle:** hisse sayfasındaki "en sert günler" yatırımcının yaşadığı getiriye göre sıralanır; yanında piyasa vekilinin (ADR-019) aynı günkü hareketi ve fark verilir. Piyasaya göre farkla sıralamak büyük hisselerde anlamsız küçük günleri öne çıkarıyordu.
- **Seriler tek kayıt:** aynı yönde art arda günler (her biri en az %5; tavan/taban serileri) tek olayda toplanır ve bileşik getiriyle gösterilir. İki olay arasında en az 5 işlem günü bırakılır. 10 günden uzun işlem arası (askı) sonrası hareket listeye alınmaz ve seriyi böler: askının iki yanındaki günler art arda sayılmaz.
- **Dönemler:** en büyük yükseliş ve düşüş dönemleri %30 eşikli zikzak ile bulunur.
- **Haber penceresi:** olayın ilk gününden önceki işlem gününden son gününe kadar yayımlanan KAP bildirimleri (ABD: SEC bildirimleri) o günün altında listelenir. Bu bir zaman eşleşmesidir, neden-sonuç iddiası değildir; sayfada böyle yazar.
- **Seçilmiş olaylar:** piyasa genelindeki tarihsel günler için `web/app/events.py` içinde elle seçilmiş, her biri kaynak bağlantılı 111 olay vardır (Türkiye 52, ABD 59). Metinler kendi cümlelerimizle yazılmış kısa özetlerdir; haber metni kopyalanmaz.
- **Yazım kuralı:** bir nottaki her rakam, tarih, neden, sıralama ve "rekor", "en büyük", "X'ten beri" gibi niteleme, gösterilen kaynakta yazıyor olmalıdır. Kaynağın söylemediği bağlam doğru olsa bile nota girmez: ya çıkarılır ya da onu söyleyen ikinci bir kaynak kayda eklenir (`also`; sayfada "+ kaynak adı" olarak görünür). Başlıkta olayın yaygın adı (Kara Pazartesi, Flash Crash) kullanılabilir.
- **Resmi endeks değişimi ayrıca doğrulanır:** kaynak haberin kendisinden; S&P 500 için FRED `SP500` serisinden (son 10 yıl) ya da Wikipedia'daki en büyük günlük değişimler tablosundan; BIST 100 için Endeks24'ün 2005 sonrası tablosundan. Doğrulanamayan değişim boş bırakılır ve sayfada gösterilmez.
- **Kaynak denetimi (2026-12-19):** 111 kaydın kaynak sayfası indirildi ve her not kaynağıyla cümle cümle karşılaştırıldı (kayıtları yazan oturumdan bağımsız denetçilerle; alıntıları ayrıca metinde arayarak doğruladım). İlk turda 49 kayıt eksiksiz çıktı; 46'sında kaynağın söylemediği bağlam, 4'ünde kaynakla çelişen ayrıntı, 7'sinde kaynakta bulunmayan endeks rakamı vardı, 5 sayfa açılamadı. Sonuç: 62 kayıt düzeltildi; 11 kaydın kaynağı, iddiayı gerçekten içeren bir sayfayla değiştirildi (ör. 17.07.2002 için Yeni Şafak arşivi, 24.02.2022 için Bloomberg HT, 13.09.2022 için NPR); 17 kayda ikinci kaynak eklendi; iki endeks rakamı düzeltildi (24.02.2022: -%8,17; 08.04.2026: +%2,51), üçü doğrulanamadığı için boşaltıldı (15.09.2025, 29.07.2002, 06.05.2010). Düzeltilen 62 kayıt ikinci kez denetlendi: 60'ı eksiksiz, kalan ikisi (11.05.2023, 24.08.2015) yeniden düzeltildi.
- **Bilinen pürüzler:** 05.01.2023 kaydının kaynak sayfasında yayın tarihi yok (gün, kapanış rakamı ve devre kesici saatleriyle eşleşiyor). 08.04.2026 için FRED +%2,51, Wikipedia tablosu +%2,52 veriyor; FRED kullanıldı. 20.10.1987 değişimi (+%5,33) Wikipedia tablosundaki 19 ve 21 Ekim satırlarından hesapla bulundu. İlk turda eksiksiz çıkan 49 kayıt yeniden yazılmadı.
- Bağlantı kırılırsa ya da bir kaynak yayından kalkarsa kayıt başka kaynağa taşınır; taşınamıyorsa silinir.
- **Haber araması:** her olayın yanında, o tarih aralığına ayarlı bir Google Haberler arama bağlantısı durur. Site arama sonuçlarını çekmez, kazımaz, saklamaz; bağlantı kullanıcının tarayıcısında açılır. GDELT gibi toplu haber API'leri kullanılmadı (bu ortamdan erişilemedi; Türkçe kapsamı da sınırlı).

## ADR-023: Strateji testi (2026-12-19)

Basit, kural tabanlı sepetler geçmişte ne yapardı? Amaç bir al-sat sistemi önermek değil, bilinen etkilerin (momentum, düşük oynaklık, değer) bu veride görülüp görülmediğini maliyet ve enflasyon sonrası dürüstçe göstermektir.

- **Evren:** her ay sonunda, o ayın en yüksek işlem hacimli 100 BIST hissesi (sonradan delist olanlar dahil; hayatta kalma yanlılığı yok). Sinyal aynı ay sonunda, o güne kadar bilinen veriyle hesaplanır; sepet izleyen ay tutulur.
- **Sepetler:** 20 hisse, eşit ağırlık, aylık yenileme. Piyasa (evrenin tamamı), momentum (12-1), düşük oynaklık (6 ay), değer (PD/DD en düşük), dip avcılığı (son 12 ayda en çok düşenler).
- **F-skoru sepeti:** F-skoru en yüksek 20 hisse. Yalnızca dokuz ölçütün tamamı hesaplanabilen raporlar kullanılır (`f_score_n = 9`); eksik ölçütlü "6 / 7" ile tam "6 / 9" aynı sıraya konmaz. Skor 0-9 arası tam sayı olduğundan eşitlik çoktur; eşitlikte PD/DD oranı düşük olan öne alınır, o da eşitse hisse koduna bakılır (sonuç her çalıştırmada aynı). Skor, değer sepetiyle aynı yayın tarihi ve 460 gün kuralına uyar. Sütun pipeline'ın ADR-025 sürümüyle gelir; veride yoksa sepet sayfada hiç gösterilmez ve diğer sepetlerin sonuçları değişmez (testle sabit).
- **Çok etkenli sepet:** momentum, düşük oynaklık ve değer sıralarının (her biri o ayın evreninde 0-1 arası yüzdelik sıra) ortalaması en yüksek 20 hisse. Yalnızca üç ölçüsü de bulunan hisseler sıralanır; ağırlıklar eşittir ve veriye bakılarak ayarlanmamıştır (ağırlık aramak geçmişe uydurma olurdu). `gold.bist_screen` bileşik skoru burada kullanılmaz: o tablo yalnızca bugünün değerlerini tutar, geçmiş aylar için yayın tarihine göre yeniden kurulamaz.
- **Geleceği görmeme:** bilanço yalnızca KAP yayın gününden sonraki ay sonlarında kullanılır (kesin eşitsizlik) ve 460 günden eskiyse kullanılmaz. Testlerde fiyat serisi bir tarihte kesildiğinde daha önceki ayların sonuçlarının değişmediği doğrulanır.
- **PD/DD'de sermaye ile fiyat aynı güne aittir:** piyasa değeri dönem sonunda kurulur (bilançodaki ödenmiş sermaye × o günün düzeltilmemiş kapanışı) ve düzeltilmiş fiyat oranıyla ay sonuna taşınır. Yayın gününün ham fiyatı kullanılsaydı, dönem sonu ile yayın arasındaki bedelsiz artırım hisseyi olduğundan ucuz gösterir ve değer sepetine haksız yere sokardı. Aynı düzeltme hisse sayfasındaki değerleme geçmişine de uygulanır.
- **Askıdaki hisse alınamaz, satılamaz:** ay sonunda 7 gündür işlem görmeyen hisse o ay evrene girmez. Sepetteyken askıya alınan hisse son fiyatıyla değerlenir; işlem yeniden başladığı ayda aradaki fark (çoğu kez sert düşüş) o ayın sonucuna ek satır olarak yazılır. Böylece askıdan dönen hissenin zararı kaybolmaz ve daha önceki ayların sonuçları sonradan değişmez. Bir daha hiç işlem görmeyen hisse son fiyatında kalır (sayfada sınır olarak yazar).
- **Maliyet:** tek yönlü oran (varsayılan %0,2: komisyon, BSMV, alış-satış farkı) sepete giren ve çıkan paya uygulanır: ilk ay tek yön, sonraki aylarda 2 × oran × devir. Piyasa sepeti kıyas ölçütü olarak maliyetsizdir.
- **Sunum:** piyasa çizgisi 100'den başlar; verisi geç başlayan strateji o gün piyasanın bulunduğu düzeyden başlar (fark yalnızca ortak dönemi göstersin). Başlangıç yılı olarak yalnızca geriye en az 12 ay bırakan yıllar seçilebilir. Nominal, reel ve dolar bazında birikimli değer; yıllık getiri, oynaklık, en büyük düşüş, kazandıran ayların oranı; yıl yıl tablo (kısmi yıllar işaretli, enflasyon aynı aylar için).
- **Sınırlar (sayfada yazar):** kapanış fiyatından işlem varsayımı, tavan/taban günlerinde alım-satım yapılamayabileceği, likidite etkisi, vergi ve temettü stopajı yok; geçmiş performans geleceği göstermez. Çıktı tarama sinyalidir.
- Aylık getiriler ve sepet içerikleri senkron sonrası bir kez DuckDB ile hesaplanıp `bt_monthly` / `bt_holdings` olarak yazılır; sayfa yalnızca bu küçük tabloları okur.

## ADR-024: Sitede türetilmiş tablolar, bellek ve yeniden deneme (2026-12-19)

- Vekil endeksler ve strateji testi tabloları senkronun sonunda kurulur; yeni sürüm ilk açıldığında fiyat verisi var ama türetilmiş tablo yoksa bir kez daha kurulur (bir sonraki senkron beklenmez).
- DuckDB bellek sınırı `DUCKDB_MEMORY` ile verilir (varsayılan 640 MB; konteyner 1 GB), taşan işlemler `/data/.duckdb_tmp` altına yazılır.
- Hatalı tablolar 15 dakikada bir yeniden denenir, ama art arda en çok 4 kez; hata kalıcıysa olağan aralığa dönülür. Aksi halde kalıcı bir hata SQL ambarını gün boyu uyanık tutup Free Edition günlük kotasını tüketir (kural 2).
- Pipeline'ın yeni sürümüyle gelen sütunlar (F-skoru, ABD satış büyümesi) veride varsa gösterilir; site ve pipeline ayrı ayrı yayına alınabilir.

## ADR-025: ABD büyüme skoru ve Piotroski F-skoru (2026-12-19)

- **ABD büyüme:** `us_fundamentals` son 12 ay (TTM) satışını bir yıl önceki TTM ile karşılaştırır. Bir yıl önceki TTM aynı yolla kurulur: önceki mali yıl + önceki yılın aynı ara dönemi − iki yıl önceki aynı ara dönem. İki yıl önceki ara dönem bulunamazsa son mali yılın bir öncekine oranı kullanılır. Tutarlar nominal USD'dir. `us_screen` büyüme skoru artık bu oranın yüzdelik sırasıdır (önceden herkes için nötr 0,4 idi); oran hesaplanamayan şirket 0,4 almaya devam eder (ADR-010).
- **F-skoru (BIST):** `kap_fundamentals` her rapor için dokuz ölçütü hesaplar. Kârlılık: dönem kârı > 0, işletme nakit akışı > 0, varlık kârlılığı arttı, nakit akışı > kâr. Bilanço: uzun vadeli borç / varlık artmadı, cari oran yükseldi, nakit karşılığı pay ihraç edilmedi. Verimlilik: brüt marj ve varlık devir hızı arttı.
  - Karşılaştırma tabanı raporun kendi önceki dönem sütunlarıdır (akışta geçen yılın aynı dönemi, bilançoda geçen yıl sonu). TMS 29'da iki sütun da aynı satın alma gücünde olduğundan ayrıca enflasyon düzeltmesi gerekmez; ayrı raporları birleştirmek gerekmediği için geleceği görme riski de yoktur (skor raporun yayın tarihiyle birlikte saklanır).
  - Seyrelme ölçütü ödenmiş sermaye artışına değil nakit akış tablosundaki "Pay ve Diğer Özkaynağa Dayalı Araçların İhracından Kaynaklanan Nakit Girişleri" satırına bakar: Türkiye'de yaygın olan bedelsiz artırım nakit getirmez ve seyrelme sayılmaz.
  - Hiç uzun vadeli borcu olmayan şirket kaldıraç ölçütünü geçer (özgün tanımdaki "azaldı" yerine "artmadı").
  - Girdisi eksik ölçüt boş kalır: `f_score` geçilen, `f_score_n` değerlendirilebilen ölçüt sayısıdır ("7 / 9").
  - Skor bileşik tarama skoruna katılmaz (ADR-010 ağırlıkları değişmedi); ayrı sütun olarak ve "öne çıkanlar / dikkat" notlarında (8-9 yüksek, 0-2 zayıf) görünür. Bankalar farklı tablo düzeni kullandığı için kapsam dışıdır.

## ADR-026: ABD'de temettü dahil getiri (2026-12-19)

ADR-012'de ABD fiyatları yalnızca bölünmeye göre düzeltiliyordu; uzun dönemli "ya alsaydım" sonuçları temettü ödeyen şirketlerde getiriyi eksik gösteriyordu (BIST tarafı bültenin düzeltilmiş fiyatıyla zaten temettü dahildi).

- **Kaynak:** yeni veri çekilmez. Tiingo geçmişindeki `div_cash` (ex-date satırında hisse başına nakit) ve zaten bronze'a inen Massive `us_dividends` kullanılır. İki kaynak aynı temettüyü iki kez saymasın diye her hissede Tiingo'nun kapsadığı günlerde Tiingo, son Tiingo gününden sonra Massive geçerlidir. Aynı güne düşen olağan ve özel dağıtımlar toplanır; dolar dışı kayıtlar alınmaz.
- **Yöntem:** geriye dönük çarpan. Ex-date'te D dağıtılmışsa önceki bütün günler (1 - D / önceki kapanış) ile çarpılır; `adj_close` = kapanış × bölünme çarpanı × `tr_factor`. Günlük değişim, temettünün temettüsüz fiyattan yeniden yatırıldığı getiriye eşittir. Stopaj ve vergi yoktur.
- **Korumalar:** önceki kapanışı olmayan, fiyat satırı bulunmayan güne düşen ya da D >= önceki kapanış olan dağıtım yok sayılır (veri hatası tek bir satırla bütün geçmişi bozmasın). Temettü verisi olmayan hissede sonuç eskisiyle aynıdır (`tr_factor` = 1).
- **Yeni sütunlar:** `silver.us_prices_daily.tr_factor` ve `div_cash` (bugünkü pay sayısına göre); `gold.us_screen.dividend_yield` (son 365 günün temettüsü / son kapanış; skorlara katılmaz).
- **Site:** `us_screen` içinde `dividend_yield` sütunu görünene kadar ABD fiyat notu "temettüler hariç" der; sütun gelince "temettüler yeniden yatırılmış sayılır" notuna ve temettü verimi sütununa geçer (ADR-024'teki "veride varsa göster" kuralı).
- **Doğrulanamayan:** mantık sentetik veriyle PySpark testlerinde sınandı (çift sayım, bölünmeyle birlikte temettü, anlamsız dağıtım). Gerçek veride, ilk pipeline güncellemesinden sonra birkaç hissede (ör. KO, JNJ) `adj_close` getirisi Tiingo'nun kendi `adj_close` sütunuyla karşılaştırılmalı; Massive temettü geçmişinin ne kadar geriye gittiği de o zaman görülecek. Kapsamadığı dönemlerde getiri eskisi gibi fiyat getirisidir.

## ADR-027: Veri çekme Coolify'daki çalıştırıcıda (2026-12-20)

**Bağlam:** GitHub hesabı 2026-12-18 17:26 TSİ'den beri faturalama nedeniyle kilitli; hiçbir Actions işi başlamıyor (veri çekme, bundle deploy, CI). Veri iki gündür güncellenmiyor, haber backfill'i ve pipeline değişiklikleri (F-skoru, ABD büyüme, temettü) hiç çalışmadı. Repo sahibi Actions'a bağlı kalınmamasını istedi. Free Edition serverless dış internete kapalı olduğu için (ADR-002) çekme Databricks'te de yapılamaz.
**Karar:** Veri çekme, sitenin de çalıştığı Coolify sunucusunda ayrı bir uygulamaya (`finans-radar-ingest`, `ops/worker.Dockerfile`) taşındı. `python -m finans_radar.worker` sürekli çalışır:
- `ops/schedule.yml` (Actions'taki zamanlamaların birebir karşılığı, saatler UTC) ile `finans-ingest` komutlarını alt süreç olarak çalıştırır.
- Aynı kaynağa dokunan iki iş aynı anda çalışmaz (tek IP'den kaynak başına hız sınırı korunur); en çok 2 iş paralel. Kaynak listesi belirsiz iş (`schedule weekly`) tek başına çalışır, arkasındaki işler onu geçemez.
- Konteyner kapalıyken kaçan tetiklenme 36 saat içindeyse açılışta bir kez yetiştirilir; ilk açılışta (durum kaydı yok) son tetiklenmelerin hepsi çalışır.
- `ops/ingest_request.txt` içeriği değişmişse satırları bir kez, zamanlanmış işlerin arkasından çalışır; tamamı bitince işlenmiş sayılır (yarıda kesilirse sonraki açılışta yeniden çalışır, var olan dosyalar atlanır). Dosya main'e push edilince Coolify uygulamayı yeniden kurar ve istek işlenir (ADR-011'in yeni yolu).
- Bundle dosyaları (`databricks.yml`, `resources/`, `pipelines/`, `dashboards/`) değişmişse açılışta `databricks bundle deploy -t prod` yapılır (CLI 1.32.0, sabit sürüm). `--auto-approve` verilmez: kaynak silen ya da yeniden kuran bir plan onay istediği için başarısız olur, tablo kaybı olmaz.
- Veri yazan bir iş bittikten 10 dakika sonra (en sık 45 dakikada bir) Databricks'teki `finans-radar-refresh` job'u SDK ile tetiklenir; çalışan bir güncelleme varsa beklenir.
- Durum `/state/worker.json` içinde (kalıcı volume); `:8080/healthz` son çalıştırmaları, kuyruğu ve eksik ayarları gösterir (dışarıya açık alan adı yok).
- Alt süreç çıktısındaki gizli değerler (anahtarların kendisi ve `key=`/`token=` kalıpları) loglara yazılmadan önce maskelenir; Actions'taki otomatik maskeleme burada yok.
**Sonuçlar:** Gizli değerler (Databricks PAT, EVDS, Tiingo, Massive, TÜİK, SEC User-Agent) yalnızca Coolify ortam değişkenlerinde durur; repo sahibi girer. Site token'ı yalnızca `sql` kapsamlı olduğu için çalıştırıcı ayrı, tam yetkili bir PAT kullanır. Actions'taki `ingest.yml`, `ingest-request.yml` ve `deploy.yml` yalnızca elle tetiklenir hale getirildi (kilit kalkınca çift çalışma olmasın); CI olduğu gibi duruyor.

## ADR-028: KAP rapor geçmişi gecede 2000 rapor (2026-12-20)

**Bağlam:** Gece KAP backfill'i Actions kilitlendiğinden beri hiç çalışmadı; sitedeki `kap_fundamentals` yalnızca 78 hissenin son raporunu içeriyor. Değer, kalite, büyüme skorları ve F-skoru bilançosu olmayan hissede nötr kalıyor. 2014'ten bu yana aranacak rapor sayısı yaklaşık 20-25 bin; gecede 800 raporla bu bir ay sürer.
**Karar:** Coolify çalıştırıcısındaki gece işi (`kap-rapor-gecmisi`) ve istek dosyasından gelen KAP komutları `KAP_MAX_REPORTS=2000` ile çalışır. İstekler arası 3 saniyelik bekleme, tek bağlantı ve açıklayıcı User-Agent değişmedi; KAP'a giden anlık yük aynıdır, yalnızca gece işi daha uzun sürer (yaklaşık 2 saat, Türkiye saatiyle 00:15'ten sonra, trafiğin en düşük olduğu saatler). Var olan raporlar yeniden indirilmez.
**Sonuçlar:** Geçmiş yaklaşık iki haftada dolar; sonra gece işi yalnızca yeni raporları çeker ve birkaç dakikada biter. KAP hız sınırı uyarısı (429/403) gelirse bağlayıcı o geceyi bitirir; o durumda sınır yeniden 800'e indirilmelidir. Actions'taki (artık elle tetiklenen) iş akışları eski değerde bırakıldı.

## ADR-029: Çıkarımlar sayfası (2026-12-20)

**Bağlam:** Site çok sayıda tablo ve grafik gösteriyor ama "bunlardan ne çıkıyor?" sorusunu kullanıcıya bırakıyordu.
**Karar:** `/cikarimlar` sayfası (`web/app/insights.py`) yerel kopyadan kurallı, rakamlı gözlemler üretir: enflasyonun yönü (yıllık ile son üç ayın yıllıklandırılmışı), reel politika faizi, doların reel değişimi (1 ve 5 yıl), enflasyonu yenen varlıklar, BIST ve ABD vekil endekslerinin reel ve dolar bazlı getirisi ile reel zirveden uzaklığı, piyasa genişliği (200 günlük ortalamanın üzerindeki likit hisse payı), enflasyonu yenen hisse payı, ortanca PD/DD ve F/K, tarama skorunun ilk beşi, konutta reel değişim ve kira getirisi, kasko değerlerinde reel değişim ve markalar, strateji testinin özeti ve veri uyarıları.
- Her gözlem kaynağını ve dönemini yazar; verisi olmayan gözlem atlanır, bir gözlemin hatası sayfayı düşürmez.
- Cümleler durumu tarif eder, al/sat demez; sayfa "tarama sinyali" ve "yatırım tavsiyesi değildir" notlarını taşır.
- Model ya da dış servis kullanılmaz (ücretsiz, açıklanabilir, testle sabitlenebilir). Sonuçlar senkron nesli ve gün değişene kadar önbellekte tutulur.

## ADR-030: Bankaların KAP raporları (2026-12-20)

**Bağlam:** Bankalar BDDK tablo düzeniyle raporlar (rol adı `banks_role_…`, katılım bankalarında `par-banks_role_…`); bu yüzden taramada bilançosuz görünüyor ve değer/kalite skorları nötr kalıyordu. BIST'in en büyük şirketlerinin bir kısmı banka. Ayrıca `par-banks` rolleri "banks ile başlamıyor" filtresinden kaçıp sanayi etiketleriyle eşlenmeye açıktı.
**Karar:** Gerçek raporlarla (HALKB, VAKBN 2026/9A ve 2017/9A, ALBRK 2026/9A) doğrulanan ayrı bir etiket listesi (`BANK_ITEMS`):
- Bilanço: varlıklar toplamı (2018 öncesi "AKTİF TOPLAMI"), krediler (2018 öncesi "KREDİLER VE ALACAKLAR"), mevduat (katılım bankalarında "KATILIM FONU"), ödenmiş sermaye, özkaynaklar, azınlık payları. Ana ortaklık özkaynağı = özkaynaklar − azınlık payları.
- Gelir tablosu: faaliyet brüt kârı (2018 öncesi "FAALİYET GELİRLERİ (GİDERLERİ) TOPLAMI") hasılat yerine, net faaliyet kârı esas faaliyet kârı yerine, vergi öncesi kâr, net kâr, grup kârı (yoksa net kâr), net parasal pozisyon. Nakit akışından yalnızca temettü ve sermaye ihracı.
- Banka bilançosunda her dönem için TP / YP / Toplam kolonları var ve iki satırlı başlık düzleştiğinde başlık metni kolonlarla hizalanmıyor: toplamlar kolon sırasından alınır (altı kolonda 2 cari, 5 önceki dönem).
- Birden çok etiketi olan kalemde listede önce gelen etiket kazanır (2018 öncesi düzende "Krediler" adlı sıfır değerli bir alt kalem gerçek kredi toplamından önce geliyor).
- Taramada bankanın F/K, PD/DD, özkaynak kârlılığı ve reel faaliyet geliri büyümesi hesaplanır; net borç, FD/FAVÖK, borç/özkaynak, serbest nakit getirisi ve faaliyet marjı sanayiyle karşılaştırılamadığı için boş kalır (skorda nötr). F-skoru bankada hesaplanmaz (ADR-025).
- `silver.kap_fundamentals`'a `layout`, `loans`, `deposits`, `minority_equity` kolonları eklendi; site banka sayfasında kredi/mevduat tablosunu gösterir.
**Sonuçlar:** Sigorta ve faktoring gibi başka özel düzenler hâlâ sanayi etiketleriyle eşlenir; eşleşmeyen kalemler boş kalır.

## ADR-031: BIST bülteninin günü dosya adından (2026-12-20)

**Bağlam:** Yıllık ortanca getiri 1999'dan beri reel olarak eksi çıkıyordu; gerçek verideki kontroller 2020'de 173 sahte düzeltme sıçraması gösterdi. Sebep: 1-11 Haziran 2020 bültenleri tarihi `8.06.2020` biçiminde yazıyor ve pandas bunu ay-önce okuyor (8 Haziran -> 6 Ağustos, 9 Haziran -> 6 Eylül, hatta bir pazar günü). Bu satırlar sonradan yüklendiği için 6 Ağustos'un gerçek fiyatlarını eziyor, ertesi günün "önceki kapanış"ı ile uyuşmayan kapanış sahte bir kurumsal işlem sayılıyor ve o günden önceki bütün düzeltilmiş fiyatlar yanlış çarpanla küçülüyordu (THYAO çarpanı 0,676; doğrusu 1,0). 29 Mayıs - 10 Haziran 2020 arası da boş görünüyordu.
**Karar:**
- `core.frames.to_datetime` noktalı Türkçe tarihleri (`G.AA.YYYY`) her zaman gün-önce okur; `conform` tarih ve zaman kolonlarını bununla sabitler.
- BIST hisse bülteni bağlayıcısı satırların tarihini dosya adındaki günden yazar; tarih sütununa güvenmez.
- `silver.bist_equity_daily` günü önce bronze anahtarından (`date=YYYY-MM-DD`), yoksa dosya yolundan, en son tarih sütunundan alır. Böylece yanlış tarihle kaydedilmiş eski bronze satırları yeniden indirmeye gerek kalmadan düzelir.
**Sonuçlar:** Bir sonraki pipeline çalışmasında 2020 sıçramaları ve onlara bağlı geçmiş düzeltme çarpanları düzelir; uzun dönem getiri, strateji testi ve "Ya alsaydım?" sonuçları değişir. 1999-2002 arasındaki sıçramalar incelendi: tek hisselerde, dağınık ve çoğu askı sonrası; sistematik değil. Siteye eklenen salt-okur `python -m app.query` aracı (`bosluklar`, `sicramalar`, `hisse SYM`) bu tür veri hatalarını sunucudaki kopyada bulmak için kullanılır.

## ADR-032: Kişisel portföy ve uyarılar (2026-12-20)

**Bağlam:** Site sahibinin kendi hisselerini izleyebileceği, değerini ve dağılımını görebileceği, al/sat kararlarında hatırlatma alabileceği bir sayfa istendi. Repo herkese açık; kişisel pozisyonlar repoya yazılamaz.
**Karar:**
- `/portfoy` ve `/portfoy/duzenle` (giriş zorunlu). Pozisyonlar sitenin kalıcı veri klasöründe `portfolio.json` dosyasında (0600 izinli, her kayıtta bir önceki sürüm `.bak`). Dosya yoksa bir kez `PORTFOLIO_SEED` ortam değişkeninden (JSON) oluşturulur; sonra yalnızca site üzerinden düzenlenir. Form başka siteden gönderilemez (SameSite=Lax çerez + Origin kontrolü).
- Pozisyon: sembol, piyasa (ABD/BIST), adet (0 = izleme listesi), isteğe bağlı ortalama maliyet, alış tarihi, zarar-kes, hedef, alım seviyesi, elle son fiyat, not. Fiyat verisi olmayan sembolde elle girilen fiyat kullanılır, veri gelince onun yerine geçer.
- Değer hissenin para biriminde, toplam dolar ve TL olarak; alış tarihi ve maliyet girilen hissede getiri üç bazda (nominal TL, TÜFE ile reel TL, dolar).
- Uyarılar iki türlü: kullanıcının kendi kuralları (zarar-kes, hedef, alım seviyesi, tek hisse sınırı, varsayılan %25) ve fiyat geçmişinden okunan durumlar (son 5 işlem gününde 200 günlük ortalamanın kesilmesi, 52 haftalık zirveden %30+ uzaklık ya da yeni zirve, %7+ günlük hareket, eski elle girilmiş fiyat). Cümleler durumu ve kuralı yazar; "al/sat" kararı yalnızca kullanıcının kendi kuralı için söylenir ("kendi kuralın satışı öngörüyor"). Sayfa "tarama sinyali, yatırım tavsiyesi değildir" notunu taşır.
- Ana sayfada portföy şeridi (toplam, günlük değişim, ilk iki uyarı).
**Sonuçlar:** Uyarılar şimdilik yalnızca sitede görünür. Telefona bildirim için bir kanal (ör. Telegram botu) ve anahtarı gerekir; anahtar gelince ayrı bir karar olarak eklenecek. Bölünme sonrası maliyet otomatik düzeltilmez, kullanıcı günceller.

## ADR-033: ABD izleme listesi (2026-12-20)

**Bağlam:** ABD fiyatları S&P 500 ve Nasdaq-100 evreniyle sınırlı (Massive tüm ABD'yi getirse de silver evrenle süzer); portföydeki bazı semboller bu evrende değil.
**Karar:** Çalıştırıcının `WATCHLIST_US` ortam değişkenindeki semboller (virgülle ayrılmış) `wikipedia.us_universe` anlık görüntüsüne `WATCH` endeks koduyla eklenir. Böylece Massive günlük fiyatları, Tiingo geçmişi (listede önceliklidir) ve SEC temelleri bu semboller için de çekilir; pipeline değişmez. Liste repoda değil, Coolify ortam değişkeninde ve özel Databricks volume'unda durur. Sitede `WATCH` "İzleme listesi" olarak görünür.
**Sonuçlar:** Siteye yeni eklenen bir ABD hissesinin fiyatı için sembol bu değişkene de eklenmelidir; o zamana kadar elle girilen fiyat kullanılır.

## ADR-034: Ferah tasarım (2026-12-20)

**Bağlam:** Koyu üst bant, 14 öğeli menü, 15 piksellik sık tablolar sayfaları kalabalık gösteriyordu; site sahibi aracı kurum uygulamasındaki gibi sade ve ferah bir görünüm istedi.
**Karar:** Açık üst bant ve tek satırda yedi ana bölüm (Portföyüm, Radar, Çıkarımlar, BIST, ABD, Haberler) ile "Diğer" açılır menüsü (Araçlar, Piyasalar, Bilgi). Gövde 16 piksel / 1,6 satır aralığı, bölümler arası 64 piksel, tablolarda 11-14 piksel hücre boşluğu, 14 piksel köşe yarıçaplı kartlar, serin açık zemin. Üç mercek renkleri (nominal mürekkep, reel kehribar, dolar çelik mavisi) korunur. Portföy dağılımında doğrulanmış kategorik palet kullanılır; renk hisseye giriş sırasıyla bağlanır (ağırlık sırası değişince renk değişmez). Karanlık mod aynı tonların koyu zemin adımlarıyla.
**Sonuçlar:** Sayfa şablonları değişmedi; değişiklik stil dosyası, üst bant ve yeni portföy bileşenleriyle sınırlı.

## ADR-035: Telefona bildirim, Web Push ile (2026-12-20)

**Bağlam:** Site sahibi portföy uyarılarının telefona gelmesini istedi. GitHub Actions faturalama kilidinde; Telegram ya da e-posta servisi bir hesap ve anahtar gerektiriyor.
**Karar:**
- Site, tarayıcıların kendi bildirim altyapısıyla (Web Push, RFC 8030/8291/8292) doğrudan gönderir. Hiçbir servisten anahtar gerekmez: VAPID anahtar çifti ilk kullanımda üretilir ve kalıcı veri klasöründe (`push_vapid.json`, 0600) durur. Aboneler `push_subs.json`'da (en çok 10 cihaz), gönderilmiş uyarılar `push_sent.json`'da.
- İçerik aboneliğin anahtarıyla aes128gcm ile şifrelenir; Apple, Google ve Mozilla'nın push servisleri yalnızca şifreli veri görür. VAPID kimliği olarak e-posta değil sitenin adresi kullanılır. Yalnızca bilinen push servislerinin adreslerine istek atılır.
- Kütüphane: `py-vapid` (imza) ve `http-ece` (şifreleme), gönderim sitenin zaten kullandığı httpx ile. `pywebpush` aiohttp ve requests getirdiği için kullanılmadı; davranışı onun kaynak kodundan doğrulandı.
- iPhone'da bildirim yalnızca ana ekrana eklenmiş sitelere gelir: site bir uygulama bildirimi (`/manifest.webmanifest`), hizmet çalışanı (`/sw.js`) ve simgeler sunar. Portföy sayfası cihaza göre adımları gösterir.
- Coolify'daki zamanlanmış görev (`python -m app.notify`) günde iki kez yeni uyarıları tek bildirimde toplar. Bilgi notları bildirim olmaz. Aynı durum bir kez gönderilir (anahtar: kural, sembol, yön, olay günü); durum ortadan kalkıp yeniden oluşursa tekrar gönderilir. Hiçbir cihaza ulaşmayan gönderim "gönderildi" sayılmaz; süresi dolan abonelik (404/410) silinir.
**Sonuçlar:** Bildirim sitenin veri güncelliğine bağlıdır; veri çekme durursa yeni uyarı da oluşmaz. Telegram gibi başka bir kanal istenirse aynı `compose` çıktısı oraya da gönderilebilir.

## ADR-036: Portföy sayfası analiz düzeni (2026-12-20)

**Bağlam:** Portföy sayfası değer ve tabloyu gösteriyordu; site sahibi bir yatırım analizi gibi okunabilen, ferah bir düzen istedi.
**Karar:** Sayfa bir rapor gibi sıralanır: özet (toplam, dağılım), portföy analizi, uyarılar, hisse analizi kartları, pozisyonlar, üç bazda getiri, izleme listesi, telefon bildirimi.
- Portföy analizi dört gösterge verir: etkin hisse sayısı (1 / ağırlık karelerinin toplamı; 4'ün altı yoğun), en büyük iki pozisyonun payı, 200 günlük ortalamanın altındaki hisse sayısı, ağırlıklı ortalama oynaklık (son 3 ay, yıllık). Altında sade cümleli bulgular: yoğunlaşma ve %30 düşüş etkisi, hisselerin birlikte hareketi (son 6 ayın günlük getirilerinde ortalama korelasyon), trend ve en derin düşüş, eksik veri.
- Her hisse kartında son bir yılın düzeltilmiş fiyatı ve 200 günlük ortalaması (fiyat çizgisi hissenin dağılımdaki rengiyle, ortalama gri kesikli; üzerine gelince tarih ve değerler), 1/3/12 aylık getiri, zirveden uzaklık, 200 günlük ortalamaya uzaklık, oynaklık, tarama sinyali ve kullanıcının seviyeleri.
- Tarama sinyali tanımı sayfada yazar: fiyat ortalamanın üstünde ve son 3 ay artıdaysa "güçlü trend", ikisi de tersiyse "zayıf trend", karışıksa "kararsız". Geleceği söylemediği ve yatırım tavsiyesi olmadığı belirtilir.
**Sonuçlar:** Fiyat geçmişi olmayan hisselerde kart yalnızca değer ve seviyeleri gösterir; analiz bu hisseleri "eksik veri" olarak ayrıca yazar.

## ADR-037: Portföyün geçmişi, kriz testi, dengeleme ve 3 aylık kırılım (2026-12-20)

**Bağlam:** Portföy analizi bugünün fotoğrafını veriyordu. Site sahibi "ben olsan ne yapardın" ve al/sat uyarıları istedi; bunun dürüst karşılığı riski geçmiş veriyle göstermek ve kendi kurallarını hesaba dökmektir.
**Karar:**
- **Bu portföy son bir yılda** (`web/app/pfrisk.py`): bugünkü adetler bir yıl önce alınıp tutulsaydı değerin seyri. Her hissenin düzeltilmiş serisi bugünkü kapanış ölçeğine çevrilip adetle çarpılır, ortak işlem günlerinde toplanır. Piyasa kıyası sitenin eşit ağırlıklı vekil endeksiyle (`us_ew`, `bist_ew`), ikisi de başlangıç = 100, tek eksende. Ölçüler: getiri, en büyük düşüş (tarih ve tutarla), kötü bir gün (günlük getirilerin en kötü %5'i), beta, yıllık oynaklık. Hangi hisselerin hesapta olduğu ve kapsanan ağırlık her zaman yazılır. Gerçek getiri değildir: alım satımlar hesaba girmez.
- **Geçmiş krizlerde bu hisseler:** `crises.py` pencerelerinde (piyasaya göre ABD+küresel ya da TR+küresel) bugünkü ağırlıklarla, o dönemde işlem gören hisselerin pencere getirisi; taban, pencereden önceki son kapanış. Pencere sonunda işlem görmeyen hisse atlanır, kapsam satırda gösterilir.
- **Dengeleme hesabı:** tek hisse sınırını aşan pozisyonda sınıra inmek için satılacak adet ve tutar, satış parası portföyde kalırsa (yeni pay = sınır). "Bir hesap, öneri değil" notuyla; vergi ve komisyon dahil değil.
- **3 aylık kırılım uyarısı:** son kapanış önceki 63 işlem gününün en düşüğünün altına inerse olumsuz, en yükseğinin üstüne çıkarsa olumlu uyarı (trend izleyen yaklaşımların okuduğu destek/direnç kırılımı). Kartta son 3 ayın aralığı ve 200 günlük ortalama, düzeltilmiş seriden bugünkü fiyat ölçeğine çevrilerek gösterilir.
- Ağır hesaplar yalnızca portföy sayfasında (`view(deep=True)`); ana sayfa ve bildirim görevi çalıştırmaz. Hesap hatası sayfayı düşürmez, bölüm boş kalır.
**Sonuçlar:** Fiyat geçmişi olmayan hisseler bu bölümlerde yer almaz; veri çekme anahtarları girilip izleme listesi dolunca kapsam kendiliğinden genişler.

## ADR-038: ABD fiyatlarında Tiingo dönemi önceliği ve bölünme geçmişinin tam penceresi (2026-12-20)

**Bağlam:** Sitedeki tarama (`python -m app.query abd_sicramalar`) düzeltilmiş ABD serisinde iki tür hata buldu.
- Bazı 2025 bölünmeleri düzeltmeye girmemişti: NOW 18.12.2025 (5:1), IBKR 18.06.2025 (4:1), TPL 23.12.2025 (3:1). Bir günde −%70..−%80 görünüyordu. Massive bölünme ve temettü olayları haftalık olarak yalnızca son 60 günlük pencereyle çekiliyordu; daha eski olaylar, o hissenin Tiingo geçmişi henüz inmemişse eksik kalıyordu.
- Massive sembolü o günkü sahibine göre verir. Sembol bir fondan devralınmışsa (BNY: 2024-12 ile 2026-02 arası ~10 $'lık bir fon, sonrasında banka) ya da yeni halka arzda eski bir ETF'nin sembolü kullanılmışsa, çakışan günlerde Massive öncelikli olduğu için Tiingo'nun doğru geçmişi eziliyordu.
**Karar:**
- Silver'da bir hisseyi Tiingo kapsıyorsa o hissede Massive fiyatları ve bölünmeleri yalnızca son Tiingo gününden sonra kullanılır. Bu, temettüdeki kuralın (ADR-026) aynısıdır; Tiingo hisseyi şirket olarak izlediği için sembol devirlerinden etkilenmez.
- Çalıştırıcı ayda bir (`abd-bolunme-gecmisi`) Massive bölünme ve temettülerini ücretsiz planın tam 2 yıllık penceresiyle yeniden çeker. Haftalık 60 günlük iş kesintiye uğrasa da olaylar eksik kalmaz; tekrarlar silver'da ayıklanır. Anahtarlar girilince ilk açılışta da bir kez çalışır (`ops/ingest_request.txt`).
**Sonuçlar:** Massive'in Tiingo ile çakışan günlerdeki satırları artık kullanılmaz; iki kaynak da düzeltilmemiş kapanış verdiği için fiyat bazı değişmez. Tiingo geçmişi olmayan hisselerde sembol devri riski sürer; tarama sorgusu bu yüzden sitede kalır. 2000 öncesindeki birkaç sıçrama (eski Tiingo bölünme günleri) ayrıca incelenecek.

## ADR-039: TSB kasko arşivinin Databricks'ten bağımsız yerel kopyası (2026-12-20)

**Bağlam:** TSB toplu Excel paylaşımını 1 Ocak 2027'de bitiriyor. Arşiv 18 Aralık'ta volume'a alındı (2020-04 → 2026-12R1, 139 yayın), ama iki boşluk kaldı: 202406R4 ayrıştırma hatasıyla düştü (dosyada 28.934 düzgün satırın ardından marka/tip kodu ve adı olmayan 86.802 sahipsiz değer satırı var) ve çalıştırıcıda `DATABRICKS_TOKEN` girilmediği için 18 Aralık'tan sonraki yayınlar hiç çekilemiyor. Anahtar 31 Aralık'tan sonra girilirse o yayınlar kaybolabilir.
**Karar:**
- Ayrıştırıcı kodu olmayan satırları atar ve sayısını loglar (hangi araca ait oldukları bilinemez). 202406R4'ten 68.424 satır çıkar (komşu yayınlarda ~79 bin).
- `TSB_LOCAL_DIR` artık ham Excel arşividir: dosya orada varsa oradan okunur, siteden indirilen her dosya oraya da yazılır. Çalıştırıcıda `/state/tsb` (Coolify kalıcı diski; tüm arşiv ~300 MB).
- Zamanlamadaki işlere `offline: true` eklenebilir: Databricks'e dokunmayan bu işler anahtar yokken de çalışır. `tsb-arsiv` (her gün 12:20 TSİ) `run tsb.kasko_values --backfill`'i yerel hedefe (`/state/raw`) yazar; Databricks güncellemesini tetiklemez.
- Yetiştirme iş başına: kaydı olmayan (hiç çalışmamış) işin son 40 gün içindeki tetiklenmesi çalıştırılır. Böylece anahtar yokken yalnızca TSB arşivinin çalışmış olması, anahtar gelince haftalık ve aylık işlerin yetiştirilmesini engellemez. Anahtar yokken diğer işlerin tetiklenmesi kaydedilmez.
- `ops/ingest_request.txt`'e bir kez `run tsb.kasko_values --backfill`: anahtar gelince volume'daki eksik yayınlar (202406R4 ve 18 Aralık sonrası) yerel arşivden yüklenir; TSB dosyaları kaldırmış olsa da çalışır.
**Sonuçlar:** Değişiklik Coolify'da `main`'den yayınlanınca devreye girer; 1 Ocak'tan önce birleştirilmeli. TSB 2027'de dosyaları yayında tutarsa günlük iş eskisi gibi devam eder; kaldırırsa günlük işteki TSB istekleri 404 alır ve atlanır.

## ADR-040: S&P 500'ün tarih aralıklı üyeliği (2026-12-21)

**Bağlam:** ABD için strateji testi yapılmıyordu, çünkü evren bugünkü endeks üyelerinden kuruluyor (hayatta kalma yanlılığı: sonradan çıkarılan, batan ya da satın alınan şirketler geçmişte de yokmuş gibi görünüyor). BIST testi evreni her ay işlem hacminden kurduğu için bu sorunu taşımıyor. Wikipedia'daki S&P 500 değişiklik tablosu 2026-08'de "List of S&P 500 companies" sayfasından "Historical components of the S&P 500" sayfasına taşınmıştı.
**Karar:**
- `wikipedia.sp500_changes` (haftalık): değişiklik tablosu (`id="changes"`): yürürlük tarihi, giren ve çıkan sembol ve ad, gerekçe. 2026-12-21 itibarıyla 418 satır (1976-2026). Yılda 15-30 değişiklikle 2011'den sonrası eksiksize yakın, 2007 öncesi seyrek.
- `us_universe`'e bileşen tablosunun "Date added" sütunu (`date_added`) eklendi. Sembolü üyeyken değişen şirketlerde (FB -> META) giriş kaydı eski sembolde kaldığı için başlangıç buradan alınır.
- `silver.sp500_membership`: üyelik [start_date, end_date) aralıkları (`finans_logic.sp500_membership`). Çıkarılan hissenin girişi, aynı sembolün bir önceki çıkışından sonraki son giriş kaydıdır. Arada giriş kaydı yoksa aralık atılır. Boş start_date, girişin tablodan önce olduğunu söyler; bu yüzden tarih aralıklı evren yalnızca 2011'den sonra kullanılır (`SP500_RELIABLE_FROM`).
- Doğrulama (gerçek veri, yerel PySpark): 2011-01 ile 2026-12 arasında her ay sonunda 493-505 üye çıkıyor (ortalama 501). Gerçek endeks 500-505 hisse taşır; 2011'in ilk aylarındaki 493-494, o yılda birkaç değişikliğin listede eksik olduğunu gösteriyor.
- Site, tabloyu `sp500_membership` olarak kopyalar. `python -m app.query sp500_kapsam`, her yıl 30 Haziran'daki üyelerin kaçının fiyatı olduğunu ve sonradan çıkarılanların kapsamını gösterir.
**Açık kalan:** Sonradan çıkarılan hisselerin fiyatları henüz yok. Tiingo yalnızca bugünkü evreni çekiyor, pipeline da ABD fiyatlarını bugünkü evrenle süzüyor. Tiingo belgeleri borsadan çıkmış sembollerin ücretsiz planda verilip verilmediğini söylemiyor: meta uç noktası "şu an kapsanan" varlıkları gösteriyor. Ayrıca ayda 500 farklı sembol sınırını bugünkü evren dolduruyor. Anahtar girilince önce tek bir çıkarılmış sembolle (ör. Ansys `ANSS`, 2025-07'de çıktı) meta ve fiyat isteği denenecek. Kapsıyorsa eski üyeler için tek seferlik geçmiş indirme ve aylık yenilemenin seyreltilmesi ayrı bir kararla eklenecek. Sembolü sonradan başka şirkete geçmiş eski üyeler (Tiingo verisi çıkış tarihinden sonra başlıyorsa) dışarıda bırakılacak. ABD strateji testi bundan sonra.
