# İlerleme

## 2026-12-21

### S&P 500'ün tarih aralıklı üyeliği (ADR-040)

- Wikipedia'daki değişiklik tablosu ana sayfadan "Historical components of the S&P 500" sayfasına taşınmış (sayfa geçmişinden bulundu). Yeni veri seti `wikipedia.sp500_changes` bu tabloyu okuyor (gerçek sayfada 418 değişiklik, 1976-2026).
- `silver.sp500_membership`: üyelik aralıkları. Gerçek veriyle yerel PySpark'ta sınandı: 2011'den bu yana her ay sonunda 493-505 üye (gerçek endeks 500-505).
- `us_universe`'e "Date added" sütunu; sembolü değişen üyeler (FB -> META) doğru başlangıç alıyor.
- Sitede `sp500_membership` tablosu ve `python -m app.query sp500_kapsam` (her yıl o günkü üyelerin fiyat kapsamı, hayatta kalma açığının büyüklüğü).
- 237 test, ruff temiz.

**Bekleyen**

- Sonradan çıkarılan hisselerin fiyatları: Tiingo'nun ücretsiz planda borsadan çıkmış sembolleri verip vermediği belgelerde yok; anahtar girilince tek sembolle denenecek (ADR-040). ABD strateji testi bundan sonra.
- Önceki turun bekleyenleri sürüyor: PR'ın 1 Ocak'tan önce birleşmesi (TSB), çalıştırıcı anahtarları, Actions faturalama kilidi, Behance tasarımının ekran görüntüleri.

## 2026-12-20 (beşinci tur)

### TSB arşivi 1 Ocak'tan önce güvenceye (ADR-039)

- 18 Aralık'taki TSB backfill'inin kayıtları incelendi: 139 yayın (2020-04 → 2026-12R1) volume'da; 202406R4 `ValueError` ile düşmüş. Dosyada düzgün satırların ardından marka/tip kodu olmayan 86.802 sahipsiz satır var; ayrıştırıcı bunları atlıyor (gerçek dosyada 68.424 satır).
- Çalıştırıcı `DATABRICKS_TOKEN` olmadan da `tsb-arsiv` işini çalıştırır: TSB Excel'leri kalıcı diske (`/state/tsb`), parquet'ler `/state/raw`'a. Anahtar gelince `ops/ingest_request.txt`'teki tek seferlik backfill eksik yayınları bu arşivden volume'a yükler.
- Yetiştirme iş başına: hiç çalışmamış iş son tetiklenmesini yetiştirir (yerel işin kaydı diğerlerini kaçırtmaz).
- Uçtan uca denendi: Aralık yayını indirildi ve arşive yazıldı, ikinci çalıştırma siteye gitmeden arşivden okudu.
- 234 test, ruff temiz.

**Bekleyen**

- Bu değişikliğin Coolify'da devreye girmesi için `main`'e birleştirilmesi (çalıştırıcı `main`'den yayınlanıyor); 1 Ocak'tan önce.
- Çalıştırıcı anahtarları hâlâ girilmemiş (`DATABRICKS_TOKEN`, `EVDS_API_KEY`, `TIINGO_API_KEY`, `MASSIVE_API_KEY`, `SEC_USER_AGENT`); veri 17 Aralık'ta.
- GitHub Actions faturalama kilidi sürüyor (CI işleri "account is locked due to a billing issue" ile başlamıyor).
- Behance'teki "Investa" tasarımı: sayfa bu ortamdan açılamıyor (site otomatik istemcileri engelliyor). Tasarım, ekran görüntüleri paylaşılınca uyarlanacak.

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
- **Doğrulama:** portföydeki üç hissenin haziran zirvesinden %58–67 düşüşü sunucudaki veride kontrol edildi (bir hissede kasımdaki bölünme düzeltilmiş fiyatta doğru). Sorgu aracına `abd_aylik SYM` eklendi.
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
