"""Strateji sinyallerinin sitedeki görünümü (ADR-042): yalnızca hazır tablolardan okur.

Derleyici (``build``) ``strat_*.parquet`` ve ``strat_meta.json`` dosyalarını yazar; burada bu
küçük dosyalar değiştirilme zamanına göre önbelleğe alınır. Web isteğinde strateji hesabı
yapılmaz. Claude isabet tablosu da derleyicinin yazdığı önbellekten okunur; önbellek eskiyse
arka planda tazelenir ve istek en çok birkaç saniye bekler.
"""

from __future__ import annotations

import json
import logging
import threading
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pyarrow.parquet as pq

from .. import config
from . import build as B
from . import diagnose, paper
from . import registry as R

log = logging.getLogger(__name__)

NOTE = "Mekanik kural çıktısıdır, tarama sinyalidir; yatırım tavsiyesi değildir. Geçmiş performans geleceği göstermez."
MARKET_LABELS = {"bist": "BIST", "abd": "ABD"}
BENCH_LABELS = {"bist": "BIST eşit ağırlıklı 100 sepeti", "abd": "ABD eşit ağırlıklı 500 sepeti"}
PERIOD_LABELS = {
    "secim": "Seçim dönemi (2005–2023)",
    "test": "Test dönemi (2024 ve sonrası)",
    "son5": "Son 5 yıl",
    "tum": "Tümü",
}
AI_WAIT_SECONDS = 3.0
# Karşılaştırma listesinin sırası: önce kanıtı en güçlü olan
STATUS_ORDER = ("kanit", "zayif", "yaramadi", "yetersiz", "veri_yok", "beklemede", "ileriye")
IST = ZoneInfo("Europe/Istanbul")

_lock = threading.Lock()
_cache: dict[str, tuple[tuple, Any]] = {}


# ------------------------------------------------------------------ okuma
def _stamp(path: Path) -> tuple | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _cached(name: str, path: Path, load) -> Any:  # type: ignore[no-untyped-def]
    stamp = _stamp(path)
    if stamp is None:
        return None
    with _lock:
        hit = _cache.get(name)
        if hit and hit[0] == stamp:
            return hit[1]
    try:
        value = load(path)
    except Exception:
        log.exception("strateji tablosu okunamadı: %s", path.name)
        return None
    with _lock:
        _cache[name] = (stamp, value)
    return value


def _table(name: str) -> list[dict[str, Any]]:
    def load(p: Path) -> list[dict[str, Any]]:
        t = pq.read_table(p)
        return [] if t.column_names == ["_bos"] else t.to_pylist()

    return _cached(name, config.DATA_DIR / f"{name}.parquet", load) or []


def meta() -> dict[str, Any]:
    def load(p: Path) -> dict[str, Any]:
        return json.loads(p.read_text(encoding="utf-8"))

    return _cached("meta", config.DATA_DIR / B.META, load) or {}


def _index(name: str, keys: tuple[str, ...]) -> dict[tuple, dict[str, Any]]:
    rows = _table(name)
    stamp = _stamp(config.DATA_DIR / f"{name}.parquet")
    ck = f"idx:{name}:{','.join(keys)}"
    with _lock:
        hit = _cache.get(ck)
        if hit and hit[0] == stamp:
            return hit[1]
    idx = {tuple(r.get(k) for k in keys): r for r in rows}
    with _lock:
        _cache[ck] = (stamp, idx)
    return idx


def _status() -> dict[tuple[str, str], str]:
    return {(r["strategy"], r["market"]): r["status"] for r in meta().get("status", [])}


def status_of(key: str, market: str) -> str:
    s = R.STRATEGIES[key]
    if not s.backtest:
        return "ileriye"
    if s.fundamentals and not R.FUNDAMENTALS:
        return "beklemede"
    available = (meta().get("available") or {}).get(market)
    if available is not None and key not in available:
        return "veri_yok"  # ör. bilanço tablosunda gerekli sütunlar yok
    return _status().get((key, market), "yetersiz")


def _coverage() -> dict[tuple[str, str], dict[str, Any]]:
    return {(r["strategy"], r["market"]): r for r in meta().get("coverage", [])}


def why_none(key: str, market: str) -> str:
    """Bir hissede sinyal yoksa nedeni: strateji o pazarda hiç üretmiyorsa onun nedeni."""
    c = _coverage().get((key, market)) or {}
    if c.get("reason") and not c.get("latest"):
        return c["reason"]
    return diagnose.STOCK_REASON.get(key, "")


def _ts(text: str | None) -> datetime | None:
    """ISO zaman (UTC) -> İstanbul saati."""
    try:
        dt = datetime.fromisoformat(text) if text else None
    except ValueError:
        return None
    if dt is None:
        return None
    return dt.astimezone(IST) if dt.tzinfo else dt


def _day(x: Any) -> date | None:
    if isinstance(x, date):
        return x
    try:
        return date.fromisoformat(str(x)[:10]) if x else None
    except ValueError:
        return None


def _bars(rows: list[dict[str, Any]], key: str) -> None:
    """Ortalama farkı aynı ölçekte gösteren çubuk: satırların en büyüğü tam boy."""
    vals = [abs((r.get(key) or {}).get("avg") or 0.0) for r in rows]
    top = max(vals, default=0.0)
    for r, v in zip(rows, vals, strict=True):
        r["bar"] = round(v / top, 3) if top else 0.0


# ------------------------------------------------------------------ açıklama
def _pct(x: float | None, digits: int = 1, plus: bool = False) -> str:
    if x is None:
        return "–"
    v = x * 100
    body = f"{abs(v):.{digits}f}".replace(".", ",")
    if not body.strip("0,"):  # yuvarlanınca sıfır: işaretsiz
        return f"%{body}"
    return f"−%{body}" if v < 0 else f"{'+' if plus else ''}%{body}"


def explain(key: str, row: dict[str, Any] | None) -> str:
    """Sinyalin dayandığı sayı (kısa)."""
    if not row:
        return ""
    sc, x2, xd = row.get("score"), row.get("x2"), _day(row.get("xd"))
    if key == "trend" and sc is not None:
        return f"200 gün ortalamasına göre {_pct(sc)}, 3 ay getirisi {_pct(x2)}"
    if key == "tsmom" and sc is not None:
        return f"12 ay getirisi risksizden {_pct(abs(sc))} {'fazla' if sc >= 0 else 'eksik'}"
    if key == "momentum" and sc is not None:
        return f"12-1 ay getirisi {_pct(x2)}, oynaklığa göre puan {sc:.2f}".replace(".", ",")
    if key == "dusuk_oynaklik" and sc is not None:
        return f"yıllık oynaklık {_pct(sc, 0)}"
    if key == "karlilik" and sc is not None:
        return f"brüt kâr / varlıklar {_pct(sc)}" + (f" (rapor {xd:%d.%m.%Y})" if xd else "")
    if key == "bilanco_kaymasi" and sc is not None:
        z = f"{sc:+.1f}".replace(".", ",")
        return f"bilanço tepkisi z = {z}" + (f", {xd:%d.%m.%Y} gününden" if xd else "")
    if key == "rsi" and sc is not None:
        return f"RSI {sc:.0f}"
    if key == "haber_llm" and sc is not None:
        text = f"haber puanı {sc:+.2f}".replace(".", ",")
        if xd:
            text += f" (ilk işlem günü {xd:%d.%m.%Y})"
        reason = str(row.get("reason") or "").strip()
        return f"{text}: {reason}" if reason else text
    return ""


def record_text(k: dict[str, Any] | None, side: str) -> str:
    """'Son 5 yılda AL sinyallerinin 15 işlem günlük pencerelerin %X'inde haklı, ...'."""
    if not k or not k.get("n"):
        return "Karnesi için yeterli sinyal yok."
    who = {"AL": "AL sinyalleri", "SAT": "SAT sinyalleri"}.get(side, "AL ve SAT sinyalleri")
    hit = round((k.get("hit") or 0) * 100)
    n = f"{k['n']:,}".replace(",", ".")
    return (
        f"Son 5 yılda {who} {R.PRIMARY_H} işlem günlük pencerelerin {locative(hit)} haklı; "
        f"ortalama fazla getiri {_pct(k.get('avg'), 2, plus=True)}; {n} sinyal."
    )


def locative(n: int) -> str:
    """Yüzdeye iyelik + bulunma eki: %40'ında, %50'sinde, %100'ünde."""
    from .. import turkce

    poss = turkce.ek(f"%{n}").split("'", 1)[1]  # ı, si, ü, i ...
    vowels = [c for c in poss if c in "aeıioöuü"]
    back = bool(vowels) and vowels[-1] in "aıou"
    return f"%{n}'{poss}n{'da' if back else 'de'}"


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " ve " + names[-1]


def verdict(market: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Karşılaştırma sayfasının başındaki tek cümlelik sonuç ve durum sayıları."""
    where = {"bist": "BIST'te", "abd": "ABD'de"}[market]
    by: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        by[r["status"]].append(r["name"])
    if by["kanit"]:
        n = len(by["kanit"])
        title = f"{where} {n} kural geçmişte kanıt eşiğini geçti"
        text = f"{_names(by['kanit'])}. Yine de geçmiş sonuç gelecek için söz vermez."
    elif by["zayif"]:
        title = f"{where} hiçbir kural kanıt eşiğini geçemedi"
        text = (
            f"En yakını: {_names(by['zayif'])}. Ortalama farkı artı, ama bu kadarı şansla da "
            "çıkabilir."
        )
    elif by["yaramadi"]:
        title = f"{where} hiçbir kural işe yaradığını gösteremedi"
        text = "Test edilen kurallar maliyetten sonra piyasayı anlamlı bir farkla geçemedi."
    else:
        title = f"{where} karar için henüz yeterli veri yok"
        text = "Eksik verinin nedeni her kuralın satırında yazıyor."
    counts = [
        {"key": k, "label": R.STATUS[k][0], "tone": R.STATUS[k][1], "n": len(by[k])}
        for k in STATUS_ORDER
        if by[k]
    ]
    return {"title": title, "text": text, "counts": counts}


def card_summary(rows: list[dict[str, Any]]) -> str:
    """Hisse kartının başındaki cümle: bugünkü AL/SAT sinyallerinin geçmişi ne kadar güçlü."""
    active = [r for r in rows if r["signal"] in ("AL", "SAT")]
    if not active:
        return "Bugün AL ya da SAT diyen kural yok."
    strong = [r["name"] for r in active if r["status"] == "kanit"]
    weak = [r["name"] for r in active if r["status"] == "zayif"]
    if strong:
        return f"Geçmiş kanıtı güçlü olan: {_names(strong)}."
    if weak:
        return f"AL ya da SAT diyenlerin hiçbirinin kanıtı güçlü değil; en yakını {_names(weak)}."
    return "AL ya da SAT diyen kuralların hiçbiri geçmişte işe yaradığını gösteremedi."


# ------------------------------------------------------------------ hisse kartı
def _card(market: str, symbol: str) -> dict[str, Any]:
    """Hisse sayfasındaki "Strateji sinyalleri" kartının verisi."""
    m = meta()
    out: dict[str, Any] = {
        "market": market,
        "symbol": symbol,
        "ready": bool(m) and not m.get("error") and market in (m.get("markets") or []),
        "built_at": _ts(m.get("built_at")),
        "data_day": _day((m.get("latest") or {}).get(market)),
        "note": NOTE,
        "h": R.PRIMARY_H,
        "bench": BENCH_LABELS[market],
        "rows": [],
    }
    if not out["ready"]:
        return out
    latest = _index("strat_latest", ("strategy", "market", "symbol"))
    karne = _index("strat_karne", ("strategy", "market", "h", "side", "period"))
    stock = _index("strat_stock", ("strategy", "market", "symbol", "period"))
    live = _index("strat_paper_karne", ("strategy", "market", "freq", "h", "side"))
    news = _index(B.NEWS, ("strategy", "market", "symbol"))  # haber_llm (app.news_llm)
    in_uni = None
    for key, st in R.STRATEGIES.items():
        if market not in st.markets:
            continue
        sig = (news if key == "haber_llm" else latest).get((key, market, symbol))
        if key == "haber_llm" and not sig:
            continue
        status = status_of(key, market)
        signal = sig["signal"] if sig else None
        side = signal if signal in ("AL", "SAT") else "ALL"
        k = karne.get((key, market, R.PRIMARY_H, side, "son5"))
        own = stock.get((key, market, symbol, "son5"))
        lv = live.get((key, market, "gunluk", R.PRIMARY_H, "ALL"))
        if sig and in_uni is None:
            in_uni = bool(sig.get("in_universe"))
        out["rows"].append(
            {
                "key": key,
                "name": st.name,
                "short": st.short,
                "rule": st.rule,
                "signal": signal,
                "tone": R.TONES.get(signal or "", ""),
                "why": explain(key, sig) if sig else why_none(key, market),
                "meaning": (st.al if signal == "AL" else st.sat if signal == "SAT" else ""),
                "status": status,
                "status_label": R.STATUS[status][0],
                "status_tone": R.STATUS[status][1],
                "record": record_text(k, side) if st.backtest else st.evidence,
                "k": k,
                "own": own,
                "live": lv,
                "date": _day(sig.get("date")) if sig else None,
            }
        )
    out["in_universe"] = in_uni
    # Sinyal verenler listelenir; vermeyenler nedenleriyle altta kısa bir satırdır
    out["active"] = [r for r in out["rows"] if r["signal"]]
    out["silent"] = [r for r in out["rows"] if not r["signal"]]
    _bars(out["active"], "k")
    out["summary"] = card_summary(out["rows"])
    out["counts"] = {s: sum(1 for r in out["rows"] if r["signal"] == s) for s in R.SIGNALS}
    return out


# ------------------------------------------------------------------ portföy kartı
def _portfolio_card(holdings: list[tuple[str, str]]) -> dict[str, Any]:
    """Portföydeki her hisse için stratejilerin güncel sinyali (tablo)."""
    m = meta()
    out: dict[str, Any] = {
        "ready": bool(m) and not m.get("error"),
        "built_at": _ts(m.get("built_at")),
        "note": NOTE,
        "rows": [],
        "strategies": [],
    }
    if not out["ready"] or not holdings:
        return out
    latest = _index("strat_latest", ("strategy", "market", "symbol"))
    news = _index(B.NEWS, ("strategy", "market", "symbol"))
    keys = [
        k for k, s in R.STRATEGIES.items() if s.backtest and (not s.fundamentals or R.FUNDAMENTALS)
    ]
    # Haber puanı geçmişte test edilmez; puanlayıcı açıkken ya da geçerli bir haber sinyali varken
    # sütun olarak eklenir (durumu "Yalnızca ileriye dönük", kanıtlı oy sayısına girmez)
    if "haber_llm" in R.STRATEGIES and (
        config.NEWS_LLM_ENABLED or any(("haber_llm", m, s) in news for m, s in holdings)
    ):
        keys.append("haber_llm")
    out["strategies"] = [
        {"key": k, "short": R.STRATEGIES[k].short, "name": R.STRATEGIES[k].name} for k in keys
    ]
    for market, symbol in holdings:
        cells = []
        for k in keys:
            sig = (news if k == "haber_llm" else latest).get((k, market, symbol))
            ok = market in R.STRATEGIES[k].markets
            st = status_of(k, market) if ok else None
            cells.append(
                {
                    "key": k,
                    "signal": sig["signal"] if sig else None,
                    "tone": R.TONES.get(sig["signal"], "") if sig else "",
                    "why": explain(k, sig) if sig else why_none(k, market),
                    "na": not ok,
                    "status": st,
                    "status_label": R.STATUS[st][0] if st else "",
                }
            )
        sigs = [c["signal"] for c in cells if c["signal"]]
        # Kanıtı olan (kanıt var / zayıf) stratejilerin oyu ayrıca sayılır
        backed = [c["signal"] for c in cells if c["signal"] and c["status"] in ("kanit", "zayif")]
        out["rows"].append(
            {
                "market": market,
                "symbol": symbol,
                "href": f"/{market}/{symbol}#strateji",
                "cells": cells,
                "al": sigs.count("AL"),
                "sat": sigs.count("SAT"),
                "backed_al": backed.count("AL"),
                "backed_sat": backed.count("SAT"),
            }
        )
    return out


def card(market: str, symbol: str) -> dict[str, Any] | None:
    """Hisse kartı; bir hata hisse sayfasını bozmaz (kart gizlenir)."""
    try:
        return _card(market, symbol)
    except Exception:
        log.exception("strateji kartı: %s %s", market, symbol)
        return None


def portfolio_card(holdings: list[tuple[str, str]]) -> dict[str, Any] | None:
    try:
        return _portfolio_card(holdings)
    except Exception:
        log.exception("portföy strateji kartı")
        return None


# ------------------------------------------------------------------ karşılaştırma sayfası
def compare(
    market: str = "bist", h: int = R.PRIMARY_H, period: str = "secim", freq: str = "gunluk"
) -> dict[str, Any]:
    m = meta()
    market = market if market in R.MARKETS else "bist"
    h = h if h in R.HORIZONS else R.PRIMARY_H
    period = period if period in PERIOD_LABELS else "secim"
    freq = freq if freq in paper.FREQS else "gunluk"
    ctx: dict[str, Any] = {
        "ready": bool(m) and market in (m.get("markets") or []),
        "error": m.get("error"),
        "market": market,
        "h": h,
        "period": period,
        "freq": freq,
        "markets": MARKET_LABELS,
        "horizons": R.HORIZONS,
        "periods": PERIOD_LABELS,
        "freqs": paper.FREQ_LABELS,
        "primary_h": R.PRIMARY_H,
        "bench": BENCH_LABELS[market],
        "meta": m,
        "built_at": _ts(m.get("built_at")),
        "data_day": _day((m.get("latest") or {}).get(market)),
        "holdout": R.HOLDOUT,
        "step": m.get("step") or R.STEP_DAYS,
        "note": NOTE,
        "cost": R.MARKETS[market].cost,
        "top": R.MARKETS[market].top,
        "trials": m.get("trials"),
        "pbo": (m.get("pbo") or {}).get(market),
        "rules": {
            "t": R.RULE_T,
            "dsr": R.RULE_DSR,
            "weak_t": R.WEAK_T,
            "dates": R.MIN_DATES,
            "signals": R.MIN_SIGNALS,
        },
        "fundamentals": R.FUNDAMENTALS,
    }
    karne = _index("strat_karne", ("strategy", "market", "h", "side", "period"))
    live = _index("strat_paper_karne", ("strategy", "market", "freq", "h", "side"))
    latest = _table("strat_latest") + _table(B.NEWS)
    periods = _index("strat_curve_periods", ("strategy", "market", "period"))
    logged = {
        (r["strategy"], r["market"]): {
            **r,
            "first": _day(r.get("first")),
            "last": _day(r.get("last")),
        }
        for r in ((m.get("paper") or {}).get("logged") or [])
    }
    today: dict[str, dict[str, int]] = defaultdict(lambda: {"AL": 0, "SAT": 0, "BEKLE": 0})
    picks: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in latest:
        if r["market"] != market or not r.get("in_universe"):
            continue
        today[r["strategy"]][r["signal"]] = today[r["strategy"]].get(r["signal"], 0) + 1
        if r["signal"] == "AL":
            picks[r["strategy"]].append(r)
    rows = []
    cover = _coverage()
    for key, st in R.STRATEGIES.items():
        if market not in st.markets:
            continue
        status = status_of(key, market)
        al = karne.get((key, market, h, "AL", period))
        sat = karne.get((key, market, h, "SAT", period))
        both = karne.get((key, market, h, "ALL", period))
        sel = karne.get((key, market, R.PRIMARY_H, "ALL", "secim"))
        # Bugünkü AL'lar: kesitsel stratejide puan sırasıyla, diğerlerinde sembol sırasıyla
        hi = key in ("momentum", "karlilik", "bilanco_kaymasi", "tsmom", "trend", "haber_llm")
        best = sorted(
            picks.get(key, []),
            key=lambda r: -(r.get("score") or 0) if hi else (r.get("score") or 0),
        )[:8]
        rows.append(
            {
                "key": key,
                "name": st.name,
                "rule": st.rule,
                "family": st.family,
                "source": st.source,
                "evidence": st.evidence,
                "backtest": st.backtest,
                "status": status,
                "status_label": R.STATUS[status][0],
                "status_tone": R.STATUS[status][1],
                "reason": (cover.get((key, market)) or {}).get("reason"),
                "all": both,
                "al": al,
                "sat": sat,
                "dsr": (sel or {}).get("dsr"),
                "today": dict(today.get(key, {})),
                "picks": [{"symbol": r["symbol"], "why": explain(key, r)} for r in best],
                "bases": periods.get((key, market, period)),
                "live": {s: live.get((key, market, freq, h, s)) for s in ("ALL", "AL", "SAT")},
                "logged": logged.get((key, market)),
            }
        )
    # Aynı durumdakiler arasında piyasaya göre farkı büyük olan önce
    rows.sort(
        key=lambda r: (STATUS_ORDER.index(r["status"]), -((r["all"] or {}).get("avg") or 0.0))
    )
    _bars(rows, "all")
    ctx["rows"] = rows
    ctx["verdict"] = verdict(market, rows)
    ctx["scored_live"] = any((r["live"]["ALL"] or {}).get("n") for r in rows)
    ctx["chart"] = _chart(market)
    ctx["bench_bases"] = next((r["bases"] for r in rows if r["bases"]), None)
    return ctx


def _chart(market: str) -> dict[str, Any] | None:
    """AL sepetlerinin ve ölçütün birikimli değeri (15 günlük örtüşmeyen pencereler)."""
    rows = [r for r in _table("strat_curves") if r["market"] == market]
    if not rows:
        return None
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by[r["strategy"]].append(r)
    for v in by.values():
        v.sort(key=lambda r: r["d"])
    longest = max(by.values(), key=len)
    start = longest[0]["d_in"]
    grid = sorted({start} | {r["d_out"] for v in by.values() for r in v if r["d_out"]})
    pos = {d: i for i, d in enumerate(grid)}

    def level(seq: list[dict[str, Any]], name: str) -> list[float | None]:
        vals: list[float | None] = [None] * len(grid)
        lvl = 100.0
        first = seq[0]["d_in"]
        if first in pos:
            vals[pos[first]] = lvl
        for r in seq:
            x = r.get(name)
            if x is None or r["d_out"] not in pos:
                continue
            lvl *= 1 + x
            vals[pos[r["d_out"]]] = lvl
        return vals

    paths = [
        {
            "key": "olcut",
            "label": "Ölçüt: " + BENCH_LABELS[market],
            "main": True,
            "v": level(longest, "bench"),
        }
    ]
    for key, seq in by.items():
        paths.append(
            {
                "key": key,
                "label": R.STRATEGIES[key].name + " (AL sepeti)",
                "main": False,
                "v": level(seq, "al"),
            }
        )
    # Ara günleri doldur: çizgi kesilmesin (pencereler zincirli; boşluk yalnızca başlangıç öncesi)
    for p in paths:
        last = None
        for i, v in enumerate(p["v"]):
            if v is None and last is not None:
                p["v"][i] = last
            elif v is not None:
                last = v
    chart: dict[str, Any] = {
        "d": [d.isoformat() for d in grid],
        "paths": paths,
        "shown": [p["key"] for p in paths],
        "rebase": True,
    }
    if market == "bist":
        from .. import curves

        cpi, usd = curves.cpi(), curves.usd()
        end = (cpi.at(grid[-1]) if cpi else None) or 1.0
        chart["f"] = [end / (cpi.at(d) or end) if cpi else None for d in grid]
        chart["x"] = [usd.at(d) if usd else None for d in grid]
    else:
        chart["f"] = [None] * len(grid)
        chart["x"] = [None] * len(grid)
    return chart


# ------------------------------------------------------------------ Claude isabeti (önbellek)
_ai_thread: threading.Thread | None = None


def _ai_load() -> dict[str, Any] | None:
    def load(p: Path) -> dict[str, Any]:
        data = json.loads(p.read_text(encoding="utf-8"))
        for g in (data.get("acc") or {}).get("groups", []):
            for r in g.get("rows", []):
                r["as_of"] = _day(r.get("as_of"))
        acc = data.get("acc") or {}
        if isinstance(acc.get("horizons"), list):
            acc["horizons"] = tuple(acc["horizons"])
        return data

    return _cached("ai_acc", config.DATA_DIR / B.AI_ACC, load)


def ai_accuracy() -> dict[str, Any]:
    """``/strateji`` sayfasındaki Claude isabet tablosu. Önbellek güncelse doğrudan; değilse
    arka planda tazelenir, istek en çok ``AI_WAIT_SECONDS`` bekler, sonra eski sonuçla döner."""
    global _ai_thread
    data = _ai_load()
    if data and data.get("key") == B.ai_key(config.DATA_DIR):
        return data["acc"]
    with _lock:
        if _ai_thread is None or not _ai_thread.is_alive():

            def run() -> None:
                try:
                    B.refresh_ai_accuracy(config.DATA_DIR)
                except Exception:
                    log.exception("Claude isabet önbelleği tazelenemedi")

            _ai_thread = threading.Thread(target=run, name="ai-acc", daemon=True)
            _ai_thread.start()
        thread = _ai_thread
    thread.join(AI_WAIT_SECONDS)
    data = _ai_load() or data
    if data:
        acc = dict(data["acc"])
        acc["stale"] = data.get("key") != B.ai_key(config.DATA_DIR)
        acc["built_at"] = _ts(data.get("built_at"))
        return acc
    return {"groups": [], "n": 0, "horizons": (21, 63), "pending": True}
