# Mimari kararlar (ADR)

Yeni bir karar alındığında en alta ekle: bağlam, karar, sonuçlar.

## ADR-001: Databricks Free Edition kullanılacak (2026-12-18)

**Bağlam:** Kişisel, ticari olmayan proje; bütçe yok.
**Karar:** Databricks Free Edition. Workspace: `https://dbc-4bc93b36-5be8.cloud.databricks.com`.
**Sonuçlar:** Yalnızca serverless; günlük kullanım kotası; her türden 1 aktif Lakeflow pipeline; en fazla 5 eşzamanlı job task; 1 adet 2X-Small SQL warehouse. Databricks, Free Edition'daki verilerle model eğitme hakkını saklı tutuyor; bu yüzden workspace'e kişisel veri konmaz, yalnızca piyasa ve kamu verisi.

## ADR-002: Veri çekme GitHub Actions'ta çalışacak (2026-12-18)

**Bağlam:** Free Edition'da dış internet erişimi sınırlı sayıda güvenilir alan adıyla kısıtlı (LinkedIn doğrulamasıyla açılabiliyor). Repo public olduğundan GitHub Actions dakikaları ücretsiz.
**Karar:** Connector'lar GitHub Actions'ta çalışır, ham Parquet dosyalarını Databricks SDK Files API ile `finans.bronze.raw` volume'una yükler, ardından Databricks işleme job'unu tetikler. Kod runner'dan bağımsız yazılır.
**Sonuçlar:** Faz 0'da serverless'tan hangi alan adlarına erişilebildiği test edilip bu ADR güncellenecek.

## ADR-003: Unity Catalog düzeni (2026-12-18)

**Karar:** Katalog `finans`; şemalar `bronze`, `silver`, `gold`, `ops`; volume'lar `finans.bronze.raw` (otomatik) ve `finans.bronze.manual` (elle yüklenen). `sql/00_setup.sql` ile oluşturuldu ve doğrulandı.

## ADR-004: Public repo kuralları (2026-12-18)

**Karar:** Repo public. Secret, kişisel bilgi ve veri dosyası commit edilmez; `.gitignore` veri uzantılarını dışlar. Gizli değerler GitHub Actions secrets ve Databricks secret scope'ta tutulur.
