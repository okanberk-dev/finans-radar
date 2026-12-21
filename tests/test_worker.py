"""Coolify veri çekme çalıştırıcısı: cron, kuyruk, çakışma, yetiştirme ve güncelleme (ağsız)."""

from __future__ import annotations

import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from finans_radar.core.cron import Cron
from finans_radar.worker import (
    Job,
    Redactor,
    Worker,
    due_jobs,
    load_schedule,
    parse_command,
    pick_next,
    read_requests,
)

ROOT = Path(__file__).resolve().parents[1]


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


# --- cron --------------------------------------------------------------------------------------


def test_cron_weekdays_and_ranges():
    c = Cron.parse("45 15 * * 1-5")
    assert c.matches(utc(2026, 12, 18, 15, 45))  # Cuma
    assert not c.matches(utc(2026, 12, 19, 15, 45))  # Cumartesi
    assert not c.matches(utc(2026, 12, 18, 15, 46))
    sunday = Cron.parse("0 5 * * 0")
    assert sunday.matches(utc(2026, 12, 20, 5, 0))
    assert Cron.parse("0 5 * * 7").matches(utc(2026, 12, 20, 5, 0))


def test_cron_steps_lists_and_day_of_month():
    c = Cron.parse("*/15 1,13 4 * *")
    assert c.matches(utc(2026, 12, 4, 13, 30))
    assert not c.matches(utc(2026, 12, 4, 13, 31))
    assert not c.matches(utc(2026, 12, 5, 13, 30))


def test_cron_day_or_weekday_when_both_restricted():
    c = Cron.parse("0 0 1 * 1")  # ayın 1'i YA DA pazartesi
    assert c.matches(utc(2026, 12, 1, 0, 0))  # Salı ama ayın 1'i
    assert c.matches(utc(2026, 12, 7, 0, 0))  # Pazartesi


def test_cron_previous_and_next():
    c = Cron.parse("30 5 * * 2-6")
    assert c.previous(utc(2026, 12, 20, 13, 0)) == utc(2026, 12, 19, 5, 30)
    assert c.next(utc(2026, 12, 20, 13, 0)) == utc(2026, 12, 22, 5, 30)
    assert c.previous(utc(2026, 12, 19, 5, 30)) == utc(2026, 12, 19, 5, 30)


@pytest.mark.parametrize(
    "bad", ["* * * *", "60 * * * *", "5-1 * * * *", "*/0 * * * *", "a * * * *"]
)
def test_cron_rejects_invalid(bad):
    with pytest.raises(ValueError):
        Cron.parse(bad)


# --- komutlar ve zamanlama dosyası -------------------------------------------------------------


def test_repo_schedule_and_requests_parse():
    jobs = load_schedule(ROOT / "ops" / "schedule.yml")
    names = [j.name for j in jobs]
    assert "gunluk-tr" in names and "tiingo-gecmis" in names
    kap = next(j for j in jobs if j.name == "kap-rapor-gecmisi")
    assert kap.env["KAP_MAX_REPORTS"] == "2000"
    splits = next(j for j in jobs if j.name == "abd-bolunme-gecmisi")
    assert splits.command_line()[-1] == "--backfill" and splits.sources == frozenset({"massive"})
    for command in read_requests(ROOT / "ops" / "ingest_request.txt"):
        parse_command(command)


def test_only_ingest_subcommands_allowed():
    with pytest.raises(ValueError):
        parse_command("rm -rf /")
    assert parse_command("run kap.disclosures --backfill") == [
        "run",
        "kap.disclosures",
        "--backfill",
    ]


def test_job_sources_and_conflicts():
    daily = Job("d", parse_command("schedule daily --sources bist tcmb kap"))
    us = Job("u", parse_command("schedule daily --sources massive"))
    kap_backfill = Job("k", parse_command("run kap.financial_reports --backfill"))
    weekly = Job("w", parse_command("schedule weekly"))
    deploy = Job("b", [], program=["databricks", "bundle", "deploy"])
    assert daily.sources == {"bist", "tcmb", "kap"}
    assert kap_backfill.sources == {"kap"}
    assert weekly.sources is None
    assert daily.conflicts_with(kap_backfill)
    assert not daily.conflicts_with(us)
    assert weekly.conflicts_with(us)
    assert not weekly.conflicts_with(deploy)


def test_pick_next_respects_limit_conflicts_and_order():
    daily = Job("d", parse_command("schedule daily --sources bist kap"))
    us = Job("u", parse_command("schedule daily --sources massive"))
    weekly = Job("w", parse_command("schedule weekly"))
    tiingo = Job("t", parse_command("run tiingo.us_history"))
    assert pick_next([daily, us], [], 2) is daily
    assert pick_next([us], [daily], 2) is us
    assert pick_next([us], [daily], 1) is None
    # Hafta sonu işi her şeyle çakışır; arkasındaki tiingo onu geçemez (açlık olmasın)
    assert pick_next([weekly, tiingo], [daily], 3) is None


def test_due_jobs_first_start_catchup_and_stale():
    jobs = load_schedule(ROOT / "ops" / "schedule.yml")
    now = utc(2026, 12, 20, 13, 0)
    first = due_jobs(jobs, {}, now, timedelta(hours=36))
    assert {j.name for j, _, run in first if run} == {j.name for j in jobs}

    seen = {j.name: fire.isoformat() for j, fire, _ in first}
    assert due_jobs(jobs, seen, now, timedelta(hours=36)) == []

    # Kapalıyken kaçan dünkü günlük çalıştırma yetiştirilir, 5 gün önceki yalnızca kaydedilir
    old = dict(seen)
    old["gunluk-abd"] = utc(2026, 12, 18, 5, 30).isoformat()
    old["aylik"] = utc(2026, 11, 4, 6, 0).isoformat()
    later = due_jobs(jobs, old, now, timedelta(hours=36))
    flags = {j.name: run for j, _, run in later}
    assert flags == {"gunluk-abd": True, "aylik": False}


def test_due_jobs_hic_calismamis_is_yetistirilir():
    # Anahtar yokken yalnızca TSB arşivi çalıştı; anahtar gelince diğer işler (aylık dahil)
    # hiç çalışmamış oldukları için son tetiklenmeleri yetiştirilir.
    jobs = load_schedule(ROOT / "ops" / "schedule.yml")
    now = utc(2026, 12, 20, 13, 0)
    only_tsb = {"tsb-arsiv": utc(2026, 12, 20, 9, 20).isoformat()}
    flags = {j.name: run for j, _, run in due_jobs(jobs, only_tsb, now, timedelta(hours=36))}
    assert "tsb-arsiv" not in flags
    assert flags["aylik"] is True and all(flags.values())


def test_repo_schedule_tsb_arsiv_anahtarsiz_ve_yerel():
    jobs = load_schedule(ROOT / "ops" / "schedule.yml")
    arsiv = next(j for j in jobs if j.name == "tsb-arsiv")
    assert arsiv.offline and not arsiv.refresh
    assert arsiv.env["INGEST_SINK"] == "local" and arsiv.sources == frozenset({"tsb"})
    assert [j.name for j in jobs if j.offline] == ["tsb-arsiv"]


def test_redactor_hides_secret_values():
    r = Redactor({"TIINGO_API_KEY": "abc123secret", "DATABRICKS_TOKEN": "dapiXYZ987654"})
    line = "GET https://api.tiingo.com/x?token=abc123secret auth dapiXYZ987654"
    out = r(line)
    assert "abc123secret" not in out and "dapiXYZ987654" not in out


# --- uçtan uca (sahte komutlarla) --------------------------------------------------------------


class FakeRefresher:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    def trigger(self):
        self.calls += 1
        return self.answers.pop(0) if self.answers else "started run_id=1"


def make_repo(tmp_path: Path, requests: str = "") -> Path:
    repo = tmp_path / "repo"
    (repo / "ops").mkdir(parents=True)
    (repo / "ops" / "schedule.yml").write_text(
        'jobs:\n  - name: tr\n    cron: "45 15 * * 1-5"\n    command: schedule daily --sources bist\n',
        encoding="utf-8",
    )
    (repo / "ops" / "ingest_request.txt").write_text(requests, encoding="utf-8")
    return repo


ENV = {"INGEST_SINK": "volume", "DATABRICKS_HOST": "https://x", "DATABRICKS_TOKEN": "t" * 10}


def fake_python(monkeypatch, code: str) -> None:
    """finans-ingest yerine verilen Python kodunu çalıştır (ağsız)."""
    monkeypatch.setattr(Job, "command_line", lambda self: [sys.executable, "-c", code])


def wait_idle(worker: Worker, timeout: float = 20) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not worker.running and not worker.queue:
            return
        time.sleep(0.05)
    raise AssertionError("işler bitmedi")


def test_worker_runs_due_jobs_then_requests_and_refreshes(tmp_path, monkeypatch):
    fake_python(monkeypatch, "print('tamam token=gizli')")
    repo = make_repo(tmp_path, "run kap.disclosures --backfill\n")
    refresher = FakeRefresher(["busy", "started run_id=7"])
    w = Worker(
        repo,
        tmp_path / "state",
        bundle_deploy=False,
        refresher=refresher,
        env=ENV,
        refresh_debounce_min=0,
        refresh_min_interval_min=0,
    )
    w.startup()
    assert w.problems == [p for p in w.problems if "eksik: bu anahtarı" in p]
    now = utc(2026, 12, 18, 16, 0)
    w.tick(now)
    wait_idle(w)
    state = w.state
    assert state["jobs"]["tr"]["last_status"] == "succeeded"
    assert state["jobs"]["istek-1"]["last_status"] == "succeeded"
    assert state["request_sha"] and "request_sha_pending" not in state
    assert "gizli" not in "".join(w.tails["tr"])

    w.tick(now + timedelta(minutes=1))  # Databricks meşgul: bekler
    assert state["refresh_pending"] is True and refresher.calls == 1
    w.tick(now + timedelta(minutes=2))
    assert state["refresh_pending"] is False and refresher.calls == 2

    # Yeniden açılışta aynı istek tekrar çalışmaz, aynı tetiklenme tekrar kuyruğa girmez
    w2 = Worker(repo, tmp_path / "state", bundle_deploy=False, refresher=refresher, env=ENV)
    w2.startup()
    w2.tick(now + timedelta(minutes=3))
    assert not w2.queue and not w2.running


def test_worker_waits_without_databricks_token(tmp_path, monkeypatch):
    fake_python(monkeypatch, "raise SystemExit(3)")
    repo = make_repo(tmp_path, "run kap.disclosures\n")
    w = Worker(
        repo,
        tmp_path / "state",
        bundle_deploy=False,
        refresher=FakeRefresher([]),
        env={"INGEST_SINK": "volume", "DATABRICKS_HOST": "https://x"},
    )
    w.startup()
    w.tick(utc(2026, 12, 18, 16, 0))
    assert w.blocked and not w.queue and not w.running
    assert any("DATABRICKS_TOKEN" in p for p in w.status()["problems"])


def test_worker_anahtarsizken_yalnizca_yerel_isleri_calistirir(tmp_path, monkeypatch):
    fake_python(monkeypatch, "print('arşiv tamam')")
    repo = make_repo(tmp_path, "run kap.disclosures\n")
    (repo / "ops" / "schedule.yml").write_text(
        "jobs:\n"
        '  - name: tr\n    cron: "45 15 * * 1-5"\n    command: schedule daily --sources bist\n'
        '  - name: tsb-arsiv\n    cron: "20 9 * * *"\n'
        "    command: run tsb.kasko_values --backfill\n    offline: true\n    refresh: false\n",
        encoding="utf-8",
    )
    refresher = FakeRefresher([])
    w = Worker(
        repo,
        tmp_path / "state",
        bundle_deploy=False,
        refresher=refresher,
        env={"INGEST_SINK": "volume", "DATABRICKS_HOST": "https://x"},
        refresh_debounce_min=0,
        refresh_min_interval_min=0,
    )
    w.startup()
    now = utc(2026, 12, 18, 16, 0)
    w.tick(now)
    wait_idle(w)
    jobs = w.state["jobs"]
    assert set(jobs) == {"tsb-arsiv"} and jobs["tsb-arsiv"]["last_status"] == "succeeded"
    assert set(w.state["last_fire"]) == {"tsb-arsiv"}
    w.tick(now + timedelta(minutes=1))
    assert refresher.calls == 0 and not w.state.get("refresh_pending")

    # Anahtar gelince diğer iş ve bekleyen istek çalışır (yerel iş kaydı onları kaçırtmaz)
    w2 = Worker(
        repo,
        tmp_path / "state",
        bundle_deploy=False,
        refresher=refresher,
        env=ENV,
        refresh_debounce_min=0,
        refresh_min_interval_min=0,
    )
    w2.startup()
    w2.tick(now + timedelta(minutes=2))
    wait_idle(w2)
    assert w2.state["jobs"]["tr"]["last_status"] == "succeeded"
    assert w2.state["jobs"]["istek-1"]["last_status"] == "succeeded"


def test_worker_records_failure_and_still_refreshes(tmp_path, monkeypatch):
    fake_python(monkeypatch, "raise SystemExit(1)")
    repo = make_repo(tmp_path)
    refresher = FakeRefresher([])
    w = Worker(
        repo,
        tmp_path / "state",
        bundle_deploy=False,
        refresher=refresher,
        env=ENV,
        refresh_debounce_min=0,
        refresh_min_interval_min=0,
    )
    w.startup()
    now = utc(2026, 12, 18, 16, 0)
    w.tick(now)
    wait_idle(w)
    assert w.state["jobs"]["tr"]["last_status"].startswith("failed")
    w.tick(now + timedelta(minutes=1))
    assert refresher.calls == 1
