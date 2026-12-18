"""Finans Radarı web sitesi (kişisel kullanım, parola korumalı)."""

from __future__ import annotations

import json
import logging
import math
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Undefined
from markupsafe import Markup

from . import auth, config, db, sync

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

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
    """Oran (0,123) -> %12,3"""
    return "–" if not _ok(x) else f"%{tr_num(float(x) * 100, digits)}"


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


templates.env.filters.update(num=tr_num, pct=tr_pct, big=tr_big, sign=sign_class, tojs=to_json)
templates.env.globals.update(DISCLAIMER=config.DISCLAIMER)


def render(request: Request, template: str, /, **ctx: Any) -> HTMLResponse:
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
    )


# ------------------------------------------------------------------ erişim
PUBLIC_PATHS = ("/healthz", "/robots.txt", "/giris", "/static/")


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


# ------------------------------------------------------------------ yardımcılar
def _need(*tables: str) -> bool:
    return db.has(*tables)


def price_series(table: str, key_col: str, key: str, date_col: str = "date") -> list[dict]:
    """Düzeltilmiş kapanış + bugünün TL'si ile reel + USD (BIST) / TL (ABD) serisi."""
    has_cpi, has_usd = db.has("cpi"), db.has("usdtry")
    real = (
        "p.adj_close * (SELECT index_level FROM cpi ORDER BY date DESC LIMIT 1) / c.index_level"
        if has_cpi
        else "NULL"
    )
    cpi_join = "ASOF LEFT JOIN cpi c ON p.d >= c.date" if has_cpi else ""
    usd_join = "ASOF LEFT JOIN usdtry u ON p.d >= u.date" if has_usd else ""
    usd_val = "u.mid" if has_usd else "NULL"
    return db.rows(
        f"""
        WITH p AS (
            SELECT {date_col}::DATE AS d, close, adj_close FROM {table}
            WHERE {key_col} = ? AND adj_close IS NOT NULL ORDER BY 1
        )
        SELECT p.d AS date, p.close, p.adj_close, {real} AS real_try, {usd_val} AS usdtry
        FROM p {cpi_join} {usd_join} ORDER BY p.d
        """,
        [key],
    )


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


# ------------------------------------------------------------------ sayfalar
@app.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    ctx: dict[str, Any] = {"bist": [], "us": [], "assets": [], "stats": {}}
    if _need("opportunities"):
        ctx["bist"] = db.rows("SELECT * FROM opportunities WHERE market = 'BIST' ORDER BY rank")
        ctx["us"] = db.rows("SELECT * FROM opportunities WHERE market = 'ABD' ORDER BY rank")
    if _need("bist_screen"):
        ctx["stats"] = db.one(
            "SELECT count(*) FILTER (WHERE liquid) AS liquid, count(*) AS total, "
            "max(trade_date) AS last_day FROM bist_screen"
        )
    if _need("asset_returns"):
        ctx["assets"] = db.rows(
            """
            SELECT asset, nominal_try, real_try, usd, month FROM (
              SELECT *, row_number() OVER (PARTITION BY asset ORDER BY month DESC) rn
              FROM asset_returns WHERE horizon = 12 AND real_try IS NOT NULL)
            WHERE rn = 1 ORDER BY real_try DESC
            """
        )
    return render(request, "index.html", **ctx)


BIST_COLS = [
    ("rank", "Sıra", "int"),
    ("symbol", "Sembol", "sym"),
    ("name", "Şirket", "text"),
    ("close", "Kapanış", "num"),
    ("composite_score", "Skor", "score"),
    ("value_score", "Değer", "score"),
    ("quality_score", "Kalite", "score"),
    ("growth_score", "Büyüme", "score"),
    ("momentum_score", "Momentum", "score"),
    ("risk_score", "Risk", "score"),
    ("market_cap", "Piyasa değeri", "big"),
    ("pe", "F/K", "num1"),
    ("pb", "PD/DD", "num2"),
    ("roe", "ROE", "pct"),
    ("revenue_growth_real", "Reel büyüme", "pct"),
    ("ret_1m", "1 ay", "pct"),
    ("ret_12m", "12 ay", "pct"),
    ("vol_3m", "Oynaklık", "pct"),
    ("avg_value_3m", "Günlük hacim", "big"),
]


@app.get("/bist", response_class=HTMLResponse)
def bist_list(request: Request) -> HTMLResponse:
    rows = []
    if _need("bist_screen"):
        rows = db.rows(
            "SELECT *, coalesce(in_bist100, 0) = 1 AS xu100 FROM bist_screen "
            "ORDER BY liquid DESC, rank NULLS LAST, avg_value_3m DESC NULLS LAST"
        )
    return render(
        request,
        "list.html",
        rows=rows,
        cols=BIST_COLS,
        market="bist",
        title="BIST tarama",
        link_prefix="/bist/",
    )


@app.get("/bist/{symbol}", response_class=HTMLResponse)
def bist_detail(request: Request, symbol: str) -> HTMLResponse:
    symbol = symbol.upper()
    if not _need("bist_prices"):
        raise HTTPException(503, "Veri henüz senkronlanmadı")
    screen = (
        db.one("SELECT * FROM bist_screen WHERE symbol = ?", [symbol])
        if _need("bist_screen")
        else None
    )
    series = price_series("bist_prices", "symbol", symbol)
    if not series and not screen:
        raise HTTPException(404, f"{symbol} bulunamadı")
    fundamentals = []
    if _need("kap_fundamentals"):
        fundamentals = db.rows(
            """
            SELECT * FROM (
              SELECT *, row_number() OVER (PARTITION BY report_end
                ORDER BY (consolidation = 'Konsolide') DESC, publish_ts DESC) rn
              FROM kap_fundamentals WHERE symbol = ?)
            WHERE rn = 1 ORDER BY report_end
            """,
            [symbol],
        )
    actions = db.rows(
        "SELECT date, close FROM bist_prices WHERE symbol = ? AND corporate_action_day "
        "ORDER BY date DESC LIMIT 12",
        [symbol],
    )
    name = (screen or {}).get("name") or symbol
    return render(
        request,
        "detail.html",
        market="bist",
        symbol=symbol,
        name=name,
        s=screen,
        series=series,
        perf_nom=perf_summary(series, "adj_close"),
        perf_real=perf_summary(series, "real_try"),
        perf_usd=perf_summary(
            [
                {**r, "usd_px": (r["adj_close"] / r["usdtry"]) if _ok(r.get("usdtry")) else None}
                for r in series
            ],
            "usd_px",
        ),
        fundamentals=fundamentals,
        actions=actions,
        currency="TL",
    )


US_COLS = [
    ("rank", "Sıra", "int"),
    ("ticker", "Sembol", "sym"),
    ("name", "Şirket", "text"),
    ("sector", "Sektör", "text"),
    ("close", "Kapanış $", "num"),
    ("composite_score", "Skor", "score"),
    ("value_score", "Değer", "score"),
    ("quality_score", "Kalite", "score"),
    ("momentum_score", "Momentum", "score"),
    ("risk_score", "Risk", "score"),
    ("market_cap", "Piyasa değeri $", "big"),
    ("pe", "F/K", "num1"),
    ("pb", "PD/DD", "num2"),
    ("roe", "ROE", "pct"),
    ("op_margin", "Faaliyet marjı", "pct"),
    ("ret_1m", "1 ay", "pct"),
    ("ret_12m", "12 ay", "pct"),
    ("vol_3m", "Oynaklık", "pct"),
]


@app.get("/abd", response_class=HTMLResponse)
def us_list(request: Request) -> HTMLResponse:
    rows = db.rows("SELECT * FROM us_screen ORDER BY rank NULLS LAST") if _need("us_screen") else []
    return render(
        request,
        "list.html",
        rows=rows,
        cols=US_COLS,
        market="abd",
        title="ABD tarama (S&P 500 + Nasdaq-100)",
        link_prefix="/abd/",
    )


SEC_LABELS = {
    "revenue": (
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "SalesRevenueNet",
    ),
    "net_income": ("NetIncomeLoss",),
    "operating_income": ("OperatingIncomeLoss",),
    "cfo": ("NetCashProvidedByUsedInOperatingActivities",),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment",),
    "equity": ("StockholdersEquity",),
    "assets": ("Assets",),
    "lt_debt": ("LongTermDebtNoncurrent",),
    "cash": ("CashAndCashEquivalentsAtCarryingValue",),
}


def sec_history(ticker: str) -> list[dict]:
    if not _need("sec_annual"):
        return []
    facts = db.rows(
        "SELECT concept, CAST(substr(frame, 3, 4) AS INT) AS year, value FROM sec_annual "
        "WHERE ticker = ?",
        [ticker],
    )
    by_year: dict[int, dict[str, Any]] = {}
    for key, concepts in SEC_LABELS.items():
        for concept in concepts:  # öncelik sırası: ilk bulunan kavram
            for f in facts:
                if f["concept"] == concept:
                    row = by_year.setdefault(f["year"], {"year": f["year"]})
                    row.setdefault(key, f["value"])
    return [by_year[y] for y in sorted(by_year)]


@app.get("/abd/{ticker}", response_class=HTMLResponse)
def us_detail(request: Request, ticker: str) -> HTMLResponse:
    ticker = ticker.upper()
    if not _need("us_prices"):
        raise HTTPException(503, "Veri henüz senkronlanmadı")
    screen = (
        db.one("SELECT * FROM us_screen WHERE ticker = ?", [ticker]) if _need("us_screen") else None
    )
    series = price_series("us_prices", "ticker", ticker)
    if not series and not screen:
        raise HTTPException(404, f"{ticker} bulunamadı")
    # ABD: TL karşılığı = USD fiyat x USD/TRY
    for r in series:
        r["try_px"] = r["adj_close"] * r["usdtry"] if _ok(r.get("usdtry")) else None
    return render(
        request,
        "detail.html",
        market="abd",
        symbol=ticker,
        name=(screen or {}).get("name") or ticker,
        s=screen,
        series=series,
        perf_nom=perf_summary(series, "adj_close"),
        perf_real=None,
        perf_usd=perf_summary(series, "try_px"),
        fundamentals=sec_history(ticker),
        actions=[],
        currency="$",
    )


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
    horizons = sorted({r["horizon"] for r in table})
    assets_ = sorted({r["asset"] for r in table})
    grid = {(r["asset"], r["horizon"]): r for r in table}
    return render(
        request,
        "assets.html",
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
    return render(request, "otomobil.html", idx=idx, brands=brands, models=models, q=q)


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
    return render(
        request, "veri.html", fresh=fresh, runs=runs, configured=config.databricks_configured()
    )


@app.post("/yonetim/senkron")
def trigger_sync() -> RedirectResponse:
    threading.Thread(target=sync.sync_all, name="sync-manual", daemon=True).start()
    return RedirectResponse("/veri?senkron=basladi", status_code=303)


@app.get("/ara")
def search(q: str = "") -> RedirectResponse:
    s = q.strip().upper()
    if not s:
        return RedirectResponse("/", status_code=303)
    if _need("bist_prices") and db.one(
        "SELECT 1 AS x FROM bist_prices WHERE symbol = ? LIMIT 1", [s]
    ):
        return RedirectResponse(f"/bist/{s}", status_code=303)
    if _need("us_prices") and db.one("SELECT 1 AS x FROM us_prices WHERE ticker = ? LIMIT 1", [s]):
        return RedirectResponse(f"/abd/{s}", status_code=303)
    return RedirectResponse(f"/bist?q={s}", status_code=303)
