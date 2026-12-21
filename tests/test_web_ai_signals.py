"""Claude tarama sinyali (ADR-040): istem, şema, Batch gönder/topla, bütçe, kayıt.

Ağa çıkmaz: Anthropic istemcisinin yerine sahte istemci kullanılır, ücretli çağrı yapılmaz.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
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
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-anahtar")
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", 5.0)
    monkeypatch.setattr(config, "AI_MAX_CANDIDATES", 3)
    monkeypatch.setattr(config, "AI_MAX_RELOOKS", 2)
    monkeypatch.setattr(config, "PORTFOLIO_SEED", "")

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
    assert weekly["output_config"]["effort"] == "high"
    assert weekly["system"] == p["system"]  # aynı sistem istemi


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


def test_daily_batch_submit_collect_and_record(ai_dir):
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
    # portföy (ağırlık sırasıyla), izleme, sonra ilk 20'nin en iyi 3 adayı (portföydekiler hariç)
    assert _symbols(reqs) == ["U001", "U010", "U030", "U000", "U002", "U003"]
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", r["custom_id"]) for r in reqs)
    assert len({r["custom_id"] for r in reqs}) == len(reqs)
    assert {r["params"]["model"] for r in reqs} == {"claude-sonnet-5-5"}
    assert "Yeni" not in reqs[0]["params"]["messages"][0]["content"].split("\n")[0]
    assert "AL adayı ilk 20" in reqs[-1]["params"]["messages"][0]["content"].split("\n")[0]
    job = ai._jobs()[0]
    assert job["id"] == bid and job["status"] == "gönderildi" and job["day"] == "2026-12-19"
    assert 0 < job["reserved"] <= config.AI_DAILY_BUDGET_USD
    assert ai.spent("2026-12-19") == pytest.approx(job["reserved"])
    state = ai._read(ai.STATE, {})
    assert state["daily_as_of"] == "2026-12-18" and len(state["top"]["symbols"]) == 20

    # sonuç gelmeden yeni iş gönderilmez, aynı veri günü yeniden işlenmez
    later = SAT.replace(hour=10)
    assert ai.run(c, later)["submitted"] == []
    assert len(c.messages.batches.created) == 1 and ai.signals() == []

    c.messages.batches.finish()
    out = ai.run(c, later)
    assert out["collected"][0]["outcome"] == {"ok": 4, "kesik": 1, "errored": 1}
    ok = ai.signals()
    assert sorted(r["symbol"] for r in ok) == ["U000", "U001", "U002", "U010"]
    assert {r["status"] for r in ai.signals(ok_only=False)} == {"ok", "kesik"}
    rec = ai.latest("U001")
    assert rec["kind"] == "gunluk" and rec["role"] == "portföy" and rec["as_of"] == "2026-12-18"
    assert rec["price"] > 0 and rec["spx"] > 0 and rec["batch"] is True
    assert rec["note"] == ai.NOTE and rec["triggers"][0]["direction"] == "altına"
    assert ai.latest("U000")["kind"] == "aday"
    # gerçek maliyet (yarı fiyat) ayrılan tutarın yerine geçer
    one = ai.cost_of("claude-sonnet-5-5", message().usage, batch=True)
    assert ai._jobs()[0]["cost"] == pytest.approx(5 * one, abs=1e-4)
    assert ai.spent("2026-12-19") == pytest.approx(5 * one, abs=1e-4)
    assert (ai_dir / ai.SIGNALS).stat().st_mode & 0o777 == 0o600


def test_budget_trims_from_the_end(ai_dir, monkeypatch):
    one = ai.worst_case("claude-sonnet-5-5", 32000, ai.SYSTEM, "x" * 8000, batch=True)
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", one * 2.5)
    c = fake_client()
    out = ai.run(c, SAT)
    [(_, reqs)] = c.messages.batches.created
    assert _symbols(reqs) == ["U001", "U010"]
    assert "U030: bütçe" in out["skipped"] and "U003: bütçe" in out["skipped"]
    # bütçe tek isteğe bile yetmezse hiçbir şey gönderilmez, gün işlenmiş sayılmaz
    for n in (ai.JOBS, ai.STATE):
        (ai_dir / n).unlink()
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", one / 3)
    c2 = fake_client()
    ai.run(c2, SAT)
    assert not c2.messages.batches.created
    assert "daily_as_of" not in ai._read(ai.STATE, {})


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


def test_weekly_deep_batch_then_portfolio_summary(ai_dir, monkeypatch):
    monkeypatch.setattr(config, "AI_DAILY_BUDGET_USD", 25.0)
    ai._write(ai.STATE, {"daily_as_of": "2026-12-18"})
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
    syms = _symbols(reqs)
    assert syms[:3] == ["U001", "U010", "U030"] and len(syms) == 3 + 18
    assert {r["params"]["model"] for r in reqs} == {"claude-opus-5-5"}
    assert {r["params"]["output_config"]["effort"] for r in reqs} == {"high"}
    assert ai._read(ai.STATE, {})["weekly_week"] == "2026-W51"
    assert c.beta.messages.calls == []  # derin analiz bitmeden özet yok

    c.messages.batches.finish()
    out = ai.run(c, SUN.replace(hour=12))
    assert out["summary"]["status"] == "ok"
    [call] = c.beta.messages.calls
    assert call["model"] == "claude-opus-5-5" and call["max_tokens"] == 64000
    assert call["output_config"]["effort"] == "xhigh"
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
    monkeypatch.setattr("sys.argv", ["ai_signals"])
    with pytest.raises(SystemExit):
        ai.main()
    out = capsys.readouterr().out
    assert "RuntimeError" in out and "test-anahtar" not in out


def test_dry_run_plans_without_key_or_client(ai_dir, monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    out = ai.run(None, SAT, dry=True)
    plans = {p["kind"]: p for p in out["submitted"]}
    assert plans["gunluk"]["symbols"][:3] == ["U001", "U010", "U030"]
    assert plans["gunluk"]["worst_case_usd"] > 0
    assert len(plans["haftalik"]["symbols"]) == 21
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
        module = t["command"].removeprefix("python -m ")
        assert callable(importlib.import_module(module).main)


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
    page = client.get("/portfoy").text
    assert "Claude tarama sinyali:</span> SAT" in page and "Önceki sinyal TUT" in page
    assert "Altına inerse" in page and "Claude Sonnet 5.5" in page
    assert "Claude haftalık özeti" in page and "Portföy sağlık sektöründe yoğun." in page
    assert "18 Aralık 2026 verisiyle" in page
    assert "Claude Opus 5.5" in page and "yatırım tavsiyesi değildir" in page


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
    assert acc["bench"] == "S&P 500" and acc["n"] == 3  # aynı gün iki sinyalden sonuncusu
    rows = {r["symbol"]: r for r in acc["rows"]}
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
    al = next(s for s in acc["stats"] if s["signal"] == "AL")
    assert al["n"] == 2 and al["n_21"] == 2
    assert al["hit_21"] == sum(rows[s]["ex_21"] > 0 for s in ("U000", "U001")) / 2
    tut = next(s for s in acc["stats"] if s["signal"] == "TUT")
    assert tut["n"] == 1 and tut["n_21"] == 0 and "hit_21" not in tut
    page = client.get("/strateji").text
    assert "Claude sinyallerinin ileriye dönük isabeti" in page
    assert 'href="/abd/U000"' in page and "tesadüften ayırt edilemez" in page
