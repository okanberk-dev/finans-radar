"""'Ya alsaydım?' sayfasının ve hisse sayfasındaki özetin verisi.

Hesap ``whatif`` modülündedir; burada yalnızca varlıklar seçilir, senaryo kurulur ve
şablonun beklediği yapıya dökülür.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import urlencode

from . import curves, whatif

DEFAULT_ASSET = "bist"
MIN_AMOUNT, MAX_AMOUNT = 1.0, 1e12
# Grafikte baştan açık gelen alternatifler
DEFAULT_SHOWN = ("usd", "altin", "faiz", "bist")
PRESETS = ((1, "1 yıl"), (3, "3 yıl"), (5, "5 yıl"), (10, "10 yıl"), (20, "20 yıl"))
# Eğri bittikten sonra son değerinde donar: yayını duran varlık (TSB kasko listesi, 2027) bugünkü
# değermiş gibi kıyaslanmasın. Konut endeksi iki üç ay geriden geldiği için pay bırakılır.
MAX_ALT_LAG_DAYS = 120


def parse_date(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text.strip()) if text and text.strip() else None
    except ValueError:
        return None


def parse_amount(text: str | None, default: float) -> float:
    """'10.000', '10000', '2.500,50' -> sayı (Türkçe yazım)."""
    if not text or not str(text).strip():
        return default
    s = str(text).strip().replace(" ", "").replace("₺", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") >= 1 and all(len(p) == 3 for p in s.split(".")[1:]):
        s = s.replace(".", "")  # binlik ayırıcı
    try:
        v = float(s)
    except ValueError:
        return default
    return min(max(v, MIN_AMOUNT), MAX_AMOUNT) if v == v else default


def _pick(v: str, h: str) -> tuple[curves.Asset | None, str | None]:
    """Seçilen varlık; sembol kutusu doluysa önceliklidir."""
    if h.strip():
        asset = curves.find_symbol(h)
        if asset is None:
            return None, f"“{h.strip().upper()}” sembolü fiyat verisinde bulunamadı."
        return asset, None
    asset = curves.resolve(v or DEFAULT_ASSET)
    if asset is None and v and v != DEFAULT_ASSET:
        return None, "Seçilen varlığın verisi henüz yok."
    return asset, None


def _fine_grid(curve: whatif.Curve, start: date, end: date) -> list[date]:
    """Yolculuk ölçüleri için: varlığın kendi gözlem günleri (aylık seride takvim günleri)."""
    if curve.interpolate:
        return curves.calendar_grid(start, end, limit=4000)
    grid = curve.window(start, end)
    if not grid or grid[-1] != end:
        grid.append(end)
    return grid


def page(
    v: str = "",
    h: str = "",
    t: str = "",
    bitis: str = "",
    tutar: str = "",
    mod: str = "tek",
    endeksli: bool = True,
) -> dict[str, Any]:
    mod = "aylik" if mod == "aylik" else "tek"
    ctx: dict[str, Any] = {
        "classes": [a for a in curves.CLASSES if curves.class_curve(a.key)],
        "presets": PRESETS,
        "mod": mod,
        "endeksli": endeksli,
        "error": None,
        "result": None,
        "form": {"v": v or DEFAULT_ASSET, "h": h.strip().upper(), "t": t, "tutar": tutar},
    }
    cpi, usd = curves.cpi(), curves.usd()
    if cpi is None:
        ctx["error"] = "Enflasyon verisi henüz senkronlanmadı; senaryo hesaplanamıyor."
        return ctx
    asset, err = _pick(v, h)
    if asset is None:
        ctx["error"] = err or "Fiyat verisi henüz senkronlanmadı."
        return ctx
    ctx["asset"] = asset
    ctx["form"]["v"] = asset.key if asset.kind == "class" else ctx["form"]["v"]
    if asset.kind != "class":
        ctx["form"]["h"] = asset.label

    curve = asset.curve
    base = {"v": asset.key, "mod": mod}
    if tutar.strip():
        base["tutar"] = tutar.strip()
    if not endeksli:
        base["sabit"] = "1"
    ctx["qs"] = urlencode(base)
    ctx["quick"] = [
        (label, whatif.add_years(curve.last, -y))
        for y, label in PRESETS
        if whatif.add_years(curve.last, -y) > curve.first
    ] + [("En baştan", curve.first)]
    end = min(parse_date(bitis) or curve.last, curve.last)
    start = parse_date(t) or whatif.add_years(end, -5)
    clamped = start < curve.first
    start = max(start, curve.first)
    if start >= end:
        ctx["error"] = "Başlangıç tarihi, verinin son gününden önce olmalı."
        return ctx
    amount = parse_amount(tutar, 1_000.0 if mod == "aylik" else 10_000.0)
    flows = whatif.plan(mod, start, end, amount, cpi, endeksli)

    grid = curves.calendar_grid(start, end)
    sc = whatif.build(flows, grid, cpi, usd)
    main_values = whatif.simulate(curve, flows, grid)
    main = whatif.outcome(main_values, sc)
    if main is None:
        ctx["error"] = "Bu tarih aralığı için fiyat verisi yok."
        return ctx

    fine = _fine_grid(curve, start, end)
    sc_fine = whatif.build(flows, fine, cpi, usd)
    trip = whatif.journey(whatif.simulate(curve, flows, fine), sc_fine)

    rows = [{"key": asset.key, "label": asset.label, "main": True, "note": asset.note, **main}]
    paths = [{"key": asset.key, "label": asset.label, "main": True, "v": main_values}]
    skipped = []
    for alt in curves.alternatives(exclude=asset.key):
        if (end - alt.curve.last).days > MAX_ALT_LAG_DAYS:
            skipped.append({"label": alt.label, "last": alt.curve.last})
            continue
        values = whatif.simulate(alt.curve, flows, grid)
        res = whatif.outcome(values, sc)
        if res is None:
            skipped.append({"label": alt.label, "first": alt.curve.first})
            continue
        rows.append({"key": alt.key, "label": alt.label, "main": False, "note": alt.note, **res})
        paths.append({"key": alt.key, "label": alt.label, "main": False, "v": values})
    # İki dayanak: parayı hiç değerlendirmemek ve yalnızca enflasyonu yakalamak
    cash = whatif.summary(sc.invested[-1], sc)
    keep = whatif.summary(sc.invested_real[-1], sc)
    rows.append({"key": "_nakit", "label": "Yastık altı (TL nakit)", "base": True, **cash})
    rows.append({"key": "_tufe", "label": "Enflasyon kadar artsaydı", "base": True, **keep})
    rows.sort(key=lambda r: r["final"], reverse=True)
    for i, r in enumerate(rows, 1):
        r["rank"] = i

    idx = whatif.thin(len(grid))
    ctx["result"] = {
        "start": start,
        "end": end,
        "clamped": clamped,
        "first": curve.first,
        "amount": amount,
        "n_flows": len(flows),
        "first_flow": flows[0].amount,
        "last_flow": flows[-1].amount,
        "main": main,
        "trip": trip,
        "rows": rows,
        "skipped": skipped,
        "rank": next(r["rank"] for r in rows if r.get("main")),
        "options": sum(1 for r in rows if not r.get("base")),
        "option_rank": 1 + sum(1 for r in rows if not r.get("base") and r["final"] > main["final"]),
        "beaten": [
            r
            for r in rows
            if not r.get("main") and not r.get("base") and r["final"] > main["final"]
        ],
        # Doların dolara karşı sonucu anlamsızdır: o sütun boş kalır
        "rolling": [
            {**w, "beat_usd": None if asset.key == "usd" else w["beat_usd"]}
            for w in whatif.rolling(curve, cpi, usd)
        ],
        "cpi_last": curves.cpi_published() or cpi.last,
        "cpi_estimated": (curves.cpi_published() or cpi.last) < cpi.last,
        "chart": {
            "d": [grid[i] for i in idx],
            "f": [sc.cpi_f[i] for i in idx],
            "x": [sc.fx[i] for i in idx],
            "inv": [sc.invested[i] for i in idx],
            "invr": [sc.invested_real[i] for i in idx],
            "invu": [sc.invested_usd[i] for i in idx],
            "paths": [{**p, "v": [p["v"][i] for i in idx]} for p in paths],
            "shown": [k for k in DEFAULT_SHOWN if k != asset.key],
        },
    }
    return ctx


LOOKBACK_ALTS = ("usd", "altin", "faiz")


def lookback(market: str, symbol: str, amount: float = 10_000.0) -> dict[str, Any] | None:
    """Hisse sayfası için: geçmişte ``amount`` TL yatırılsaydı bugün ne olurdu?"""
    cpi = curves.cpi()
    asset = curves.stock(market, symbol)
    if cpi is None or asset is None:
        return None
    bench = "bist" if market == "bist" else "abd"
    alts = {}
    for key in (*LOOKBACK_ALTS, bench):
        c = curves.class_curve(key)
        if c:
            alts[key] = c
    rows = whatif.lookback(asset.curve, cpi, curves.usd(), alts, amount)
    if not rows:
        return None
    return {
        "rows": rows,
        "amount": amount,
        "alts": [(k, curves.BY_KEY[k].label) for k in alts],
        "key": asset.key,
        "end": asset.curve.last,
    }
