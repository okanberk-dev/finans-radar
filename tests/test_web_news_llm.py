"""Haber puanı (ADR-042 haber_llm): kapsam, sıra, bütçe, ileriye dönüklük, doğrulama, zamanlama.

Ağa çıkmaz: Anthropic istemcisinin yerine sahte istemci kullanılır, ücretli çağrı yapılmaz.
Haber satırları sahte sorgu fonksiyonlarıyla verilir; sentetik sitenin tabloları değişmez.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from app import ai_signals as ai
from app import config, news_llm, portfolio
from app.strategies import build as B
from app.strategies import engine, paper, view

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)  # pazartesi 15:00 TSİ, 07:00 New York
FILES = (
    news_llm.SCORES,
    news_llm.STATE,
    ai.JOBS,
    ".ai.lock",
    portfolio.FILE,
    f"{B.NEWS}.parquet",
)


@pytest.fixture
def news_dir(site, monkeypatch):
    monkeypatch.setattr(config, "AI_ENABLED", True)  # canlıda duraklatılmış (ADR-048)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-anahtar")
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", 5.0)
    monkeypatch.setattr(config, "NEWS_LLM_ENABLED", True)
    monkeypatch.setattr(config, "NEWS_LLM_SCOPE", "portfoy")
    monkeypatch.setattr(config, "NEWS_LLM_MARKETS", ("abd", "bist"))
    monkeypatch.setattr(config, "NEWS_LLM_MAX_AGE_HOURS", 24.0)
    monkeypatch.setattr(config, "NEWS_LLM_DAILY_USD", 0.25)
    monkeypatch.setattr(config, "WATCHLIST_US", "W001")
    monkeypatch.setattr(config, "PORTFOLIO_SEED", "")

    def no_network():
        raise AssertionError("testte gerçek Anthropic istemcisi kurulmamalı")

    monkeypatch.setattr(ai, "_client", no_network)
    monkeypatch.setattr(news_llm, "_refresh_cards", lambda: None)
    for n in FILES:
        (site / n).unlink(missing_ok=True)
    portfolio.save(
        portfolio.from_payload(
            [
                {"symbol": "U001", "market": "abd", "qty": 10},
                {"symbol": "AAA01", "market": "bist", "qty": 100},
                {"symbol": "U030", "market": "abd", "qty": 0},
            ]
        )
    )
    yield site
    for n in FILES:
        (site / n).unlink(missing_ok=True)


# ----------------------------------------------------------------- sahte haber ve istemci
def kap(index: int, symbol: str, ts: datetime, subject: str = "Yeni İş İlişkisi") -> dict:
    """KAP satırı; saat dilimsiz zaman İstanbul saatidir."""
    return {
        "disclosure_index": index,
        "publish_ts": ts,
        "symbol": symbol,
        "company": f"{symbol} A.Ş.",
        "subject": subject,
        "summary": "Şirketimiz yeni bir tedarik sözleşmesi imzalamıştır.",
        "disclosure_type": "ODA",
        "disclosure_category": "ODA",
        "is_late": False,
    }


def sec(n: int, ticker: str, ts: datetime | None, items: str = "8.01,9.01") -> dict:
    """SEC 8-K satırı; saat dilimsiz zaman UTC'dir."""
    return {
        "ticker": ticker,
        "form": "8-K",
        "filing_date": (ts or NOW).date(),
        "accepted_ts": ts,
        "items": items,
        "description": "Current report",
        "url": f"https://www.sec.gov/Archives/edgar/data/1/{n:010d}26{n:06d}/x.htm",
    }


@pytest.fixture
def feed(monkeypatch):
    rows: dict[str, list[dict]] = {"kap": [], "sec": []}
    monkeypatch.setattr(news_llm, "_kap_rows", lambda since: list(rows["kap"]))
    monkeypatch.setattr(news_llm, "_sec_rows", lambda since: list(rows["sec"]))
    return rows


def message(data: Any = None, *, stop: str = "end_turn", category: str | None = None):
    text = data if isinstance(data, str) else json.dumps(data or {"score": 0.7, "reason": "iyi"})
    return SimpleNamespace(
        model=news_llm.MODEL,
        stop_reason=stop,
        stop_details=SimpleNamespace(category=category) if category else None,
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
        usage=SimpleNamespace(
            input_tokens=300,
            output_tokens=60,
            cache_creation_input_tokens=0,
            cache_read_input_tokens=1100,
        ),
    )


class FakeBatches:
    def __init__(self, reply):
        self.reply, self.created, self.status = reply, [], {}

    def create(self, requests):
        bid = f"msgbatch_h{len(self.created) + 1:03d}"
        self.created.append((bid, list(requests)))
        self.status[bid] = "in_progress"
        return SimpleNamespace(id=bid, processing_status="in_progress")

    def retrieve(self, bid):
        return SimpleNamespace(id=bid, processing_status=self.status[bid])

    def results(self, bid):
        for r in reversed(dict(self.created)[bid]):
            yield SimpleNamespace(custom_id=r["custom_id"], result=self.reply(r))

    def finish(self):
        for bid in self.status:
            self.status[bid] = "ended"


def fake_client(reply=None):
    ok = lambda r: SimpleNamespace(type="succeeded", message=message())  # noqa: E731
    return SimpleNamespace(messages=SimpleNamespace(batches=FakeBatches(reply or ok)))


def _sent(client) -> list[str]:
    return [
        json.loads(r["params"]["messages"][0]["content"].split("\n", 3)[-1])["symbol"]
        for _, reqs in client.messages.batches.created
        for r in reqs
    ]


def _enable(at: datetime) -> None:
    ai._write(news_llm.STATE, {"enabled_at": news_llm._iso(at)})


# ----------------------------------------------------------------- istek biçimi
def test_request_uses_haiku_batch_structured_output_and_cached_prompt():
    p = news_llm.params("Bu haberi puanla.")
    assert p["model"] == "claude-haiku-5-5" and p["max_tokens"] >= 512
    assert p["output_config"] == {
        "effort": "low",
        "format": {"type": "json_schema", "schema": news_llm.SCHEMA},
    }
    assert p["system"] == [
        {"type": "text", "text": news_llm.SYSTEM, "cache_control": {"type": "ephemeral"}}
    ]
    assert "thinking" not in p and "temperature" not in p and "tool_choice" not in p
    # Haiku 5.5'in en küçük önbellek öneki 512 token: sistem istemi bundan uzun
    assert len(news_llm.SYSTEM) / 4 > 700
    assert "yatırım tavsiyesi değildir" in news_llm.SYSTEM
    s = news_llm.SCHEMA
    assert s["additionalProperties"] is False and set(s["required"]) == set(s["properties"])
    assert not {"minimum", "maximum"} & set(s["properties"]["score"])


def test_validate_and_parse_reject_bad_answers():
    v = news_llm.validate
    assert v({"score": 0.7, "reason": " olumlu "}) == {"score": 0.7, "reason": "olumlu"}
    assert v({"score": 1.03, "reason": ""})["score"] == 1.0  # yuvarlama payı kırpılır
    assert v({"score": -1.04, "reason": ""})["score"] == -1.0
    for bad in (1.5, -2, "0.7", True, None, math.nan, math.inf):
        assert v({"score": bad, "reason": "x"}) is None
    assert v([0.7]) is None and v({"reason": "x"}) is None
    parse = lambda m: ai.parse(m, check=v)  # noqa: E731
    assert parse(message({"score": -0.6, "reason": "dava"})) == (
        "ok",
        {"score": -0.6, "reason": "dava"},
    )
    assert parse(message(stop="max_tokens"))[0] == "kesik"
    assert parse(message(stop="refusal", category="cyber"))[0] == "ret"
    assert parse(message("puan: yüksek"))[0] == "bozuk"
    assert parse(message({"score": 3, "reason": "x"}))[0] == "bozuk"
    assert [news_llm.signal_of(x) for x in (0.5, 0.49, -0.49, -0.5, None)] == [
        "AL",
        "BEKLE",
        "BEKLE",
        "SAT",
        None,
    ]


def test_cost_uses_haiku_prices_with_batch_discount():
    u = {"input_tokens": 1_000_000, "output_tokens": 1_000_000}
    assert news_llm.cost_of("claude-haiku-5-5", u) == pytest.approx((0.10 + 0.50) / 2)
    # bilinmeyen model ai_signals'ın (kötümser) fiyatıyla
    assert news_llm.cost_of("x", u) == pytest.approx(ai.cost_of("x", u, batch=True))
    w = news_llm.worst_case("x" * 500)
    tokens = (len(news_llm.SYSTEM) + 500) / ai.CHARS_PER_TOKEN
    assert w == pytest.approx((tokens * 0.125 + news_llm.MAX_TOKENS * 0.5) / 1e6 / 2)
    assert w < 0.001


# ----------------------------------------------------------------- açma, kapsam, bütçe
def test_paused_ai_sends_no_news(news_dir, feed, monkeypatch):
    """Ana anahtar kapalıyken (ADR-048) haber puanı kendi ayarı açık olsa da istek atmaz."""
    feed["sec"].append(sec(1, "U001", (NOW - timedelta(hours=1)).replace(tzinfo=None)))
    monkeypatch.setattr(config, "AI_ENABLED", False)
    c = fake_client()
    assert news_llm.run(c, NOW)["status"] == "duraklatıldı"
    assert c.messages.batches.created == [] and ai._jobs() == []
    assert not (news_dir / news_llm.STATE).exists()
    assert news_llm.status(NOW)["enabled"] is False


def test_disabled_sends_nothing_default_portfolio_scope(news_dir, feed, monkeypatch):
    feed["sec"].append(sec(1, "U001", (NOW - timedelta(hours=1)).replace(tzinfo=None)))
    monkeypatch.setattr(config, "NEWS_LLM_ENABLED", False)
    c = fake_client()
    assert news_llm.run(c, NOW)["status"] == "kapalı"
    assert c.messages.batches.created == [] and not (news_dir / news_llm.SCORES).exists()
    assert not (news_dir / news_llm.STATE).exists() and ai._jobs() == []
    # ortamda ayar yokken varsayılan açık, kapsam portföy (ayrı süreçte, ayarlar bozulmasın)
    env = {k: v for k, v in os.environ.items() if not k.startswith("NEWS_LLM_")}
    env["PYTHONPATH"] = str(Path(__file__).parents[1] / "web")
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app import config as c; print(c.NEWS_LLM_ENABLED, "
            "c.NEWS_LLM_SCOPE, c.NEWS_LLM_DAILY_USD, c.NEWS_LLM_MAX_AGE_HOURS)",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert probe.stdout.split() == ["True", "portfoy", "0.25", "48.0"]
    # anahtar yoksa da istek yok
    monkeypatch.setattr(config, "NEWS_LLM_ENABLED", True)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    assert news_llm.run(c, NOW)["status"] == "anahtar yok"


def test_portfolio_first_then_watchlist_then_liquid_and_budget_truncates(
    news_dir, feed, monkeypatch
):
    _enable(NOW - timedelta(days=1))
    t = lambda h: (NOW - timedelta(hours=h)).replace(tzinfo=None)  # noqa: E731 (UTC)
    ist = lambda h: (NOW - timedelta(hours=h)).astimezone(ai.IST).replace(tzinfo=None)  # noqa: E731
    feed["sec"] += [
        sec(1, "U020", t(9)),  # likit evren
        sec(2, "W001", t(8)),  # WATCHLIST_US
        sec(3, "U030", t(7)),  # portföyde adedi 0: izleme
        sec(4, "U001", t(2)),  # portföy
        sec(5, "ZZZ99", t(2)),  # kapsam dışı
    ]
    feed["kap"].append(kap(9001, "AAA01", ist(3)))  # BIST portföy
    monkeypatch.setattr(news_llm, "liquid_universe", lambda: [("abd", "U020"), ("abd", "U001")])

    monkeypatch.setattr(config, "NEWS_LLM_SCOPE", "portfoy")
    items = news_llm.candidates(NOW, ai._read(news_llm.STATE, {}))
    assert [(i["symbol"], i["role"]) for i in items] == [
        ("AAA01", "portföy"),
        ("U001", "portföy"),
        ("W001", "izleme"),  # aynı grupta eskiden yeniye (pencereden önce çıkacak olan önce)
        ("U030", "izleme"),
    ]
    monkeypatch.setattr(config, "NEWS_LLM_SCOPE", "likit")
    items = news_llm.candidates(NOW, ai._read(news_llm.STATE, {}))
    assert [i["symbol"] for i in items] == ["AAA01", "U001", "W001", "U030", "U020"]
    assert items[0]["id"] == "kap:9001" and items[1]["id"] == "sec:0000000004-26-000004"

    # haber sınırı yalnızca üç habere yetiyor: önce portföy ve ilk izleme, likit sıra bekler
    costs = [news_llm.worst_case(news_llm.message_text(i)) for i in items]
    monkeypatch.setattr(config, "NEWS_LLM_DAILY_USD", sum(costs[:3]) + costs[3] / 2)
    c = fake_client()
    out = news_llm.run(c, NOW)
    assert out["status"] == "tamam", out
    assert _sent(c) == ["AAA01", "U001", "W001"] and out["over_budget"] == 2
    job = ai._jobs()[0]
    assert job["kind"] == "haber" and job["day"] == "2026-12-21" and job["status"] == "gönderildi"
    assert job["reserved"] == pytest.approx(sum(costs[:3]), abs=1e-6)
    # ortak defter: Claude sinyallerinin harcaması haber rezervini içerir
    assert ai.spent("2026-12-21") == pytest.approx(job["reserved"], abs=1e-6)
    # ai_signals kendi toplayıcısında haber işine dokunmaz
    assert ai.collect(c, NOW) == [] and ai._jobs()[0]["status"] == "gönderildi"
    r = c.messages.batches.created[0][1][0]
    assert r["params"]["model"] == "claude-haiku-5-5" and len(r["custom_id"]) <= 64


def test_shared_daily_cap_is_never_exceeded(news_dir, feed, monkeypatch):
    _enable(NOW - timedelta(days=1))
    feed["sec"].append(sec(4, "U001", (NOW - timedelta(hours=2)).replace(tzinfo=None)))
    # Claude sinyalleri bugünkü tavanın neredeyse tamamını ayırmış
    ai._write(
        ai.JOBS,
        [
            {
                "id": "b1",
                "day": "2026-12-21",
                "status": "gönderildi",
                "reserved": 4.9999,
                "cost": None,
            }
        ],
    )
    c = fake_client()
    out = news_llm.run(c, NOW)
    assert out["submitted"] == [] and out["over_budget"] == 1 and c.messages.batches.created == []
    assert news_llm.budget_left("2026-12-21") == pytest.approx(0.0001)
    # tavan kapalıysa (0) hiç istek yok
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", 0.0)
    ai._write(ai.JOBS, [])
    out = news_llm.run(c, NOW)
    assert out["status"] == "bütçe kapalı" and c.messages.batches.created == []


def test_scores_recorded_once_and_never_rescored(news_dir, feed):
    _enable(NOW - timedelta(days=1))
    t = (NOW - timedelta(hours=2)).replace(tzinfo=None)
    feed["sec"] += [sec(4, "U001", t), sec(6, "U030", t, items="2.02,9.01")]
    feed["kap"].append(
        kap(9001, "AAA01", (NOW - timedelta(hours=1)).astimezone(ai.IST).replace(tzinfo=None))
    )

    def reply(r):
        if r["custom_id"].endswith("U030"):
            return SimpleNamespace(type="succeeded", message=message(stop="refusal", category="x"))
        if r["custom_id"].endswith("AAA01"):
            return SimpleNamespace(type="errored", error=SimpleNamespace(type="api_error"))
        return SimpleNamespace(type="succeeded", message=message({"score": 0.8, "reason": "iyi"}))

    c = fake_client(reply)
    assert len(news_llm.run(c, NOW)["submitted"]) == 1
    # sonuç gelmeden aynı haber yeniden gönderilmez
    assert news_llm.run(c, NOW + timedelta(minutes=30))["submitted"] == []
    c.messages.batches.finish()
    out = news_llm.run(c, NOW + timedelta(hours=1))
    assert out["collected"][0]["outcome"] == {"ok": 1, "ret": 1, "errored": 1}
    assert out["submitted"] == []  # hiçbiri yeniden gönderilmez (hata ve ret dahil)
    recs = news_llm.scores()
    assert len(recs) == 3 and len({(r["id"], r["symbol"]) for r in recs}) == 3
    ok = next(r for r in recs if r["status"] == "ok")
    assert ok["id"] == "sec:0000000004-26-000004" and ok["market"] == "abd"
    assert ok["symbol"] == "U001" and ok["score"] == 0.8 and ok["signal"] == "AL"
    assert ok["published_ts"] == "2026-12-21T10:00:00+00:00"
    assert ok["scored_at"] == "2026-12-21T13:00:00+00:00" and ok["model"] == news_llm.MODEL
    expected = news_llm.cost_of(news_llm.MODEL, message().usage)
    assert ok["cost_usd"] == pytest.approx(expected, abs=1e-6)
    ret = next(r for r in recs if r["status"] == "ret")
    assert ret["score"] is None and ret["signal"] is None and ret["refusal"] == "x"
    err = next(r for r in recs if r["status"] == "errored")
    assert err["cost_usd"] == 0.0
    # gerçek maliyet ayrılanın yerine geçer
    assert ai._jobs()[0]["cost"] == pytest.approx(2 * expected, abs=1e-6)
    assert (news_dir / news_llm.SCORES).stat().st_mode & 0o777 == 0o600
    news_llm.run(c, NOW + timedelta(hours=2))
    assert len(news_llm.scores()) == 3 and len(c.messages.batches.created) == 1


def test_forward_only_ignores_news_before_enable_and_older_than_window(news_dir, feed):
    c = fake_client()
    feed["sec"].append(sec(1, "U001", (NOW - timedelta(hours=1)).replace(tzinfo=None)))
    out = news_llm.run(c, NOW)  # ilk açılış: açılış anından önceki haber puanlanmaz
    assert out["submitted"] == []
    assert ai._read(news_llm.STATE, {})["enabled_at"] == "2026-12-21T12:00:00+00:00"
    later = NOW + timedelta(hours=30)
    feed["sec"] += [
        sec(2, "U001", (NOW + timedelta(hours=1)).replace(tzinfo=None)),  # 29 saat önce: eski
        sec(3, "U001", (NOW + timedelta(hours=10)).replace(tzinfo=None)),  # 20 saat önce
        sec(4, "U001", (later + timedelta(hours=3)).replace(tzinfo=None)),  # gelecekte: atlanır
    ]
    news_llm.run(c, later)
    [(_, reqs)] = c.messages.batches.created
    assert len(reqs) == 1
    assert [m["id"] for m in ai._jobs()[0]["items"].values()] == ["sec:0000000003-26-000003"]


def test_real_queries_read_site_tables_and_skip_history(news_dir):
    """Sentetik sitenin KAP ve SEC tabloları: yalnızca ODA ve 8-K; 2024-2025 haberleri bugün
    pencere dışındadır (geçmiş doldurulmaz)."""
    old = news_llm.fetch(datetime(2024, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC))
    ids = {(n["id"], n["market"], n["symbol"]) for n in old}
    assert ids == {("kap:1001", "bist", "AAA01"), ("sec:0000000001-25-000001", "abd", "U000")}
    k = next(n for n in old if n["market"] == "bist")
    assert k["published"] == datetime(2024, 3, 14, 6, 5, tzinfo=UTC)  # 09:05 İstanbul
    s = next(n for n in old if n["market"] == "abd")
    assert "Item 2.02 Results of Operations" in s["title"]
    _enable(NOW - timedelta(days=3))
    assert news_llm.candidates(NOW, ai._read(news_llm.STATE, {})) == []


def test_dry_run_needs_no_key_and_reports_worst_case(news_dir, feed, monkeypatch, capsys):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(config, "NEWS_LLM_ENABLED", False)
    feed["sec"].append(sec(4, "U001", (NOW - timedelta(hours=2)).replace(tzinfo=None)))
    out = news_llm.run(now=NOW, dry=True)
    assert out["status"] == "kuru" and [n["symbol"] for n in out["news"]] == ["U001"]
    assert 0 < out["worst_case_usd"] < 0.001 and "Bu haberi puanla" in out["sample"]
    assert not (news_dir / news_llm.STATE).exists() and ai._jobs() == []
    monkeypatch.setattr("sys.argv", ["news_llm", "--durum"])
    news_llm.main()
    assert '"enabled": false' in capsys.readouterr().out


# ----------------------------------------------------------------- strateji satırları
US_DAYS = [
    date(2026, 12, d) for d in (14, 15, 16, 17, 18, 21, 22, 23, 24, 28, 29, 30, 31)
]  # 25.12 Noel kapalı
BIST_DAYS = [date(2026, 12, d) for d in (14, 15, 16, 17, 18, 21, 22, 23, 24, 25, 28)]


def _scores(folder, recs: list[dict]) -> None:
    with open(folder / news_llm.SCORES, "w") as f:
        for i, r in enumerate(recs):
            base = {"id": f"x:{i}", "status": "ok", "scored_at": "2026-12-28T00:00:00+00:00"}
            f.write(json.dumps({**base, **r}) + "\n")


def test_first_tradable_day_respects_close_and_holidays():
    f = news_llm.first_day
    ny = lambda *a: datetime(*a, tzinfo=news_llm.MARKET_TZ["abd"])  # noqa: E731
    assert f(ny(2026, 12, 17, 15, 59), "abd", US_DAYS) == date(2026, 12, 17)
    assert f(ny(2026, 12, 17, 16, 0), "abd", US_DAYS) == date(2026, 12, 18)  # kapanıştan sonra
    assert f(ny(2026, 12, 18, 17, 0), "abd", US_DAYS) == date(2026, 12, 21)  # cuma akşamı
    assert f(ny(2026, 12, 25, 10, 0), "abd", US_DAYS) == date(2026, 12, 28)  # tatil
    assert f(ny(2026, 12, 31, 17, 0), "abd", US_DAYS) is None  # takvimde sonraki gün yok
    ist = lambda *a: datetime(*a, tzinfo=news_llm.MARKET_TZ["bist"])  # noqa: E731
    assert f(ist(2026, 12, 18, 17, 59), "bist", BIST_DAYS) == date(2026, 12, 18)
    assert f(ist(2026, 12, 18, 18, 30), "bist", BIST_DAYS) == date(2026, 12, 21)


def test_paper_rows_hold_five_trading_days_from_first_tradable_day(tmp_path):
    _scores(
        tmp_path,
        [
            # 17.12 16:30 New York (kapanıştan sonra): ilk gün 18.12
            {
                "market": "abd",
                "symbol": "U001",
                "published_ts": "2026-12-17T21:30:00+00:00",
                "score": 0.8,
            },
            # 17.12 15:00 New York (kapanıştan önce): ilk gün 17.12
            {
                "market": "abd",
                "symbol": "U002",
                "published_ts": "2026-12-17T20:00:00+00:00",
                "score": -0.5,
            },
            {
                "market": "abd",
                "symbol": "U003",
                "published_ts": "2026-12-17T20:00:00+00:00",
                "score": 0.49,
            },
            # 18.12 18:30 İstanbul (kapanıştan sonra): ilk gün pazartesi 21.12
            {
                "market": "bist",
                "symbol": "AAA01",
                "published_ts": "2026-12-18T15:30:00+00:00",
                "score": -0.9,
            },
            # puansız kayıtlar (ret, hata) sinyal üretmez
            {
                "market": "abd",
                "symbol": "U004",
                "published_ts": "2026-12-17T20:00:00+00:00",
                "score": None,
                "status": "ret",
            },
        ],
    )
    cal = {"abd": US_DAYS, "bist": BIST_DAYS}

    def rows(abd: date, bist: date) -> dict[tuple[str, str], dict]:
        out = news_llm.paper_rows(
            tmp_path,
            {"abd": abd, "bist": bist},
            cal,
            universe={("abd", "U001")},
            portfolio={"bist": {"AAA01"}},
        )
        return {(r["market"], r["symbol"]): r for r in out}

    r = rows(date(2026, 12, 18), date(2026, 12, 18))
    assert set(r) == {("abd", "U001"), ("abd", "U002"), ("abd", "U003")}  # BIST haberi henüz yok
    u1 = r[("abd", "U001")]
    assert u1 == {
        "strategy": "haber_llm",
        "market": "abd",
        "date": date(2026, 12, 18),
        "symbol": "U001",
        "signal": "AL",
        "score": 0.8,
        "in_universe": True,
        "portfolio": False,
    }
    assert r[("abd", "U002")]["signal"] == "SAT" and r[("abd", "U003")]["signal"] == "BEKLE"
    # 17.12 haberi 17, 18, 21, 22, 23 (5 işlem günü); 24.12'de düşer. 18.12 haberi 24.12'ye kadar
    r = rows(date(2026, 12, 23), date(2026, 12, 21))
    assert set(r) == {("abd", "U001"), ("abd", "U002"), ("abd", "U003"), ("bist", "AAA01")}
    assert r[("bist", "AAA01")]["signal"] == "SAT" and r[("bist", "AAA01")]["portfolio"]
    r = rows(date(2026, 12, 24), date(2026, 12, 25))
    assert set(r) == {("abd", "U001"), ("bist", "AAA01")}
    r = rows(date(2026, 12, 28), date(2026, 12, 28))  # Noel atlanır: 18.12'den 6. işlem günü
    assert set(r) == set()
    # aynı hissede daha yeni haber öncekinin yerini alır
    _scores(
        tmp_path,
        [
            {
                "market": "abd",
                "symbol": "U001",
                "published_ts": "2026-12-17T21:30:00+00:00",
                "score": 0.8,
            },
            {
                "market": "abd",
                "symbol": "U001",
                "published_ts": "2026-12-21T14:00:00+00:00",
                "score": -0.7,
                "reason": "dava",
            },
        ],
    )
    r = rows(date(2026, 12, 21), date(2026, 12, 21))
    assert r[("abd", "U001")]["signal"] == "SAT"
    detail = news_llm.paper_rows(tmp_path, {"abd": date(2026, 12, 21)}, cal, detail=True)[0]
    assert detail["xd"] == date(2026, 12, 21) and detail["reason"] == "dava"


def _strategy_folder(folder) -> None:
    """Derlenmiş gibi: meta, ölçüt takvimi (us_ew) ve haber puanları."""
    pq.write_table(
        pa.table({"date": US_DAYS[:5], "idx": [100.0 + i for i in range(5)]}),
        folder / "us_ew.parquet",
    )
    B.write_json(
        folder / B.META,
        {
            "version": B.VERSION,
            "markets": ["abd"],
            "latest": {"abd": "2026-12-18"},
            "built_at": "2026-12-18T22:00:00+00:00",
            "error": None,
        },
    )
    _scores(
        folder,
        [
            {
                "market": "abd",
                "symbol": "U001",
                "published_ts": "2026-12-17T21:30:00+00:00",
                "score": 0.8,
                "reason": "Büyük sözleşme",
            },
        ],
    )


def test_build_records_news_in_paper_log_and_cards_show_it(tmp_path, monkeypatch):
    _strategy_folder(tmp_path)
    # derleyicinin ileriye dönük kaydı: son veri gününe haber satırı eklenir
    con = duckdb.connect()
    con.execute(engine.SIG_DDL)
    con.execute(
        "INSERT INTO sig VALUES ('trend', 'abd', DATE '2026-12-18', 'U001', 0.1, NULL, NULL, "
        "'AL', true, false, true, NULL, 5)"
    )
    extra = B._news_extra(con, tmp_path, [], {"abd": {"U001"}})
    assert [(r["strategy"], r["signal"], r["portfolio"]) for r in extra] == [
        ("haber_llm", "AL", True)
    ]
    out = paper.record(con, tmp_path, {"abd": {"U001"}}, extra=extra)
    assert "2 sinyal" in out["abd"]
    logged = pq.read_table(paper.path_for(tmp_path, "abd", date(2026, 12, 18))).to_pylist()
    assert {r["strategy"] for r in logged} == {"trend", "haber_llm"}
    con.close()

    # kart tablosu: derleme beklemeden yenilenir
    assert B.refresh_news(tmp_path) == 1
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "AI_ENABLED", False)  # duraklatılmışken kartta yok (ADR-048)
    assert not [r for r in view.card("abd", "U001")["rows"] if r["key"] == "haber_llm"]
    monkeypatch.setattr(config, "AI_ENABLED", True)
    monkeypatch.setattr(config, "NEWS_LLM_ENABLED", True)
    c = view.card("abd", "U001")
    row = next(r for r in c["rows"] if r["key"] == "haber_llm")
    assert row["signal"] == "AL" and row["status"] == "ileriye"
    assert "haber puanı +0,80" in row["why"] and "Büyük sözleşme" in row["why"]
    assert "18.12.2026" in row["why"]
    assert all(r["key"] != "haber_llm" for r in view.card("abd", "U002")["rows"])
    assert [r["signal"] for r in c["news"]] == ["AL"]
    assert all(r["key"] != "haber_llm" for r in c["backed"] + c["other"])
    pf = view.portfolio_card([("abd", "U001"), ("abd", "U002")])
    assert [(r["symbol"], r["signal"]) for r in pf["news"]] == [("U001", "AL")]
    assert "Büyük sözleşme" in pf["news"][0]["why"]
    # portföyde geçerli haber yoksa satır yok
    assert not view.portfolio_card([("abd", "U002")])["news"]
