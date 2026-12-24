"""Web sitesi testleri için sentetik veri: gerçek veri içermez, her çalıştırmada aynıdır.

``build(dir)`` sitenin Databricks'ten senkronladığı tabloların küçük birer taklidini Parquet
olarak yazar. Sayılar uydurmadır; yalnızca şema ve davranış (zıplama günü, borsadan çıkan
hisse, geç yayımlanan bilanço) testlerin sınadığı durumları içerir.
"""

from __future__ import annotations

import math
import random
from datetime import date, datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

START = date(2018, 1, 1)
END = date(2026, 12, 18)
JUMP_DAY = date(2024, 3, 14)  # AAA01: piyasa yatayken +%18 (aynı gün KAP özel durum açıklaması)
CRASH_DAY = date(2023, 2, 7)  # bütün BIST hisseleri -%7 (piyasa geneli)
DELISTED = "ZZZ30"  # 2022 ortasında işlem görmeyi bırakır
LATE_FILER = "AAA01"  # bilançosu dönem bitiminden 70 gün sonra yayımlanır
N_BIST, N_US = 30, 60
HALTED_US = "U059"  # 2022'de 10 ay işleme kapalı: kaynak fiyatı tekrarlar, hacim sıfır
HALT = (date(2022, 2, 28), date(2022, 12, 30))


def _weekdays(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _months(start: date, end: date) -> list[date]:
    out, d = [], date(start.year, start.month, 1)
    while d <= end:
        out.append(d)
        d = date(d.year + d.month // 12, d.month % 12 + 1, 1)
    return out


def _write(folder: Path, name: str, rows: list[dict]) -> None:
    pq.write_table(pa.Table.from_pylist(rows), folder / f"{name}.parquet")


def bist_symbols() -> list[str]:
    return [f"{chr(65 + i % 26) * 3}{i + 1:02d}" for i in range(N_BIST - 1)] + [DELISTED]


def us_tickers() -> list[str]:
    return [f"U{i:03d}" for i in range(N_US)]


def build(folder: Path, *, fundamentals: bool = True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    rng = random.Random(7)
    days = _weekdays(START, END)
    months = _months(date(2012, 1, 1), date(2026, 11, 1))

    # TÜFE: ayda ~%2; USD/TRY: günde ~%0,09
    level, cpi = 100.0, []
    for m in months:
        cpi.append({"date": m, "index_level": level})
        level *= 1.02
    _write(folder, "cpi", cpi)
    fx, usd = 4.0, {}
    for d in _weekdays(date(2012, 1, 2), END):
        usd[d] = fx
        fx *= 1.0009 * math.exp(rng.gauss(0, 0.004))
    _write(folder, "usdtry", [{"date": d, "mid": v} for d, v in usd.items()])

    # Bültenin işaretlediği günler: AAA01 her yıl temettü öder, BBB02 bir kez bedelsiz vermiştir
    paid = [date(y, 5, 14) for y in (2020, 2021, 2024, 2025, 2026)] + [date(2022, 5, 16)]
    actions = [{"symbol": "AAA01", "date": d, "code": "06", "ratio": 0.955} for d in paid]
    actions.append({"symbol": "AAA01", "date": date(2023, 5, 15), "code": "06", "ratio": 1.0})
    actions.append({"symbol": "BBB02", "date": date(2024, 7, 2), "code": "03", "ratio": 0.8})
    flagged = {(a["symbol"], a["date"]) for a in actions}

    # BIST: ortak piyasa etkeni + hisseye özgü oynaklık
    market = {d: (-0.07 if d == CRASH_DAY else rng.gauss(0.0012, 0.012)) for d in days}
    bist = []
    for i, sym in enumerate(bist_symbols()):
        px, drift, vol = 5.0 + i, 0.0002 * (i % 7 - 3), 0.008 + 0.0015 * (i % 9)
        for d in days:
            if sym == DELISTED and d > date(2022, 6, 30):
                break
            r = market[d] + (0 if d == CRASH_DAY else rng.gauss(drift, vol))
            if sym == "AAA01" and d == JUMP_DAY:
                r = 0.18
            px *= math.exp(r)
            bist.append(
                {
                    "symbol": sym,
                    "date": d,
                    "close": px,
                    "adj_close": px,
                    "traded_value": 1e6 * (N_BIST - i) * (1 + rng.random()),
                    "corporate_action_day": (sym, d) in flagged,
                }
            )
    _write(folder, "bist_prices", bist)
    _write(folder, "bist_actions", actions)

    us_market = {d: rng.gauss(0.0005, 0.009) for d in days}
    us = []
    for i, t in enumerate(us_tickers()):
        px, vol = 20.0 + 3 * i, 0.007 + 0.001 * (i % 8)
        for d in days:
            step = math.exp(us_market[d] + rng.gauss(0.0001 * (i % 5 - 2), vol))
            halted = t == HALTED_US and HALT[0] <= d <= HALT[1]
            px *= 1.0 if halted else step
            traded = 1e7 * (N_US - i) * (1 + rng.random())
            us.append(
                {
                    "ticker": t,
                    "date": d,
                    "close": px,
                    "adj_close": px,
                    "value_traded": 0.0 if halted else traded,
                }
            )
    _write(folder, "us_prices", us)

    # Aylık varlık serileri (ay başı satırı, ay sonu değeri)
    assets = {
        "USD/TRY": 0.019,
        "EUR/TRY": 0.020,
        "Altın (gram, TL)": 0.024,
        "BIST 100 getiri endeksi": 0.022,
        "TLREF (para piyasası)": 0.021,
        "S&P 500 (TL)": 0.027,
        "Nasdaq Composite (TL)": 0.030,
        "Konut (KFE)": 0.021,
        "Otomobil (kasko değer endeksi)": 0.020,
    }
    monthly = []
    for name, growth in assets.items():
        v = 100.0
        first = date(2019, 1, 1) if name.startswith("TLREF") else months[0]
        for m in months:
            if m < first:
                continue
            v *= (1 + growth) * math.exp(rng.gauss(0, 0.03 if "TLREF" not in name else 0.0))
            monthly.append({"asset": name, "month": m, "value": v})
    _write(folder, "asset_monthly", monthly)
    returns = []
    for name in assets:
        for h in (1, 12, 36, 60):
            returns.append(
                {
                    "asset": name,
                    "horizon": h,
                    "month": months[-1],
                    "nominal_try": 0.4,
                    "real_try": 0.05,
                    "usd": 0.1,
                }
            )
    _write(folder, "asset_returns", returns)

    # TCMB faizleri: 2010 öncesi gecelik borçlanma, sonrası politika faizi (borç verme)
    _write(
        folder,
        "policy_rates",
        [
            {
                "date": date(2002, 1, 2),
                "rate_type": "overnight",
                "borrowing": 59.0,
                "lending": 62.0,
            },
            {
                "date": date(2008, 1, 2),
                "rate_type": "overnight",
                "borrowing": 15.5,
                "lending": 19.5,
            },
            {"date": date(2010, 5, 20), "rate_type": "policy", "borrowing": None, "lending": 7.0},
            {"date": date(2018, 9, 14), "rate_type": "policy", "borrowing": None, "lending": 24.0},
            {"date": date(2023, 6, 23), "rate_type": "policy", "borrowing": None, "lending": 15.0},
            {"date": date(2024, 3, 22), "rate_type": "policy", "borrowing": None, "lending": 50.0},
        ],
    )

    # Haberler: zıplama gününde bir özel durum açıklaması, başka bir gün ilgisiz bildirim
    _write(
        folder,
        "kap_news",
        [
            {
                "disclosure_index": 1001,
                "publish_ts": datetime(2024, 3, 14, 9, 5),
                "symbol": "AAA01",
                "company": "AAA Sanayi A.Ş.",
                "subject": "Yeni İş İlişkisi",
                "summary": "Şirketimiz yeni bir tedarik sözleşmesi imzalamıştır.",
                "disclosure_class": "ODA",
                "disclosure_type": "ODA",
                "disclosure_category": "ODA",
                "is_late": False,
                "url": "https://www.kap.org.tr/tr/Bildirim/1001",
            },
            {
                "disclosure_index": 1002,
                "publish_ts": datetime(2024, 6, 3, 18, 30),
                "symbol": "AAA01",
                "company": "AAA Sanayi A.Ş.",
                "subject": "Genel Kurul Toplantı Sonucu",
                "summary": "Olağan genel kurul yapılmıştır.",
                "disclosure_class": "DG",
                "disclosure_type": "DG",
                "disclosure_category": "DG",
                "is_late": False,
                "url": "https://www.kap.org.tr/tr/Bildirim/1002",
            },
        ],
    )
    _write(
        folder,
        "sec_filings",
        [
            {
                "ticker": "U000",
                "form": "8-K",
                "filing_date": date(2025, 5, 6),
                "report_date": date(2025, 5, 5),
                "accepted_ts": datetime(2025, 5, 6, 16, 10),
                "items": "2.02,9.01",
                "description": "Current report",
                "url": "https://www.sec.gov/Archives/edgar/data/1/000000000125000001.htm",
            }
        ],
    )

    # Bilançolar: yıl sonu raporu, dönem bitiminden 60 gün (geç bildiren hissede 70 gün) sonra
    if fundamentals:
        fund = []
        for i, sym in enumerate(bist_symbols()):
            for year in range(2018, 2026):
                report_end = date(year, 12, 31)
                if sym == DELISTED and year >= 2022:
                    continue
                lag = 70 if sym == LATE_FILER else 60
                fund.append(
                    {
                        "symbol": sym,
                        "report_end": report_end,
                        "publish_ts": datetime.combine(
                            report_end + timedelta(days=lag), datetime.min.time()
                        ),
                        "consolidation": "Konsolide",
                        "paid_in_capital": 1e8,
                        # Özkaynak hisseden hisseye farklı: PD/DD sıralaması anlamlı olsun
                        "equity_parent": 1e8 * (2 + i) * 1.3 ** (year - 2018),
                        # F-skoru hisseden hisseye ve yıldan yıla değişir (0-9); her beşinci
                        # hissede bir ölçüt hesaplanamaz (sepete girmemeli)
                        "f_score": (i * 7 + year) % 10 if i % 5 else (i + year) % 9,
                        "f_score_n": 9 if i % 5 else 8,
                    }
                )
        _write(folder, "kap_fundamentals", fund)

    # Radar tabloları (liste ve arama sayfaları için en az alanlar)
    last = days[-1]
    _write(
        folder,
        "bist_screen",
        [
            {
                "symbol": s,
                "name": f"{s} A.Ş.",
                "trade_date": last,
                "rank": i + 1,
                "in_bist100": 1,
                "liquid": True,
                "avg_value_3m": 1e7 * (N_BIST - i),
            }
            for i, s in enumerate(bist_symbols()[:-1])
        ],
    )
    us_last = {r["ticker"]: r["close"] for r in us}  # son gün en son yazılır
    _write(
        folder,
        "us_screen",
        [
            {
                "ticker": t,
                "sec_ticker": t,
                "name": f"{t} Corp",
                "sector": "Teknoloji" if i % 2 else "Sağlık",
                "date": last,
                "close": us_last[t],
                # son beş hisse likit değil: sıraya girmez (AL adayı ilk 20 likitler arasından)
                "liquid": i < N_US - 5,
                "rank": i + 1 if i < N_US - 5 else None,
                "composite_score": round(1 - i / N_US, 4),
                "momentum_score": round((i * 37 % N_US) / N_US, 4),
                "ret_12m": 0.01 * (i % 30) - 0.1,
                "indices": "S&P 500",
            }
            for i, t in enumerate(us_tickers())
        ],
    )
    # S&P 500 fiyat endeksi (FRED SP500 taklidi): ABD piyasa hareketini izler
    level, spx = 4000.0, []
    for d in days:
        level *= math.exp(us_market[d])
        spx.append({"date": d, "close": level})
    _write(folder, "sp500_daily", spx)
    return folder
