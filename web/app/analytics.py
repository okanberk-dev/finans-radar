"""Hisse sayfası analizleri ve senkron sonrası türetilen karşılaştırma endeksleri."""

from __future__ import annotations

import logging
import math
from datetime import date
from typing import Any

from . import config, db

log = logging.getLogger(__name__)

# ----------------------------------------------------------------- karşılaştırma endeksleri
# Eşit ağırlıklı, aylık yeniden dengelenen piyasa vekili. Her ayın evreni, bir önceki ayın en
# yüksek işlem hacimli TOP hissesidir (geleceği görmeden). Ay içinde al-tut: endeks, evrendeki
# hisselerin önceki ay sonuna göre ortalama fiyat oranıdır; aylar zincirlenir. Günlük yeniden
# dengelemenin oynak hisselerde yarattığı yapay getiri böylece önlenir. İşlem görmeyen günlerde
# son fiyat kullanılır; tek bir hissenin ay içi oranı [0,1, 10] aralığına kırpılır (veri hatası).
EW_SQL = """
COPY (
  WITH px AS (
    SELECT {key} AS k, date::DATE AS d, adj_close AS p, coalesce({value}, 0) AS tv
    FROM {table} WHERE adj_close > 0 AND date IS NOT NULL
  ),
  mon AS (
    SELECT k, date_trunc('month', d)::DATE AS m, sum(tv) AS tv, max_by(p, d) AS p_end
    FROM px GROUP BY 1, 2
  ),
  uni AS (
    SELECT k, (m + INTERVAL 1 MONTH)::DATE AS m, p_end AS p0 FROM (
      SELECT *, row_number() OVER (PARTITION BY m ORDER BY tv DESC) AS rn FROM mon
    ) WHERE rn <= {top}
  ),
  days AS (SELECT DISTINCT d, date_trunc('month', d)::DATE AS m FROM px),
  grid AS (SELECT days.d, days.m, uni.k, uni.p0 FROM days JOIN uni USING (m)),
  filled AS (
    SELECT g.d, g.m, least(greatest(x.p / g.p0, 0.1), 10) AS rel
    FROM grid g ASOF LEFT JOIN px x ON g.k = x.k AND g.d >= x.d
  ),
  daily AS (
    SELECT d, m, avg(rel) AS rel, count(rel) AS n FROM filled
    GROUP BY 1, 2 HAVING count(rel) >= {min_n}
  ),
  monthly AS (SELECT m, arg_max(rel, d) AS f FROM daily GROUP BY 1),
  chain AS (
    SELECT m, coalesce(exp(sum(ln(f)) OVER (
      ORDER BY m ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)), 1) AS base
    FROM monthly
  )
  SELECT daily.d AS date, 100 * chain.base * daily.rel AS idx, daily.n AS n
  FROM daily JOIN chain USING (m) ORDER BY 1
) TO '{out}' (FORMAT parquet)
"""

BENCHMARKS = (
    # ad, tablo, anahtar, hacim, evren büyüklüğü, en az hisse
    ("bist_ew", "bist_prices", "symbol", "traded_value", 100, 20),
    ("us_ew", "us_prices", "ticker", "value_traded", 500, 50),
)


def build_derived() -> None:
    for name, table, key, value, top, min_n in BENCHMARKS:
        if not db.has(table):
            continue
        out = config.DATA_DIR / f"{name}.parquet"
        tmp = config.DATA_DIR / f"{name}.parquet.tmp"
        db.execute(
            EW_SQL.format(
                key=key, value=value, table=table, top=top, min_n=min_n, out=tmp.as_posix()
            )
        )
        tmp.replace(out)
        log.info("türetildi: %s", name)


# ----------------------------------------------------------------- yardımcılar
def _ok(x: Any) -> bool:
    return x is not None and not (isinstance(x, float) and (math.isnan(x) or math.isinf(x)))


def _at_or_before(series: list[dict], d: date) -> dict | None:
    """Tarihe göre sıralı seride d gününe kadar olan son satır (ikili arama)."""
    lo, hi = 0, len(series) - 1
    found = None
    while lo <= hi:
        mid = (lo + hi) // 2
        if series[mid]["date"] <= d:
            found = series[mid]
            lo = mid + 1
        else:
            hi = mid - 1
    return found


def _ret(a: dict | None, b: dict | None, key: str) -> float | None:
    if not a or not b:
        return None
    v0, v1 = a.get(key), b.get(key)
    if _ok(v0) and _ok(v1) and v0:
        return v1 / v0 - 1
    return None


# ----------------------------------------------------------------- yıllık getiriler
def yearly_returns(series: list[dict], keys: list[str]) -> list[dict]:
    """Takvim yılı getirileri. İlk yıl (eksik yıl) başlangıç tarihi ile işaretlenir."""
    if not series:
        return []
    last_by_year: dict[int, dict] = {}
    first_by_year: dict[int, dict] = {}
    for row in series:
        y = row["date"].year
        first_by_year.setdefault(y, row)
        last_by_year[y] = row
    out = []
    years = sorted(last_by_year)
    for i, y in enumerate(years):
        prev = last_by_year[years[i - 1]] if i else first_by_year[y]
        row: dict[str, Any] = {"year": y, "partial": i == 0 or y == years[-1]}
        if i == 0:
            row["since"] = first_by_year[y]["date"]
        if y == years[-1]:
            row["until"] = last_by_year[y]["date"]
        for k in keys:
            row[k] = _ret(prev, last_by_year[y], k)
        out.append(row)
    return list(reversed(out))


# ----------------------------------------------------------------- risk özeti
def risk_stats(series: list[dict], key: str) -> dict[str, Any] | None:
    pts = [
        (r["date"], r[key])
        for r in series
        if r.get("date") is not None and _ok(r.get(key)) and r[key] > 0
    ]
    if len(pts) < 30:
        return None
    d0, v0 = pts[0]
    d1, v1 = pts[-1]
    years = (d1 - d0).days / 365.25
    cagr = (v1 / v0) ** (1 / years) - 1 if years >= 1 else None

    # Günlük log getirilerin standart sapması, yıllıklandırılmış (yılda ~250 işlem günü)
    rets = [math.log(b / a) for (_, a), (_, b) in zip(pts, pts[1:], strict=False) if a > 0]
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / max(len(rets) - 1, 1)
    vol = math.sqrt(var) * math.sqrt(250)

    # En büyük düşüş: zirveden dibe
    peak_v, peak_d = pts[0][1], pts[0][0]
    max_dd, dd_peak, dd_trough = 0.0, pts[0][0], pts[0][0]
    for d, v in pts:
        if v > peak_v:
            peak_v, peak_d = v, d
        dd = v / peak_v - 1
        if dd < max_dd:
            max_dd, dd_peak, dd_trough = dd, peak_d, d
    # Toparlanma: dipten sonra eski zirve ilk ne zaman aşıldı
    peak_level = next(v for d, v in pts if d == dd_peak)
    recovered = next((d for d, v in pts if d > dd_trough and v >= peak_level), None)
    current_dd = v1 / max(v for _, v in pts) - 1

    # Aylık getiriler: pozitif ay oranı
    month_last: dict[tuple[int, int], float] = {}
    for d, v in pts:
        month_last[(d.year, d.month)] = v
    mvals = [month_last[k] for k in sorted(month_last)]
    mrets = [b / a - 1 for a, b in zip(mvals, mvals[1:], strict=False)]
    pos_months = sum(1 for r in mrets if r > 0) / len(mrets) if mrets else None

    return {
        "start": d0,
        "end": d1,
        "total": v1 / v0 - 1,
        "cagr": cagr,
        "vol": vol,
        "max_dd": max_dd,
        "dd_peak": dd_peak,
        "dd_trough": dd_trough,
        "recovered": recovered,
        "recovery_days": (recovered - dd_trough).days if recovered else None,
        "current_dd": current_dd,
        "pos_months": pos_months,
        "months": len(mrets),
    }


# ----------------------------------------------------------------- krizler
def crisis_rows(series: list[dict], crises: list[dict], keys: list[str]) -> list[dict]:
    """Her kriz penceresinde hisse ve piyasa getirileri, pencere içi en büyük düşüş."""
    if not series:
        return []
    first, last = series[0]["date"], series[-1]["date"]
    out = []
    for c in crises:
        if c["end"] < first or c["start"] > last:
            continue
        # Başlangıçtan önceki son kapanış -> bitişteki kapanış
        a = _at_or_before(series, date.fromordinal(c["start"].toordinal() - 1))
        b = _at_or_before(series, c["end"])
        if a is None or b is None or a is b:
            continue
        window = [r for r in series if a["date"] <= r["date"] <= b["date"]]
        row: dict[str, Any] = {**c, "from": a["date"], "to": b["date"]}
        for k in keys:
            row[k] = _ret(a, b, k)
        # pencere içi en büyük düşüş (nominal)
        peak, mdd = None, 0.0
        for r in window:
            v = r.get(keys[0])
            if not _ok(v):
                continue
            peak = v if peak is None or v > peak else peak
            mdd = min(mdd, v / peak - 1)
        row["max_dd"] = mdd
        # Sonraki 1 yıl: krizden alım yapan ne kazandı?
        later = _at_or_before(series, date.fromordinal(b["date"].toordinal() + 365))
        row["after_1y"] = _ret(b, later, keys[0]) if later and later is not b else None
        out.append(row)
    return list(reversed(out))


# ----------------------------------------------------------------- değerleme geçmişi
def valuation_history(fundamentals: list[dict], series: list[dict]) -> list[dict]:
    """KAP raporlarının yayın gününde F/K ve PD/DD.

    Borsa İstanbul'da pay başına nominal 1 TL olduğundan pay adedi = ödenmiş sermaye.
    Piyasa değeri dönem sonunda kurulur (bilançodaki sermaye × o günün düzeltilmemiş kapanışı)
    ve düzeltilmiş fiyat oranıyla yayın gününe taşınır: dönem sonu ile yayın günü arasında
    bedelsiz artırım olduysa ham fiyat düşer ama bilançodaki sermaye eskidir; ikisi doğrudan
    çarpılsaydı şirket olduğundan ucuz görünürdü.
    """
    out = []
    for f in fundamentals:
        ts = f.get("publish_ts")
        cap = f.get("paid_in_capital")
        if ts is None or not _ok(cap) or not cap:
            continue
        d = ts.date() if hasattr(ts, "date") else ts
        px = _at_or_before(series, d)
        if px is None or not _ok(px.get("close")):
            continue
        mcap = px["close"] * cap
        end = f.get("report_end")
        ref = _at_or_before(series, end) if end is not None and end < d else None
        if (
            ref is not None
            and (end - ref["date"]).days <= 15
            and _ok(ref.get("close"))
            and _ok(ref.get("adj_close"))
            and _ok(px.get("adj_close"))
            and ref["adj_close"] > 0
        ):
            mcap = ref["close"] * cap * px["adj_close"] / ref["adj_close"]
        ni = f.get("net_income_parent_ann")
        eq = f.get("equity_parent")
        out.append(
            {
                "date": d,
                "report_end": f.get("report_end"),
                "mcap": mcap,
                "pe": mcap / ni if _ok(ni) and ni > 0 else None,
                "pb": mcap / eq if _ok(eq) and eq > 0 else None,
            }
        )
    return out


def median(values: list[float]) -> float | None:
    v = sorted(x for x in values if _ok(x))
    if not v:
        return None
    m = len(v) // 2
    return v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2
