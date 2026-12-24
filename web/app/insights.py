"""Çıkarımlar: veriden kurallı, rakamlı ve sade Türkçe gözlemler.

Her gözlem yalnızca sitedeki yerel kopyadan hesaplanır, kaynağını ve dönemini söyler.
Veri yoksa o gözlem atlanır (sayfa hiçbir tabloya muhtaç değildir). Cümleler bir durumu
tarif eder; al/sat önerisi içermez. Çıktı tarama sinyalidir, yatırım tavsiyesi değildir.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

from . import backtest, coverage, curves, db
from .turkce import ek

log = logging.getLogger(__name__)

AYLAR = [
    "Ocak",
    "Şubat",
    "Mart",
    "Nisan",
    "Mayıs",
    "Haziran",
    "Temmuz",
    "Ağustos",
    "Eylül",
    "Ekim",
    "Kasım",
    "Aralık",
]

GROUPS = [
    ("veri", "Veri uyarıları"),
    ("para", "Enflasyon, faiz ve dolar"),
    ("varlik", "Hangi varlık enflasyonu yendi?"),
    ("bist", "Borsa İstanbul"),
    ("abd", "ABD borsaları"),
    ("tarama", "Tarama sinyalleri"),
    ("konut", "Konut"),
    ("otomobil", "Otomobil"),
    ("strateji", "Geçmişte hangi kural işe yaradı?"),
]


@dataclass
class Insight:
    group: str
    title: str
    text: str
    metric: str | None = None
    tone: str = "neutral"  # pos | neg | neutral | warn
    basis: str = ""
    link: str | None = None
    items: list[dict[str, Any]] = field(default_factory=list)
    plain: str = ""  # aynı gözlem tek cümlede ve günlük dille; ana sayfada yalnızca bu görünür


# ------------------------------------------------------------------ biçim
def _ok(x: Any) -> bool:
    return x is not None and not (isinstance(x, float) and (math.isnan(x) or math.isinf(x)))


def num(x: float, digits: int = 1) -> str:
    s = f"{abs(x):,.{digits}f}".replace(",", "§").replace(".", ",").replace("§", ".")
    return ("−" if x < 0 and s.strip("0,.") else "") + s


def pct(x: float | None, digits: int = 1, sign: bool = False) -> str:
    """0,123 -> %12,3 ; -0,05 -> −%5,0 ; sign=True ise artıda +%"""
    if not _ok(x):
        return "–"
    v = x * 100
    text = num(abs(v), digits)
    if text.strip("0,") == "":
        return f"%{text}"
    if v < 0:
        return f"−%{text}"
    return f"+%{text}" if sign else f"%{text}"


def ay(d: date) -> str:
    return f"{AYLAR[d.month - 1]} {d.year}"


def gun(d: date) -> str:
    return f"{d.day} {AYLAR[d.month - 1]} {d.year}"


def _tone(x: float | None, warn_below: float | None = None) -> str:
    if not _ok(x):
        return "neutral"
    if warn_below is not None and x < warn_below:
        return "warn"
    return "pos" if x > 0 else "neg" if x < 0 else "neutral"


# ------------------------------------------------------------------ yardımcı seriler
def _cpi_rows() -> list[tuple[date, float]]:
    if not db.has("cpi"):
        return []
    return [
        (r["date"], r["index_level"])
        for r in db.rows("SELECT date::DATE AS date, index_level FROM cpi ORDER BY date")
        if _ok(r["index_level"]) and r["index_level"] > 0
    ]


def _yoy(rows: list[tuple[date, float]], i: int) -> float | None:
    return rows[i][1] / rows[i - 12][1] - 1 if i >= 12 else None


def _cpi_between(a: date, b: date) -> float | None:
    """İki gün arasındaki TÜFE değişimi (son ay tahminle tamamlanmış eğriden)."""
    curve = curves.cpi()
    if not curve:
        return None
    c0, c1 = curve.at(a), curve.at(b)
    return c1 / c0 - 1 if c0 and c1 else None


def _index_points(table: str, col: str = "idx") -> list[tuple[date, float]]:
    if not db.has(table):
        return []
    return [
        (r["date"], r["v"])
        for r in db.rows(
            f"SELECT date::DATE AS date, {col} AS v FROM {table} "
            f"WHERE {col} IS NOT NULL AND {col} > 0 ORDER BY date"
        )
    ]


def _at_or_before(points: list[tuple[date, float]], d: date) -> tuple[date, float] | None:
    best = None
    for p in points:
        if p[0] <= d:
            best = p
        else:
            break
    return best


def _drawdown(points: list[tuple[date, float]]) -> tuple[float, date] | None:
    """Son değerin tüm zamanların zirvesine göre uzaklığı ve zirve günü."""
    if not points:
        return None
    peak_d, peak_v = max(points, key=lambda p: p[1])
    return points[-1][1] / peak_v - 1, peak_d


def _deflate(points: list[tuple[date, float]], curve: Any) -> list[tuple[date, float]]:
    out = []
    for d, v in points:
        level = curve.at(d) if curve else None
        if level:
            out.append((d, v / level))
    return out


# ------------------------------------------------------------------ gözlemler
def inflation() -> list[Insight]:
    rows = _cpi_rows()
    if len(rows) < 16:
        return []
    i = len(rows) - 1
    now, prev3, prev12 = _yoy(rows, i), _yoy(rows, i - 3), _yoy(rows, i - 12)
    if not _ok(now):
        return []
    d = rows[i][0]
    run3 = (rows[i][1] / rows[i - 3][1]) ** 4 - 1
    trend = ""
    if _ok(prev3):
        if now < prev3 - 0.005:
            trend = "Yıllık enflasyon üç aydır geriliyor."
        elif now > prev3 + 0.005:
            trend = "Yıllık enflasyon son üç ayda yükseldi."
        else:
            trend = "Yıllık enflasyon son üç ayda yatay."
    text = f"{ay(d)} itibarıyla TÜFE'nin yıllık artışı {pct(now)}."
    if _ok(prev3) and _ok(prev12):
        text += f" Üç ay önce {pct(prev3)}, bir yıl önce {pct(prev12)} idi. {trend}"
    text += f" Son üç ayın aylık artışları yıla vurulursa {pct(run3)} ediyor; "
    if abs(run3 - now) < 0.01:
        text += "bu, yıllık rakama yakın: gidişat yatay."
    elif run3 < now:
        text += "yıllık rakamın altında, yani enflasyon yavaşlama yönünde."
    else:
        text += "yıllık rakamın üstünde, yani enflasyon hızlanma yönünde."
    out = [
        Insight(
            "para",
            "Enflasyon",
            text,
            metric=pct(now),
            tone="neutral",
            basis=f"TÜFE, {ay(d)} (resmî)",
            link="/varliklar",
            plain=f"Bir yıl önce 100 TL olan alışveriş bugün {num(100 * (1 + now), 0)} TL.",
        )
    ]
    out += real_rate(now, run3, d)
    return out


def real_rate(cpi_yoy: float, run3: float, cpi_month: date) -> list[Insight]:
    if not db.has("policy_rates"):
        return []
    r = db.one(
        "SELECT date::DATE AS date, lending FROM policy_rates WHERE rate_type = 'policy' "
        "AND lending IS NOT NULL ORDER BY date DESC LIMIT 1"
    )
    if not r or not _ok(r["lending"]):
        return []
    policy = r["lending"] / 100
    real = (1 + policy) / (1 + cpi_yoy) - 1
    real_fwd = (1 + policy) / (1 + run3) - 1
    text = (
        f"Politika faizi {pct(policy)} ({gun(r['date'])} kararı). Yıllık enflasyona göre reel faiz "
        f"{pct(real, sign=True)}, son üç ayın yıllıklandırılmış enflasyonuna göre "
        f"{pct(real_fwd, sign=True)}. "
    )
    if real > 0:
        text += (
            "Reel faiz pozitif: TL'de faizde beklemek bu oranlar sürerse enflasyonun üzerinde "
            "getiri sağlar (mevduat faizi ve stopaj farkı ayrıca düşülmeli)."
        )
    else:
        text += "Reel faiz negatif: TL'de faizde beklemek enflasyonun gerisinde kalıyor."
    return [
        Insight(
            "para",
            "Reel faiz",
            text,
            metric=pct(real, sign=True),
            tone=_tone(real),
            basis=f"TCMB politika faizi, TÜFE {ay(cpi_month)}",
            link="/senaryo",
            plain=(
                "Faiz enflasyonun üstünde: parasını faizde tutan şu an alım gücü kazanıyor."
                if real > 0
                else "Faiz enflasyonun altında: parasını faizde tutan alım gücü kaybediyor."
            ),
        )
    ]


def dollar() -> list[Insight]:
    pts = _index_points("usdtry", "mid")
    if len(pts) < 300:
        return []
    last_d, last_v = pts[-1]
    out = []
    for years in (1, 5):
        prior = _at_or_before(pts, last_d - timedelta(days=round(365.25 * years)))
        if not prior or prior[0] < pts[0][0]:
            continue
        chg = last_v / prior[1] - 1
        cpi_chg = _cpi_between(prior[0], last_d)
        if not _ok(cpi_chg):
            continue
        real = (1 + chg) / (1 + cpi_chg) - 1
        span = "son 12 ayda" if years == 1 else f"son {years} yılda"
        text = (
            f"Dolar {span} {pct(chg)} arttı (1 $ = {num(last_v, 2)} TL), TÜFE aynı dönemde "
            f"{pct(cpi_chg)}. Doların enflasyondan arındırılmış değeri {pct(real, sign=True)} "
            "değişti: "
        )
        text += (
            "dolar tutan, enflasyonun gerisinde kaldı (TL reel olarak değer kazandı)."
            if real < 0
            else "dolar tutan, enflasyonun üzerinde getiri elde etti (TL reel olarak değer kaybetti)."
        )
        out.append(
            Insight(
                "para",
                f"Dolar, {span}",
                text + " ABD enflasyonu hesaba katılmadı.",
                metric=pct(real, sign=True),
                tone=_tone(real),
                basis=f"TCMB gösterge kuru, {gun(last_d)}",
                link="/senaryo?v=usd",
                plain=(
                    f"Dolar {span} {pct(chg, 0)} arttı ama fiyatlar {pct(cpi_chg, 0)} arttı: "
                    "dolar tutan geride kaldı."
                    if real < 0
                    else f"Dolar {span} {pct(chg, 0)}, fiyatlar {pct(cpi_chg, 0)} arttı: "
                    "dolar tutan öne geçti."
                ),
            )
        )
    return out


MAX_LAG_MONTHS = 3  # konut endeksi bir iki ay geriden gelir; daha eskisi "son 12 ay" değildir


def months_behind(older: date, newer: date) -> int:
    return (newer.year - older.year) * 12 + newer.month - older.month


def asset_rows(horizon: int) -> list[dict[str, Any]]:
    """Varlık başına en son dolu ay, reel getiriye göre sıralı.

    Yayını duran varlık (TSB kasko listesi 1 Ocak 2027'de duruyor) eski bir yılı "son 12 ay" diye
    ötekilerin yanında göstermesin: en yeni varlıktan MAX_LAG_MONTHS aydan fazla geride kalan elenir.
    """
    rows = db.rows(
        """
        SELECT asset, nominal_try, real_try, usd, month FROM (
          SELECT *, row_number() OVER (PARTITION BY asset ORDER BY month DESC) rn
          FROM asset_returns WHERE horizon = ? AND real_try IS NOT NULL)
        WHERE rn = 1 ORDER BY real_try DESC
        """,
        [horizon],
    )
    newest = max((r["month"] for r in rows), default=None)
    return [r for r in rows if months_behind(r["month"], newest) <= MAX_LAG_MONTHS]


def assets() -> list[Insight]:
    if not db.has("asset_returns"):
        return []
    out = []
    for horizon, label in ((12, "Son 12 ay"), (60, "Son 5 yıl")):
        rows = asset_rows(horizon)
        if len(rows) < 3:
            continue
        beat = [r for r in rows if r["real_try"] > 0]
        best, worst = rows[0], rows[-1]
        per_year = "" if horizon == 12 else " (5 yılda toplam)"
        text = (
            f"{len(rows)} varlıktan {len(beat)} tanesi enflasyonu yendi. En iyi "
            f"{best['asset']}: reel {pct(best['real_try'], sign=True)}{per_year}; en kötü "
            f"{worst['asset']}: reel {pct(worst['real_try'], sign=True)}{per_year}."
        )
        out.append(
            Insight(
                "varlik",
                label,
                text,
                metric=f"{len(beat)} / {len(rows)}",
                tone="neutral",
                basis=f"Ay sonu değerleri, {ay(max(r['month'] for r in rows))}",
                link="/varliklar",
                items=[
                    {
                        "label": r["asset"],
                        "value": pct(r["real_try"], sign=True),
                        "tone": _tone(r["real_try"]),
                    }
                    for r in rows
                ],
                plain=(
                    f"{label}da {len(rows)} seçenekten {len(beat)} tanesi enflasyonu yendi. "
                    f"En iyisi {best['asset']}."
                ),
            )
        )
    return out


def _market(group: str, table: str, name: str, link: str, usd_based: bool) -> list[Insight]:
    pts = _index_points(table)
    if len(pts) < 260:
        return []
    cpi, usd = curves.cpi(), curves.usd()
    last_d = pts[-1][0]
    out = []
    # BIST için dolar bazı, ABD için TL bazı ikinci mercektir
    if usd_based:
        nominal_try = [(d, v * usd.at(d)) for d, v in pts if usd and usd.at(d)]
        dollar_pts = pts
    else:
        nominal_try = pts
        dollar_pts = [(d, v / usd.at(d)) for d, v in pts if usd and usd.at(d)]
    real = _deflate(nominal_try, cpi)
    year_ago = last_d - timedelta(days=365)
    r_real = None
    if real:
        a, b = _at_or_before(real, year_ago), real[-1]
        r_real = b[1] / a[1] - 1 if a else None
    a = _at_or_before(dollar_pts, year_ago) if dollar_pts else None
    r_usd = dollar_pts[-1][1] / a[1] - 1 if a and dollar_pts else None
    dd_real = _drawdown(real)
    dd_usd = _drawdown(dollar_pts)
    if _ok(r_real) or _ok(r_usd):
        text = f"{name} son 12 ayda enflasyon sonrası {pct(r_real, sign=True)}, dolar bazında {pct(r_usd, sign=True)}."
        out.append(
            Insight(
                group,
                "Son 12 ay",
                text,
                metric=pct(r_real, sign=True),
                tone=_tone(r_real),
                basis=f"Eşit ağırlıklı vekil endeks, {gun(last_d)}",
                link=link,
                plain=(
                    f"{name.split(' (')[0]} son bir yılda enflasyonun "
                    f"{'üstünde kazandırdı' if r_real > 0 else 'altında kaldı'}."
                    if _ok(r_real)
                    else ""
                ),
            )
        )
    if dd_real:
        gap, peak = dd_real
        text = (
            f"Enflasyondan arındırılınca {name} en yüksek düzeyini {ay(peak)} ayında gördü; "
            f"bugün o zirvenin {pct(abs(gap)) if gap < -0.0005 else '%0'} "
            f"{'altında' if gap < -0.0005 else 'üzerinde, yeni zirvede'}."
        )
        if dd_usd:
            g2, p2 = dd_usd
            text += f" Dolar bazında zirve {ay(p2)}" + (
                f", bugün {pct(abs(g2))} altında." if g2 < -0.0005 else "; bugün zirvede."
            )
        out.append(
            Insight(
                group,
                "Reel zirveden uzaklık",
                text,
                metric=pct(gap) if gap < -0.0005 else "Zirvede",
                tone="neg" if gap < -0.2 else "neutral",
                basis="Satın alma gücüyle (bugünün TL'si) ve dolarla ölçülen değer",
                link=link,
                plain=(
                    f"Enflasyon hesaba katılınca {name.split(' (')[0]} {ay(peak)} ayındaki en iyi "
                    f"gününden {pct(abs(gap), 0)} aşağıda."
                    if gap < -0.0005
                    else f"Enflasyon hesaba katılsa bile {name.split(' (')[0]} en yüksek noktasında."
                ),
            )
        )
    return out


def bist_market() -> list[Insight]:
    return _market(
        "bist", "bist_ew", "Borsa İstanbul (en çok işlem gören 100 hisse)", "/", usd_based=False
    )


def us_market() -> list[Insight]:
    return _market(
        "abd", "us_ew", "ABD borsası (en çok işlem gören 500 hisse)", "/abd", usd_based=True
    )


def bist_breadth() -> list[Insight]:
    if not db.has("bist_screen"):
        return []
    cols = db.columns("bist_screen")
    out = []
    if {"dist_ma200", "liquid"} <= cols:
        r = db.one(
            "SELECT count(*) AS n, count(*) FILTER (WHERE dist_ma200 > 0) AS above "
            "FROM bist_screen WHERE liquid AND dist_ma200 IS NOT NULL"
        )
        if r and r["n"] >= 20:
            share = r["above"] / r["n"]
            mood = (
                "Yükselişe katılım geniş."
                if share >= 0.6
                else "Katılım zayıf: yükselen az sayıda hisse var."
                if share <= 0.4
                else "Piyasa ikiye bölünmüş durumda."
            )
            out.append(
                Insight(
                    "bist",
                    "Piyasa genişliği",
                    f"Likit {r['n']} hissenin {r['above']} tanesi ({pct(share, 0)}) 200 günlük "
                    f"ortalamasının üzerinde. {mood}",
                    metric=pct(share, 0),
                    tone="pos" if share >= 0.6 else "neg" if share <= 0.4 else "neutral",
                    basis="Düzeltilmiş kapanış, 200 işlem günü ortalaması",
                    link="/bist",
                    plain=(
                        f"Borsa İstanbul'da her 10 hisseden yaklaşık {round(share * 10)} tanesi "
                        "yükseliş yönünde."
                    ),
                )
            )
    if {"ret_12m", "liquid", "trade_date"} <= cols:
        last = db.one("SELECT max(trade_date)::DATE AS d FROM bist_screen")
        inflation_12m = _cpi_between(last["d"] - timedelta(days=365), last["d"]) if last else None
        if _ok(inflation_12m):
            r = db.one(
                "SELECT count(*) AS n, count(*) FILTER (WHERE ret_12m > ?) AS beat "
                "FROM bist_screen WHERE liquid AND ret_12m IS NOT NULL",
                [inflation_12m],
            )
            if r and r["n"] >= 20:
                share = r["beat"] / r["n"]
                out.append(
                    Insight(
                        "bist",
                        "Enflasyonu yenen hisseler",
                        f"Son 12 ayda enflasyon {pct(inflation_12m)}. Likit {r['n']} hisseden "
                        f"{r['beat']} tanesi ({pct(share, 0)}) bunu geçti (temettü ve bedelsizler "
                        "dahil düzeltilmiş fiyatla).",
                        metric=pct(share, 0),
                        tone="pos" if share >= 0.5 else "neg",
                        basis=f"BIST bülteni, {gun(last['d'])}",
                        link="/bist",
                        plain=(
                            f"Son bir yılda her 10 BIST hissesinden yaklaşık {round(share * 10)} "
                            "tanesi enflasyondan fazla kazandırdı."
                        ),
                    )
                )
    return out


def bist_valuation() -> list[Insight]:
    if not db.has("bist_screen") or not {"pe", "pb", "liquid"} <= db.columns("bist_screen"):
        return []
    r = db.one(
        "SELECT count(*) FILTER (WHERE pb > 0) AS n_pb, median(pb) FILTER (WHERE pb > 0) AS pb, "
        "count(*) FILTER (WHERE pe > 0) AS n_pe, median(pe) FILTER (WHERE pe > 0) AS pe, "
        "count(*) FILTER (WHERE pb > 0 AND pb < 1) AS below_book, "
        "count(*) FILTER (WHERE pe <= 0 OR pe IS NULL) AS no_pe "
        "FROM bist_screen WHERE liquid"
    )
    if not r or (r["n_pb"] or 0) < 20:
        return []
    text = (
        f"Bilançosu olan likit hisselerde ortanca PD/DD {num(r['pb'], 2)}"
        + (f", ortanca F/K {num(r['pe'], 1)}" if _ok(r["pe"]) and r["n_pe"] >= 20 else "")
        + f". {r['below_book']} hisse defter değerinin altında işlem görüyor."
        " TMS 29 enflasyon muhasebesi defter değerlerini şişirebildiği için PD/DD'yi sektör içinde"
        " ve geçmişiyle karşılaştırmak daha anlamlıdır."
    )
    return [
        Insight(
            "bist",
            "Değerleme",
            text,
            metric=f"PD/DD {num(r['pb'], 2)}",
            tone="neutral",
            basis=f"{r['n_pb']} likit hisse, son KAP raporları",
            link="/bist",
            plain=(
                f"Ortadaki BIST hissesi, bir yıllık kârının {num(r['pe'], 0)} katına satılıyor."
                if _ok(r["pe"]) and r["n_pe"] >= 20
                else ""
            ),
        )
    ]


def screen() -> list[Insight]:
    if not db.has("opportunities"):
        return []
    out = []
    for market, label, link in (("BIST", "BIST", "/bist"), ("ABD", "ABD", "/abd")):
        rows = db.rows(
            "SELECT * FROM opportunities WHERE market = ? ORDER BY rank LIMIT 5", [market]
        )
        if not rows:
            continue
        base = "/bist/" if market == "BIST" else "/abd/"
        out.append(
            Insight(
                "tarama",
                f"{label}: notu en yüksek beş hisse",
                "Ucuzluk, sağlamlık, büyüme, gidişat ve sakinlik sıralarının ağırlıklı ortalaması. "
                "Bir başlangıç listesidir: her birinin bilançosu ve haberleri ayrıca okunmalı.",
                tone="neutral",
                basis="Tarama skoru (ADR-010)",
                link=link,
                items=[
                    {
                        "label": r["symbol"],
                        "href": base + str(r["symbol"]),
                        "value": num((r.get("composite_score") or 0) * 100, 0),
                        "note": (r.get("reasons") or "")[:140],
                    }
                    for r in rows
                ],
            )
        )
    return out


def housing() -> list[Insight]:
    out = []
    if db.has("konut_kfe") and "chg_12m_real" in db.columns("konut_kfe"):
        tr = db.one(
            "SELECT month::DATE AS month, chg_12m_real, chg_12m_nominal FROM konut_kfe "
            "WHERE region_code = 'TR' AND chg_12m_real IS NOT NULL ORDER BY month DESC LIMIT 1"
        )
        if tr:
            text = (
                f"Türkiye genelinde konut fiyatları 12 ayda nominal {pct(tr.get('chg_12m_nominal'))}, "
                f"enflasyondan arındırınca {pct(tr['chg_12m_real'], sign=True)} değişti."
            )
            regions = db.rows(
                "SELECT region, chg_12m_real FROM konut_kfe WHERE month = ? "
                "AND region_code <> 'TR' AND chg_12m_real IS NOT NULL ORDER BY chg_12m_real DESC",
                [tr["month"]],
            )
            if len(regions) >= 3:
                text += (
                    f" Bölgeler arasında en güçlüsü {regions[0]['region']} "
                    f"({pct(regions[0]['chg_12m_real'], sign=True)}), en zayıfı "
                    f"{regions[-1]['region']} ({pct(regions[-1]['chg_12m_real'], sign=True)})."
                )
            out.append(
                Insight(
                    "konut",
                    "Konut fiyatları (reel)",
                    text,
                    metric=pct(tr["chg_12m_real"], sign=True),
                    tone=_tone(tr["chg_12m_real"]),
                    basis=f"TCMB Konut Fiyat Endeksi, {ay(tr['month'])}",
                    link="/konut",
                    plain=(
                        "Ev fiyatları son bir yılda enflasyondan "
                        f"{'fazla' if tr['chg_12m_real'] > 0 else 'az'} arttı."
                    ),
                )
            )
    if db.has("konut_il") and {"gross_yield", "payback_years"} <= db.columns("konut_il"):
        tr = db.one(
            "SELECT month::DATE AS month, gross_yield, payback_years FROM konut_il "
            "WHERE il_key = 'TR' AND gross_yield IS NOT NULL ORDER BY month DESC LIMIT 1"
        )
        if tr and _ok(tr["gross_yield"]):
            out.append(
                Insight(
                    "konut",
                    "Kira getirisi",
                    f"Türkiye ortalamasında yıllık brüt kira, konut fiyatının {ek(pct(tr['gross_yield']))}; "
                    f"ev kendini yaklaşık {num(tr['payback_years'], 1)} yılda amorti ediyor "
                    "(vergi, bakım ve boş kalınan aylar hariç).",
                    metric=pct(tr["gross_yield"]),
                    tone="neutral",
                    basis=f"TCMB birim fiyat ve kira verileri, {ay(tr['month'])}",
                    link="/konut",
                    plain=f"Bir ev, fiyatını kirayla yaklaşık {num(tr['payback_years'], 0)} yılda çıkarıyor.",
                )
            )
    return out


def cars() -> list[Insight]:
    """Araç değerleri. Liste durduysa çıkarım verilmez: bütün cümleler "son bir yıl" der."""
    out = []
    pts: list[tuple[date, float]] = []
    if db.has("kasko_index"):
        pts = [
            (r["d"], r["v"])
            for r in db.rows(
                "SELECT list_month::DATE AS d, index_value AS v FROM kasko_index "
                "WHERE index_value > 0 ORDER BY 1"
            )
        ]
    published = curves.cpi_published()
    if pts and published and months_behind(pts[-1][0], published) > MAX_LAG_MONTHS:
        return []
    if len(pts) >= 13:
        last_d, last_v = pts[-1]
        prior = _at_or_before(pts, date(last_d.year - 1, last_d.month, 1))
        if prior:
            chg = last_v / prior[1] - 1
            cpi_chg = _cpi_between(prior[0], last_d)
            if _ok(cpi_chg):
                real = (1 + chg) / (1 + cpi_chg) - 1
                out.append(
                    Insight(
                        "otomobil",
                        "İkinci el araç değerleri",
                        f"Aynı model ve model yılı için kasko değerleri 12 ayda nominal {pct(chg)} "
                        f"arttı; enflasyondan arındırınca {pct(real, sign=True)}. "
                        + (
                            "Araçlar satın alma gücünü korudu."
                            if real >= 0
                            else "Araçlar reel olarak değer kaybetti."
                        ),
                        metric=pct(real, sign=True),
                        tone=_tone(real),
                        basis=f"TSB kasko değer listesi, {ay(last_d)}",
                        link="/otomobil",
                        plain=(
                            "İkinci el araçlar son bir yılda enflasyondan "
                            f"{'fazla' if real >= 0 else 'az'} arttı."
                        ),
                    )
                )
    if db.has("kasko_brand_retention"):
        rows = db.rows(
            "SELECT brand, median_real_12m FROM kasko_brand_retention "
            "WHERE median_real_12m IS NOT NULL ORDER BY median_real_12m DESC"
        )
        if len(rows) >= 6:
            top, bottom = rows[:3], rows[-3:]
            out.append(
                Insight(
                    "otomobil",
                    "Değerini en iyi koruyan markalar",
                    "1-5 yaşındaki modellerde 12 aylık reel değişimin ortancası. En iyiler: "
                    + ", ".join(
                        f"{r['brand']} ({pct(r['median_real_12m'], sign=True)})" for r in top
                    )
                    + ". En zayıflar: "
                    + ", ".join(
                        f"{r['brand']} ({pct(r['median_real_12m'], sign=True)})" for r in bottom
                    )
                    + ".",
                    tone="neutral",
                    basis="TSB kasko değerleri, en az 5 modeli olan markalar",
                    link="/otomobil",
                )
            )
    return out


def strategies() -> list[Insight]:
    if not db.has("bt_monthly"):
        return []
    ctx = backtest.page()
    table = [t for t in ctx.get("table") or [] if t.get("stats")]
    market = next((t for t in table if t["key"] == "piyasa"), None)
    if not market or len(table) < 2:
        return []
    m = market["stats"]
    rows = []
    for t in table:
        if t["key"] == "piyasa":
            continue
        s = t["stats"]
        diff = s["cagr"] - m["cagr"] if _ok(s.get("cagr")) and _ok(m.get("cagr")) else None
        rows.append((t, s, diff))
    rows.sort(key=lambda x: x[2] if _ok(x[2]) else -9, reverse=True)
    best = rows[0]
    worse = [t["label"] for t, _, d in rows if _ok(d) and d < 0]
    since = market["since"]
    text = (
        f"{since.year}'den bu yana, %0,2 işlem maliyeti düşülerek: piyasa sepeti yılda reel "
        f"{pct(m.get('real'), sign=True)} getirdi. En başarılı kural "
        f"{best[0]['label'].lower()} oldu: yılda {pct(best[1]['cagr'])} nominal, piyasadan yılda "
        f"{num((best[2] or 0) * 100, 1)} puan {'fazla' if (best[2] or 0) >= 0 else 'az'}."
    )
    if worse:
        text += " Piyasanın gerisinde kalanlar: " + ", ".join(w.lower() for w in worse) + "."
    text += " Geçmişte işe yarayan kural gelecekte işe yaramayabilir."
    return [
        Insight(
            "strateji",
            "Strateji testi özeti",
            text,
            metric=f"{num((best[2] or 0) * 100, 1)} puan",
            tone="neutral",
            basis="Her ay en çok işlem gören 100 BIST hissesi, 20 hisselik eşit paylı sepetler",
            link="/strateji",
            items=[
                {
                    "label": t["label"],
                    "value": pct(s.get("cagr")),
                    "note": f"reel {pct(s.get('real'), sign=True)}, en büyük düşüş {pct(s.get('max_dd'))}",
                }
                for t, s, _ in rows
            ],
        )
    ]


def data_warnings(today: date | None = None) -> list[Insight]:
    rows = {r["name"]: r for r in coverage.compute(today)}
    out = []
    prices = [rows.get("bist_prices"), rows.get("us_prices")]
    stale = [r for r in prices if r and r.get("days_old") is not None and r["days_old"] > 4]
    if stale:
        worst = max(stale, key=lambda r: r["days_old"])
        out.append(
            Insight(
                "veri",
                "Fiyatlar güncel değil",
                f"{worst['label']} en son {gun(worst['last'])} tarihli ({worst['days_old']} gün önce). "
                "Bu sayfadaki hesaplar o güne göredir; veri çekme çalıştırıcısı durumunu Veri "
                "sayfasında görebilirsin.",
                tone="warn",
                link="/veri",
                plain=f"Fiyatlar {worst['days_old']} gün önceki güne ait; veri akışı gecikmiş.",
            )
        )
    fund = rows.get("kap_fundamentals")
    listed = (rows.get("bist_screen") or {}).get("entities") or 0
    if listed and (not fund or (fund.get("entities") or 0) < listed * 0.5):
        have = (fund or {}).get("entities") or 0
        out.append(
            Insight(
                "veri",
                "BIST bilançoları eksik",
                f"{listed} hisseden yalnızca {have} tanesinin KAP bilançosu var. Ucuzluk, sağlamlık ve "
                "büyüme notları bilançosu olmayan hisselerde nötr kabul edilir; KAP geçmişi gece "
                "kademeli olarak dolduruluyor.",
                tone="warn",
                link="/veri",
                plain=(
                    f"{listed} BIST hissesinin {have} tanesinde bilanço var; ötekilerin notu eksik "
                    "bilgiyle hesaplanıyor. Geceleri tamamlanıyor."
                ),
            )
        )
    if db.has("bist_prices") and not db.has("kap_news"):
        out.append(
            Insight(
                "veri",
                "Haber akışı yok",
                "KAP bildirimleri henüz yüklenmedi; sert hareketlerin altında haber görünmez.",
                tone="warn",
                link="/veri",
            )
        )
    return out


BUILDERS: list[Callable[[], list[Insight]]] = [
    data_warnings,
    inflation,
    dollar,
    assets,
    bist_market,
    bist_breadth,
    bist_valuation,
    us_market,
    screen,
    housing,
    cars,
    strategies,
]

_cache: dict[str, Any] = {}


def build() -> list[dict[str, Any]]:
    """Gruplara ayrılmış gözlemler; veri yeniden yüklenene kadar önbellekte."""
    key = f"{db.generation()}:{date.today()}"
    if _cache.get("key") == key:
        return _cache["groups"]
    found: list[Insight] = []
    for builder in BUILDERS:
        try:
            found += builder()
        except Exception:  # bir gözlemin hatası sayfayı düşürmesin
            log.exception("çıkarım: %s", builder.__name__)
    groups = []
    for key_, label in GROUPS:
        items = [asdict(i) for i in found if i.group == key_]
        if items:
            groups.append({"key": key_, "label": label, "items": items})
    _cache.update(key=key, groups=groups)
    return groups


def main() -> None:
    """Sunucuda metin olarak: python -m app.insights"""
    logging.basicConfig(level=logging.WARNING)
    db.reload()
    for g in build():
        print(f"\n== {g['label']}")
        for i in g["items"]:
            metric = f" [{i['metric']}]" if i["metric"] else ""
            print(f"- {i['title']}{metric}: {i['text']}")
            for it in i["items"][:6]:
                print(
                    f"    · {it['label']} {it.get('value') or ''} {it.get('note') or ''}".rstrip()
                )


if __name__ == "__main__":
    main()
