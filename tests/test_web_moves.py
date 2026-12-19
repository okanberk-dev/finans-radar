"""Sert hareketler: piyasadan arındırma, seri birleştirme, dönemler, haber eşleme, olay kataloğu."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from app import events, moves


def series(prices, bench=None, start=date(2024, 1, 1)):
    """Art arda iş günlerinde fiyat (ve isteğe bağlı piyasa endeksi) satırları."""
    out, d = [], start
    for i, p in enumerate(prices):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        row = {"date": d, "adj_close": p, "close": p}
        if bench:
            row["bench"] = bench[i]
        out.append(row)
        d += timedelta(days=1)
    return out


def test_daily_strips_market_move():
    rows = moves.daily(series([100, 95, 104.5], bench=[100, 95, 95]))
    first, second = rows
    # Piyasa %5 düşerken %5 düşen hisse sıra dışı değildir
    assert first["ret"] == pytest.approx(-0.05) and first["abn"] == pytest.approx(0.0)
    # Piyasa yatayken %10 yükselen hisse sıra dışıdır
    assert second["mkt"] == pytest.approx(0.0) and second["abn"] == pytest.approx(0.10)
    assert second["prev_date"] == first["date"]


def test_daily_without_benchmark_and_halt_flag():
    s = series([10, 11])
    s.append({"date": s[-1]["date"] + timedelta(days=40), "adj_close": 22, "close": 22})
    rows = moves.daily(s)
    assert rows[0]["abn"] is None and rows[0]["halt"] is False
    assert rows[1]["halt"] is True  # uzun süre işlem görmedi: tek günlük hareket sayılmaz


def test_extremes_rank_by_abnormal_not_raw():
    # 2. gün: piyasa çöküşü (hisse de düşer); 6. gün: piyasa yatayken hisseye özgü düşüş
    px = [100, 92, 92, 92, 92, 92, 86.5, 86.5, 86.5, 86.5, 86.5, 86.5, 86.5]
    bench = [100, 92] + [92] * 11
    top = moves.extremes(moves.daily(series(px, bench)), k=1)
    assert top["down"][0]["ret"] == pytest.approx(86.5 / 92 - 1)
    assert top["down"][0]["kind"] == "down"
    raw = moves.extremes(moves.daily(series(px, bench)), k=1, key="ret")
    assert raw["down"][0]["ret"] == pytest.approx(-0.08)


def test_extremes_merge_limit_streaks():
    # Üç gün art arda tavan (+%10), sonra sakin günler, sonra tek günlük +%7
    px = [100, 110, 121, 133.1] + [133.1] * 8 + [142.417] + [142.417] * 3
    top = moves.extremes(moves.daily(series(px)), k=5, key="ret")
    streak, single = top["up"][0], top["up"][1]
    assert streak["days"] == 3 and streak["ret"] == pytest.approx(0.331)
    assert streak["first"] == series(px)[1]["date"] and streak["date"] == series(px)[3]["date"]
    assert streak["prev_date"] == series(px)[0]["date"]
    assert single["days"] == 1 and single["ret"] == pytest.approx(0.07)
    assert len(top["up"]) == 2 and top["down"] == []


def test_extremes_keep_nearby_days_apart_only_with_gap():
    px = [100, 104, 104, 108.16] + [108.16] * 10
    rows = moves.daily(series(px))
    assert len(moves.extremes(rows, k=5, key="ret")["up"]) == 1  # 5 işlem günü içinde tek olay
    assert len(moves.extremes(rows, k=5, key="ret", gap=1)["up"]) == 2


def test_episodes_find_rise_fall_and_recovery():
    px = [100, 150, 200, 190, 120, 100, 130, 160, 210, 215]
    eps = moves.episodes(series(px))
    up, down = eps["up"], eps["down"]
    assert up[0]["ret"] == pytest.approx(1.15)  # 100 -> 215 (dipten sonra süren yükseliş)
    assert up[0]["ongoing"] is True
    assert up[1]["ret"] == pytest.approx(1.0)  # 100 -> 200
    assert down[0]["ret"] == pytest.approx(-0.5)  # 200 -> 100
    s = series(px)
    assert (down[0]["start"], down[0]["end"]) == (s[2]["date"], s[5]["date"])
    assert down[0]["recovered"] == s[8]["date"]  # eski zirve 210 ile aşıldı
    assert down[0]["recovery_days"] == (s[8]["date"] - s[5]["date"]).days


def test_episodes_ignore_small_wiggles():
    assert moves.episodes(series([100, 110, 95, 105, 98, 112])) == {
        "up": [
            {
                "start": date(2024, 1, 1),
                "end": date(2024, 1, 8),
                "ret": pytest.approx(0.12),
                "days": 7,
                "ongoing": True,
            }
        ],
        "down": [],
    }


def test_attach_news_uses_previous_session_window():
    s = series([100] * 70 + [118] + [118] * 5, bench=[100] * 76)
    story_moves = moves.daily(s)
    jump = moves.extremes(story_moves, k=1)["up"]
    day = jump[0]["date"]
    news = [
        {
            "publish_ts": datetime.combine(
                jump[0]["prev_date"], datetime.min.time().replace(hour=19)
            ),
            "subject": "Seans sonrası açıklama",
            "disclosure_class": "DG",
        },
        {
            "publish_ts": datetime.combine(day, datetime.min.time().replace(hour=9)),
            "subject": "Özel durum",
            "disclosure_class": "ODA",
        },
        {
            "publish_ts": datetime.combine(day + timedelta(days=1), datetime.min.time()),
            "subject": "Ertesi gün",
            "disclosure_class": "ODA",
        },
        {
            "publish_ts": datetime.combine(day - timedelta(days=20), datetime.min.time()),
            "subject": "Eski",
            "disclosure_class": "ODA",
        },
    ]
    moves.attach_news(jump, news, "bist", "AAA hisse")
    # Özel durum açıklaması önce; hareketten sonraki ve çok önceki bildirimler alınmaz
    assert [n["subject"] for n in jump[0]["news"]] == ["Özel durum", "Seans sonrası açıklama"]
    assert jump[0]["news_more"] == 0 and jump[0]["with_market"] is False
    assert "tbm=nws" in jump[0]["search"] and "AAA+hisse" in jump[0]["search"]


def test_stock_story_loads_only_selected_windows():
    s = series([100] * 70 + [118] + [118] * 5, bench=[100] * 76)
    asked = []

    def load(windows):
        asked.extend(windows)
        return []

    story = moves.stock_story(s, "bist", "AAA", "AAA Sanayi", load)
    assert story["has_bench"] and story["top"]["up"][0]["ret"] == pytest.approx(0.18)
    assert asked == [(story["top"]["up"][0]["prev_date"], story["top"]["up"][0]["date"])]
    assert story["pins"] == [
        {"d": s[70]["date"], "v": pytest.approx(0.18), "a": pytest.approx(0.18), "k": "up"}
    ]
    assert moves.stock_story(s[:30], "bist", "AAA", "AAA", load) is None  # çok kısa geçmiş


def test_context_matches_curated_event_and_crisis():
    tags = moves.context({"date": date(2001, 2, 21)}, "bist")
    assert tags[0]["kind"] == "event" and tags[0]["move"] == pytest.approx(-0.1811)
    assert any(t["kind"] == "crisis" for t in tags)
    # Seri birleşmişse serinin günlerindeki olaylar da bulunur
    streak = moves.context({"first": date(2001, 2, 19), "date": date(2001, 2, 21)}, "bist")
    assert [t["day"] for t in streak if t["kind"] == "event"] == [
        date(2001, 2, 19),
        date(2001, 2, 21),
    ]
    # Türkiye olayı ABD hissesinin bağlamına karışmaz
    us = moves.context({"date": date(2001, 2, 21)}, "abd")
    assert all(t.get("region") != "TR" for t in us)


def test_search_url_has_date_range():
    url = moves.search_url("THYAO Türk Hava Yolları", date(2024, 3, 13), date(2024, 3, 15))
    assert url.startswith("https://www.google.com/search?q=THYAO+T")
    assert "cd_min%3A03%2F13%2F2024" in url and "cd_max%3A03%2F15%2F2024" in url


def test_event_catalog_is_consistent():
    keys = [(e.day, e.region) for e in events.EVENTS]
    assert len(keys) == len(set(keys)), "aynı gün ve bölge için birden çok kayıt"
    for e in events.EVENTS:
        assert e.region in ("TR", "US")
        assert date(1929, 1, 1) <= e.day <= date(2026, 12, 31)
        assert e.day.weekday() < 5, f"{e.day} hafta sonu"
        assert e.url.startswith("https://") and e.source and e.title and len(e.text) > 40
        assert e.move is None or 0.005 < abs(e.move) < 0.25, (e.day, e.move)
        for name, url in e.also:
            assert name and url.startswith("https://") and url != e.url, (e.day, name)
    assert sum(e.region == "TR" for e in events.EVENTS) >= 40
    assert sum(e.region == "US" for e in events.EVENTS) >= 40


def test_extra_sources_reach_the_page_data():
    # rakamı bir kaynak, nedeni başka bir kaynak veriyorsa ikisi de gösterilir
    ev = events.on(date(2008, 10, 10), "TR")
    assert ev["source"] and len(ev["also"]) == 1
    ctx = moves.context({"date": date(2008, 10, 10)}, "bist")
    assert ctx[0]["kind"] == "event" and ctx[0]["also"] == ev["also"]
    row = next(
        r for g in moves.catalog("bist") for r in g["rows"] if r["day"] == date(2008, 10, 10)
    )
    assert row["also"] == ev["also"]


def test_catalog_groups_by_year_newest_first():
    cat = moves.catalog("abd")
    years = [g["year"] for g in cat]
    assert years == sorted(years, reverse=True)
    assert all(r["region"] == "US" and "search" in r for g in cat for r in g["rows"])
    black_monday = [r for g in cat if g["year"] == 1987 for r in g["rows"]]
    assert min(r["move"] for r in black_monday) < -0.2


def test_streak_does_not_bridge_a_trading_halt():
    # +%8, ardından üç haftalık askı ve -%50 açılış (askı günü listeden çıkarılır), sonra +%9:
    # iki yükseliş art arda gün değildir, tek seri sayılmamalı
    s = series([100] * 5 + [108])
    reopen = s[-1]["date"] + timedelta(days=21)
    s.append({"date": reopen, "adj_close": 54.0, "close": 54.0})
    s.append({"date": reopen + timedelta(days=1), "adj_close": 58.86, "close": 58.86})
    s += series([58.86] * 6, start=reopen + timedelta(days=2))
    rows = [m for m in moves.daily(s) if not m["halt"]]
    ups = moves.extremes(rows, k=5, key="ret", gap=1)["up"]
    assert [u["days"] for u in ups] == [1, 1]
    assert sorted(round(u["ret"], 3) for u in ups) == [0.08, 0.09]
    for u in ups:
        assert u["first"] == u["date"]
