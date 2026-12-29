# Mimari kararlar (ADR)

Yeni bir karar alındığında en alta ekle: bağlam, karar, sonuçlar.

## ADR-001: Databricks Free Edition (2026-12-18)

**Bağlam:** Kişisel, ticari olmayan proje.
**Karar:** Databricks Free Edition. Workspace adresi repoya yazılmaz; `DATABRICKS_HOST` ortam değişkeninde (GitHub Actions'ta depo değişkeni, Coolify'da ortam değişkeni) durur.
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

- Düzeltilmiş kapanış, bültendeki "önceki kapanış" (kurumsal işlem gününde düzeltilmiş baz fiyat) ile bir önceki kapanışın oranından türetilir; temettü ve bedelsizler otomatik yakalanır. **Düzeltme (ADR-045):** bu yalnızca Aralık 2015 - Ağustos 2016 bültenleri için doğruymuş; sonrasında bülten günü işaretler ama fiyatı düzeltmez.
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

## ADR-016: Web sitesi (kişisel alan adı, Coolify) (2026-12-18)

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
**Durum:** Görsel dil ADR-039 ile değişti (koyu tema). Menü düzeni ve rengin hisseye giriş sırasıyla bağlanması geçerli.

## ADR-035: Telefona bildirim, Web Push ile (2026-12-20)

**Bağlam:** Site sahibi portföy uyarılarının telefona gelmesini istedi. GitHub Actions faturalama kilidinde; Telegram ya da e-posta servisi bir hesap ve anahtar gerektiriyor.
**Karar:**
- Site, tarayıcıların kendi bildirim altyapısıyla (Web Push, RFC 8030/8291/8292) doğrudan gönderir. Hiçbir servisten anahtar gerekmez: VAPID anahtar çifti ilk kullanımda üretilir ve kalıcı veri klasöründe (`push_vapid.json`, 0600) durur. Aboneler `push_subs.json`'da (en çok 10 cihaz), gönderilmiş uyarılar `push_sent.json`'da.
- İçerik aboneliğin anahtarıyla aes128gcm ile şifrelenir; Apple, Google ve Mozilla'nın push servisleri yalnızca şifreli veri görür. VAPID kimliği olarak e-posta değil sitenin adresi kullanılır. Yalnızca bilinen push servislerinin adreslerine istek atılır.
- Kütüphane: `py-vapid` (imza) ve `http-ece` (şifreleme), gönderim sitenin zaten kullandığı httpx ile. `pywebpush` aiohttp ve requests getirdiği için kullanılmadı; davranışı onun kaynak kodundan doğrulandı.
- iPhone'da bildirim yalnızca ana ekrana eklenmiş sitelere gelir: site bir uygulama bildirimi (`/manifest.webmanifest`), hizmet çalışanı (`/sw.js`) ve simgeler sunar. Portföy sayfası cihaza göre adımları gösterir.
- Coolify'daki zamanlanmış görev (`python -m app.notify`) günde iki kez yeni uyarıları tek bildirimde toplar. Bilgi notları bildirim olmaz. Aynı durum bir kez gönderilir (anahtar: kural, sembol, yön, olay günü); durum ortadan kalkıp yeniden oluşursa tekrar gönderilir (2026-12-21, ADR-040: ancak ortadan kalktıktan 12 saat sonra; seans içi fiyat eşiğin etrafında gidip gelince her geçişte bildirim gitmez). Hiçbir cihaza ulaşmayan gönderim "gönderildi" sayılmaz; süresi dolan abonelik (404/410) silinir.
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

## ADR-039: Investa tabanlı koyu tasarım dili (2026-12-21)

**Bağlam:** Site sahibi, Behance'teki "Investa" fintech tasarım kitinin (ekran görüntüleri ve kitin ölçü sayfası) siteye birebir uygulanmasını istedi. Behance sayfası otomatik isteklere bot doğrulamasıyla kapalı olduğu için kit, sahibinin yüklediği dosyalardan okundu.
**Karar:** ADR-034'ün açık temasının yerini alır.
- **Yalnızca koyu tema.** Zemin #0A0A0A; kartlar #141414, iç kutular #1C1C1C ve #262626, çizgi #2A2A2A. Metin #FFF ve #A0A0A0. Vurgu, etkin menü ve ana düğme rengi limon yeşili #D9FD05 (üzerine gelince #C8E804, pasifken #4A5A02). Durum renkleri: iyi #34D399, dikkat #F5A623, risk #EF4444.
- **Yazı:** Satoshi (500 ve 700), Fontshare'den, ITF Free Font License. Türkçe harfler ve tablo rakamları (`tnum`) yazıtipinde var; ₺ yok, TL yazılır. Ölçek kitteki gibi: başlık 32/700, bölüm 24/500, kart başlığı 18/700, gövde 14, küçük metin 12.
- **Bileşenler:** kartlarda 12, düğmelerde 24, menüde 16 piksel köşe; hap biçimli üst menü ve ikonlu bölümler; arama, uyarılar ve hesap için yuvarlak ikon düğmeleri; ikonlu KPI kartları; açılır satırlı pozisyon listesi; halka dağılım grafiği; risk çubuğu (sayı, renkli etiket, 8 piksel çubuk); çerçeveli ve %15 tonlu rozetler; 44×24 anahtar düğmeler; numaralı uyarılar ve "Bulgu 01" kartları. İkonlar Lucide çizim diliyle (ISC lisansı) satır içi SVG.
- **Kitten bilinçli sapmalar:**
  - Investa adı, logosu ve ✦ işareti alınmadı; Finans Radarı adı ve radar işareti kalır (radarın tarama kolu limon yeşili).
  - Soluk metin #666 yerine #8A8A8A: küçük metinde WCAG AA kontrastı için. #666 yalnızca pasif öğelerde.
  - Kitin kategorik sırası (limon, mavi, mor, turuncu) renk körlüğü denetiminden geçmedi (mavi ile mor yan yana, döteranopide ΔE 1,3). Sıra limon, mavi, turuncu, mor, pembe, camgöbeği, kehribar, yeşil olarak değişti; bitişik çiftler renk körlüğünde en az ΔE 8,5.
  - Üç mercek: nominal limon, reel turuncu, dolar mavi; piyasa kıyası gri ya da mavi.
  - Arama kutusu üst bantta ikon düğmesinin açtığı pencerede; tema düğmesi yok.
**Sonuçlar:** Sayfa şablonlarının çoğu değişmedi: bölümler kendiliğinden kart olur. Ana sayfa, portföy ve giriş sayfası yeni bileşenlerle yeniden düzenlendi. Grafikler aynı değişkenleri okur: kesikli ızgara, degrade alanlar, koyu araç ipucu. Yazıtipi dış kaynaktan yüklenir; yüklenmezse Inter ve sistem yazıtipine düşer.

## ADR-040: Claude ile hisse analizi (yalnızca ABD: önce portföy, sonra Nasdaq adayları), karma düzen (2026-12-21, kabul edildi, çalışıyor; güncel ayarlar Değişiklik 3'te)

**Bağlam:** Repo sahibi portföyündeki ABD hisseleri için her gün AL/TUT/SAT, bütün ABD hisselerinden aday ve anlık fiyat istedi. 2026-12-21 pilotunda (kurgusal veri, ~1,70 USD) Opus 5.5 xhigh hisse başına 32.000 çıktı token'ını düşünmeye harcayıp metin üretmedi (0,67 USD); Sonnet 5.5 medium tam analizi 0,137 USD'ye yazdı.
**Karar:** Yalnızca ABD. Her gün portföy hisseleri ve tarama ilk 20'sine yeni girenler Sonnet 5.5 ile Batch API'den; ~5.700 hissenin taraması pipeline'da, Claude'suz; seans içi anlık fiyat Tiingo IEX (`tngoLast`, ücretsiz anahtar); haftada bir Opus 5.5 high (Batch) derin analiz ve Opus 5.5 xhigh portföy özeti. Anahtar Coolify'da `finans-radar-web` ortam değişkeni `ANTHROPIC_API_KEY`. Ayrıntılar `docs/AI_ANALIZ_PLANI.md`.
**Sonuçlar:** Tahmini 55-80 USD/ay (10 portföy hissesiyle). Sinyaller geçmişte test edilemez (model geçmişi bilir); her sinyal kaydedilip ileriye dönük ölçülür. Etiket AL/TUT/SAT, "tarama sinyalidir, yatırım tavsiyesi değildir" notuyla. Veri çekme anahtarları girilmeden sinyal üretilmez.

**Uygulama (2026-12-21):**
- **Evren:** `silver.us_universe` endeks ve izleme satırlarına Nasdaq Trader dizinindeki adi hisseleri `index_code = 'LISTED'` ("Diğer ABD") olarak ekler. ETF, test hissesi, varant, rüçhan, birim, imtiyazlı, borçlanma aracı, ETN, sertifika ve fon hariç (sembolde `$` ya da `.U/.W/.WS/.R/.RT/.WI` eki, adda bu sözcükler ya da kupon oranı); ADS'lerdeki "right to receive", "Unit Corporation", "... Bond, Inc." adi hisse sayılır. Aralık 2026 dizininde 13.270 satırdan 5.576 adi hisse kalıyor. Yeni hisseler yalnızca Massive'in 2 yıllık fiyatıyla gelir; SEC temel verisi ve Tiingo derin geçmişi eskisi gibi endeks + izleme listesiyle sınırlı (`fetch_us_universe`), bu yüzden çoğunda "bilanço verisi yok" uyarısı ve eksik skor (0,4) olur.
- **Likidite:** `us_screen` artık tüm evrende; likit hisse son 20 işlem gününün ortalama işlem hacmi en az 5 milyon USD ve fiyatı en az 1 USD olan hisse. Skor yüzdelikleri ve `rank` yalnızca likitler arasında. `ticker` fiyat tablosunun sembolü (BRK.B), SEC'in sembolü `sec_ticker` (BRK-B); SEC verisi olmayan hisse de sitede bulunur. `/abd` sayfası sıradaki ilk 1.000 hisseyi gösterir, arama tüm listede sunucuda yapılır.
- **Seans içi fiyat** (`web/app/realtime.py`): Tiingo `GET /iex` (tüm semboller tek istekte, saatte en çok 6 istek), `tngoLast`; NYSE takvimi kodda (tatiller, Good Friday, yarım günler, yaz saati). Seans dışında ve `REALTIME_INTERVAL_MIN` (10) dolmadan istek yok; `REALTIME_MONTHLY_MB` (900) aylık bayt sınırı. Tiingo'nun kotayı sıkıştırılmış mı açılmış bayt mı saydığı belgelerde yok: ikisi de `realtime_usage.json`'a yazılır, sınır sıkıştırılmış bayta uygulanır; sunucuda ilk hafta ölçülmeli. Portföy anlık fiyatı veriden yeniyse kullanır; uyarılar ve günlük hareket buna göre. ADR-035'i değiştirir: ortadan kalkan uyarı 12 saat hatırlanır (`REARM_HOURS`), fiyat eşiğin etrafında gidip gelince her geçişte bildirim gitmez.
- **Claude** (`web/app/ai_signals.py`, Anthropic Python SDK 2.23.0): günlük iş portföy (önce eldekiler ağırlık sırasıyla, sonra izleme listesi) ve "AL adayı ilk 20"ye (likitler arasında kompozit sıra) önceki günden sonra yeni girenler, en çok `AI_MAX_CANDIDATES` (5), 7 gün içinde incelenmiş aday hariç; `claude-sonnet-5-5`, effort `medium`, `max_tokens` 32.000, Batch API. Pazar (İstanbul): portföy + ilk 20, `claude-opus-5-5` effort `high`, `max_tokens` 48.000, Batch; sonuçlar gelince portföy özeti `claude-opus-5-5` effort `xhigh`, `max_tokens` 64.000, akışla. Seans içi fiyat son sinyalin tetik seviyesini geçince günde en çok `AI_MAX_RELOOKS` (2) yeniden bakış (Sonnet 5.5, normal istek, akışla). Batch dışı isteklerde sunucu tarafı yedek açık (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`): ret olursa istek aynı çağrıda ret türüne göre seçilen modelle sürer; Batch API bunu kabul etmez.
- **İstem ve çıktı:** sistem istemi sabit ve önbellekli (`cache_control`, yaklaşık 2.000 token; en küçük önbellek boyunun üstünde), hisseye özgü veri kullanıcı mesajında JSON: tarama satırı, son 30 gün fiyat ve hacim, 24 ay sonu, S&P 500 ve eşit ağırlıklı sepetin getirileri, son 180 günün SEC başvuruları (veri gününden sonrası yok), yıllık SEC kalemleri, rol (portföy ağırlığı; alış maliyeti verilmez) ve önceki sinyal. Yanıt `output_config.format` json_schema: sinyal, güven, özet, gerekçeler, riskler, tetik seviyeleri (yön, fiyat, eylem, not), veri notları. `stop_reason` ret ya da `max_tokens` ise sinyal sayılmaz; şemaya uysa da kodda yeniden denetlenir.
- **Bütçe:** `AI_DAILY_BUDGET_USD` her İstanbul günü için tavan; 0 ya da boşsa istek gönderilmez (varsayılan). İş gönderilmeden en kötü durum (girişin tamamı önbelleğe yazılır, `max_tokens` dolar; Batch'te yarı fiyat) ayrılır, sonuç gelince gerçek maliyet yazılır. Bütçe yetmezse liste sondan kırpılır (önce adaylar). Hisse başına en kötü durum: günlük ~0,17 USD, haftalık Opus ~0,50 USD, yeniden bakış ~0,34 USD; özet ~1,4 USD. Ret sonrası yedek modelle yanıtın maliyeti bilinmeyen model için kötümser fiyatla yazılır.
- **Veri tazeliği:** sitedeki ABD taraması son kapanmış NYSE işlem gününden en çok bir işlem günü geride olabilir; değilse "veri eski" (Engeller 1) ve istek yok.
- **Kayıt ve isabet:** `/data/ai_signals.jsonl` (her sinyal: veri günü, fiyat, S&P 500 düzeyi, model, effort, kullanım, maliyet), `ai_jobs.json`, `ai_state.json`, `ai_weekly.json` (0600). S&P 500 fiyat endeksi (FRED `SP500`) siteye `sp500_daily` olarak senkronlanır. Strateji sayfası her sinyali 21 ve 63 işlem günü sonra düzeltilmiş kapanışla S&P 500'e göre fazla getiriyle ölçer; AL'da artı, SAT'ta eksi isabet. Portföy kartında son sinyal; sinyal değişince ve tetik geçilince uyarı (bildirime gider).
- **Zamanlama** (`ops/web_tasks.yml`, Coolify `finans-radar-web` görevleri): `python -m app.realtime` hafta içi 13-21 UTC her 10 dakikada, `python -m app.ai_signals` her gün 06:20-18:20 UTC saat başı. Görevler Coolify'a henüz eklenmedi; `TIINGO_API_KEY` sitede tanımlı değil.

**Değişiklik (2026-12-21 akşam, kullanıcı kararı): günlük tavan 3 USD, bütçe kalırsa BIST 100.**
- `AI_DAILY_BUDGET_USD=3` Coolify'da `finans-radar-web`'e eklendi (gizli değer değil); kod yayına alınınca geçerli.
- Kapsam yalnızca ABD değil: önce portföy ve ABD, bütçe kalırsa BIST 100. İşler `ai_state.json`'da bir kuyrukta öncelik sırasıyla bekler: ABD portföyü (ağırlık sırasıyla), BIST portföyü, ABD izleme, BIST izleme, haftalık portföy özeti, ABD adayları, BIST 100. Her çalıştırma bitmiş Batch işlerini toplar, yeni veri günü geldiyse (ABD ve BIST ayrı) işleri sıraya ekler ve kalan günlük bütçeye sığanları tek Batch işiyle gönderir. Sığmayan öğede durulur; sonuç gelince gerçek maliyet ayrılan tutarın yerine geçer ve açılan bütçeyle sıra bir sonraki saatlik çalıştırmada sürer. Bekleyen iş yoksa (bütçe o gün artmayacak) daha küçük işler kalan bütçeyi kullanabilir. Yeni veri günü gelince aynı pazarın eski işi düşer; haftalık iş hafta bitince düşer; aynı hisse ve gün için haftalık derin analiz günlüğün yerine geçer. Pazar günü adaylar ve BIST 100, portföyün haftalık analizi ve özeti bitene kadar bekler.
- **BIST işi:** portföy ve izleme listesindeki BIST hisseleri her yeni BIST gününde; BIST 100 üyeleri (`in_bist100`) en uzun süredir incelenmeyenden başlayarak, son 7 günde incelenenler hariç. Claude Sonnet 5.5, effort `medium`, `max_tokens` 32.000, Batch API; ABD'ninkinden ayrı, önbellekli BIST sistem istemi. Sinyalin anlamı BIST'in en likit 100 hissesinden oluşan eşit ağırlıklı sepete (sitenin `bist_ew` vekili; resmî BIST 100 verisi lisanslı) göre. Seans içi fiyat ve yeniden bakış yalnızca ABD'de.
- **BIST veri dosyası** (kural 7 ve 8): tarama satırı; son 30 gün fiyat ve işlem hacmi (kurumsal işlem günleri işaretli); 24 ay sonu düzeltilmiş kapanış ve 1, 3, 12 aylık getiri nominal TL, TÜFE ile reel TL ve USD bazında; sepetin getirisi üç bazda, USD/TRY, yıllık TÜFE ve politika faizi; as_of günü 18.00'den önce yayımlanmış KAP bildirimleri (180 gün) ve son dört finansal rapor. TÜFE ayı ertesi ayın 5'inden itibaren kullanılır (TÜİK ayın 3'ünde açıklar), bu yüzden reel getiride son bir iki ayın enflasyonu eksik olabilir; istemde yazılı.
- **BIST veri tazeliği:** tatil takvimi kodda yok; hafta içi günler sayılır, veri en fazla iki gün geride olabilir (bir tatil ve gece yüklemesi için pay). Uzun bayramda BIST işi durur, ABD sürer; iki pazar da eskiyse istek yok.
- **Kayıt ve sayfalar:** sinyal kaydında `market` alanı; anahtar pazar ve sembol (aynı sembol iki pazarda karışmaz). Portföy kartı BIST satırlarında da; Strateji sayfasında isabet pazar başına: ABD S&P 500'e, BIST eşit ağırlıklı sepete göre; BIST'te hissenin getirisi TL, reel TL ve USD sütunlarında (sepete göre fazla getiri bazdan bağımsız).
- **Maliyet:** gün başına en fazla 3 USD, ay başına en fazla ~90 USD. BIST 100 kalan bütçeyi doldurduğundan çoğu gün tavana yaklaşılır; beklenen 60-85 USD/ay (her BIST 100 hissesi haftada bir, portföy her gün). Pazar günü 3 USD'yle portföyün haftalık Opus analizi ve özeti sığar, ilk 20 adayın bir kısmı kalır.

**Değişiklik 2 (2026-12-21 öğleden sonra, kullanıcı kararı): tavan 2 USD, BIST kapalı, adaylar Nasdaq'tan.**
- `AI_DAILY_BUDGET_USD=2` (önceki 3 USD kararı geri alındı).
- BIST (portföydeki BIST hisseleri ve BIST 100) şimdilik Claude analizine girmez. Yeni ayar `AI_MARKETS` (virgülle `abd`, `bist`; varsayılan `abd`). Kapatılan pazarın kuyruktaki işleri bir sonraki çalıştırmada düşer; veri tazeliği yalnızca açık pazarlara bakar (BIST verisi taze diye ABD işi gönderilmez). BIST kodu ve önceki BIST sinyalleri olduğu gibi durur; `AI_MARKETS=abd,bist` ile yeniden açılır.
- Sıra: önce portföydeki ABD hisseleri (ağırlık sırasıyla) ve izleme listesi, sonra ABD adayları. Portföy dışı adaylar (günlük "ilk 20'ye yeni girenler" ve Pazar derin analizindeki ilk 20) yalnızca Nasdaq'ta listelenen likit hisselerden: yeni ayar `AI_CANDIDATE_EXCHANGE` (varsayılan `NASDAQ`; boş = bütün ABD evreni). Borsa bilgisi sitedeki `us_exchange` tablosundan (Nasdaq Trader dizini, `silver.us_listings`); tablo yoksa Nasdaq-100 üyeleri, o da yoksa aday yok (süzgeç sessizce genişlemez). Portföy ve izleme listesi borsadan bağımsız.
- **İlk çalışma:** görevler Coolify'a eklenip bir kez elle çalıştırıldığında veri (17 Aralık) son kapanmış seanstan (18 Aralık) bir işlem günü geride olduğu için taze sayıldı ve ilk Batch gitti: ABD portföy hisseleri, 5 aday, 10 BIST 100; ayrılan en kötü durum 2,97 USD, gerçek maliyet 0,172 USD. Veri çekme anahtarları girilmeden sinyal üretilmemesi niyeti, eşik bir seanslık gecikmeye izin verdiği için ilk gün tutmadı; o akşam ABD verisi eskir ve iş kendiliğinden durur.

**Değişiklik 3 (2026-12-24, kullanıcı kararı): yalnızca ABD, kısılmış harcama.** İstek: "sadece Amerikan hisselerini analiz etsin, BIST'i etmesin; bakiye çok az, gereksiz token harcayanların effort'unu ayarla".
- **BIST koddan kapalı.** `config.AI_ALLOWED_MARKETS = ("abd",)`; `AI_MARKETS` ve `NEWS_LLM_MARKETS` ortam değişkenleri BIST'i açamaz. 21 Aralık'tan sonra BIST'e istek gitmemişti, ama ilk günün 10 BIST sinyali sitede duruyordu: artık kart, uyarı ve isabet tablosu yalnızca açık pazarları okur (kayıt dosyası silinmez). `haber_llm` da yalnızca ABD stratejisidir. Yeniden açmak kod değişikliği ister.
- **Ölçülen maliyet** (21-23 Aralık, Coolify görev kayıtları): 39 incelemede 0,385 USD, hisse başına ~0,01 USD. Günlük iş ucuzdur; asıl kalem hiç çalışmamış olan Pazar işiydi (portföy + 20 aday, Opus `high`, ardından `xhigh` özet).

| İş | Önce | Şimdi | Neden |
|---|---|---|---|
| Günlük portföy, yeni aday, seans içi bakış (Sonnet 5.5) | `medium`, 32.000 | `medium`, 16.000 | Karar burada verilir; gerçek veride zaten az düşünüyor, `low` birkaç kuruş kazandırır |
| Haftalık derin analiz (Opus 5.5) | `high`, 48.000, portföy + 20 aday | `medium`, 24.000, yalnızca portföy ve izleme | Aday ilk 20'ye girdiği gün zaten inceleniyor; `high`'ın ölçülmüş bir kazancı yok |
| Haftalık portföy özeti (Opus 5.5, tam fiyat) | `xhigh`, 64.000 | `low`, 16.000 | Hazır analizleri toparlar, yeniden analiz etmez |
| Haber puanı (Haiku 5.5) | `low`, 1.024 | aynı | Zaten en ucuz ayar |

- `max_tokens` bir tasarruf ayarı değil emniyet sınırıdır: düşünmeyi de kapsar ve günlük tavandan ayrılan en kötü tutarı belirler. En kötü durum hisse başına günlük 0,17 → ~0,09, haftalık 0,50 → ~0,25, yeniden bakış 0,33 → ~0,17, özet 1,31 → ~0,35 USD. Pilotta en uzun Sonnet yanıtı 11.800 token'dı; sınır yanıtı kesecek kadar kısılmadı (kesilen yanıt boşa ödenir).
- **Kısa ve sade metin:** istem, okuyanın finans terimi bilmediğini söyler (ADR-044) ve listeleri üç maddeyle sınırlar; çıktı token'ı da azalır. Sinyalin tanımı değişmedi.
- **Ödenen yazı artık okunuyor:** adayların yazılı incelemesi hiçbir sayfada görünmüyordu; ABD hisse sayfasına "Yapay zekâ ne diyor?" bölümü eklendi (üç aydan eskisi gösterilmez).
- **Tahmin** (ölçüm değil): on hisselik portföyde ayda ~4-6 USD; önceki düzen, günlük tavan (2 USD) Pazar işini de sınırlasa bile ~8-12 USD olurdu, çoğu Pazar işinden. Opus `medium`'un gerçek maliyeti ilk Pazar çalışmasının kaydından okunur. Daha da kısmak için sıradaki adım, portföy hissesini her gün değil yalnızca yeni SEC bildirimi ya da belirgin fiyat hareketi olunca incelemek; "her gün" repo sahibinin isteği olduğu için yapılmadı.

## ADR-041: Canlı ortam düzeltmeleri: veri kaynaklarının sağlamlaştırılması, ABD temel veri düzeltmeleri, paylaşılan Tiingo kotası (2026-12-21)

**Bağlam:** 18-21 Aralık'ta çalıştırıcıda (Coolify `finans-radar-ingest`) anahtarlar eksikti; GitHub Actions da faturalama kilidindeydi, bu yüzden ne veri çekildi ne bundle dağıtıldı. Anahtarlar girildikten sonra sitede şu hatalar görüldü: Claude sinyalinde yanlış portföy ağırlığı (bir hissede gerçek payın iki katından fazla), taramada olmayan portföy hisselerinin fiyat geçmişi ve detay sayfası yok, elle girilmiş fiyatın "kapanış" diye gösterilmesi, FRED'in SP500/DJIA/VIXCLS için 403 vermesi, yakın zamanda bölünen bir hissede F/K 0,8 ve ROE %107, BRK.B ve FOXA'da PD/DD 0,00, IFRS raporlayan bir şirketin detay sayfasının 500 vermesi, BIST bilançolarının 78 şirkette kalması, `kap_news` ve `sec_filings` tablolarının hiç oluşmaması.
**Karar:**
- **Portföy ağırlığı** (`portfolio.current_weights`): ağırlık bütün portföyün TL değerine göre, elle fiyatlı ve taramada olmayan pozisyonlar dahil. Claude sinyali taramada olmayan portföy ve izleme hisseleri için de üretilir (fiyat tablosundan kurulan dosya, `in_screen: false`); hiç fiyatı olmayan hisse "fiyat verisi yok" ile atlanır.
- **Portföy hisselerine yedek fiyat geçmişi** (`web/app/pfhistory.py`): pipeline'ın ABD fiyatlarında olmayan portföy ve `WATCHLIST_US` hisseleri için site Tiingo günlük fiyatını kendisi çeker (sembol başına günde bir, çalıştırma başına 2 sembol, anlık fiyat göreviyle aynı sayaçlardan) ve `us_prices` görünümüne ekler; pipeline hisseyi kapsayınca yedek devreden çıkar. Tiingo'nun meta yanıtı yoksa sembol geçersiz sayılır ve portföyde uyarı çıkar. Portföy ve izleme hissesinin detay sayfası veri yokken 404 yerine boş durum gösterir.
- **Fiyat etiketi:** portföy başlığı fiyatın kaynağını yazar (kapanış günü ya da "elle girilen fiyat, gün"); pazar günü girilmiş elle fiyat cuma kapanışından yeni sayılmaz (`last_session`), kapanış gelince veri kullanılır ve günlük değişim dolar.
- **FRED:** anahtarsız `fredgraph.csv` Akamai bot korumasının arkasında ve seriden bağımsız, aralıklı 403 veriyor; aynı istekle bazı seriler 200 dönüyor. Hız sınırı ya da User-Agent değil. `FRED_API_KEY` tanımlıysa resmi `api.stlouisfed.org/fred/series/observations` kullanılır; değilse CSV denenir, 403 açıklamayla kaydedilir. Anahtar log satırlarında maskelenir.
- **EODHD isteğe bağlı:** `eodhd.*` tabloları pipeline'da kullanılmıyor (BIST fiyatları Borsa İstanbul bültenlerinden). Anahtar yoksa toplu zamanlamada sessizce atlanır; günlük işten çıkarıldı.
- **KAP finansal raporlar:** önce son 200 günde her şirketin en yeni raporu, sonra geçmiş. 403/429'da ya da art arda 3 bağlantı kopmasında çalıştırma durur (ADR-028'de yazılı olup kodda olmayan kural); kalan raporlar bir sonraki gece.
- **SEC:** User-Agent başlığı ASCII'ye çevrilir (Türkçe harf httpx'te hata veriyordu), boş ayar eksik sayılır. `ifrs-full` kavramları okunur (20-F veren yabancı şirketler). Çok sınıflı şirketlerde kapak hisse sayısı sınıflar toplanarak bulunur (eskiden bir sınıf rastgele seçiliyordu: BRK, FOXA).
- **Bölünme düzeltmesi:** SEC'in hisse başı kalemleri (EPS) ve hisse sayısı, raporun `filed` gününden sonra gerçekleşen bölünmelere göre bugünkü pay bazına çevrilir (`split_adjust_facts`, `silver.us_splits`). Massive bölünmeleri artık günlük (son 30 gün) çekilir. Ek olarak hisse sayısı × EPS ile net kâr uyuşmuyorsa ya da oran makul aralığın dışındaysa (F/K 1-1000, PD/DD 0,05-200, ROE ±%500) değer boş bırakılır ve skora girmez; Veri durumu sayfası 2026 bölünmelerini listeler.
- **Paylaşılan Tiingo kotası** (saatte 50, günde 1000 istek, ayda 500 farklı sembol; anahtar çalıştırıcı ve site arasında ortak): geçmiş işi ayda en fazla `TIINGO_MONTHLY_SYMBOLS` (400) farklı sembol, saatte 40 istek kullanır ve New York seansında (13:00-21:30 UTC) durur. Site saatte en fazla 10, günde 150 istek ve ayda 80 sembol kullanır (`REALTIME_MAX_*`); 429 ya da kota yanıtında `Retry-After` (yoksa saat sonu) kadar bekler. Anlık fiyat tek istekte (`/iex/?tickers=...`), yalnızca NYSE seansında; tatil kodda, plansız kapanış (10:00'dan sonra hiç taze fiyat yok) o gün istekleri durdurur.
- **ABD evreni:** Wikipedia ve Nasdaq dizini günlük çekilir. Endeks sayfalarından biri okunamaz ya da üye sayısı beklenen aralıkta değilse (S&P 500: 480-520, Nasdaq-100: 95-110) dosya yazılmaz, önceki gün geçerli kalır.
- **Massive temettüleri:** ay ay çekilir; tamamlanmış ve daha önce alınmış aylar atlanır (eski tek pencere dakikada 5 istek sınırında saatler sürüyordu).
- **Site senkronu:** Databricks'te henüz olmayan tablolar saatte bir yalnızca kendileri için denenir; Veri durumu sayfası nedenini yazar.
- **Detay sayfası:** temel veri satırları eksik alanda `None` döner (`FactRow`); şablonda alan yoksa sayfa çökmez.
**Sonuçlar:** Çalıştırıcıya `FRED_API_KEY` (ücretsiz) eklenmeli. `kap_news` ve `sec_filings` için pipeline kodunda hata yoktu: tablolar veri seti volume'a ilk kez yüklendikten sonraki güncellemede oluşur (KAP bildirimleri 21 Aralık 13:06 UTC'de ilk kez yüklendi; SEC başvuruları `SEC_USER_AGENT` boş olduğu için atlanıyordu). Claude harcamasındaki fark (11:50'de 2,97, 12:20'de 0,172 USD) sıfırlanma değil: 2,97 gönderimde ayrılan en kötü durum, 0,172 sonuç toplanınca yazılan gerçek maliyet; kayıt `/data` kalıcı biriminde. Durum çıktısı artık dökümü (`spent_detail`) gösterir.

## ADR-042: Strateji sinyalleri ve ileriye kayan test, ön kayıt (2026-12-21)

**Bağlam:** Repo sahibi hisse ve portföy sayfalarında, yayımlanmış ve test edilmiş kurallı stratejilerin AL / SAT / BEKLE sinyallerini geçmiş karneleriyle birlikte görmek istedi. Strateji ve parametre seçimi sonuçlara bakarak yapılırsa geçmiş test kendini kandırır (McLean-Pontiff 2016; Harvey-Liu-Zhu 2016; Bailey-López de Prado 2014). Bu yüzden stratejiler, parametreler, test yöntemi ve "işe yarıyor" kuralı **gerçek veride hiçbir sonuç görülmeden** bu kayıtta sabitlendi. Literatür notu: `docs/STRATEJI_ARASTIRMA.md`. Sonradan bir parametre değişirse bu ADR'ye "Değişiklik" olarak, gerekçesi ve hangi sonuçları gördükten sonra yapıldığıyla yazılır; deneme sayısı (Deflated Sharpe'taki N) artar.

**Stratejiler (ön kayıt; 7'si geçmişte test edilir, 8.'si yalnızca ileriye dönük):**

| Anahtar | Ad | Kural (t günü kapanışında, yalnızca t'ye kadarki veriyle) | AL | SAT | Kaynak |
|---|---|---|---|---|---|
| `trend` | Trend (200 gün + 3 ay) | Düzeltilmiş kapanış 200 günlük basit ortalamaya ve 63 işlem günlük getiriye göre (ADR-036'daki sitenin kendi "tarama sinyali") | fiyat > ortalama ve 3 ay getirisi > 0 | fiyat < ortalama ve 3 ay getirisi < 0 | Faber 2007 ailesi |
| `tsmom` | Zaman serisi momentumu (12 ay) | 252 işlem günü getirisi, aynı dönemin risksiz getirisiyle (BIST: TL faiz eğrisi, TLREF ve öncesinde TCMB vekili; ABD: 0, T-bill verisi yok) | getiri > risksiz | getiri < risksiz | Moskowitz-Ooi-Pedersen 2012; eleştiri Huang-Li-Wang-Zhou 2020 |
| `momentum` | Momentum 12-1, oynaklığa göre | (t-21 / t-252 getirisi) / 252 günlük yıllık oynaklık; evrende yüzdelik | en üst %20 | en alt %20 | Jegadeesh-Titman 1993; Barroso-Santa-Clara 2015; Baltussen ve ark. |
| `dusuk_oynaklik` | Düşük oynaklık | 252 günlük günlük log getirinin standart sapması (en az 200 gözlem); evrende yüzdelik | en düşük %20 | en yüksek %20 | Ang ve ark. 2006; Blitz-van Vliet 2007; Frazzini-Pedersen 2014 |
| `karlilik` | Kârlılık (brüt kâr / varlıklar) | Yayımlanmış son raporun yıllıklandırılmış brüt kârı / toplam varlıklar; rapor t kapanışından önce yayımlanmış ve 460 günden yeni olmalı; bankalar hariç; evrende yüzdelik | en üst %20 | en alt %20 | Novy-Marx 2013 |
| `bilanco_kaymasi` | Bilanço sonrası kayma | Bilanço açıklamasının fiyat tepkisi: açıklamadan önceki son kapanıştan açıklamanın tepki gününün ertesine kadar hisse − ölçüt log getirisi, önceki 60 işlem gününün günlük fazla getiri oynaklığı × √gün ile bölünür (z). Sinyal tepki gününün ertesinden itibaren 60 işlem günü geçerli | z ≥ 1 | z ≤ −1 | Ball-Brown 1968; Bernard-Thomas 1989; Chan-Jegadeesh-Lakonishok 1996; Brandt ve ark. (SSRN); BIST: Ahlatcıoğlu-Okay 2021 |
| `rsi` | RSI(14) 30/70 (karşılaştırma) | Wilder ortalamasıyla (α = 1/14) 14 günlük RSI, günlük log getirilerden | RSI < 30 | RSI > 70 | Wilder 1978; kanıtı zayıf, karşılaştırma için |
| `haber_llm` | Haber puanı (Claude) | KAP özel durum açıklaması / SEC 8-K başlık ve özetinin Claude ile −1..+1 puanı; haberin işlem görebildiği ilk günün kapanışından itibaren 5 işlem günü | puan ≥ 0,5 | puan ≤ −0,5 | Lopez-Lira & Tang; geçmişte test edilmez (model geleceği bilir), yalnızca ileriye dönük kayıt |

Diğer durumlarda BEKLE. Kuralın gerektirdiği geçmiş yoksa sinyal üretilmez ("veri yetersiz"). `karlilik` ABD'de SEC verisinin yayım tarihi siteye gelene kadar kapalıdır; BIST'te ve iki pazarda temel veriye bağlı sonuçlar, diğer PR'daki bölünme ve SEC/KAP düzeltmeleri birleştikten sonra çalıştırılır (`STRATEGY_FUNDAMENTALS`).

**Test yöntemi (ileriye kayan test):**
- **Pazarlar ve fiyat:** BIST `bist_prices.adj_close` (bedelsiz, bölünme ve temettüye göre düzeltilmiş; borsadan çıkanlar dahil). ABD `us_prices.adj_close` (bölünme, ADR-026 sürümüyle temettü); ABD evreni bugünkü listelerden kurulduğu için borsadan çıkanlar yok: hayatta kalma yanlılığı sayfada yazar.
- **Tarih ızgarası:** her pazarda 2005-01-01'den sonraki ilk işlem gününden başlayarak her 15 işlem gününde bir değerlendirme günü (`STRATEGY_STEP_DAYS`; günlük 1, haftalık 5, aylık 21 de seçilebilir). Izgara sabit bir başlangıca bağlıdır; yeni veri geldikçe geçmiş günler kaymaz. Göstergeler 2003'ten itibaren ısınır.
- **Evren (t günü, geleceği görmeden):** t günü işlem görmüş hisseler arasında BIST'te son 63 işlem gününün ortalama işlem hacmine göre ilk 100, ABD'de son 20 işlem gününün ortalama işlem hacmine göre ilk 500 (kapanış ≥ 1 USD). Kesitsel yüzdelikler bu evrende hesaplanır; evren dışındaki bir hissenin bugünkü sinyali aynı eşiklerle verilir.
- **Uygulama:** sinyal t kapanışında oluşur, işlem bir sonraki işlem gününün kapanışında yapılır (bir gün gecikme). Getiri girişten 5, 15 ve 21 işlem günü sonrasına ölçülür. Giriş günü işlem görmeyen hissede sinyal uygulanamaz sayılır. Çıkış günü işlem görmüyorsa ilk yeniden işlem gününün fiyatı (bir yıl içinde) alınır; hiç dönmeyen hisse son fiyatında kalır.
- **Ölçüt:** BIST `bist_ew` (en likit 100 hissenin eşit ağırlıklı sepeti; resmî BIST 100 lisanslı), ABD `us_ew`. Fazla getiri = (1 + hisse) / (1 + ölçüt) − 1. "Aynı hisseyi tutmak" karşılaştırması hisse sayfasındadır: sinyali izleyen (AL'da hisse, SAT'ta ölçüt, BEKLE'de önceki konum) ile hisseyi ve ölçütü tutmak.
- **Maliyet:** tek yön komisyon + yarım spread BIST %0,20, ABD %0,10. Bir hissenin sinyali önceki değerlendirme gününe göre değiştiyse (ya da hisse evrene yeni girdiyse) o sinyale giriş ve çıkış için 2 × maliyet yazılır; aynı yöndeki sinyal sürüyorsa işlem yapılmamış sayılır.
- **İleriye bakma koruması:** bütün göstergeler yalnızca geriye bakan pencerelerle; bilanço ve haber yalnızca yayım zamanından sonra. BIST'te 18:00'den, ABD'de 16:00'dan (New York) sonra gelen haber ertesi işlem gününe işler; bilanço tepkisi en erken tepki gününün ertesi kapanışında sinyale dönüşür, işlem ondan bir gün sonra. Testte gelecekteki fiyatlar değiştirildiğinde geçmiş sinyallerin değişmediği doğrulanır.
- **Dönemler:** değerlendirme günü 2024-01-01 ve sonrası **test dönemi**dir; seçim ve yayın kararı yalnızca öncesine (seçim dönemi) bakar. Seçim dönemindeki bir sinyalin getiri penceresi 2024'e taşıyorsa o sinyal seçim ölçülerinden atılır (arındırma). Kartta ayrıca son 5 yılın karnesi gösterilir.
- **Ölçüler:** sinyal sayısı; isabet oranı (maliyet sonrası fazla getirisi AL'da artı, SAT'ta eksi olan sinyallerin payı); ortalama net fazla getiri; günlük seri (her değerlendirme gününde o günün AL ve SAT sinyallerinin ortalama net getirisi; SAT'ta işaret ters) üzerinden yıllık Sharpe, en büyük düşüş, Newey-West t istatistiği (gecikme ⌈h / adım⌉) ve p değeri; işlem sıklığı (hisse başına yılda sinyal değişimi); Deflated Sharpe (birincil ufuk 15 gün, N = test edilen bütün strateji × pazar × ufuk yapılandırmaları, Sharpe varyansı stratejiler arasından); pazar başına PBO (CSCV, 16 parça, seçim dönemi). AL sepeti (her değerlendirme gününde AL'lar eşit ağırlıkla 15 gün; AL yoksa ölçüt) nominal TL, TÜFE ile reel TL ve USD bazında.
- **Yayın kuralı ("işe yarıyor mu?"), yalnızca seçim dönemiyle karar, test dönemiyle doğrulama, birincil ufuk 15 gün:**
  - *Kanıt var:* ortalama net fazla getiri > 0, Newey-West t ≥ 2, Deflated Sharpe ≥ 0,95 ve test döneminde ortalama net fazla getiri > 0.
  - *Zayıf:* ortalama > 0 ve t ≥ 1, ama yukarıdakilerden biri eksik.
  - *İşe yaramadı:* ortalama ≤ 0 ya da t < 1.
  - *Yetersiz veri:* seçim döneminde 36'dan az değerlendirme günü ya da 200'den az sinyal.
  Bütün stratejilerin sinyali gösterilir; durum etiketi her sinyalin yanında durur.

**Mimari:** Hesaplar web isteğinde yapılmaz. Sitenin yerel kopyası üzerinde ayrı bir süreç (`python -m app.strategies calistir`) DuckDB ile çalışır (kendi bellek sınırı `STRATEGY_DUCKDB_MEMORY`, tek iş parçacığı; ABD hisse grupları parça parça), sonuçları `strat_*.parquet` olarak atomik yazar. Senkron bitince alt süreç olarak başlar, Coolify görevi de günde bir kez çalıştırır. Sayfalar yalnızca bu küçük tabloları okur. Databricks pipeline'ı yerine bu yol seçildi: değişmez sinyal kaydı (pipeline'ın materialized view'ları her güncellemede yeniden hesaplanır), Claude anahtarı ve bütçe defteri sitede, Free Edition kotası korunuyor ve diğer PR'ın pipeline değişiklikleriyle çakışmıyor. `/strateji` sayfasındaki Claude isabeti de aynı süreçte önceden hesaplanır.

**İleriye dönük kayıt:** her yeni veri gününde bütün stratejilerin evrendeki (ve portföydeki) hisseler için sinyali `strategy_paper/{pazar}/{gün}.parquet` dosyasına kayıt zamanıyla bir kez yazılır, sonradan değiştirilmez. Kayıt, işlemin yapılacağı günün kapanışından (BIST 18:00, ABD 16:00 New York) önce yazılmamışsa canlı karneye girmez. Ufuk (5/15/21 işlem günü) dolunca aynı yöntemle puanlanır. Canlı karne sitede geçmiş testten ayrı gösterilir; gerçek dış-örneklem testi budur.

**Sınırlar (sayfada yazar):** kapanış fiyatından işlem, tavan/taban ve likidite etkisi yok, vergi ve stopaj yok, ABD'de hayatta kalma yanlılığı, BIST ölçütü resmî endeks değil. Sinyaller mekanik kural çıktısıdır: tarama sinyalidir, yatırım tavsiyesi değildir; geçmiş performans geleceği göstermez.

**Değişiklik 1 (2026-12-21 gece, #6 birleştikten sonra; gerçek veride sonuç görülmeden):**

- ADR numarası 041'den 042'ye kaydı (#6 ADR-041'i kullandı). İçerik ve parametreler aynı.
- `STRATEGY_FUNDAMENTALS` varsayılanı açık: #6'daki bölünme ve SEC/KAP temel veri düzeltmeleri birleşti. `karlilik` yalnızca BIST'te çalışır: ABD'de yayım tarihine göre brüt kâr yok (`sec_annual` her kalemin son `filed` değerini tutar, bu da geleceği görür). ABD'de kart "Veri yok" yazar.
- Motor, ABD fiyat geçmişi olmayan portföy hisseleri için #6'nın yedek günlük geçmişini (`pf_prices`) sitenin kullandığı yolla ekler; yalnızca `us_prices`'ta olmayan hisseler, `us_prices`'ın son gününe kadar.
- `haber_llm` puanlayıcısı bu sürümde yazılmadı: strateji ön kayıtlıdır ama kapalıdır, Claude'a istek gitmez, hisse kartında gösterilmez. Açılırsa Batch API ve ADR-040 günlük tavanı içinde çalışacak, ayrı bir değişiklik olarak buraya yazılacak.
- Hiçbir parametre değişmedi; deneme sayısı N aynı.

**Değişiklik 2 (2026-12-21 akşam; seçim dönemi sonuçlarından sonra, gerekçe aşağıda):**

İlk gerçek veri sonuçları (Değişiklik 1'den sonra, `docs/STRATEJI_SONUCLAR.md`) görüldükten sonra yapıldı. Stratejilerin kuralları, eşikleri, ufukları, evren ve maliyetler **değişmedi**; yalnızca ön kayıtta yazılı ama verisi olmadığı için kapalı kalan yapılandırmalar açıldı ve ileriye dönük kaydın bir kusuru düzeltildi. Açılan her strateji × pazar yeni bir denemedir: Deflated Sharpe'taki N kendiliğinden artar (`report.py` test edilen bütün yapılandırmaları sayar).

- **İleriye dönük kayıtta geç kalma kontrolü düzeltildi.** Kaydın son tarihi işlem gününün (sinyal gününden sonraki ilk işlem günü) kapanışıdır. İşlem günü henüz fiyat verisinde yoksa son tarih boş kalıyor, kayıt geç yazılmış olsa da "bekliyor" sayılıyordu: 21.12 14:43 UTC'de 17.12 verisiyle yazılan kayıtlar (işlem günü 18.12) `late: 0` göründü. Artık son tarih veride yoksa takvimden tahmin edilir (ABD: NYSE tatilleri kodda; BIST: hafta içi ve sabit tarihli resmî tatiller, dini bayramlar yok, bu yüzden tahmin son tarihi en fazla erken koyar ve kayıt haksız yere karneye girmez). Gerçek gün veriye gelince yeniden hesaplanır. 17.12 kayıtları her iki pazarda geç sayılır ve canlı karneye girmez; "bekliyor" artık "işlem günü henüz veride yok" demektir. Karnenin hesap yöntemi aynı.
- **ABD bilanço sonrası kayma açıldı.** Açıklama zamanı SEC 8-K (ve 8-K/A) madde 2.02 (Results of Operations and Financial Condition) başvurusunun EDGAR kabul zamanıdır (`acceptanceDateTime`, UTC; örnek: 30.10.2025 20:30 UTC = 16:30 New York). New York 16:00'dan sonra kabul edilen başvuru ertesi işlem gününe işler; tepki, z ve 60 günlük geçerlilik ön kayıttaki gibi. Kod #7'de vardı; `sec_filings` 21.12'de ilk kez senkronlandı. Eksik olan geçmişti: SEC `submissions` yanıtının `recent` kısmı son 1.000 başvuruyu tutar, çok başvuru veren şirkette bu birkaç yıldır. `sec.filings` artık eski başvuru sayfalarını (`filings.files`, bir kez; içerikleri değişmez) da okur ve 2004-08'den (madde 2.02'nin başlangıcı) beri saklar. Kapsam SEC verisi çekilen şirketlerdir (S&P 500, Nasdaq-100 ve izleme listesi, ~515); evrendeki diğer likit hisselerin bilanço olayı yoktur, bu hisselerde sinyal "veri yetersiz" kalır. Massive/Tiingo kazanç takvimi kullanılmadı: ücretsiz planlarda geçmiş açıklama zamanı yok ya da doğrulanamadı.
- **ABD kârlılık açıldı (point-in-time).** Site `silver.sec_facts`'ten `sec_pit` tablosunu alır: her yıllık akış kalemi (340-390 günlük dönem: brüt kâr, satışlar, satışların maliyeti) ve dönem sonu toplam varlıklar, **verildiği başvurunun `filed` günüyle**; aynı dönemin sonradan düzeltilmiş değeri ayrı satırdır. t günündeki değer: t'den önce verilmiş başvurulardan en yeni mali yılın brüt kârı (yoksa satış − satışların maliyeti) / aynı yıl sonundaki toplam varlıklar (o güne kadar verilmiş en son değer). `filed` yalnızca gündür: değer o gün 23:00'te (New York) yayımlanmış sayılır, ilk kullanım ertesi işlem günü. Daha yeni yılı bilinen şirketin geç gelen eski yıl düzeltmesi sinyali geriye çekmez. Ön kayıttaki 460 gün eskime sınırı, %20'lik dilimler ve evren aynı. Brüt kârı ya da satışların maliyetini raporlamayan şirketler (bankalar, sigortacılar, bazı hizmet şirketleri) dışarıda kalır; BIST'teki banka hariç tutmasıyla aynı sonuç. Kapsam yine SEC verisi çekilen ~515 şirket. `sec_annual` (her kalemin son değeri) yalnızca hisse sayfasında kalır, stratejide kullanılmaz.
- **ABD hayatta kalma yanlılığı giderilemedi, sınır açıkça yazıldı.** Massive ücretsiz planı yalnızca son 2 yılın fiyatını, Tiingo ayda 500 farklı sembolü verir; 2005'ten bu yana borsadan çıkan hisselerin fiyat geçmişi ve tarihsel endeks üyeliği lisanslı veri (CRSP vb.) gerektirir. Borsadan çıkan hisseleri yalnızca son iki yıl için eklemek, örneklemin bir kısmını düzeltip kalanını bırakacağından yapılmadı. `/sinyaller` sayfasının sınırlar bölümünde ABD için ne anlama geldiği (hem hisse hem ölçüt yukarı kayar, kuralın ölçüte göre farkının yönü bilinemez) yazılıdır; ABD sonuçları kanıt sayılmaz, asıl ölçü ileriye dönük kayıttır.
- **Massive sayfalaması (veri, strateji değil):** 21.12'de iki yıllık bölünme geri doldurması saatlerce aynı uca istek attı (dakikada 5 istek sınırında). Sayfalama artık tekrar eden `next_url`'de, istenen tarih aralığında satır kalmayınca ve 120 sayfada durur.
- **`haber_llm` puanlayıcısı yazıldı** (`web/app/news_llm.py`, Coolify görevi `haber-puani`, `ops/web_tasks.yml`). Kural ön kayıttaki gibi: puan ≥ 0,5 AL, ≤ −0,5 SAT, haberin işlem görebildiği ilk günden (BIST 18:00, New York 16:00 sonrası ertesi işlem günü) 5 işlem günü geçerli; yalnızca ileriye dönük kayıt, geçmiş test yok.
  - **Girdi:** KAP özel durum açıklamaları (`disclosure_class = 'ODA'`) ve SEC 8-K / 8-K/A (form, madde kodları, açıklama; başvuru metni okunmaz, bu yüzden yönü belli olmayan 8-K'ler 0'a yakın puanlanır ve çoğu BEKLE olur).
  - **Model:** Claude Haiku 5.5 (`claude-haiku-5-5`, effort `low`), Batch API, JSON şemasıyla `score` ve `reason`; ret, kesik ya da şema dışı yanıt puan sayılmaz. Sistem istemi sabit ve önbellekli (~1.300 token); istem "yalnızca bu metni kullan, sonrasını bilmiyormuş gibi davran" der.
  - **Yalnızca ileriye:** puanlayıcının ilk açıldığı an (`news_state.json`) ve son `NEWS_LLM_MAX_AGE_HOURS` (48) saatten eski haber puanlanmaz; geri doldurma yok. Bir haber bir kez puanlanır (`news_scores.jsonl`, 0600). KAP ve SEC verisi siteye günde bir gelir (gece yarısı sonrası haberler 20-30 saat gecikebilir); geç gelen puan ancak bir sonraki günlük kayda girer ve kaydın geç kalma kontrolü ona da uygulanır.
  - **Bütçe:** ADR-040 günlük tavanının (`AI_DAILY_BUDGET_USD`) içinde, aynı defterde (`ai_jobs.json`, `kind: haber`); ayrıca haber için günlük alt sınır `NEWS_LLM_DAILY_USD` (0,25). Gönderimden önce en kötü durum ayrılır.
  - **Kapsam:** varsayılan açık ve yalnızca portföy + izleme listesi (`NEWS_LLM_SCOPE=portfoy`; önce portföy, sonra izleme listesi, `WATCHLIST_US` dahil); `NEWS_LLM_ENABLED=0` kapatır, `AI_DAILY_BUDGET_USD` 0 ya da boşken yine istek gitmez. `likit`: bütçe kalırsa ayrıca strateji evrenindeki likit hisseler. Pazarlar `NEWS_LLM_MARKETS` (boşsa `AI_MARKETS`); BIST/KAP kapalıdır ve ortam değişkeniyle açılamaz (ADR-040 Değişiklik 3).
  - **Tahmini maliyet** (Haiku 5.5, Batch yarı fiyat; haber başına ~1.550 giriş, ~150 çıktı token'ı ≈ 0,000115 USD, en kötü durum ~0,00037 USD): portföy + izleme (~10 hisse, günde ~10 haber) günde ~0,001 USD, ayda ~0,02-0,04 USD; likit evren (~100 BIST + ~500 ABD, günde ~250 haber) günde ~0,03 USD, ayda ~0,9 USD.

**Değişiklik 3 (2026-12-21 gece; ilk sonuçlar ve ABD'nin yeni açılan stratejilerinin canlı derlemesi görüldükten sonra):**

Kurallar, eşikler, ufuklar, evren ve maliyetler **değişmedi**; yalnızca BIST bilanço sonrası kaymanın eksik girdisi tamamlandı. Bu stratejinin BIST'te seçim dönemi sonucu yoktu ("Yetersiz veri"), yani değişiklik görülen bir sonucu iyileştirmek için yapılmadı.

- **BIST açıklama zamanı** artık KAP rapor takviminden (`kap_report_dates`, ADR-043) okunur; önceden yalnızca içeriği indirilmiş raporlar vardı (21.12'de evrende 11 sinyal). Strateji raporun içeriğini hiç kullanmadığı için takvim yeterlidir.
- **Bir açıklama = hisse ve dönem başına ilk yayım.** Aynı dönemin sonraki bildirimleri (düzeltme, 2009-2016'da tabloların ayrı ayrı gelen dosyaları) yeni açıklama sayılmaz. Önceden içeriği indirilen her bildirim ayrı olaydı. En erken zaman sonradan gelen bildirimle değişmediği için geçmiş sinyal de değişmez; ileriye bakma testleri takvimi de bozarak bunu sınar.
- Deneme sayısı N: BIST bilanço sonrası kayma zaten sayılıyordu; seçim döneminde sonuç üretmesi N'yi değiştirmez, ama Sharpe varyansı ve PBO yeniden hesaplanır, bu yüzden diğer stratejilerin Deflated Sharpe değeri biraz oynayabilir.
- `VERSION = 3`; meta'ya strateji × pazar kapsamı (`coverage`) ve sinyal ya da karar yoksa nedeni yazılır.

**Değişiklik 4 (2026-12-24; veri düzeltmesi, etkisi sonuçlarda görülmeden):** BIST `adj_close` artık Aralık 2015'ten sonraki temettüleri ve %25'ten küçük bedelsizleri de içerir (ADR-045); ön kayıttaki "temettüye göre düzeltilmiş" tanımı bu tarihe kadar gerçekte sağlanmıyordu. Kurallar, eşikler, ufuklar, evren, maliyetler ve deneme sayısı N aynıdır. Pipeline'ın ilk çalışmasından sonra BIST karnesi yeniden hesaplanır ve değişebilir.

**Değişiklik 5 (2026-12-24; veri düzeltmesi, etkisi sonuçlarda görülmeden):** ABD bilanço satırları artık genel kurul belgelerindeki (DEF 14A) ölçeksiz değerleri ve veriliş gününden sonraki dönem sonlarını içermez (ADR-047). Kurallar, eşikler, ufuklar, evren, maliyetler ve deneme sayısı N aynıdır. Yeni eklenen ~5.000 şirket ABD testine **girmez**: `sec_pit` yalnızca brüt kâr ya da satışların maliyetini veren şirketleri taşır, bu kalemler yeni dosyalarda bilerek yoktur.

## ADR-043: Sinyal üretmeyen stratejilerin kök nedenleri, KAP rapor takvimi (2026-12-21)

**Durum:** kabul edildi. Kullanıcı isteği: sinyal üretmeyen ve çalışmayan her şeyi bulup düzeltmek. Canlı derleme (18:09 UTC) ve çalıştırıcı günlükleri incelendi.

| Belirti | Kök neden | Düzeltme |
|---|---|---|
| BIST bilanço sonrası kayma: evrende 11 sinyal, seçim döneminde sonuç yok | Açıklama zamanı yalnızca içeriği indirilmiş raporlardan geliyordu; içerik gecede 2000 raporla yaklaşık 10 gecede doluyor | Yeni veri seti `kap.report_dates`: bildirim aramasının listesi, rapor sayfası indirilmeden |
| ABD bölünme ve temettü geçmişi her listede tam 1000 satır | `next_url`, `params={}` ile isteniyordu; httpx boş sözlükte URL'nin sorgusunu siler, imleç kaybolur ve ikinci sayfa süzgeçsiz listenin başı olur. #8'deki korumalar döngüyü durdurdu ama nedeni düzeltmedi | `params=None`; geçmiş `--force` ile yeniden indirilir |
| ABD kârlılık yayından sonra saatlerce sinyalsiz | Yeni site tablosu (`sec_pit`) senkron kaydında olmadığı için eksik sayılmıyor, 6 saatlik tam senkronu bekliyordu; kısmi senkron da stratejileri yeniden derlemiyordu | Kayıtta olmayan tablo ilk turda istenir; kısmi senkronla tablo gelince derleyici başlar |
| Gece işi, o sırada `main`'e push gelirse kayboluyor | Tetiklenme kuyruğa girerken kaydediliyor; yeniden dağıtım işi keserse iş bitmiş sayılıyordu | "running" ya da "queued" kalan zamanlanmış iş açılışta yeniden kuyruğa girer (aynı tetiklenme için en çok 3 kez) |
| `kap.disclosures` 2024-01, 02 ve 03 eksik | KAP bağlantıyı kopardı; istek dosyası bittiği için eksik aylar bir daha istenmiyordu | Haftalık `kap-bosluk` işi yalnızca eksik ayları ister |
| Kartta yalnızca "veri yetersiz" yazıyordu | Kapsam hiçbir yerde ölçülmüyordu | `strategies/diagnose.py`: kart, `/sinyaller` ve görev çıktısı nedeni yazar |

**KAP rapor takvimi:**

- Kaynak, ADR-028'de kullanılan aynı arama ucu; sınıf `FR`, konu süzgeci boş (2010, 2012 ve 2014'te konu kimliğiyle arama sonuç vermiyor), konusu "Finansal Rapor" ile başlayan şirket bildirimleri alınır. Faaliyet raporu, sorumluluk beyanı ve fon bildirimleri dışarıda kalır.
- 2009-11, 2012-05, 2013-05, 2014-03, 2016-03, 2020-05 ve 2021-03 örneklerinde yıl, dönem ve yayım saati dolu. KAP aramayı 2000 kayıtta kesiyor; `_search` 1000'de pencereyi böler, tek gün 2000'e ulaşırsa uyarı yazar.
- **Hacim:** ay başına birkaç arama, istekler arası 3 sn; 2009-06'dan bugüne birkaç yüz istek, bir kez. Günlük çekimde son 14 güne değen ayın listesi. Rapor sayfası indirme sınırı (gecede 2000) değişmedi.
- Doğrulama: 2026-10, 11 ve 12 gerçek KAP'tan 5 aramayla indirildi; 886 bildirim, 802 ayrı kod (borsada işlem görmeyen ihraççılar ve portföy şirketleri dahil).

**AL sepeti eğrisi (hesap hatası):** kuralın hiç satır üretmediği pencereler (bilanço açıklaması olmayan günler) zincirden düşüyor, para o sürede sıfır getiriyle duruyormuş gibi görünüyordu. Sepet bu pencerelerde de ölçütte bekler (`report._fill_silent`). Karne, t, Deflated Sharpe ve durumlar bu eğriyi kullanmaz; değişmediler.

**Bilerek yapılmayanlar:**

- **BIST kârlılık** raporun içeriğini ister; KAP'ın yük beklentisi (ADR-028) nedeniyle gece sınırı yükseltilmedi. Evrende 20 hissenin güncel içeriği olunca sinyal üretir, karnesi geçmiş doldukça oluşur.
- **haber_llm BIST'te kapalı:** kullanıcının ADR-040 Değişiklik 2 kararı.
- **ABD hayatta kalma yanlılığı** sürüyor: test bugünkü endeks üyelerini kapsar.

## ADR-044: Finans terimi bilmeyen biri için sade görünüm (2026-12-24)

**Durum:** kabul edildi. Kullanıcı isteği: "terimleri bilmiyorum, hiç bilmeyenin anlayacağı gibi yap".

- **Önce soru ve cevap, sonra sayı.** Hisse sayfası bir karneyle açılır (`web/app/plain.py`): "Ucuz mu, pahalı mı?", "Kâr ediyor mu?", "Borcu çok mu?" gibi sorular, bir hüküm ("Ucuz tarafta") ve bir cümle. Eski sayı tabloları silinmedi, "Bütün sayılar" altında ve kapanabilir bölümlerde durur. Listeler de "Sade" açılır.
- **Karne yeni bir skor değildir.** Hükümler sitede zaten olan yüzdelik sıra ve ölçülerin üçte birlik dilimlerinden çıkar; karşılığı olmayan soru gösterilmez. Çıktı "tarama sinyali" olarak kalır, al-sat önerisi değildir.
- **Bilançosu olmayan hisse kıyaslanmış gibi gösterilmez.** Pipeline skorda eksik veriyi nötr (0,4) sayar; karne bu dolgudan "ne ucuz ne pahalı" demez, eksikliği cevaplardan önce yazar, ham notları boş gösterir. Değer hükmü için üç girdiden (kâr, özkaynak, serbest nakit getirisi) en az ikisi gerekir.
- **Dönem doğru söylenir.** KAP raporu yılbaşından bu yanadır: BIST'te satış "geçen yılın aynı dönemine göre", kâr "son raporundaki hızıyla yılda" diye anlatılır. "Son 12 ay" yalnızca ABD'de (SEC, son dört çeyrek) yazar.
- **Terim açıklaması tek kaynaktan.** Her terim `web/app/glossary.py` sözlüğündedir; altı noktalı sözcüğe ya da "?" işaretine dokununca (bilgisayarda üstüne gelince) açıklama kutusu açılır. Tarayıcının `title` özelliği kullanılmaz: telefonda hiç görünmez. Şablonda sözlükte olmayan bir terim varsa test kırılır.
- **Dil:** "sen" dili; üç baz her yerde "TL", "Enflasyon sonrası", "Dolar". Başlıklar mümkünse soru biçiminde.
- **Tek ölçekli grafik:** iki ayrı dikey eksen kaldırıldı; farklı hızdaki iki artışı aynı gösteriyordu (otomobil grafiği).
- **Sektör, temettü düzeni ve katılım uygunluğu** (`web/app/sectors.py`) zaten inen `bist.index_members` verisinden okunur: "BIST Banka" endeksindeki hisse bankadır. Yeni kaynak yok. 24.12'de 575 hissenin 538'i alt sektöre, 37'si geniş gruba eşlendi. Skorlara katılmaz.
- **Bildirimler yinelenmez:** portföy uyarılarının metni sadeleşti ama `rule` anahtarları aynı kaldı; anahtar değişseydi eski uyarılar telefona yeniden giderdi.

## ADR-045: BIST'te temettü günleri bültenin işaretinden düzeltilir (2026-12-24)

**Bağlam:** ADR-008, bültendeki "önceki kapanış"ın temettü gününde düzeltilmiş geldiğini varsayıyordu. Karneye temettü eklenirken gerçek bültenlerle denetlendi:

| Dönem | Bülten | Sonuç |
|---|---|---|
| 1998 - Kasım 2015 | Düzeltme yok, işaret de yok (2006-2015'in yedi mayıs döneminden örnek günlerde değişen oran 0) | Temettüler ve küçük bedelsizler bulunamaz |
| Aralık 2015 - Ağustos 2016 | Düzeltilmiş baz fiyat (son görülen 24.08.2016) | Doğruydu |
| Kasım 2016'dan beri | `OZSERMAYE HALI` sütunu günü işaretler, fiyat düzeltilmez (2025-2026'dan 60 günde 98 temettü, düzeltilen 0) | Temettüler hiçbir getiriye girmiyordu |

Yani "ya alsaydım", piyasa sepeti, strateji testleri ve portföydeki geçmiş, temettü ödeyen BIST hisselerinde getiriyi eksik gösteriyordu. %25'ten küçük bedelsiz ve bedelli günleri de sahte düşüş olarak kalıyordu.

**Karar:** `silver.bist_equity_daily`, işaretli günde (01 bedelli, 03 bedelsiz, 06 temettü) bülten düzeltme vermediyse oranı açılıştan tahmin eder: (açılış / önceki kapanış) ÷ (o gün işaretsiz payların aynı oranının ortancası), en çok 1. Kod `corporate_action` sütununda saklanır. 04 (örneklere göre sermaye azaltımı) fiyatı düşürmediği için dışarıdadır. İşaretsiz günlere dokunulmaz.

**Doğruluk:** gerçek oranın bilindiği 137 temettüde (Mart-Ağustos 2016) gerçek ortalama %4,78, tahmin %3,97; ortalama mutlak hata %1,36, işlem hacmi yüksek yarıda %0,71. Tahmin temettünün yaklaşık %83'ünü yakalar: getiriler hâlâ biraz düşük tarafta kalır, şişmez. Pipeline fonksiyonu indirilen gerçek bültenlerde de çalıştırıldı.

**Site:** günler `bist_actions` tablosuyla gelir (`web/app/payouts.py`). Gün ve ödeme sayısı kesindir; tutar yalnızca 12 aylık toplam %3'ü geçiyorsa ve "yaklaşık" diye yazılır. Getiri notu veriye bağlıdır: tablo gelene kadar "temettüler dahil değil" der.

**Sınırlar ve seçenekler:** kesin tutar için kaynak gerekir. (1) KAP kâr payı bildirimleri: KAP gecede ~100 sayfadan sonra bağlantıyı kesiyor, bu sıraya bilanço geçmişinin yerine girer. (2) EODHD (ücretli; bağlayıcısı hazır). İkisi de repo sahibinin kararıdır.

## ADR-046: Yaklaşan önemli günler (2026-12-24)

**Karar:** ana sayfada sıradaki dört gün (TCMB ve Fed faiz kararı, Türkiye ve ABD enflasyonu) ve portföydeki hisselerden iki ay içinde beklenen bilançolar; hisse sayfasında sıradaki bilançonun tahmini günü (`web/app/agenda.py`).

- **Faiz kararları ve ABD enflasyonu** kurumların yayımladığı takvimlerden elle yazıldı (TCMB 2027 Para Politikası metni Ek 2, Fed ve BLS takvim sayfaları). Yeni connector yok, site bu sayfaları çekmez. Fed'in 26-27 Ekim 2027 toplantısında faiz kararı olmadığı için o gün listede yoktur.
- **TÜİK enflasyonu:** ayın 3'ü, hafta sonuna gelirse pazartesi. TÜİK'in 2027 takvimi henüz yayımlanmadığı için gün "beklenen" diye yazılır.
- **Bilanço günü tahmindir:** şirket geçen yıl aynı dönemi ne gün açıkladıysa 52 hafta sonrası. Kaynak zaten inen `kap.report_dates` ve SEC 8-K madde 2.02. Geçen yılın karşılığı yoksa ya da tahmini gün iki haftadan fazla geçtiyse hiçbir şey yazılmaz. Stratejilere girmez.
- **Bakım:** takvimler her yıl aralık sonunda uzatılır (TCMB 2028 metnini 20 Aralık 2027'de yayımlayacak). Uzatılmazsa satırlar kendiliğinden kalkar, yanlış gün gösterilmez.

## ADR-047: Bütün ABD hisseleri bilançosuyla (2026-12-24)

**Durum:** kabul edildi. Kullanıcı isteği: "tüm ABD hisse isimleri olsun, inceleyelim; bilanço için önerdiğin gibi ilerle".

**Bağlam:** taramada ~5.600 ABD hissesinin fiyatı vardı ama yalnızca ~517 endeks üyesinin bilançosu iniyordu; ötekilerde karne "bilanço verisi yok" diyordu ve listede yalnızca ilk 1.000 hisse görünüyordu.

**İndirme (`sec.companyfacts`):**

- Hangi şirketler: Nasdaq sembol dizinindeki adi hisseler ve ADS'ler (pipeline ile aynı süzgeç, eşitliği test sınar). Endeks üyeleri eskisi gibi bütün kalemlerle iner.
- **Kimin yeni raporu var:** 5.000 şirketi tek tek sormak yerine SEC'in `frames` ucu (bir kalemin bir dönemde bütün şirketlerdeki değeri ve rapor numarası) son altı çeyrek için iki kalemle okunur: haftada 12 istek. Yalnızca raporu değişen şirket indirilir.
- SEC'in toplu dosyası (`companyfacts.zip`) kullanılmadı: bütün şirketlerin bütün kalemlerini taşır ve her seferinde baştan iner; `frames` yolunda haftada yalnızca yeni rapor verenler gelir.
- Dosyalar özettir (`LISTED_CONCEPTS`, yıllıklar tam, ara dönemler son 2,5 yıl): hisse sayfasının ve taramanın kullandığı kalemler. İlk yük bir kerelik ~5.000 şirket, ~1-1,5 saat; yarıda kesilirse kaldığı yerden sürer.

**Gerçek örneklerle bulunan ve düzeltilen hesap hataları:**

| Sorun | Örnek | Düzeltme |
|---|---|---|
| Genel kurul belgesindeki (DEF 14A) ölçeksiz kâr "en yeni değer" sayılıyordu | Medtronic son 12 ay kârı 1,86 yerine 6,66 milyar $ | 14A/14C satırları ve dönem sonu veriliş gününden sonra olan satırlar alınmaz |
| Şirketin yıllar önce bıraktığı kalem bugünkü fiyatla kıyaslanıyordu | Berkshire'ın hisse sayısı 2011'den, Coca-Cola Consolidated'ın hisse başı kârı 2019'dan | Şirketin en yeni döneminden 400 günden eski kalem boş kalır; 550 gündür rapor vermeyen şirketin bilançosu kullanılmaz |
| Bankalarda satış yalnızca komisyondu | Sözleşme ve faiz gelirini birlikte veren 55 şirketin 46'sı | Faiz ve yatırım geliri sözleşme gelirinden büyükse satış odur |
| İkinci sınıf hisselerin (GOOG, LEN.B) bilançosu yoktu | | Bilanço SEC sembol listesindeki her sembole dağıtılır |

**Adi hisse gibi okunamayanlar** (hepsi listede kalır, karne nedenini sade cümleyle yazar):

- **Yabancı hisse sertifikası (ADR/ADS):** bir sertifika çoğu zaman bir adi hisseye eşit değildir, oran ücretsiz kaynaklarda toplu yayımlanmıyor. Dizindeki 325 ADS'nin 28'inde ad "bir hisse" der, onlarda ve elle doğrulanan ARM'da F/K hesaplanır; kalan 297'sinde F/K, F/DD ve piyasa değeri boştur, kâr ve büyüme gösterilir. Adında söylemeyenler (HSBC, BP) Massive'in tür listesinden tanınır.
- **Yatırım fonu ve birleşme şirketi (SPAC):** kendi işi yoktur; not ve sıra almaz, ötekilerin yüzdelik sırasını da etkilemez.
- **Dolar dışında raporlayan:** kur çevrimi yapılmaz, tutarlar boş kalır ve para birimi yazılır.

**Sektör:** endeks dışındaki şirketin sektörü SEC iş kolu kodundan (SIC) eşlenir. S&P 600'den rastgele 230 şirketin 198'inde (%86) gerçek sektörle aynı; yani yedide biri yanlış komşularla kıyaslanabilir. ABD sektör ortancaları yalnızca kolay alınıp satılan hisselerden hesaplanır.

**Site:** `/abd` şirket adının ilk harfine göre gezilir (A-Z ve #), arama bütün hisselerde ada göre çalışır ("coca cola", "mc donald"); üstteki arama kutusu iki piyasaya birden bakar (`web/app/search.py`, `/ara`). Az işlem gören hissenin genel notu gösterilmez: o sıra yalnızca kendi benzerleri arasındadır.

**Bilerek yapılmayanlar:**

- **Yapay zekâ bu hisselere yayılmadı:** 5.000 şirketin tek turu ~50 USD tutar. Portföy ve izleme listesiyle sınırlı kalır (ADR-040 Değişiklik 3).
- **`sec.filings`** (bildirim akışı) ~517 şirkette kalır; 5.000 şirkete günlük istek SEC'in yükünü ve çalışma süresini on katına çıkarırdı.
- **Strateji testinin evreni** değişmedi (ADR-042 Değişiklik 5).

## ADR-048: Yapay zekâ duraklatıldı (2026-12-29)

**Durum:** kabul edildi, geçici. Kullanıcı isteği: yapay zekâ şimdilik iptal; repo sahibi söyleyince devam edilir.

**Karar:** Tek ana anahtar, `AI_ENABLED` (varsayılan `0`). Kapalıyken:

- Claude'a hiç istek gitmez: günlük ve haftalık sinyal, portföy özeti, seans içi yeniden bakış (ADR-040) ve haber puanı (ADR-042 `haber_llm`). `ANTHROPIC_API_KEY`, `AI_DAILY_BUDGET_USD` ve `NEWS_LLM_ENABLED` ne olursa olsun geçerlidir; istemci de kurulmaz.
- Sitede yapay zekâ bölümleri, sinyal kartları ve uyarıları görünmez: güncellenmeyen bir AL/SAT güncelmiş gibi okunmasın.
- Kod, Coolify görevleri ve `/data` altındaki kayıtlar silinmez. Kurallara dayalı tarama, strateji sinyalleri, anlık fiyat ve portföy uyarıları aynen çalışır.

**Yeniden açmak:** yalnızca repo sahibi isteyince; Coolify `finans-radar-web`'de `AI_ENABLED=1` ve yeniden dağıtım. Diğer ayarlar (2 USD tavan, yalnızca ABD) ADR-040'taki gibi sürer.

**Sonuçlar:** İleriye dönük isabet kaydında duraklama kadar boşluk kalır. Duraklamadan hemen önce gönderilmiş Batch işi varsa ücreti zaten oluşmuştur; sonucu ancak yeniden açılınca toplanır, Anthropic'in sonuç saklama süresi geçtiyse kaybolur. Duraklama sırasında çıkan haberler sonradan puanlanmaz (48 saat sınırı).
