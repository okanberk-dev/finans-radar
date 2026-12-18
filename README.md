# finans-radar

BIST ve ABD borsaları, Türkiye makro verileri, Türkiye konut ve otomobil fiyatları için Databricks tabanlı kişisel veri ve analiz platformu.

> Bu bir tarama ve analiz aracıdır, yatırım tavsiyesi değildir.

## Mimari

```mermaid
flowchart LR
  subgraph Kaynaklar
    EVDS[TCMB EVDS 3]
    KAP[KAP / borsapy]
    SEC[SEC EDGAR / FRED]
    TUIK[TÜİK]
    TSB[TSB kasko listesi]
    MAN[Manuel CSV/Excel]
  end
  Kaynaklar --> GA[GitHub Actions<br/>finans-ingest]
  GA --> RAW[(finans.bronze.raw<br/>UC Volume)]
  MAN --> MV[(finans.bronze.manual)]
  RAW --> P[Lakeflow pipeline<br/>bronze → silver → gold]
  MV --> P
  P --> GOLD[(finans.gold)]
  GOLD --> D[AI/BI dashboard'lar]
  GOLD --> G[Genie Agent]
  GOLD --> R[Haftalık Fırsat Radarı]
```

- **Databricks:** Free Edition, `https://dbc-4bc93b36-5be8.cloud.databricks.com`
- **Unity Catalog:** `finans` kataloğu; `bronze`, `silver`, `gold`, `ops` şemaları; `bronze.raw` ve `bronze.manual` volume'ları
- **Veri çekme:** Free Edition'ın dış internet erişimi kısıtlı olduğu için GitHub Actions'ta çalışır (bkz. `docs/DECISIONS.md`)

## Kurulum

```bash
git clone https://github.com/okanberk-dev/finans-radar.git
cd finans-radar
cp .env.example .env            # anahtarları doldur; .env commit edilmez
uv sync --all-extras
databricks auth login --host https://dbc-4bc93b36-5be8.cloud.databricks.com
databricks bundle validate -t dev
```

Gerekli ücretsiz anahtarlar:

- **EVDS:** evds3.tcmb.gov.tr üzerinde üye ol, "Benim Sayfam" altından API anahtarını al.
- **FRED:** fred.stlouisfed.org üzerinde hesap aç, API anahtarı oluştur.
- **SEC:** anahtar gerekmez; `SEC_USER_AGENT` olarak "Ad Soyad eposta" yaz.

## Claude Code ile geliştirme

Repo kökünde Claude Code'u açıp şunu yaz:

```
docs/CLAUDE_CODE_PROMPT.md dosyasını baştan sona oku ve "İlk adım" bölümündeki gibi başla.
```

Proje kuralları `CLAUDE.md` içinde; Claude Code bunu otomatik okur.

## Dokümanlar

- `docs/CLAUDE_CODE_PROMPT.md`: fazlar ve kabul kriterleri
- `docs/DATA_SOURCES.md`: veri kaynakları ve kullanım koşulu notları
- `docs/DECISIONS.md`: mimari kararlar
