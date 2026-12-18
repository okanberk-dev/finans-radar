# İlerleme

## 2026-12-18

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
