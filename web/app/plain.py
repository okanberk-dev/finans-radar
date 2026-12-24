"""Hisse karnesi: finans bilmeyen biri için sade sorular ve cevapları (ADR-044).

Her soru günlük dilde bir hüküm ("Ucuz tarafta"), bir cümle açıklama ve sözlükteki terime
bağlanır. Hükümler sitede zaten olan ölçülerden çıkar, yeni bir skor üretmez: skorlar likit
hisseler arasındaki yüzdelik sıradır, bu yüzden "ucuz" ve "sakin" öteki hisselere göredir.
Tarama sinyalidir, al-sat önerisi değildir.
"""

from __future__ import annotations

import bisect
import math
import re
from datetime import date
from statistics import median
from typing import Any

from . import db, payouts, sectors

LOW, HIGH = 1 / 3, 2 / 3  # yüzdelik sıra üçte birleri
MIN_PEERS = 5  # sektör ortancası bu sayının altında gösterilmez
TRADING_DAYS = 252
LOSS_NOTE = "zarar ediyor"
# Değer skorunun girdileri. Pipeline eksik olanı nötr (0,4) sayar: bilançosu olmayan hissenin skoru
# yalnızca bu dolgudur, "ne ucuz ne pahalı" demek hiç yapılmamış bir kıyası yapılmış gösterir.
VALUE_INPUTS = ("earnings_yield", "book_to_price", "fcf_yield")
ACCOUNTS = (
    *VALUE_INPUTS,
    *("pe", "pb", "roe", "op_margin", "debt_to_equity", "revenue_growth", "revenue_growth_real"),
)
# Borç bu iş kollarında işin kendisidir (mevduat, poliçe); borç/özkaynak kıyası yanıltır
FINANCE_SECTORS = {
    "Banka",
    "Sigorta",
    "Faktoring ve finansal kiralama",
    "Aracı kurum",
    "Finans",
    "Diğer finans",
}

# ABD taramasının uyarı sütunundaki notlar (pipeline `US_*_NOTE`), sade karşılıklarıyla
SPAC_NOTE, FUND_NOTE = "birleşme şirketi (SPAC)", "yatırım fonu"
ADR_NOTE, SHARES_NOTE = "(ADR)", "hisse sayısı bilinmiyor"
CURRENCY_NOTE = re.compile(r"dolar dışında raporluyor \((\w+)\)")
CURRENCIES = {
    "EUR": "avro",
    "GBP": "İngiliz sterlini",
    "CHF": "İsviçre frangı",
    "CAD": "Kanada doları",
    "AUD": "Avustralya doları",
    "CNY": "Çin yuanı",
    "HKD": "Hong Kong doları",
    "TWD": "Tayvan doları",
    "SGD": "Singapur doları",
    "JPY": "Japon yeni",
    "KRW": "Kore wonu",
    "INR": "Hindistan rupisi",
    "BRL": "Brezilya reali",
    "MXN": "Meksika pesosu",
    "ARS": "Arjantin pesosu",
    "ILS": "İsrail şekeli",
    "DKK": "Danimarka kronu",
    "SEK": "İsveç kronu",
    "NOK": "Norveç kronu",
    "ZAR": "Güney Afrika randı",
}

# (etiket, ton, özet cümlesindeki kısa hali)
Verdict = tuple[str, str, str]


def known(x: Any) -> bool:
    return x is not None and not (isinstance(x, float) and (math.isnan(x) or math.isinf(x)))


_ok = known


def _num(x: float, digits: int = 0) -> str:
    return f"{x:,.{digits}f}".replace(",", "§").replace(".", ",").replace("§", ".")


def _pct(x: float, digits: int = 0) -> str:
    return f"%{_num(abs(x) * 100, digits)}"


def _moved(x: float) -> str:
    """0,38 -> '%38 arttı'; -0,1 -> '%10 azaldı'."""
    if abs(x) < 0.005:
        return "neredeyse değişmedi"
    return f"{_pct(x)} {'arttı' if x > 0 else 'azaldı'}"


def _per100(market: str, case: str) -> str:
    """Hisse başına değil, ortakların parası başına: "100 TL'sine", "100 dolarından"."""
    tl, usd = {"e": ("'sine", "ına"), "den": ("'sinden", "ından")}[case]
    return f"100 TL{tl}" if market == "bist" else f"100 dolar{usd}"


def _signed(x: float) -> str:
    return f"{'+' if x > 0 else '−' if x < 0 else ''}{_pct(x)}"


# ------------------------------------------------------------------ hükümler
def value_verdict(score: float | None) -> Verdict | None:
    if not _ok(score):
        return None
    if score >= HIGH:
        return "Ucuz tarafta", "pos", "ucuz tarafta"
    if score < LOW:
        return "Pahalı tarafta", "warn", "pahalı tarafta"
    return "Ne ucuz ne pahalı", "none", ""


def profit_verdict(roe: float | None, rank: float | None, loss: bool = False) -> Verdict | None:
    if loss or (_ok(roe) and roe < 0):
        return "Zarar ediyor", "neg", "zarar ediyor"
    if not _ok(roe) or rank is None:
        return None
    if rank >= HIGH:
        return "İyi kazanıyor", "pos", "iyi kazanıyor"
    if rank < LOW:
        return "Az kazanıyor", "warn", "az kazanıyor"
    return "Orta", "none", ""


def growth_verdict(g: float | None) -> Verdict | None:
    if not _ok(g):
        return None
    if g > 0.10:
        return "Hızlı büyüyor", "pos", "satışları hızlı büyüyor"
    if g > 0.02:
        return "Büyüyor", "pos", "satışları büyüyor"
    if g >= -0.02:
        return "Yerinde sayıyor", "none", ""
    if g >= -0.15:
        return "Küçülüyor", "warn", "satışları küçülüyor"
    return "Hızlı küçülüyor", "neg", "satışları hızlı küçülüyor"


def debt_verdict(d: float | None) -> Verdict | None:
    """d: net borç (borç eksi nakit) / özkaynak."""
    if not _ok(d):
        return None
    if d <= 0:
        return "Nakdi borcundan fazla", "pos", "nakdi borcundan fazla"
    if d <= 0.5:
        return "Borcu az", "pos", "borcu az"
    if d <= 1:
        return "Makul", "none", ""
    if d <= 2:
        return "Yüksek", "warn", "borcu yüksek"
    return "Çok yüksek", "neg", "borcu çok yüksek"


def trend_verdict(r: float | None) -> Verdict | None:
    """r: son 1 yıl; BIST'te enflasyondan arındırılmış, ABD'de dolar getirisi."""
    if not _ok(r):
        return None
    if r > 0.10:
        return "Yükselişte", "pos", "fiyatı yükselişte"
    if r < -0.10:
        return "Düşüşte", "neg", "fiyatı düşüşte"
    return "Yatay", "none", ""


def calm_verdict(score: float | None, vol: float | None = None) -> Verdict | None:
    """score: düşük oynaklık sırası (1 = en sakin); yoksa yıllık oynaklığın kendisi."""
    if not _ok(score):
        if not _ok(vol):
            return None
        score = 1.0 if vol < 0.30 else 0.0 if vol > 0.50 else 0.5
    if score >= HIGH:
        return "Sakin", "pos", "fiyatı sakin"
    if score < LOW:
        return "Çok oynak", "warn", "fiyatı çok oynak"
    return "Orta", "none", ""


def fscore_verdict(f: float | None, n: float | None) -> Verdict | None:
    if not _ok(f) or not _ok(n) or not n:
        return None
    share = f / n
    if share >= 0.75:
        return "Güçleniyor", "pos", "bilançosu güçleniyor"
    if share >= 0.4:
        return "Karışık", "none", ""
    return "Zayıflıyor", "warn", "bilançosu zayıflıyor"


# ------------------------------------------------------------------ kıyas verisi
_cache: dict[str, Any] = {}
_FIELDS = (
    *("name", "sector", "warnings", "liquid", "market_cap", "pe", "pb", "roe", "op_margin"),
    *("composite_score", "value_score", "risk_score", "revenue_growth", "revenue_growth_real"),
    "rank",
    *("ret_12m", "vol_3m", *VALUE_INPUTS),
)


def _universe(market: str) -> dict[str, Any]:
    """Tarama tablosundan bir kez hesaplanan kıyaslar: ROE sıralaması, sektör ortancaları."""
    table, key = ("bist_screen", "symbol") if market == "bist" else ("us_screen", "ticker")
    if not db.has(table):
        return {"roe": [], "sectors": {}, "rows": [], "ranked": 0}
    gen = db.generation()
    hit = _cache.get(market)
    if hit and hit["gen"] == gen:
        return hit
    cols = db.columns(table)
    pick = "".join(f", {c}" for c in _FIELDS if c in cols)
    rows = db.rows(f"SELECT {key} AS symbol{pick} FROM {table}")
    profiles = sectors.bist_profiles() if market == "bist" else {}
    groups: dict[str, list[dict]] = {}
    for r in rows:
        r["sector"] = (
            profiles.get(r["symbol"], sectors.EMPTY).sector
            if market == "bist"
            else sectors.us_label(r.get("sector"))
        )
        if r["sector"]:
            groups.setdefault(r["sector"], []).append(r)
        if r.get("liquid") is False:
            r["composite_score"] = None
    med: dict[str, dict[str, Any]] = {}
    for name, items in groups.items():
        med[name] = {"n": len(items)}
        # ABD'de iş kollarının yarısı zor alınıp satılan çok küçük şirketler: ortancaya katılmaz
        usual = [r for r in items if market == "bist" or r.get("liquid")]
        for f in ("pe", "pb", "roe", "op_margin"):
            vals = [r[f] for r in usual if _ok(r.get(f))]
            med[name][f] = median(vals) if len(vals) >= MIN_PEERS else None
    out = {
        "gen": gen,
        "roe": sorted(r["roe"] for r in rows if _ok(r.get("rank")) and _ok(r.get("roe"))),
        "sectors": med,
        "rows": rows,
        "ranked": sum(1 for r in rows if _ok(r.get("rank"))),
    }
    _cache[market] = out
    return out


def rows(market: str) -> list[dict[str, Any]]:
    """Taramadaki bütün hisseler (sembol, ad, sektör ve karnenin kullandığı ölçüler)."""
    return _universe(market)["rows"]


def roe_rank(market: str, roe: float | None) -> float | None:
    """ROE'nin likit hisseler arasındaki yüzdelik sırası (0-1)."""
    vals = _universe(market)["roe"]
    if not _ok(roe) or len(vals) < MIN_PEERS:
        return None
    return bisect.bisect_left(vals, roe) / max(1, len(vals) - 1)


def is_loss(row: dict[str, Any]) -> bool:
    return LOSS_NOTE in str(row.get("warnings") or "")


def no_business(row: dict[str, Any]) -> str | None:
    """Kendi işi olmayan kayıt: "fund" ya da "spac"; şirket soruları bunlara sorulmaz."""
    warnings = str(row.get("warnings") or "")
    return "spac" if SPAC_NOTE in warnings else "fund" if FUND_NOTE in warnings else None


def value_score(row: dict[str, Any]) -> float | None:
    """Değer skoru; üç girdisinden en az ikisi biliniyorsa (bankada serbest nakit hep boştur)."""
    known = sum(1 for c in VALUE_INPUTS if _ok(row.get(c)))
    return row.get("value_score") if known >= 2 else None


def has_accounts(row: dict[str, Any]) -> bool:
    return any(_ok(row.get(c)) for c in ACCOUNTS)


def drop_filler(row: dict[str, Any]) -> dict[str, Any]:
    """Karşılığı olmayan notlar sayı yerine boş gösterilir: bilançosu olmayan hissenin bilanço
    notları dolgudur; az işlem görenin genel notu yalnızca kendi benzerleri arasındaki sıradır."""
    if not has_accounts(row):
        row.update({c: None for c in ("value_score", "quality_score", "growth_score") if c in row})
    if row.get("liquid") is False:
        row["composite_score"] = None
    return row


def risk_score(row: dict[str, Any]) -> float | None:
    """Sakinlik sırası; az işlem görenler yalnızca kendi aralarında sıralandığı için onlarda None."""
    return row.get("risk_score") if row.get("liquid", True) else None


def growth_of(row: dict[str, Any], market: str) -> float | None:
    return row.get("revenue_growth_real" if market == "bist" else "revenue_growth")


def chips(
    row: dict[str, Any], market: str, inflation: float | None = None, limit: int = 4
) -> list[dict[str, str]]:
    """Liste satırı için kısa etiketler; karneyle aynı eşikler, yalnızca dikkat çeken sonuçlar."""
    kind = no_business(row)
    out = []
    if kind:
        label = "Henüz işi yok (SPAC)" if kind == "spac" else "Yatırım fonu"
        out.append({"label": label, "tone": "none"})
    if row.get("liquid") is False:
        out.append({"label": "Az işlem görüyor", "tone": "none"})
    if kind == "spac":
        return out
    ret = row.get("ret_12m")
    if market == "bist" and _ok(ret) and _ok(inflation):
        ret = (1 + ret) / (1 + inflation) - 1
    roe = row.get("roe")
    found = (
        (value_verdict(value_score(row)), {"pos": "Ucuz", "warn": "Pahalı"}),
        (
            profit_verdict(roe, roe_rank(market, roe), is_loss(row)),
            {"pos": "Kârlı", "warn": "Az kârlı", "neg": "Zarar ediyor"},
        ),
        (
            growth_verdict(growth_of(row, market)),
            {"pos": "Büyüyor", "warn": "Küçülüyor", "neg": "Küçülüyor"},
        ),
        (trend_verdict(ret), {"pos": "Yükselişte", "neg": "Düşüşte"}),
        (
            calm_verdict(risk_score(row), row.get("vol_3m")),
            {"pos": "Sakin", "warn": "Çok oynak"},
        ),
    )
    out += [
        {"label": labels[v[1]], "tone": v[1]}
        for v, labels in (found[3:] if kind else found)
        if v is not None and v[1] in labels
    ]
    return out[:limit]


def holding_labels(
    items: list[tuple[str, str]], inflation: float | None = None, limit: int = 4
) -> dict[tuple[str, str], list[dict[str, str]]]:
    """(pazar, sembol) listesi için etiketler; tarama tablosunda olmayan hisse sözlüğe girmez."""
    want = set(items)
    return {
        (m, r["symbol"]): chips(r, m, inflation, limit)
        for m in {m for m, _ in want}
        for r in _universe(m)["rows"]
        if (m, r["symbol"]) in want
    }


# ------------------------------------------------------------------ karne
def _check(
    key: str, question: str, verdict: Verdict | None, text: str, term: str | None
) -> dict[str, Any] | None:
    if verdict is None:
        return None
    label, tone, short = verdict
    return {
        "key": key,
        "question": question,
        "verdict": label,
        "tone": tone,
        "short": short,
        "text": text,
        "term": term,
    }


def _value(s: dict, market: str, med: dict, sector: str | None) -> dict | None:
    pe, pb, loss = s.get("pe"), s.get("pb"), is_loss(s)
    parts = []
    if _ok(pe) and pe > 0:
        parts.append(f"Hissenin fiyatı, şirketin bir yıllık kârının {_num(pe, 1)} katı.")
        if _ok(med.get("pe")):
            parts.append(f"{sector} şirketlerinde bu sayı genelde {_num(med['pe'], 1)}.")
    elif loss:
        when = "son raporunda zarar yazdığı" if market == "bist" else "son 12 ayda zarar ettiği"
        parts.append(f"Şirket {when} için fiyatı kârıyla kıyaslanamıyor.")
    if not (_ok(pe) and pe > 0) and _ok(pb) and pb > 0:
        parts.append(f"Fiyatı, şirketin defterdeki net varlığının {_num(pb, 1)} katı.")
    if not parts:
        parts.append("Kârına, özkaynağına ve nakit akışına göre öteki hisselerle kıyaslandı.")
    return _check(
        "value", "Ucuz mu, pahalı mı?", value_verdict(value_score(s)), " ".join(parts), "pe"
    )


def _profit(s: dict, market: str, med: dict, sector: str | None) -> dict | None:
    """ABD'de son 12 ayın kârı; BIST'te son raporun (yılbaşından bu yana) bir yıla oranlanmış kârı."""
    roe, unit = s.get("roe"), "TL" if market == "bist" else "dolar"
    bist = market == "bist"
    verdict = profit_verdict(roe, roe_rank(market, roe), is_loss(s))
    if verdict is None:
        return None
    if _ok(roe) and roe >= 0:
        text = (
            f"Ortakların şirketteki her {_per100(market, 'e')} karşılık, "
            f"{'son raporundaki hızıyla ' if bist else ''}yılda {_num(roe * 100)} {unit} kâr "
            f"{'ediyor' if bist else 'etti'}."
        )
        if _ok(med.get("roe")):
            text += f" {sector} şirketlerinde bu genelde {_num(med['roe'] * 100)} {unit}."
    elif _ok(roe):
        lost = f"ortakların her {_per100(market, 'den')}"
        text = (
            f"Son raporundaki hızıyla {lost} yılda {_num(abs(roe) * 100)} {unit} eriyor."
            if bist
            else f"Son 12 ayda {lost} {_num(abs(roe) * 100)} {unit} eridi."
        )
    else:
        text = f"{'Son raporunda' if bist else 'Son 12 ayın toplamında'} kâr değil zarar yazdı."
    return _check("profit", "İyi para kazanıyor mu?", verdict, text, "roe")


def _growth(s: dict, market: str) -> dict | None:
    g = growth_of(s, market)
    if not _ok(g):
        return None
    if market == "bist":
        # KAP raporu yılbaşından bu yanadır (3, 6, 9 ya da 12 ay) ve geçen yılın aynı dönemini de verir
        what = "faaliyet geliri" if s.get("layout") == "bank" else "satışları"
        end = s.get("report_end")
        text = (
            f"Son raporunda {what}, enflasyon düşüldükten sonra, geçen yılın aynı dönemine göre "
            f"{_moved(g)}{f' (dönem sonu {end:%d.%m.%Y})' if isinstance(end, date) else ''}."
        )
    else:
        text = f"Satışları son 12 ayda dolar olarak {_moved(g)}."
    return _check("growth", "Büyüyor mu?", growth_verdict(g), text, "sales_growth")


def _debt(s: dict, market: str, sector: str | None) -> dict | None:
    if s.get("layout") == "bank" or sector in FINANCE_SECTORS:
        return None
    if market == "abd" and not _ok(s.get("lt_debt")):
        return None  # borç kalemi bildirilmemiş: "borcu yok" demek yanlış olur
    d, unit = s.get("debt_to_equity"), "TL" if market == "bist" else "dolar"
    if not _ok(d):
        return None
    if d <= 0:
        text = "Kasasındaki para, bankalara ve tahvil sahiplerine olan borcundan fazla."
    else:
        text = (
            f"Kasasındaki para düşülünce, ortakların her {_per100(market, 'e')} "
            f"karşılık {_num(d * 100)} {unit} borcu var."
        )
    return _check("debt", "Borcu fazla mı?", debt_verdict(d), text, "debt_to_equity")


def _trend(market: str, perf: dict[str, dict], bench: float | None) -> dict | None:
    one = {k: (perf.get(k) or {}).get("1y") for k in ("n", "r", "u", "t")}
    if market == "bist":
        judged = one["r"] if _ok(one["r"]) else one["n"]
        names = (("r", "enflasyon düşülünce"), ("u", "dolar olarak"))
        lead, mine = "TL olarak", "Borsanın geneli"
    else:
        judged = one["n"]
        names = (("t", "TL olarak"), ("r", "enflasyon düşülünce"))
        lead, mine = "dolar olarak", "ABD borsasının geneli"
    if not _ok(one["n"]):
        return None
    text = f"Son 1 yılda {lead} {_moved(one['n'])}"
    others = [f"{label} {_signed(one[k])}" for k, label in names if _ok(one[k])]
    text += f" ({', '.join(others)})." if others else "."
    if _ok(bench):
        text += f" {mine} aynı sürede {lead} {_moved(bench)}."
    return _check("trend", "Fiyatı ne yöne gidiyor?", trend_verdict(judged), text, "trend")


def _calm(s: dict, dd: float | None) -> dict | None:
    vol = s.get("vol_3m")
    verdict = calm_verdict(risk_score(s), vol)
    if verdict is None or not _ok(vol):
        return None
    text = f"Sıradan bir günde fiyatı yaklaşık {_pct(vol / math.sqrt(TRADING_DAYS), 1)} iner ya da çıkar."
    if _ok(dd) and dd < -0.01:
        text += f" Son 1 yılda bir ara en yüksek fiyatının {_pct(dd)} altına indi."
    return _check("calm", "Fiyatı çok oynuyor mu?", verdict, text, "vol")


def _fscore(s: dict) -> dict | None:
    f, n = s.get("f_score"), s.get("f_score_n")
    verdict = fscore_verdict(f, n)
    if verdict is None:
        return None
    text = (
        f"Kârlılık, borç ve verimlilik üzerine {int(n)} evet/hayır sorusunun {int(f)} tanesinde "
        "geçen yıldan iyi."
    )
    return _check("fscore", "Bilançosu güçleniyor mu?", verdict, text, "fscore")


def _paid_text(p: payouts.Paid, index_years: int | None) -> tuple[Verdict, str]:
    """Temettü günlerinden hüküm ve cümle; günler kesin, tutar tahmindir (ADR-045)."""
    if p.last is None:
        return ("Dağıtmıyor", "none", ""), "2015'ten beri temettü ödediği bir gün yok."
    day = p.last.strftime("%d.%m.%Y")
    if not p.count:
        text = f"Son 12 ayda temettü ödemedi; son ödeme günü {day}."
        return ("Son 1 yılda dağıtmadı", "none", ""), text
    text = f"Son 12 ayda {p.count} kez temettü ödedi, sonuncusu {day}."
    if p.shown_share is not None:
        text += f" Toplamı hisse fiyatının yaklaşık {_pct(p.shown_share)} kadarı."
    regular: Verdict = ("Düzenli dağıtıyor", "pos", "düzenli temettü dağıtıyor")
    if (index_years or 0) >= 5:
        text += f" Borsa İstanbul'un son {index_years} yılda düzenli ödeyenler listesinde."
        return regular, text
    text += f" Son 5 yılın {p.years} yılında ödeme var."
    return (regular if p.years >= payouts.YEARS else ("Dağıtıyor", "none", "")), text


def _dividend(s: dict, market: str, profile: sectors.Profile) -> dict | None:
    q = "Kâr payı (temettü) dağıtıyor mu?"
    if market == "abd":
        y = s.get("dividend_yield")
        if not _ok(y):
            return None
        if y <= 0:
            v: Verdict = ("Dağıtmıyor", "none", "")
            return _check("dividend", q, v, "Son 12 ayda nakit kâr payı ödemedi.", "dividend")
        text = f"Son 12 ayda her 100 dolarlık hisse için {_num(y * 100, 1)} dolar nakit ödedi."
        return _check("dividend", q, ("Dağıtıyor", "none", ""), text, "dividend")
    years = profile.dividend_years
    if (paid := payouts.paid(s.get("symbol"))) is not None:
        return _check("dividend", q, *_paid_text(paid, years), "dividend")
    if years is None:
        return None
    if years == 0:
        text = "Borsa İstanbul'un son 3 yılda nakit temettü dağıtanlar listesinde yok."
        return _check("dividend", q, ("Düzenli değil", "none", ""), text, "dividend")
    text = f"Borsa İstanbul'un son {years} yılda nakit temettü dağıtanlar listesinde."
    verdict = ("Düzenli dağıtıyor", "pos", "düzenli temettü dağıtıyor")
    return _check(
        "dividend", q, verdict if years >= 5 else ("Dağıtıyor", "none", ""), text, "dividend"
    )


def data_gaps(s: dict[str, Any]) -> list[str]:
    """Karneyi okurken bilinmesi gereken veri boşlukları; kapalı bölümde değil, cevapların altında."""
    warnings, out, kind = str(s.get("warnings") or ""), [], no_business(s)
    if kind == "fund":
        return [
            "Bu bir şirket değil, borsada alınıp satılan bir yatırım fonu: parasıyla başka hisseler "
            "ya da tahviller alır. Ucuzluk, kârlılık ve büyüme soruları fona sorulmaz, genel not da "
            "verilmez."
        ]
    if kind == "spac":
        return [
            "Bu şirketin henüz bir işi yok (SPAC): topladığı parayı, birleşeceği bir şirket bulana "
            "kadar bekletiyor. Bu yüzden ucuzluk ve kârlılık soruları sorulmaz, genel not da "
            "verilmez."
        ]
    money = CURRENCY_NOTE.search(warnings)
    if money and not has_accounts(s):
        name = CURRENCIES.get(money[1], money[1])
        out.append(
            f"Şirket hesaplarını dolarla değil {name} ile yayımlıyor. Dolar fiyatıyla kıyaslamak "
            "yanıltacağı için ucuzluk, kârlılık, büyüme ve borç soruları cevapsız."
        )
    elif s and not has_accounts(s):
        text = (
            "Bu şirketin bilançosu sitede yok. Ucuzluk, kârlılık, büyüme ve borç soruları bu yüzden "
            "cevapsız"
        )
        out.append(
            text + "; genel not yalnızca fiyat hareketine dayanıyor."
            if s.get("liquid", True)
            else text + "."
        )
    if ADR_NOTE in warnings:
        out.append(
            "Bu, yabancı bir şirketin ABD'de alınıp satılan sertifikası (ADR). Bir sertifikanın kaç "
            "hisseye karşılık geldiğini bilmediğimiz için ucuz mu pahalı mı olduğu hesaplanamıyor."
        )
    if SHARES_NOTE in warnings:
        out.append(
            "Şirketin toplam hisse sayısı resmî verisinde yok; bu yüzden piyasa değeri ve ucuzluk "
            "hesaplanamıyor."
        )
    if "tutarsız" in warnings:
        out.append(
            "Şirketin resmî rapordaki sayıları birbirini tutmuyor; yanlış sonuç vermesin diye bazı "
            "oranlar boş bırakıldı."
        )
    if "negatif özkaynak" in warnings:
        out.append(
            "Şirketin defterdeki borçları varlıklarından fazla (negatif özkaynak). Ucuzluk ve "
            "kârlılık kıyasları bu şirkette yanıltabilir."
        )
    return out


def scorecard(
    market: str,
    screen: dict[str, Any] | None,
    analysis: dict[str, Any] | None = None,
    profile: sectors.Profile = sectors.EMPTY,
) -> dict[str, Any] | None:
    """Hisse sayfasının karnesi; hiçbir soruya cevap yoksa None.

    analysis: main.stock_analysis çıktısı (perf, bench_perf); yoksa fiyat soruları atlanır.
    """
    s, a = dict(screen or {}), analysis or {}
    uni = _universe(market)
    med = uni["sectors"].get(profile.sector or "", {})
    dd, kind = s.get("max_dd_1y"), no_business(s)
    company = (
        ()
        if kind
        else (
            _value(s, market, med, profile.sector),
            _profit(s, market, med, profile.sector),
            _growth(s, market),
            _debt(s, market, profile.sector),
            _fscore(s) if market == "bist" else None,
        )
    )
    checks = [
        c
        for c in (
            *company,
            _trend(market, a.get("perf") or {}, (a.get("bench_perf") or {}).get("1y")),
            _calm(s, dd) if kind != "spac" else None,
            _dividend(s, market, profile),
        )
        if c is not None
    ]
    if not checks:
        return None
    score, rank = s.get("composite_score"), s.get("rank")
    note = None
    if _ok(score) and s.get("liquid", True):
        note = {"value": round(score * 100), "rank": rank, "of": uni["ranked"]}
        if rank and uni["ranked"]:
            share = rank / uni["ranked"]
            note["label"], note["tone"] = (
                ("Taramada üst sıralarda", "pos")
                if share <= 0.2
                else ("Taramada ortanın üstünde", "none")
                if share <= 0.5
                else ("Taramada ortanın altında", "none")
                if share <= 0.8
                else ("Taramada alt sıralarda", "warn")
            )
    good = [c["short"] for c in checks if c["tone"] == "pos" and c["short"]]
    care = [c["short"] for c in checks if c["tone"] in ("warn", "neg") and c["short"]]
    return {
        "checks": checks,
        "gaps": data_gaps(s),
        "note": note,
        "good": good,
        "care": care,
        "sector": profile.sector,
        "sector_n": med.get("n"),
        "participation": profile.participation,
        "illiquid": bool(s) and s.get("liquid") is False,
    }


def _by_size(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: -(r["market_cap"] if _ok(r.get("market_cap")) else 0))


def peers(market: str, symbol: str, sector: str | None, limit: int = 6) -> list[dict[str, Any]]:
    """Aynı iş kolundaki en büyük şirketler ve hissenin kendisi (piyasa değerine göre sıralı)."""
    if not sector or sector in sectors.NOT_COMPANIES:
        return []
    same = [r for r in _universe(market)["rows"] if r["sector"] == sector]
    others = [r for r in _by_size(same) if r["symbol"] != symbol and r.get("liquid")][:limit]
    me = [r for r in same if r["symbol"] == symbol]
    if len(others) < 2:
        return []
    return [{**r, "me": r["symbol"] == symbol} for r in _by_size(me + others)]


def sector_options(market: str) -> list[tuple[str, int]]:
    """Liste süzgeci için sektörler ve hisse sayıları (ada göre)."""
    med = _universe(market)["sectors"]
    return sorted(((k, v["n"]) for k, v in med.items()), key=lambda x: x[0])


def sector_map(market: str) -> dict[str, str]:
    return {r["symbol"]: r["sector"] for r in _universe(market)["rows"] if r["sector"]}
