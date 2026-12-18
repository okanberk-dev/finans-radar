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
