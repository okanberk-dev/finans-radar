"""Portföy ve izleme listesindeki ABD hisselerinin yedek fiyat geçmişi: Tiingo günlük (ADR-041).

Pipeline'ın ABD fiyat tablosu (us_prices) endeks üyelerini, ingest'teki WATCHLIST_US'i ve Nasdaq
sembol dizinindeki adi hisseleri kapsar. Portföydeki bir hisse bu evrende yoksa (2026-12: IONQ ve
yeni listelenen ANT, evren genişletmesi canlıya alınmadan önce) fiyat geçmişi, "Son işlem günü"
kartı ve günlük değişim boş kalıyordu; detay sayfası 404 veriyordu.

- us_prices'ta hiç satırı olmayan portföy / WATCHLIST_US hisseleri için Tiingo meta
  (`/tiingo/daily/<t>`: ad, borsa, ilk ve son gün; 404 = Tiingo'da böyle bir sembol yok) ve tüm
  günlük fiyatlar (`/tiingo/daily/<t>/prices?startDate=`) istenir.
- Sonuç `pf_prices.parquet` ve `pf_meta.json`'a yazılır. db, us_prices görünümüne bu satırları
  yalnızca pipeline'da olmayan semboller için ve pipeline'ın son gününe kadar ekler: pipeline
  hisseyi kapsamaya başlayınca yedek kendiliğinden devreden çıkar, piyasanın "son günü" ileri
  kaymaz.
- Sembol başına New York gününde bir kez, çalıştırma başına en fazla MAX_PER_RUN sembol; istekler
  anlık fiyatın saatlik/günlük sayacından düşer (anahtar ingest'le ortak).

Konteynerde:  python -m app.pfhistory   (anlık fiyat görevi her çalıştırmada bunu da çağırır)
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from . import config, db, realtime

log = logging.getLogger(__name__)

FILE = "pf_prices.parquet"
META = "pf_meta.json"
DAILY = "https://api.tiingo.com/tiingo/daily/{t}"
MAX_PER_RUN = 2
SCHEMA = pa.schema(
    [
        ("ticker", pa.string()),
        ("date", pa.date32()),
        ("close", pa.float64()),
        ("adj_close", pa.float64()),
        ("value_traded", pa.float64()),
    ]
)


def symbols() -> list[str]:
    """Portföydeki (izlenenler dahil) ABD hisseleri ve WATCHLIST_US."""
    from . import portfolio

    syms = [h.symbol for h in portfolio.load().holdings if h.market == "abd"]
    return list(dict.fromkeys(realtime.norm(s) for s in [*syms, *realtime.watchlist()] if s))


def base_tickers(syms: list[str]) -> set[str]:
    """Pipeline'ın fiyat tablosunda (yedek satırlar hariç) bulunan semboller."""
    path = config.DATA_DIR / "us_prices.parquet"
    if not syms or not path.exists():
        return set()
    marks = ", ".join("?" for _ in syms)
    rows = db.rows(
        f"SELECT DISTINCT ticker FROM read_parquet('{path.as_posix()}') WHERE ticker IN ({marks})",
        syms,
    )
    return {r["ticker"] for r in rows}


def needed(syms: list[str] | None = None) -> list[str]:
    syms = symbols() if syms is None else syms
    have = base_tickers(syms)
    return [s for s in syms if s not in have]


def meta() -> dict[str, dict[str, Any]]:
    m = realtime._read(META, {})
    return m if isinstance(m, dict) else {}


def info(symbol: str) -> dict[str, Any] | None:
    """Tiingo'nun sembol bilgisi (ad, borsa, geçerlilik); hiç sorulmadıysa None."""
    m = meta().get(realtime.norm(symbol))
    return m if isinstance(m, dict) else None


def parse_prices(payload: Any, symbol: str) -> list[dict[str, Any]]:
    rows = []
    for r in payload if isinstance(payload, list) else []:
        try:
            day = date.fromisoformat(str(r["date"])[:10])
            close = float(r["close"])
        except (KeyError, TypeError, ValueError):
            continue
        if close <= 0:
            continue
        adj = r.get("adjClose")
        vol = r.get("volume")
        rows.append(
            {
                "ticker": symbol,
                "date": day,
                "close": close,
                "adj_close": float(adj) if adj else close,
                "value_traded": close * float(vol) if vol else None,
            }
        )
    return rows


def _save(new: dict[str, list[dict[str, Any]]]) -> None:
    path = config.DATA_DIR / FILE
    keep: list[dict[str, Any]] = []
    if path.exists():
        keep = [r for r in pq.read_table(path).to_pylist() if r["ticker"] not in new]
    rows = keep + [r for rs in new.values() for r in rs]
    tmp = path.with_name(path.name + ".tmp")
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), tmp)
    tmp.replace(path)


def refresh(
    now: datetime | None = None, client: httpx.Client | None = None, syms: list[str] | None = None
) -> dict[str, Any]:
    """Eksik sembollerin geçmişini Tiingo'dan tamamlar; ne yaptığını döndürür."""
    now = now or datetime.now(UTC)
    today = now.astimezone(realtime.NY).date().isoformat()
    known = meta()
    todo = [s for s in needed(syms) if (known.get(s) or {}).get("checked") != today]
    if not todo:
        return {"status": "gerek yok"}
    if not config.TIINGO_API_KEY:
        return {"status": "anahtar yok", "eksik": todo}
    usage = realtime._usage(now)
    if realtime.blocked(usage, now):
        return {"status": "hız sınırı", "until": usage["blocked_until"]}
    todo = realtime.admit(todo, usage)[:MAX_PER_RUN]  # aylık farklı sembol payından
    own = client is None
    client = client or httpx.Client(timeout=60)
    fetched: dict[str, list[dict[str, Any]]] = {}
    done: dict[str, str] = {}
    try:
        for s in todo:
            if realtime.requests_left(usage) < 2:
                done[s] = "pay doldu"
                break
            url = DAILY.format(t=realtime.tiingo_ticker(s))
            resp = client.get(url, headers=realtime.tiingo_headers())
            realtime.count(usage, resp)
            if realtime.is_rate_limited(resp):
                done[s] = "hız sınırı"
                realtime.note_rate_limit(usage, resp, now)
                break
            if resp.status_code == 404:
                known[s] = {"checked": today, "valid": False}
                done[s] = "Tiingo'da yok"
                continue
            if resp.status_code != 200:
                known[s] = {"checked": today, "error": resp.status_code}
                done[s] = f"http {resp.status_code}"
                continue
            m = resp.json() if resp.content else {}
            m = m if isinstance(m, dict) else {}
            start = str(m.get("startDate") or "")[:10] or "2000-01-01"
            px = client.get(
                url + "/prices", params={"startDate": start}, headers=realtime.tiingo_headers()
            )
            realtime.count(usage, px)
            if realtime.is_rate_limited(px):
                done[s] = "hız sınırı"
                realtime.note_rate_limit(usage, px, now)
                break
            rows = parse_prices(px.json() if px.status_code == 200 else [], s)
            known[s] = {
                "checked": today,
                "valid": True,
                "name": (m.get("name") or "").strip() or None,
                "exchange": m.get("exchangeCode"),
                "start": m.get("startDate"),
                "end": m.get("endDate"),
                "rows": len(rows),
            }
            if rows:
                fetched[s] = rows
            done[s] = f"{len(rows)} gün"
    finally:
        if own:
            client.close()
        realtime._write(realtime.USAGE, usage)
        realtime._write(META, known)
    if fetched:
        _save(fetched)
        db.reload()
    return {"status": "çalıştı", "semboller": done}


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    try:
        out = refresh()
    except httpx.HTTPError as e:
        print({"status": "hata", "type": type(e).__name__})  # anahtar ya da URL yazılmaz
        raise SystemExit(1) from None
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
