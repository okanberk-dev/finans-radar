# Veri kaynakları

Durum: 18 Aralık 2026. Her kaynak `finans-ingest list` ile görülebilir. Erişim ve koşul notları
connector dosyalarının başında da yazılıdır.

| Connector | Veri setleri | Kaynak | Anahtar | Not |
|---|---|---|---|---|
| `bist` | `equity_daily`, `indices_daily`, `index_members`, `gold_daily`, `tlref_index` | Borsa İstanbul açık veri dosyaları (`/data/thb`, `/datum/PayEndeksleri.zip`, `/data/kmpbltn`, ...) | Yok | 2016'dan tüm hisseler; altın 2018-07'den; TLREF 2019'dan. Telif notu saklamayı kısıtlıyor: repo sahibinin kararıyla yalnızca kişisel kullanım, veri yalnızca özel Databricks volume'unda (ADR-006). |
| `tcmb` | `fx_daily`, `inflation_monthly`, `policy_rates` | tcmb.gov.tr (günlük kur XML'i, enflasyon ve faiz HTML tabloları) | Yok | Kur 2016'dan; TÜFE 2005'ten. robots.txt yalnızca arama sonuçlarını kapatıyor. |
| `kap` | `companies`, `financial_reports` | kap.org.tr (şirket listesi Excel'i, bildirim arama API'si, bildirim sayfaları) | Yok | KAP yoğun trafiğin sözleşmeli API'den gelmesini istiyor: istekler arası 3 sn, günde en fazla 120 rapor, geçmiş kademeli dolar (2023'ten). Bankaların tablo düzeni farklı, şimdilik taramada yok. |
| `tsb` | `kasko_values` | tsb.org.tr Excel dosyaları (`YYYYMMR{n}.xlsx`) | Yok | 2020-06'dan. **Toplu Excel paylaşımı 1 Ocak 2027'de duruyor**; arşiv bu tarihten önce volume'a alınmalı. |
| `fred` | `series` | fred.stlouisfed.org anahtarsız CSV | Yok | 25 seri. SP500, VIX ve ICE BofA serileri yalnızca kişisel kullanım içindir. |
| `wikipedia` | `us_universe` | S&P 500 ve Nasdaq-100 bileşen listeleri | Yok | CC BY-SA. |
| `sec` | `tickers`, `companyfacts` | data.sec.gov | `SEC_USER_AGENT` | İletişim e-postası içeren User-Agent zorunlu; saniyede en fazla 10 istek. |
| `massive` | `us_daily`, `us_splits`, `us_dividends` | Massive (eski Polygon.io) ücretsiz plan | `MASSIVE_API_KEY` | Dakikada 5 istek, 2 yıl geçmiş, gün sonu. Yahoo'nun veri adresleri robots.txt ile kapalı olduğu için yfinance kullanılmıyor. |
| `evds` | `catalog`, `datagroups` | TCMB EVDS 3 resmi API | `EVDS_API_KEY` | Konut fiyat endeksi, yeni kiracı kira endeksi, birim fiyatlar, faizler. Veri grupları katalogdan ada göre bulunur. |
| `eodhd` | `bist_symbols`, `bist_daily`, `bist_splits`, `bist_dividends` | EODHD kişisel plan (ücretli) | `EODHD_API_KEY` | İsteğe bağlı ikinci BIST fiyat kaynağı. |

## Kullanılmayan kaynaklar

| Kaynak | Neden |
|---|---|
| sahibinden.com | robots.txt Claude ajanlarını (ClaudeBot, Claude-User, anthropic-ai) adıyla tamamen engelliyor; bot koruması var. |
| hepsiemlak | Kullanım koşulları yazılı izin olmadan robot, örümcek veya otomatik araçla içerik izlemeyi ve kopyalamayı yasaklıyor. |
| emlakjet | Kullanım koşulları 6.2: robot, crawler, veri madenciliği ve ekran kazıma yazılımları yasak. |
| arabam.com | Arama sayfaları robots.txt ile kapalı; üyelik sözleşmesi veritabanının FSEK kapsamında korunduğunu belirtiyor. |
| TradingView, Yahoo Finance, İş Yatırım (`/_layouts/`), doviz.com API, Stooq | robots.txt ya da koşullar otomatik erişimi kapatıyor veya bot doğrulaması var. Bu yüzden borsapy ve yfinance da kullanılmıyor. |
| TÜİK veri portalı | Bu ortamdan erişilemedi; konut satışları EVDS üzerinden alınacak. |
| Databricks'ten doğrudan çekme | Free Edition serverless'ta yalnızca PyPI, GitHub ve FRED'e erişim var (18.12.2026 testi). |

## Genel kurallar

- Açıklayıcı User-Agent, alan adı başına hız sınırı, üstel geri çekilmeli yeniden deneme (`core/http.py`).
- Gün bazlı dosyalar daha önce indirildiyse tekrar istenmez (idempotent; `--force` ile zorlanır).
- Anahtarlar hata mesajlarında ve log'larda maskelenir (`core/redact.py`).
- Kaynak verisi repoya konmaz; testler sahte örneklerle çalışır.
