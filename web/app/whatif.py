"""'Ya alsaydım?' senaryoları: geçmişte yapılmış bir yatırımın bugünkü değeri.

Bu modül veritabanına dokunmaz; yalnızca fiyat eğrileri (``Curve``) üzerinde hesap yapar.
Her sonuç üç bazda verilir: nominal TL, TÜFE ile reel TL (bugünün parasıyla) ve dolar.

Kavramlar
- Senaryo bir nakit akışı listesidir (``Flow``): tek seferlik alım ya da aylık düzenli alım.
- Aynı nakit akışı her alternatife (dolar, altın, faiz, piyasa...) uygulanır; böylece
  "aynı para orada olsaydı" sorusu adil biçimde yanıtlanır.
- Yıllık getiri para ağırlıklıdır (XIRR): düzenli alımda her taksitin yatırımda kaldığı süre
  farklı olduğundan basit ortalama yanıltır.

Tarama ve analiz aracıdır, yatırım tavsiyesi değildir.
"""

from __future__ import annotations

import calendar
import math
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

DAYS_PER_YEAR = 365.25


# ----------------------------------------------------------------- tarih yardımcıları
def add_months(d: date, months: int) -> date:
    """Ay ekler; ayın günü yoksa (31 Ocak + 1 ay) ayın son gününe kırpar."""
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    m += 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def add_years(d: date, years: int) -> date:
    return add_months(d, 12 * years)


def month_end(d: date) -> date:
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


# ----------------------------------------------------------------- fiyat eğrisi
class Curve:
    """Tarihe göre sıralı, pozitif değerli seri (TL fiyatı ya da endeks).

    Günlük serilerde bir günün değeri o güne kadarki son kapanıştır. Aylık serilerde
    (``interpolate=True``) iki gözlem arası geometrik olarak aradeğerlenir; böylece ay içi bir
    tarihte yapılan alım, ay sonu değerleriyle tutarlı fiyatlanır.
    """

    __slots__ = ("dates", "values", "interpolate")

    def __init__(self, points: Iterable[tuple[date, float]], interpolate: bool = False) -> None:
        clean: dict[date, float] = {}
        for d, v in points:
            if d is None or v is None:
                continue
            v = float(v)
            if v > 0 and math.isfinite(v):
                clean[d] = v
        self.dates: list[date] = sorted(clean)
        self.values: list[float] = [clean[d] for d in self.dates]
        self.interpolate = interpolate

    def __len__(self) -> int:
        return len(self.dates)

    def __bool__(self) -> bool:
        return bool(self.dates)

    @property
    def first(self) -> date:
        return self.dates[0]

    @property
    def last(self) -> date:
        return self.dates[-1]

    @property
    def last_value(self) -> float:
        return self.values[-1]

    def at(self, d: date) -> float | None:
        """d günündeki değer; seri başlamadan önce None, bittikten sonra son değer."""
        i = bisect_right(self.dates, d) - 1
        if i < 0:
            return None
        if not self.interpolate or i == len(self.dates) - 1 or self.dates[i] == d:
            return self.values[i]
        d0, d1 = self.dates[i], self.dates[i + 1]
        w = (d - d0).days / (d1 - d0).days
        return self.values[i] * (self.values[i + 1] / self.values[i]) ** w

    def trade(self, d: date) -> tuple[date, float] | None:
        """d gününde verilen emrin gerçekleşeceği gün ve fiyat.

        Günlük seride d ya da sonraki ilk işlem günü; seri d'den önce bitmişse son fiyat.
        Seri henüz başlamadıysa None (varlık o tarihte yoktu).
        """
        if not self.dates or d < self.dates[0]:
            return None
        if self.interpolate:
            return d, self.at(d)  # type: ignore[return-value]
        i = bisect_left(self.dates, d)
        if i >= len(self.dates):
            return self.dates[-1], self.values[-1]
        return self.dates[i], self.values[i]

    def window(self, start: date, end: date) -> list[date]:
        return self.dates[bisect_left(self.dates, start) : bisect_right(self.dates, end)]

    def scaled(self, other: Curve) -> Curve:
        """Bu seriyi başka bir serinin aynı günkü değeriyle çarpar (ör. dolar fiyatı × kur)."""
        pts = []
        for d, v in zip(self.dates, self.values, strict=True):
            k = other.at(d)
            if k is not None:
                pts.append((d, v * k))
        return Curve(pts, self.interpolate)


# ----------------------------------------------------------------- nakit akışı
@dataclass(frozen=True)
class Flow:
    day: date
    amount: float  # o günün TL'si


def plan(
    mode: str,
    start: date,
    end: date,
    amount: float,
    cpi: Curve | None = None,
    indexed: bool = True,
) -> list[Flow]:
    """Senaryonun nakit akışları.

    mode='tek': başlangıç günü tek alım. mode='aylik': başlangıçtan bitişe her ay aynı gün.
    ``indexed`` ise aylık tutar bugünün parasıyla sabittir: geçmiş taksitler o günün fiyat
    düzeyine indirilir (2015'in 1.000 TL'si ile bugünün 1.000 TL'si aynı değildir).
    """
    if mode != "aylik":
        return [Flow(start, amount)]
    flows: list[Flow] = []
    base = cpi.last_value if cpi else None
    i = 0
    while True:
        d = add_months(start, i)
        if d > end or (i > 0 and d == end):
            break
        a = amount
        if indexed and cpi and base:
            level = cpi.at(d) or cpi.values[0]
            a = amount * level / base
        flows.append(Flow(d, a))
        i += 1
    return flows


def xirr(cashflows: Sequence[tuple[date, float]]) -> float | None:
    """Para ağırlıklı yıllık getiri. Akışlar: çıkışlar negatif, son değer pozitif.

    Çıkışlar önce, tek giriş sonda olduğu için bugünkü değer faizle tekdüze azalır;
    ikiye bölme yöntemi tek kökü bulur.
    """
    flows = [(d, v) for d, v in cashflows if v]
    if len(flows) < 2:
        return None
    t0 = min(d for d, _ in flows)
    t1 = max(d for d, _ in flows)
    if (t1 - t0).days < 30:
        return None
    if not any(v < 0 for _, v in flows) or not any(v > 0 for _, v in flows):
        return None

    def npv(rate: float) -> float:
        try:
            return sum(v / (1.0 + rate) ** ((d - t0).days / DAYS_PER_YEAR) for d, v in flows)
        except (OverflowError, ZeroDivisionError):
            # Çok uzun dönem ve -%100'e yakın oran: en sondaki (pozitif) değer baskındır
            return math.inf

    lo, hi = -0.999999, 10.0
    while npv(hi) > 0 and hi < 1e6:
        hi *= 10
    if npv(lo) < 0 or npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(mid) > 0:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-10:
            break
    return (lo + hi) / 2


# ----------------------------------------------------------------- benzetim
def simulate(curve: Curve, flows: Sequence[Flow], grid: Sequence[date]) -> list[float | None]:
    """Nakit akışlarını eğride uygular; ızgaranın her günü için portföy değeri (TL).

    Varlık bir akış gününde henüz yoksa sonuç boştur: kıyaslama adil olmaz.
    Emri verilmiş ama seansı bekleyen tutar (ör. cumartesi yatırılan taksit) nakit olarak
    sayılır; yoksa "yatırılan" tutara girip değere girmez ve getiriyi olduğundan düşük gösterir.
    """
    trades: list[tuple[date, date, float, float]] = []  # (gerçekleşme, akış günü, pay, tutar)
    for f in flows:
        t = curve.trade(f.day)
        if t is None:
            return [None] * len(grid)
        trades.append((t[0], f.day, f.amount / t[1], f.amount))
    trades.sort()
    out: list[float | None] = []
    units, k = 0.0, 0
    for d in grid:
        while k < len(trades) and trades[k][0] <= d:
            units += trades[k][2]
            k += 1
        waiting, j = 0.0, k
        while j < len(trades) and trades[j][1] <= d:
            waiting += trades[j][3]
            j += 1
        price = curve.at(d)
        value = (units * price if units and price else 0.0) + waiting
        out.append(value if value else None)
    return out


@dataclass
class Scenario:
    """Bir senaryonun varlıktan bağımsız parçaları (ızgara, yatırılan tutarlar, deflatörler)."""

    flows: list[Flow]
    grid: list[date]
    invested: list[float]  # birikimli nominal TL
    invested_real: list[float]  # birikimli, bitiş gününün TL'siyle
    invested_usd: list[float | None]  # birikimli dolar
    cpi_f: list[float]  # o günün TL'sini bitiş gününün TL'sine çeviren çarpan
    fx: list[float | None]  # USD/TRY
    flow_real: list[float]  # her akışın bitiş günü TL'siyle karşılığı
    flow_usd: list[float | None]  # her akışın dolar karşılığı

    @property
    def start(self) -> date:
        return self.flows[0].day

    @property
    def end(self) -> date:
        return self.grid[-1]


def build(flows: Sequence[Flow], grid: Sequence[date], cpi: Curve, usd: Curve | None) -> Scenario:
    """Izgara günleri için yatırılan tutarları ve çevirme çarpanlarını hazırlar."""
    end = grid[-1]
    cpi_end = cpi.at(end) or cpi.values[0]

    def factor(d: date) -> float:
        return cpi_end / (cpi.at(d) or cpi.values[0])

    fl = sorted(flows, key=lambda f: f.day)
    flow_real = [f.amount * factor(f.day) for f in fl]
    flow_usd: list[float | None] = []
    for f in fl:
        rate = usd.at(f.day) if usd else None
        flow_usd.append(f.amount / rate if rate else None)
    usd_ok = all(u is not None for u in flow_usd)

    inv, inv_r, inv_u = [], [], []
    a = r = u = 0.0
    k = 0
    for d in grid:
        while k < len(fl) and fl[k].day <= d:
            a += fl[k].amount
            r += flow_real[k]
            u += flow_usd[k] or 0.0
            k += 1
        inv.append(a)
        inv_r.append(r)
        inv_u.append(u if usd_ok else None)
    return Scenario(
        flows=list(fl),
        grid=list(grid),
        invested=inv,
        invested_real=inv_r,
        invested_usd=inv_u,
        cpi_f=[factor(d) for d in grid],
        fx=[usd.at(d) if usd else None for d in grid],
        flow_real=flow_real,
        flow_usd=flow_usd,
    )


def outcome(values: Sequence[float | None], sc: Scenario) -> dict[str, Any] | None:
    """Bir varlıktaki sonucun özeti: son değer ve üç bazda toplam ile yıllık getiri."""
    if not values or values[-1] is None:
        return None
    return summary(values[-1], sc)


def summary(final: float, sc: Scenario) -> dict[str, Any]:
    """Bitiş günündeki ``final`` TL değer için üç bazda toplam ve para ağırlıklı yıllık getiri."""
    inv, inv_r, inv_u = sc.invested[-1], sc.invested_real[-1], sc.invested_usd[-1]
    fx_end = sc.fx[-1]
    final_usd = final / fx_end if fx_end else None
    end = sc.end
    years = (end - sc.start).days / DAYS_PER_YEAR
    # Takvim yılıyla: 18.12.2025 → 18.12.2026 tam bir yıldır (365 gün / 365,25 < 1 olsa da)
    annual = end >= add_years(sc.start, 1)
    nom_flows = [(f.day, -f.amount) for f in sc.flows]
    real_flows = [(f.day, -x) for f, x in zip(sc.flows, sc.flow_real, strict=True)]
    usd_flows = [(f.day, -x) for f, x in zip(sc.flows, sc.flow_usd, strict=True) if x]
    return {
        "final": final,
        "final_usd": final_usd,
        "invested": inv,
        "invested_real": inv_r,
        "invested_usd": inv_u,
        "nominal": final / inv - 1 if inv else None,
        "real": final / inv_r - 1 if inv_r else None,
        "usd": final_usd / inv_u - 1 if final_usd and inv_u else None,
        "years": years,
        "nominal_ann": xirr([*nom_flows, (end, final)]) if annual else None,
        "real_ann": xirr([*real_flows, (end, final)]) if annual else None,
        "usd_ann": (
            xirr([*usd_flows, (end, final_usd)]) if annual and final_usd and inv_u else None
        ),
    }


def journey(values: Sequence[float | None], sc: Scenario) -> dict[str, Any] | None:
    """Yolculuk: bugünün parasıyla en kötü ve en iyi an, zararda geçen süre.

    Oran = (o günkü değer, bugünün TL'siyle) / (o güne kadar yatırılan, bugünün TL'siyle).
    1'in altı, o gün satılsaydı satın alma gücü kaybedilmiş olacağı anlamına gelir.
    """
    pts = [
        (d, v * f / r, v)
        for d, v, f, r in zip(sc.grid, values, sc.cpi_f, sc.invested_real, strict=True)
        if v is not None and r > 0
    ]
    if len(pts) < 2:
        return None
    worst = min(pts, key=lambda p: p[1])
    best = max(pts, key=lambda p: p[1])
    under = [p[1] < 1.0 for p in pts]
    longest, run_start, longest_span = 0, None, (None, None)
    for (d, _, _), u in zip(pts, under, strict=True):
        if u and run_start is None:
            run_start = d
        if run_start is not None and (not u or d == pts[-1][0]):
            span = (d - run_start).days
            if span > longest:
                longest, longest_span = span, (run_start, d)
            if not u:
                run_start = None
    return {
        "worst_date": worst[0],
        "worst_real": worst[1] - 1,
        "worst_value": worst[2],
        "best_date": best[0],
        "best_real": best[1] - 1,
        "best_value": best[2],
        "underwater_share": sum(under) / len(under),
        "underwater_days": longest,
        "underwater_from": longest_span[0],
        "underwater_to": longest_span[1],
        "underwater_now": under[-1],
    }


# ----------------------------------------------------------------- kayan pencereler
def _quantile(sorted_vals: Sequence[float], q: float) -> float:
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def rolling(
    curve: Curve,
    cpi: Curve,
    usd: Curve | None,
    horizons: Sequence[int] = (1, 3, 5, 10),
) -> list[dict[str, Any]]:
    """Her ay başında alınıp H yıl tutulsaydı ne olurdu? (tek seferlik alım)

    Tek bir başlangıç tarihinin şansını ayıklar: "hangi gün alınırsa alınsın" dağılımı.
    Getiriler yıllık bileşiktir; reel = TÜFE'den arındırılmış.
    """
    if len(curve) < 2:
        return []
    out = []
    first = curve.first
    start = date(first.year, first.month, 1)
    if start < first:
        start = add_months(start, 1)
    for h in horizons:
        rows = []
        s = start
        while add_years(s, h) <= curve.last:
            e = add_years(s, h)
            t = curve.trade(s)
            p1 = curve.at(e)
            c0, c1 = cpi.at(t[0]) if t else None, cpi.at(e)
            if t and p1 and c0 and c1 and (t[0] - s).days <= 31:
                gross = p1 / t[1]
                real = gross / (c1 / c0)
                row = {
                    "start": s,
                    "nominal": gross ** (1 / h) - 1,
                    "real": real ** (1 / h) - 1,
                    "real_total": real - 1,
                    "usd": None,
                }
                if usd:
                    u0, u1 = usd.at(t[0]), usd.at(e)
                    if u0 and u1:
                        row["usd"] = (gross / (u1 / u0)) ** (1 / h) - 1
                rows.append(row)
            s = add_months(s, 1)
        if len(rows) < 6:
            continue
        reals = sorted(r["real"] for r in rows)
        usds = sorted(r["usd"] for r in rows if r["usd"] is not None)
        worst = min(rows, key=lambda r: r["real"])
        best = max(rows, key=lambda r: r["real"])
        out.append(
            {
                "years": h,
                "n": len(rows),
                "beat_inflation": sum(1 for x in reals if x > 0) / len(reals),
                "beat_usd": sum(1 for x in usds if x > 0) / len(usds) if usds else None,
                "median": _quantile(reals, 0.5),
                "p10": _quantile(reals, 0.1),
                "p90": _quantile(reals, 0.9),
                "worst": worst["real"],
                "worst_total": worst["real_total"],
                "worst_start": worst["start"],
                "best": best["real"],
                "best_total": best["real_total"],
                "best_start": best["start"],
                "median_usd": _quantile(usds, 0.5) if usds else None,
                "median_nominal": _quantile(sorted(r["nominal"] for r in rows), 0.5),
                "series": [[r["start"], r["real"]] for r in rows],
            }
        )
    return out


# ----------------------------------------------------------------- hazır özetler
def lookback(
    curve: Curve,
    cpi: Curve,
    usd: Curve | None,
    alternatives: dict[str, Curve],
    amount: float = 10_000.0,
    years: Sequence[int] = (1, 3, 5, 10, 20),
) -> list[dict[str, Any]]:
    """Hisse sayfası için: N yıl önce ``amount`` TL yatırılsaydı bugün ne olurdu?

    Her satırda aynı paranın alternatiflerdeki bugünkü değeri de yer alır.
    """
    if len(curve) < 2:
        return []
    end = curve.last
    rows = []
    spans: list[tuple[str, date]] = [
        (f"{y} yıl önce", add_years(end, -y)) for y in years if add_years(end, -y) >= curve.first
    ]
    if not spans or spans[-1][1] > curve.first:
        spans.append(("İlk işlem günü", curve.first))
    for label, start in spans:
        flows = [Flow(start, amount)]
        grid = [start, end] if start < end else [end]
        sc = build(flows, grid, cpi, usd)
        res = outcome(simulate(curve, flows, grid), sc)
        if not res:
            continue
        alts = {}
        for key, alt in alternatives.items():
            o = outcome(simulate(alt, flows, grid), sc)
            alts[key] = o["final"] if o else None
        rows.append({"label": label, "start": start, **res, "alts": alts})
    return rows


def thin(n: int, limit: int = 900) -> list[int]:
    """Grafik için en çok ``limit`` noktalık, ilk ve son noktayı koruyan indeks seçimi."""
    if n <= limit:
        return list(range(n))
    step = (n - 1) / (limit - 1)
    idx = sorted({round(i * step) for i in range(limit)})
    if idx[-1] != n - 1:
        idx.append(n - 1)
    return idx
