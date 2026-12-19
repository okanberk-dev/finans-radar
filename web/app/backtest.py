"""Strateji testi (backtest): basit, kural tabanlı sepetler geçmişte ne yapardı?

Kurallar (geleceği görmeden):
- Evren: her ay, bir önceki ayın en yüksek işlem hacimli 100 Borsa İstanbul hissesi.
- Seçim: ay sonunda, o güne kadar bilinen veriyle (fiyat; bilançoda KAP yayın tarihi).
  Fiyat ölçüleri (momentum, oynaklık), bilanço ölçüleri (PD/DD, F-skoru) ve bunların
  birleşimi (çok etkenli) ayrı sepetlerdir.
- Sepet: seçilen 20 hisse eşit ağırlıkla alınır, bir ay tutulur, ay sonunda yenilenir.
- Maliyet: sepete giren ve çıkan her hisse için tek yönlü oran (komisyon, BSMV, alış-satış
  farkı); sayfada değiştirilebilir.

Aylık getiriler senkron sonrası bir kez DuckDB ile hesaplanıp Parquet'e yazılır; sayfa yalnızca
bu küçük tabloyu okur. Tarama ve analiz aracıdır, yatırım tavsiyesi değildir.
"""

from __future__ import annotations

import logging
import math
from datetime import date
from typing import Any

from . import config, curves, db, whatif

log = logging.getLogger(__name__)

UNIVERSE = 100
BASKET = 20
MIN_CANDIDATES = 40  # sinyali hesaplanabilen hisse sayısı bunun altındaysa o ay sepet kurulmaz
STALE_DAYS = 460  # bundan eski bilanço değer hesabında kullanılmaz
FRESH_DAYS = 7  # ay sonunda bu kadar gündür işlem görmeyen hisse (askıda) alınamaz, satılamaz
ANCHOR_DAYS = 15  # dönem sonu fiyatı en çok bu kadar gün eski olabilir
MIN_MONTHS = 12  # özet ölçüler için gereken en kısa dönem

# anahtar -> (ad, kural, açıklama)
STRATEGIES: dict[str, tuple[str, str, str]] = {
    "piyasa": (
        "Piyasa",
        "Evrendeki 100 hissenin tamamı, eşit ağırlık",
        "Kıyas ölçütü. Diğer sepetlerin gerçekten bir şey katıp katmadığı buna bakılarak anlaşılır.",
    ),
    "momentum": (
        "Momentum",
        "Son 12 ayda en çok yükselen 20 hisse (son ay hariç)",
        "Yükselenin bir süre daha yükseldiği gözlemine dayanır. Son ay, kısa vadeli geri dönüşler "
        "nedeniyle hesaba katılmaz.",
    ),
    "dusuk_oynaklik": (
        "Düşük oynaklık",
        "Son 6 ayda günlük fiyatı en az oynayan 20 hisse",
        "Sakin hisselerin uzun vadede riskine göre iyi getiri sağladığı gözlemine dayanır.",
    ),
    "deger": (
        "Değer",
        "PD/DD oranı en düşük 20 hisse (KAP'ta yayımlanmış son bilançoyla)",
        "Defter değerine göre ucuz hisseler. Bilanço, yayımlandığı günden sonra kullanılır.",
    ),
    "fskor": (
        "F-skoru",
        "F-skoru en yüksek 20 hisse (eşitlikte PD/DD oranı düşük olan)",
        "Kârlılığı, borçluluğu ve verimliliği iyileşen şirketler. Skor, KAP'ta yayımlanmış son "
        "rapordan gelir; dokuz ölçütün tamamı hesaplanabilen raporlar kullanılır.",
    ),
    "cok_etkenli": (
        "Çok etkenli",
        "Momentum, düşük oynaklık ve değer sıralarının ortalaması en iyi 20 hisse",
        "Tek bir ölçüye yaslanmak yerine üçünü birlikte kullanır: yükselen, sakin ve ucuz hisseler. "
        "Ölçülerden biri kötü gittiği dönemde diğerleri dengeleyebilir.",
    ),
    "dip": (
        "Dip avcılığı",
        "Son 12 ayda en çok düşen 20 hisse (son ay hariç)",
        "Çok düşeni toplama fikrinin sınaması. Momentumun tam tersidir.",
    ),
}
# Verisi pipeline'dan henüz gelmemişse sayfada hiç gösterilmeyen stratejiler
OPTIONAL = {"fskor"}

_COMMON = """
  px AS (
    SELECT symbol AS k, date::DATE AS d, adj_close AS p, close AS c,
           coalesce(traded_value, 0) AS tv,
           ln(adj_close / lag(adj_close) OVER (PARTITION BY symbol ORDER BY date)) AS lr
    FROM bist_prices WHERE adj_close > 0 AND date IS NOT NULL
  ),
  mon AS (
    SELECT k, date_trunc('month', d)::DATE AS m, sum(tv) AS tv, max_by(p, d) AS p_end,
           max(d) AS d_end, var_samp(lr) FILTER (WHERE abs(lr) < 0.5) AS var_d,
           count(lr) FILTER (WHERE abs(lr) < 0.5) AS nd
    FROM px GROUP BY 1, 2
  ),
  feat AS (
    SELECT k, m, p_end, d_end, tv,
           lag(p_end, 1) OVER w AS p1, lag(p_end, 12) OVER w AS p12, lag(m, 12) OVER w AS m12,
           sum(var_d * nd) OVER w6 / nullif(sum(nd) OVER w6, 0) AS var6, sum(nd) OVER w6 AS nd6,
           d_end >= max(d_end) OVER (PARTITION BY m) - {fresh} AS fresh
    FROM mon
    WINDOW w AS (PARTITION BY k ORDER BY m),
           w6 AS (PARTITION BY k ORDER BY m ROWS BETWEEN 5 PRECEDING AND CURRENT ROW)
  ),
  uni AS (
    -- Ay sonunda işlem görmeyen (askıdaki) hisse o ay evrene girmez: alınamaz
    SELECT *, row_number() OVER (PARTITION BY m ORDER BY tv DESC) AS liq FROM feat WHERE fresh
  ),
  nxt AS (
    -- Her ay için hissenin yeniden işlem gördüğü ilk ay sonu (askıdan dönüş)
    SELECT k, m,
           first_value(CASE WHEN fresh THEN m END IGNORE NULLS) OVER wf AS f_m,
           first_value(CASE WHEN fresh THEN p_end END IGNORE NULLS) OVER wf AS f_p
    FROM feat
    WINDOW wf AS (PARTITION BY k ORDER BY m ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING)
  ),
  {fund}
  sig AS (
    SELECT u.k, u.m, u.p_end,
           CASE WHEN u.m12 = (u.m - INTERVAL 12 MONTH)::DATE AND u.p12 > 0
                THEN u.p1 / u.p12 - 1 END AS mom,
           CASE WHEN u.nd6 >= 100 AND u.var6 > 0 THEN sqrt(u.var6) END AS vol,
           {pb} AS pb, {fs} AS fs
    FROM uni u {fund_join}
    WHERE u.liq <= {universe}
  ),
  ranked AS (
    SELECT *,
           row_number() OVER (PARTITION BY m ORDER BY mom DESC NULLS LAST, k) AS r_mom,
           row_number() OVER (PARTITION BY m ORDER BY mom ASC NULLS LAST, k) AS r_dip,
           row_number() OVER (PARTITION BY m ORDER BY vol ASC NULLS LAST, k) AS r_vol,
           row_number() OVER (PARTITION BY m ORDER BY pb ASC NULLS LAST, k) AS r_pb,
           row_number() OVER (
             PARTITION BY m ORDER BY fs DESC NULLS LAST, pb ASC NULLS LAST, k) AS r_fs,
           count(mom) OVER (PARTITION BY m) AS c_mom,
           count(vol) OVER (PARTITION BY m) AS c_vol,
           count(pb) OVER (PARTITION BY m) AS c_pb,
           count(fs) OVER (PARTITION BY m) AS c_fs
    FROM sig
  ),
  multi AS (
    -- Üç ölçüsü de bilinen hisseler arasında yüzdelik sıraların ortalaması (yüksek olan iyi)
    SELECT k, m, p_end,
           (percent_rank() OVER (PARTITION BY m ORDER BY mom ASC)
            + percent_rank() OVER (PARTITION BY m ORDER BY vol DESC)
            + percent_rank() OVER (PARTITION BY m ORDER BY pb DESC)) / 3 AS comp,
           count(*) OVER (PARTITION BY m) AS c_comp
    FROM sig WHERE mom IS NOT NULL AND vol IS NOT NULL AND pb IS NOT NULL
  ),
  multi_r AS (
    SELECT *, row_number() OVER (PARTITION BY m ORDER BY comp DESC, k) AS r_comp FROM multi
  ),
  picks AS (
    SELECT 'piyasa' AS s, k, m, p_end, NULL::DOUBLE AS score FROM ranked
    UNION ALL
    SELECT 'momentum', k, m, p_end, mom FROM ranked
      WHERE mom IS NOT NULL AND r_mom <= {basket} AND c_mom >= {min_c}
    UNION ALL
    SELECT 'dip', k, m, p_end, mom FROM ranked
      WHERE mom IS NOT NULL AND r_dip <= {basket} AND c_mom >= {min_c}
    UNION ALL
    SELECT 'dusuk_oynaklik', k, m, p_end, vol FROM ranked
      WHERE vol IS NOT NULL AND r_vol <= {basket} AND c_vol >= {min_c}
    UNION ALL
    SELECT 'deger', k, m, p_end, pb FROM ranked
      WHERE pb IS NOT NULL AND r_pb <= {basket} AND c_pb >= {min_c}
    UNION ALL
    SELECT 'fskor', k, m, p_end, fs FROM ranked
      WHERE fs IS NOT NULL AND r_fs <= {basket} AND c_fs >= {min_c}
    UNION ALL
    SELECT 'cok_etkenli', k, m, p_end, comp FROM multi_r
      WHERE r_comp <= {basket} AND c_comp >= {min_c}
  )
"""

# KAP bilançosu: piyasa değeri dönem sonunda kurulur (bilançodaki sermaye × o günün düzeltilmemiş
# fiyatı) ve düzeltilmiş fiyat oranıyla ay sonuna taşınır. Sermaye ile fiyat aynı güne ait
# olmalıdır: dönem sonu ile yayın günü arasındaki bedelsiz artırım ham fiyatı düşürür ama
# bilançodaki sermayeyi değiştirmez; yayın gününün fiyatı kullanılsaydı hisse olduğundan ucuz
# görünürdü. Rapor yine de yalnızca yayımlandıktan sonra kullanılır.
_FUND = """
  rep AS (
    SELECT symbol AS k, publish_ts::DATE AS pub, report_end::DATE AS rend,
           equity_parent AS eq, paid_in_capital AS cap, {fs_cols}
    FROM kap_fundamentals
    WHERE publish_ts IS NOT NULL AND report_end IS NOT NULL
      AND equity_parent > 0 AND paid_in_capital > 0
    QUALIFY row_number() OVER (PARTITION BY symbol, publish_ts::DATE
      ORDER BY (consolidation = 'Konsolide') DESC, report_end DESC) = 1
  ),
  repx AS (
    SELECT r.k, r.pub, r.eq, r.cap * x.c AS mcap_ref, x.p AS p_ref, r.fs, r.fs_n
    FROM rep r ASOF JOIN px x ON r.k = x.k AND r.rend >= x.d
    WHERE x.d >= r.rend - {anchor}
  ),
"""
# Kesin eşitsizlik: ay sonu günü yayımlanan bilanço o günün kapanışında bilinmiyor sayılır
_FUND_JOIN = "ASOF LEFT JOIN repx f ON u.k = f.k AND u.d_end > f.pub"
_PB = (
    "CASE WHEN f.pub >= u.d_end - {stale} AND f.eq > 0 AND f.p_ref > 0 "
    "THEN f.mcap_ref * (u.p_end / f.p_ref) / f.eq END"
)
# F-skoru: dokuz ölçütün tamamı hesaplanabilen, bayatlamamış son rapor
_FS = "CASE WHEN f.pub >= u.d_end - {stale} AND f.fs_n = 9 THEN f.fs END"
_FS_COLS = "f_score::DOUBLE AS fs, f_score_n AS fs_n"
_NO_FS_COLS = "NULL::DOUBLE AS fs, NULL::INTEGER AS fs_n"

MONTHLY_SQL = """
COPY (
  WITH {common},
  held AS (
    -- Olağan durum: hisse izleyen ayın sonunda son fiyatından değerlenir (işlem görmediyse %0).
    SELECT p.s, p.k, (p.m + INTERVAL 1 MONTH)::DATE AS hm, false AS late,
           CASE WHEN a.p_end IS NULL THEN 0
                ELSE least(greatest(a.p_end / p.p_end, 0.1), 10) - 1 END AS r
    FROM picks p LEFT JOIN mon a ON a.k = p.k AND a.m = (p.m + INTERVAL 1 MONTH)::DATE
    WHERE (p.m + INTERVAL 1 MONTH)::DATE <= (SELECT max(m) FROM mon)
    UNION ALL
    -- Askı: izleyen ay sonunda işlem görmeyen hisse satılamaz. İşlem yeniden başladığı ayda
    -- aradaki fark (çoğu kez sert düşüş) o ayın sepetine ek satır olarak yazılır; yoksa
    -- askıdan dönen hissenin zararı hiçbir aya işlenmezdi.
    SELECT p.s, p.k, n.f_m AS hm, true AS late,
           least(greatest(n.f_p / coalesce(a.p_end, p.p_end), 0.1), 10) - 1 AS r
    FROM picks p JOIN nxt n ON n.k = p.k AND n.m = p.m
    LEFT JOIN mon a ON a.k = p.k AND a.m = (p.m + INTERVAL 1 MONTH)::DATE
    WHERE n.f_m > (p.m + INTERVAL 1 MONTH)::DATE
  ),
  agg AS (
    SELECT a.s, a.hm, avg(a.r) AS ret, count(*) AS n,
           avg(CASE WHEN a.late OR b.k IS NOT NULL THEN 0.0 ELSE 1.0 END) AS turnover
    FROM held a LEFT JOIN held b
      ON a.s = b.s AND a.k = b.k AND b.hm = (a.hm - INTERVAL 1 MONTH)::DATE
    GROUP BY 1, 2
  )
  SELECT a.s AS strategy, a.hm AS month, e.d AS month_end, a.ret, a.n, a.turnover
  FROM agg a JOIN (SELECT m, max(d_end) AS d FROM mon GROUP BY 1) e ON e.m = a.hm
  ORDER BY 1, 2
) TO '{out}' (FORMAT parquet)
"""

HOLDINGS_SQL = """
COPY (
  WITH {common}
  SELECT s AS strategy, k AS symbol, m AS month, score FROM picks
  WHERE s <> 'piyasa' AND m = (SELECT max(m) FROM mon)
  ORDER BY 1, score
) TO '{out}' (FORMAT parquet)
"""


def _common() -> str:
    has_fund = db.has("kap_fundamentals")
    # F-skoru sütunları pipeline güncellenince gelir; yoksa strateji hiç kurulmaz
    has_fs = has_fund and {"f_score", "f_score_n"} <= db.columns("kap_fundamentals")
    fund = _FUND.format(anchor=ANCHOR_DAYS, fs_cols=_FS_COLS if has_fs else _NO_FS_COLS)
    return _COMMON.format(
        fresh=FRESH_DAYS,
        fund=fund if has_fund else "",
        fund_join=_FUND_JOIN if has_fund else "",
        pb=_PB.format(stale=STALE_DAYS) if has_fund else "NULL::DOUBLE",
        fs=_FS.format(stale=STALE_DAYS) if has_fund else "NULL::DOUBLE",
        universe=UNIVERSE,
        basket=BASKET,
        min_c=MIN_CANDIDATES,
    )


def build() -> None:
    """Senkron sonrası: aylık strateji getirileri ve güncel sepetler."""
    if not db.has("bist_prices"):
        return
    common = _common()
    for name, sql in (("bt_monthly", MONTHLY_SQL), ("bt_holdings", HOLDINGS_SQL)):
        out = config.DATA_DIR / f"{name}.parquet"
        tmp = config.DATA_DIR / f"{name}.parquet.tmp"
        db.execute(sql.format(common=common, out=tmp.as_posix()))
        tmp.replace(out)
        log.info("türetildi: %s", name)


# ----------------------------------------------------------------- özet ölçüler
def _stats(
    months: list[date],
    rets: list[float],
    cpi: whatif.Curve | None,
    usd: whatif.Curve | None,
    start: date | None = None,
) -> dict[str, Any] | None:
    """Aylık getiri dizisinden bileşik getiri (üç bazda), oynaklık ve en büyük düşüş."""
    if len(rets) < MIN_MONTHS:
        return None
    level, peak, max_dd = 1.0, 1.0, 0.0
    levels = []
    for r in rets:
        level *= 1 + r
        peak = max(peak, level)
        max_dd = min(max_dd, level / peak - 1)
        levels.append(level)
    years = len(rets) / 12
    cagr = level ** (1 / years) - 1
    mean = sum(rets) / len(rets)
    vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)) * math.sqrt(12)
    # Dönemin başı: ilk ayın bir önceki ay sonu
    start = start or whatif.add_months(months[0], -1)
    out: dict[str, Any] = {
        "cagr": cagr,
        "total": level - 1,
        "vol": vol,
        "max_dd": max_dd,
        "years": years,
        "best": max(rets),
        "worst": min(rets),
        "pos": sum(1 for r in rets if r > 0) / len(rets),
        "real": None,
        "usd": None,
    }
    if cpi:
        c0, c1 = cpi.at(start), cpi.at(months[-1])
        if c0 and c1:
            out["real"] = (level / (c1 / c0)) ** (1 / years) - 1
    if usd:
        u0, u1 = usd.at(start), usd.at(months[-1])
        if u0 and u1:
            out["usd"] = (level / (u1 / u0)) ** (1 / years) - 1
    return out


def _tr_short(x: float) -> str:
    """0.2 -> '0,2'; 0.35 -> '0,35' (en az bir, en çok iki ondalık)."""
    text = f"{x:.2f}"
    return (text[:-1] if text.endswith("0") else text).replace(".", ",")


def stale() -> bool:
    """Tablo yok ya da eski sürümle kurulmuş (yeni eklenen bir sepeti içermiyor).

    Bilanço verisi olmayan kurulumda değer ve çok etkenli sepetler hiç oluşmaz; bu eski sayılmaz.
    """
    if not db.has("bt_monthly"):
        return True
    built = {r["strategy"] for r in db.rows("SELECT DISTINCT strategy FROM bt_monthly")}
    if not built:
        return False
    needs_fundamentals = {"deger", "cok_etkenli"}
    if not (set(STRATEGIES) - OPTIONAL - needs_fundamentals) <= built:
        return True
    return "deger" in built and "cok_etkenli" not in built


def page(cost_pct: float = 0.2, start_year: int | None = None) -> dict[str, Any]:
    """Strateji sayfasının verisi. cost_pct: tek yönlü işlem maliyeti (%)."""
    cost_pct = max(0.0, min(cost_pct, 5.0))
    ctx: dict[str, Any] = {
        "ready": False,
        "too_short": False,
        "cost": cost_pct,
        "cost_options": [
            {"v": c, "label": "%" + _tr_short(c)}
            for c in sorted({0.0, 0.1, 0.2, 0.5, 1.0, round(cost_pct, 2)})
        ],
        "strategies": STRATEGIES,
        "basket": BASKET,
        "universe": UNIVERSE,
    }
    if not db.has("bt_monthly"):
        return ctx
    rows = db.rows("SELECT * FROM bt_monthly ORDER BY month")
    if not rows:
        return ctx
    cost = cost_pct / 100
    by: dict[str, dict[date, dict]] = {}
    for r in rows:
        by.setdefault(r["strategy"], {})[r["month_end"]] = r
    base = by.get("piyasa")
    if not base:
        return ctx
    # Yalnızca özet ölçülere yetecek kadar (en az bir yıl) veri bırakan başlangıç yılları
    years_all = [
        y
        for y in sorted({d.year for d in base})
        if sum(1 for d in base if d.year >= y) >= MIN_MONTHS
    ]
    if not years_all:
        ctx["too_short"] = True
        return ctx
    ctx["years"] = years_all
    if start_year in years_all:
        first_year = start_year
    elif start_year and start_year > years_all[-1]:
        first_year = years_all[-1]
    else:
        first_year = years_all[0]
    ctx["start_year"] = first_year
    cpi, usd = curves.cpi(), curves.usd()
    # Her ayın bir önceki ay sonu (piyasa takviminden): çizgiler aynı günlere otursun
    base_days = sorted(base)
    prev_end = dict(zip(base_days[1:], base_days[:-1], strict=True))

    def start_of(d: date) -> date:
        return prev_end.get(d) or whatif.add_months(d, -1)

    table, paths, yearly = [], [], {}
    market_line: dict[date, float] = {}
    # Ortak dönem: her stratejinin kendi verisi başladığı aydan itibaren
    for key, (label, rule, why) in STRATEGIES.items():
        data = by.get(key)
        if not data:
            if key not in OPTIONAL:
                table.append({"key": key, "label": label, "rule": rule, "why": why, "stats": None})
            continue
        months = [d for d in sorted(data) if d.year >= first_year]
        if not months:
            table.append({"key": key, "label": label, "rule": rule, "why": why, "stats": None})
            continue
        gross = [data[d]["ret"] for d in months]
        # İlk ay sepetin tamamı alınır (tek yön); sonraki aylarda değişen pay satılıp yenisi alınır
        net = [
            (1 + data[d]["ret"])
            * (1 - (0 if key == "piyasa" else cost * (1 if i == 0 else 2 * data[d]["turnover"])))
            - 1
            for i, d in enumerate(months)
        ]
        stats = _stats(months, net, cpi, usd, start_of(months[0]))
        gross_stats = _stats(months, gross, cpi, usd, start_of(months[0]))
        mkt = [base[d]["ret"] for d in months if d in base]
        beat = None
        if len(mkt) == len(net):
            beat = sum(1 for a, b in zip(net, mkt, strict=True) if a > b) / len(net)
        turnover = sum(data[d]["turnover"] for d in months[1:]) / max(len(months) - 1, 1)
        table.append(
            {
                "key": key,
                "label": label,
                "rule": rule,
                "why": why,
                "stats": stats,
                "gross": gross_stats,
                "since": months[0],
                "until": months[-1],
                "beat": beat if key != "piyasa" else None,
                "turnover": turnover if key != "piyasa" else None,
                "n": round(sum(data[d]["n"] for d in months) / len(months)),
                "cost_drag": (
                    gross_stats["cagr"] - stats["cagr"] if stats and gross_stats else None
                ),
            }
        )
        if stats:
            # Verisi geç başlayan strateji, o gün piyasanın bulunduğu düzeyden başlar: çizgiler
            # arasındaki fark yalnızca ortak dönemdeki performansı göstersin
            level = market_line.get(start_of(months[0]), 100.0)
            line = {start_of(months[0]): level}
            for d, r in zip(months, net, strict=True):
                level *= 1 + r
                line[d] = level
            if key == "piyasa":
                market_line = line
            paths.append({"key": key, "label": label, "main": key == "piyasa", "line": line})
            # Yıl yıl: getirinin kapsadığı aylar ve aynı ayların enflasyonu
            by_year: dict[int, dict[str, Any]] = {}
            for d, r in zip(months, net, strict=True):
                y = by_year.setdefault(d.year, {"ret": 0.0, "n": 0, "from": start_of(d)})
                y["ret"] = (1 + y["ret"]) * (1 + r) - 1
                y["n"] += 1
                y["to"] = d
            yearly[key] = by_year
    if not paths:
        return ctx

    # Grafik: bütün çizgilerin tarihlerinin birleşimi; her çizgi başladığı günden itibaren dolu
    grid = sorted({d for p in paths for d in p["line"]})
    cpi_end = (cpi.at(grid[-1]) if cpi else None) or 1.0
    chart = {
        "d": grid,
        "f": [cpi_end / (cpi.at(d) or cpi_end) if cpi else None for d in grid],
        "x": [usd.at(d) if usd else None for d in grid],
        "paths": [
            {
                "key": p["key"],
                "label": p["label"],
                "main": p["main"],
                "v": [p["line"].get(d) for d in grid],
            }
            for p in paths
        ],
        "shown": [p["key"] for p in paths],
        "rebase": True,
    }
    # Yıl yıl reel getiri (TÜFE varsa), yoksa nominal
    year_rows = []
    keys = [p["key"] for p in paths]

    def inflation(a: date, b: date) -> float | None:
        c0, c1 = (cpi.at(a), cpi.at(b)) if cpi else (None, None)
        return c1 / c0 - 1 if c0 and c1 else None

    for y in sorted({y for v in yearly.values() for y in v}, reverse=True):
        vals: dict[str, dict[str, Any] | None] = {}
        for k in keys:
            cell = yearly[k].get(y)
            if not cell:
                vals[k] = None
                continue
            infl = inflation(cell["from"], cell["to"])
            vals[k] = {
                "v": (1 + cell["ret"]) / (1 + infl) - 1 if infl is not None else cell["ret"],
                "partial": cell["n"] < 12,
                "n": cell["n"],
            }
        ref = yearly["piyasa"].get(y) if "piyasa" in yearly else None
        year_rows.append(
            {
                "year": y,
                "infl": inflation(ref["from"], ref["to"]) if ref else None,
                "partial": bool(ref and ref["n"] < 12),
                "months": ref["n"] if ref else None,
                "vals": vals,
            }
        )
    holdings: dict[str, list[dict]] = {}
    if db.has("bt_holdings"):
        names = {}
        if db.has("bist_screen"):
            names = {
                r["symbol"]: r["name"] for r in db.rows("SELECT symbol, name FROM bist_screen")
            }
        for r in db.rows("SELECT * FROM bt_holdings ORDER BY strategy, symbol"):
            holdings.setdefault(r["strategy"], []).append({**r, "name": names.get(r["symbol"])})
    ctx.update(
        ready=True,
        table=table,
        chart=chart,
        year_rows=year_rows,
        year_keys=[(k, STRATEGIES[k][0]) for k in keys],
        real_years=cpi is not None,
        holdings=holdings,
        holdings_month=next((h[0]["month"] for h in holdings.values() if h), None),
        last=grid[-1],
    )
    return ctx
