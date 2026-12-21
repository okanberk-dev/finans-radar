"""Coolify'da sürekli çalışan veri çekme çalıştırıcısı (ADR-027).

GitHub Actions'ın yaptığı işi tek bir uzun ömürlü konteynerde yapar:

- `ops/schedule.yml` zamanlamasına göre `finans-ingest` komutlarını çalıştırır,
- `ops/ingest_request.txt` içeriği değişmişse satırlarını bir kez çalıştırır (backfill istekleri),
- pipeline kodu (bundle dosyaları) değişmişse `databricks bundle deploy -t prod` yapar,
- veri geldikten sonra Databricks'te `finans-radar-refresh` job'unu tetikler,
- `:8080/healthz` adresinde durum özeti verir (Coolify sağlık kontrolü).

Aynı kaynağa dokunan iki iş aynı anda çalışmaz (kaynak başına hız sınırı korunur).
Konteyner kapalıyken kaçan bir zamanlama, açılışta bir kez yetiştirilir. Yeniden dağıtımın
yarıda kestiği zamanlanmış iş de açılışta yeniden kuyruğa girer (ADR-043): indirilen dosyalar
durduğu için kaldığı yerden sürer.
Durum `WORKER_STATE_DIR` (varsayılan `/state`) altındaki JSON dosyasında tutulur.

Çalıştırma: `python -m finans_radar.worker`
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import yaml

from finans_radar.core.cron import Cron
from finans_radar.core.redact import redact

log = logging.getLogger("finans_radar.worker")

# Değeri loglarda görünmemesi gereken ortam değişkenleri
SECRET_ENV = (
    "DATABRICKS_TOKEN",
    "DATABRICKS_CLIENT_SECRET",
    "EVDS_API_KEY",
    "MASSIVE_API_KEY",
    "EODHD_API_KEY",
    "TIINGO_API_KEY",
    "TUIK_API_KEY",
    "SEC_USER_AGENT",
)

# Bundle'ı oluşturan dosyalar: içerik özeti değişince yeniden deploy edilir
BUNDLE_PATHS = ("databricks.yml", "resources", "pipelines", "dashboards")

ALLOWED_PREFIXES = ("run ", "schedule ")
# Yarıda kalan zamanlanmış iş aynı tetiklenme için en çok bu kadar kez yeniden başlatılır
MAX_REQUEUES = 3


@dataclass
class Job:
    name: str
    args: list[str]
    cron: Cron | None = None
    env: dict[str, str] = field(default_factory=dict)
    timeout_minutes: int = 340
    refresh: bool = True
    # İş finans-ingest değil de başka bir komutsa (bundle deploy)
    program: list[str] | None = None
    cwd: str | None = None

    @property
    def sources(self) -> frozenset[str] | None:
        """İşin dokunduğu kaynaklar; None = hepsi (ör. kaynak belirtilmemiş 'schedule weekly')."""
        if self.program is not None:
            return frozenset()
        if not self.args:
            return None
        if self.args[0] == "run":
            targets = []
            for token in self.args[1:]:
                if token.startswith("-"):
                    break
                targets.append(token.split(".", 1)[0])
            return frozenset(targets)
        if self.args[0] == "schedule" and "--sources" in self.args:
            idx = self.args.index("--sources") + 1
            names = []
            for token in self.args[idx:]:
                if token.startswith("-"):
                    break
                names.append(token)
            return frozenset(names)
        return None

    def conflicts_with(self, other: Job) -> bool:
        mine, theirs = self.sources, other.sources
        if mine is None or theirs is None:
            # Kaynak listesi belirsizse yalnızca kaynağa dokunmayan işlerle (deploy) birlikte çalışır
            return not (mine == frozenset() or theirs == frozenset())
        return bool(mine & theirs)

    def command_line(self) -> list[str]:
        if self.program is not None:
            return list(self.program)
        return [sys.executable, "-m", "finans_radar.ingest", "-v", *self.args]


def parse_command(command: str) -> list[str]:
    command = command.strip()
    if not command.startswith(ALLOWED_PREFIXES):
        raise ValueError(
            f"Yalnızca 'run ...' ve 'schedule ...' komutları çalıştırılır: {command!r}"
        )
    return shlex.split(command)


def load_schedule(path: Path) -> list[Job]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    jobs: list[Job] = []
    seen: set[str] = set()
    for item in data.get("jobs", []):
        name = str(item["name"])
        if name in seen:
            raise ValueError(f"Aynı adla iki iş: {name}")
        seen.add(name)
        jobs.append(
            Job(
                name=name,
                args=parse_command(item["command"]),
                cron=Cron.parse(item["cron"]),
                env={str(k): str(v) for k, v in (item.get("env") or {}).items()},
                timeout_minutes=int(item.get("timeout_minutes", 340)),
                refresh=bool(item.get("refresh", True)),
            )
        )
    return jobs


def read_requests(path: Path) -> list[str]:
    if not path.exists():
        return []
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def request_jobs(commands: list[str]) -> list[Job]:
    jobs = []
    for i, command in enumerate(commands, start=1):
        env = {"KAP_MAX_REPORTS": "2000"} if command.startswith("run kap") else {}
        jobs.append(Job(name=f"istek-{i}", args=parse_command(command), env=env))
    return jobs


def digest_text(parts: list[str]) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def digest_tree(root: Path, rel_paths: tuple[str, ...]) -> str:
    """Dosya yolları ve içerikleri üzerinden kararlı özet (bundle değişti mi?)."""
    h = hashlib.sha256()
    for rel in rel_paths:
        base = root / rel
        files = [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file())
        for file in files:
            if "__pycache__" in file.parts:
                continue
            h.update(str(file.relative_to(root)).encode())
            h.update(file.read_bytes())
    return h.hexdigest()[:16]


def due_jobs(
    jobs: list[Job],
    last_fire: dict[str, str],
    now: datetime,
    catchup: timedelta,
    first_start: bool,
) -> list[tuple[Job, datetime, bool]]:
    """Vadesi gelen zamanlanmış işler: (iş, tetiklenme anı, çalıştırılsın mı).

    Bir işin en son tetiklenme anı kayıttakinden yeniyse vadesi gelmiştir. İlk açılışta
    (hiç kayıt yok) son 40 gün içindeki tetiklenme yetiştirilir: veri o kadar süredir
    güncellenmemiş olabilir. Sonraki açılışlarda konteyner kapalıyken kaçan bir tetiklenme
    yalnızca `catchup` süresinden yeniyse çalıştırılır; daha eskisi yalnızca kaydedilir.
    """
    out = []
    for job in jobs:
        if job.cron is None:
            continue
        fire = job.cron.previous(now)
        if fire is None:
            continue
        previous = last_fire.get(job.name)
        if previous is not None and datetime.fromisoformat(previous) >= fire:
            continue
        out.append((job, fire, first_start or now - fire <= catchup))
    return out


def pick_next(queue: list[Job], running: list[Job], max_parallel: int) -> Job | None:
    """Kuyruktan, çalışan işlerle çakışmayan ilk işi seçer (sırayı korur)."""
    if len(running) >= max_parallel:
        return None
    blocked: list[Job] = list(running)
    for job in queue:
        if not any(job.conflicts_with(other) for other in blocked):
            return job
        # Sıra adaleti: önde bekleyen işin kaynaklarını arkadakiler de kapmasın
        blocked.append(job)
    return None


class Redactor:
    def __init__(self, env: dict[str, str]) -> None:
        self.values = sorted(
            {env[k].strip() for k in SECRET_ENV if env.get(k, "").strip()},
            key=len,
            reverse=True,
        )

    def __call__(self, text: str) -> str:
        for value in self.values:
            if len(value) >= 6:
                text = text.replace(value, "***")
        return redact(text)


class Refresher:
    """Databricks'teki güncelleme job'unu tetikler (bundle run finans_refresh karşılığı)."""

    def __init__(self, job_name: str) -> None:
        self.job_name = job_name
        self._client: Any = None
        self._job_id: int | None = None

    def _w(self) -> Any:
        if self._client is None:
            from databricks.sdk import WorkspaceClient

            self._client = WorkspaceClient()
        return self._client

    def trigger(self) -> str:
        w = self._w()
        if self._job_id is None:
            matches = [j for j in w.jobs.list(name=self.job_name) if j.job_id is not None]
            if not matches:
                return f"job bulunamadı: {self.job_name}"
            self._job_id = matches[0].job_id
        active = list(w.jobs.list_runs(job_id=self._job_id, active_only=True, limit=1))
        if active:
            return "busy"
        waiter = w.jobs.run_now(job_id=self._job_id)
        # Wait nesnesinin __getattr__'ı KeyError atar; kimlik yanıtın içindedir
        run_id = getattr(getattr(waiter, "__dict__", {}).get("response"), "run_id", "?")
        return f"started run_id={run_id}"


class Worker:
    def __init__(
        self,
        repo_dir: Path,
        state_dir: Path,
        *,
        max_parallel: int = 2,
        catchup_hours: float = 36,
        refresh_debounce_min: float = 10,
        refresh_min_interval_min: float = 45,
        bundle_deploy: bool = True,
        refresher: Refresher | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self.repo_dir = repo_dir
        self.state_dir = state_dir
        self.state_file = state_dir / "worker.json"
        self.max_parallel = max_parallel
        self.catchup = timedelta(hours=catchup_hours)
        self.refresh_debounce = timedelta(minutes=refresh_debounce_min)
        self.refresh_min_interval = timedelta(minutes=refresh_min_interval_min)
        self.bundle_deploy = bundle_deploy
        self.env = dict(os.environ if env is None else env)
        self.redactor = Redactor(self.env)
        self.refresher = refresher or Refresher(
            self.env.get("REFRESH_JOB_NAME", "finans-radar-refresh")
        )
        self.jobs = load_schedule(repo_dir / "ops" / "schedule.yml")
        self.lock = threading.RLock()
        self.queue: list[Job] = []
        self.running: dict[str, Job] = {}
        self.tails: dict[str, deque[str]] = {}
        self.state: dict[str, Any] = self._load_state()
        self.first_start = not self.state.get("last_fire")
        self.pending_requests: set[str] = set()
        self.startup_requests: list[Job] = []
        self.problems: list[str] = []
        self.started_at = datetime.now(UTC)

    # --- durum -------------------------------------------------------------------------------

    def _load_state(self) -> dict[str, Any]:
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _save_state(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.state_file)

    def _record(self, job: Job, **values: Any) -> None:
        with self.lock:
            entry = self.state.setdefault("jobs", {}).setdefault(job.name, {})
            entry.update(values)
            self._save_state()

    # --- açılış ------------------------------------------------------------------------------

    def check_config(self) -> list[str]:
        problems = []
        if self.env.get("INGEST_SINK", "local") != "volume":
            problems.append("INGEST_SINK=volume değil: dosyalar konteyner diskine yazılır")
        if not self.env.get("DATABRICKS_HOST"):
            problems.append("DATABRICKS_HOST eksik")
        if not (self.env.get("DATABRICKS_TOKEN") or self.env.get("DATABRICKS_CLIENT_SECRET")):
            problems.append("DATABRICKS_TOKEN eksik: veri volume'a yüklenemez, işler bekletiliyor")
        for key in ("EVDS_API_KEY", "TIINGO_API_KEY", "MASSIVE_API_KEY", "SEC_USER_AGENT"):
            if not self.env.get(key):
                problems.append(f"{key} eksik: bu anahtarı isteyen veri setleri atlanır")
        if not self.env.get("FRED_API_KEY"):
            problems.append(
                "FRED_API_KEY eksik: FRED anahtarsız CSV'den denenir, Akamai aralıklı 403 veriyor"
            )
        return problems

    @property
    def blocked(self) -> bool:
        return any(
            p.startswith("DATABRICKS_TOKEN") or p.startswith("DATABRICKS_HOST")
            for p in self.problems
        )

    def startup(self) -> None:
        self.problems = self.check_config()
        for problem in self.problems:
            log.warning("Ayar: %s", problem)
        if self.blocked:
            return
        if self.bundle_deploy:
            self._maybe_deploy()
        commands = read_requests(self.repo_dir / "ops" / "ingest_request.txt")
        sha = digest_text(commands)
        if commands and sha != self.state.get("request_sha"):
            jobs = request_jobs(commands)
            log.info("Yeni veri çekme isteği (%s): %d satır", sha, len(jobs))
            with self.lock:
                self.startup_requests = jobs
                self.pending_requests = {j.name for j in jobs}
                self.state["request_sha_pending"] = sha
        elif not commands:
            self.state["request_sha"] = sha
        self._requeue_interrupted()

    def _requeue_interrupted(self, now: datetime | None = None) -> None:
        """Önceki süreç kapanırken çalışmakta olan ya da sırada bekleyen zamanlanmış işler.

        Tetiklenme anı iş kuyruğa girerken kaydedildiği için, yeniden dağıtım işi yarıda keserse
        `due_jobs` onu bitmiş sayardı ve iş bir sonraki zamana kadar kaybolurdu. İstek işleri
        burada değil, `request_sha` ile yeniden çalışır."""
        now = now or datetime.now(UTC)
        entries = self.state.get("jobs", {})
        with self.lock:
            for job in self.jobs:
                entry = entries.get(job.name, {})
                if entry.get("last_status") not in ("running", "queued"):
                    continue
                since = entry.get("last_queued") or entry.get("last_start")
                if not since or now - datetime.fromisoformat(since) > self.catchup:
                    continue
                tries = int(entry.get("requeues", 0))
                if tries >= MAX_REQUEUES:
                    # İş konteyneri kendisi düşürüyorsa (ör. bellek) sonsuz döngüye girmesin
                    log.warning("%s %d kez yarıda kaldı: yeniden denenmiyor", job.name, tries + 1)
                    continue
                log.info("%s yarıda kalmış (%s): yeniden kuyruğa alındı", job.name, since)
                self.queue.append(job)
                self._record(job, last_status="queued", requeues=tries + 1)

    def _maybe_deploy(self) -> None:
        cli = shutil.which("databricks")
        if cli is None:
            log.warning("databricks CLI yok: bundle deploy atlandı")
            return
        sha = digest_tree(self.repo_dir, BUNDLE_PATHS)
        if sha == self.state.get("bundle_sha"):
            return
        log.info("Bundle dosyaları değişmiş (%s): deploy kuyruğa alındı", sha)
        self.state["bundle_sha_pending"] = sha
        self.queue.insert(
            0,
            Job(
                name="bundle-deploy",
                args=[],
                program=[cli, "bundle", "deploy", "-t", "prod"],
                cwd=str(self.repo_dir),
                timeout_minutes=30,
            ),
        )

    # --- zamanlama ---------------------------------------------------------------------------

    def tick(self, now: datetime | None = None) -> None:
        now = (now or datetime.now(UTC)).replace(second=0, microsecond=0)
        if self.blocked:
            return
        with self.lock:
            last_fire = self.state.setdefault("last_fire", {})
            names_waiting = {j.name for j in self.queue} | set(self.running)
            for job, fire, run in due_jobs(
                self.jobs, last_fire, now, self.catchup, self.first_start
            ):
                last_fire[job.name] = fire.isoformat()
                if not run:
                    log.info(
                        "%s: %s tetiklenmesi kaçırılmış, yetiştirme süresi dışında", job.name, fire
                    )
                    continue
                if job.name in names_waiting:
                    continue
                log.info("%s kuyruğa alındı (tetiklenme %s)", job.name, fire.isoformat())
                self.queue.append(job)
                names_waiting.add(job.name)
                self._record(job, last_status="queued", last_queued=fire.isoformat(), requeues=0)
            # Backfill istekleri zamanlanmış işlerin arkasına girer: günlük güncelleme beklemesin
            if self.startup_requests:
                self.queue.extend(self.startup_requests)
                self.startup_requests = []
            self.first_start = False
            self._save_state()
            while True:
                job = pick_next(self.queue, list(self.running.values()), self.max_parallel)
                if job is None:
                    break
                self.queue.remove(job)
                self.running[job.name] = job
                threading.Thread(target=self._run, args=(job,), daemon=True, name=job.name).start()
        self._maybe_refresh()

    # --- çalıştırma --------------------------------------------------------------------------

    def _run(self, job: Job) -> None:
        started = datetime.now(UTC)
        self._record(job, last_start=started.isoformat(), last_status="running")
        tail: deque[str] = deque(maxlen=60)
        self.tails[job.name] = tail
        env = {**self.env, **job.env}
        status = "failed"
        log.info(
            "▶ %s: %s", job.name, " ".join(job.args) if job.program is None else "bundle deploy"
        )
        try:
            proc = subprocess.Popen(
                job.command_line(),
                cwd=job.cwd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            deadline = time.monotonic() + job.timeout_minutes * 60
            timer = threading.Timer(job.timeout_minutes * 60, proc.kill)
            timer.start()
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    clean = self.redactor(line.rstrip())
                    tail.append(clean)
                    print(f"[{job.name}] {clean}", flush=True)
                code = proc.wait()
            finally:
                timer.cancel()
            if time.monotonic() > deadline:
                status = "timeout"
            else:
                status = "succeeded" if code == 0 else f"failed (çıkış {code})"
        except Exception as exc:  # çalıştırıcı bir işin hatasıyla durmasın
            tail.append(self.redactor(f"{type(exc).__name__}: {exc}"))
            log.error("%s başlatılamadı: %s", job.name, self.redactor(str(exc)))
        finished = datetime.now(UTC)
        log.info("■ %s: %s (%s)", job.name, status, finished - started)
        with self.lock:
            self.running.pop(job.name, None)
            self._record(job, last_end=finished.isoformat(), last_status=status)
            if job.name == "bundle-deploy" and status == "succeeded":
                self.state["bundle_sha"] = self.state.pop("bundle_sha_pending", None)
            if job.name in self.pending_requests:
                self.pending_requests.discard(job.name)
                if not self.pending_requests:
                    self.state["request_sha"] = self.state.pop("request_sha_pending", None)
            if job.refresh and (status == "succeeded" or status.startswith("failed")):
                # finans-ingest kısmi hatada da 1 döner; yazılan dosyalar için yine güncelle
                self.state["refresh_pending"] = True
                self.state["last_job_end"] = finished.isoformat()
            self._save_state()

    def _maybe_refresh(self) -> None:
        # İş bitiş zamanları gerçek saatle kaydedilir; karşılaştırma da gerçek saatle
        now = datetime.now(UTC)
        with self.lock:
            if not self.state.get("refresh_pending"):
                return
            last_end = self.state.get("last_job_end")
            if last_end and now - datetime.fromisoformat(last_end) < self.refresh_debounce:
                return
            last_refresh = self.state.get("last_refresh")
            if (
                last_refresh
                and now - datetime.fromisoformat(last_refresh) < self.refresh_min_interval
            ):
                return
            if "bundle-deploy" in self.running or any(
                j.name == "bundle-deploy" for j in self.queue
            ):
                return
        try:
            result = self.refresher.trigger()
        except Exception as exc:
            result = f"hata: {self.redactor(f'{type(exc).__name__}: {exc}')[:300]}"
        log.info("Databricks güncellemesi: %s", result)
        with self.lock:
            self.state["last_refresh_result"] = result
            if result.startswith("started"):
                self.state["refresh_pending"] = False
                self.state["last_refresh"] = now.isoformat()
            elif result != "busy":
                # Kalıcı hata ambarı/kotayı yormasın: bir sonraki denemeyi aralık kadar ertele
                self.state["last_refresh"] = now.isoformat()
            self._save_state()

    # --- durum ucu ---------------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        now = datetime.now(UTC)
        with self.lock:
            jobs = []
            for job in self.jobs:
                entry = dict(self.state.get("jobs", {}).get(job.name, {}))
                nxt = job.cron.next(now) if job.cron else None
                jobs.append(
                    {
                        "name": job.name,
                        "cron": job.cron.expr if job.cron else None,
                        "command": " ".join(job.args),
                        "next": nxt.isoformat() if nxt else None,
                        **entry,
                    }
                )
            return {
                "ok": True,
                "now": now.isoformat(),
                "started_at": self.started_at.isoformat(),
                "problems": self.problems,
                "running": {name: list(self.tails.get(name, []))[-8:] for name in self.running},
                "queue": [j.name for j in self.queue],
                "jobs": jobs,
                "other_jobs": {
                    k: v
                    for k, v in self.state.get("jobs", {}).items()
                    if k not in {j.name for j in self.jobs}
                },
                "refresh": {
                    "pending": self.state.get("refresh_pending", False),
                    "last": self.state.get("last_refresh"),
                    "result": self.state.get("last_refresh_result"),
                },
                "bundle_sha": self.state.get("bundle_sha"),
                "request_sha": self.state.get("request_sha"),
            }


def serve_status(worker: Worker, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (http.server arayüzü)
            if self.path.rstrip("/") not in ("/healthz", ""):
                self.send_error(404)
                return
            body = json.dumps(worker.status(), ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # sağlık kontrolleri loglanmaz
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True, name="status").start()
    return server


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    env = os.environ
    worker = Worker(
        repo_dir=Path(env.get("WORKER_REPO_DIR", Path.cwd())),
        state_dir=Path(env.get("WORKER_STATE_DIR", "/state")),
        max_parallel=int(env.get("WORKER_MAX_PARALLEL", "2")),
        catchup_hours=float(env.get("WORKER_CATCHUP_HOURS", "36")),
        bundle_deploy=env.get("WORKER_BUNDLE_DEPLOY", "1") not in ("0", "false", "no"),
    )
    serve_status(worker, int(env.get("WORKER_PORT", "8080")))
    worker.startup()
    log.info(
        "Çalıştırıcı hazır: %d zamanlanmış iş, kuyrukta %d iş", len(worker.jobs), len(worker.queue)
    )
    while True:
        try:
            worker.tick()
        except Exception:
            log.exception("Zamanlama döngüsünde hata")
        time.sleep(20)


if __name__ == "__main__":
    sys.exit(main())
