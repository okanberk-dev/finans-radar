"""Bakım için salt okunur sorgular (konteynerde): python -m app.query <ad> [sembol]

Hazır denetimler veri tutarlılığına bakar; ad yerine SELECT ile başlayan bir sorgu da verilebilir.
"""

from __future__ import annotations

import sys

from . import db

CHECKS: dict[str, str] = {
    # Yıl sonundan yıl sonuna hisse getirisinin ortancası (düzeltilmiş ve ham) ve piyasa vekili
    "bist_yillik": """
        WITH ye AS (
          SELECT symbol, year(date) AS y, max_by(adj_close, date) AS a, max_by(close, date) AS c
          FROM bist_prices GROUP BY 1, 2),
        r AS (
          SELECT y, a / lag(a) OVER (PARTITION BY symbol ORDER BY y) - 1 AS ra,
                 c / lag(c) OVER (PARTITION BY symbol ORDER BY y) - 1 AS rc
          FROM ye),
        ew AS (SELECT year(date) AS y, max_by(idx, date) AS ew FROM bist_ew GROUP BY 1)
        SELECT y, count(ra) AS n, round(median(ra), 3) AS med_adj, round(median(rc), 3) AS med_raw,
               round(ew.ew / lag(ew.ew) OVER (ORDER BY y) - 1, 3) AS ew_ret
        FROM r LEFT JOIN ew USING (y) GROUP BY y, ew.ew ORDER BY y
    """,
    # Bir hissenin yıl sonu fiyatları ve düzeltme çarpanı
    "hisse": """
        SELECT year(date) AS y, max(date) AS last_day, max_by(close, date) AS close,
               max_by(adj_close, date) AS adj_close,
               round(max_by(adj_close / close, date), 6) AS factor,
               count(*) FILTER (WHERE corporate_action_day) AS actions
        FROM bist_prices WHERE symbol = ? GROUP BY 1 ORDER BY 1
    """,
    # Bir hissenin kurumsal işlem günleri: önceki güne göre ham ve düzeltilmiş değişim
    "olaylar": """
        SELECT * FROM (
          SELECT date, close, adj_close,
                 round(close / lag(close) OVER w - 1, 4) AS raw_chg,
                 round(adj_close / lag(adj_close) OVER w - 1, 4) AS adj_chg, corporate_action_day
          FROM bist_prices WHERE symbol = ? WINDOW w AS (ORDER BY date))
        WHERE corporate_action_day OR abs(adj_chg) > 0.25 ORDER BY date
    """,
    # Düzeltilmiş fiyatta günlük ±%25'i aşan hareketler (yıl bazında; limitler bunu engeller)
    "sicramalar": """
        SELECT year(date) AS y, count(*) AS n,
               count(*) FILTER (WHERE chg < -0.25) AS down, count(*) FILTER (WHERE chg > 0.25) AS up
        FROM (SELECT date, adj_close / lag(adj_close) OVER (PARTITION BY symbol ORDER BY date) - 1
              AS chg FROM bist_prices)
        WHERE abs(chg) > 0.25 GROUP BY 1 ORDER BY 1
    """,
}


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("kullanım: python -m app.query <" + "|".join(CHECKS) + "> [sembol]")
    name, args = sys.argv[1], sys.argv[2:]
    if name in CHECKS:
        sql, params = CHECKS[name], [a.upper() for a in args]
    else:
        sql, params = " ".join(sys.argv[1:]), []
        if not sql.lstrip().upper().startswith(("SELECT", "WITH", "DESCRIBE")):
            raise SystemExit("yalnızca SELECT / WITH / DESCRIBE")
    db.reload()
    rows = db.rows(sql, params or None)
    if not rows:
        print("(boş)")
        return
    cols = list(rows[0])
    print("\t".join(cols))
    for r in rows[:400]:
        print("\t".join("" if r[c] is None else str(r[c]) for c in cols))
    if len(rows) > 400:
        print(f"... {len(rows) - 400} satır daha")


if __name__ == "__main__":
    main()
