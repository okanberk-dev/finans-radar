"""AI/BI dashboard JSON'unu üretir: dashboards/finans_radar.lvdash.json

    python scripts/build_dashboards.py

Biçim: datasets (SQL) + pages (layout içinde widget + position). Tablo ve sayaç widget'ları
spec version 2, grafikler version 3. Izgara 12 kolon (GRID_V1).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

CAT = "finans"
DISCLAIMER = "Bu bir tarama ve analiz aracıdır, yatırım tavsiyesi değildir."

datasets: list[dict] = []
pages: list[dict] = []


def dataset(name: str, title: str, sql: str) -> str:
    lines = [line + "\n" for line in sql.strip().splitlines()]
    datasets.append({"name": name, "displayName": title, "queryLines": lines})
    return name


def _wname(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", text)[:60]


def text(name: str, lines: list[str], x: int, y: int, w: int = 12, h: int = 2) -> dict:
    # Satırlar ayraçsız birleştirilir: her satıra satır sonu, başlıktan sonra boş satır
    md = [lines[0] + "\n", "\n"] + [line + "\n" for line in lines[1:]]
    return {
        "widget": {"name": _wname(name), "multilineTextboxSpec": {"lines": md}},
        "position": {"x": x, "y": y, "width": w, "height": h},
    }


def table(
    name: str,
    ds: str,
    columns: list[tuple[str, str]],
    title: str,
    x: int,
    y: int,
    w: int = 12,
    h: int = 8,
) -> dict:
    return {
        "widget": {
            "name": _wname(name),
            "queries": [
                {
                    "name": "main_query",
                    "query": {
                        "datasetName": ds,
                        "fields": [{"name": c, "expression": f"`{c}`"} for c, _ in columns],
                        "disaggregated": True,
                    },
                }
            ],
            "spec": {
                "version": 2,
                "widgetType": "table",
                "encodings": {"columns": [{"fieldName": c, "displayName": d} for c, d in columns]},
                "frame": {"showTitle": True, "title": title},
            },
        },
        "position": {"x": x, "y": y, "width": w, "height": h},
    }


def counter(
    name: str, ds: str, field: str, title: str, x: int, y: int, w: int = 4, h: int = 3
) -> dict:
    return {
        "widget": {
            "name": _wname(name),
            "queries": [
                {
                    "name": "main_query",
                    "query": {
                        "datasetName": ds,
                        "fields": [{"name": field, "expression": f"`{field}`"}],
                        "disaggregated": True,
                    },
                }
            ],
            "spec": {
                "version": 2,
                "widgetType": "counter",
                "encodings": {"value": {"fieldName": field, "displayName": title}},
                "frame": {"showTitle": True, "title": title},
            },
        },
        "position": {"x": x, "y": y, "width": w, "height": h},
    }


def chart(
    name: str,
    kind: str,
    ds: str,
    x_field: str,
    x_type: str,
    y_field: str,
    title: str,
    x: int,
    y: int,
    w: int = 6,
    h: int = 6,
    color: str | None = None,
    x_title: str = "",
    y_title: str = "",
) -> dict:
    y_agg = f"avg({y_field})"
    fields = [
        {"name": x_field, "expression": f"`{x_field}`"},
        {"name": y_agg, "expression": f"AVG(`{y_field}`)"},
    ]
    enc: dict = {
        "x": {"fieldName": x_field, "scale": {"type": x_type}, "displayName": x_title or x_field},
        "y": {
            "fieldName": y_agg,
            "scale": {"type": "quantitative"},
            "displayName": y_title or y_field,
        },
    }
    if color:
        fields.append({"name": color, "expression": f"`{color}`"})
        enc["color"] = {"fieldName": color, "scale": {"type": "categorical"}, "displayName": color}
    return {
        "widget": {
            "name": _wname(name),
            "queries": [
                {
                    "name": "main_query",
                    "query": {"datasetName": ds, "fields": fields, "disaggregated": False},
                }
            ],
            "spec": {
                "version": 3,
                "widgetType": kind,
                "encodings": enc,
                "frame": {"showTitle": True, "title": title},
            },
        },
        "position": {"x": x, "y": y, "width": w, "height": h},
    }


def page(name: str, title: str, layout: list[dict]) -> None:
    pages.append(
        {
            "name": name,
            "displayName": title,
            "pageType": "PAGE_TYPE_CANVAS",
            "layoutVersion": "GRID_V1",
            "layout": layout,
        }
    )


# ------------------------------------------------------------------ veri setleri
opp_bist = dataset(
    "ds_opp_bist",
    "Fırsat Radarı: BIST",
    f"""
SELECT rank, symbol, name, round(close, 2) AS close, round(composite_score, 3) AS skor,
       round(pe, 1) AS fk, round(pb, 2) AS pddd, round(roe * 100, 1) AS roe_pct,
       round(ret_12m * 100, 1) AS getiri_12a_pct, round(mom_12_1 * 100, 1) AS momentum_pct,
       round(vol_3m * 100, 1) AS oynaklik_pct, reasons, warnings, as_of
FROM {CAT}.gold.opportunities WHERE market = 'BIST' ORDER BY rank
""",
)
opp_us = dataset(
    "ds_opp_us",
    "Fırsat Radarı: ABD",
    f"""
SELECT rank, symbol, name, round(close, 2) AS close, round(composite_score, 3) AS skor,
       round(pe, 1) AS fk, round(roe * 100, 1) AS roe_pct, round(ret_12m * 100, 1) AS getiri_12a_pct,
       reasons, warnings, as_of
FROM {CAT}.gold.opportunities WHERE market = 'ABD' ORDER BY rank
""",
)
summary = dataset(
    "ds_summary",
    "Özet",
    f"""
SELECT (SELECT count(*) FROM {CAT}.gold.bist_screen WHERE liquid) AS bist_likit_hisse,
       (SELECT max(trade_date) FROM {CAT}.gold.bist_features) AS son_bist_gunu,
       (SELECT count(*) FROM {CAT}.ops.data_freshness WHERE days_old > 7) AS eski_tablo_sayisi
""",
)
assets_latest = dataset(
    "ds_assets_latest",
    "Varlık getirileri (son ay)",
    f"""
SELECT asset, horizon,
       round(nominal_try * 100, 1) AS nominal_tl_pct,
       round(real_try * 100, 1) AS reel_tl_pct,
       round(usd * 100, 1) AS usd_pct,
       month
FROM {CAT}.gold.asset_returns_latest
WHERE horizon IN (1, 12, 36, 60, 120, 240)
ORDER BY horizon, reel_tl_pct DESC NULLS LAST
""",
)
assets_12m = dataset(
    "ds_assets_12m",
    "12 aylık getiri",
    f"""
SELECT asset, round(real_try * 100, 1) AS reel_tl_pct, round(usd * 100, 1) AS usd_pct,
       round(nominal_try * 100, 1) AS nominal_tl_pct
FROM {CAT}.gold.asset_returns
WHERE horizon = 12 AND month = (SELECT max(month) FROM {CAT}.gold.asset_returns WHERE horizon = 12 AND real_try IS NOT NULL)
""",
)
assets_index = dataset(
    "ds_assets_index",
    "Varlıkların reel seyri (2019 = 100)",
    f"""
WITH m AS (
  SELECT a.asset, a.month, a.value / c.index_level AS real_value
  FROM {CAT}.gold.asset_monthly a
  JOIN {CAT}.silver.cpi_monthly c ON c.index_type = 'tufe' AND trunc(c.date, 'MM') = a.month
  WHERE a.month >= DATE'2019-01-01'
), b AS (SELECT asset, min_by(real_value, month) AS base FROM m GROUP BY asset)
SELECT m.asset, m.month, round(100 * m.real_value / b.base, 1) AS reel_endeks
FROM m JOIN b USING (asset)
""",
)
screen = dataset(
    "ds_bist_screen",
    "BIST tarama",
    f"""
SELECT rank, symbol, name, round(close, 2) AS close, round(composite_score, 3) AS skor,
       round(value_score, 2) AS deger, round(quality_score, 2) AS kalite, round(growth_score, 2) AS buyume,
       round(momentum_score, 2) AS momentum, round(risk_score, 2) AS risk,
       round(market_cap / 1e9, 2) AS piyasa_degeri_mlr_tl, round(pe, 1) AS fk, round(pb, 2) AS pddd,
       round(roe * 100, 1) AS roe_pct, round(revenue_growth_real * 100, 1) AS reel_buyume_pct,
       round(avg_value_3m / 1e6, 1) AS gunluk_hacim_mn_tl, report_end, reasons, warnings
FROM {CAT}.gold.bist_screen WHERE liquid ORDER BY rank
""",
)
kasko_idx = dataset(
    "ds_kasko_index",
    "Otomobil değer endeksi",
    f"""
SELECT k.list_month AS month, round(k.index_value, 1) AS nominal_endeks,
       round(100 * (k.index_value / c.index_level) / first_value(k.index_value / c.index_level)
             OVER (ORDER BY k.list_month), 1) AS reel_endeks
FROM {CAT}.gold.kasko_index k
LEFT JOIN {CAT}.silver.cpi_monthly c ON c.index_type = 'tufe' AND trunc(c.date, 'MM') = k.list_month
""",
)
kasko_brand = dataset(
    "ds_kasko_brand",
    "Markaların değer koruması",
    f"""
SELECT brand AS marka, round(median_real_12m * 100, 1) AS reel_12a_pct,
       round(median_usd_12m * 100, 1) AS usd_12a_pct, round(median_value_try / 1e6, 2) AS medyan_deger_mn_tl,
       models AS model_sayisi
FROM {CAT}.gold.kasko_brand_retention ORDER BY reel_12a_pct DESC
""",
)
kasko_models = dataset(
    "ds_kasko_models",
    "Model bazında değişim",
    f"""
SELECT brand AS marka, model, model_year AS model_yili, age_years AS yas,
       round(value_try / 1e6, 3) AS deger_mn_tl, round(chg_12m_nominal * 100, 1) AS nominal_12a_pct,
       round(chg_12m_real * 100, 1) AS reel_12a_pct, round(chg_12m_usd * 100, 1) AS usd_12a_pct
FROM {CAT}.gold.kasko_models
WHERE chg_12m_real IS NOT NULL AND age_years BETWEEN 0 AND 10
ORDER BY reel_12a_pct DESC
""",
)
konut_il = dataset(
    "ds_konut_il",
    "İl bazında konut",
    f"""
SELECT il, month AS ceyrek, round(price_m2) AS m2_fiyat_tl, round(rent_m2, 1) AS m2_kira_tl,
       round(gross_yield * 100, 2) AS brut_kira_getirisi_pct, round(payback_years, 1) AS amortisman_yil,
       round(chg_12m_nominal * 100, 1) AS nominal_12a_pct, round(chg_12m_real * 100, 1) AS reel_12a_pct,
       round(chg_12m_usd * 100, 1) AS usd_12a_pct, round(usd_value) AS m2_fiyat_usd
FROM {CAT}.gold.konut_il_latest WHERE il_key <> 'TR' ORDER BY reel_12a_pct DESC NULLS LAST
""",
)
konut_tr = dataset(
    "ds_konut_tr",
    "Türkiye konut özeti",
    f"""
SELECT round(price_m2) AS m2_fiyat_tl, round(gross_yield * 100, 2) AS brut_kira_getirisi_pct,
       round(chg_12m_real * 100, 1) AS reel_12a_pct
FROM {CAT}.gold.konut_il_latest WHERE il_key = 'TR'
""",
)
konut_kfe = dataset(
    "ds_konut_kfe",
    "Konut fiyat endeksi (bölgeler)",
    f"""
SELECT region AS bolge, month, round(chg_12m_real * 100, 1) AS reel_12a_pct,
       round(chg_12m_nominal * 100, 1) AS nominal_12a_pct, round(chg_12m_usd * 100, 1) AS usd_12a_pct
FROM {CAT}.gold.konut_kfe WHERE month >= DATE'2015-01-01' AND region_code IN ('TR', 'TR10', 'TR51', 'TR31', 'TR61')
""",
)
konut_kfe_latest = dataset(
    "ds_konut_kfe_latest",
    "Bölgelerin son 12 aylık değişimi",
    f"""
SELECT region AS bolge, month, round(chg_12m_nominal * 100, 1) AS nominal_12a_pct,
       round(chg_12m_real * 100, 1) AS reel_12a_pct, round(chg_12m_usd * 100, 1) AS usd_12a_pct
FROM {CAT}.gold.konut_kfe_latest ORDER BY reel_12a_pct DESC
""",
)
konut_satis = dataset(
    "ds_konut_satis",
    "İl bazında konut satışları",
    f"""
SELECT area AS il, month AS ay, sales AS satis, cast(sales_12m AS bigint) AS satis_12a,
       round(sales_12m_chg * 100, 1) AS degisim_12a_pct, round(mortgage_share_12m * 100, 1) AS ipotekli_pay_pct,
       round(first_hand_share_12m * 100, 1) AS ilk_el_pay_pct
FROM {CAT}.gold.konut_satis_latest ORDER BY satis_12a DESC NULLS LAST
""",
)
konut_satis_tr = dataset(
    "ds_konut_satis_tr",
    "Türkiye aylık konut satışları",
    f"""
SELECT month AS ay, sum(sales) AS satis, sum(mortgage_sales) AS ipotekli
FROM {CAT}.gold.konut_satis GROUP BY month
""",
)
freshness = dataset(
    "ds_freshness",
    "Veri tazeliği",
    f"""
SELECT table_name AS tablo, latest_date AS son_tarih, days_old AS gun FROM {CAT}.ops.data_freshness ORDER BY gun DESC
""",
)
runs = dataset(
    "ds_runs",
    "Son veri çekme çalıştırmaları",
    f"""
SELECT started_at, source, dataset, status, rows, error_count, message
FROM {CAT}.ops.ingest_runs ORDER BY started_at DESC LIMIT 200
""",
)

# ------------------------------------------------------------------ sayfalar
page(
    "p_radar",
    "Fırsat Radarı",
    [
        text(
            "radar_header",
            [
                "## Fırsat Radarı",
                f"Likit hisseler arasında kompozit skoru en yüksek olanlar. *{DISCLAIMER}*",
            ],
            0,
            0,
        ),
        counter("c_bist", summary, "bist_likit_hisse", "Taranan likit BIST hissesi", 0, 2),
        counter("c_date", summary, "son_bist_gunu", "Son BIST günü", 4, 2),
        counter("c_stale", summary, "eski_tablo_sayisi", "7 günden eski tablo", 8, 2),
        table(
            "t_opp_bist",
            opp_bist,
            [
                ("rank", "Sıra"),
                ("symbol", "Sembol"),
                ("name", "Şirket"),
                ("close", "Kapanış"),
                ("skor", "Skor"),
                ("fk", "F/K"),
                ("pddd", "PD/DD"),
                ("roe_pct", "ROE %"),
                ("getiri_12a_pct", "12 ay %"),
                ("momentum_pct", "Momentum %"),
                ("oynaklik_pct", "Oynaklık %"),
                ("reasons", "Gerekçe"),
                ("warnings", "Uyarı"),
            ],
            "BIST: ilk 30",
            0,
            5,
            12,
            10,
        ),
        table(
            "t_opp_us",
            opp_us,
            [
                ("rank", "Sıra"),
                ("symbol", "Sembol"),
                ("name", "Şirket"),
                ("close", "Kapanış"),
                ("skor", "Skor"),
                ("fk", "F/K"),
                ("roe_pct", "ROE %"),
                ("getiri_12a_pct", "12 ay %"),
                ("reasons", "Gerekçe"),
                ("warnings", "Uyarı"),
            ],
            "ABD: ilk 30 (Massive ve SEC anahtarları gerekir)",
            0,
            15,
            12,
            8,
        ),
    ],
)

page(
    "p_assets",
    "Varlık sınıfları",
    [
        text(
            "assets_header",
            [
                "## Hangi varlık enflasyonu yendi?",
                "Nominal TL, TÜFE ile reel TL ve USD bazında getiriler. TÜFE bir ay gecikmeli yayımlanır.",
            ],
            0,
            0,
        ),
        chart(
            "b_real12",
            "bar",
            assets_12m,
            "asset",
            "categorical",
            "reel_tl_pct",
            "Son 12 ay reel TL getiri (%)",
            0,
            2,
            6,
            7,
            x_title="Varlık",
            y_title="Reel %",
        ),
        chart(
            "b_usd12",
            "bar",
            assets_12m,
            "asset",
            "categorical",
            "usd_pct",
            "Son 12 ay USD bazlı getiri (%)",
            6,
            2,
            6,
            7,
            x_title="Varlık",
            y_title="USD %",
        ),
        chart(
            "l_real_index",
            "line",
            assets_index,
            "month",
            "temporal",
            "reel_endeks",
            "Reel değer endeksi (2019 = 100, TÜFE ile)",
            0,
            9,
            12,
            8,
            color="asset",
            x_title="Ay",
            y_title="Reel endeks",
        ),
        table(
            "t_assets",
            assets_latest,
            [
                ("asset", "Varlık"),
                ("horizon", "Vade (ay)"),
                ("nominal_tl_pct", "Nominal TL %"),
                ("reel_tl_pct", "Reel TL %"),
                ("usd_pct", "USD %"),
                ("month", "Ay"),
            ],
            "Getiri tablosu",
            0,
            17,
            12,
            9,
        ),
    ],
)

page(
    "p_bist",
    "BIST tarama",
    [
        text(
            "bist_header",
            [
                "## BIST tarama",
                "Skorlar likit hisseler arasında yüzdeliktir (0-1). Değer %25, kalite %25, reel büyüme %15, "
                f"momentum %25, risk %10. *{DISCLAIMER}*",
            ],
            0,
            0,
        ),
        table(
            "t_screen",
            screen,
            [
                ("rank", "Sıra"),
                ("symbol", "Sembol"),
                ("name", "Şirket"),
                ("close", "Kapanış"),
                ("skor", "Skor"),
                ("deger", "Değer"),
                ("kalite", "Kalite"),
                ("buyume", "Büyüme"),
                ("momentum", "Momentum"),
                ("risk", "Risk"),
                ("piyasa_degeri_mlr_tl", "Piyasa değeri (mlr TL)"),
                ("fk", "F/K"),
                ("pddd", "PD/DD"),
                ("roe_pct", "ROE %"),
                ("reel_buyume_pct", "Reel büyüme %"),
                ("gunluk_hacim_mn_tl", "Günlük hacim (mn TL)"),
                ("report_end", "Bilanço dönemi"),
                ("reasons", "Gerekçe"),
                ("warnings", "Uyarı"),
            ],
            "Tüm likit hisseler",
            0,
            2,
            12,
            16,
        ),
    ],
)

page(
    "p_auto",
    "Otomobil",
    [
        text(
            "auto_header",
            [
                "## Otomobil fiyatları (TSB kasko değer listesi)",
                "Aynı model ve model yılı için aylık değişimden zincirlenmiş endeks; reel değer TÜFE ile.",
            ],
            0,
            0,
        ),
        chart(
            "l_kasko",
            "line",
            kasko_idx,
            "month",
            "temporal",
            "reel_endeks",
            "Reel otomobil değer endeksi",
            0,
            2,
            6,
            7,
            x_title="Ay",
            y_title="Reel endeks",
        ),
        chart(
            "l_kasko_nom",
            "line",
            kasko_idx,
            "month",
            "temporal",
            "nominal_endeks",
            "Nominal otomobil değer endeksi",
            6,
            2,
            6,
            7,
            x_title="Ay",
            y_title="Nominal endeks",
        ),
        table(
            "t_brand",
            kasko_brand,
            [
                ("marka", "Marka"),
                ("reel_12a_pct", "Reel 12 ay %"),
                ("usd_12a_pct", "USD 12 ay %"),
                ("medyan_deger_mn_tl", "Medyan değer (mn TL)"),
                ("model_sayisi", "Model"),
            ],
            "Değerini en iyi koruyan markalar (1-5 yaş)",
            0,
            9,
            12,
            8,
        ),
        table(
            "t_models",
            kasko_models,
            [
                ("marka", "Marka"),
                ("model", "Model"),
                ("model_yili", "Model yılı"),
                ("yas", "Yaş"),
                ("deger_mn_tl", "Değer (mn TL)"),
                ("nominal_12a_pct", "Nominal 12 ay %"),
                ("reel_12a_pct", "Reel 12 ay %"),
                ("usd_12a_pct", "USD 12 ay %"),
            ],
            "Model bazında",
            0,
            17,
            12,
            10,
        ),
    ],
)

page(
    "p_konut",
    "Konut",
    [
        text(
            "konut_header",
            [
                "## Konut piyasası (TCMB)",
                "İl bazında m² satış fiyatı ve m² kira (değerleme raporları, çeyreklik), brüt kira getirisi "
                "= yıllık kira / fiyat. Bölge endeksi TCMB Konut Fiyat Endeksi. Reel = TÜFE ile.",
            ],
            0,
            0,
        ),
        counter("c_konut_m2", konut_tr, "m2_fiyat_tl", "Türkiye ort. m² fiyatı (TL)", 0, 2),
        counter(
            "c_konut_yield", konut_tr, "brut_kira_getirisi_pct", "Brüt kira getirisi (%)", 4, 2
        ),
        counter("c_konut_real", konut_tr, "reel_12a_pct", "Reel 12 ay değişim (%)", 8, 2),
        chart(
            "l_kfe_real",
            "line",
            konut_kfe,
            "month",
            "temporal",
            "reel_12a_pct",
            "Konut fiyatları: reel 12 aylık değişim (%)",
            0,
            5,
            12,
            7,
            color="bolge",
            x_title="Ay",
            y_title="Reel %",
        ),
        table(
            "t_konut_il",
            konut_il,
            [
                ("il", "İl"),
                ("ceyrek", "Çeyrek"),
                ("m2_fiyat_tl", "m² fiyat (TL)"),
                ("m2_fiyat_usd", "m² fiyat (USD)"),
                ("m2_kira_tl", "m² kira (TL/ay)"),
                ("brut_kira_getirisi_pct", "Brüt kira getirisi %"),
                ("amortisman_yil", "Amortisman (yıl)"),
                ("nominal_12a_pct", "Nominal 12 ay %"),
                ("reel_12a_pct", "Reel 12 ay %"),
                ("usd_12a_pct", "USD 12 ay %"),
            ],
            "İller",
            0,
            12,
            12,
            12,
        ),
        table(
            "t_konut_kfe",
            konut_kfe_latest,
            [
                ("bolge", "Bölge"),
                ("month", "Ay"),
                ("nominal_12a_pct", "Nominal 12 ay %"),
                ("reel_12a_pct", "Reel 12 ay %"),
                ("usd_12a_pct", "USD 12 ay %"),
            ],
            "Bölgeler (KFE)",
            0,
            24,
            12,
            8,
        ),
    ],
)

page(
    "p_health",
    "Veri sağlığı",
    [
        table(
            "t_fresh",
            freshness,
            [("tablo", "Tablo"), ("son_tarih", "Son tarih"), ("gun", "Gün")],
            "Tabloların son veri tarihi",
            0,
            0,
            12,
            6,
        ),
        table(
            "t_runs",
            runs,
            [
                ("started_at", "Başlangıç"),
                ("source", "Kaynak"),
                ("dataset", "Veri seti"),
                ("status", "Durum"),
                ("rows", "Satır"),
                ("error_count", "Hata"),
                ("message", "Not"),
            ],
            "Son veri çekme çalıştırmaları",
            0,
            6,
            12,
            10,
        ),
    ],
)

if __name__ == "__main__":
    out = Path(__file__).parents[1] / "dashboards" / "finans_radar.lvdash.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        json.dumps({"datasets": datasets, "pages": pages}, ensure_ascii=False, indent=2) + "\n"
    )
    print(f"{out} yazıldı: {len(datasets)} veri seti, {len(pages)} sayfa")
