# Veri kaynakları

Durum: 18 Aralık 2026'da kontrol edildi (robots.txt, kullanım koşulları, resmi dokümanlar). Her kaynağı kullanmadan önce güncel dokümanı ve kullanım koşullarını tekrar kontrol et; değişiklikleri bu dosyaya işle.

İşaretler: **R** = resmi / kurumsal kaynak, **U** = resmi olmayan kütüphane (kırılabilir, sürümü sabitle), **M** = manuel import, **?** = karar bekliyor (bkz. `docs/PLAN.md` bölüm 1), **X** = kapalı.

## Türkiye makro ve piyasa

| Kaynak | Ne | Erişim | Not |
|---|---|---|---|
| TCMB EVDS 3 (R) | Kurlar, TÜFE, Yİ-ÜFE, faizler, KFE, YKKE, birim fiyatlar, konut satışları, altın, BIST100 | REST, ücretsiz anahtar `EVDS_API_KEY`, HTTP header `key`. Taban `https://evds3.tcmb.gov.tr/igmevdsms-dis/`; yol tarzı parametreler (`series=A-B&startDate=GG-AA-YYYY&endDate=...&type=json`). İstek başına en çok 1000 gözlem. Belgeler: Web Servis Kılavuzu `documents/showDocument?docId=8`, Kullanım Şartları `docId=18`. | evds2 20.02.2026'da kapandı, eski adresler evds3'e yönleniyor. Kaynak gösterilerek kullanım ve yayın serbest. Günde bir kez çekmek öneriliyor. TÜFE Ocak 2026'da 2025=100 bazına geçti; eski bazda yalnızca genel endeks (`TP.GENENDEKS.T1`) sürüyor. KFE tabanı 2023=100; Türkiye + 19 bölge. Resmi EVDS MCP sunucusu var (`mcp.tcmb.gov.tr`), toplu çekim için değil. |
| TCMB sitesi (R) | 1 haftalık repo faizi tarihçesi | Resmi HTML tablosu | EVDS'de serisi bulunamadı. robots.txt yalnızca arama sonuçlarını kapatıyor. |
| TÜİK veri portalı (R, ?) | Yabancılara konut satışı, motorlu kara taşıtları, TÜFE (çapraz kontrol) | SDMX 2.1 REST `nsiws.tuik.gov.tr/rest/` (anahtar, Türk telefonuyla SMS doğrulaması); anahtarsız toplu dosya `veriportali.tuik.gov.tr/api/tr/dataflows/{ID},1.0/file/csv` (belgelenmemiş, filtre yok) | `data.tuik.gov.tr` artık `veriportali.tuik.gov.tr`'ye yönleniyor; robots.txt her şeye izin veriyor. Yasal uyarı: kaynak gösterilerek izinsiz kullanılabilir. MEDAS 2027'den itibaren güncellenmeyecek. |
| TEFAS (?) | Fon fiyatları | Resmi API belgesi yok | Site tarayıcı olmayan istemcileri WAF ile reddediyor; robots.txt ve koşullar okunamadı. Karar gelene kadar M. |
| borsapy (U, X) | doviz.com, canlidoviz.com, TEFAS, TCMB HTML | — | Çalışma zamanı bağımlılığı değil (ADR-009). Yalnızca uç nokta referansı. |

## BIST

| Kaynak | Ne | Erişim | Not |
|---|---|---|---|
| KAP sitesi (R, ?) | Şirket listesi, bildirimler (yayın zamanıyla), finansal rapor bildirimleri | `POST https://kap.org.tr/tr/api/disclosure/members/byCriteria`; bildirim sayfası `/tr/Bildirim/{disclosureIndex}` | robots.txt ve koşul sayfası yok. Resmi "KAP Veri Yayın Servisi REST API" Borsa İstanbul ile veri dağıtım sözleşmesi istiyor; KAP yüksek yoğunluklu taleplerin siteden değil API'den karşılanmasını istiyor. Bu yüzden yalnızca düşük hacim, kararına bağlı. `www.kap.org.tr` bu ortamdan WAF hatası (HTTP 666) döndürdü. |
| Borsa İstanbul (R, ?) | Endeks bileşenleri (güncel) | `https://borsaistanbul.com/datum/hisse_endeks_ds.csv` | Telif notu: içerik "sadece bilgi edinme amacıyla" kullanılabilir, izinsiz saklanamaz. Geçmiş veri ücretli (Datastore). Kararına bağlı. |
| yfinance `.IS` (U, ?) | BIST günlük fiyat | Python, `yfinance==1.9.0` | Resmi değil; Yahoo "kişisel kullanım". Tarayıcı taklidi yapıyor, tanıtıcı User-Agent gönderilemiyor. Duman testinde bir günlük çubuk eksik geldi. |
| borsapy, pykap (U, X) | — | — | borsapy kurulamıyor (PyPI'de olmayan `tradingview-screener` bağımlılığı); üst kaynakları TradingView ve İş Yatırım otomatik erişimi yasaklıyor. pykap kimlik bildirmeyen User-Agent kullanıyor. Yalnızca referans (ADR-009). |
| TradingView, İş Yatırım (X) | — | — | TradingView koşulları §12(a) otomatik erişimi yasaklıyor; İş Yatırım robots.txt `/_layouts/`'u kapatıyor. |

## ABD

| Kaynak | Ne | Erişim | Not |
|---|---|---|---|
| SEC EDGAR (R) | submissions, companyfacts (XBRL), şirket–ticker eşlemesi | `data.sec.gov/submissions/CIK##########.json`, `data.sec.gov/api/xbrl/companyfacts/CIK##########.json`, `www.sec.gov/files/company_tickers.json`; toplu `www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip` | Anahtar yok. `User-Agent: Ad Soyad eposta` zorunlu (`SEC_USER_AGENT`), en çok 10 istek/sn. Point-in-time için tüm sürümler saklanır, `filed <= tarih` ile seçilir; `frame` ile tekilleştirme yapılmaz (revizyon sızdırır). |
| FRED (R) | Faizler, CPI, işsizlik, VIX vb. | `api.stlouisfed.org/fred/series/observations`, anahtar `api_key` sorgu parametresinde (`FRED_API_KEY`) | Dakikada 120 istek. "This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis." notu zorunlu. SP500 (10 yıl), VIXCLS ve ICE BofA serileri (3 yıl) telifli: yalnızca kişisel kullanım. Revizyonlu seriler için `realtime_start` / `output_type=4`. |
| Wikipedia (R) | S&P 500 ve Nasdaq-100 bileşenleri ve değişiklik tabloları | MediaWiki API `w/api.php?action=parse&prop=wikitext` | CC BY-SA 4.0: atıf. Değişiklikler artık ayrı sayfalarda (`Historical_components_of_the_S&P_500`, `..._Nasdaq-100`). İletişim içeren User-Agent isteniyor. |
| yfinance (U) | Günlük fiyat, temettü, bölünme | Python, `yfinance==1.9.0` + `curl_cffi==0.17.1` | Soyut `PriceProvider` arkasında. `auto_adjust=False, actions=True`; BIST ve ABD ayrı indirilir; açık günün çubuğu atılır; 429'da kendi geri çekilmemiz. |
| Tiingo (R, ?) | Günlük düzeltilmiş fiyat | REST, ücretsiz anahtar | Kişisel kullanım; ayda 500 sembol, saatte 50 istek. İkinci sağlayıcı adayı. |
| Stooq (X) | — | — | robots.txt `User-agent: * Disallow: /`; Mart 2026'dan beri captcha ile anahtar. |

## Türkiye konut

| Kaynak | Ne | Erişim | Not |
|---|---|---|---|
| TCMB KFE, YKKE, birim fiyat, konut satışları (R) | Fiyat ve kira endeksleri (Türkiye + 19 bölge), il bazında birim fiyat (çeyreklik), konut satışları (toplam, ipotekli, ilk el, ikinci el; il bazında) | EVDS: `bie_kfe`, `bie_ykke`, `bie_birimfiyat`, `bie_akonutsat1`-`4` | Aylık. |
| TÜİK (R) | Yabancılara konut satışı | `DF_YABANCILARA_SATIS_V3` | EVDS'de yok. |
| BETAM–sahibindex (R, ?) | Aylık satılık ve kiralık konut raporları | DOCX/PDF rapor dosyaları | robots.txt yalnızca `/wp-admin/`'i kapatıyor; lisans metni yok; "Kaynak: sahibinden.com, Betam" atfı. Tabloların çoğu görsel. |
| İlan siteleri (X → M) | sahibinden, hepsiemlak, emlakjet, zingat | — | emlakjet koşulları md. 6.2 robot, crawler, veri madenciliği ve ekran kazımayı yasaklıyor. sahibinden ve hepsiemlak otomatik istemcileri engelliyor (403, Cloudflare). zingat artık hepsiemlak'a yönleniyor. Connector yazılmaz; şemalı manuel import (`konut_ilan`). Koşullar elle toplu derlemeyi de yasakladığı için manuel yol küçük kişisel örnekler içindir. |
| REIDIN, Endeksa (X) | — | — | REIDIN raporu yazılı izin olmadan kullanımı ve atfı yasaklıyor; Endeksa ücretli API. |

## Türkiye otomobil

| Kaynak | Ne | Erişim | Not |
|---|---|---|---|
| TSB kasko değer listesi (R) | Marka / tip / model yılı bazında kasko değerleri (15 model yılı) | `finans_radar.ingest.tsb_kasko_archive` (ADR-005) | **Toplu Excel paylaşımı 1 Ocak 2027'de duruyor.** robots.txt ve koşul sayfası yok. WAF var: 5 sn aralıkla indirilir. Dosya: tek sayfa `Smarka`, 2. satır başlık (`Marka Kodu, Tip Kodu, Marka Adı, Tip Adı`, model yılları). İkinci el değerleri INDICATA katkısıyla. |
| ODMD (R, ?) | Aylık perakende satışlar (XLSX: marka × otomobil / hafif ticari × yerli / ithal), basın bülteni (PDF: segment, gövde, motor tipi) | Liste sayfası `odmd.org.tr/web_2837_1/neuralnetwork.aspx?type=36` (XLSX) ve `type=35` (bülten); dosya adresleri kurulamıyor, liste ayrıştırılır | robots.txt ve koşul sayfası yok, "Tüm Hakları Saklıdır". Bültenin son sayfasında personel iletişim bilgileri var: ayrıştırmada atlanır. |
| OSD (R, ?) | Aylık değerlendirme raporu ve üretim bülteni (PDF) | `osd.org.tr/osd-yayinlari/...` liste sayfaları | robots.txt ve koşul sayfası yok. İsteğe bağlı. |
| TÜİK motorlu kara taşıtları (R) | Aylık trafiğe kayıt, il ve marka kırılımları, devirler | `DF_MOTORLU_KARA_TASIT_KAYDI_V1`, `..._YAPILAN_IL_V2`, `..._MARKA_V2`, `..._DEVRI_YAPILAN_V3` | EVDS'de yok. |
| Marka fiyat listeleri (?) | Sıfır araç liste fiyatları | — | Kararlı bir adres bulunamadı; marka başına kırılgan ayrıştırıcı gerekir. Ertelendi. |
| İlan siteleri (X → M) | arabam.com, sahibinden | — | arabam.com üyelik sözleşmesi md. 6.2 ilanların kopyalanmasını, derlenmesini ve başka veri tabanına aktarılmasını yasaklıyor; robots.txt arama sayfalarını ve AI botlarını kapatıyor. Şemalı manuel import (`oto_ilan`), aynı not geçerli. |

## Genel kurallar

- Açıklayıcı User-Agent, kaynak başına rate limit, önbellek, üstel geri çekilmeli yeniden deneme. `Retry-After` başlığına uyulur.
- Bir site bot korumasıyla isteği reddederse koruma aşılmaz, tarayıcı taklidi yapılmaz; iş durur ve not düşülür. (Tek istisna yfinance; bkz. ADR-009.)
- Ham yanıtları değiştirmeden sakla; dönüşüm silver katmanında yapılır.
- Kişisel veri toplanmaz: ilan ve rapor dosyalarındaki ad, telefon, e-posta, plaka gibi alanlar okunmaz ve saklanmaz (KVKK).
- Bir kaynağın kullanım koşulları otomasyonu yasaklıyorsa bu dosyada "kapalı" (X) olarak işaretle ve nedenini yaz.
