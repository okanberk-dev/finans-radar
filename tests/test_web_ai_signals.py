"""Claude tarama sinyali (ADR-040): istem, şema, Batch gönder/topla, bütçe, kayıt.

Ağa çıkmaz: Anthropic istemcisinin yerine sahte istemci kullanılır, ücretli çağrı yapılmaz.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from app import ai_signals as ai
from app import config, portfolio, realtime

SAT = datetime(2026, 12, 19, 9, 0, tzinfo=ai.IST)  # cumartesi sabahı: cuma verisi hazır
SUN = datetime(2026, 12, 20, 10, 0, tzinfo=ai.IST)
MON_SESSION = datetime(2026, 12, 21, 15, 40, tzinfo=UTC)  # 10:40 New York, seans içi

FILES = (
    ai.SIGNALS,
    ai.JOBS,
    ai.STATE,
    ai.WEEKLY,
    ".ai.lock",
    portfolio.FILE,
    realtime.CACHE,
    realtime.USAGE,
)


@pytest.fixture
def ai_dir(site, monkeypatch):
    monkeypatch.setattr(config, "AI_ENABLED", True)  # canlıda duraklatılmış (ADR-048)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-anahtar")
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", 5.0)
    monkeypatch.setattr(config, "AI_MAX_CANDIDATES", 3)
    monkeypatch.setattr(config, "AI_MAX_RELOOKS", 2)
    monkeypatch.setattr(config, "PORTFOLIO_SEED", "")
    # Kuyruk ve kayıt kodu iki pazarla sınanır; canlıda BIST açılamaz (AI_ALLOWED_MARKETS, ayrı
    # test). Adaylar burada bütün ABD evreninden; varsayılan (Nasdaq) ayrı testte
    monkeypatch.setattr(config, "AI_MARKETS", ("abd", "bist"))
    monkeypatch.setattr(config, "AI_CANDIDATE_EXCHANGE", "")

    def no_network():
        raise AssertionError("testte gerçek Anthropic istemcisi kurulmamalı")

    monkeypatch.setattr(ai, "_client", no_network)
    for n in FILES:
        (site / n).unlink(missing_ok=True)
    portfolio.save(
        portfolio.from_payload(
            [
                {"symbol": "U001", "market": "abd", "qty": 10, "cost": 20},
                {"symbol": "U010", "market": "abd", "qty": 5},
                {"symbol": "U030", "market": "abd", "qty": 0},
                {"symbol": "AAA01", "market": "bist", "qty": 100},
            ]
        )
    )
    yield site
    for n in FILES:
        (site / n).unlink(missing_ok=True)


# ----------------------------------------------------------------- sahte istemci
def answer(signal: str = "AL", price: float = 10.0) -> dict[str, Any]:
    return {
        "signal": signal,
        "confidence": "orta",
        "summary": "Momentum güçlü, değerleme makul.",
        "reasons": ["12-1 ay momentumu evrenin üst dilimde"],
        "risks": ["Oynaklık yüksek"],
        "triggers": [
            {"direction": "altına", "price": price, "action": "SAT", "note": "zarar-kes"},
            {"direction": "üstüne", "price": price * 2, "action": "YENİDEN BAK", "note": "zirve"},
        ],
        "data_notes": ["SEC bilanço verisi yok"],
    }


def message(
    data: Any = None,
    *,
    model: str = "claude-sonnet-5-5",
    stop: str = "end_turn",
    usage: tuple[int, int, int, int] = (1000, 9000, 0, 1500),
    category: str | None = None,
) -> SimpleNamespace:
    text = data if isinstance(data, str) else json.dumps(data or answer(), ensure_ascii=False)
    return SimpleNamespace(
        model=model,
        stop_reason=stop,
        stop_details=SimpleNamespace(category=category) if category else None,
        # düşünme bloğu önce gelir; metin bloğu türüne göre seçilmeli
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
        usage=SimpleNamespace(
            input_tokens=usage[0],
            output_tokens=usage[1],
            cache_creation_input_tokens=usage[2],
            cache_read_input_tokens=usage[3],
        ),
    )


class FakeBatches:
    def __init__(self, reply):
        self.reply, self.created, self.status = reply, [], {}

    def create(self, requests):
        reqs = list(requests)
        bid = f"msgbatch_{len(self.created) + 1:03d}"
        self.created.append((bid, reqs))
        self.status[bid] = "in_progress"
        return SimpleNamespace(id=bid, processing_status="in_progress")

    def retrieve(self, bid):
        return SimpleNamespace(id=bid, processing_status=self.status[bid])

    def results(self, bid):
        reqs = dict(self.created)[bid]
        for r in reversed(reqs):  # sonuçların sırası garanti değil
            yield SimpleNamespace(custom_id=r["custom_id"], result=self.reply(r))

    def finish(self):
        for bid in self.status:
            self.status[bid] = "ended"


class FakeStream:
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.msg


class FakeBeta:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def stream(self, **kw):
        self.calls.append(kw)
        return FakeStream(self.reply(kw))


def fake_client(batch_reply=None, stream_reply=None) -> SimpleNamespace:
    ok = lambda r: SimpleNamespace(type="succeeded", message=message())  # noqa: E731
    batches = FakeBatches(batch_reply or ok)
    beta = FakeBeta(stream_reply or (lambda kw: message()))
    return SimpleNamespace(
        messages=SimpleNamespace(batches=batches), beta=SimpleNamespace(messages=beta)
    )


def _symbols(reqs: list[dict[str, Any]]) -> list[str]:
    return [
        json.loads(r["params"]["messages"][0]["content"].split("\n", 4)[-1])["symbol"] for r in reqs
    ]


# ----------------------------------------------------------------- istem ve şema
def _walk(schema: Any):
    if isinstance(schema, dict):
        yield schema
        for v in schema.values():
            yield from _walk(v)
    elif isinstance(schema, list):
        for v in schema:
            yield from _walk(v)


@pytest.mark.parametrize("schema", [ai.SCHEMA, ai.SUMMARY_SCHEMA])
def test_schema_fits_structured_output_rules(schema):
    for node in _walk(schema):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
        assert not {"minimum", "maximum", "minLength", "maxLength", "minItems"} & set(node)


def test_request_params_cache_system_prompt_and_pick_models():
    p = ai.params("gunluk", "Görev: ...")
    assert p["model"] == "claude-sonnet-5-5"
    assert p["output_config"] == {
        "effort": "medium",
        "format": {"type": "json_schema", "schema": ai.SCHEMA},
    }
    assert p["system"] == [
        {"type": "text", "text": ai.SYSTEM, "cache_control": {"type": "ephemeral"}}
    ]
    assert "thinking" not in p and "temperature" not in p and "tool_choice" not in p
    # Sonnet 5.5 / Opus 5.5 önbelleği en az 512 token'lık önekte çalışır
    assert len(ai.SYSTEM) / 4 > 700
    assert "yatırım tavsiyesi değildir" in ai.SYSTEM
    weekly = ai.params("haftalik", "x")
    assert weekly["model"] == "claude-opus-5-5"
    assert weekly["output_config"]["effort"] == "medium"
    assert weekly["system"] == p["system"]  # aynı sistem istemi


def test_effort_and_limits_protect_a_small_balance():
    """Bakiye az: pahalı düşünme düzeyi yok, bir Pazar'ın en kötü hali günlük tavana (2) sığar."""
    kinds = [*ai.KINDS.values(), ai.SUMMARY]
    assert {k["effort"] for k in kinds} <= {"low", "medium"}
    assert ai.SUMMARY["effort"] == "low"  # hazır analizleri toparlar
    assert max(k["max_tokens"] for k in kinds) <= 24000
    # Pilotta en uzun Sonnet yanıtı 11.800 token'dı: sınır yanıtı kesecek kadar da kısılmaz
    assert min(k["max_tokens"] for k in kinds) >= 16000
    deep = ai.KINDS["haftalik"]
    one = ai.worst_case(deep["model"], deep["max_tokens"], ai.SYSTEM, "x" * 9000, deep["batch"])
    note = ai.worst_case(
        ai.SUMMARY["model"], ai.SUMMARY["max_tokens"], ai.SUMMARY_SYSTEM, "x" * 12000, False
    )
    assert 5 * one + note < 2.0  # beş hisselik portföy


def test_dossier_is_point_in_time(ai_dir):
    before = ai.dossier("U000", "portföy", date(2025, 5, 5), weight=0.5)
    after = ai.dossier("U000", "portföy", date(2025, 5, 10))
    assert before and after
    assert all(p["date"] <= "2025-05-05" for p in before["prices"])
    assert len(before["prices"]) == 30 and len(before["monthly"]) == 24
    # 6 Mayıs'ta yayımlanan 8-K, 5 Mayıs verisinde görünmez
    assert before["filings"] == [] and after["filings"][0]["form"] == "8-K"
    assert {"sp500", "us_ew"} <= set(before["market"])
    assert before["context"] == {"role": "portföy", "weight": 0.5}
    assert before["screen"]["name"] == "U000 Corp"
    assert ai.dossier("YOKYOK", "aday", date(2025, 5, 5)) is None
    text = ai.message_text("gunluk", before)
    assert text.startswith("Görev: Portföydeki hisse") and len(text) < 12000


def test_bist_params_use_their_own_cached_prompt():
    p = ai.params("bist100", "Görev: ...")
    assert p["model"] == "claude-sonnet-5-5" and p["output_config"]["effort"] == "medium"
    assert p["system"] == [
        {"type": "text", "text": ai.BIST_SYSTEM, "cache_control": {"type": "ephemeral"}}
    ]
    assert len(ai.BIST_SYSTEM) / 4 > 700 and "yatırım tavsiyesi değildir" in ai.BIST_SYSTEM
    # TL analizleri üç bazda (nominal, reel, USD)
    assert all(w in ai.BIST_SYSTEM for w in ("nominal TL", "reel TL", "USD bazında"))


def test_cpi_is_used_only_after_release():
    assert ai.cpi_released(date(2026, 11, 1)) == date(2026, 12, 5)
    assert ai.cpi_released(date(2026, 12, 1)) == date(2027, 1, 5)
    pts = [(date(2026, 10, 1), 100.0), (date(2026, 11, 1), 102.0)]
    assert ai.cpi_known(date(2026, 12, 4), pts) == (date(2026, 10, 1), 100.0)
    assert ai.cpi_known(date(2026, 12, 5), pts) == (date(2026, 11, 1), 102.0)
    assert ai.cpi_known(date(2026, 11, 4), pts) is None


def test_bist_dossier_three_bases_and_point_in_time(ai_dir):
    # 1002 numaralı KAP bildirimi 3 Haziran 18.30'da: o günün kapanışından sonra
    before = ai.dossier("AAA01", "portföy", date(2024, 6, 3), market="bist", weight=1.0)
    after = ai.dossier("AAA01", "portföy", date(2024, 6, 4), market="bist")
    assert before and after
    assert [k["subject"] for k in before["kap"]] == ["Yeni İş İlişkisi"]
    assert after["kap"][0]["subject"] == "Genel Kurul Toplantı Sonucu"
    assert all(p["date"] <= "2024-06-03" for p in before["prices"]) and len(before["prices"]) == 30
    assert before["screen"]["name"] == "AAA01 A.Ş." and before["screen"]["in_bist100"] == 1
    assert before["context"] == {"role": "portföy", "weight": 1.0}
    # aylık seri ve getiriler üç bazda
    assert len(before["monthly"]) == 24
    assert {"month", "try", "real", "usd"} <= set(before["monthly"][-1])
    r = before["returns"]
    assert set(r) == {"try", "real", "usd"} and set(r["try"]) == {"ret_1m", "ret_3m", "ret_12m"}
    d0, d1 = date(2023, 6, 4), date(2024, 6, 3)
    from app import db

    px = {
        row["date"]: row["adj_close"]
        for row in db.rows("SELECT date, adj_close FROM bist_prices WHERE symbol = 'AAA01'")
    }
    p0 = px[max(d for d in px if d <= d0)]
    tl = px[d1] / p0 - 1
    fx0, fx1 = ai.fx_at(max(d for d in px if d <= d0)), ai.fx_at(d1)
    assert r["try"]["ret_12m"] == pytest.approx(tl, rel=1e-3)
    assert r["usd"]["ret_12m"] == pytest.approx((1 + tl) * fx0 / fx1 - 1, rel=1e-3)
    assert r["real"]["ret_12m"] < r["try"]["ret_12m"]  # sentetik TÜFE ayda %2
    m = before["market"]
    assert {"bist_ew", "usdtry", "cpi_12m", "policy_rate"} <= set(m)
    assert m["policy_rate"] == 50.0 and m["cpi_12m"] == pytest.approx(1.02**12 - 1, rel=1e-3)
    assert set(m["bist_ew"]) >= {"level", "try", "real", "usd"}
    # bilanço yayım zamanına göre: AAA01 yıl sonu raporunu 70 gün sonra yayımlar
    early = ai.dossier("AAA01", "portföy", date(2024, 3, 8), market="bist")
    late = ai.dossier("AAA01", "portföy", date(2024, 3, 11), market="bist")
    assert early["fundamentals"][0]["report_end"] == "2022-12-31"
    assert late["fundamentals"][0]["report_end"] == "2023-12-31"
    assert len(late["fundamentals"]) == 4
    text = ai.message_text("bist", before)
    assert text.startswith("Görev: Portföydeki BIST hissesi") and len(text) < 14000
    assert ai.dossier("YOKYOK", "BIST 100", date(2024, 6, 3), market="bist") is None


def test_bist_data_freshness_counts_weekdays(ai_dir):
    sat = ai.data_status(SAT, "bist")
    assert sat["as_of"] == date(2026, 12, 18) and sat["behind"] == 0 and sat["fresh"]
    # pazartesi 18.30'dan önce cuma verisi yeterli, sonrası bir gün geride (gece yüklenir)
    assert ai.data_status(datetime(2026, 12, 21, 17, 0, tzinfo=ai.IST), "bist")["behind"] == 0
    assert ai.data_status(datetime(2026, 12, 21, 19, 0, tzinfo=ai.IST), "bist")["fresh"]
    thu = ai.data_status(datetime(2026, 12, 24, 19, 0, tzinfo=ai.IST), "bist")
    assert thu["behind"] == 4 and not thu["fresh"]


def test_bist_rotation_skips_recent_and_starts_with_oldest(ai_dir):
    d, today = date(2026, 12, 18), date(2026, 12, 19)
    items = ai.plan_bist(d, today)
    # ağırlık tüm portföyün USD değeri içinde (ABD pozisyonları da paydada)
    w = portfolio.current_weights()[("bist", "AAA01")]
    assert 0 < w < 1
    assert items[0] == {
        "symbol": "AAA01",
        "market": "bist",
        "role": "portföy",
        "weight": pytest.approx(w, abs=1e-4),
        "kind": "bist",
        "as_of": "2026-12-18",
        "prio": ai.PRIO[("bist", "portföy")],
    }
    rest = [i["symbol"] for i in items[1:]]
    assert rest == _bist100() and {i["kind"] for i in items[1:]} == {"bist100"}
    ai._append(
        [
            {"symbol": "BBB02", "market": "bist", "status": "ok", "as_of": "2026-12-16"},
            {"symbol": "CCC03", "market": "bist", "status": "ok", "as_of": "2026-12-01"},
            {"symbol": "DDD04", "status": "ok", "as_of": "2026-12-16"},  # ABD sinyali sayılmaz
        ]
    )
    rest = [i["symbol"] for i in ai.plan_bist(d, today)[1:]]
    assert "BBB02" not in rest and rest[-1] == "CCC03" and "DDD04" in rest


# ----------------------------------------------------------------- yanıt ve maliyet
def test_parse_checks_stop_reason_and_validates():
    assert ai.parse(message())[0] == "ok"
    assert ai.parse(message(stop="refusal", category="cyber")) == ("ret", None)
    assert ai.parse(message(stop="max_tokens")) == ("kesik", None)
    assert ai.parse(message("{bozuk")) == ("bozuk", None)
    assert ai.parse(message({**answer(), "signal": "ALIN"})) == ("bozuk", None)
    bad = answer()
    bad["triggers"].append({"direction": "altına", "price": -3, "action": "SAT", "note": ""})
    bad["triggers"].append({"direction": "yana", "price": 5, "action": "SAT", "note": ""})
    status, data = ai.parse(message(bad))
    assert status == "ok" and len(data["triggers"]) == 2


def test_cost_from_usage_and_worst_case():
    m = message(usage=(1000, 10000, 2000, 3000))
    full = (1000 * 2 + 2000 * 2.5 + 3000 * 0.1 + 10000 * 10) / 1e6
    assert ai.cost_of(m.model, m.usage, batch=False) == pytest.approx(full)
    assert ai.cost_of(m.model, m.usage, batch=True) == pytest.approx(full / 2)
    opus = (1000 * 4 + 2000 * 5 + 3000 * 0.2 + 10000 * 20) / 1e6
    assert ai.cost_of("claude-opus-5-5", m.usage, batch=False) == pytest.approx(opus)
    assert ai.cost_of("bilinmeyen-model", m.usage, False) > opus  # kötümser
    wc = ai.worst_case("claude-sonnet-5-5", 32000, "s" * 250, "t" * 250, batch=True)
    assert wc == pytest.approx((200 * 2.5 + 32000 * 10) / 1e6 / 2)


# ----------------------------------------------------------------- duraklatma (ADR-048)
REAL_CLIENT = ai._client


def test_paused_by_default_and_reopened_by_env():
    """Ortamda ayar yokken kapalı; yalnızca AI_ENABLED=1 açar (ayrı süreçte)."""
    env = {k: v for k, v in os.environ.items() if k != "AI_ENABLED"}
    env["PYTHONPATH"] = str(Path(__file__).parents[1] / "web")
    cmd = [sys.executable, "-c", "from app import config as c; print(c.AI_ENABLED)"]
    for extra, want in (
        ({}, "False"),
        ({"AI_ENABLED": "0"}, "False"),
        ({"AI_ENABLED": "1"}, "True"),
    ):
        out = subprocess.run(cmd, env={**env, **extra}, capture_output=True, text=True, check=True)
        assert out.stdout.strip() == want


def test_paused_ai_sends_no_request(ai_dir, monkeypatch, capsys):
    """Anahtar ve bütçe tanımlı kalsa da hiçbir yol Claude'a istek göndermez."""
    ai._append([_sig("U001", "AL", "2026-12-18", trigger=25.0)])
    _live("U001", 24.0)  # açıkken yeniden bakış isterdi
    monkeypatch.setattr(config, "AI_ENABLED", False)
    c = fake_client(stream_reply=lambda kw: message(answer("SAT")))
    assert ai.run(c, SAT)["status"] == "duraklatıldı"
    assert ai.relook_due(c, MON_SESSION) == []
    assert c.messages.batches.created == [] and c.beta.messages.calls == []
    assert not (ai_dir / ai.JOBS).exists() and not (ai_dir / ai.STATE).exists()
    assert ai.status(SAT)["enabled"] is False
    monkeypatch.setattr("sys.argv", ["ai_signals", "--yeniden", "U001"])
    with pytest.raises(SystemExit):
        ai.main()
    assert "duraklatıldı" in capsys.readouterr().out
    with pytest.raises(RuntimeError, match="duraklatıldı"):
        REAL_CLIENT()


def test_paused_ai_is_hidden_but_records_stay(ai_dir, client, monkeypatch):
    ai._append(
        [
            _sig("U001", "TUT", "2026-12-17"),
            _sig("U001", "SAT", "2026-12-18", trigger=25.0),
        ]
    )
    ai._write(ai.WEEKLY, [{"week": "2026-W51", "as_of": "2026-12-18", "status": "ok"}])
    monkeypatch.setattr(config, "AI_ENABLED", False)
    v = portfolio.view(today=date(2026, 12, 19))
    assert v["ai_weekly"] is None and not v["ai_any"]
    assert not [a for a in v["alerts"] if "Claude" in a["rule"]]
    for url in ("/portfoy", "/abd/U001", "/strateji", "/sinyaller?pazar=abd"):
        r = client.get(url)
        assert r.status_code == 200
        assert "Claude" not in r.text and "Yapay zekâ ne diyor?" not in r.text, url
    # açılınca kayıtlar olduğu gibi geri gelir
    monkeypatch.setattr(config, "AI_ENABLED", True)
    assert ai.stock_card("U001", None)["signal"] == "SAT"
    assert "Claude tarama sinyali:</span> SAT" in client.get("/abd/U001").text


# ----------------------------------------------------------------- çalıştırma
def test_run_needs_key_budget_and_fresh_data(ai_dir, monkeypatch):
    c = fake_client()
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    assert ai.run(c, SAT)["status"] == "anahtar yok"
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-anahtar")
    # veri 18 Aralık'ta kalmış, bugün 30 Aralık: veri çekme durmuş (Engeller 1)
    stale = ai.run(c, datetime(2026, 12, 30, 9, 0, tzinfo=ai.IST))
    assert stale["status"] == "veri eski" and stale["data"]["behind"] == "6"
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", 0.0)
    assert ai.run(c, SAT)["status"] == "bütçe kapalı"
    assert not c.messages.batches.created
    # ikinci çalıştırma aynı anda başlarsa çıkar
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", 5.0)
    with ai._exclusive() as ok:
        assert ok
        assert ai.run(c, SAT)["status"] == "başka çalıştırma sürüyor"
    assert not c.messages.batches.created


def _bist100() -> list[str]:
    """Sentetik BIST 100: taramadaki üyeler sıra numarasıyla, portföydeki AAA01 hariç."""
    from app import db

    return [
        r["symbol"]
        for r in db.rows("SELECT symbol FROM bist_screen WHERE in_bist100 = 1 ORDER BY rank")
        if r["symbol"] != "AAA01"
    ]


def test_daily_batch_submit_collect_and_record(ai_dir, monkeypatch):
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", 2.5)  # BIST 100'ün bir kısmı ilk işe sığmaz

    def reply(r):
        cid = r["custom_id"]
        if cid.endswith("U030"):
            return SimpleNamespace(type="succeeded", message=message(stop="max_tokens"))
        if cid.startswith("aday") and cid.endswith("U003"):
            return SimpleNamespace(type="errored", error=SimpleNamespace(type="api_error"))
        return SimpleNamespace(type="succeeded", message=message(answer("AL")))

    c = fake_client(reply)
    out = ai.run(c, SAT)
    assert out["status"] == "tamam", out
    [(bid, reqs)] = c.messages.batches.created
    syms = _symbols(reqs)
    # ABD portföyü (ağırlık sırasıyla), BIST portföyü, izleme, ilk 20'nin en iyi 3 yeni adayı
    # (portföydekiler hariç), sonra bütçe kalırsa BIST 100 üyeleri
    assert syms[:7] == ["U001", "U010", "AAA01", "U030", "U000", "U002", "U003"]
    assert syms[7:] == _bist100()[: len(syms) - 7] and len(syms) > 7
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", r["custom_id"]) for r in reqs)
    assert len({r["custom_id"] for r in reqs}) == len(reqs)
    assert {r["params"]["model"] for r in reqs} == {"claude-sonnet-5-5"}
    first = [r["params"]["messages"][0]["content"].split("\n")[0] for r in reqs]
    assert "Yeni" not in first[0] and "AL adayı ilk 20" in first[6]
    assert "BIST hissesi" in first[2] and "BIST 100 üyesi" in first[7]
    assert reqs[2]["params"]["system"][0]["text"] == ai.BIST_SYSTEM
    assert reqs[0]["params"]["system"][0]["text"] == ai.SYSTEM
    job = ai._jobs()[0]
    assert job["id"] == bid and job["status"] == "gönderildi" and job["day"] == "2026-12-19"
    assert job["kinds"]["gunluk"] == 3 and job["kinds"]["bist"] == 1 and job["kinds"]["aday"] == 3
    assert 0 < job["reserved"] <= config.AI_DAILY_BUDGET_USD
    assert ai.spent("2026-12-19") == pytest.approx(job["reserved"])
    state = ai._read(ai.STATE, {})
    assert state["daily_as_of"] == "2026-12-18" and len(state["top"]["symbols"]) == 20
    assert state["bist_as_of"] == "2026-12-18"
    # sığmayan BIST 100 üyeleri sırada bekler
    waiting = [i["symbol"] for i in state["queue"]]
    assert waiting == _bist100()[len(syms) - 7 :] and out["queued"] == len(waiting) > 0

    # sonuç gelmeden bütçe açılmaz, aynı veri günü yeniden işlenmez
    later = SAT.replace(hour=10)
    assert ai.run(c, later)["submitted"] == []
    assert len(c.messages.batches.created) == 1 and ai.signals() == []

    c.messages.batches.finish()
    out = ai.run(c, later)
    n = len(syms)
    assert out["collected"][0]["outcome"] == {"ok": n - 2, "kesik": 1, "errored": 1}
    ok = ai.signals()
    assert sorted(r["symbol"] for r in ok if r["market"] == "abd") == [
        "U000",
        "U001",
        "U002",
        "U010",
    ]
    assert {r["status"] for r in ai.signals(ok_only=False)} == {"ok", "kesik"}
    rec = ai.latest("U001")
    assert rec["kind"] == "gunluk" and rec["role"] == "portföy" and rec["as_of"] == "2026-12-18"
    assert rec["price"] > 0 and rec["spx"] > 0 and rec["batch"] is True
    assert rec["market"] == "abd" and rec["note"] == ai.NOTE
    assert rec["triggers"][0]["direction"] == "altına"
    assert ai.latest("U000")["kind"] == "aday"
    bist = ai.latest("AAA01", "bist")
    assert bist["kind"] == "bist" and bist["role"] == "portföy" and bist["bench_level"] > 0
    assert ai.latest("AAA01") is None  # ABD'de böyle bir sinyal yok
    # gerçek maliyet (yarı fiyat) ayrılan tutarın yerine geçer
    one = ai.cost_of("claude-sonnet-5-5", message().usage, batch=True)
    assert ai._jobs()[0]["cost"] == pytest.approx((n - 1) * one, abs=1e-4)
    # açılan bütçeyle sıradaki BIST 100 üyeleri aynı çalıştırmada gönderilir
    assert len(c.messages.batches.created) == 2
    assert _symbols(c.messages.batches.created[1][1]) == waiting
    assert ai._read(ai.STATE, {})["queue"] == []
    assert (ai_dir / ai.SIGNALS).stat().st_mode & 0o777 == 0o600


def test_budget_sends_in_priority_order_and_waits(ai_dir, monkeypatch):
    daily = ai.KINDS["gunluk"]
    one = ai.worst_case(daily["model"], daily["max_tokens"], ai.SYSTEM, "x" * 8000, batch=True)
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", one * 2.5)
    c = fake_client()
    out = ai.run(c, SAT)
    [(_, reqs)] = c.messages.batches.created
    assert _symbols(reqs) == ["U001", "U010"]
    queue = [i["symbol"] for i in ai._read(ai.STATE, {})["queue"]]
    assert queue[:5] == ["AAA01", "U030", "U000", "U002", "U003"] and out["queued"] == len(queue)
    # sonuç bekleniyorken sıradaki sığmazsa öne geçen olmaz
    assert ai.run(c, SAT.replace(hour=10))["submitted"] == []
    c.messages.batches.finish()
    ai.run(c, SAT.replace(hour=11))
    assert _symbols(c.messages.batches.created[1][1])[0] == "AAA01"
    # bütçe tek isteğe bile yetmezse hiçbir şey gönderilmez; iş sırada bekler
    for n in (ai.JOBS, ai.STATE):
        (ai_dir / n).unlink()
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", one / 3)
    c2 = fake_client()
    out = ai.run(c2, SAT)
    assert not c2.messages.batches.created
    assert out["queued"] == 7 + len(_bist100())


def test_pick_lets_smaller_jobs_use_leftover_only_when_nothing_pending(ai_dir):
    d = date(2026, 12, 18)
    queue = ai.merge_queue(
        [],
        [
            {**ai._item({"symbol": "U001", "market": "abd", "role": "portföy"}, "haftalik", d)},
            ai._item({"symbol": "BBB02", "market": "bist", "role": "BIST 100"}, "bist100", d),
        ],
        "2026-W51",
    )
    small, big = ai.KINDS["bist100"], ai.KINDS["haftalik"]
    sonnet = ai.worst_case(
        small["model"], small["max_tokens"], ai.BIST_SYSTEM, "x" * 9000, batch=True
    )
    opus = ai.worst_case(big["model"], big["max_tokens"], ai.SYSTEM, "", batch=True)
    budget = (sonnet + opus) / 2
    assert sonnet < budget < opus
    reqs, _, _, rest = ai.pick(queue, budget, waiting=True)
    assert reqs == [] and [i["symbol"] for i in rest] == ["U001", "BBB02"]
    reqs, _, _, rest = ai.pick(queue, budget, waiting=False)
    assert [r["meta"]["symbol"] for r in reqs] == ["BBB02"] and rest[0]["symbol"] == "U001"
    # haftalık özet beklenirken BIST 100 gönderilmez
    reqs, _, _, rest = ai.pick(queue, 100.0, waiting=False, hold=ai.SUMMARY_PRIO)
    assert [r["meta"]["symbol"] for r in reqs] == ["U001"] and rest[0]["symbol"] == "BBB02"


def test_queue_merge_replaces_old_day_and_prefers_weekly(ai_dir):
    d0, d1 = date(2026, 12, 17), date(2026, 12, 18)
    u = {"symbol": "U001", "market": "abd", "role": "portföy"}
    b = {"symbol": "BBB02", "market": "bist", "role": "BIST 100"}
    q = ai.merge_queue([], [ai._item(u, "gunluk", d0), ai._item(b, "bist100", d0)], "2026-W51")
    q = ai.merge_queue(q, [ai._item(u, "gunluk", d1)], "2026-W51")
    assert [(i["symbol"], i["as_of"]) for i in q] == [
        ("U001", "2026-12-18"),
        ("BBB02", "2026-12-17"),
    ]
    q = ai.merge_queue(q, [{**ai._item(u, "haftalik", d1), "week": "2026-W51"}], "2026-W51")
    assert [i["kind"] for i in q] == ["haftalik", "bist100"]
    # geçen haftanın haftalık işi yeni haftada düşer
    assert [i["kind"] for i in ai.merge_queue(q, [], "2026-W52")] == ["bist100"]


def test_daily_candidates_are_new_entrants_only(ai_dir):
    top = ai.top_candidates()
    assert len(top) == 20 and top[0] == "U000"
    state = {"top": {"symbols": [s for s in top if s != "U007"]}}
    items = ai.plan("gunluk", date(2026, 12, 18), state, date(2026, 12, 19))
    assert [i["symbol"] for i in items if i["role"] == "aday"] == ["U007"]
    # yakın zamanda incelenen aday yeniden gönderilmez
    ai._append([{"symbol": "U007", "status": "ok", "as_of": "2026-12-16", "signal": "TUT"}])
    items = ai.plan("gunluk", date(2026, 12, 18), state, date(2026, 12, 19))
    assert [i["symbol"] for i in items if i["role"] == "aday"] == []


def test_candidates_come_only_from_the_chosen_exchange(ai_dir, monkeypatch):
    from app import db

    top = ai.top_candidates()
    monkeypatch.setattr(config, "AI_CANDIDATE_EXCHANGE", "NASDAQ")
    # Borsa dizini yok, sentetik evrende Nasdaq-100 etiketi de yok: süzgeç bütün evrene
    # genişlemez, aday çıkmaz
    assert ai.top_candidates() == []
    path = ai_dir / "us_exchange.parquet"
    listed = {top[1]: "NASDAQ", top[2]: "NYSE", top[5]: "NASDAQ", top[8]: "NASDAQ"}
    values = ", ".join(f"('{s}', '{e}')" for s, e in listed.items())
    db.execute(
        f"COPY (SELECT * FROM (VALUES {values}) t(symbol, exchange)) TO '{path}' (FORMAT parquet)"
    )
    db.reload()
    try:
        assert ai.top_candidates() == [top[1], top[5], top[8]]
        monkeypatch.setattr(config, "AI_CANDIDATE_EXCHANGE", "NYSE")
        assert ai.top_candidates() == [top[2]]
    finally:
        path.unlink()
        db.reload()


def test_bist_cannot_be_opened_from_the_environment():
    """Kullanıcı kararı (ADR-040): Claude yalnızca ABD hisselerine bakar."""
    assert config.AI_ALLOWED_MARKETS == ("abd",)
    assert config._ai_markets("abd") == ("abd",)
    assert config._ai_markets(" ABD , BIST ") == ("abd",)
    assert config._ai_markets("bist") == config._ai_markets("") == ()


def test_old_bist_signals_are_not_shown_once_closed(ai_dir, client, monkeypatch):
    ai._append(
        [
            _sig("AAA01", "AL", "2025-06-02", market="bist", kind="bist"),
            _sig("U001", "AL", "2025-06-02"),
        ]
    )
    assert set(ai.cards()) == {"bist:AAA01", "abd:U001"}
    monkeypatch.setattr(config, "AI_MARKETS", ("abd",))
    assert set(ai.cards()) == set(ai.latest_by_key()) == {"abd:U001"}
    assert [g["market"] for g in ai.accuracy()["groups"]] == ["abd"]
    held = portfolio.view(today=date(2025, 6, 3))["held"]
    assert {p["symbol"]: p["ai"] is not None for p in held} == {
        "U001": True,
        "U010": False,
        "AAA01": False,
    }
    page = client.get("/strateji").text
    claude = page[page.index('<section id="claude">') :]
    assert "yalnızca ABD hisselerine bakar" in claude
    assert "/abd/U001" in claude and "/bist/AAA01" not in claude
    # kayıt silinmez, yalnızca gösterilmez
    assert "AAA01" in (ai_dir / ai.SIGNALS).read_text()


def test_default_is_us_only_and_drops_queued_bist_work(ai_dir, monkeypatch):
    monkeypatch.setattr(config, "AI_MARKETS", ("abd",))
    # BIST açıkken sıraya girmiş BIST 100 işi, BIST kapatılınca düşer
    b = {"symbol": "BBB02", "market": "bist", "role": "BIST 100"}
    ai._write(ai.STATE, {"queue": [{**ai._item(b, "bist100", date(2026, 12, 18)), "seq": 1}]})
    c = fake_client()
    out = ai.run(c, SAT)
    assert out["status"] == "tamam" and "data_bist" not in out and out["data"]["fresh"] == "True"
    [(_, reqs)] = c.messages.batches.created
    # Önce portföy (ağırlık sırasıyla) ve izleme, sonra yeni ABD adayları; BIST yok
    assert _symbols(reqs) == ["U001", "U010", "U030", "U000", "U002", "U003"]
    assert not [r for r in reqs if r["custom_id"].startswith("bist")]
    state = ai._read(ai.STATE, {})
    assert "bist_as_of" not in state and state["queue"] == []
    assert ai.status(SAT)["markets"] == ["abd"]
    # BIST verisi taze olsa da ABD verisi eskiyse sinyal üretilmez
    stale = ai.run(c, datetime(2026, 12, 30, 9, 0, tzinfo=ai.IST))
    assert stale["status"] == "veri eski" and "data_bist" not in stale


def test_weekly_deep_batch_then_portfolio_summary(ai_dir, monkeypatch):
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", 25.0)
    # Cumadan kalan bir günlük aday sırada; Pazar işi portföyden ibaret
    cand = ai._item({"symbol": "U002", "market": "abd", "role": "aday"}, "aday", date(2026, 12, 18))
    ai._write(
        ai.STATE,
        {
            "daily_as_of": "2026-12-18",
            "bist_as_of": "2026-12-18",
            "queue": [{**cand, "weight": None, "seq": 1}],
        },
    )
    c = fake_client(
        lambda r: SimpleNamespace(type="succeeded", message=message(model="claude-opus-5-5")),
        lambda kw: message(
            {
                "summary": "Portföy teknolojide yoğun.",
                "positions": [{"symbol": "U001", "signal": "TUT", "note": "ağırlığı yüksek"}],
                "risks": ["sektör yoğunlaşması"],
                "data_notes": [],
            },
            model="claude-opus-5-5",
        ),
    )
    ai.run(c, SUN)
    [(_, reqs)] = c.messages.batches.created
    # Haftalık derin analiz yalnızca portföy ve izleme; ilk 20 aday Opus'a gitmez
    assert _symbols(reqs) == ["U001", "U010", "U030"]
    assert {r["params"]["model"] for r in reqs} == {"claude-opus-5-5"}
    assert {r["params"]["output_config"]["effort"] for r in reqs} == {"medium"}
    state = ai._read(ai.STATE, {})
    # sıradaki günlük aday portföy özetini bekler
    assert state["weekly_week"] == "2026-W51"
    assert [(i["symbol"], i["kind"]) for i in state["queue"]] == [("U002", "aday")]
    assert c.beta.messages.calls == []  # derin analiz bitmeden özet yok

    c.messages.batches.finish()
    out = ai.run(c, SUN.replace(hour=12))
    assert out["summary"]["status"] == "ok"
    # özetten sonra sıradaki aday aynı çalıştırmada, Sonnet'le gider
    [late] = c.messages.batches.created[1][1]
    assert late["custom_id"].endswith("U002")
    assert late["params"]["model"] == "claude-sonnet-5-5"
    [call] = c.beta.messages.calls
    assert call["model"] == "claude-opus-5-5" and call["max_tokens"] == 16000
    assert call["output_config"]["effort"] == "low"
    assert call["betas"] == [ai.FALLBACK_BETA] and call["fallbacks"] == "default"
    sent = json.loads(call["messages"][0]["content"].split("\n", 1)[1])
    assert [p["symbol"] for p in sent["positions"]] == ["U001", "U010", "U030"]
    [w] = ai.weekly()
    assert w["week"] == "2026-W51" and w["positions"][0]["note"] == "ağırlığı yüksek"
    assert w["note"] == ai.NOTE
    ai.run(c, SUN.replace(hour=13))
    assert len(c.beta.messages.calls) == 1  # özet haftada bir


def _live(symbol: str, last: float) -> None:
    ai._write(
        realtime.CACHE,
        {
            "fetched_at": "2026-12-21T15:40:00+00:00",
            "prices": {
                symbol: {"last": last, "prev_close": 30.0, "ts": "2026-12-21T10:38:00-05:00"}
            },
        },
    )


def test_relook_when_live_price_crosses_a_trigger(ai_dir):
    ai._append(
        [
            {
                "id": "x:1",
                "symbol": "U001",
                "kind": "gunluk",
                "status": "ok",
                "as_of": "2026-12-18",
                "collected_at": "2026-12-19T07:00:00+00:00",
                **answer("AL", price=25.0),
            }
        ]
    )
    c = fake_client(stream_reply=lambda kw: message(answer("SAT", price=20.0)))
    _live("U001", 26.0)  # tetiğin üstünde: bir şey olmaz
    assert ai.relook_due(c, MON_SESSION) == []
    _live("U001", 24.5)
    [res] = ai.relook_due(c, MON_SESSION)
    assert res["status"] == "ok" and res["signal"] == "SAT"
    [call] = c.beta.messages.calls
    assert call["model"] == "claude-sonnet-5-5" and call["fallbacks"] == "default"
    sent = json.loads(call["messages"][0]["content"].split("\n", 4)[-1])
    assert sent["live"]["last"] == 24.5 and sent["live"]["trigger"]["price"] == 25.0
    assert sent["context"]["previous"]["signal"] == "AL"
    rec = ai.latest("U001")
    assert rec["kind"] == "yeniden" and rec["price_source"] == "anlık"
    assert rec["price"] == 24.5 and rec["as_of"] == "2026-12-21" and rec["batch"] is False
    job = [j for j in ai._jobs() if j["kind"] == "yeniden"][0]
    assert job["status"] == "toplandı" and job["cost"] > 0
    # yeni sinyalin tetiği (20) geçilmedi; aynı tetik gün içinde tekrar sorulmaz
    assert ai.relook_due(c, MON_SESSION) == []
    assert len(c.beta.messages.calls) == 1


def test_main_prints_no_secret_on_error(ai_dir, monkeypatch, capsys):
    class Boom:
        def __getattr__(self, name):
            raise RuntimeError("istek başarısız: anahtar test-anahtar")

    monkeypatch.setattr(ai, "_client", lambda: Boom())
    # Sentetik veri sabit bir günde biter: gerçek saatle "veri eski" deyip istemciye hiç gitmezdi
    monkeypatch.setattr(ai, "_now", lambda: SAT)
    monkeypatch.setattr("sys.argv", ["ai_signals"])
    with pytest.raises(SystemExit):
        ai.main()
    out = capsys.readouterr().out
    assert "RuntimeError" in out and "test-anahtar" not in out


def test_dry_run_plans_without_key_or_client(ai_dir, monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    out = ai.run(None, SAT, dry=True)
    assert out["status"] == "kuru"
    plans = {p["kind"]: p for p in out["plan"]}
    assert plans["gunluk"]["symbols"] == ["U001", "U010", "U030"] and "haftalik" not in plans
    assert plans["aday"]["symbols"] == ["U000", "U002", "U003"]
    assert plans["bist"]["symbols"] == ["AAA01"]
    assert plans["bist100"]["symbols"] == _bist100()
    assert plans["bist100"]["worst_case_usd"] > 0
    first = out["first_batch"]
    assert first["symbols"][:3] == ["abd:U001", "abd:U010", "bist:AAA01"]
    assert 0 < first["worst_case_usd"] <= first["budget_left"] == config.AI_DAILY_BUDGET_USD
    # Pazar: haftalık derin analiz, aynı hisse ve gün için günlüğün yerine geçer
    plans = {p["kind"]: p for p in ai.run(None, SUN, dry=True)["plan"]}
    assert plans["haftalik"]["symbols"] == ["U001", "U010", "U030"] and "gunluk" not in plans
    assert not (ai_dir / ai.JOBS).exists() and not (ai_dir / ai.STATE).exists()


def test_web_task_file_lists_runnable_commands():
    """ops/web_tasks.yml Coolify'daki site görevlerinin kaydıdır: komutlar gerçekten var."""
    import importlib
    from pathlib import Path

    import yaml

    path = Path(__file__).parents[1] / "ops" / "web_tasks.yml"
    tasks = yaml.safe_load(path.read_text())["tasks"]
    assert {"portfoy-bildirim", "seans-ici-fiyat", "claude-sinyal"} <= {t["name"] for t in tasks}
    for t in tasks:
        assert len(t["cron"].split()) == 5 and t["timeout"] > 0
        module = t["command"].removeprefix("python -m ").split()[0]
        mod = importlib.import_module(module)
        if not hasattr(mod, "main"):  # paket: python -m paket -> paket/__main__.py
            mod = importlib.import_module(f"{module}.__main__")
        assert callable(mod.main)


def test_realtime_task_asks_for_relook_and_survives_errors(ai_dir, monkeypatch, capsys):
    from app import notify

    sent = []
    monkeypatch.setattr(realtime, "fetch", lambda symbols: {"status": "çekildi", "symbols": 1})
    monkeypatch.setattr(notify, "run", lambda: sent.append(1) or {"sent": 0})
    monkeypatch.setattr("sys.argv", ["realtime"])
    monkeypatch.setattr(ai, "relook_due", lambda: [{"status": "ok", "symbol": "U001"}])
    realtime.main()
    assert len(sent) == 2  # fiyat uyarıları, sonra değişen sinyal

    def boom():
        raise RuntimeError("anahtar test-anahtar")

    monkeypatch.setattr(ai, "relook_due", boom)
    realtime.main()
    out = capsys.readouterr().out
    assert "'ai': 'hata'" in out and "test-anahtar" not in out


# ----------------------------------------------------------------- sayfalar
def _sig(symbol: str, signal: str, as_of: str, **kw: Any) -> dict[str, Any]:
    return {
        "id": f"t:{symbol}:{as_of}",
        "symbol": symbol,
        "kind": "gunluk",
        "status": "ok",
        "as_of": as_of,
        "collected_at": f"{as_of}T23:00:00+00:00",
        "model": "claude-sonnet-5-5",
        "price": 30.0,
        "price_source": "kapanış",
        "note": ai.NOTE,
        **answer(signal, price=kw.pop("trigger", 10.0)),
        **kw,
    }


def test_portfolio_shows_signal_card_and_alerts(ai_dir, client):
    ai._append(
        [
            _sig("U001", "TUT", "2026-12-17"),
            _sig("U001", "SAT", "2026-12-18", trigger=25.0),
            _sig("U030", "AL", "2026-12-18"),
        ]
    )
    v = portfolio.view(today=date(2026, 12, 19))
    u001 = next(p for p in v["held"] if p["symbol"] == "U001")
    assert u001["ai"]["signal"] == "SAT" and u001["ai"]["changed"]
    assert u001["ai"]["previous"] == "TUT" and u001["ai"]["model_name"] == "Claude Sonnet 5.5"
    assert next(p for p in v["held"] if p["symbol"] == "U010")["ai"] is None
    change = [a for a in v["alerts"] if a["rule"] == "Claude sinyali"]
    assert [a["title"] for a in change] == ["U001: Claude tarama sinyali TUT → SAT"]
    assert change[0]["tone"] == "neg" and "yatırım tavsiyesi değildir" in change[0]["text"]
    # bir hafta sonra değişiklik artık uyarı değil
    later = portfolio.view(today=date(2026, 12, 30))
    assert not [a for a in later["alerts"] if a["rule"] == "Claude sinyali"]
    # seans içi fiyat sinyalin tetiğini (25 $ altı) geçince uyarı
    assert not [a for a in v["alerts"] if a["rule"] == "Claude tetik seviyesi"]
    _live("U001", 24.0)
    trig = [
        a
        for a in portfolio.view(today=date(2026, 12, 21))["alerts"]
        if a["rule"] == "Claude tetik seviyesi"
    ]
    assert len(trig) == 1 and "altına indi" in trig[0]["title"] and "SAT" in trig[0]["text"]

    ai._write(
        ai.WEEKLY,
        [
            {
                "week": "2026-W51",
                "as_of": "2026-12-18",
                "status": "ok",
                "model": "claude-opus-5-5",
                "summary": "Portföy sağlık sektöründe yoğun.",
                "positions": [{"symbol": "U001", "signal": "SAT", "note": "zayıf momentum"}],
                "risks": ["yoğunlaşma"],
                "data_notes": [],
                "note": ai.NOTE,
            }
        ],
    )
    # BIST sinyali BIST satırında; aynı sembolün ABD sinyali karışmaz
    ai._append(
        [
            _sig("AAA01", "TUT", "2026-12-18", market="bist", kind="bist", price=40.0),
            _sig("AAA01", "SAT", "2026-12-18"),
        ]
    )
    aaa = next(p for p in portfolio.view(today=date(2026, 12, 19))["held"] if p["market"] == "bist")
    assert aaa["ai"]["signal"] == "TUT" and aaa["ai"]["market"] == "bist"
    page = client.get("/portfoy").text
    assert "Claude tarama sinyali:</span> TUT" in page
    assert "Claude tarama sinyali:</span> SAT" in page and "Önceki sinyal TUT" in page
    assert "Altına inerse" in page and "Claude Sonnet 5.5" in page
    assert "Claude haftalık özeti" in page and "Portföy sağlık sektöründe yoğun." in page
    assert "18 Aralık 2026 verisiyle" in page
    assert "Claude Opus 5.5" in page and "yatırım tavsiyesi değildir" in page


def test_stock_page_shows_the_written_review(ai_dir, client):
    """Adayın yazılı incelemesi portföyde değil, yalnızca kendi sayfasında okunur."""
    assert "Yapay zekâ ne diyor?" not in client.get("/abd/U002").text
    ai._append(
        [
            _sig("U002", "TUT", "2026-12-16", kind="aday"),
            _sig("U002", "AL", "2026-12-18", kind="aday", summary="Satışları hızlı büyüyor."),
            # üç aylık beklentinin süresi dolmuş
            _sig("U003", "AL", "2026-08-03", kind="aday"),
            # BIST hissesi aynı adı taşısa da ABD kutusu çıkmaz
            _sig("AAA01", "SAT", "2026-12-18"),
        ]
    )
    page = client.get("/abd/U002").text
    box = page[page.index('id="yapay-zeka"') :]
    assert "18 Aralık 2026 verisiyle" in box and "Satışları hızlı büyüyor." in box
    assert "Claude tarama sinyali:</span> AL" in box and "Önceki sinyal TUT" in box
    assert "Yeni aday" in box and "yatırım tavsiyesi değildir" in box
    assert "Yapay zekâ ne diyor?" not in client.get("/abd/U003").text
    assert "Yapay zekâ ne diyor?" not in client.get("/bist/AAA01").text
    assert ai.stock_card("U003", date(2026, 10, 1))["signal"] == "AL"  # o gün hâlâ geçerliydi


def test_prompts_ask_for_plain_and_short_text():
    """Okuyan terim bilmiyor (ADR-044) ve bakiye az: gündelik dil, kısa listeler."""
    for text in (ai.SYSTEM, ai.SUMMARY_SYSTEM):
        assert text.endswith(ai.WRITING) and "finans terimlerini bilmiyor" in text
    assert "en önemli üç madde" in ai.SYSTEM


def test_strategy_page_tracks_forward_accuracy(ai_dir, client):
    assert "Henüz kayıtlı Claude sinyali yok" in client.get("/strateji").text
    ai._append(
        [
            _sig("U000", "AL", "2025-06-02"),
            _sig("U001", "SAT", "2025-06-02"),
            _sig("U001", "AL", "2025-06-02", collected_at="2025-06-03T08:00:00+00:00"),
            _sig("U002", "TUT", "2026-12-10"),
        ]
    )
    acc = ai.accuracy()
    [us] = acc["groups"]  # BIST sinyali yok: yalnızca ABD
    assert us["bench"] == "S&P 500" and acc["n"] == us["n"] == 3  # aynı gün iki sinyalden sonuncusu
    rows = {r["symbol"]: r for r in us["rows"]}
    assert rows["U001"]["signal"] == "AL"
    # beklenen: düzeltilmiş kapanıştan 21 işlem günü, aynı tarihlerde S&P 500
    from app import db

    px = db.rows(
        "SELECT date, adj_close FROM us_prices WHERE ticker = 'U000' AND date >= '2025-06-02' "
        "ORDER BY date LIMIT 22"
    )
    spx = {r["date"]: r["close"] for r in db.rows("SELECT date, close FROM sp500_daily")}
    ret = px[21]["adj_close"] / px[0]["adj_close"] - 1
    bret = spx[px[21]["date"]] / spx[px[0]["date"]] - 1
    assert rows["U000"]["ex_21"] == pytest.approx((1 + ret) / (1 + bret) - 1)
    assert "ex_63" in rows["U000"] and "ex_21" not in rows["U002"]  # henüz olgunlaşmadı
    al = next(s for s in us["stats"] if s["signal"] == "AL")
    assert al["n"] == 2 and al["n_21"] == 2
    assert al["hit_21"] == sum(rows[s]["ex_21"] > 0 for s in ("U000", "U001")) / 2
    tut = next(s for s in us["stats"] if s["signal"] == "TUT")
    assert tut["n"] == 1 and tut["n_21"] == 0 and "hit_21" not in tut
    page = client.get("/strateji").text
    assert "Claude sinyalleri haklı çıktı mı?" in page
    assert 'href="/abd/U000#yapay-zeka"' in page and "tesadüften ayırt edilemez" in page
    # BIST: eşit ağırlıklı sepete göre, TL getiri reel TL ve USD bazında da
    ai._append([_sig("BBB02", "AL", "2025-06-02", market="bist", kind="bist100")])
    acc = ai.accuracy()
    us, bist = acc["groups"]
    assert us["n"] == 3 and bist["bench"] == "BIST eşit ağırlıklı 100" and bist["n"] == 1
    [row] = bist["rows"]
    assert row["symbol"] == "BBB02" and "ex_21" in row and "ex_63" in row
    assert row["ret_now_real"] < row["ret_now"] and row["ret_now_usd"] is not None
    from app import db

    px = db.rows(
        "SELECT date, adj_close FROM bist_prices WHERE symbol = 'BBB02' AND date >= '2025-06-02' "
        "ORDER BY date LIMIT 22"
    )
    ew = {r["date"]: r["idx"] for r in db.rows("SELECT date, idx FROM bist_ew")}
    ret = px[21]["adj_close"] / px[0]["adj_close"] - 1
    bret = ew[px[21]["date"]] / ew[px[0]["date"]] - 1
    assert row["ex_21"] == pytest.approx((1 + ret) / (1 + bret) - 1)
    page = client.get("/strateji").text
    assert 'href="/bist/BBB02"' in page and "Enflasyon sonrası" in page


def test_portfolio_weight_uses_whole_portfolio_and_unscreened_holdings(ai_dir, monkeypatch):
    """Ağırlık sinyalde olduğundan yüksek yazıyordu: fiyat geçmişi olmayan pozisyonlar paydadan
    düşüyordu. Ağırlık portföy sayfasıyla aynı olmalı; taramada olmayan pozisyon da sinyal alır."""
    hist = portfolio.history("abd", "U001")
    close, day = hist[-1]["c"], hist[-1]["d"]
    portfolio.save(
        portfolio.from_payload(
            [
                {"symbol": "U001", "market": "abd", "qty": 10},
                # taramada ve fiyat verisinde yok: elle girilen fiyatla değer taşır
                {"symbol": "KLMN", "market": "abd", "qty": 10, "price": close, "price_date": "2026-12-18"},
                {"symbol": "FGHI", "market": "abd", "qty": 20, "price": close, "price_date": "2026-12-18"},
            ]
        )
    )  # fmt: skip
    items = {i["symbol"]: i for i in ai._portfolio_items(day)}
    assert items["U001"]["weight"] == pytest.approx(0.25, abs=1e-4)  # 10 / (10 + 10 + 20)
    assert items["FGHI"]["weight"] == pytest.approx(0.5, abs=1e-4)
    page = portfolio.view(today=day)
    assert {p["symbol"]: round(p["weight"], 4) for p in page["held"]} == {
        k: round(v["weight"], 4) for k, v in items.items()
    }
    # taramada olmayan portföy hissesi: fiyat geçmişi varsa asgari veri dosyası, yoksa atlanır
    assert ai.dossier("KLMN", "portföy", day) is None
    assert ai.dossier("YOKYOK", "aday", day) is None
    monkeypatch.setattr(ai, "screen_row", lambda s, m="abd": None if s == "U001" else {})
    d = ai.dossier("U001", "portföy", day, weight=0.25)
    assert d["screen"]["in_screen"] is False and d["screen"]["close"] == pytest.approx(
        close, rel=1e-3
    )
    assert d["screen"]["ret_12m"] is not None and d["context"]["weight"] == 0.25
    assert ai.dossier("U001", "aday", day) is None  # aday için tarama satırı şart
    reqs, skipped, _, _ = ai.pick(
        [
            {"symbol": "KLMN", "market": "abd", "role": "portföy", "kind": "gunluk",
             "as_of": day.isoformat(), "prio": 0, "seq": 0, "weight": 0.25},
        ],
        budget=5.0,
        waiting=False,
    )  # fmt: skip
    assert not reqs and skipped == ["KLMN: fiyat verisi yok"]


def test_spend_survives_restart_and_reserve_becomes_actual(ai_dir):
    """spent_today 2,97 -> 0,172: kayıt sıfırlanmadı; bekleyen işin rezervi gerçek maliyete döndü."""
    day = "2026-12-21"
    ai._write(
        ai.JOBS,
        [{"id": "b1", "day": day, "status": "gönderildi", "reserved": 2.9708, "cost": None}],
    )
    assert ai.spent(day) == pytest.approx(2.9708)
    assert ai.spend_breakdown(day) == {"actual_usd": 0.0, "reserved_open_usd": 2.9708}
    # yeniden başlatma: yalnızca dosyadan okunur (bellekte sayaç yok)
    jobs = json.loads((ai_dir / ai.JOBS).read_text())
    jobs[0].update(status="toplandı", cost=0.172)
    (ai_dir / ai.JOBS).write_text(json.dumps(jobs))
    assert ai.spent(day) == pytest.approx(0.172)
    assert ai.spend_breakdown(day) == {"actual_usd": 0.172, "reserved_open_usd": 0.0}
    assert ai.remaining(day) == pytest.approx(config.AI_DAILY_BUDGET_USD - 0.172)
