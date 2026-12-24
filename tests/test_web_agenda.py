"""Yaklaşan önemli günler: takvimler, beklenen enflasyon günü, tahmini bilanço günü (ağsız)."""

from __future__ import annotations

import shutil
from datetime import date, datetime

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from app import agenda, config, db

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=agenda.IST)


def test_next_events_are_in_order_with_istanbul_time():
    found = agenda.upcoming(NOW, limit=4)
    assert [(e["key"], e["at"].strftime("%d.%m.%Y %H:%M")) for e in found] == [
        ("tufe", "04.01.2027 10:00"),  # 3 Ocak pazar
        ("abd-tufe", "13.01.2027 16:30"),  # New York 08:30
        ("tcmb", "21.01.2027 14:00"),
        ("fed", "27.01.2027 22:00"),  # New York 14:00
    ]
    assert "Aralık" in found[0]["title"] and not found[0]["exact"]
    assert all(e["exact"] for e in found[1:])
    # Yaz saatinde New York ile fark bir saat azalır
    june = {e["key"]: e for e in agenda.upcoming(datetime(2027, 6, 9, 8, tzinfo=agenda.IST))}
    assert june["fed"]["at"].hour == 21 and june["abd-tufe"]["at"].hour == 15


@pytest.mark.parametrize(
    ("now", "wait"),
    [
        (datetime(2027, 1, 21, 23, 0, tzinfo=agenda.IST), "bugün"),
        (datetime(2027, 1, 20, 9, 0, tzinfo=agenda.IST), "yarın"),
        (datetime(2027, 1, 11, 9, 0, tzinfo=agenda.IST), "10 gün sonra"),
    ],
)
def test_wait_is_told_in_days(now, wait):  # type: ignore[no-untyped-def]
    assert next(e for e in agenda.upcoming(now) if e["key"] == "tcmb")["wait"] == wait


@pytest.mark.parametrize(
    ("year", "month", "day"),
    [(2026, 1, 5), (2026, 10, 5), (2026, 11, 3), (2026, 12, 3), (2027, 1, 4), (2027, 4, 5)],
)
def test_turkish_inflation_day_skips_the_weekend(year, month, day):  # type: ignore[no-untyped-def]
    assert agenda.cpi_day(year, month) == date(year, month, day)


def test_published_calendars_are_sane():
    for s in agenda.CALENDARS:
        assert list(s.days) == sorted(set(s.days)), s.key
        assert all(d.weekday() < 5 for d in s.days), s.key
        assert s.url.startswith("https://"), s.key
    # Ekim 2027'deki Fed toplantısında faiz kararı yok
    fed = next(s for s in agenda.CALENDARS if s.key == "fed")
    assert not any(d.year == 2027 and d.month == 10 for d in fed.days)


QUARTERS = [
    date(2025, 11, 10),
    date(2026, 3, 10),
    date(2026, 5, 11),
    date(2026, 8, 10),
    date(2026, 11, 9),
]


@pytest.mark.parametrize(
    ("days", "today", "expected"),
    [
        (QUARTERS, date(2026, 12, 24), date(2027, 3, 9)),  # yıl sonu raporu, geçen yıl 10 Mart
        (QUARTERS, date(2027, 3, 15), date(2027, 3, 9)),  # birkaç gün gecikti: hâlâ bekleniyor
        (QUARTERS, date(2027, 4, 15), None),  # veri gelmemiş: tahmin gösterilmez
        ([*QUARTERS, date(2027, 3, 2)], date(2027, 3, 15), date(2027, 5, 10)),
        ([date(2026, 11, 9)], date(2026, 12, 24), None),  # geçen yılı bilinmiyor
        ([date(2025, 11, 10), date(2026, 11, 9)], date(2026, 12, 24), None),  # arası boş
        ([], date(2026, 12, 24), None),
    ],
)
def test_next_report_follows_last_years_calendar(days, today, expected):  # type: ignore[no-untyped-def]
    found = agenda.next_report(days, today)
    assert (found.day if found else None) == expected


@pytest.fixture
def data(site, tmp_path):
    """AAA01 ve U000 dört çeyrektir rapor açıklıyor."""
    folder = tmp_path / "data"
    shutil.copytree(site, folder)
    kap = [("AAA01", 2025, 9), ("AAA01", 2025, 12), ("AAA01", 2026, 3), ("AAA01", 2026, 6)]
    kap = [*kap, ("AAA01", 2026, 9)]
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "symbol": s,
                    "year": y,
                    "period": p,
                    "publish_ts": datetime(d.year, d.month, d.day, 18, 30),
                    "filings": 1,
                }
                for (s, y, p), d in zip(kap, QUARTERS, strict=True)
            ]
        ),
        folder / "kap_report_dates.parquet",
    )
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "ticker": "U000",
                    "form": form,
                    "filing_date": d,
                    "report_date": d,
                    "accepted_ts": datetime(d.year, d.month, d.day, 21, 5),
                    "items": items,
                    "description": "",
                    "url": "https://www.sec.gov/",
                }
                for d in QUARTERS
                for form, items in (("8-K", "2.02,9.01"), ("8-K", "5.02"))
            ]
            + [
                {
                    "ticker": "U000",
                    "form": "8-K",
                    "filing_date": date(2026, 12, 1),
                    "report_date": date(2026, 12, 1),
                    "accepted_ts": datetime(2026, 12, 1, 21, 5),
                    "items": "5.02",  # yönetici değişikliği: bilanço değildir
                    "description": "",
                    "url": "https://www.sec.gov/",
                }
            ]
        ),
        folder / "sec_filings.parquet",
    )
    config.DATA_DIR = folder
    db.reload()
    yield folder
    config.DATA_DIR = site
    db.reload()


def test_report_days_come_from_the_filings(data):
    today = date(2026, 12, 24)
    for market, symbol in (("bist", "AAA01"), ("abd", "U000")):
        found = agenda.report_for(market, symbol, today)
        assert found and (found.day, found.last_year) == (date(2027, 3, 9), date(2026, 3, 10))
    assert agenda.report_for("bist", "BBB02", today) is None
    own = agenda.own_reports([("bist", "AAA01"), ("abd", "U000"), ("abd", "U001")], today)
    assert own == []  # iki aydan uzak
    own = agenda.own_reports([("bist", "AAA01"), ("abd", "U000")], date(2027, 2, 1))
    assert [(r["market"], r["symbol"]) for r in own] == [("bist", "AAA01"), ("abd", "U000")]


def test_filing_without_a_date_is_ignored(data, client):
    path = data / "sec_filings.parquet"
    rows = pq.read_table(path).to_pylist()
    rows.append({**rows[0], "filing_date": None})
    pq.write_table(pa.Table.from_pylist(rows), path)
    db.reload()
    assert agenda.report_for("abd", "U000", date(2026, 12, 24)).day == date(2027, 3, 9)
    assert client.get("/abd/U000").status_code == 200


def test_missing_tables_leave_it_empty(site, tmp_path):
    config.DATA_DIR = tmp_path
    db.reload()
    try:
        assert agenda.report_for("bist", "AAA01") is None
        assert agenda.own_reports([("abd", "U000")]) == []
        assert agenda.upcoming(NOW)
    finally:
        config.DATA_DIR = site
        db.reload()


def test_pages_show_the_dates(data, client, monkeypatch):
    monkeypatch.setattr(agenda, "now", lambda: NOW)
    page = client.get("/").text
    assert "Yaklaşan önemli günler" in page and "Merkez Bankası faiz kararı" in page
    assert "beklenen gün" in page
    for url in ("/bist/AAA01", "/abd/U000"):
        assert "9 Mart 2027" in client.get(url).text, url
    assert "Sıradaki bilanço" not in client.get("/bist/BBB02").text
