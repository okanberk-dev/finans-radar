"""Finans Radarı web sitesi (kişisel kullanım, parola korumalı)."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Undefined
from markupsafe import Markup
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import (
    agenda,
    ai_signals,
    analytics,
    auth,
    backtest,
    config,
    coverage,
    crises,
    curves,
    db,
    glossary,
    insights,
    moves,
    notify,
    payouts,
    pfhistory,
    plain,
    portfolio,
    realtime,
    scenario,
    search,
    sectors,
    sync,
    turkce,
)
from .strategies import view as strategy_view

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# httpx her isteği önceden imzalı (gizli) adresleriyle yazar; yalnızca uyarılar
logging.getLogger("httpx").setLevel(logging.WARNING)


class _SkipHealthChecks(logging.Filter):
    """Konteyner sağlık denetimi 30 saniyede bir /healthz çağırır; erişim kaydını doldurmasın."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "/healthz" not in record.getMessage()


logging.getLogger("uvicorn.access").addFilter(_SkipHealthChecks())

log = logging.getLogger(__name__)
HERE = Path(__file__).parent
app = FastAPI(title="Finans Radarı", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


# ------------------------------------------------------------------ biçimlendirme
def _ok(x: Any) -> bool:
    if x is None or isinstance(x, Undefined):
        return False
    return not (isinstance(x, float) and (math.isnan(x) or math.isinf(x)))


def tr_num(x: Any, digits: int = 2) -> str:
    if not _ok(x):
        return "–"
    s = f"{float(x):,.{digits}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def tr_pct(x: Any, digits: int = 1) -> str:
    """Oran (0,123) -> %12,3 ; (-0,05) -> −%5,0"""
    if not _ok(x):
        return "–"
    v = float(x) * 100
    text = tr_num(abs(v), digits)
    if text.strip("0,") == "":  # yuvarlanınca sıfır
        return f"%{text}"
    return f"−%{text}" if v < 0 else f"%{text}"


def tr_big(x: Any) -> str:
    """Büyük tutarlar: mlr / mn."""
    if not _ok(x):
        return "–"
    v = float(x)
    for div, unit in ((1e12, "trn"), (1e9, "mlr"), (1e6, "mn"), (1e3, "bin")):
        if abs(v) >= div:
            return f"{tr_num(v / div, 1)} {unit}"
    return tr_num(v, 0)


def sign_class(x: Any) -> str:
    if not _ok(x):
        return ""
    return "pos" if float(x) > 0 else "neg" if float(x) < 0 else ""


_TR_LOWER = str.maketrans("Iİ", "ıi")
_TR_UPPER = str.maketrans("iı", "İI")
# Başlığı içerik taşımayan KAP bildirim türleri: asıl konu özet alanındadır
GENERIC_SUBJECTS = ("Özel Durum Açıklaması",)


def tr_lower(text: str) -> str:
    return text.translate(_TR_LOWER).lower()


def soften(text: str | None) -> str:
    """TAMAMI BÜYÜK HARFLE yazılmış başlığı okunaklı hale getirir ('Yeni iş ilişkisi')."""
    text = " ".join((text or "").split())
    letters = [ch for ch in text if ch.isalpha()]
    if len(letters) < 4 or sum(ch.isupper() for ch in letters) < 0.8 * len(letters):
        return text
    low = tr_lower(text)
    return low[:1].translate(_TR_UPPER).upper() + low[1:]


def kap_headline(n: dict) -> dict[str, str | None]:
    """KAP bildirimi için başlık ve varsa ayrıntı: genel türlerde özet başlık olur."""
    subject = " ".join((n.get("subject") or "").split())
    summary = soften(n.get("summary"))
    if summary and (not subject or subject.startswith(GENERIC_SUBJECTS)):
        return {"title": summary, "detail": None}
    same = tr_lower(summary).rstrip(". ") == tr_lower(subject).rstrip(". ")
    return {"title": subject or "Bildirim", "detail": None if same or not summary else summary}


def to_json(obj: Any) -> str:
    def default(o: Any) -> Any:
        if isinstance(o, (date, datetime)):
            return o.isoformat()[:10]
        if hasattr(o, "item"):
            return o.item()
        return str(o)

    def clean(o: Any) -> Any:
        if isinstance(o, float):
            if math.isnan(o) or math.isinf(o):
                return None
            return float(f"{o:.6g}")  # grafik için yeterli hassasiyet, daha küçük sayfa
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items()}
        if isinstance(o, list):
            return [clean(v) for v in o]
        return o

    text = json.dumps(clean(obj), default=default, ensure_ascii=False, separators=(",", ":"))
    # <script> içinde güvenli: etiket kapanışı ve HTML özel karakterleri kaçışlanır
    text = text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return Markup(text)


AYLAR = (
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
)


def tr_date(d: Any) -> str:
    """Tarih -> '5 Ocak 2015' (cümle içinde okunaklı uzun biçim)."""
    if not isinstance(d, (date, datetime)):
        return "–"
    return f"{d.day} {AYLAR[d.month - 1]} {d.year}"


INDEX_LABELS = {
    "SP500": "S&P 500",
    "NDX100": "Nasdaq-100",
    "WATCH": "İzleme listesi",
    "LISTED": "Diğer ABD",
}


def index_labels(text: Any) -> str:
    """'SP500, WATCH' -> 'S&P 500, İzleme listesi'."""
    parts = [p.strip() for p in str(text or "").split(",") if p.strip()]
    return ", ".join(INDEX_LABELS.get(p, p) for p in parts)


templates.env.filters.update(
    endeks=index_labels,
    num=tr_num,
    pct=tr_pct,
    big=tr_big,
    sign=sign_class,
    tojs=to_json,
    tarih=tr_date,
    kap_baslik=kap_headline,
    ek=turkce.ek,
)
# Statik dosyalar değişince tarayıcı önbelleği yenilensin: içerik özeti sürüm olarak eklenir
STATIC_VER = hashlib.sha256(
    b"".join(p.read_bytes() for p in sorted((HERE / "static").glob("*.[jc]s*")))
).hexdigest()[:10]
# Açıklama kutucuğunun sözlüğü ayrı, uzun süre önbellekte kalan bir dosya: sürüm içeriğin özetidir
TERMS_JSON = json.dumps(glossary.as_json(), ensure_ascii=False, separators=(",", ":"))
TERMS_VER = hashlib.sha256(TERMS_JSON.encode()).hexdigest()[:10]
templates.env.globals.update(
    DISCLAIMER=config.DISCLAIMER,
    TERMS=glossary.TERMS,
    READ=glossary.READ,
    TERM_GROUPS=glossary.GROUPS,
    TERMS_VER=TERMS_VER,
    term=glossary.short,
    STATIC_VER=STATIC_VER,
    MODEL_NAMES=ai_signals.MODEL_NAMES,
    AI_TONES=ai_signals.TONES,
)


def render(request: Request, template: str, /, status_code: int = 200, **ctx: Any) -> HTMLResponse:
    meta = sync.read_meta()
    return templates.TemplateResponse(
        request,
        template,
        {
            "sync_meta": meta,
            "active": template.split(".")[0],
            "user": getattr(request.state, "user", None),
            **ctx,
        },
        status_code=status_code,
    )


# ------------------------------------------------------------------ erişim
# Hizmet çalışanı ve uygulama bildirimi gizli bilgi içermez; telefon bunları oturumsuz da ister
PUBLIC_PATHS = ("/healthz", "/robots.txt", "/giris", "/static/", "/sw.js", "/manifest.webmanifest")


def client_ip(request: Request) -> str:
    return (
        request.headers.get("cf-connecting-ip")
        or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else "?")
    )


@app.middleware("http")
async def require_login(request: Request, call_next):  # type: ignore[no-untyped-def]
    path = request.url.path
    if path.startswith(PUBLIC_PATHS):
        return await call_next(request)
    if not config.SITE_PASSWORD or not config.SITE_USER:
        return PlainTextResponse(
            "Site kullanıcı adı veya parolası tanımlı değil (SITE_USER, SITE_PASSWORD).",
            status_code=503,
        )
    user = auth.read_token(request.cookies.get(auth.COOKIE))
    if user is None:
        target = path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/giris?next={quote(target)}", status_code=303)
    request.state.user = user
    return await call_next(request)


def _safe_next(value: str | None) -> str:
    # Yalnızca site içi göreli adresler (açık yönlendirme yok)
    if value and value.startswith("/") and not value.startswith("//"):
        return value
    return "/"


@app.get("/giris", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/") -> HTMLResponse:
    if auth.read_token(request.cookies.get(auth.COOKIE)):
        return RedirectResponse(_safe_next(next), status_code=303)  # type: ignore[return-value]
    return templates.TemplateResponse(
        request, "login.html", {"next": _safe_next(next), "error": None, "email": ""}
    )


@app.post("/giris", response_class=HTMLResponse)
async def login_submit(request: Request) -> Response:
    form = await request.form()
    email = str(form.get("email", ""))
    password = str(form.get("password", ""))
    nxt = _safe_next(str(form.get("next", "/")))
    ip = client_ip(request)
    error = None
    if auth.too_many_attempts(ip):
        error = "Çok fazla hatalı deneme. Lütfen 15 dakika sonra tekrar deneyin."
    elif auth.check_credentials(email, password):
        auth.clear_failures(ip)
        resp = RedirectResponse(nxt, status_code=303)
        resp.set_cookie(
            auth.COOKIE,
            auth.make_token(config.SITE_USER),
            max_age=auth.SESSION_DAYS * 86400,
            httponly=True,
            secure=request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto") == "https",
            samesite="lax",
        )
        return resp
    else:
        auth.record_failure(ip)
        error = "E-posta veya parola hatalı."
    return templates.TemplateResponse(
        request,
        "login.html",
        {"next": nxt, "error": error, "email": email},
        status_code=401 if error else 200,
    )


@app.get("/cikis")
def logout() -> RedirectResponse:
    resp = RedirectResponse("/giris", status_code=303)
    resp.delete_cookie(auth.COOKIE)
    return resp


@app.middleware("http")
async def no_index(request: Request, call_next):  # type: ignore[no-untyped-def]
    response = await call_next(request)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


ERROR_TITLES = {404: "Bulunamadı", 503: "Veri henüz hazır değil"}


def similar_symbols(text: str, limit: int = 8) -> list[dict[str, Any]]:
    """Bulunamayan sembol için benzer BIST/ABD sembolleri (önek ya da ad eşleşmesi)."""
    s = "".join(ch for ch in text.upper() if ch.isalnum())[:12]
    if len(s) < 2:
        return []
    out: list[dict[str, Any]] = []
    for table, key, base in (("bist_screen", "symbol", "/bist/"), ("us_screen", "ticker", "/abd/")):
        if not _need(table):
            continue
        has_name = "name" in db.columns(table)
        name = "name" if has_name else "NULL"
        where = f"{key} LIKE ?" + (" OR upper(name) LIKE ?" if has_name else "")
        params = [s[:3] + "%"] + ([f"%{s}%"] if has_name else [])
        for r in db.rows(
            f"SELECT {key} AS k, {name} AS n FROM {table} WHERE {where} "
            f"ORDER BY ({key} LIKE ?) DESC, {key} LIMIT {limit}",
            [*params, s[:2] + "%"],
        ):
            out.append({"href": base + str(r["k"]), "label": r["k"], "name": r["n"]})
    return out[:limit]


@app.exception_handler(StarletteHTTPException)
async def html_errors(request: Request, exc: StarletteHTTPException) -> Response:
    """Tarayıcıya ham JSON yerine site içinde bir hata sayfası."""
    if "text/html" not in request.headers.get("accept", "") or exc.status_code < 400:
        return JSONResponse(
            {"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers
        )
    parts = request.url.path.strip("/").split("/")
    suggestions = []
    if exc.status_code == 404 and len(parts) == 2 and parts[0] in ("bist", "abd"):
        suggestions = similar_symbols(parts[1])
    response = render(
        request,
        "hata.html",
        code=exc.status_code,
        title=ERROR_TITLES.get(exc.status_code, "Bir sorun oluştu"),
        message=exc.detail if isinstance(exc.detail, str) else None,
        suggestions=suggestions,
    )
    response.status_code = exc.status_code
    return response


@app.on_event("startup")
def _startup() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    db.reload()
    sync.start_background()


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    meta = sync.read_meta()
    tables = meta.get("tables", {})
    return {
        "status": "ok",
        "synced_tables": sum(1 for t in tables.values() if not t.get("error")),
        "failed_tables": sum(1 for t in tables.values() if t.get("error")),
        "last_sync": meta.get("finished_at"),
    }


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots() -> str:
    return "User-agent: *\nDisallow: /\n"


@app.get("/terimler.json")
def terms_json() -> Response:
    """Açıklama kutucuğunun okuduğu sözlük (app.js); adresindeki sürüm içerikle değişir."""
    return Response(
        TERMS_JSON,
        media_type="application/json",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


# ------------------------------------------------------------------ yardımcılar
def _need(*tables: str) -> bool:
    return db.has(*tables)


# Mercekler: aynı fiyat serisine üç farklı gözle bakmak (nominal, reel, dolar)
# (anahtar, etiket, renk, sözlük terimi)
LENSES = {
    "bist": [
        ("n", "TL", "nom", "nominal"),
        ("r", "Enflasyon sonrası", "real", "reel"),
        ("u", "Dolar", "usd", "usd"),
    ],
    "abd": [
        ("n", "Dolar", "usd", "nominal"),
        ("t", "TL", "nom", "nominal"),
        ("r", "Enflasyon sonrası", "real", "reel"),
    ],
}
BENCH = {"bist": "bist_ew", "abd": "us_ew"}
BENCH_LABEL = {
    "bist": "Piyasa (en çok işlem gören 100 BIST hissesi)",
    "abd": "Piyasa (en çok işlem gören 500 ABD hissesi)",
}


def price_series(
    table: str, key_col: str, key: str, value_col: str = "adj_close", bench: str | None = None
) -> list[dict]:
    """Düzeltilmiş kapanış; TÜFE çarpanı (bugünün TL'si), USD/TRY ve piyasa endeksi ile."""
    has_cpi, has_usd = db.has("cpi"), db.has("usdtry")
    use_bench = bench is not None and db.has(bench)
    cpi_f = (
        "(SELECT index_level FROM cpi ORDER BY date DESC LIMIT 1) / c.index_level"
        if has_cpi
        else "NULL"
    )
    joins = []
    if has_cpi:
        joins.append("ASOF LEFT JOIN cpi c ON p.d >= c.date")
    if has_usd:
        joins.append("ASOF LEFT JOIN usdtry u ON p.d >= u.date")
    if use_bench:
        joins.append(f"ASOF LEFT JOIN {bench} b ON p.d >= b.date")
    where = f"WHERE {key_col} = ? AND " if key_col else "WHERE "
    params = [key] if key_col else []
    close = "close" if value_col == "adj_close" else value_col
    rows = db.rows(
        f"""
        WITH p AS (
            SELECT date::DATE AS d, {close} AS close, {value_col} AS adj_close FROM {table}
            {where}date IS NOT NULL AND {value_col} IS NOT NULL AND {value_col} > 0 ORDER BY 1
        )
        SELECT p.d AS date, p.close, p.adj_close, {cpi_f} AS cpi_f,
               {"u.mid" if has_usd else "NULL"} AS usdtry,
               {"b.idx" if use_bench else "NULL"} AS bench
        FROM p {" ".join(joins)} ORDER BY p.d
        """,
        params,
    )
    # Reel çarpan senaryo sayfalarıyla aynı eğriden gelir: henüz açıklanmamış son ayın
    # enflasyonu tahminle tamamlanır (yoksa son 12 ayın reel getirisi 11 aylık enflasyonla çıkar)
    curve = curves.cpi() if has_cpi else None
    if curve:
        for r in rows:
            level = curve.at(r["date"])
            r["cpi_f"] = curve.last_value / level if level else None
    return rows


def add_lenses(series: list[dict], market: str) -> None:
    """Her satıra mercek değerlerini ekler: n (nominal), r (reel TL), u (USD) / t (TL)."""
    for r in series:
        n, f, fx = r["adj_close"], r.get("cpi_f"), r.get("usdtry")
        r["n"] = n
        r["b"] = r.get("bench")
        if market == "bist":
            r["r"] = n * f if _ok(f) else None
            r["u"] = n / fx if _ok(fx) and fx else None
        else:
            r["t"] = n * fx if _ok(fx) else None
            r["r"] = r["t"] * f if _ok(r["t"]) and _ok(f) else None


def chart_payload(series: list[dict], keys: list[str]) -> dict[str, list]:
    """Grafik için sütun biçimi (satır biçiminden çok daha küçük sayfa)."""
    out: dict[str, list] = {"d": [r["date"] for r in series]}
    for k in keys:
        out[k] = [r.get(k) for r in series]
    return out


def perf_summary(series: list[dict], value_key: str) -> dict[str, float | None]:
    """Son değere göre 1 ay, 1, 3, 5, 10 yıl getirileri."""
    if not series:
        return {}
    last = series[-1]
    out: dict[str, float | None] = {}
    last_d = last["date"]
    for label, days in (("1a", 30), ("1y", 365), ("3y", 1095), ("5y", 1826), ("10y", 3652)):
        target = last_d.toordinal() - days
        prior = None
        for row in reversed(series):
            if row["date"].toordinal() <= target:
                prior = row
                break
        v0 = prior.get(value_key) if prior else None
        v1 = last.get(value_key)
        out[label] = (v1 / v0 - 1) if _ok(v0) and _ok(v1) and v0 else None
    return out


def day_change(series: list[dict]) -> float | None:
    if len(series) < 2:
        return None
    a, b = series[-2].get("close"), series[-1].get("close")
    return b / a - 1 if _ok(a) and _ok(b) and a else None


def stock_analysis(series: list[dict], market: str) -> dict[str, Any]:
    """Hisse sayfasının analiz blokları: risk, yıllık getiriler, krizler."""
    add_lenses(series, market)
    lenses = LENSES[market]
    keys = [k for k, *_ in lenses]
    has_bench = any(_ok(r.get("b")) for r in series[-50:])
    second = "u" if market == "bist" else "t"
    return {
        "lenses": lenses,
        "chart": chart_payload(series, keys + (["b"] if has_bench else [])),
        "has_bench": has_bench,
        "bench_label": BENCH_LABEL[market],
        "risk": {k: analytics.risk_stats(series, k) for k in keys},
        "bench_risk": analytics.risk_stats(series, "b") if has_bench else None,
        "yearly": analytics.yearly_returns(series, keys + (["b"] if has_bench else [])),
        "crisis_list": crises.for_market(market),
        "crisis_rows": analytics.crisis_rows(
            series, crises.for_market(market), ["n", second] + (["b"] if has_bench else [])
        ),
        "crisis_second": second,
        "perf": {k: perf_summary(series, k) for k in keys},
        "bench_perf": perf_summary(series, "b") if has_bench else {},
        "day_change": day_change(series),
    }


def index_series(name: str, market: str) -> dict[str, Any] | None:
    """Piyasa endeksi (eşit ağırlıklı) için mercekli seri."""
    if not db.has(name):
        return None
    series = price_series(name, "", "", value_col="idx")
    if not series:
        return None
    add_lenses(series, market)
    keys = [k for k, *_ in LENSES[market]]
    return {
        "lenses": LENSES[market],
        "chart": chart_payload(series, keys),
        "risk": analytics.risk_stats(series, "n"),
        "series": series,
    }


# ------------------------------------------------------------------ sayfalar
# Varlık adlarının günlük dildeki karşılığı (ana sayfa); listede olmayan kendi adıyla görünür
ASSET_NAMES = {
    "USD/TRY": "Dolar",
    "EUR/TRY": "Euro",
    "Altın (gram, TL)": "Gram altın",
    "BIST 100 getiri endeksi": "Borsa İstanbul (BIST 100)",
    "TLREF (para piyasası)": "TL faizi (para piyasası)",
    "S&P 500 (TL)": "ABD borsası (S&P 500)",
    "Nasdaq Composite (TL)": "ABD teknoloji (Nasdaq)",
    "Konut (KFE)": "Ev",
    "Otomobil (kasko değer endeksi)": "Otomobil",
}


def inflation_12m() -> dict[str, Any] | None:
    """Son açıklanan ayın yıllık enflasyonu: {date, yoy}."""
    if not _need("cpi"):
        return None
    return db.one(
        "SELECT date, index_level / lag(index_level, 12) OVER (ORDER BY date) - 1 AS yoy "
        "FROM cpi QUALIFY row_number() OVER (ORDER BY date DESC) = 1"
    )


def asset_race(rows: list[dict]) -> dict[str, Any] | None:
    """'100 TL'n ne oldu?' çubukları: sıfır çizgisinin yeri ve her çubuğun genişliği (yüzde)."""
    rows = [r for r in rows if _ok(r["real_try"]) and _ok(r["nominal_try"])]
    if not rows:
        return None
    low = min(0.0, *(r["real_try"] for r in rows))
    high = max(0.0, *(r["real_try"] for r in rows))
    span = (high - low) or 1.0
    return {
        "zero": round(-low / span * 100, 2),
        "month": max(r["month"] for r in rows),
        "beat": sum(1 for r in rows if r["real_try"] > 0),
        "rows": [
            {
                **r,
                "name": ASSET_NAMES.get(r["asset"], r["asset"]),
                "now": 100 * (1 + r["nominal_try"]),
                "width": round(abs(r["real_try"]) / span * 100, 2),
            }
            for r in rows
        ],
    }


def highlights(limit: int = 4) -> list[dict[str, Any]]:
    """Çıkarımlar sayfasından ana sayfaya: veri uyarıları önce, sonra konu başına bir bulgu."""
    built = insights.build()
    groups = {g["key"]: g["items"] for g in built}
    labels = {g["key"]: g["label"] for g in built}
    picked = list(groups.get("veri", []))[:1]
    for key in ("para", "varlik", "bist", "abd", "konut", "otomobil"):
        items = groups.get(key) or []
        if items:
            strong = [i for i in items if i["tone"] in ("pos", "neg", "warn")]
            picked.append((strong or items)[0])
    # "Son 12 ay" gibi başlıklar grubun içinde anlamlı; tek başına görünürken grup adı yazılır
    return [
        {**i, "title": labels[i["group"]] if i["title"].startswith("Son ") else i["title"]}
        for i in picked[:limit]
    ]


@app.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    ctx: dict[str, Any] = {"bist": [], "us": [], "race": None, "stats": {}, "news": []}
    infl = inflation_12m()
    ctx["cpi12"] = infl
    if _need("opportunities"):
        for key, market in (("bist", "BIST"), ("us", "ABD")):
            rows = db.rows(
                "SELECT * FROM opportunities WHERE market = ? ORDER BY rank LIMIT 5", [market]
            )
            side = "bist" if key == "bist" else "abd"
            for r in rows:
                r["chips"] = plain.chips(r, side, infl["yoy"] if infl else None)
            ctx[key] = rows
        ctx["us_live"] = live_quotes([r["symbol"] for r in ctx["us"]])
    if _need("bist_screen"):
        ctx["stats"] = db.one(
            "SELECT count(*) FILTER (WHERE liquid) AS liquid, count(*) AS total, "
            "max(trade_date) AS last_day FROM bist_screen"
        )
    if _need("asset_returns"):
        ctx["race"] = asset_race(insights.asset_rows(12))
    try:  # özet kartları: bir hata ana sayfayı düşürmesin
        ctx["facts"] = highlights()
    except Exception:
        log.exception("ana sayfa özetleri kurulamadı")
        ctx["facts"] = []
    ctx["mkt"] = index_series("bist_ew", "bist")
    ctx["crisis_list"] = crises.for_market("bist")
    try:  # portföy özeti: bir hata ana sayfayı düşürmesin
        pf = portfolio.view()
        ctx["pf"] = pf if pf["held"] else None
    except Exception:
        log.exception("portföy özeti kurulamadı")
        ctx["pf"] = None
    ctx["agenda"] = agenda.upcoming()
    held = [(p["market"], p["symbol"]) for p in (ctx["pf"] or {}).get("held", [])]
    ctx["own_reports"] = agenda.own_reports(held)
    ctx["money"], ctx["spct"] = portfolio.money, portfolio.pct
    if _need("kap_news"):
        ctx["news"] = db.rows(
            "SELECT * FROM kap_news WHERE disclosure_class = 'ODA' ORDER BY publish_ts DESC LIMIT 6"
        )
    return render(request, "index.html", **ctx)


COL_TERMS = {
    "composite_score": "note",
    "value_score": "score_value",
    "quality_score": "score_quality",
    "growth_score": "score_growth",
    "momentum_score": "momentum",
    "risk_score": "score_risk",
    "market_cap": "market_cap",
    "pe": "pe",
    "pb": "pb",
    "roe": "roe",
    "op_margin": "op_margin",
    "vol_3m": "vol",
    "revenue_growth_real": "sales_growth",
    "revenue_growth": "sales_growth",
    "dividend_yield": "dividend",
    "avg_value_3m": "volume",
    "sector": "sector",
    "f_score": "fscore",
}
# Sade listede görünen sütunlar; ötekiler "Bütün sayılar" seçilince açılır
SIMPLE_COLS = {"symbol", "ticker", "close", "composite_score", "ret_12m"}
templates.env.globals.update(
    COL_TERMS=COL_TERMS, SIMPLE_COLS=SIMPLE_COLS, MISSING_NOTES=sync.MISSING_NOTES
)

BIST_COLS = [
    ("rank", "Sıra", "int"),
    ("symbol", "Sembol", "sym"),
    ("name", "Şirket", "text"),
    ("sector", "Sektör", "text"),
    ("close", "Fiyat", "num"),
    ("composite_score", "Not", "score"),
    ("value_score", "Ucuzluk", "score"),
    ("quality_score", "Sağlamlık", "score"),
    ("growth_score", "Büyüme", "score"),
    ("momentum_score", "Gidişat", "score"),
    ("risk_score", "Sakinlik", "score"),
    ("market_cap", "Piyasa değeri", "big"),
    ("pe", "F/K", "num1"),
    ("pb", "PD/DD", "num2"),
    ("roe", "Kârlılık (ROE)", "pct"),
    ("revenue_growth_real", "Satış artışı", "pct"),
    ("f_score", "F-skoru", "int"),
    ("ret_1m", "1 ay", "pct"),
    ("ret_12m", "1 yıl", "pct"),
    ("vol_3m", "Oynaklık", "pct"),
    ("avg_value_3m", "Günlük hacim", "big"),
]


def visible_cols(cols: list[tuple], rows: list[dict], needs: dict[str, str] | None = None) -> list:
    """Veride henüz bulunmayan sütunları gizler (pipeline'ın yeni sürümü yüklenene kadar).

    `needs`: bir sütunun anlamlı olması için veride bulunması gereken başka sütun.
    """
    if not rows:
        return cols
    needs = needs or {}
    return [c for c in cols if needs.get(c[0], c[0]) in rows[0]]


def add_labels(rows: list[dict], market: str) -> None:
    """Liste satırlarına sade etiketler (plain.chips) ve Türkçe sektör adı."""
    infl = inflation_12m() if market == "bist" else None
    names = plain.sector_map("bist") if market == "bist" else {}
    profiles = sectors.bist_profiles() if market == "bist" else {}
    paid = payouts.paid_by_symbol() if market == "bist" else {}
    for r in rows:
        r["chips"] = plain.chips(plain.drop_filler(r), market, infl["yoy"] if infl else None)
        if market == "abd":
            r["sector"] = sectors.us_label(r.get("sector"))
        elif names:
            p = profiles.get(r["symbol"], sectors.EMPTY)
            r["sector"], r["dividend"], r["katilim"] = (
                p.sector,
                bool(p.dividend_years or paid.get(r["symbol"], payouts.NONE).count),
                bool(p.participation),
            )


@app.get("/bist", response_class=HTMLResponse)
def bist_list(request: Request, sektor: str = "") -> HTMLResponse:
    rows = []
    if _need("bist_screen"):
        rows = db.rows(
            "SELECT *, coalesce(in_bist100, 0) = 1 AS xu100 FROM bist_screen "
            "ORDER BY liquid DESC, rank NULLS LAST, avg_value_3m DESC NULLS LAST"
        )
        add_labels(rows, "bist")
    return render(
        request,
        "list.html",
        rows=rows,
        cols=visible_cols(BIST_COLS, rows),
        market="bist",
        title="Borsa İstanbul hisseleri",
        link_prefix="/bist/",
        sectors=plain.sector_options("bist"),
        sector=sektor,
    )


@app.get("/bist/{symbol}", response_class=HTMLResponse)
def bist_detail(request: Request, symbol: str) -> HTMLResponse:
    symbol = symbol.upper()
    if not _need("bist_prices"):
        raise HTTPException(503, "Veri henüz senkronlanmadı")
    screen = (
        plain.drop_filler(db.one("SELECT * FROM bist_screen WHERE symbol = ?", [symbol]) or {})
        if _need("bist_screen")
        else None
    )
    series = price_series("bist_prices", "symbol", symbol, bench="bist_ew")
    if not series and not screen:
        raise HTTPException(404, f"{symbol} bulunamadı")
    fundamentals = []
    if _need("kap_fundamentals"):
        fundamentals = [
            FactRow(r)
            for r in db.rows(
                """
            SELECT * FROM (
              SELECT *, row_number() OVER (PARTITION BY report_end
                ORDER BY (consolidation = 'Konsolide') DESC, publish_ts DESC) rn
              FROM kap_fundamentals WHERE symbol = ?)
            WHERE rn = 1 ORDER BY report_end
            """,
                [symbol],
            )
        ]
    news = (
        db.rows(
            "SELECT * FROM kap_news WHERE symbol = ? ORDER BY publish_ts DESC LIMIT 300",
            [symbol],
        )
        if _need("kap_news")
        else None
    )
    valuation = analytics.valuation_history(fundamentals, series)
    name = (screen or {}).get("name") or symbol
    analysis = stock_analysis(series, "bist")
    return render(
        request,
        "detail.html",
        story=moves.stock_story(series, "bist", symbol, name, news_loader("bist", symbol)),
        news_since=news_since("bist", symbol),
        lookback=scenario.lookback("bist", symbol),
        market="bist",
        symbol=symbol,
        name=name,
        s=screen,
        series_last=series[-1] if series else None,
        first_date=series[0]["date"] if series else None,
        a=analysis,
        **simple_view("bist", symbol, screen, analysis),
        fundamentals=fundamentals,
        has_fscore=any(f.get("f_score") is not None for f in fundamentals),
        valuation=valuation,
        val_median={
            "pe": analytics.median([v["pe"] for v in valuation]),
            "pb": analytics.median([v["pb"] for v in valuation]),
        },
        actions=payouts.history(symbol),
        news=news,
        currency="TL",
        strat_card=strategy_view.card("bist", symbol),
    )


def simple_view(
    market: str, symbol: str, screen: dict | None, analysis: dict[str, Any]
) -> dict[str, Any]:
    """Hisse sayfasının sade bölümleri: karne ve aynı iş kolundaki şirketler."""
    profile = sectors.profile(market, symbol, screen)
    infl = inflation_12m() if market == "bist" else None
    same = plain.peers(market, symbol, profile.sector)
    for r in same:
        r["chips"] = plain.chips(r, market, infl["yoy"] if infl else None, limit=3)
    yearly = [y["r"] for y in analysis["yearly"] if _ok(y.get("r"))]
    return {
        "card": plain.scorecard(market, screen, analysis, profile),
        "report": agenda.report_for(market, symbol),
        "peers": same,
        "sector": profile.sector,
        "beat_years": (sum(1 for v in yearly if v > 0), len(yearly)),
    }


def news_loader(market: str, symbol: str):  # type: ignore[no-untyped-def]
    """Verilen tarih pencerelerindeki KAP bildirimlerini ya da SEC başvurularını getirir."""
    table, key, day = (
        ("kap_news", "symbol", "publish_ts::DATE")
        if market == "bist"
        else ("sec_filings", "ticker", "filing_date::DATE")
    )

    def load(windows: list[tuple[date, date]]) -> list[dict]:
        if not windows or not _need(table):
            return []
        where = " OR ".join(f"({day} BETWEEN ? AND ?)" for _ in windows)
        params: list[Any] = [symbol]
        for a, b in windows:
            params += [a, b]
        return db.rows(f"SELECT * FROM {table} WHERE {key} = ? AND ({where})", params)

    return load


def news_since(market: str, symbol: str) -> date | None:
    """Bu hisse için haber kaydının başladığı gün (daha eski hareketlerde haber aranmaz)."""
    table, key, day = (
        ("kap_news", "symbol", "publish_ts")
        if market == "bist"
        else ("sec_filings", "ticker", "filing_date")
    )
    if not _need(table):
        return None
    row = db.one(f"SELECT min({day})::DATE AS d FROM {table} WHERE {key} = ?", [symbol])
    return row["d"] if row else None


US_COLS = [
    ("rank", "Sıra", "int"),
    ("ticker", "Sembol", "sym"),
    ("name", "Şirket", "text"),
    ("sector", "Sektör", "text"),
    ("close", "Fiyat $", "num"),
    ("composite_score", "Not", "score"),
    ("value_score", "Ucuzluk", "score"),
    ("quality_score", "Sağlamlık", "score"),
    ("growth_score", "Büyüme", "score"),
    ("momentum_score", "Gidişat", "score"),
    ("risk_score", "Sakinlik", "score"),
    ("market_cap", "Piyasa değeri $", "big"),
    ("pe", "F/K", "num1"),
    ("pb", "PD/DD", "num2"),
    ("roe", "Kârlılık (ROE)", "pct"),
    ("op_margin", "Faaliyet marjı", "pct"),
    ("revenue_growth", "Satış büyümesi", "pct"),
    ("dividend_yield", "Temettü verimi", "pct"),
    ("ret_1m", "1 ay", "pct"),
    ("ret_12m", "1 yıl", "pct"),
    ("vol_3m", "Oynaklık", "pct"),
]

# Büyüme skoru satış büyümesi verisi gelene kadar sabit (nötr) olduğundan o zamana dek gizlenir
US_NEEDS = {"growth_score": "revenue_growth"}


# ABD evreni ~5.600 hisse (ADR-040): sayfa sıralamanın başını gösterir; harf ve arama bütün listeyi
# açar (en kalabalık harf ~560 şirket, ADR-047)
US_LIST_LIMIT = 1000


@app.get("/abd", response_class=HTMLResponse)
def us_list(request: Request, q: str = "", sektor: str = "", harf: str = "") -> HTMLResponse:
    rows: list[dict] = []
    letters: list[tuple[str, int]] = []
    total = matched = 0
    q = q.strip()[:40]
    harf = harf.strip().upper()[:1]
    if q or harf not in search.LETTERS:
        harf = ""  # arama bütün harflerde yapılır
    if _need("us_screen"):
        total = db.one("SELECT count(*) AS n FROM us_screen")["n"]
        conds, params = [], []
        # Türkçe sektör adı birden çok İngilizce ada karşılık gelebilir (GICS ve ICB)
        raw = [k for k, v in sectors.US_SECTORS.items() if v == sektor]
        if raw and "sector" in db.columns("us_screen"):
            conds.append(f"sector IN ({', '.join('?' for _ in raw)})")
            params += raw
        letters = search.letter_counts(f"WHERE {conds[0]}" if conds else "", params)
        order, by = "rank NULLS LAST, ticker", []
        if q:
            found = [r["symbol"] for r in search.find("abd", q)]
            conds.append("list_contains(?::VARCHAR[], ticker)")
            params.append(found)
            order, by = "list_position(?::VARCHAR[], ticker)", [found]
        elif harf:
            conds.append(f"{search.LETTER_SQL} = ?")
            params.append(harf)
            order = f"{search.SORT_NAME}, ticker"
        where = f"WHERE {' AND '.join(conds)}" if conds else ""
        matched = db.one(f"SELECT count(*) AS n FROM us_screen {where}", params)["n"]
        rows = db.rows(
            f"SELECT * FROM us_screen {where} ORDER BY {order} LIMIT {US_LIST_LIMIT}",
            [*params, *by],
        )
        add_labels(rows, "abd")
    return render(
        request,
        "list.html",
        rows=rows,
        total=total,
        matched=matched,
        letters=letters,
        letter=harf,
        query=q,
        live=live_quotes([r["ticker"] for r in rows]),
        cols=visible_cols(US_COLS, rows, US_NEEDS),
        market="abd",
        title="ABD hisseleri",
        link_prefix="/abd/",
        sectors=plain.sector_options("abd"),
        sector=sektor,
    )


def recent_splits(ticker: str | None = None, since: date | None = None) -> list[dict[str, Any]]:
    """Son bölünmeler (silver.us_splits kopyası). ticker verilmezse since'ten beri hepsi, tarama
    satırındaki değerleme oranlarıyla (bölünme sonrası düzeltmenin denetimi için)."""
    if not _need("us_splits"):
        return []
    if ticker:
        return db.rows(
            "SELECT execution_date::DATE AS d, ratio FROM us_splits WHERE ticker = ? "
            "ORDER BY 1 DESC LIMIT 5",
            [ticker],
        )
    cols = db.columns("us_screen") if _need("us_screen") else set()
    pick = [
        c
        for c in ("name", "close", "pe", "pb", "market_cap", "value_score", "warnings")
        if c in cols
    ]
    sel = ", ".join(f"s.{c}" for c in pick)
    join = "LEFT JOIN us_screen s ON s.ticker = p.ticker" if cols else ""
    return [
        FactRow(r)  # eski tarama şemasında olmayan oran sütunu şablonda boş kalır
        for r in db.rows(
            f"SELECT p.ticker, p.execution_date::DATE AS d, p.ratio{', ' + sel if sel else ''} "
            f"FROM us_splits p {join} WHERE p.execution_date >= ? ORDER BY d DESC, p.ticker",
            [since or date(date.today().year, 1, 1)],
        )
    ]


def live_quotes(symbols: list[str]) -> dict[str, dict[str, Any]]:
    """Seans içi fiyatı (Tiingo IEX, ADR-040) tarama verisinin son gününden yeni olan semboller."""
    if not symbols or not realtime.quotes():
        return {}
    day = None
    if _need("us_screen") and "date" in db.columns("us_screen"):
        row = db.one("SELECT max(date)::DATE AS d FROM us_screen")
        day = row["d"] if row else None
    return realtime.fresh(symbols, day)


# Sözleşme geliri ve faiz/yatırım geliri: bankada ilki yalnızca komisyondur (pipeline ile aynı kural)
SEC_CONTRACT = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
)
SEC_LENDING = (
    "InterestAndDividendIncomeOperating",
    "InterestIncomeOperating",
    "GrossInvestmentIncomeOperating",
)
# Öncelik sırasıyla: us-gaap, ardından 20-F veren IFRS şirketlerinin ifrs-full karşılığı (ADR-041)
SEC_LABELS = {
    "revenue": (
        "Revenues",
        "RevenuesNetOfInterestExpense",
        "RegulatedAndUnregulatedOperatingRevenue",
        *SEC_CONTRACT,
        "SalesRevenueNet",
        *SEC_LENDING,
        "Revenue",
        "RevenueFromContractsWithCustomers",
    ),
    "net_income": ("NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent", "ProfitLoss"),
    "operating_income": ("OperatingIncomeLoss", "ProfitLossFromOperatingActivities"),
    "cfo": ("NetCashProvidedByUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivities"),
    "capex": (
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
    ),
    "equity": (
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "EquityAttributableToOwnersOfParent",
        "Equity",
    ),
    "assets": ("Assets",),
    "lt_debt": ("LongTermDebtNoncurrent", "NoncurrentPortionOfNoncurrentBorrowings"),
    "cash": ("CashAndCashEquivalentsAtCarryingValue", "CashAndCashEquivalents"),
}


class FactRow(dict):
    """Temel veri satırı: kayıtta olmayan alan None döner.

    Şablon `f.net_income / f.revenue` gibi işlemler yapar; düz sözlükte eksik anahtar Jinja'da
    Undefined olur ve işlemde UndefinedError ile sayfa 500 verir (/abd/<sembol>: bir IFRS şirketinde
    net_income hiç yoktu). Eksik alan '–' olarak görünür.
    """

    def __missing__(self, key: str) -> None:
        return None


def sec_history(ticker: str) -> list[FactRow]:
    if not _need("sec_annual"):
        return []
    facts = db.rows(
        "SELECT concept, CAST(substr(frame, 3, 4) AS INT) AS year, value FROM sec_annual "
        "WHERE ticker = ?",
        [ticker],
    )

    def newest(names: tuple[str, ...]) -> float | None:
        seen = [(f["year"], f["value"]) for f in facts if f["concept"] in names and _ok(f["value"])]
        return max(seen)[1] if seen else None

    lending, contract = newest(SEC_LENDING), newest(SEC_CONTRACT)
    if lending is not None and contract is not None and lending > contract:
        facts = [f for f in facts if f["concept"] not in SEC_CONTRACT]
    by_year: dict[int, FactRow] = {}
    for key, concepts in SEC_LABELS.items():
        for concept in concepts:  # öncelik sırası: ilk bulunan kavram
            for f in facts:
                if f["concept"] == concept and f["year"] is not None:
                    row = by_year.setdefault(f["year"], FactRow({"year": f["year"]}))
                    if row.get(key) is None:
                        row[key] = f["value"]
    return [by_year[y] for y in sorted(by_year)]


SEC_FORMS = {
    "10-K": "Yıllık rapor",
    "10-K/A": "Yıllık rapor (düzeltme)",
    "10-Q": "Çeyreklik rapor",
    "8-K": "Önemli gelişme",
    "8-K/A": "Önemli gelişme (düzeltme)",
    "20-F": "Yabancı şirket yıllık raporu",
    "6-K": "Yabancı şirket ara bildirimi",
    "DEF 14A": "Genel kurul vekâlet beyanı",
    "S-1": "Halka arz kaydı",
    "SC 13D": "%5 üzeri pay (aktif yatırımcı)",
    "SC 13G": "%5 üzeri pay (pasif yatırımcı)",
}
SEC_ITEMS = {
    "1.01": "Önemli sözleşme",
    "1.02": "Önemli sözleşmenin sona ermesi",
    "1.03": "İflas ya da kayyum",
    "1.05": "Siber güvenlik olayı",
    "2.01": "Varlık alımı ya da satışı",
    "2.02": "Finansal sonuçlar",
    "2.03": "Yeni borçlanma",
    "2.04": "Borcu hızlandıran olay",
    "2.05": "Yeniden yapılanma maliyetleri",
    "2.06": "Değer düşüklüğü",
    "3.01": "Kottan çıkma bildirimi",
    "3.02": "Kayıt dışı pay satışı",
    "3.03": "Pay sahibi haklarında değişiklik",
    "4.01": "Denetçi değişikliği",
    "4.02": "Önceki tablolara güvenilmemesi",
    "5.01": "Kontrol değişikliği",
    "5.02": "Yönetici değişikliği",
    "5.03": "Esas sözleşme değişikliği",
    "5.07": "Genel kurul oy sonuçları",
    "7.01": "Kamuya açıklama (Reg FD)",
    "8.01": "Diğer önemli olaylar",
    "9.01": "Finansal tablolar ve ekler",
}


def sec_item_labels(items: str | None) -> list[str]:
    if not items:
        return []
    return [SEC_ITEMS.get(i.strip(), i.strip()) for i in str(items).split(",") if i.strip()]


templates.env.filters.update(sec_items=sec_item_labels)
templates.env.globals.update(SEC_FORMS=SEC_FORMS)


@app.get("/abd/{ticker}", response_class=HTMLResponse)
def us_detail(request: Request, ticker: str) -> HTMLResponse:
    ticker = ticker.upper()
    if not _need("us_prices"):
        raise HTTPException(503, "Veri henüz senkronlanmadı")
    screen = (
        plain.drop_filler(db.one("SELECT * FROM us_screen WHERE ticker = ?", [ticker]) or {})
        if _need("us_screen")
        else None
    )
    series = price_series("us_prices", "ticker", ticker, bench="us_ew")
    if not series and not screen:
        empty = tracked_empty(request, ticker)
        if empty is not None:
            return empty
        raise HTTPException(404, f"{ticker} bulunamadı")
    # SEC tabloları SEC'in sembolünü kullanır (BRK-B); fiyat ve tarama BRK.B
    sec = (screen or {}).get("sec_ticker") or ticker.replace(".", "-")
    news = (
        db.rows(
            "SELECT * FROM sec_filings WHERE ticker = ? ORDER BY filing_date DESC LIMIT 200",
            [sec],
        )
        if _need("sec_filings")
        else None
    )
    us_name = (screen or {}).get("name") or ticker
    analysis = stock_analysis(series, "abd")
    return render(
        request,
        "detail.html",
        story=moves.stock_story(series, "abd", ticker, us_name, news_loader("abd", sec)),
        news_since=news_since("abd", sec),
        lookback=scenario.lookback("abd", ticker),
        market="abd",
        symbol=ticker,
        name=us_name,
        s=screen,
        series_last=series[-1] if series else None,
        first_date=series[0]["date"] if series else None,
        a=analysis,
        **simple_view("abd", ticker, screen, analysis),
        fundamentals=sec_history(sec),
        valuation=[],
        val_median={},
        actions=[],
        news=news,
        currency="$",
        live=realtime.fresh([ticker], None).get(ticker),
        splits=recent_splits(ticker),
        tv_symbol=tv_symbol(ticker, screen),
        strat_card=strategy_view.card("abd", ticker),
        ai=ai_signals.stock_card(ticker, series[-1]["date"] if series else None),
        money=portfolio.money,
    )


def held_us() -> set[str]:
    return {realtime.norm(h.symbol) for h in portfolio.load().holdings if h.market == "abd"}


def tracked_empty(request: Request, ticker: str) -> HTMLResponse | None:
    """Portföy ya da WATCHLIST_US'teki hisse için veri yokken 404 yerine açıklamalı boş sayfa."""
    held = held_us()
    if ticker not in held and ticker not in realtime.watchlist():
        return None
    return render(
        request,
        "hisse_bos.html",
        symbol=ticker,
        name=portfolio.company_name("abd", ticker),
        in_portfolio=ticker in held,
        check=portfolio.symbol_check("abd", ticker),
        meta=pfhistory.info(ticker),
        live=realtime.fresh([ticker], None).get(ticker),
    )


TV_EXCHANGES = {"NASDAQ": "NASDAQ", "NYSE": "NYSE", "NYSE American": "AMEX", "NYSE Arca": "AMEX"}


def tv_symbol(ticker: str, screen: dict | None) -> str:
    """TradingView sembolü borsa önekiyle (ör. NASDAQ:AAPL, NYSE:JPM)."""
    exchange = "NASDAQ"
    if _need("us_exchange"):
        for cand in (ticker, ticker.replace("-", "."), ticker.replace(".", "-")):
            row = db.one("SELECT exchange FROM us_exchange WHERE symbol = ?", [cand])
            if row:
                exchange = TV_EXCHANGES.get(str(row["exchange"]), "NASDAQ")
                break
    return f"{exchange}:{ticker.replace('-', '.')}"


@app.get("/krizler", response_class=HTMLResponse)
def crisis_page(request: Request) -> HTMLResponse:
    bist = index_series("bist_ew", "bist")
    us = index_series("us_ew", "abd")
    rows = []
    for c in crises.all_crises():
        row = {**c, "days": (c["end"] - c["start"]).days}
        for k in ("bist_n", "bist_u", "bist_dd", "bist_after", "us_n", "us_dd", "us_after"):
            row[k] = None
        for name, idx, keys in (("bist", bist, ["n", "u"]), ("us", us, ["n"])):
            if not idx:
                continue
            res = analytics.crisis_rows(idx["series"], [c], keys)
            if res:
                for k in keys:
                    row[f"{name}_{k}"] = res[0][k]
                row[f"{name}_dd"] = res[0]["max_dd"]
                row[f"{name}_after"] = res[0]["after_1y"]
        rows.append(row)
    return render(
        request,
        "krizler.html",
        rows=list(reversed(rows)),
        bist=bist,
        us=us,
        crisis_list=crises.all_crises(),
    )


KAP_CLASSES = {"ODA": "Özel durum", "DG": "Diğer", "FR": "Finansal rapor", "DUY": "Duyuru"}
templates.env.globals.update(KAP_CLASSES=KAP_CLASSES)


@app.get("/haberler", response_class=HTMLResponse)
def news_page(request: Request, sinif: str = "ODA", q: str = "") -> HTMLResponse:
    kap, sec = None, None
    if _need("kap_news"):
        like = f"%{q.strip().upper()}%"
        kap = db.rows(
            """
            SELECT disclosure_index, any_value(publish_ts) AS publish_ts,
                   string_agg(DISTINCT symbol, ', ') AS symbols, any_value(company) AS company,
                   any_value(subject) AS subject, any_value(summary) AS summary,
                   any_value(disclosure_class) AS disclosure_class, any_value(url) AS url
            FROM kap_news
            WHERE (? = '' OR disclosure_class = ?)
              AND (? = '%%' OR upper(symbol || ' ' || coalesce(subject, '') || ' '
                   || coalesce(summary, '') || ' ' || coalesce(company, '')) LIKE ?)
            GROUP BY disclosure_index ORDER BY publish_ts DESC LIMIT 400
            """,
            [sinif, sinif, like, like],
        )
    if _need("sec_filings"):
        sec = db.rows(
            "SELECT * FROM sec_filings WHERE form IN ('8-K', '10-K', '10-Q') "
            "ORDER BY coalesce(accepted_ts, filing_date) DESC LIMIT 200"
        )
    return render(request, "haberler.html", kap=kap, sec=sec, sinif=sinif, q=q)


# (işlem günü sayısı, etiket)
PERIODS = {
    "1g": (1, "Son gün"),
    "1h": (5, "1 hafta"),
    "1a": (21, "1 ay"),
    "3a": (63, "3 ay"),
    "1y": (252, "1 yıl"),
}
MOVER_MARKETS = {
    # tablo, anahtar, hacim, likit sayılan hisse sayısı, endeks, haber tablosu, tarama tablosu
    "bist": ("bist_prices", "symbol", "traded_value", 200, "bist_ew", "kap_news", "bist_screen"),
    "abd": ("us_prices", "ticker", "value_traded", 600, "us_ew", "sec_filings", "us_screen"),
}


def movers(market: str, sessions: int, top: int = 15) -> dict[str, Any] | None:
    """Dönemin en çok yükselen ve düşen likit hisseleri; dönem içindeki haberleriyle."""
    table, key, tv, liquid_n, bench, news_table, screen = MOVER_MARKETS[market]
    if not _need(table):
        return None
    span = db.one(
        f"SELECT max(d) AS d1, min(d) AS d0 FROM (SELECT DISTINCT date::DATE AS d FROM {table} "
        f"WHERE date IS NOT NULL ORDER BY d DESC LIMIT {int(sessions) + 1})"
    )
    if not span or span["d0"] is None or span["d0"] == span["d1"]:
        return None
    d0, d1 = span["d0"], span["d1"]
    rows = db.rows(
        f"""
        WITH last AS (
          SELECT {key} AS k, adj_close AS p1, close FROM {table}
          WHERE date::DATE = ? AND adj_close > 0),
        ref AS (
          SELECT {key} AS k, arg_max(adj_close, date) AS p0 FROM {table}
          WHERE date::DATE <= ? AND date::DATE >= ? AND adj_close > 0 GROUP BY 1),
        liq AS (
          SELECT {key} AS k, avg(coalesce({tv}, 0)) AS tv FROM {table}
          WHERE date::DATE > ? GROUP BY 1)
        SELECT last.k AS symbol, last.close, last.p1 / ref.p0 - 1 AS ret, liq.tv,
               row_number() OVER (ORDER BY liq.tv DESC) AS liq_rank
        FROM last JOIN ref USING (k) JOIN liq USING (k)
        """,
        [d1, d0, d0 - timedelta(days=10), d1 - timedelta(days=90)],
    )
    rows = [r for r in rows if r["liq_rank"] <= liquid_n and _ok(r["ret"])]
    mkt = None
    if _need(bench):
        m = db.one(
            f"SELECT (SELECT idx FROM {bench} WHERE date::DATE <= ? ORDER BY date DESC LIMIT 1) AS a, "
            f"(SELECT idx FROM {bench} WHERE date::DATE <= ? ORDER BY date DESC LIMIT 1) AS b",
            [d0, d1],
        )
        if m and m["a"] and m["b"]:
            mkt = m["b"] / m["a"] - 1
    names = {}
    if _need(screen):
        names = {r["k"]: r["name"] for r in db.rows(f"SELECT {key} AS k, name FROM {screen}")}
    up = sorted(rows, key=lambda r: r["ret"], reverse=True)[:top]
    down = sorted(rows, key=lambda r: r["ret"])[:top]
    picked = {r["symbol"] for r in up + down}
    news: dict[str, list[dict]] = {}
    if picked and _need(news_table):
        marks = ", ".join("?" for _ in picked)
        if market == "bist":
            found = db.rows(
                f"SELECT symbol AS k, publish_ts AS ts, subject, summary, url, disclosure_class "
                f"FROM kap_news WHERE symbol IN ({marks}) AND publish_ts::DATE BETWEEN ? AND ? "
                "ORDER BY (disclosure_class = 'ODA') DESC, publish_ts DESC",
                [*picked, d0, d1],
            )
            for f in found:
                f["title"] = kap_headline(f)["title"]
        else:
            found = db.rows(
                f"SELECT ticker AS k, filing_date AS ts, form, items, url FROM sec_filings "
                f"WHERE ticker IN ({marks}) AND filing_date::DATE BETWEEN ? AND ? "
                "AND form IN ('8-K', '10-Q', '10-K') ORDER BY filing_date DESC",
                [*picked, d0, d1],
            )
            for f in found:
                labels = sec_item_labels(f.get("items"))
                f["title"] = f"{f['form']}: " + (
                    ", ".join(labels[:2]) or SEC_FORMS.get(f["form"], "")
                )
        for f in found:
            news.setdefault(f["k"], []).append(f)
    for r in up + down:
        r["name"] = names.get(r["symbol"])
        r["rel"] = (1 + r["ret"]) / (1 + mkt) - 1 if mkt is not None and mkt > -1 else None
        items = news.get(r["symbol"], [])
        r["news"], r["news_more"] = items[:2], max(len(items) - 2, 0)
    return {"up": up, "down": down, "from": d0, "to": d1, "market_ret": mkt, "count": len(rows)}


@app.get("/hareketler", response_class=HTMLResponse)
def movers_page(request: Request, p: str = "bist", d: str = "1a") -> HTMLResponse:
    """Dönemin en çok yükselen ve düşenleri; piyasanın tarihindeki en sert günler."""
    p = p if p in MOVER_MARKETS else "bist"
    d = d if d in PERIODS else "1a"
    idx = index_series(BENCH[p], p)
    return render(
        request,
        "hareketler.html",
        p=p,
        d=d,
        periods=PERIODS,
        m=movers(p, PERIODS[d][0]),
        days=moves.market_days([{"date": r["date"], "adj_close": r["n"]} for r in idx["series"]], p)
        if idx
        else None,
        catalog=moves.catalog(p),
        link_prefix=f"/{p}/",
    )


@app.get("/strateji", response_class=HTMLResponse)
def strategy_page(request: Request, maliyet: str = "0.2", yil: str = "") -> HTMLResponse:
    """Strateji testi: kural tabanlı sepetlerin geçmiş performansı."""
    try:
        cost = float(maliyet.replace(",", "."))
    except ValueError:
        cost = 0.2
    if cost != cost or cost in (float("inf"), float("-inf")):  # nan / inf
        cost = 0.2
    try:
        year = int(yil) if yil.strip() else None
    except ValueError:
        year = None
    # Claude isabeti hazır önbellekten (ADR-042): hisse başına fiyat taraması istekte yapılmaz
    return render(
        request, "strateji.html", **backtest.page(cost, year), ai_acc=strategy_view.ai_accuracy()
    )


@app.get("/sinyaller", response_class=HTMLResponse)
def signals_page(request: Request, pazar: str = "bist") -> HTMLResponse:
    """Strateji sinyalleri: stratejilerin karnesi yan yana (ADR-042; hazır tablolardan)."""
    return render(request, "sinyaller.html", **strategy_view.compare(pazar))


@app.get("/senaryo", response_class=HTMLResponse)
def scenario_page(
    request: Request,
    v: str = "",
    h: str = "",
    t: str = "",
    bitis: str = "",
    tutar: str = "",
    mod: str = "tek",
    sabit: str = "",
) -> HTMLResponse:
    """Ya alsaydım? Geçmişte yapılmış bir yatırımın bugünkü değeri ve alternatifleri."""
    return render(
        request, "senaryo.html", **scenario.page(v, h, t, bitis, tutar, mod, endeksli=not sabit)
    )


@app.get("/rehber", response_class=HTMLResponse)
def guide(request: Request) -> HTMLResponse:
    return render(request, "rehber.html")


@app.get("/varliklar", response_class=HTMLResponse)
def assets(request: Request, baslangic: int = 2010) -> HTMLResponse:
    table, chart = [], []
    if _need("asset_returns"):
        table = db.rows(
            """
            SELECT asset, horizon, month, nominal_try, real_try, usd FROM (
              SELECT *, row_number() OVER (PARTITION BY asset, horizon
                ORDER BY real_try IS NULL, month DESC) rn FROM asset_returns)
            WHERE rn = 1 ORDER BY asset, horizon
            """
        )
    if _need("asset_monthly", "cpi"):
        chart = db.rows(
            """
            WITH m AS (
              SELECT a.asset, a.month, a.value / c.index_level AS rv
              FROM asset_monthly a JOIN cpi c ON c.date = a.month
              WHERE a.month >= make_date(?, 1, 1)),
            b AS (SELECT asset, arg_min(rv, month) AS base FROM m GROUP BY asset)
            SELECT m.asset, m.month, 100 * m.rv / b.base AS idx FROM m JOIN b USING (asset)
            ORDER BY m.month
            """,
            [baslangic],
        )
    # Telefonda ilk sütunlar görünür: bir yıl ve sonrası önce, kısa dönemler sonda
    horizons = sorted({r["horizon"] for r in table}, key=lambda h: (h < 12, h if h >= 12 else -h))
    assets_ = sorted({r["asset"] for r in table}, key=lambda a: ASSET_NAMES.get(a, a))
    for r in chart:
        r["asset"] = ASSET_NAMES.get(r["asset"], r["asset"])
    grid = {(r["asset"], r["horizon"]): r for r in table}
    return render(
        request,
        "assets.html",
        ASSET_NAMES=ASSET_NAMES,
        grid=grid,
        horizons=horizons,
        assets=assets_,
        chart=chart,
        baslangic=baslangic,
    )


@app.get("/konut", response_class=HTMLResponse)
def housing(request: Request) -> HTMLResponse:
    il, kfe, satis = [], [], []
    if _need("konut_il"):
        il = db.rows(
            "SELECT * FROM konut_il WHERE month = (SELECT max(month) FROM konut_il) "
            "AND il_key <> 'TR' ORDER BY chg_12m_real DESC NULLS LAST"
        )
    if _need("konut_kfe"):
        kfe = db.rows(
            "SELECT region, region_code, month, kfe, chg_12m_real FROM konut_kfe ORDER BY month"
        )
    if _need("konut_satis"):
        satis = db.rows(
            "SELECT * FROM konut_satis WHERE month = (SELECT max(month) FROM konut_satis) "
            "ORDER BY sales_12m DESC NULLS LAST"
        )
    tr = (
        db.one("SELECT * FROM konut_il WHERE il_key = 'TR' ORDER BY month DESC LIMIT 1")
        if _need("konut_il")
        else None
    )
    return render(request, "konut.html", il=il, kfe=kfe, satis=satis, tr=tr)


@app.get("/otomobil", response_class=HTMLResponse)
def cars(request: Request, q: str = "") -> HTMLResponse:
    idx, brands, models = [], [], []
    if _need("kasko_index"):
        idx = db.rows(
            """
            SELECT k.list_month AS month, k.index_value AS nominal,
                   k.index_value / c.index_level AS real_raw
            FROM kasko_index k ASOF LEFT JOIN cpi c ON k.list_month >= c.date
            ORDER BY 1
            """
            if _need("cpi")
            else "SELECT list_month AS month, index_value AS nominal, NULL AS real_raw FROM kasko_index ORDER BY 1"
        )
        base = next((r["real_raw"] for r in idx if _ok(r.get("real_raw"))), None)
        for r in idx:
            r["real"] = 100 * r["real_raw"] / base if base and _ok(r.get("real_raw")) else None
    if _need("kasko_brand_retention"):
        brands = db.rows(
            "SELECT * FROM kasko_brand_retention ORDER BY median_real_12m DESC NULLS LAST"
        )
    if _need("kasko_models"):
        like = f"%{q.strip().upper()}%"
        models = db.rows(
            "SELECT * FROM kasko_models WHERE upper(brand || ' ' || model) LIKE ? "
            "ORDER BY chg_12m_real DESC NULLS LAST LIMIT 400",
            [like],
        )
    # Liste ait olduğu ayın başında, TÜFE ertesi ay çıkar: TÜFE'den geride kalan liste durmuştur
    last, published = idx[-1]["month"] if idx else None, curves.cpi_published()
    return render(
        request,
        "otomobil.html",
        idx=idx,
        brands=brands,
        models=models,
        q=q,
        last_list=insights.ay(last) if last else None,
        stopped=bool(last and published and insights.months_behind(last, published) >= 1),
    )


@app.get("/cikarimlar", response_class=HTMLResponse)
def inferences(request: Request) -> HTMLResponse:
    return render(request, "cikarimlar.html", groups=insights.build())


def _same_origin(request: Request) -> bool:
    """Form gönderimi siteden mi? (Çerez SameSite=Lax; bu ek bir kontrol.)"""
    origin = request.headers.get("origin")
    if origin is None:
        return True
    return urlparse(origin).netloc == request.headers.get("host", request.url.netloc)


@app.get("/portfoy", response_class=HTMLResponse)
def portfolio_page(request: Request) -> HTMLResponse:
    try:
        push = {**notify.status(), "key": notify.public_key()}
        for k in ("last_run", "last_sent"):
            push[k] = _tr_time(push.get(k))
    except OSError:
        log.exception("bildirim ayarları okunamadı")
        push = None
    v = portfolio.view(deep=True)
    infl = inflation_12m()
    labels = plain.holding_labels(
        [(p["market"], p["symbol"]) for p in v["held"] + v["watch"]],
        infl["yoy"] if infl else None,
    )
    for p in v["held"] + v["watch"]:
        p["chips"] = labels.get((p["market"], p["symbol"]), [])
    return render(
        request,
        "portfoy.html",
        v=v,
        strat_pf=strategy_view.portfolio_card(
            [(h.market, h.symbol) for h in portfolio.load().holdings]
        ),
        pct=portfolio.pct,
        money=portfolio.money,
        push=push,
    )


TR_TZ = timezone(timedelta(hours=3))  # Türkiye 2016'dan beri yıl boyu UTC+3


def _tr_time(iso: str | None) -> str | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso).astimezone(TR_TZ).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return None


# ------------------------------------------------------------------ telefona bildirim
@app.get("/sw.js")
def service_worker() -> FileResponse:
    return FileResponse(
        HERE / "static" / "sw.js",
        media_type="text/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


@app.get("/manifest.webmanifest")
def web_manifest() -> JSONResponse:
    icons = [
        {"src": f"/static/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png"}
        for n in (192, 512)
    ]
    return JSONResponse(
        {
            "name": "Finans Radarı",
            "short_name": "Finans Radarı",
            "lang": "tr",
            "start_url": "/portfoy",
            "scope": "/",
            "display": "standalone",
            "background_color": "#f5f6f8",
            "theme_color": "#101828",
            "icons": [*icons, {**icons[-1], "purpose": "maskable"}],
        },
        media_type="application/manifest+json",
    )


def _push_error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"ok": False, "error": message}, status_code=status)


@app.post("/bildirim/abone")
async def push_subscribe(request: Request) -> JSONResponse:
    if not _same_origin(request):
        return _push_error("İstek başka bir siteden geldi.", 403)
    try:
        data = await request.json()
    except ValueError:
        return _push_error("Abonelik bilgisi okunamadı.", 400)
    origin = str(request.base_url).rstrip("/")
    device = notify.device_label(request.headers.get("user-agent", ""))
    try:
        notify.add_subscription(data, origin, device)
    except ValueError as exc:
        return _push_error(str(exc), 400)
    return JSONResponse({"ok": True, "devices": len(notify.subscriptions())})


@app.post("/bildirim/kapat")
async def push_unsubscribe(request: Request) -> JSONResponse:
    if not _same_origin(request):
        return _push_error("İstek başka bir siteden geldi.", 403)
    try:
        data = await request.json()
    except ValueError:
        return _push_error("İstek okunamadı.", 400)
    endpoint = str(data.get("endpoint", "")) if isinstance(data, dict) else ""
    return JSONResponse({"ok": True, "removed": notify.remove_subscription(endpoint)})


@app.post("/bildirim/deneme")
def push_test(request: Request) -> JSONResponse:
    if not _same_origin(request):
        return _push_error("İstek başka bir siteden geldi.", 403)
    result = notify.send(notify.test_payload())
    if not result["sent"]:
        return _push_error("Bildirim hiçbir cihaza gönderilemedi. Bildirimleri yeniden aç.", 502)
    return JSONResponse({"ok": True, **result})


def _edit_page(request: Request, pf: portfolio.Portfolio, errors: list[str]) -> HTMLResponse:
    rows = [*pf.holdings, *[portfolio.Holding(symbol="") for _ in range(3)]]
    return render(
        request,
        "portfoy_duzenle.html",
        pf=pf,
        rows=rows,
        errors=errors,
        markets=portfolio.MARKETS,
        fv=portfolio.field_value,
        status_code=400 if errors else 200,
    )


@app.get("/portfoy/duzenle", response_class=HTMLResponse)
def portfolio_edit(request: Request) -> HTMLResponse:
    return _edit_page(request, portfolio.load(), [])


@app.post("/portfoy/duzenle", response_class=HTMLResponse)
async def portfolio_save(request: Request) -> Response:
    if not _same_origin(request):
        raise HTTPException(403, "Form başka bir siteden gönderildi")
    form = await request.form()
    pf, errors = portfolio.from_form(form, portfolio.load())
    if errors:
        return _edit_page(request, pf, errors)
    portfolio.save(pf)
    return RedirectResponse("/portfoy?kaydedildi=1", status_code=303)


@app.get("/veri", response_class=HTMLResponse)
def data_health(request: Request) -> HTMLResponse:
    fresh = (
        db.rows("SELECT * FROM data_freshness ORDER BY days_old DESC")
        if _need("data_freshness")
        else []
    )
    runs = (
        db.rows("SELECT * FROM ingest_runs ORDER BY started_at DESC LIMIT 150")
        if _need("ingest_runs")
        else []
    )
    cover = coverage.compute()
    depth = coverage.yearly_depth("bist_prices", "date", "symbol")
    us_depth = coverage.yearly_depth("us_prices", "date", "ticker")
    return render(
        request,
        "veri.html",
        fresh=fresh,
        runs=runs,
        cover=cover,
        depth=depth,
        us_depth=us_depth,
        splits=recent_splits(since=date(2026, 1, 1)),
        configured=config.databricks_configured(),
    )


@app.post("/yonetim/senkron")
def trigger_sync() -> RedirectResponse:
    threading.Thread(target=sync.sync_all, name="sync-manual", daemon=True).start()
    return RedirectResponse("/veri?senkron=basladi", status_code=303)


MARKETS = {"bist": ("bist_prices", "symbol"), "abd": ("us_prices", "ticker")}
SEARCH_SHOWN = 12


def exact_symbols(q: str) -> list[tuple[str, str]]:
    """Yazılan söz bir sembolse (piyasa, sembol); aynı sembol iki piyasada da olabilir."""
    sym = search.fold(q).upper()
    names = [sym, sym.replace("-", ".")]  # BRK-B, fiyat tablosunda BRK.B
    out = []
    for market, (table, key) in MARKETS.items():
        row = (
            db.one(f"SELECT {key} AS s FROM {table} WHERE {key} IN (?, ?) LIMIT 1", names)
            if _need(table)
            else None
        )
        if row:
            out.append((market, row["s"]))
    if not out and (sym in held_us() or sym in realtime.watchlist()):
        out.append(("abd", sym))  # verisi henüz gelmemiş takipteki hisse: açıklamalı sayfası var
    return out


@app.get("/ara", response_class=HTMLResponse)
def search_page(request: Request, q: str = "") -> Response:
    """Üstteki arama: tek karşılığı olan söz doğrudan hisseyi açar, ötekiler iki piyasada listelenir.

    "ford" yazan Ford Motor'u arıyor olabilir, FORD sembolü ise başka bir şirkettir: sembol
    tutsa da adında o kelime geçen başka hisse varsa liste gösterilir.
    """
    q = q.strip()[:40]
    if not q:
        return RedirectResponse("/", status_code=303)
    exact = exact_symbols(q)
    found = {market: search.find(market, q) for market in MARKETS}
    hits = [(m, r["symbol"]) for m, rows in found.items() for r in rows]
    alike = [
        1
        for m, rows in found.items()
        for r in rows
        if r["near"] <= 2 and (m, r["symbol"]) not in exact
    ]
    if len(exact) == 1 and (len(q) == 1 or not alike):
        return RedirectResponse(f"/{exact[0][0]}/{exact[0][1]}", status_code=303)
    if not exact and len(hits) == 1:
        return RedirectResponse(f"/{hits[0][0]}/{hits[0][1]}", status_code=303)
    infl = inflation_12m()
    groups = []
    for market, rows in found.items():
        shown = [
            {**r, "chips": plain.chips(r, market, infl["yoy"] if infl else None, limit=3)}
            for r in rows[:SEARCH_SHOWN]
        ]
        if shown:
            groups.append({"market": market, "rows": shown, "n": len(rows)})
    groups.sort(key=lambda g: g["rows"][0]["near"])  # eşitlikte Borsa İstanbul önce
    other = None  # sembol gerçek ama sitede yok: borsa fonu (SPY), tercihli hisse, varant
    listed = bool(exact) or any(r["near"] == 0 for g in groups for r in g["rows"])
    if not listed and _need("us_exchange"):
        sym = search.fold(q).upper()
        other = db.one("SELECT symbol, name FROM us_exchange WHERE symbol = ?", [sym])
    return render(request, "ara.html", query=q, groups=groups, other=other)
