# İlerleme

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
- Bilinen sınırlar: bankaların KAP tablo düzeni henüz ayrıştırılmıyor; ABD büyüme skoru nötr; backtest yok.

### Kapsam genişletme (2026-12-18 öğleden sonra)

- BIST pay bülteni 1998-12'ye kadar geriye uzatıldı (eski .xls bültenler, iki seans, YTL dönüşümü). Backfill commit ile başlatıldı.
- KAP finansal raporları 2014'ten aranıyor (yapılandırılmış raporlar 2016 sonundan beri), gecede 800 rapor.
- ABD: Nasdaq sembol dizini (tüm listeler), Tiingo derin geçmiş (anahtar bekleniyor), Massive + Tiingo birleşimi.
- Almanya: DAX/MDAX/SDAX üyeleri ve DAX yıllık kapanışları.
- TÜİK SDMX bağlayıcısı (konut satışları il/ilçe, yapı izinleri, inşaat maliyetleri; anahtar bekleniyor).
- `ops/ingest_request.txt` ile commit'ten tetiklenen paralel veri çekme.
- AI/BI dashboard "Finans Radarı" bundle ile deploy edildi (5 sayfa).

Anahtarlar eklendi (2026-12-18): SEC_USER_AGENT, EVDS_API_KEY, TIINGO_API_KEY, MASSIVE_API_KEY, TUIK_API_KEY. EVDS (15 veri grubu), SEC (515 şirket), Tiingo, Massive ve TÜİK çekimleri başladı.
