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
from . import diagnose, view


def _calistir(args: argparse.Namespace) -> int:
    meta = B.build(step=args.adim, force=args.zorla)
    keep = ("skipped", "error", "seconds", "timings", "markets", "signals", "paper", "built_at")
    print(
        json.dumps(
            {k: meta.get(k) for k in keep if k in meta}, ensure_ascii=False, default=str, indent=1
        )
    )
    # Zamanlanmış görevin çıktısı canlı durumu göstersin: hangi strateji çalışıyor, hangisi neden
    # çalışmıyor (derleme atlanmış olsa da son derlemenin karnesi)
    print("\n".join(diagnose.summary(meta, view._table("strat_karne"))))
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
    import time

    from . import engine, report
    from . import registry as R

    t0 = time.monotonic()
    inputs = B._site_inputs()
    con = engine.connect(config.DATA_DIR, B.MEMORY, B.THREADS)
    markets = [args.pazar] if args.pazar else list(R.MARKETS)
    runs = engine.run_all(con, args.adim, inputs["rf"], markets)
    done = [r.k for r in runs]
    ev = report.evaluate(con, done, args.adim)
    cur = report.curves(con, args.adim)
    bases = report.curve_periods(cur, ev.get("latest", {}), inputs["cpi"], inputs["usd"])
    info = con.execute(
        "SELECT market, count(*), count(DISTINCT k), min(d), max(d) FROM sig GROUP BY 1"
    ).fetchall()
    print(markdown(ev, args.adim, bases))
    print()
    for m, n, k, d0, d1 in info:
        print(f"- {m}: {n:,} sinyal satırı, {k:,} hisse, {d0} – {d1}")
    print(
        f"- süre {time.monotonic() - t0:.0f} sn, bellek sınırı {B.MEMORY}, {B.THREADS} iş parçacığı"
    )
    return 0


def markdown(ev: dict, step: int, bases: list[dict] | None = None) -> str:
    from . import registry as R

    idx = {(r["strategy"], r["market"], r["h"], r["side"], r["period"]): r for r in ev["karne"]}

    def pct(x: float | None, d: int = 1, plus: bool = True) -> str:
        if x is None:
            return "–"
        return f"{x * 100:+.{d}f}%" if plus else f"{x * 100:.{d}f}%"

    def num(x: float | None, d: int = 2) -> str:
        return "–" if x is None else f"{x:.{d}f}"

    def name(s: str) -> str:
        return R.STRATEGIES[s].name

    order = sorted(
        ev.get("status", {}).items(), key=lambda kv: (kv[0][1], list(R.STRATEGIES).index(kv[0][0]))
    )
    lines = [
        f"Adım {step} işlem günü; birincil ufuk {R.PRIMARY_H} gün; maliyet sonrası, ölçüte göre "
        f"fazla getiri (SAT'ta işaret ters). Deneme sayısı N = {ev.get('trials')}; Sharpe "
        f"varyansı {num(ev.get('sr_var'), 4)}. Seçim dönemi < {R.HOLDOUT}, test ≥ {R.HOLDOUT}.",
        "",
        f"**1. Birincil ufuk ({R.PRIMARY_H} işlem günü), AL ve SAT birlikte**",
        "",
        "| Strateji | Pazar | Durum | Dönem | Sinyal | İsabet | Ort. net | t (NW) | p | Sharpe | "
        "En büyük düşüş | Deflated Sharpe | Yılda işlem |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for (s, m), st in order:
        for p in ("secim", "test", "son5"):
            r = idx.get((s, m, R.PRIMARY_H, "ALL", p))
            if not r:
                continue
            lines.append(
                f"| {name(s)} | {m} | {R.STATUS[st][0]} | {p} | {r['n']:,} | "
                f"{pct(r['hit'], 0, False)} | {pct(r['avg'], 2)} | {num(r.get('t'))} | "
                f"{num(r.get('p'), 3)} | {num(r.get('sharpe'))} | {pct(r.get('mdd'), 0)} | "
                f"{num(r.get('dsr'))} | {num(r.get('trades_py'), 1)} |"
            )
    lines += [
        "",
        f"**2. AL ve SAT ayrı (seçim / test dönemi, {R.PRIMARY_H} gün)**",
        "",
        "| Strateji | Pazar | AL seçim: n / isabet / ort. | AL test | SAT seçim | SAT test |",
        "|---|---|---|---|---|---|",
    ]

    def cell(r: dict | None) -> str:
        if not r or not r.get("n"):
            return "–"
        return f"{r['n']:,} / {pct(r['hit'], 0, False)} / {pct(r['avg'], 2)}"

    for (s, m), _ in order:
        lines.append(
            f"| {name(s)} | {m} | "
            + " | ".join(
                cell(idx.get((s, m, R.PRIMARY_H, side, p)))
                for side in ("AL", "SAT")
                for p in ("secim", "test")
            )
            + " |"
        )
    lines += [
        "",
        "**3. Ufuklar (seçim dönemi, AL ve SAT birlikte): ort. net / t / isabet**",
        "",
        "| Strateji | Pazar | " + " | ".join(f"{h} gün" for h in R.HORIZONS) + " |",
        "|---|---|" + "---|" * len(R.HORIZONS),
    ]
    for (s, m), _ in order:
        cells = []
        for h in R.HORIZONS:
            r = idx.get((s, m, h, "ALL", "secim"))
            cells.append(
                "–"
                if not r
                else f"{pct(r['avg'], 2)} / {num(r.get('t'))} / {pct(r['hit'], 0, False)}"
            )
        lines.append(f"| {name(s)} | {m} | " + " | ".join(cells) + " |")
    if bases:
        lines += [
            "",
            f"**4. AL sepeti ve ölçüt, yıllık bileşik ({R.PRIMARY_H} günlük örtüşmeyen pencereler, maliyetli)**",
            "",
            "| Strateji | Pazar | Dönem | AL: TL | AL: reel TL | AL: USD | Ölçüt: TL | Ölçüt: reel TL | Ölçüt: USD |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for b in sorted(
            bases, key=lambda x: (x["market"], list(R.STRATEGIES).index(x["strategy"]), x["period"])
        ):
            if b["period"] not in ("secim", "test"):
                continue
            lines.append(
                f"| {name(b['strategy'])} | {b['market']} | {b['period']} | {pct(b.get('al_try'))} | "
                f"{pct(b.get('al_real'))} | {pct(b.get('al_usd'))} | {pct(b.get('bench_try'))} | "
                f"{pct(b.get('bench_real'))} | {pct(b.get('bench_usd'))} |"
            )
    pbo = ev.get("pbo") or {}
    if pbo:
        lines += [
            "",
            "PBO (seçim dönemi, 16 parça, stratejiler arası seçim): "
            + ", ".join(f"{m} {num(v)}" for m, v in pbo.items()),
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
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
