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
    # Bir hissenin iki tarih arasındaki günlük satırları
    "fiyat": """
        SELECT date, close, adj_close, round(adj_close / close, 6) AS factor, traded_value,
               corporate_action_day
        FROM bist_prices WHERE symbol = ? AND date BETWEEN ?::DATE AND ?::DATE ORDER BY date
    """,
    # Son iki yılda ay sonundan ay sonuna getiri dağılımı ve kurumsal işlem sayısı
    "aylik": """
        WITH me AS (
          SELECT symbol, date_trunc('month', date) AS m, max_by(close, date) AS c,
                 max_by(adj_close, date) AS a, count(*) FILTER (WHERE corporate_action_day) AS acts
          FROM bist_prices WHERE date >= current_date - INTERVAL 25 MONTH GROUP BY 1, 2),
        r AS (
          SELECT m, acts, c / lag(c) OVER (PARTITION BY symbol ORDER BY m) - 1 AS rc,
                 a / lag(a) OVER (PARTITION BY symbol ORDER BY m) - 1 AS ra
          FROM me)
        SELECT m, count(rc) AS n, sum(acts) AS acts, round(median(rc), 3) AS med_raw,
               round(median(ra), 3) AS med_adj, round(quantile_cont(ra, 0.1), 3) AS p10,
               round(quantile_cont(ra, 0.9), 3) AS p90
        FROM r GROUP BY 1 ORDER BY 1
    """,
    # Yılbaşından bu yana en kötü düzeltilmiş getiriler (ham fiyatlarla birlikte)
    "en_kotu": """
        WITH b AS (SELECT max(date) AS d0 FROM bist_prices
                   WHERE date < date_trunc('year', (SELECT max(date) FROM bist_prices))),
        a AS (
          SELECT symbol, max_by(close, date) FILTER (WHERE date <= b.d0) AS c0,
                 max_by(adj_close, date) FILTER (WHERE date <= b.d0) AS a0,
                 max_by(close, date) AS c1, max_by(adj_close, date) AS a1,
                 count(*) FILTER (WHERE corporate_action_day AND date > b.d0) AS acts
          FROM bist_prices, b WHERE date >= b.d0 - 10 GROUP BY 1)
        SELECT symbol, c0, c1, round(c1 / c0 - 1, 3) AS raw_ret, round(a1 / a0 - 1, 3) AS adj_ret,
               acts
        FROM a WHERE a0 > 0 ORDER BY adj_ret LIMIT 40
    """,
    # Piyasa genelinde 4 günden uzun veri boşlukları (bayram tatilleri de görünür)
    "bosluklar": """
        SELECT * FROM (
          SELECT lag(d) OVER (ORDER BY d) AS before, d AS after,
                 d - lag(d) OVER (ORDER BY d) AS days, n
          FROM (SELECT date AS d, count(*) AS n FROM bist_prices GROUP BY 1))
        WHERE days > 4 ORDER BY after
    """,
    # Düzeltilmiş fiyatta günlük ±%25'i aşan hareketler (yıl bazında; limitler bunu engeller)
    "sicramalar": """
        SELECT year(date) AS y, count(*) AS n,
               count(*) FILTER (WHERE chg < -0.25) AS down, count(*) FILTER (WHERE chg > 0.25) AS up
        FROM (SELECT date, adj_close / lag(adj_close) OVER (PARTITION BY symbol ORDER BY date) - 1
              AS chg FROM bist_prices)
        WHERE abs(chg) > 0.25 GROUP BY 1 ORDER BY 1
    """,
    # Bir yılda ±%25 sıçramaların günlere dağılımı: aynı günde çok hisse = tarih/bülten hatası
    "sicrama_gunleri": """
        SELECT date, prev_date, count(*) AS n, round(median(chg), 3) AS med_chg,
               round(median(raw), 3) AS med_raw, string_agg(symbol, ',' ORDER BY symbol) AS symbols
        FROM (SELECT symbol, date, lag(date) OVER w AS prev_date,
                     adj_close / lag(adj_close) OVER w - 1 AS chg,
                     close / lag(close) OVER w - 1 AS raw
              FROM bist_prices WINDOW w AS (PARTITION BY symbol ORDER BY date))
        WHERE abs(chg) > 0.25 AND year(date) = ?::INT
        GROUP BY 1, 2 ORDER BY n DESC, date LIMIT 40
    """,
    # ABD hissesinin son 15 ayı: ay sonu, ay içi tepe/dip ve en büyük günlük hareket
    # (portföydeki "zirveden düşüş" uyarısının gerçek mi, hatalı bir gün mü olduğunu ayırır)
    "abd_aylik": """
        SELECT date_trunc('month', date)::DATE AS m, max(date)::DATE AS last_day, count(*) AS n,
               max_by(close, date) AS close, round(max(adj_close), 2) AS hi,
               round(min(adj_close), 2) AS lo, round(max(abs(chg)), 3) AS max_day_move
        FROM (SELECT date, close, adj_close,
                     adj_close / lag(adj_close) OVER (ORDER BY date) - 1 AS chg
              FROM us_prices WHERE ticker = ?)
        WHERE date >= (SELECT max(date) FROM us_prices) - INTERVAL 15 MONTH
        GROUP BY 1 ORDER BY 1
    """,
    "abd_fiyat": """
        SELECT date::DATE AS date, close, adj_close, value_traded
        FROM us_prices WHERE ticker = ? AND date BETWEEN ?::DATE AND ?::DATE ORDER BY date
    """,
    # Düzeltilmiş seride günlük %40'tan büyük sıçrama: çoğunlukla işlenmemiş bölünme ya da veri hatası
    "abd_sicramalar": """
        SELECT ticker, date::DATE AS date, round(prev, 2) AS prev_adj, round(adj_close, 2) AS adj,
               round(close, 2) AS close, round(adj_close / prev - 1, 3) AS chg
        FROM (SELECT ticker, date, close, adj_close,
                     lag(adj_close) OVER (PARTITION BY ticker ORDER BY date) AS prev
              FROM us_prices)
        WHERE prev > 0 AND abs(adj_close / prev - 1) > 0.4
        ORDER BY abs(adj_close / prev - 1) DESC
        LIMIT 40
    """,
    # S&P 500'ün her yıl 30 Haziran'daki üyelerinden kaçının o hafta fiyatı var (ADR-040):
    # eksik kalanlar sonradan çıkarılmış hisselerdir (hayatta kalma yanlılığının büyüklüğü)
    "sp500_kapsam": """
        WITH d AS (SELECT make_date(range::INT, 6, 30) AS day FROM range(2011, 2100)
                   WHERE make_date(range::INT, 6, 30) <= (SELECT max(date) FROM us_prices)),
        m AS (SELECT d.day, s.symbol, s.end_date FROM d JOIN sp500_membership s
              ON (s.start_date IS NULL OR s.start_date <= d.day)
             AND (s.end_date IS NULL OR s.end_date > d.day)),
        p AS (SELECT DISTINCT m.day, m.symbol FROM m JOIN us_prices u
              ON u.ticker = m.symbol AND u.date BETWEEN m.day - INTERVAL 7 DAY AND m.day)
        SELECT m.day, count(*) AS uye, count(p.symbol) AS fiyatli,
               count(*) FILTER (WHERE m.end_date IS NOT NULL) AS sonradan_cikan,
               count(p.symbol) FILTER (WHERE m.end_date IS NOT NULL) AS cikan_fiyatli,
               round(count(p.symbol) / count(*), 3) AS kapsam
        FROM m LEFT JOIN p USING (day, symbol) GROUP BY 1 ORDER BY 1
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
