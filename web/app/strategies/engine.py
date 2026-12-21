"""İleriye kayan test motoru (ADR-042): göstergeler, evren, sinyaller ve ileri getiriler.

Bütün hesap sitenin yerel Parquet kopyası üzerinde, web isteğinden ayrı bir süreçte DuckDB ile
yapılır. Her gösterge yalnızca geriye bakan pencerelerle kurulur; t günündeki sinyal t'den
sonraki hiçbir satıra dokunmaz (testlerde gelecekteki fiyatlar değiştirilerek sınanır). İleri
getiriler ayrı tabloda tutulur ve yalnızca değerlendirmede kullanılır.

Bir pazar için oluşan tablolar (``{m}`` = bist | abd):
- ``cal_{m}``: işlem günleri (ölçüt endeksinin günleri) ve sıra numarası ``i``
- ``grid_{m}``: değerlendirme günleri (sabit başlangıçtan her ``step`` işlem gününde bir) ve son gün
- ``feat_{m}``: ızgara günlerinde işlem gören bütün hisselerin göstergeleri
- ``fwd_{m}``: değerlendirme günlerinde giriş ve çıkış fiyatları
- ``pead_{m}``: bilanço açıklamalarının fiyat tepkisi (z)
- ``sig``: iki pazarın bütün sinyalleri (uzun biçim)
"""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path

import duckdb

from . import registry as R

log = logging.getLogger(__name__)

# Wilder ortalaması (α = 1/n) birikimli toplamla: e^(a·n) = (1 - α)^-n; RSI = Σg·w / Σ|r|·w
RSI_A = math.log(R.RSI_N / (R.RSI_N - 1))
RSI_MIN_ROWS = 100  # başlangıç değerinin etkisi (13/14)^100 ≈ %0,06
ROWS_PER_BUCKET = 1_200_000  # pencere hesabı hisse gruplarına bölünür (bellek sınırı)
CROSS_MIN = 20  # kesitsel eşik için evrende en az bu kadar puan
# Yönü: yüksek puan iyi (AL) mi? Kesitsel stratejiler
CROSS = {"momentum": True, "dusuk_oynaklik": False, "karlilik": True}


def connect(data_dir: Path, memory: str = "320MB", threads: int = 1) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute(f"SET threads TO {int(threads)}")
    con.execute(f"SET memory_limit = '{memory}'")
    # Sitenin kendi bağlantısından ayrı geçici dizin (iki süreç aynı dosyalara taşmasın)
    tmp = Path(os.environ.get("STRATEGY_TMP_DIR") or data_dir / ".duckdb_tmp_strateji")
    tmp.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{tmp.as_posix()}'")
    con.execute("SET preserve_insertion_order = false")
    con.execute("SET TimeZone = 'UTC'")
    for path in sorted(data_dir.glob("*.parquet")):
        name = path.stem
        if name.startswith("strat_") or not name.replace("_", "").isalnum():
            continue
        con.execute(
            f"CREATE OR REPLACE VIEW \"{name}\" AS SELECT * FROM read_parquet('{path.as_posix()}')"
        )
    _portfolio_prices(con, data_dir)
    return con


def _portfolio_prices(con: duckdb.DuckDBPyConnection, data_dir: Path) -> None:
    """Pipeline'ın kapsamadığı portföy hisselerinin yedek fiyatları (pf_prices, ADR-041) ABD
    fiyatlarına eklenir; sitenin ``db`` katmanıyla aynı kural: yalnızca pipeline'ın son gününe
    kadar ve yalnızca pipeline'da hiç olmayan semboller."""
    base, pf = data_dir / "us_prices.parquet", data_dir / "pf_prices.parquet"
    if not (base.exists() and pf.exists()):
        return
    b, p = base.as_posix(), pf.as_posix()
    try:
        con.execute(
            f"""
            CREATE OR REPLACE VIEW us_prices AS
            SELECT ticker, date, close, adj_close, value_traded FROM read_parquet('{b}')
            UNION ALL
            SELECT ticker, date, close, adj_close, value_traded FROM read_parquet('{p}')
            WHERE ticker NOT IN (SELECT DISTINCT ticker FROM read_parquet('{b}'))
              AND date <= (SELECT max(date) FROM read_parquet('{b}'))
            """
        )
    except duckdb.Error:
        log.exception("portföy yedek fiyatları eklenemedi")


def has(con: duckdb.DuckDBPyConnection, name: str) -> bool:
    row = con.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [name]
    ).fetchone()
    return bool(row and row[0])


def columns(con: duckdb.DuckDBPyConnection, name: str) -> dict[str, str]:
    if not has(con, name):
        return {}
    return {r[0]: r[1] for r in con.execute(f'DESCRIBE "{name}"').fetchall()}


def local_ts(con: duckdb.DuckDBPyConnection, table: str, col: str, tz: str, naive_tz: str) -> str:
    """Zaman damgasını borsanın yerel saatine (saat dilimsiz) çeviren SQL ifadesi.

    Saat dilimli sütun doğrudan çevrilir. Saat dilimsiz sütunun ``naive_tz`` saatinde yazıldığı
    varsayılır (KAP: İstanbul, SEC: UTC). Varsayım bir gün kaydırsa bile sinyal, tepki gününün
    ertesinde oluştuğu için haberden önceye düşmez (bkz. ``events``).
    """
    kind = columns(con, table).get(col, "")
    if "TIME ZONE" in kind:
        return f"timezone('{tz}', {col})"
    if naive_tz == tz:
        return f"CAST({col} AS TIMESTAMP)"
    return f"timezone('{tz}', timezone('{naive_tz}', CAST({col} AS TIMESTAMP)))"


class MarketRun:
    """Bir pazarın göstergeleri ve sinyalleri."""

    def __init__(
        self,
        con: duckdb.DuckDBPyConnection,
        market: R.Market,
        step: int,
        rf: list[tuple[date, float]] | None = None,
        strategies: Iterable[str] | None = None,
    ) -> None:
        self.con = con
        self.m = market
        self.k = market.key
        self.step = max(int(step), 1)
        self.rf = rf
        wanted = strategies if strategies is not None else R.BACKTESTED
        self.strategies = [s for s in wanted if R.enabled(s, self.k)]
        self.available: list[str] = []

    # ------------------------------------------------------------------ yardımcılar
    def q(self, sql: str) -> None:
        self.con.execute(sql.replace("{m}", self.k))

    def ready(self) -> bool:
        return has(self.con, self.m.table) and has(self.con, self.m.bench)

    # ------------------------------------------------------------------ takvim
    def calendar(self) -> None:
        self.q(
            f"""
            CREATE OR REPLACE TABLE cal_{{m}} AS
            SELECT CAST(date AS DATE) AS d, CAST(idx AS DOUBLE) AS b,
                   CAST(row_number() OVER (ORDER BY date) AS INTEGER) AS i
            FROM {self.m.bench}
            WHERE date >= DATE '{R.WARMUP}' AND idx > 0
            """
        )
        self.q(
            f"""
            CREATE OR REPLACE TABLE grid_{{m}} AS
            WITH s AS (SELECT min(i) AS i0 FROM cal_{{m}} WHERE d >= DATE '{R.START}'),
                 mx AS (SELECT max(i) AS im FROM cal_{{m}})
            SELECT c.d, c.i,
                   coalesce(c.i >= s.i0 AND (c.i - s.i0) % {self.step} = 0, false) AS is_eval,
                   c.i = mx.im AS is_latest,
                   CASE WHEN c.i >= s.i0 AND (c.i - s.i0) % {self.step} = 0
                        THEN (c.i - s.i0) // {self.step} END AS gi
            FROM cal_{{m}} c, s, mx
            WHERE (c.i >= s.i0 AND (c.i - s.i0) % {self.step} = 0) OR c.i = mx.im
            """
        )
        self.q(
            f"""
            CREATE OR REPLACE VIEW px_{{m}} AS
            SELECT {self.m.col} AS k, CAST(date AS DATE) AS d, CAST(adj_close AS DOUBLE) AS p,
                   CAST(close AS DOUBLE) AS c, CAST(coalesce({self.m.value}, 0) AS DOUBLE) AS tv
            FROM {self.m.table}
            WHERE adj_close > 0 AND date >= DATE '{R.WARMUP}'
              AND date <= (SELECT max(d) FROM cal_{{m}})
            """
        )

    # ------------------------------------------------------------------ olaylar
    def events(self) -> bool:
        """Bilanço açıklamaları: (hisse, açıklamadan önceki son kapanış, tepki günü, sinyal günü).

        Tepki günü (day0): açıklama işlem günü kapanışından önceyse o gün, değilse (kapanıştan
        sonra, tatil ya da saati bilinmiyor) sonraki ilk işlem günü. Sinyal günü tepki gününün
        ertesidir; işlem ondan bir gün sonra yapılır. Böylece saat dilimi yorumu bir gün kaysa da
        sinyal haberden önceye düşmez.
        """
        con, m = self.con, self.m
        if self.k == "bist":
            raw = self._kap_events()
            if raw is None:
                return False
        else:
            cols = columns(con, "sec_filings")
            if not {"ticker", "form", "items", "filing_date"} <= set(cols):
                return False
            ts = (
                local_ts(con, "sec_filings", "accepted_ts", m.tz, "UTC")
                if "accepted_ts" in cols
                else "NULL"
            )
            # Bilanço açıklaması: 8-K madde 2.02 (Results of Operations). Saati yoksa kapanıştan
            # sonra sayılır. SEC sembolü BRK-B, fiyat tablosu BRK.B yazabilir.
            raw = f"""
                SELECT k.k, coalesce({ts}, CAST(f.filing_date AS DATE) + INTERVAL 23 HOUR) AS ts
                FROM sec_filings f
                JOIN (SELECT DISTINCT k, replace(k, '-', '.') AS kn FROM px_abd) k
                  ON k.kn = replace(f.ticker, '-', '.')
                WHERE f.form IN ('8-K', '8-K/A') AND f.items LIKE '%2.02%'
            """
        self.q(
            f"""
            CREATE OR REPLACE TABLE ev_{{m}} AS
            WITH r AS (
              SELECT k, CAST(ts AS DATE) AS pub_d,
                     CAST(ts AS TIME) >= TIME '{m.close_hour:02d}:00:00' AS after
              FROM ({raw}) WHERE ts IS NOT NULL
            ),
            x AS (SELECT k, pub_d, pub_d + CASE WHEN after THEN 1 ELSE 0 END AS tgt FROM r)
            SELECT x.k, s.d AS start_d, s.i AS start_i, z.d AS day0_d, z.i AS day0_i,
                   n.d AS sig_d, n.i AS sig_i
            FROM x
            ASOF JOIN cal_{{m}} s ON x.pub_d > s.d
            ASOF JOIN cal_{{m}} z ON x.tgt <= z.d
            JOIN cal_{{m}} n ON n.i = z.i + 1
            QUALIFY row_number() OVER (PARTITION BY x.k, z.i ORDER BY x.pub_d) = 1
            """
        )
        return True

    def _kap_events(self) -> str | None:
        """BIST bilanço açıklamaları: hisse ve dönem başına ilk yayım zamanı.

        ``kap_report_dates`` (rapor takvimi, ADR-043) bütün şirketleri içerik indirilmeden verir;
        ``kap_fundamentals`` içeriği inmiş raporlardır ve takvim gelene kadar tek kaynaktır. Aynı
        dönemin sonraki bildirimleri (düzeltme, ayrı dosya) yeni bir açıklama sayılmaz: en erken
        zaman alınır, o da sonradan gelen bildirimle değişmez.
        """
        parts = []
        for table in ("kap_report_dates", "kap_fundamentals"):
            cols = columns(self.con, table)
            if not {"symbol", "publish_ts"} <= set(cols):
                continue
            ts = local_ts(self.con, table, "publish_ts", self.m.tz, self.m.tz)
            # Dönemi bilinmeyen kayıt kendi başına bir açıklamadır
            rep = (
                "coalesce(CAST(year AS VARCHAR) || '/' || CAST(period AS VARCHAR), "
                "CAST(publish_ts AS VARCHAR))"
                if {"year", "period"} <= set(cols)
                else "CAST(publish_ts AS VARCHAR)"
            )
            parts.append(
                f"SELECT symbol AS k, {rep} AS rep, {ts} AS ts FROM {table} "
                "WHERE publish_ts IS NOT NULL"
            )
        if not parts:
            return None
        return f"SELECT k, min(ts) AS ts FROM ({' UNION ALL '.join(parts)}) GROUP BY k, rep"

    # ------------------------------------------------------------------ göstergeler
    def features(self) -> None:
        con, m = self.con, self.m
        rows = con.execute(f"SELECT count(*) FROM px_{self.k}").fetchone()[0]
        buckets = max(1, math.ceil(rows / ROWS_PER_BUCKET))
        has_ev = has(con, f"ev_{self.k}")
        exits = [("in", R.LAG)] + [(str(h), R.LAG + h) for h in R.HORIZONS]
        self.q(
            """
            CREATE OR REPLACE TABLE feat_{m} (
              k VARCHAR, d DATE, i INTEGER, p DOUBLE, c DOUBLE, n BIGINT, sma200 DOUBLE,
              n200 BIGINT, p63 DOUBLE, d63 DATE, p21 DOUBLE, d21 DATE, p252 DOUBLE, d252 DATE,
              sd252 DOUBLE, n252 BIGINT, tvl DOUBLE, rsi DOUBLE)
            """
        )
        fwd_cols = ", ".join(f"d_{n} DATE, p_{n} DOUBLE, b_{n} DOUBLE" for n, _ in exits)
        self.q(f"CREATE OR REPLACE TABLE fwd_{{m}} (k VARCHAR, d DATE, {fwd_cols})")
        self.q(
            """
            CREATE OR REPLACE TABLE evx_{m} (
              k VARCHAR, start_d DATE, start_i INTEGER, day0_i INTEGER, sig_d DATE, sig_i INTEGER,
              p0 DOUBLE, pd0 DATE, sdab DOUBLE, nab BIGINT, p1 DOUBLE, pd1 DATE)
            """
        )
        for b in range(buckets):
            where = f"hash(p.k) % {buckets} = {b}" if buckets > 1 else "true"
            self.q(
                f"""
                CREATE OR REPLACE TABLE fb_{{m}} AS
                WITH x AS (
                  SELECT p.k, p.d, p.p, p.c, p.tv, c.i, c.b
                  FROM px_{{m}} p JOIN cal_{{m}} c ON c.d = p.d
                  WHERE {where}
                ),
                y AS (
                  SELECT *, row_number() OVER w AS n,
                         ln(p / lag(p) OVER w) AS lr0, ln(b / lag(b) OVER w) AS blr
                  FROM x WINDOW w AS (PARTITION BY k ORDER BY d)
                ),
                z AS (SELECT *, CASE WHEN abs(lr0) < 0.5 THEN lr0 END AS lr FROM y)
                SELECT k, d, i, p, c, n,
                  avg(p) OVER w200 AS sma200, count(p) OVER w200 AS n200,
                  lag(p, 63) OVER w AS p63, lag(d, 63) OVER w AS d63,
                  lag(p, 21) OVER w AS p21, lag(d, 21) OVER w AS d21,
                  lag(p, 252) OVER w AS p252, lag(d, 252) OVER w AS d252,
                  stddev_samp(lr) OVER w252 AS sd252, count(lr) OVER w252 AS n252,
                  stddev_samp(lr - blr) OVER w60 AS sdab, count(lr - blr) OVER w60 AS nab,
                  sum(tv) OVER (PARTITION BY k ORDER BY i
                    RANGE BETWEEN {m.liq_days - 1} PRECEDING AND CURRENT ROW) / {m.liq_days} AS tvl,
                  CASE WHEN n >= {RSI_MIN_ROWS} THEN
                    100 * sum(greatest(coalesce(lr, 0), 0) * exp({RSI_A} * n)) OVER wc
                    / nullif(sum(abs(coalesce(lr, 0)) * exp({RSI_A} * n)) OVER wc, 0) END AS rsi
                FROM z
                WINDOW w AS (PARTITION BY k ORDER BY d),
                  w200 AS (PARTITION BY k ORDER BY d ROWS BETWEEN 199 PRECEDING AND CURRENT ROW),
                  w252 AS (PARTITION BY k ORDER BY d ROWS BETWEEN 251 PRECEDING AND CURRENT ROW),
                  w60 AS (PARTITION BY k ORDER BY d
                    ROWS BETWEEN {R.PEAD_VOL_DAYS - 1} PRECEDING AND CURRENT ROW),
                  wc AS (PARTITION BY k ORDER BY d ROWS UNBOUNDED PRECEDING)
                """
            )
            self.q(
                """
                INSERT INTO feat_{m}
                SELECT f.k, f.d, f.i, f.p, f.c, f.n, f.sma200, f.n200, f.p63, f.d63, f.p21, f.d21,
                       f.p252, f.d252, f.sd252, f.n252, f.tvl, f.rsi
                FROM fb_{m} f JOIN grid_{m} g ON g.d = f.d
                """
            )
            # Giriş bir sonraki işlem günü kapanışı (o gün işlem yoksa sinyal uygulanamaz); çıkış
            # günü işlem yoksa ilk yeniden işlem günü (bir yıl içinde), hiç dönmezse son fiyat.
            sel, joins = [], []
            for name, off in exits:
                sel.append(f"c{name}.d AS d_{name}, c{name}.b AS b_{name}")
                joins.append(f"LEFT JOIN cal_{{m}} c{name} ON c{name}.i = f.i + {off}")
            exit_sel, exit_joins = [], []
            for name, _ in exits:
                if name == "in":
                    exit_sel.append("e.d_in, ein.p AS p_in, e.b_in")
                    exit_joins.append("LEFT JOIN fb_{m} ein ON ein.k = e.k AND ein.d = e.d_in")
                    continue
                exit_sel.append(
                    f"e.d_{name}, CASE WHEN e.d_{name} IS NULL THEN NULL "
                    f"WHEN a{name}.d IS NOT NULL AND a{name}.d <= e.d_{name} + 365 THEN a{name}.p "
                    f"ELSE z{name}.p END AS p_{name}, e.b_{name}"
                )
                exit_joins.append(
                    f"ASOF LEFT JOIN fb_{{m}} a{name} ON a{name}.k = e.k AND e.d_{name} <= a{name}.d "
                    f"ASOF LEFT JOIN fb_{{m}} z{name} ON z{name}.k = e.k AND e.d_{name} >= z{name}.d"
                )
            self.q(
                f"""
                INSERT INTO fwd_{{m}}
                WITH e AS (
                  SELECT f.k, f.d, {", ".join(sel)}
                  FROM fb_{{m}} f JOIN grid_{{m}} g ON g.d = f.d AND g.is_eval
                  {" ".join(joins)}
                )
                SELECT e.k, e.d, {", ".join(exit_sel)}
                FROM e {" ".join(exit_joins)}
                """
            )
            if has_ev:
                ev_where = f"hash(e.k) % {buckets} = {b}" if buckets > 1 else "true"
                self.q(
                    f"""
                    INSERT INTO evx_{{m}}
                    SELECT e.k, e.start_d, e.start_i, e.day0_i, e.sig_d, e.sig_i,
                           a.p, a.d, a.sdab, a.nab, s.p, s.d
                    FROM ev_{{m}} e
                    ASOF JOIN fb_{{m}} a ON a.k = e.k AND e.start_d >= a.d
                    ASOF JOIN fb_{{m}} s ON s.k = e.k AND e.sig_d >= s.d
                    WHERE {ev_where}
                    """
                )
            self.q("DROP TABLE fb_{m}")
        log.info("%s: göstergeler %d satırdan, %d grupta", self.k, rows, buckets)

    def pead(self) -> None:
        """Bilanço tepkisi: açıklamadan önceki son kapanıştan sinyal gününe hisse − ölçüt log
        getirisi, açıklamadan önceki 60 günlük günlük fazla getiri oynaklığı × √gün ile bölünür."""
        self.q(
            f"""
            CREATE OR REPLACE TABLE pead_{{m}} AS
            SELECT x.k, x.day0_i, x.sig_i, x.sig_d,
                   (ln(x.p1 / x.p0) - ln(c1.b / c0.b)) / (x.sdab * sqrt(x.sig_i - x.start_i)) AS z
            FROM evx_{{m}} x
            JOIN cal_{{m}} c0 ON c0.i = x.start_i
            JOIN cal_{{m}} c1 ON c1.i = x.sig_i
            WHERE x.nab >= {R.PEAD_VOL_DAYS * 2 // 3} AND x.sdab > 0 AND x.p0 > 0 AND x.p1 > 0
              AND x.pd0 >= x.start_d - 10 AND x.pd1 > x.start_d
            """
        )

    # ------------------------------------------------------------------ sinyaller
    def risk_free(self) -> None:
        """TL risksiz getiri (yalnızca BIST): t günündeki değer, t'den 35 gün önceki eğri
        değeridir; aylık TLREF ay içinde aradeğerlendiği için ayın sonunu görmemek içindir."""
        self.q("CREATE OR REPLACE TABLE rf_{m} (d DATE, v DOUBLE)")
        if not self.rf:
            return
        from ..whatif import Curve

        curve = Curve(self.rf, interpolate=True)
        days = [r[0] for r in self.con.execute(f"SELECT d FROM cal_{self.k}").fetchall()]
        rows = []
        for d in days:
            v = curve.at(d - timedelta(days=35))
            if v:
                rows.append((d, v))
        if rows:
            self.con.executemany(f"INSERT INTO rf_{self.k} VALUES (?, ?)", rows)

    def fundamentals_table(self) -> bool:
        if self.k == "abd":
            return self.us_fundamentals_table()
        cols = columns(self.con, "kap_fundamentals")
        need = {"symbol", "publish_ts", "gross_profit_ann", "total_assets"}
        if self.k != "bist" or not need <= set(cols):
            return False
        ts = local_ts(self.con, "kap_fundamentals", "publish_ts", self.m.tz, self.m.tz)
        bank = "AND coalesce(layout, '') <> 'bank'" if "layout" in cols else ""
        self.q(
            f"""
            CREATE OR REPLACE TABLE gpa_{{m}} AS
            SELECT symbol AS k, {ts} AS pub, gross_profit_ann / total_assets AS gpa
            FROM kap_fundamentals
            WHERE publish_ts IS NOT NULL AND total_assets > 0 AND gross_profit_ann IS NOT NULL
              {bank}
            ORDER BY 1, 2
            """
        )
        return True

    def us_fundamentals_table(self) -> bool:
        """ABD brüt kâr / varlıklar, SEC başvurusunun `filed` gününe göre (point-in-time).

        ``sec_pit`` her değeri verildiği başvurunun günüyle tutar (sonradan düzeltilen değer ayrı
        satır). Her başvuru günü F için: o başvurudaki en yeni mali yılın (340-390 günlük dönem)
        brüt kârı (yoksa satış − satışların maliyeti) ve aynı yıl sonundaki toplam varlıklar
        (F'ye kadar verilmiş en son değer). Daha yeni bir yılı zaten bilinen şirketin eski yıl
        düzeltmesi (ör. geç gelen 10-K/A) sinyali geriye çekmez. `filed` yalnızca gündür, saati
        yok: değer F günü 23:00'te (New York) yayımlanmış sayılır, ilk kullanım ertesi gün.
        Bankalar ve satış maliyeti raporlamayan şirketler brüt kâr olmadığı için dışarıda kalır
        (BIST'teki banka hariç tutmasıyla aynı sonuç).
        """
        con = self.con
        need = {"ticker", "concept", "end", "value", "filed"}
        if not need <= set(columns(con, "sec_pit")):
            return False
        rev = (
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueNet",
            "Revenue",
            "RevenueFromContractsWithCustomers",
        )
        rev_pick = ", ".join(f"max(v) FILTER (WHERE concept = '{c}')" for c in rev)
        self.q(
            f"""
            CREATE OR REPLACE TABLE gpa_{{m}} AS
            WITH keys AS (SELECT DISTINCT k FROM px_{{m}}),
            f AS (
              SELECT replace(ticker, '-', '.') AS sk, concept, CAST("end" AS DATE) AS e,
                     CAST(filed AS DATE) AS filed, max(value) AS v
              FROM sec_pit GROUP BY ALL
            ),
            fl AS (
              SELECT sk, e, filed,
                     coalesce(max(v) FILTER (WHERE concept = 'GrossProfit'),
                              coalesce({rev_pick})
                              - max(v) FILTER (WHERE concept = 'CostOfRevenue')) AS gp
              FROM f WHERE concept <> 'Assets' GROUP BY 1, 2, 3
            ),
            a AS (SELECT sk, e, filed, v FROM f WHERE concept = 'Assets' AND v > 0),
            j AS (
              SELECT fl.sk, fl.e, fl.filed, fl.gp, a.v AS assets
              FROM fl ASOF JOIN a ON a.sk = fl.sk AND a.e = fl.e AND fl.filed >= a.filed
              WHERE fl.gp IS NOT NULL
            ),
            latest AS (
              SELECT * FROM j
              QUALIFY row_number() OVER (PARTITION BY sk, filed ORDER BY e DESC) = 1
            ),
            mono AS (
              SELECT *, max(e) OVER (PARTITION BY sk ORDER BY filed
                ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prev_e
              FROM latest
            )
            SELECT k.k, CAST(m.filed AS TIMESTAMP) + INTERVAL 23 HOUR AS pub,
                   m.gp / m.assets AS gpa
            FROM mono m JOIN keys k ON replace(k.k, '-', '.') = m.sk
            WHERE m.prev_e IS NULL OR m.e >= m.prev_e
            ORDER BY 1, 2
            """
        )
        return True

    def signals(self) -> None:
        con, m = self.con, self.m
        minp = m.min_price
        self.q(
            f"""
            CREATE OR REPLACE TABLE base_{{m}} AS
            SELECT f.*, g.is_eval, g.is_latest, g.gi,
                   coalesce(f.c >= {minp} AND f.tvl > 0 AND row_number() OVER (
                     PARTITION BY f.d, f.c >= {minp} AND f.tvl > 0
                     ORDER BY f.tvl DESC, f.k) <= {m.top}, false) AS in_uni
            FROM feat_{{m}} f JOIN grid_{{m}} g ON g.d = f.d
            """
        )
        parts: list[str] = []
        want = set(self.strategies)
        if "trend" in want:
            parts.append(
                """
                SELECT 'trend', k, d, p / sma200 - 1, p / p63 - 1, NULL,
                       CASE WHEN p > sma200 AND p > p63 THEN 'AL'
                            WHEN p < sma200 AND p < p63 THEN 'SAT' ELSE 'BEKLE' END
                FROM base_{m} WHERE n200 >= 200 AND p63 > 0 AND d63 >= d - 120
                """
            )
        if "tsmom" in want:
            self.risk_free()
            rf = (
                "coalesce(r1.v / r0.v - 1, 0)"
                if con.execute(f"SELECT count(*) FROM rf_{self.k}").fetchone()[0]
                else "0.0"
            )
            parts.append(
                f"""
                SELECT 'tsmom', b.k, b.d, b.p / b.p252 - 1 - {rf}, {rf}, b.d252,
                       CASE WHEN b.p / b.p252 - 1 > {rf} THEN 'AL'
                            WHEN b.p / b.p252 - 1 < {rf} THEN 'SAT' ELSE 'BEKLE' END
                FROM base_{{m}} b
                LEFT JOIN rf_{{m}} r1 ON r1.d = b.d
                LEFT JOIN rf_{{m}} r0 ON r0.d = b.d252
                WHERE b.p252 > 0 AND b.d252 >= b.d - 400
                """
            )
        if "momentum" in want:
            parts.append(
                """
                SELECT 'momentum', k, d, (p21 / p252 - 1) / (sd252 * sqrt(252)), p21 / p252 - 1,
                       NULL, NULL
                FROM base_{m}
                WHERE p21 > 0 AND p252 > 0 AND d252 >= d - 400 AND d21 >= d - 45
                  AND n252 >= 200 AND sd252 > 0
                """
            )
        if "dusuk_oynaklik" in want:
            parts.append(
                """
                SELECT 'dusuk_oynaklik', k, d, sd252 * sqrt(252), NULL, NULL, NULL
                FROM base_{m} WHERE n252 >= 200 AND sd252 > 0
                """
            )
        if "karlilik" in want and self.fundamentals_table():
            # Rapor t günü kapanışından önce yayımlanmış ve 460 günden yeni olmalı
            parts.append(
                f"""
                SELECT 'karlilik', b.k, b.d, g.gpa, NULL, CAST(g.pub AS DATE), NULL
                FROM base_{{m}} b
                ASOF JOIN gpa_{{m}} g
                  ON g.k = b.k AND b.d + INTERVAL {m.close_hour} HOUR > g.pub
                WHERE CAST(g.pub AS DATE) >= b.d - {R.STALE_REPORT_DAYS}
                """
            )
        if "bilanco_kaymasi" in want and has(con, f"ev_{self.k}"):
            self.pead()
            parts.append(
                f"""
                SELECT 'bilanco_kaymasi', b.k, b.d, e.z, NULL, e.sig_d,
                       CASE WHEN e.z >= {R.PEAD_Z} THEN 'AL' WHEN e.z <= -{R.PEAD_Z} THEN 'SAT'
                            ELSE 'BEKLE' END
                FROM base_{{m}} b
                ASOF JOIN pead_{{m}} e ON e.k = b.k AND b.i >= e.sig_i
                WHERE b.i <= e.sig_i + {R.PEAD_ACTIVE_DAYS - 1}
                """
            )
        if "rsi" in want:
            parts.append(
                f"""
                SELECT 'rsi', k, d, rsi, NULL, NULL,
                       CASE WHEN rsi < {R.RSI_LOW} THEN 'AL' WHEN rsi > {R.RSI_HIGH} THEN 'SAT'
                            ELSE 'BEKLE' END
                FROM base_{{m}} WHERE rsi IS NOT NULL
                """
            )
        self.q(
            """
            CREATE OR REPLACE TABLE sc_{m} (
              s VARCHAR, k VARCHAR, d DATE, score DOUBLE, x2 DOUBLE, xd DATE, sig0 VARCHAR)
            """
        )
        for part in parts:
            self.q(f"INSERT INTO sc_{{m}} {part}")
        self.available = [
            r[0] for r in con.execute(f"SELECT DISTINCT s FROM sc_{self.k}").fetchall()
        ]
        cross = ", ".join(f"'{s}'" for s in CROSS)
        hi = ", ".join(f"'{s}'" for s, up in CROSS.items() if up)
        self.q(
            f"""
            CREATE OR REPLACE TABLE q_{{m}} AS
            SELECT s.s, s.d, quantile_cont(s.score, {R.QUINTILE}) AS lo,
                   quantile_cont(s.score, {1 - R.QUINTILE}) AS hi, count(*) AS nq
            FROM sc_{{m}} s JOIN base_{{m}} b ON b.k = s.k AND b.d = s.d
            WHERE b.in_uni AND s.s IN ({cross}) AND s.score IS NOT NULL
            GROUP BY 1, 2
            """
        )
        self.q(
            f"""
            INSERT INTO sig
            SELECT s.s, '{self.k}' AS market, s.d, s.k, s.score, s.x2, s.xd,
                   CASE
                     WHEN s.s NOT IN ({cross}) THEN s.sig0
                     WHEN q.nq IS NULL OR q.nq < {CROSS_MIN} THEN NULL
                     WHEN s.s IN ({hi}) AND s.score >= q.hi THEN 'AL'
                     WHEN s.s IN ({hi}) AND s.score <= q.lo THEN 'SAT'
                     WHEN s.s NOT IN ({hi}) AND s.score <= q.lo THEN 'AL'
                     WHEN s.s NOT IN ({hi}) AND s.score >= q.hi THEN 'SAT'
                     ELSE 'BEKLE' END AS signal,
                   b.in_uni, b.is_eval, b.is_latest, b.gi, b.i
            FROM sc_{{m}} s
            JOIN base_{{m}} b ON b.k = s.k AND b.d = s.d
            LEFT JOIN q_{{m}} q ON q.s = s.s AND q.d = s.d
            WHERE s.score IS NOT NULL AND NOT isnan(s.score) AND NOT isinf(s.score)
            """
        )
        self.q("DELETE FROM sig WHERE market = '{m}' AND signal IS NULL")

    def run(self) -> bool:
        if not self.ready():
            log.info("%s: fiyat ya da ölçüt tablosu yok", self.k)
            return False
        self.calendar()
        if not self.con.execute(f"SELECT count(*) FROM grid_{self.k}").fetchone()[0]:
            return False
        if "bilanco_kaymasi" in self.strategies:
            self.events()
        self.features()
        self.signals()
        return True


SIG_DDL = """
CREATE OR REPLACE TABLE sig (
  s VARCHAR, market VARCHAR, d DATE, k VARCHAR, score DOUBLE, x2 DOUBLE, xd DATE,
  signal VARCHAR, in_uni BOOLEAN, is_eval BOOLEAN, is_latest BOOLEAN, gi INTEGER, i INTEGER)
"""


def run_all(
    con: duckdb.DuckDBPyConnection,
    step: int,
    rf: list[tuple[date, float]] | None,
    markets: Iterable[str] = ("bist", "abd"),
) -> list[MarketRun]:
    con.execute(SIG_DDL)
    done = []
    for key in markets:
        run = MarketRun(con, R.MARKETS[key], step, rf if key == "bist" else None)
        if run.run():
            done.append(run)
    return done
