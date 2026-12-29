"""Strateji sinyalleri ve ileriye kayan test (ADR-042): sentetik veriyle, ağa çıkmadan.

En önemlisi ileriye bakma testi: gelecekteki fiyatları değiştirmek ya da silmek geçmiş
sinyalleri değiştirmemeli. Ayrıca haber zamanlaması (kapanıştan sonra gelen haber ertesi güne),
istatistikler (Newey-West, Deflated Sharpe, PBO), maliyet, test dönemi arındırması, ileriye dönük
kayıt ve sayfaların hesap yapmadan hazır tablolardan açılması sınanır.
"""

from __future__ import annotations

import math
import os
import random
import shutil
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import duckdb
import pyarrow as pa
import pytest
from app import config
from app.strategies import build as B
from app.strategies import engine, paper, report, view
from app.strategies import registry as R
from app.strategies import stats as S

RF = [(date(2003, 1, 1), 1.0), (date(2027, 1, 1), 2.5)]  # sabit, yalnızca geçmişe göre okunan eğri


# ----------------------------------------------------------------- ortak hazırlık
@pytest.fixture(scope="module")
def built(site):  # type: ignore[no-untyped-def]
    """Sentetik sitede derleyici bir kez çalışır: strat_* tabloları hazır."""
    meta = B.build(site, force=True)
    assert not meta.get("error"), meta.get("error")
    return site


def _copy(src: Path, dst: Path) -> Path:
    dst.mkdir(parents=True, exist_ok=True)
    for p in src.glob("*.parquet"):
        if not p.name.startswith("strat_"):
            shutil.copy(p, dst / p.name)
    return dst


def _with_gpa(folder: Path) -> Path:
    """Sentetik bilançoya brüt kâr, toplam varlık ve düzen ekler (BBB02 banka)."""
    _rewrite(
        folder,
        "kap_fundamentals",
        """
        SELECT *, equity_parent * (0.05 + (hash(symbol || CAST(report_end AS VARCHAR)) % 97) / 400)
                    AS gross_profit_ann,
               equity_parent * 2.5 AS total_assets,
               CASE WHEN symbol = 'BBB02' THEN 'bank' ELSE 'general' END AS layout
        FROM t
        """,
    )
    return folder


def _with_report_dates(folder: Path) -> Path:
    """Rapor takvimi (ADR-043): bilanço içeriği inmemiş hisseler dahil, üç ayda bir yayım."""
    con = duckdb.connect()
    con.execute(
        f"""
        COPY (
          SELECT s.symbol, year(q) AS year, quarter(q) AS period,
                 CAST(q + INTERVAL 40 DAY + INTERVAL (hash(s.symbol) % 9) DAY
                      + INTERVAL 19 HOUR AS TIMESTAMP) AS publish_ts, 1 AS filings
          FROM (SELECT DISTINCT symbol FROM read_parquet('{folder / "bist_prices.parquet"}')) s,
               (SELECT unnest(generate_series(DATE '2012-03-31', DATE '2026-09-30',
                                              INTERVAL 3 MONTH)) AS q)
        ) TO '{folder / "kap_report_dates.parquet"}' (FORMAT parquet)
        """
    )
    con.close()
    return folder


def _signals(folder: Path, step: int = 15) -> dict[tuple, tuple]:
    con = engine.connect(folder, "256MB", 1)
    engine.run_all(con, step, RF)
    rows = con.execute("SELECT s, market, d, k, score, signal, in_uni, is_eval FROM sig").fetchall()
    con.close()
    # Puan 10 anlamlı basamağa yuvarlanır: pencere toplamlarının sırası son basamakta kayan nokta
    # gürültüsü üretebilir (ileriye bakma değil); sinyal ve evren birebir karşılaştırılır
    return {
        (s, m, d, k): (None if sc is None else float(f"{sc:.10g}"), sg, u, e)
        for s, m, d, k, sc, sg, u, e in rows
    }


def _rewrite(folder: Path, table: str, sql: str) -> None:
    """Tabloyu verilen SELECT ile yeniden yazar (``t`` eski tablo)."""
    path = folder / f"{table}.parquet"
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t AS SELECT * FROM read_parquet('{path.as_posix()}')")
    con.execute(f"COPY ({sql}) TO '{path.as_posix()}' (FORMAT parquet)")
    con.close()


# ----------------------------------------------------------------- ileriye bakma
CUT = date(2025, 6, 30)


def test_future_prices_do_not_change_past_signals(site, tmp_path, monkeypatch):
    monkeypatch.setattr(R, "FUNDAMENTALS", True)
    base = _signals(_with_report_dates(_with_gpa(_copy(site, tmp_path / "a"))))
    assert any(k[0] == "karlilik" for k in base)
    assert sum(k[0] == "bilanco_kaymasi" and k[1] == "bist" for k in base) > 100
    b = _with_report_dates(_with_gpa(_copy(site, tmp_path / "b")))
    # Kesimden sonraki rapor takvimi de bozulur: kaymış zamanlar ve eski dönemlerin düzeltmeleri
    _rewrite(
        b,
        "kap_report_dates",
        f"""
        SELECT * REPLACE (CASE WHEN publish_ts > TIMESTAMP '{CUT}'
                          THEN publish_ts + INTERVAL 11 DAY ELSE publish_ts END AS publish_ts) FROM t
        UNION ALL
        SELECT * REPLACE (TIMESTAMP '{CUT}' + INTERVAL 20 DAY AS publish_ts) FROM t WHERE year < 2025
        """,
    )
    # Kesimden sonraki bütün fiyatlar, hacimler ve ölçüt rastgele bozulur
    for table, _key, value in (
        ("bist_prices", "symbol", "traded_value"),
        ("us_prices", "ticker", "value_traded"),
    ):
        _rewrite(
            b,
            table,
            f"""
            SELECT * REPLACE (
              CASE WHEN date > DATE '{CUT}' THEN adj_close * (0.3 + 2 * random()) ELSE adj_close END
                AS adj_close,
              CASE WHEN date > DATE '{CUT}' THEN close * (0.3 + 2 * random()) ELSE close END AS close,
              CASE WHEN date > DATE '{CUT}' THEN {value} * 50 * random() ELSE {value} END AS {value})
            FROM t
            """,
        )
    for bench in ("bist_ew", "us_ew"):
        _rewrite(
            b,
            bench,
            f"SELECT * REPLACE (CASE WHEN date > DATE '{CUT}' THEN idx * (0.5 + random()) "
            f"ELSE idx END AS idx) FROM t",
        )
    changed = _signals(b)
    past = {k: v for k, v in base.items() if k[2] <= CUT}
    assert len(past) > 1000
    assert {k: v for k, v in changed.items() if k[2] <= CUT} == past
    # Bozma gerçekten etkili: kesimden sonraki sinyaller değişti
    after = [k for k, v in base.items() if k[2] > CUT and changed.get(k) != v]
    assert after


def test_truncating_future_keeps_past_signals(site, tmp_path, monkeypatch):
    monkeypatch.setattr(R, "FUNDAMENTALS", True)
    base = _signals(_with_report_dates(_with_gpa(_copy(site, tmp_path / "a"))))
    b = _with_report_dates(_with_gpa(_copy(site, tmp_path / "b")))
    for table in ("bist_prices", "us_prices", "bist_ew", "us_ew"):
        _rewrite(b, table, f"SELECT * FROM t WHERE date <= DATE '{CUT}'")
    # Kesimden sonra yayımlanan bilanço ve 8-K'ler de yok
    for table in ("kap_fundamentals", "kap_report_dates"):
        _rewrite(b, table, f"SELECT * FROM t WHERE publish_ts <= TIMESTAMP '{CUT}'")
    cut = _signals(b)
    # Değerlendirme günleri (ızgara sabit başlangıca bağlı) birebir aynı
    past = {k: v for k, v in base.items() if k[2] <= CUT and v[3]}
    assert past and {k: v for k, v in cut.items() if k[2] <= CUT and v[3]} == past


def test_profitability_uses_only_published_reports(site, tmp_path, monkeypatch):
    monkeypatch.setattr(R, "FUNDAMENTALS", True)
    folder = _with_gpa(_copy(site, tmp_path / "f"))
    con = engine.connect(folder, "256MB", 1)
    engine.run_all(con, 1, RF, ["bist"])
    assert not con.execute(
        "SELECT count(*) FROM sig WHERE s = 'karlilik' AND k = 'BBB02'"
    ).fetchone()[0]
    fund = con.execute(
        "SELECT publish_ts, gross_profit_ann / total_assets FROM kap_fundamentals "
        "WHERE symbol = 'AAA01' ORDER BY publish_ts"
    ).fetchall()
    rows = con.execute(
        "SELECT d, score, xd FROM sig WHERE s = 'karlilik' AND k = 'AAA01' ORDER BY d"
    ).fetchall()
    assert len(rows) > 500
    for d, score, xd in rows:
        close = datetime(d.year, d.month, d.day, 18)
        known = [(ts, v) for ts, v in fund if ts < close]
        assert known, d
        ts, v = known[-1]
        assert score == pytest.approx(v) and xd == ts.date()
        assert (d - ts.date()).days <= R.STALE_REPORT_DAYS
    # Yayımlandığı günün kapanışından önceki gün eski rapor geçerli
    ts, v = fund[3]
    prev = con.execute(
        "SELECT score FROM sig WHERE s = 'karlilik' AND k = 'AAA01' AND d < ? ORDER BY d DESC LIMIT 1",
        [ts.date()],
    ).fetchone()[0]
    assert prev == pytest.approx(fund[2][1])
    con.close()


def _with_sec_pit(folder: Path) -> Path:
    """SEC kalemleri, her biri verildiği başvurunun günüyle (point-in-time); U000 ölçülür."""
    rows = [
        # (concept, start, end, value, filed)
        ("GrossProfit", "2019-01-01", "2019-12-31", 100.0, "2020-02-20"),
        ("Assets", None, "2019-12-31", 1000.0, "2020-02-20"),
        ("GrossProfit", "2019-01-01", "2019-12-31", 50.0, "2020-06-01"),  # 10-K/A düzeltmesi
        # Brüt kâr yok: satış − satışların maliyeti; aynı başvuruda önceki yıl karşılaştırması
        ("Revenues", "2020-01-01", "2020-12-31", 300.0, "2021-02-19"),
        ("CostOfRevenue", "2020-01-01", "2020-12-31", 100.0, "2021-02-19"),
        ("Assets", None, "2020-12-31", 2000.0, "2021-02-19"),
        ("GrossProfit", "2019-01-01", "2019-12-31", 50.0, "2021-02-19"),
        # Daha yeni yıl bilinirken gelen eski yıl düzeltmesi sinyali geriye çekmez
        ("GrossProfit", "2019-01-01", "2019-12-31", 70.0, "2021-05-03"),
    ]
    con = duckdb.connect()
    con.execute(
        'CREATE TABLE t (ticker VARCHAR, concept VARCHAR, start DATE, "end" DATE, '
        "value DOUBLE, filed DATE, form VARCHAR)"
    )
    # Kesitsel eşik için evrende en az CROSS_MIN puan gerekir: diğer hisseler aynı takvimle,
    # brüt kâr ölçeklenmiş
    for i in range(40):
        for c, st, e, v, f in rows:
            v = v if c == "Assets" or i == 0 else v * (0.2 + i / 20)
            con.execute(
                "INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, '10-K')", [f"U{i:03d}", c, st, e, v, f]
            )
    con.execute(f"COPY t TO '{(folder / 'sec_pit.parquet').as_posix()}' (FORMAT parquet)")
    con.close()
    return folder


def test_us_profitability_point_in_time(site, tmp_path, monkeypatch):
    """ABD kârlılık: bir günde yalnızca o güne kadar SEC'e verilmiş değerler kullanılır."""
    monkeypatch.setattr(R, "FUNDAMENTALS", True)
    folder = _with_sec_pit(_copy(site, tmp_path / "us"))
    con = engine.connect(folder, "256MB", 1)
    engine.run_all(con, 1, RF, ["abd"])
    got = dict(
        con.execute(
            "SELECT d, score FROM sig WHERE s = 'karlilik' AND k = 'U000' ORDER BY d"
        ).fetchall()
    )
    assert got, "ABD kârlılık sinyali üretilmedi"

    def at(d: date):  # type: ignore[no-untyped-def]
        prior = [k for k in got if k <= d]
        return got[max(prior)] if prior else None

    assert at(date(2020, 2, 20)) is None  # başvuru günü kullanılmaz (saati bilinmiyor)
    assert at(date(2020, 2, 21)) == pytest.approx(0.1)
    assert at(date(2020, 5, 29)) == pytest.approx(0.1)
    assert at(date(2020, 6, 2)) == pytest.approx(0.05)  # düzeltme ertesi günden
    assert at(date(2021, 2, 22)) == pytest.approx(0.1)  # (300 − 100) / 2000
    assert at(date(2021, 6, 1)) == pytest.approx(0.1)  # eski yılın geç düzeltmesi yok sayılır
    # 460 günden eski rapor kullanılmaz
    assert at(date(2022, 6, 1)) is None or max(got) <= date(2022, 5, 26)
    assert {"karlilik"} <= set(
        r[0] for r in con.execute("SELECT DISTINCT s FROM sig WHERE market = 'abd'").fetchall()
    )
    con.close()


# ----------------------------------------------------------------- haber zamanlaması
def _events_folder(folder: Path) -> Path:
    """Küçük ABD ve BIST verisi: 2024 başından iş günleri, beş hisse."""
    folder.mkdir(parents=True, exist_ok=True)
    days = [date(2024, 1, 2) + timedelta(days=i) for i in range(120)]
    days = [d for d in days if d.weekday() < 5]
    syms = ["A", "B", "C", "D", "E", "F"]
    us = [
        {"ticker": s, "date": d, "close": 10.0, "adj_close": 10.0 + i * 0.01, "value_traded": 1e6}
        for s in syms
        for i, d in enumerate(days)
    ]
    bist = [
        {"symbol": s, "date": d, "close": 10.0, "adj_close": 10.0 + i * 0.01, "traded_value": 1e6}
        for s in syms
        for i, d in enumerate(days)
    ]
    ew = [{"date": d, "idx": 100.0 + i, "n": 6} for i, d in enumerate(days)]
    ny = "America/New_York"
    from zoneinfo import ZoneInfo

    def at(y: int, m: int, d: int, h: int, mi: int) -> datetime:
        return datetime(y, m, d, h, mi, tzinfo=ZoneInfo(ny)).astimezone(UTC)

    sec = [
        # Pazartesi kapanıştan önce / sonra; Cumartesi; saati yok; iki saat dilimsiz (UTC sayılır)
        {"ticker": "A", "accepted_ts": at(2024, 2, 5, 15, 59), "filing_date": date(2024, 2, 5)},
        {"ticker": "B", "accepted_ts": at(2024, 2, 5, 16, 1), "filing_date": date(2024, 2, 5)},
        {"ticker": "C", "accepted_ts": at(2024, 2, 10, 10, 0), "filing_date": date(2024, 2, 12)},
        {"ticker": "D", "accepted_ts": None, "filing_date": date(2024, 2, 14)},
    ]
    for r in sec:
        r.update(form="8-K", items="2.02,9.01")
    con = duckdb.connect()
    for name, rows in (("us_prices", us), ("bist_prices", bist), ("us_ew", ew), ("bist_ew", ew)):
        con.execute(f"COPY (SELECT * FROM ({_values(rows)})) TO '{folder / name}.parquet'")
    con.execute(f"COPY (SELECT * FROM ({_values(sec)})) TO '{folder}/sec_filings.parquet'")
    # Saat dilimsiz SEC: UTC 20:30 = New York 15:30 (önce), UTC 21:30 = 16:30 (sonra)
    con.execute(
        f"""
        COPY (SELECT * REPLACE (CAST(accepted_ts AS TIMESTAMP) AS accepted_ts) FROM (
          SELECT 'E' AS ticker, TIMESTAMP '2024-02-20 20:30:00' AS accepted_ts,
                 DATE '2024-02-20' AS filing_date, '8-K' AS form, '2.02' AS items
          UNION ALL SELECT 'F', TIMESTAMP '2024-02-20 21:30:00', DATE '2024-02-20', '8-K', '2.02'))
        TO '{folder}/sec_filings_naive.parquet'
        """
    )
    # KAP: saat dilimsiz İstanbul saati; 18:00 kapanış
    con.execute(
        f"""
        COPY (SELECT * FROM (VALUES
          ('A', TIMESTAMP '2024-02-05 17:59:00'), ('B', TIMESTAMP '2024-02-05 18:00:00'),
          ('C', TIMESTAMP '2024-02-10 09:00:00')) v(symbol, publish_ts))
        TO '{folder}/kap_fundamentals.parquet'
        """
    )
    con.close()
    return folder


def _values(rows: list[dict]) -> str:
    """Python satırlarından DuckDB VALUES ifadesi (testte küçük tablolar için)."""
    cols = list(rows[0])

    def lit(v: object) -> str:
        if v is None:
            return "NULL"
        if isinstance(v, datetime):
            return f"TIMESTAMPTZ '{v.isoformat()}'"
        if isinstance(v, date):
            return f"DATE '{v}'"
        if isinstance(v, str):
            return "'" + v.replace("'", "''") + "'"
        return repr(float(v)) if isinstance(v, float) else str(v)

    body = ", ".join("(" + ", ".join(lit(r[c]) for c in cols) + ")" for r in rows)
    return f"SELECT * FROM (VALUES {body}) v({', '.join(cols)})"


def _event_days(folder: Path, market: str) -> dict[str, tuple[date, date]]:
    con = engine.connect(folder, "128MB", 1)
    run = engine.MarketRun(con, R.MARKETS[market], 15)
    run.calendar()
    assert run.events()
    out = {
        k: (d0, sd)
        for k, d0, sd in con.execute(f"SELECT k, day0_d, sig_d FROM ev_{market}").fetchall()
    }
    con.close()
    return out


def test_news_after_close_moves_to_next_day(tmp_path):
    folder = _events_folder(tmp_path / "ev")
    us = _event_days(folder, "abd")
    assert us["A"] == (date(2024, 2, 5), date(2024, 2, 6))  # 15:59 New York: aynı gün tepki
    assert us["B"] == (date(2024, 2, 6), date(2024, 2, 7))  # 16:01: ertesi gün
    assert us["C"] == (date(2024, 2, 12), date(2024, 2, 13))  # Cumartesi: Pazartesi
    assert us["D"] == (date(2024, 2, 15), date(2024, 2, 16))  # saat yok: kapanıştan sonra sayılır
    # Saat dilimsiz SEC zamanı UTC kabul edilir
    (folder / "sec_filings.parquet").unlink()
    (folder / "sec_filings_naive.parquet").rename(folder / "sec_filings.parquet")
    us = _event_days(folder, "abd")
    assert us["E"][0] == date(2024, 2, 20) and us["F"][0] == date(2024, 2, 21)
    bist = _event_days(folder, "bist")
    assert bist["A"] == (date(2024, 2, 5), date(2024, 2, 6))  # 17:59 İstanbul
    assert bist["B"] == (date(2024, 2, 6), date(2024, 2, 7))  # 18:00 ve sonrası ertesi gün
    assert bist["C"] == (date(2024, 2, 12), date(2024, 2, 13))
    # Her durumda sinyal günü haberin yayımlandığı günden sonra
    for k, (d0, sd) in {**us, **bist}.items():
        assert sd > d0, k


def test_bist_events_from_report_calendar(tmp_path):
    """Takvim içeriği inmemiş şirketi de kapsar; aynı dönemin düzeltmesi yeni açıklama değildir."""
    folder = _events_folder(tmp_path / "ev")
    con = duckdb.connect()
    con.execute(
        f"""
        COPY (SELECT * FROM (VALUES
          ('A', 2023, 4, TIMESTAMPTZ '2024-02-05 14:59:00+00'),  -- 17:59 TSİ
          ('B', 2023, 4, TIMESTAMPTZ '2024-02-05 15:30:00+00'),  -- 18:30 TSİ
          ('E', 2023, 4, TIMESTAMPTZ '2024-03-01 09:00:00+00')
        ) v(symbol, year, period, publish_ts)) TO '{folder}/kap_report_dates.parquet'
        """
    )
    con.execute(
        f"""
        COPY (SELECT * FROM (VALUES
          ('A', 2023, 4, TIMESTAMP '2024-03-11 10:00:00'),  -- düzeltme: ilk yayım geçerli
          ('C', 2023, 4, TIMESTAMP '2024-02-10 09:00:00'),  -- takvimde yok, içeriği var
          ('B', NULL, NULL, TIMESTAMP '2024-04-01 10:00:00')  -- dönemi bilinmeyen: ayrı açıklama
        ) v(symbol, year, period, publish_ts)) TO '{folder}/kap_fundamentals.parquet'
        """
    )
    con.close()
    con = engine.connect(folder, "128MB", 1)
    run = engine.MarketRun(con, R.MARKETS["bist"], 15)
    run.calendar()
    assert run.events()
    got = con.execute("SELECT k, day0_d, sig_d FROM ev_bist ORDER BY k, day0_d").fetchall()
    con.close()
    assert got == [
        ("A", date(2024, 2, 5), date(2024, 2, 6)),
        ("B", date(2024, 2, 6), date(2024, 2, 7)),
        ("B", date(2024, 4, 1), date(2024, 4, 2)),
        ("C", date(2024, 2, 12), date(2024, 2, 13)),
        ("E", date(2024, 3, 1), date(2024, 3, 4)),
    ]
    # Yalnızca takvim varken de çalışır
    (folder / "kap_fundamentals.parquet").unlink()
    assert set(_event_days(folder, "bist")) == {"A", "B", "E"}


def test_pead_signal_starts_after_event(built):
    con = engine.connect(built, "256MB", 1)
    engine.run_all(con, 1, RF, ["abd"])
    ev = con.execute("SELECT sig_d, day0_d FROM ev_abd WHERE k = 'U000'").fetchall()
    assert ev and ev[0][0] > ev[0][1] > date(2025, 5, 5)
    first = con.execute(
        "SELECT min(d) FROM sig WHERE s = 'bilanco_kaymasi' AND k = 'U000' AND d >= DATE '2025-05-01'"
    ).fetchone()[0]
    assert first is None or first >= ev[0][0]
    con.close()


# ----------------------------------------------------------------- istatistikler
def test_newey_west_matches_classic_t_without_lag():
    rng = random.Random(1)
    xs = [rng.gauss(0.01, 0.05) for _ in range(400)]
    m, s = sum(xs) / len(xs), S.stdev(xs)
    classic = m / (s / math.sqrt(len(xs)))
    # Bartlett, gecikme 0: varyans n-1 yerine n ile; fark küçük
    assert S.newey_west_t(xs, 0) == pytest.approx(classic, rel=0.01)
    # Örtüşen getiriler (aynı şokun tekrarı) t'yi şişirir; gecikme bunu düzeltir
    ys = [x for x in xs for _ in range(3)]
    assert abs(S.newey_west_t(ys, 3)) < abs(S.newey_west_t(ys, 0))
    assert S.p_value(1.96) == pytest.approx(0.05, abs=0.001)


def test_deflated_sharpe_reproduces_paper_example():
    # Bailey & López de Prado (2014): N = 100, V = 0,5 (yıllık), T = 1250 gün, çarpıklık -3,
    # basıklık 10, gözlenen yıllık Sharpe 2,5 -> DSR ≈ 0,90
    sr0 = S.expected_max_sharpe(0.5 / 250, 100)
    dsr = S.probabilistic_sharpe(2.5 / math.sqrt(250), sr0, 1250, -3, 10)
    assert dsr == pytest.approx(0.9004, abs=0.002)
    assert S.expected_max_sharpe(0.5, 1) == 0.0


def test_pbo_separates_noise_from_skill():
    rng = random.Random(7)
    noise = [[rng.gauss(0, 1) for _ in range(8)] for _ in range(320)]
    p_noise = S.pbo(noise, 16)
    skill = [[rng.gauss(0.6 if j == 0 else 0, 1) for j in range(8)] for _ in range(320)]
    p_skill = S.pbo(skill, 16)
    # Saf gürültüde beklenen PBO 0,5; örnek küçük olduğundan geniş aralık
    assert p_noise is not None and 0.2 < p_noise < 0.9
    assert p_skill is not None and p_skill < 0.1
    assert S.pbo(noise[:10], 16) is None


def test_max_drawdown_and_sharpe():
    assert S.max_drawdown([0.1, -0.5, 0.2]) == pytest.approx(-0.5)
    assert S.sharpe([0.01, 0.01], 252) is None  # oynaklık yok
    assert S.max_drawdown([]) is None


def test_status_rule():
    good = {"dates": 100, "n": 500, "avg": 0.01, "t": 2.5, "dsr": 0.97}
    assert report.status_of(good, {"avg": 0.002}) == "kanit"
    assert report.status_of(good, {"avg": -0.001}) == "zayif"  # test döneminde tutmadı
    assert report.status_of({**good, "dsr": 0.5}, {"avg": 0.01}) == "zayif"
    assert report.status_of({**good, "t": 1.5}, {"avg": 0.01}) == "zayif"
    assert report.status_of({**good, "t": 0.5}, None) == "yaramadi"
    assert report.status_of({**good, "avg": -0.001}, None) == "yaramadi"
    assert report.status_of({**good, "n": 100}, None) == "yetersiz"
    assert report.status_of({**good, "dates": 20}, None) == "yetersiz"


# ----------------------------------------------------------------- değerlendirme
@pytest.fixture(scope="module")
def evaluated(built):  # type: ignore[no-untyped-def]
    con = engine.connect(built, "256MB", 1)
    runs = engine.run_all(con, 15, RF)
    ev = report.evaluate(con, [r.k for r in runs], 15)
    yield con, ev
    con.close()


def test_costs_charged_only_on_changes(evaluated):
    con, _ = evaluated
    rows = con.execute(
        """
        SELECT market, is_new, gross, g FROM bth WHERE h = 15
        """
    ).fetchall()
    assert rows
    for market, is_new, gross, g in rows:
        cost = 2 * R.MARKETS[market].cost if is_new else 0.0
        assert g == pytest.approx(gross - cost)
    # Aynı yönde süren sinyal yeni sayılmaz
    kept = con.execute(
        """
        WITH x AS (SELECT *, lag(signal) OVER w AS ps, lag(gi) OVER w AS pg FROM bt
                   WINDOW w AS (PARTITION BY s, market, k ORDER BY d))
        SELECT count(*) FILTER (WHERE ps = signal AND pg = gi - 1 AND is_new),
               count(*) FILTER (WHERE ps = signal AND pg = gi - 1)
        FROM x
        """
    ).fetchone()
    assert kept[0] == 0 and kept[1] > 0


def test_basket_waits_in_benchmark_when_rule_is_silent(evaluated):
    """Kuralın hiç sinyal vermediği pencerede sepet ölçütte bekler; pencere atlanmaz."""
    con, _ = evaluated
    rows = report.curves(con, 15)
    days: dict[str, set[date]] = {}
    own: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        days.setdefault(r["market"], set()).add(r["d"])
        own.setdefault((r["strategy"], r["market"]), []).append(r)
    silent = 0
    for (_, market), seq in own.items():
        got = [r["d"] for r in seq]
        assert got == sorted(d for d in days[market] if d >= got[0])
        for r in seq:
            if not r["n_al"]:
                silent += 1
                assert r["al"] == r["bench"]
                assert r["d_in"] and r["d_out"] > r["d_in"]
    assert silent


def test_excess_return_against_benchmark(evaluated):
    con, _ = evaluated
    s, market, k, d, r, b, gross, sig = con.execute(
        "SELECT s, market, k, d, r, b, gross, signal FROM bth WHERE h = 15 AND market = 'bist' "
        "AND signal = 'SAT' LIMIT 1"
    ).fetchone()
    assert gross == pytest.approx(-((1 + r) / (1 + b) - 1))
    # Giriş bir işlem günü sonra: sinyal gününün kapanışında işlem yok
    d_in = con.execute(
        "SELECT d_in FROM bt WHERE s = ? AND market = ? AND k = ? AND d = ?", [s, market, k, d]
    ).fetchone()[0]
    assert d_in > d


def test_selection_period_is_purged(evaluated):
    con, ev = evaluated
    n = con.execute(
        f"SELECT count(*) FROM bth WHERE d < DATE '{R.HOLDOUT}' AND d_exit >= DATE '{R.HOLDOUT}'"
    ).fetchone()[0]
    assert n > 0  # sınıra taşan sinyaller var
    sel = {
        (r["strategy"], r["market"], r["h"], r["side"]): r["n"]
        for r in ev["karne"]
        if r["period"] == "secim"
    }
    for (s, m, h, side), cnt in sel.items():
        cond = "" if side == "ALL" else f"AND signal = '{side}'"
        expect = con.execute(
            f"SELECT count(*) FROM bth WHERE s = ? AND market = ? AND h = ? {cond} "
            f"AND d < DATE '{R.HOLDOUT}' AND d_exit < DATE '{R.HOLDOUT}'",
            [s, m, h],
        ).fetchone()[0]
        assert cnt == expect
    assert (
        report._in_period("secim", date(2023, 12, 1), date(2024, 1, 2), date(2026, 1, 1)) is False
    )
    assert report._in_period("test", date(2024, 1, 2), None, date(2026, 1, 1)) is True


def test_evaluation_reports_every_backtested_strategy(evaluated):
    _, ev = evaluated
    keys = {s for s, _ in ev["status"]}
    expected = {k for k in R.BACKTESTED if not R.STRATEGIES[k].fundamentals}
    assert expected <= keys
    assert ev["trials"] == len({(r["strategy"], r["market"], r["h"]) for r in ev["karne"]})
    assert all(v in R.STATUS for v in ev["status"].values())


def test_signals_on_every_step(site):
    """Günlük, haftalık ve aylık adım: değerlendirme günleri adıma göre."""
    for step in (1, 5, 21):
        con = engine.connect(site, "256MB", 1)
        engine.run_all(con, step, RF, ["bist"])
        gaps = con.execute(
            "SELECT DISTINCT gi FROM grid_bist WHERE is_eval ORDER BY gi LIMIT 3"
        ).fetchall()
        idx = con.execute("SELECT i FROM grid_bist WHERE is_eval ORDER BY i LIMIT 3").fetchall()
        assert [g[0] for g in gaps] == [0, 1, 2]
        assert idx[1][0] - idx[0][0] == step
        con.close()


# ----------------------------------------------------------------- ileriye dönük kayıt
def test_write_once_never_overwrites(tmp_path):
    path = tmp_path / "x.parquet"
    t1 = pa.table({"a": [1]})
    assert paper.write_once(path, t1)
    assert not paper.write_once(path, pa.table({"a": [2]}))
    import pyarrow.parquet as pq

    assert pq.read_table(path).column("a").to_pylist() == [1]
    assert not os.access(path, os.W_OK) or os.geteuid() == 0


def test_paper_record_and_score(site, tmp_path):
    folder = _copy(site, tmp_path / "p")
    con = engine.connect(folder, "256MB", 1)
    engine.run_all(con, 15, RF)
    # Son gün kaydı: portföydeki evren dışı hisse de yazılır
    out = paper.record(con, folder, {"bist": {"ZZZ30"}}, now=datetime(2026, 12, 18, 20, tzinfo=UTC))
    assert set(out) == {"bist", "abd"}
    again = paper.record(con, folder, now=datetime(2026, 12, 19, tzinfo=UTC))
    assert all("zaten" in v for v in again.values())
    # Geçmiş bir gün için elle kayıt: biri zamanında, biri işlem günü kapanışından sonra
    day = date(2026, 9, 1)
    rows = con.execute(
        "SELECT s, market, d, k, signal, score FROM sig WHERE market = 'bist' AND in_uni "
        "AND signal IN ('AL', 'SAT') AND d = (SELECT max(d) FROM sig WHERE d <= ? AND market = 'bist' AND is_eval)",
        [day],
    ).fetchall()
    assert rows
    d0 = rows[0][2]
    recs = []
    for i, (s, m, d, k, sg, sc) in enumerate(rows):
        logged = datetime(d.year, d.month, d.day, 17, tzinfo=UTC) + (
            timedelta(days=5) if i == 0 else timedelta(0)
        )
        recs.append(
            {
                "strategy": s,
                "market": m,
                "date": d,
                "symbol": k,
                "signal": sg,
                "score": sc,
                "in_universe": True,
                "portfolio": False,
                "logged_at": logged,
                "step": 15,
            }
        )
    assert paper.write_once(
        paper.path_for(folder, "bist", d0), pa.Table.from_pylist(recs, paper.SCHEMA)
    )
    sc = paper.score(con, folder)
    daily = [
        r
        for r in sc["karne"]
        if r["market"] == "bist" and r["freq"] == "gunluk" and r["h"] == 15 and r["side"] == "ALL"
    ]
    assert sum(r["n"] for r in daily) == len(recs) - 1  # geç yazılan kayıt sayılmaz
    late = {r["strategy"]: r["late"] for r in sc["logged"] if r["market"] == "bist"}
    assert sum(late.values()) == 1
    # Puan: geçmiş testteki net getiriyle aynı yöntem
    s, m, d, k, sg, _ = rows[1]
    g = con.execute(
        "SELECT g FROM pg WHERE strategy = ? AND symbol = ? AND date = ? AND h = 15 AND freq = 'gunluk'",
        [s, k, d],
    ).fetchone()[0]
    fw = con.execute(
        "SELECT p_in, p_15, b_in, b_15 FROM fwd_bist WHERE k = ? AND d = ?", [k, d]
    ).fetchone()
    gross = (1 if sg == "AL" else -1) * ((fw[1] / fw[0]) / (fw[3] / fw[2]) - 1)
    assert g == pytest.approx(gross - 2 * R.MARKETS["bist"].cost)
    con.close()


def test_paper_entry_due_without_next_day_in_data():
    """İşlem günü veride yokken son tarih takvimden tahmin edilir (17.12 kaydı 21.12'de)."""
    # Perşembe 17.12 sinyali: işlem cuma 18.12 kapanışı (BIST 18:00 TSİ = 15:00 UTC)
    assert paper.entry_due("bist", date(2026, 12, 17), None) == datetime(
        2026, 12, 18, 15, tzinfo=UTC
    )
    # Cuma 18.12 sinyali: işlem pazartesi 21.12 kapanışı (New York 16:00 = 21:00 UTC)
    assert paper.entry_due("abd", date(2026, 12, 18), None) == datetime(
        2026, 12, 21, 21, tzinfo=UTC
    )
    # NYSE tatili atlanır (24.12 perşembe -> 25.12 Noel kapalı -> 28.12 pazartesi)
    assert paper.entry_due("abd", date(2026, 12, 24), None).date() == date(2026, 12, 28)
    # BIST sabit tatili (29 Ekim) atlanır
    assert paper.entry_due("bist", date(2026, 10, 28), None).date() == date(2026, 10, 30)
    # Veride gün varsa o kullanılır
    assert paper.entry_due("bist", date(2026, 12, 17), date(2026, 12, 21)).date() == date(
        2026, 12, 21
    )


def test_paper_late_record_flagged_before_entry_day_arrives(site, tmp_path):
    """Son veri gününün kaydı işlem günü kapanışından sonra yazılırsa, o gün veriye gelmeden
    de 'geç' sayılır ve karneye girmez; zamanında yazılan kayıt 'bekliyor' olur."""
    for when, late in ((None, False), ("late", True)):
        folder = _copy(site, tmp_path / f"p{late}")
        con = engine.connect(folder, "256MB", 1)
        engine.run_all(con, 15, RF)
        last = con.execute("SELECT max(d) FROM sig WHERE market = 'bist'").fetchone()[0]
        now = datetime(last.year, last.month, last.day, 16, tzinfo=UTC)  # aynı gün 19:00 TSİ
        if when == "late":
            now += timedelta(days=10)
        paper.record(con, folder, now=now)
        sc = paper.score(con, folder)
        rows = [r for r in sc["logged"] if r["market"] == "bist"]
        assert rows and all(r["waiting"] == r["logged"] for r in rows)
        assert all((r["late"] == r["logged"]) is late for r in rows)
        assert all(r["late"] == 0 for r in rows) is not late
        con.close()


# ----------------------------------------------------------------- derleyici ve sayfalar
def test_build_writes_tables_and_skips_unchanged(built):
    for t in B.TABLES:
        assert (built / f"{t}.parquet").exists()
    meta = B.read_meta(built)
    assert set(meta["markets"]) == {"bist", "abd"} and meta["signals"] > 0
    again = B.build(built)
    assert again.get("skipped") == "girdi değişmedi"
    with B._lock(built) as ok:
        assert ok
        assert B.build(built).get("skipped") == "başka bir derleme sürüyor"


def test_pages_read_prebuilt_tables_only(built, client, monkeypatch):
    def boom(*a, **k):  # type: ignore[no-untyped-def]
        raise AssertionError("sayfa isteğinde strateji hesabı yapılmamalı")

    monkeypatch.setattr(engine, "run_all", boom)
    monkeypatch.setattr(report, "evaluate", boom)
    page = client.get("/sinyaller").text
    assert "Strateji sinyalleri" in page and "Fiyat 200 günlük ortalamanın üstünde" in page
    assert "yatırım tavsiyesi değildir" in page and "Geçmiş performans geleceği göstermez" in page
    assert "2024'ten beri" in page and "Canlı sınav" in page
    # Teknik ölçüler ekranda değil, tablolarda ve docs/STRATEJI_SONUCLAR.md'de
    assert "Deflated Sharpe" not in page and "p değeri" not in page
    for q in ("?pazar=abd", "?pazar=x", "?pazar=abd&ufuk=5&donem=test"):
        assert client.get("/sinyaller" + q).status_code == 200
    assert "hayatta kalma yanlılığı" in client.get("/sinyaller?pazar=abd").text
    detail = client.get("/bist/AAA01").text
    assert 'id="strateji"' in detail and "Strateji sinyalleri" in detail
    assert "pencerelerin %" in detail and "Geçmiş performans geleceği göstermez" in detail
    assert 'id="strateji"' in client.get("/abd/U000").text


def test_card_matches_tables(built):
    c = view.card("bist", "AAA01")
    assert c and c["ready"] and c["rows"]
    keys = [r["key"] for r in c["rows"]]
    assert keys[0] == "trend" and "karlilik" in keys
    kar = next(r for r in c["rows"] if r["key"] == "karlilik")
    assert kar["status"] == "veri_yok"  # sentetik bilançoda brüt kâr ve varlık sütunu yok
    trend = next(r for r in c["rows"] if r["key"] == "trend")
    assert trend["signal"] in R.SIGNALS and trend["record"].startswith("Son 5 yılda")
    assert view.card("bist", "YOK99")["rows"]  # bilinmeyen hisse: satırlar sinyalsiz
    shown = c["backed"] + c["other"]
    assert all(r["signal"] for r in shown)
    assert all(r["status"] in view.BACKED for r in c["backed"])
    assert not any(r["status"] in view.BACKED for r in c["other"])


def test_portfolio_card_shows_only_backed_rules(built, monkeypatch):
    """Portföyde yalnızca kanıtı olan kurallar; kanıtsız pazar tek cümleyle söylenir."""
    held = [("bist", "AAA01"), ("abd", "U000")]
    status = {("trend", "bist"): "zayif", ("momentum", "bist"): "yaramadi"}
    monkeypatch.setattr(view, "status_of", lambda k, m: status.get((k, m), "yetersiz"))
    pf = view.portfolio_card(held)
    assert [t["label"] for t in pf["tables"]] == ["BIST"] and pf["without"] == ["ABD"]
    table = pf["tables"][0]
    assert [r["key"] for r in table["rules"]] == ["trend"]
    assert [r["symbol"] for r in table["rows"]] == ["AAA01"]
    assert table["rows"][0]["cells"][0]["signal"] in R.SIGNALS

    monkeypatch.setattr(view, "status_of", lambda k, m: "yaramadi")
    pf = view.portfolio_card(held)
    assert not pf["tables"] and pf["without"] == ["BIST", "ABD"]


def test_missing_signals_say_why(built, capsys):
    """Sinyal üretmeyen stratejinin nedeni kayıtta ve görev çıktısında; ekranı kalabalıklaştırmaz."""
    from app.strategies import __main__ as cli
    from app.strategies import diagnose

    cov = {(c["strategy"], c["market"]): c for c in B.read_meta(built)["coverage"]}
    assert set(cov) == {(k, m) for k in R.BACKTESTED for m in ("bist", "abd")}
    assert cov["trend", "bist"]["latest"] > 0 and cov["trend", "bist"]["source"] is None
    for m, table in (
        ("bist", "KAP bilanço içerikleri"),
        ("abd", "tarihli SEC bilanço kayıtları"),
    ):
        assert cov["karlilik", m]["reason"] == f"Kaynak veri henüz gelmedi: {table}."
        assert table in view.why_none("karlilik", m)
    kar = next(r for r in view.card("bist", "AAA01")["rows"] if r["key"] == "karlilik")
    assert kar["signal"] is None and "KAP bilanço içerikleri" in kar["why"]
    # Strateji üretiyor, yalnızca bu hissede yok: hisseye özgü olağan neden
    assert view.why_none("trend", "bist") == "200 günlük fiyat geçmişi yok"

    item = {"strategy": "karlilik", "market": "bist", "universe": 100, "scored": 12, "latest": 0}
    src = {"name": "x", "rows": 9, "stocks": 3, "first": date(2026, 8, 1), "last": None}
    assert "100 hissenin 12 tanesinde" in diagnose.reason({**item, "source": src}, None)
    text = diagnose.reason({**item, "latest": 40, "source": src}, {"n": 80, "dates": 7})
    assert "80 sinyal, 7 değerlendirme günü" in text and "01.08.2026" in text
    assert diagnose.reason({**item, "latest": 40, "source": src}, {"n": 900, "dates": 90}) is None

    assert cli.main(["calistir"]) == 0
    out = capsys.readouterr().out
    assert "girdi değişmedi" in out
    assert all(f"{m:4s} {k:16s}" in out for k, m in cov)


def test_verdict_and_summary_are_plain_and_honest():
    """Baştaki cümle, durumların söylediğinden iyimser olamaz."""

    def row(short: str, status: str, signal: str = "AL") -> dict:
        return {"short": short, "status": status, "signal": signal}

    weak = view.verdict("bist", [row("A", "zayif"), row("B", "zayif"), row("C", "yaramadi")])
    assert weak["title"] == "BIST'te işe yaradığı kesin olan kural yok"
    assert "A ve B" in weak["text"] and "şansla" in weak["text"]
    assert "hiçbir kural işe yaramadı" in view.verdict("abd", [row("C", "yaramadi")])["title"]
    assert "yeterli veri yok" in view.verdict("abd", [row("C", "veri_yok")])["title"]
    assert "1 kural" in view.verdict("bist", [row("A", "kanit"), row("B", "zayif")])["title"]

    # Kanıtı olmayan kuralın sinyali özet cümlesine girmez
    assert "kural yok" in view.card_summary([row("A", "yaramadi", "SAT")])
    text = view.card_summary([row("A", "zayif"), row("C", "yaramadi", "SAT")])
    assert text.startswith("A AL diyor") and "zayıf" in text and "C" not in text
    assert view.card_summary([row("B", "kanit", "SAT")]) == "B SAT diyor."
    assert "demiyor" in view.card_summary([row("A", "kanit", "BEKLE")])


def test_compare_rows_sorted_and_bars_scaled(built):
    ctx = view.compare("bist")
    keys = [
        (view.STATUS_ORDER.index(r["status"]), -((r["all"] or {}).get("avg") or 0.0))
        for r in ctx["rows"]
    ]
    assert keys == sorted(keys)
    bars = [r["bar"] for r in ctx["rows"]]
    assert max(bars) == 1.0 and min(bars) >= 0.0


def test_explain_has_no_double_negative():
    text = view.explain("tsmom", {"score": -0.045})
    assert text == "12 ay getirisi risksizden %4,5 eksik"


def test_card_hidden_when_not_built(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    c = view.card("bist", "AAA01")
    assert c and not c["ready"]
    assert view.compare("bist")["ready"] is False


def test_record_text_and_locative():
    assert view.locative(40) == "%40'ında" and view.locative(50) == "%50'sinde"
    assert view.locative(100) == "%100'ünde" and view.locative(53) == "%53'ünde"
    text = view.record_text({"n": 1234, "hit": 0.55, "avg": 0.0042}, "AL")
    assert text == (
        "Son 5 yılda AL sinyalleri 15 işlem günlük pencerelerin %55'inde haklı; "
        "ortalama fazla getiri +%0,42; 1.234 sinyal."
    )
    assert view.record_text(None, "AL").startswith("Karnesi için")


def test_ai_accuracy_served_from_cache(built, monkeypatch):
    from app import ai_signals

    B.refresh_ai_accuracy(built, force=True)

    def boom():  # type: ignore[no-untyped-def]
        raise AssertionError("önbellek güncelken yeniden hesaplanmamalı")

    monkeypatch.setattr(ai_signals, "accuracy", boom)
    monkeypatch.setattr(config, "AI_ENABLED", False)  # duraklatılmışken sayfa bölümü yok (ADR-048)
    assert view.ai_accuracy() is None
    monkeypatch.setattr(config, "AI_ENABLED", True)
    acc = view.ai_accuracy()
    assert "groups" in acc
