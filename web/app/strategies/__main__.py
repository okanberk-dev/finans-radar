"""Strateji derleyicisi komut satırı (ADR-042).

    python -m app.strategies calistir [--zorla] [--adim 15]   sinyaller, karne, ileriye dönük kayıt
    python -m app.strategies durum                            son derlemenin özeti
    python -m app.strategies rapor [--adim 15] [--pazar bist] karne tablosu (Markdown, yalnızca okur)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from .. import config
from . import build as B


def _calistir(args: argparse.Namespace) -> int:
    meta = B.build(step=args.adim, force=args.zorla)
    keep = ("skipped", "error", "seconds", "timings", "markets", "signals", "paper", "built_at")
    print(json.dumps({k: meta.get(k) for k in keep if k in meta}, ensure_ascii=False,
                     default=str, indent=1))
    return 1 if meta.get("error") else 0


def _durum(_: argparse.Namespace) -> int:
    meta = B.read_meta()
    if not meta:
        print("Henüz derleme yok.")
        return 1
    meta.pop("fingerprint", None)
    print(json.dumps(meta, ensure_ascii=False, default=str, indent=1))
    return 0


def _rapor(args: argparse.Namespace) -> int:
    """Siteye yazmadan, verilen adımla karneyi hesaplayıp Markdown tablo basar (araştırma için)."""
    from . import engine, report
    from . import registry as R

    inputs = B._site_inputs()
    con = engine.connect(config.DATA_DIR, B.MEMORY, B.THREADS)
    markets = [args.pazar] if args.pazar else list(R.MARKETS)
    runs = engine.run_all(con, args.adim, inputs["rf"], markets)
    ev = report.evaluate(con, [r.k for r in runs], args.adim)
    print(markdown(ev, args.adim))
    return 0


def markdown(ev: dict, step: int) -> str:
    from . import registry as R

    idx = {(r["strategy"], r["market"], r["h"], r["side"], r["period"]): r for r in ev["karne"]}
    lines = [
        f"Adım {step} işlem günü; birincil ufuk {R.PRIMARY_H} gün; maliyet sonrası, ölçüte göre "
        f"fazla getiri. Deneme sayısı N = {ev.get('trials')}.",
        "",
        "| Strateji | Pazar | Durum | Dönem | Sinyal | İsabet | Ort. net | t (NW) | Sharpe | "
        "En büyük düşüş | Deflated Sharpe | Yılda işlem |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]

    def pct(x: float | None, d: int = 1) -> str:
        return "–" if x is None else f"{x * 100:+.{d}f}%"

    def num(x: float | None, d: int = 2) -> str:
        return "–" if x is None else f"{x:.{d}f}"

    for (s, m), st in sorted(ev.get("status", {}).items()):
        for p in ("secim", "test", "son5"):
            r = idx.get((s, m, R.PRIMARY_H, "ALL", p))
            if not r:
                continue
            lines.append(
                f"| {R.STRATEGIES[s].name} | {m} | {R.STATUS[st][0]} | {p} | {r['n']} | "
                f"{pct(r['hit'], 0).lstrip('+')} | {pct(r['avg'], 2)} | {num(r.get('t'))} | "
                f"{num(r.get('sharpe'))} | {pct(r.get('mdd'), 0)} | {num(r.get('dsr'))} | "
                f"{num(r.get('trades_py'), 1)} |"
            )
    pbo = ev.get("pbo") or {}
    if pbo:
        lines += ["", "PBO (seçim dönemi, 16 parça): "
                  + ", ".join(f"{m} {num(v)}" for m, v in pbo.items())]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="python -m app.strategies")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calistir", help="sinyalleri, karneyi ve ileriye dönük kaydı kurar")
    c.add_argument("--zorla", action="store_true", help="girdi değişmese de yeniden kur")
    c.add_argument("--adim", type=int, default=None, help="değerlendirme aralığı (işlem günü)")
    c.set_defaults(fn=_calistir)
    d = sub.add_parser("durum", help="son derlemenin özeti")
    d.set_defaults(fn=_durum)
    r = sub.add_parser("rapor", help="karneyi Markdown olarak basar (siteye yazmaz)")
    r.add_argument("--adim", type=int, default=15)
    r.add_argument("--pazar", choices=("bist", "abd"), default=None)
    r.set_defaults(fn=_rapor)
    args = p.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
