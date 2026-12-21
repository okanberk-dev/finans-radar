"""finans-ingest CLI.

Örnekler:
    finans-ingest list
    finans-ingest run bist.equity_daily --start 2016-01-01
    finans-ingest schedule daily
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date

from finans_radar.core.http import HttpClient
from finans_radar.core.settings import get_settings
from finans_radar.core.sinks import get_sink
from finans_radar.ingest.registry import all_connectors
from finans_radar.ingest.runner import RunResult, run_dataset


def _parse_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _targets(spec: str) -> list[tuple[str, str]]:
    connectors = all_connectors()
    source, _, dataset = spec.partition(".")
    if source not in connectors:
        raise SystemExit(f"Bilinmeyen kaynak: {source}")
    datasets = connectors[source].datasets
    if dataset:
        if dataset not in datasets:
            raise SystemExit(f"{source} içinde bilinmeyen veri seti: {dataset}")
        return [(source, dataset)]
    return [(source, name) for name in datasets]


def _print_summary(results: list[RunResult]) -> int:
    failed = 0
    print("\nÖzet:")
    for r in results:
        print(
            f"  {r.status:9s} {r.source}.{r.dataset}: {r.rows} satır, {len(r.files)} dosya {r.message}"
        )
        for err in r.errors[:3]:
            print(f"            ! {err.splitlines()[0][:200]}")
        failed += r.status == "failed"
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="finans-ingest", description="Veri çekme CLI")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="Kaynakları ve veri setlerini listele")

    run = sub.add_parser("run", help="Bir kaynağı ya da veri setini çalıştır")
    run.add_argument("targets", nargs="+", help="kaynak veya kaynak.veri_seti")
    run.add_argument("--start")
    run.add_argument("--end")
    run.add_argument("--backfill", action="store_true", help="Önerilen en eski tarihten başla")
    run.add_argument("--force", action="store_true", help="Var olan dosyaları yeniden indir")
    run.add_argument("--dry-run", action="store_true")

    sched = sub.add_parser("schedule", help="Bir zamanlama grubundaki tüm veri setlerini çalıştır")
    sched.add_argument("group", choices=["daily", "weekly", "monthly"])
    sched.add_argument("--sources", nargs="*", help="Yalnızca bu kaynaklar")
    sched.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    connectors = all_connectors()
    if args.command == "list":
        for name, cls in connectors.items():
            print(f"{name}: {cls.description}")
            for ds in cls.datasets.values():
                req = f" [gerekli: {', '.join(ds.requires).upper()}]" if ds.requires else ""
                print(f"  - {ds.name} ({ds.schedule}): {ds.description}{req}")
        return 0

    settings = get_settings()
    sink = get_sink(settings)
    results: list[RunResult] = []
    with HttpClient(settings.user_agent, settings.http_timeout) as http:
        if args.command == "run":
            for target in args.targets:
                for source, dataset in _targets(target):
                    spec = connectors[source].datasets[dataset]
                    start = _parse_date(args.start)
                    if args.backfill and not start:
                        start = spec.backfill_start
                    print(f"→ {source}.{dataset}", flush=True)
                    results.append(
                        run_dataset(
                            source,
                            dataset,
                            settings=settings,
                            sink=sink,
                            http=http,
                            start=start,
                            end=_parse_date(args.end),
                            force=args.force,
                            dry_run=args.dry_run,
                        )
                    )
        else:
            for source, cls in connectors.items():
                if args.sources and source not in args.sources:
                    continue
                for dataset, spec in cls.datasets.items():
                    if spec.schedule != args.group:
                        continue
                    if spec.optional and any(not settings.has(r) for r in spec.requires):
                        continue  # isteğe bağlı kaynak, anahtarı yok: sessizce atla (ADR-041)
                    print(f"→ {source}.{dataset}", flush=True)
                    results.append(
                        run_dataset(
                            source,
                            dataset,
                            settings=settings,
                            sink=sink,
                            http=http,
                            dry_run=args.dry_run,
                        )
                    )
    return _print_summary(results)


if __name__ == "__main__":
    sys.exit(main())
