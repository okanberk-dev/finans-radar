# Veri kaynakları

Durum: 18 Aralık 2026'da derlendi. Her kaynağı kullanmadan önce güncel dokümanı ve kullanım koşullarını tekrar kontrol et; değişiklikleri bu dosyaya işle.

İşaretler: **R** = resmi / kurumsal kaynak, **U** = resmi olmayan kütüphane (kırılabilir, sürümü sabitle), **M** = manuel import, **?** = kullanım koşulları kontrol edilmeden otomasyon yok.

## Türkiye makro ve piyasa

| Kaynak | Ne | Erişim | Not |
|---|---|---|---|
| TCMB EVDS 3 (R) | Kurlar, TÜFE, ÜFE, faizler, Konut Fiyat Endeksi, Yeni Kiracı Kira Endeksi, birim konut fiyatları, altın | REST API, ücretsiz anahtar `EVDS_API_KEY` (evds3.tcmb.gov.tr > Benim Sayfam). Anahtar HTTP header'da gider. | EVDS 3 Ocak 2026'da devreye girdi; eski evds2 örneklerini körü körüne kullanma. KFE tabanı 2023=100. TCMB ayrıca resmi bir EVDS MCP sunucusu yayınladı (Ekim 2026). |
| TÜİK veri portalı (R) | Konut satış istatistikleri, enflasyon, motorlu kara taşıtları | data.tuik.gov.tr, indirilebilir tablolar | API varlığını doğrula; yoksa M. |
| borsapy (U) | doviz.com kur/altın/tahvil, TEFAS fonları, TCMB verileri | `pip install borsapy` | yfinance benzeri API. |

## BIST

| Kaynak | Ne | Erişim | Not |
|---|---|---|---|
| borsapy (U) | Hisse OHLCV, endeksler, teknik veriler, KAP duyuruları, ortaklık yapısı | Python | Fiyat verisinin bir kısmı TradingView üzerinden geliyor; yoğun kullanımda kibar ol. |
| KAP (R) / pykap (U) | Bildirimler, finansal raporlar, şirket listesi | kap.org.tr; `pip install pykap` | Yayın zamanını mutlaka sakla (point-in-time). |
| yfinance `.IS` (U) | Fiyat yedeği | Python | Resmi değil, rate limit ve kesinti olabilir. |

## ABD

| Kaynak | Ne | Erişim | Not |
|---|---|---|---|
| SEC EDGAR (R) | Şirket bildirimleri, XBRL finansallar (companyfacts), submissions | `data.sec.gov` JSON API, ücretsiz | Açıklayıcı User-Agent zorunlu (`SEC_USER_AGENT`), saniyede en fazla 10 istek. Backfill için gecelik toplu zip dosyaları. |
| FRED (R) | Faizler, CPI, işsizlik, VIX vb. | API, ücretsiz anahtar `FRED_API_KEY` | |
| yfinance (U) | Günlük fiyatlar | Python | Soyut `PriceProvider` arkasında tut; başka ücretsiz sağlayıcıya geçilebilsin. |

## Türkiye konut

| Kaynak | Ne | Erişim | Not |
|---|---|---|---|
| TCMB KFE ve YKKE (R) | Kalite etkisinden arındırılmış fiyat endeksi (Türkiye, 3 büyük il, 26 bölge), yeni kiracı kira endeksi, birim fiyatlar | EVDS | Aylık. |
| TÜİK konut satışları (R) | İl bazında satış adetleri, ilk el / ikinci el, yabancılara satış | TÜİK | Aylık. |
| İlan siteleri (?) | sahibinden, hepsiemlak, emlakjet vb. ilan fiyatları | ? | Çoğu ilan sitesi kullanım koşullarında otomatik veri toplamayı kısıtlıyor ve bot korumasına sahip. Önce robots.txt ve koşulları oku. Yasaksa connector yazma; kendi dışa aktardığın dosyaları `finans.bronze.manual` volume'u üzerinden M olarak al. |

## Türkiye otomobil

| Kaynak | Ne | Erişim | Not |
|---|---|---|---|
| TSB kasko değer listesi (R) | Marka / model / model yılı bazında araç değerleri | tsb.org.tr | **Toplu Excel paylaşımı 1 Ocak 2027'de duruyor**, sonrasında yalnızca tekli sorgu. Mevcut ve arşiv Excel'leri hemen indirip `finans.bronze.manual/tsb_kasko/` altına koy. Liste 0-15 yaş araçları kapsar. |
| ODMD (R) | Aylık pazar satışları (marka, segment) | odmd.org.tr, rapor dosyaları | Format değişkenliğine dayanıklı parser. |
| TÜİK motorlu kara taşıtları (R) | Trafiğe kayıt istatistikleri | TÜİK | Aylık. |
| Marka fiyat listeleri (?) | Sıfır araç liste fiyatları | Marka siteleri (çoğu PDF) | İsteğe bağlı, koşullara bağlı. |
| İlan siteleri (?) | arabam.com, sahibinden vb. | ? | Konuttaki kuralın aynısı. |

## Genel kurallar

- Açıklayıcı User-Agent, kaynak başına rate limit, önbellek, üstel geri çekilmeli yeniden deneme.
- Ham yanıtları değiştirmeden sakla; dönüşüm silver katmanında yapılır.
- Bir kaynağın kullanım koşulları otomasyonu yasaklıyorsa bu dosyada "kapalı" olarak işaretle ve nedenini yaz.
