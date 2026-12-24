"""finans-radar dönüşüm mantığı.

Pipeline dekoratörlerinden bağımsızdır: her fonksiyon bir `read(tablo_adı)` çağrısı alır ve
DataFrame döndürür. Böylece aynı kod Lakeflow pipeline'ında ve yerel PySpark testlerinde çalışır.
Tablo adları katalog olmadan verilir: "bronze.bist_equity_daily", "silver.fx_daily" gibi.

Kural: tüm TL analizleri üç bazda (nominal TL, TÜFE ile reel TL, USD).
Bu bir tarama ve analiz aracıdır, yatırım tavsiyesi değildir.
"""

from __future__ import annotations

from collections.abc import Callable

from pyspark.sql import Column, DataFrame, Window
from pyspark.sql import functions as F

Reader = Callable[[str], DataFrame]

HORIZONS = (1, 3, 6, 12, 36, 60, 120, 240)
TRADING_DAYS = {"1m": 21, "3m": 63, "6m": 126, "12m": 252}


# ---------------------------------------------------------------- yardımcılar
def latest(df: DataFrame, keys: list[str], order: str = "_ingested_at") -> DataFrame:
    """Aynı doğal anahtara sahip satırlardan en son alınanı tutar."""
    w = Window.partitionBy(*keys).orderBy(F.col(order).desc())
    return df.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")


def to_date_safe(col: str | Column, fmt: str) -> Column:
    """ANSI modunda geçersiz/boş metin hata vermesin: try_to_date."""
    c = F.col(col) if isinstance(col, str) else col
    return F.call_function("try_to_date", c, F.lit(fmt))


def file_date(col: Column, path_col: str | None = None) -> Column:
    """Günlük dosyanın günü: bronze anahtarı (``date=YYYY-MM-DD``), yoksa dosya yolu, o da yoksa
    kolondaki tarih. Dosya o günün bültenidir; bazı bültenlerin tarih sütunu boş ya da gün/ay
    karışık okunmuş ('8.06.2020' -> 6 Ağustos) olduğu için sütun en son başvurulan kaynaktır.
    """
    pattern = r"date=(\d{4}-\d{2}-\d{2})"
    from_key = to_date_safe(F.regexp_extract(F.col("_partition_key"), pattern, 1), "yyyy-MM-dd")
    parts = [from_key]
    if path_col:
        parts.append(to_date_safe(F.regexp_extract(F.col(path_col), pattern, 1), "yyyy-MM-dd"))
    return F.coalesce(*parts, col)


def div(a: str | Column, b: str | Column) -> Column:
    """Sıfıra bölmede hata yerine null (ANSI modu)."""
    return F.try_divide(
        F.col(a) if isinstance(a, str) else a, F.col(b) if isinstance(b, str) else b
    )


def drop_meta(df: DataFrame) -> DataFrame:
    return df.drop(*[c for c in df.columns if c.startswith("_")])


def norm_label(col: str | Column) -> Column:
    """Etiket karşılaştırması: boşlukları sadeleştir, şapkaları kaldır, büyük harf."""
    c = F.col(col) if isinstance(col, str) else col
    c = F.regexp_replace(F.trim(c), r"\s+", " ")
    return F.upper(F.translate(c, "âÂîÎûÛ", "aAiIuU"))


def month_end_values(df: DataFrame, date_col: str, value_col: str, keys: list[str]) -> DataFrame:
    """Her ay için son gözlem (ay başı tarihiyle)."""
    return (
        df.where(F.col(value_col).isNotNull())
        .withColumn("month", F.trunc(date_col, "month"))
        .groupBy(*keys, "month")
        .agg(F.max_by(value_col, date_col).alias("value"))
    )


def recent_only(df: DataFrame, date_col: str, days: int = 10) -> DataFrame:
    """Son tarihe en fazla `days` gün uzak satırlar (işlem görmeyen/delist hisseleri eler).

    Pipeline fonksiyonlarında action (first/collect) kullanılmaz; bu yüzden pencere ile.
    """
    w = Window.partitionBy(F.lit(1))
    return (
        df.withColumn("_maxd", F.max(date_col).over(w))
        .where(F.col(date_col) >= F.date_sub("_maxd", days))
        .drop("_maxd")
    )


MISSING_SCORE = 0.4  # verisi olmayan metrik: nötrün biraz altı (eksik veri ödüllendirilmesin)


def rank_columns(df: DataFrame, key: str, cols: list[str], partition: list[str]) -> DataFrame:
    """Birçok sütunun 0-1 yüzdelik sırasını (`_pr_<sütun>`) tek pencereyle hesaplar.

    Sütun başına ayrı pencere (pct_rank) onlarca Window düğümlü bir plan üretiyor, serverless
    pipeline sürücüsü planlama sırasında belleksiz kalıyordu. Uzun biçime çevirip tek pencere
    ile sıralamak aynı sonucu verir: boş değerler sıralanmaz (null), tek değer 0,5 alır.
    """
    items = F.array(
        *[F.struct(F.lit(c).alias("_m"), F.col(c).cast("double").alias("_v")) for c in cols]
    )
    long = (
        df.select(key, *partition, F.explode(items).alias("_x"))
        .select(key, *partition, "_x._m", "_x._v")
        .where(F.col("_v").isNotNull())
    )
    part = Window.partitionBy(*partition, "_m")
    long = long.withColumn("_n", F.count(F.lit(1)).over(part)).withColumn(
        "_pr",
        F.when(F.col("_n") == 1, F.lit(0.5)).otherwise(F.percent_rank().over(part.orderBy("_v"))),
    )
    wide = long.groupBy(key).pivot("_m", cols).agg(F.first("_pr"))
    wide = wide.select(key, *[F.col(c).alias(f"_pr_{c}") for c in cols])
    return df.join(wide, key, "left")


def pct_rank(col: str, partition: list[str] | None = None) -> Column:
    """Boş olmayan değerler arasında 0-1 yüzdelik; tek değer varsa 0.5; boşsa null."""
    flag = F.col(col).isNull()
    part = Window.partitionBy(*(partition or []), flag)
    w = part.orderBy(F.col(col))
    n = F.count(F.lit(1)).over(part)
    return F.when(~flag, F.when(n == 1, F.lit(0.5)).otherwise(F.percent_rank().over(w)))


# ---------------------------------------------------------------- BIST
# Bültenin 'özsermaye hali' kodlarından hisse fiyatını düşürenler: 01 bedelli, 03 bedelsiz,
# 06 nakit temettü; aynı gün ikisi birden olabilir ("01-03"). 04 (sermaye azaltımı) düşürmez.
PRICE_ACTIONS = r"(^|\D)0?[136](\D|$)"


def bist_equity_daily(read: Reader) -> DataFrame:
    """Günlük hisse fiyatları + kurumsal işlem düzeltmeli kapanış.

    Aralık 2015 - Ağustos 2016 bültenlerinde 'önceki kapanış' kurumsal işlem (temettü, bedelsiz,
    bölünme) gününde düzeltilmiş baz fiyattır: oran = önceki_kapanış(t) / kapanış(t-1). Sonraki
    bültenler düzeltme yapmaz, günü yalnızca 'özsermaye hali' koduyla işaretler; oran o günün
    açılışından tahmin edilir (ADR-045). Aralık 2015 öncesinde işaret de yok: yalnızca büyük
    sıçramalar düzeltilir, temettüler dahil değildir. Oranların sonraki günlere doğru çarpımı
    geçmiş fiyatları düzeltir.
    """
    df = read("bronze.bist_equity_daily").where(F.col("instrument_group") == "EQT")
    # Bültenin günü dosya anahtarındaki gündür (date=YYYY-MM-DD); sütun boş ya da yanlış olabilir
    if "_partition_key" in df.columns:
        path = "_file_path" if "_file_path" in df.columns else None
        df = df.withColumn("trade_date", file_date(F.col("trade_date"), path))
    df = drop_meta(latest(df, ["trade_date", "code"])).where(
        (F.col("close") > 0) & F.col("trade_date").isNotNull()
    )
    # Aynı gün aynı sembolün birden çok satırı olabiliyor (farklı işlem yöntemi/kod, ör. toptan
    # işlem). Asıl satır en yüksek işlem hacimli olandır; diğerleri düzeltme oranını bozuyordu.
    main = Window.partitionBy("symbol", "trade_date").orderBy(
        F.col("traded_value").desc_nulls_last(), F.col("num_trades").desc_nulls_last()
    )
    df = df.withColumn("_rn", F.row_number().over(main)).where(F.col("_rn") == 1).drop("_rn")
    code = F.trim("corporate_action") if "corporate_action" in df.columns else F.lit(None)
    df = df.withColumn("corporate_action", F.when(code != "", code).cast("string"))
    w = Window.partitionBy("symbol").orderBy("trade_date")
    df = (
        df.withColumn("_prev", F.lag("close").over(w))
        .withColumn("_gap", F.datediff(F.col("trade_date"), F.lag("trade_date").over(w)))
        .withColumn(
            "_open", F.when((F.col("open") > 0) & (F.col("_gap") <= 10), div("open", "_prev"))
        )
    )
    prev = F.col("_prev")
    ratio = F.when((prev > 0) & (F.col("prev_close") > 0), F.col("prev_close") / prev)
    # Kurumsal işlemler baz fiyatı düşürür (oran < 1); oran > 1 yalnızca ters bölünmede (> 1,5)
    # anlamlı, aradaki değerler askı/referans fiyat gürültüsü sayılır.
    ratio = (
        F.when(ratio.isNull(), F.lit(1.0))
        .when(F.abs(ratio - 1) < 0.0005, F.lit(1.0))
        .when((ratio > 1) & (ratio < 1.5), F.lit(1.0))
        .otherwise(ratio)
    )
    # Birçok bültende (1998-2026) bedelsiz/bölünme gününde 'önceki kapanış' düzeltilmeden
    # yayımlanmış (ör. 2024'te 116 hisse-gün). Günlük fiyat limitleri (±%10, eskiden ±%20)
    # içinde %25'ten büyük düşüş ya da %45'ten büyük yükseliş olamaz: kısa bir aradan sonra böyle
    # bir sıçrama kurumsal işlemdir. Oran, o günün açılışının önceki kapanışa oranıdır (açılış
    # teorik baz fiyata çok yakın gerçekleşir; ör. %185 bedelsizde 47,90 -> açılış 16,80).
    jump = div(F.col("close"), prev)
    missed = (ratio == 1.0) & (F.col("_gap") <= 10) & ((jump < 0.75) | (jump > 1.45))
    from_open = F.when(F.col("open") > 0, div(F.col("open"), prev)).otherwise(jump)
    # İşaretli gün: temettü ve küçük bedelsiz %25 eşiğinin altında kalır. Açılıştaki düşüşten
    # piyasanın o günkü açılışı (işaretsiz payların ortancası) ayıklanır; oran 1'i aşamaz.
    flagged = F.coalesce(F.col("corporate_action").rlike(PRICE_ACTIONS), F.lit(False))
    market = F.percentile_approx(F.when(F.col("corporate_action").isNull(), F.col("_open")), 0.5)
    df = df.withColumn("_market", market.over(Window.partitionBy("trade_date")))
    from_flag = F.least(F.lit(1.0), div("_open", F.coalesce("_market", F.lit(1.0))))
    ratio = (
        F.when((ratio == 1.0) & flagged & F.col("_open").isNotNull(), from_flag)
        .when(missed, from_open)
        .otherwise(ratio)
    )
    after = w.rowsBetween(1, Window.unboundedFollowing)
    return (
        df.withColumn("adj_ratio", ratio)
        .withColumn(
            "adj_factor", F.coalesce(F.exp(F.sum(F.log("adj_ratio")).over(after)), F.lit(1.0))
        )
        .withColumn("adj_close", F.col("close") * F.col("adj_factor"))
        .withColumn("corporate_action_day", (F.col("adj_ratio") != 1.0) | flagged)
        .select(
            "trade_date",
            "symbol",
            "name",
            "market",
            "market_group",
            "open",
            "high",
            "low",
            "close",
            "prev_close",
            "vwap",
            "traded_value",
            "traded_volume",
            "num_trades",
            "in_bist100",
            "in_bist30",
            "in_participation_all",
            "corporate_action",
            "adj_ratio",
            "adj_factor",
            "adj_close",
            "corporate_action_day",
        )
    )


def bist100_ew_index(equity: DataFrame) -> DataFrame:
    """BIST 100 üyelerinin eşit ağırlıklı günlük getirisinden zincirlenmiş endeks (vekil)."""
    w = Window.partitionBy("symbol").orderBy("trade_date")
    rets = equity.withColumn("ret", div("adj_close", F.lag("adj_close").over(w)) - 1)
    rets = rets.withColumn("ret", F.greatest(F.lit(-0.5), F.least(F.lit(0.5), F.col("ret"))))
    daily = (
        rets.where((F.col("in_bist100") == 1) & F.col("ret").isNotNull())
        .groupBy("trade_date")
        .agg(F.avg("ret").alias("ret"), F.count("*").alias("members"))
    )
    cum = Window.orderBy("trade_date").rowsBetween(Window.unboundedPreceding, 0)
    return daily.withColumn("index_value", 100 * F.exp(F.sum(F.log1p("ret")).over(cum)))


def bist_indices_daily(read: Reader) -> DataFrame:
    df = drop_meta(latest(read("bronze.bist_indices_daily"), ["index_code", "date"]))
    return df.where(F.col("close").isNotNull())


def bist_index_members(read: Reader) -> DataFrame:
    return drop_meta(latest(read("bronze.bist_index_members"), ["date", "index_code", "symbol"]))


def gold_prices_daily(read: Reader) -> DataFrame:
    df = drop_meta(latest(read("bronze.bist_gold_daily"), ["date", "metal", "stat", "unit"]))
    df = df.where((F.col("metal") == "ALTIN") & F.col("stat").startswith("Kapanış"))
    val = F.coalesce("value_all", "value_standard")
    out = df.groupBy("date").agg(
        F.max(F.when(F.col("unit") == "TRY/KG", val)).alias("try_per_kg"),
        F.max(F.when(F.col("unit") == "USD/ONS", val)).alias("usd_per_oz"),
    )
    return out.withColumn("try_per_gram", F.col("try_per_kg") / 1000).where("try_per_kg > 0")


def tlref_index(read: Reader) -> DataFrame:
    return drop_meta(latest(read("bronze.bist_tlref_index"), ["date", "index_code"]))


# ---------------------------------------------------------------- TCMB / makro
def fx_daily(read: Reader) -> DataFrame:
    df = drop_meta(latest(read("bronze.tcmb_fx_daily"), ["date", "currency"]))
    mid = div((F.col("forex_buying") + F.col("forex_selling")) / 2, "unit")
    return df.withColumn("mid", mid).where(F.col("mid") > 0)


OECD_TR_CPI = "TURCPIALLMINMEI"


def cpi_monthly(read: Reader, fred: DataFrame | None = None) -> DataFrame:
    """Aylık % değişimlerden zincirlenmiş endeks (ilk ay = 100). Baz yılı değişse de tutarlı.

    TCMB tablosu 2005'ten başlar; daha önceki TÜFE aylık değişimleri OECD serisinden
    (FRED TURCPIALLMINMEI) alınıp zincirin başına eklenir (source = 'oecd').
    """
    df = drop_meta(latest(read("bronze.tcmb_inflation_monthly"), ["date", "index_type"]))
    df = df.where(F.col("mom_pct").isNotNull()).withColumn("source", F.lit("tcmb"))
    if fred is not None:
        first = df.where(F.col("index_type") == "tufe").agg(F.min("date").alias("first"))
        o = fred.where(F.col("series_id") == OECD_TR_CPI).select("date", "value")
        ow = Window.orderBy("date")
        o = (
            o.withColumn("mom_pct", (div("value", F.lag("value").over(ow)) - 1) * 100)
            .crossJoin(first)
            .where((F.col("date") < F.col("first")) & F.col("mom_pct").isNotNull())
            .select(
                "date", F.lit("tufe").alias("index_type"), "mom_pct", F.lit("oecd").alias("source")
            )
        )
        for c in df.columns:
            if c not in o.columns:
                o = o.withColumn(c, F.lit(None).cast(df.schema[c].dataType))
        df = df.unionByName(o.select(*df.columns))
    w = Window.partitionBy("index_type").orderBy("date").rowsBetween(Window.unboundedPreceding, 0)
    return df.withColumn("index_level", 100 * F.exp(F.sum(F.log1p(F.col("mom_pct") / 100)).over(w)))


def policy_rates(read: Reader) -> DataFrame:
    return drop_meta(latest(read("bronze.tcmb_policy_rates"), ["date", "rate_type"]))


def fred_series(read: Reader) -> DataFrame:
    return drop_meta(latest(read("bronze.fred_series"), ["series_id", "date"]))


def evds_series(read: Reader) -> DataFrame:
    df = drop_meta(
        latest(read("bronze.evds_datagroups"), ["datagroup_code", "series_key", "period"])
    )
    p = F.col("period")
    quarter = F.regexp_extract(p, r"^(\d{4})-Q(\d)$", 2)
    parsed = F.coalesce(
        to_date_safe(p, "dd-MM-yyyy"),
        to_date_safe(p, "yyyy-MM"),
        to_date_safe(p, "yyyy-M"),  # EVDS aylık: '2010-1'
        F.when(
            quarter != "",
            F.make_date(
                F.regexp_extract(p, r"^(\d{4})", 1).try_cast("int"),
                quarter.try_cast("int") * 3 - 2,
                F.lit(1),
            ),
        ),
        to_date_safe(p, "yyyy"),
    )
    return df.withColumn("date", parsed).where(F.col("date").isNotNull())


# ---------------------------------------------------------------- KAP finansalları
# (etiket, kalem kodu, tablo türü) — TFRS taksonomisi Türkçe etiketleri
KAP_ITEMS: list[tuple[str, str, str]] = [
    ("Toplam Varlıklar", "total_assets", "BS"),
    ("Dönen Varlıklar", "current_assets", "BS"),
    ("Kısa Vadeli Yükümlülükler", "current_liabilities", "BS"),
    ("Nakit ve Nakit Benzerleri", "cash", "BS"),
    ("Stoklar", "inventories", "BS"),
    ("Kısa Vadeli Borçlanmalar", "st_debt", "BS"),
    ("Uzun Vadeli Borçlanmaların Kısa Vadeli Kısımları", "lt_debt_current", "BS"),
    ("Uzun Vadeli Borçlanmalar", "lt_debt", "BS"),
    ("Ödenmiş Sermaye", "paid_in_capital", "BS"),
    ("Ana Ortaklığa Ait Özkaynaklar", "equity_parent", "BS"),
    ("Toplam Özkaynaklar", "equity_total", "BS"),
    ("Hasılat", "revenue", "IS"),
    ("Satışların Maliyeti", "cogs", "IS"),
    ("Brüt Kar (Zarar)", "gross_profit", "IS"),
    ("Esas Faaliyet Karı (Zararı)", "operating_profit", "IS"),
    ("Vergi Öncesi Sürdürülen Faaliyetler Karı (Zararı)", "pretax_income", "IS"),
    ("Dönem Karı (Zararı)", "net_income", "IS"),
    ("Ana Ortaklık Payları", "net_income_parent", "IS"),
    ("Net Parasal Pozisyon Kazançları (Kayıpları)", "monetary_gain", "IS"),
    ("İşletme Faaliyetlerinden Nakit Akışları", "cfo", "CF"),
    ("Amortisman ve İtfa Gideri ile İlgili Düzeltmeler", "d_and_a", "CF"),
    (
        "Maddi ve Maddi Olmayan Duran Varlıkların Alımından Kaynaklanan Nakit Çıkışları",
        "capex",
        "CF",
    ),
    ("Ödenen Temettüler", "dividends_paid", "CF"),
    (
        "Pay ve Diğer Özkaynağa Dayalı Araçların İhracından Kaynaklanan Nakit Girişleri",
        "share_issue",
        "CF",
    ),
]

# Bankalar (BDDK düzeni; rol adı 'banks_role_…', katılım bankalarında 'par-banks_role_…').
# Aynı kaleme birden çok etiket eşlenebilir; listede önce gelen etiket önceliklidir (2018
# öncesi düzende 'Krediler' adlı küçük bir alt kalem 'KREDİLER VE ALACAKLAR'dan önce gelir).
# Hasılat yerine faaliyet brüt kârı (net faiz + net ücret/komisyon + diğer faaliyet gelirleri),
# esas faaliyet kârı yerine net faaliyet kârı kullanılır. Nakit akışı (işletme) bankada
# mevduat hareketini içerdiği için eşlenmez.
BANK_ITEMS: list[tuple[str, str, str]] = [
    ("VARLIKLAR TOPLAMI", "total_assets", "BS"),
    ("AKTİF TOPLAMI", "total_assets", "BS"),  # 2018 öncesi
    ("KREDİLER VE ALACAKLAR", "loans", "BS"),  # 2018 öncesi
    ("Krediler", "loans", "BS"),
    ("MEVDUAT", "deposits", "BS"),
    ("KATILIM FONU", "deposits", "BS"),  # katılım bankaları
    ("Ödenmiş Sermaye", "paid_in_capital", "BS"),
    ("ÖZKAYNAKLAR", "equity_total", "BS"),
    ("Azınlık Payları", "minority_equity", "BS"),
    ("FAALİYET BRÜT KÂRI", "revenue", "IS"),
    ("FAALİYET GELİRLERİ (GİDERLERİ) TOPLAMI", "revenue", "IS"),  # 2018 öncesi
    ("NET FAALİYET KARI (ZARARI)", "operating_profit", "IS"),
    ("SÜRDÜRÜLEN FAALİYETLER VERGİ ÖNCESİ KARI (ZARARI)", "pretax_income", "IS"),
    ("DÖNEM NET KARI VEYA ZARARI", "net_income", "IS"),
    ("NET DÖNEM KARI (ZARARI)", "net_income", "IS"),  # 2018 öncesi
    ("Grubun Karı (Zararı)", "net_income_parent", "IS"),
    ("NET PARASAL POZİSYON KARI (ZARARI)", "monetary_gain", "IS"),
    ("Temettü Ödemeleri", "dividends_paid", "CF"),
    ("İhraç Edilen Sermaye Araçları", "share_issue", "CF"),
]

STATEMENT_BY_ROLE_DIGIT = {"2": "BS", "3": "IS", "4": "IS", "5": "CF"}


def kap_financial_items(read: Reader) -> DataFrame:
    """Rapor satırlarını standart kalemlere eşler; kolonları dönem türüne göre sınıflar.

    col_kind: balance_current, balance_prior, ytd_current, ytd_prior, q_current, q_prior.
    Bankalar (`layout` = 'bank') ayrı etiket listesiyle eşlenir. Banka bilançosunda her dönem
    için TP / YP / Toplam olmak üzere altı kolon vardır ve iki satırlı başlık düzleştiğinde
    başlık metni kolonlarla hizalanmaz: toplam kolonları sıra numarasından alınır (2: cari,
    5: önceki dönem; yalnızca iki kolon varsa 0 ve 1).
    """
    raw = read("bronze.kap_financial_reports")
    spark = raw.sparkSession
    item_rows = [(*x, "general", i) for i, x in enumerate(KAP_ITEMS)]
    item_rows += [(*x, "bank", i) for i, x in enumerate(BANK_ITEMS)]
    items = spark.createDataFrame(
        item_rows, "label_text string, item string, statement string, layout string, prio int"
    )
    items = items.withColumn("label_key", norm_label("label_text"))

    df = raw.where(F.col("col_header").isNotNull()).withColumn(
        "layout", F.when(F.col("role").contains("banks"), "bank").otherwise("general")
    )
    df = df.withColumn(
        "_ncols", F.max("col_no").over(Window.partitionBy("disclosure_index", "role")) + 1
    )
    df = df.withColumn(
        "statement",
        F.element_at(
            F.create_map(
                *[x for k, v in STATEMENT_BY_ROLE_DIGIT.items() for x in (F.lit(k), F.lit(v))]
            ),
            F.regexp_extract("role", r"_role_(\d)", 1),
        ),
    )
    df = df.withColumn("label_key", norm_label("label"))
    df = df.join(F.broadcast(items.drop("label_text")), ["label_key", "statement", "layout"])

    h = F.col("col_header")
    start = to_date_safe(F.regexp_extract(h, r"(\d{2}\.\d{2}\.\d{4})\s*-", 1), "dd.MM.yyyy")
    end = to_date_safe(F.regexp_extract(h, r"(\d{2}\.\d{2}\.\d{4})\s*$", 1), "dd.MM.yyyy")
    current = h.startswith("Cari")
    three_m = h.contains("3 Aylık")
    n, c = F.col("_ncols"), F.col("col_no")
    bank_balance = (
        F.when((n == 6) & (c == 2), "balance_current")
        .when((n == 6) & (c == 5), "balance_prior")
        .when((n == 2) & (c == 0), "balance_current")
        .when((n == 2) & (c == 1), "balance_prior")
    )
    kind = (
        F.when((F.col("layout") == "bank") & (F.col("statement") == "BS"), bank_balance)
        .when(start.isNull() & current, "balance_current")
        .when(start.isNull(), "balance_prior")
        .when(three_m & current, "q_current")
        .when(three_m, "q_prior")
        .when(current, "ytd_current")
        .otherwise("ytd_prior")
    )
    df = (
        df.withColumn("period_start", start)
        .withColumn("period_end", end)
        .withColumn("col_kind", kind)
        .withColumn(
            "value_try",
            F.when(
                F.col("currency").isin("TL", "TRY"),
                F.col("value") * F.coalesce("scale", F.lit(1.0)),
            ),
        )
        .withColumn("symbol", F.explode(F.split("stock_codes", r",\s*")))
        .where(F.col("col_kind").isNotNull())
    )
    # Aynı etiket bir tabloda birden çok kez geçebilir (ör. 'Ana Ortaklık Payları'): ilki.
    # Birden çok etiketi olan kalemde listede önce gelen etiket kazanır.
    w = Window.partitionBy("disclosure_index", "symbol", "item", "col_kind").orderBy(
        "prio", "row_no", "col_no"
    )
    df = df.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")
    return df.select(
        "symbol",
        "disclosure_index",
        "company",
        "publish_ts",
        "year",
        "period",
        "period_type",
        "consolidation",
        "layout",
        "statement",
        "item",
        "col_kind",
        "period_start",
        "period_end",
        "value_try",
        "value",
        "currency",
        "scale",
    )


PRIOR_STOCKS = (
    "total_assets",
    "current_assets",
    "current_liabilities",
    "lt_debt",
    "paid_in_capital",
)
F_CRITERIA = (
    "f_profit",
    "f_cfo",
    "f_roa_up",
    "f_accrual",
    "f_leverage",
    "f_liquidity",
    "f_no_issue",
    "f_margin_up",
    "f_turnover_up",
)


def piotroski(wide: DataFrame) -> DataFrame:
    """Piotroski F-skoru: dokuz evet/hayır ölçütü (kârlılık 4, bilanço 3, verimlilik 2).

    Karşılaştırma tabanı raporun kendi önceki dönem kolonlarıdır: akış kalemlerinde geçen yılın
    aynı dönemi, bilançoda geçen yıl sonu. İkisi de aynı raporda aynı satın alma gücüyle
    verildiği için enflasyon muhasebesinde de oranlar karşılaştırılabilir. Girdisi eksik ölçüt
    boş kalır: `f_score` geçen ölçüt sayısı, `f_score_n` değerlendirilebilen ölçüt sayısıdır.
    Seyrelme ölçütü nakit akış tablosundaki pay ihracı satırına bakar: bedelsiz artırım nakit
    getirmediği için seyrelme sayılmaz. Nakit akış tablosu yoksa ödenmiş sermayeye bakılır.
    """

    def flag(cond: Column) -> Column:
        return cond.cast("int")

    ni = F.coalesce("net_income_ytd", "net_income_parent_ytd")
    ni_prior = F.coalesce("net_income_ytd_prior", "net_income_parent_ytd_prior")
    lt_debt = F.when(F.col("total_assets").isNotNull(), F.coalesce("lt_debt", F.lit(0.0)))
    lt_debt_prior = F.when(
        F.col("total_assets_prior").isNotNull(), F.coalesce("lt_debt_prior", F.lit(0.0))
    )
    criteria = {
        "f_profit": flag(ni > 0),
        "f_cfo": flag(F.col("cfo_ytd") > 0),
        "f_roa_up": flag(div(ni, "total_assets") > div(ni_prior, "total_assets_prior")),
        "f_accrual": flag(F.col("cfo_ytd") > ni),
        "f_leverage": flag(
            div(lt_debt, "total_assets") <= div(lt_debt_prior, "total_assets_prior")
        ),
        "f_liquidity": flag(
            div("current_assets", "current_liabilities")
            > div("current_assets_prior", "current_liabilities_prior")
        ),
        "f_no_issue": F.when(F.coalesce("share_issue_ytd", F.lit(0.0)) > 0, 0)
        .when(F.col("cfo_ytd").isNotNull(), 1)
        .when(F.col("paid_in_capital") <= F.col("paid_in_capital_prior"), 1),
        "f_margin_up": flag(
            div("gross_profit_ytd", "revenue_ytd")
            > div("gross_profit_ytd_prior", "revenue_ytd_prior")
        ),
        "f_turnover_up": flag(
            div("revenue_ytd", "total_assets") > div("revenue_ytd_prior", "total_assets_prior")
        ),
    }
    for name in F_CRITERIA:
        wide = wide.withColumn(name, criteria[name])
    passed = sum((F.coalesce(F.col(c), F.lit(0)) for c in F_CRITERIA), F.lit(0))
    known = sum((F.col(c).isNotNull().cast("int") for c in F_CRITERIA), F.lit(0))
    return wide.withColumn("f_score_n", known).withColumn("f_score", F.when(known > 0, passed))


def kap_fundamentals(items: DataFrame) -> DataFrame:
    """Rapor başına geniş tablo: bilanço kalemleri + gelir/nakit kalemleri (YTD, önceki YTD, çeyrek).

    TMS 29 nedeniyle önceki dönem kolonları aynı raporda cari satın alma gücüne göre yeniden
    düzenlenmiştir; bu yüzden büyüme oranları (cari YTD / önceki YTD) reel büyümedir.
    Yıllıklandırma: YTD × 12 / ay sayısı (aynı satın alma gücünde kalmak için TTM yerine).
    Bilançonun önceki dönem kolonu (`*_prior`) bir önceki yıl sonudur; Piotroski F-skoru
    (`f_score`, `f_score_n`) yalnızca raporun kendi kolonlarından hesaplanır.
    """
    flows = (
        "revenue",
        "cogs",
        "gross_profit",
        "operating_profit",
        "pretax_income",
        "net_income",
        "net_income_parent",
        "monetary_gain",
        "cfo",
        "d_and_a",
        "capex",
        "dividends_paid",
        "share_issue",
    )
    stocks = (
        "total_assets",
        "current_assets",
        "current_liabilities",
        "cash",
        "inventories",
        "st_debt",
        "lt_debt_current",
        "lt_debt",
        "paid_in_capital",
        "equity_parent",
        "equity_total",
        "minority_equity",
        "loans",
        "deposits",
    )
    keys = [
        "symbol",
        "disclosure_index",
        "company",
        "publish_ts",
        "year",
        "period",
        "period_type",
        "consolidation",
        "layout",
    ]
    aggs = [
        F.max(
            F.when(
                (F.col("item") == s) & (F.col("col_kind") == "balance_current"), F.col("value_try")
            )
        ).alias(s)
        for s in stocks
    ]
    aggs += [
        F.max(
            F.when(
                (F.col("item") == s) & (F.col("col_kind") == "balance_prior"), F.col("value_try")
            )
        ).alias(f"{s}_prior")
        for s in PRIOR_STOCKS
    ]
    for f in flows:
        for kind, suffix in (
            ("ytd_current", "ytd"),
            ("ytd_prior", "ytd_prior"),
            ("q_current", "q"),
        ):
            aggs.append(
                F.max(
                    F.when((F.col("item") == f) & (F.col("col_kind") == kind), F.col("value_try"))
                ).alias(f"{f}_{suffix}")
            )
    aggs += [
        F.max(
            F.when(F.col("col_kind").isin("balance_current", "ytd_current"), F.col("period_end"))
        ).alias("report_end"),
        F.min(F.when(F.col("col_kind") == "ytd_current", F.col("period_start"))).alias("ytd_start"),
    ]
    wide = items.groupBy(*keys).agg(*aggs).where(F.col("report_end").isNotNull())
    # Banka: ana ortaklık özkaynağı = özkaynaklar - azınlık payları; grup kârı yoksa net kâr
    bank = F.col("layout") == "bank"
    wide = wide.withColumn(
        "equity_parent",
        F.when(
            bank & F.col("equity_parent").isNull(),
            F.col("equity_total") - F.coalesce("minority_equity", F.lit(0.0)),
        ).otherwise(F.col("equity_parent")),
    )
    for suffix in ("ytd", "ytd_prior", "q"):
        wide = wide.withColumn(
            f"net_income_parent_{suffix}",
            F.when(
                bank, F.coalesce(f"net_income_parent_{suffix}", f"net_income_{suffix}")
            ).otherwise(F.col(f"net_income_parent_{suffix}")),
        )
    months = F.round(F.months_between(F.date_add("report_end", 1), "ytd_start"))
    wide = wide.withColumn("ytd_months", F.when(months.between(1, 12), months))
    for f in flows:
        wide = wide.withColumn(f"{f}_ann", F.col(f"{f}_ytd") * 12 / F.col("ytd_months"))
    wide = piotroski(wide)
    # F-skoru sanayi şirketleri için tanımlı (ADR-025): bankada boş
    for c in (*F_CRITERIA, "f_score", "f_score_n"):
        wide = wide.withColumn(c, F.when(~bank, F.col(c)))
    # Aynı dönem için birden fazla rapor (düzeltme, konsolide/solo): konsolide ve en yeni
    pref = F.when(F.col("consolidation") == "Konsolide", 0).otherwise(1)
    w = Window.partitionBy("symbol", "report_end").orderBy(pref, F.col("publish_ts").desc())
    return wide.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")


# ---------------------------------------------------------------- fiyat özellikleri
LOOKBACK_DAYS = 430  # 252 + 21 işlem günü ve tatiller için pay


def price_features(
    prices: DataFrame, key: str, date_col: str, price_col: str, value_col: str | None = None
) -> DataFrame:
    """Her sembolün son günü için getiri, momentum, oynaklık, düşüş ve likidite özellikleri.

    En uzun pencere 252 işlem günü (+21) olduğundan yalnızca son LOOKBACK_DAYS takvim günü
    işlenir; tüm geçmiş üzerinde pencere hesaplamak serverless sürücüsünü belleksiz bırakıyordu.
    """
    w = Window.partitionBy(key).orderBy(date_col)
    last_day = prices.agg(F.max(date_col).alias("_mx"))
    df = (
        prices.where(F.col(price_col) > 0)
        .crossJoin(F.broadcast(last_day))
        .where(F.col(date_col) >= F.date_sub("_mx", LOOKBACK_DAYS))
        .drop("_mx")
        .withColumn("_n", F.row_number().over(w))
    )
    df = df.withColumn("_lr", F.log(F.col(price_col) / F.lag(price_col).over(w)))
    for name, n in TRADING_DAYS.items():
        df = df.withColumn(f"ret_{name}", div(price_col, F.lag(price_col, n).over(w)) - 1)
    df = df.withColumn(
        "mom_12_1", div(F.lag(price_col, 21).over(w), F.lag(price_col, 252).over(w)) - 1
    )
    df = df.withColumn("vol_3m", F.stddev("_lr").over(w.rowsBetween(-62, 0)) * F.sqrt(F.lit(252.0)))
    df = df.withColumn(
        "vol_1y", F.stddev("_lr").over(w.rowsBetween(-251, 0)) * F.sqrt(F.lit(252.0))
    )
    df = df.withColumn("ma200", F.avg(price_col).over(w.rowsBetween(-199, 0)))
    df = df.withColumn("dist_ma200", div(price_col, "ma200") - 1)
    df = df.withColumn("_peak", F.max(price_col).over(w.rowsBetween(-251, 0)))
    df = df.withColumn("_dd", div(price_col, "_peak") - 1)
    df = df.withColumn("max_dd_1y", F.min("_dd").over(w.rowsBetween(-251, 0)))
    df = df.withColumn("high_52w_gap", div(price_col, "_peak") - 1)
    if value_col:
        df = df.withColumn("avg_value_3m", F.avg(value_col).over(w.rowsBetween(-62, 0)))
        df = df.withColumn("avg_value_20d", F.avg(value_col).over(w.rowsBetween(-19, 0)))
    df = df.withColumn("history_days", F.col("_n"))
    last = Window.partitionBy(key).orderBy(F.col(date_col).desc())
    df = df.withColumn("_last", F.row_number().over(last)).where("_last = 1")
    return df.drop("_n", "_lr", "_peak", "_dd", "_last")


# ---------------------------------------------------------------- BIST tarama
def bist_screen(
    features: DataFrame, fundamentals: DataFrame, min_value_try: float = 10e6
) -> DataFrame:
    """Değer, kalite, büyüme, momentum ve risk skorlarıyla BIST taraması."""
    feats = recent_only(features, "trade_date")
    w = Window.partitionBy("symbol").orderBy(F.col("report_end").desc(), F.col("publish_ts").desc())
    fund = fundamentals.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")
    fund = fund.select(
        "symbol",
        "report_end",
        "publish_ts",
        "paid_in_capital",
        "equity_parent",
        "total_assets",
        "cash",
        "st_debt",
        "lt_debt_current",
        "lt_debt",
        "revenue_ann",
        "operating_profit_ann",
        "net_income_parent_ann",
        "cfo_ann",
        "capex_ann",
        "revenue_ytd",
        "revenue_ytd_prior",
        "net_income_parent_ytd",
        "net_income_parent_ytd_prior",
        "operating_profit_ytd",
        *[c for c in ("f_score", "f_score_n", "layout") if c in fund.columns],
    )
    for c in ("f_score", "f_score_n"):
        if c not in fund.columns:
            fund = fund.withColumn(c, F.lit(None).cast("int"))
    if "layout" not in fund.columns:
        fund = fund.withColumn("layout", F.lit(None).cast("string"))
    df = feats.join(fund, "symbol", "left")
    # Bankada borç, nakit akışı ve faaliyet marjı sanayiyle karşılaştırılamaz: boş bırakılır
    # (skorda nötr); F/K, PD/DD, özkaynak kârlılığı ve büyüme hesaplanır
    nonbank = F.coalesce(F.col("layout"), F.lit("general")) != "bank"
    net_debt = F.when(
        nonbank,
        F.coalesce("st_debt", F.lit(0))
        + F.coalesce("lt_debt_current", F.lit(0))
        + F.coalesce("lt_debt", F.lit(0))
        - F.coalesce("cash", F.lit(0)),
    )
    df = (
        df.withColumn("market_cap", F.col("close") * F.col("paid_in_capital"))
        .withColumn("net_debt", net_debt)
        .withColumn(
            "pe",
            F.when(
                F.col("net_income_parent_ann") > 0,
                F.col("market_cap") / F.col("net_income_parent_ann"),
            ),
        )
        .withColumn(
            "pb", F.when(F.col("equity_parent") > 0, F.col("market_cap") / F.col("equity_parent"))
        )
        .withColumn(
            "ps", F.when(F.col("revenue_ann") > 0, F.col("market_cap") / F.col("revenue_ann"))
        )
        .withColumn(
            "ev_ebit",
            F.when(
                F.col("operating_profit_ann") > 0,
                (F.col("market_cap") + F.col("net_debt")) / F.col("operating_profit_ann"),
            ),
        )
        .withColumn("earnings_yield", div("net_income_parent_ann", "market_cap"))
        .withColumn("book_to_price", div("equity_parent", "market_cap"))
        .withColumn(
            "fcf_yield",
            F.when(
                nonbank,
                div(F.col("cfo_ann") + F.coalesce("capex_ann", F.lit(0)), "market_cap"),
            ),
        )
        .withColumn(
            "roe",
            F.when(
                F.col("equity_parent") > 0, F.col("net_income_parent_ann") / F.col("equity_parent")
            ),
        )
        .withColumn(
            "op_margin",
            F.when(
                nonbank & (F.col("revenue_ytd") > 0),
                F.col("operating_profit_ytd") / F.col("revenue_ytd"),
            ),
        )
        .withColumn(
            "debt_to_equity",
            F.when(F.col("equity_parent") > 0, F.col("net_debt") / F.col("equity_parent")),
        )
        .withColumn(
            "revenue_growth_real",
            F.when(
                F.col("revenue_ytd_prior") > 0,
                F.col("revenue_ytd") / F.col("revenue_ytd_prior") - 1,
            ),
        )
        .withColumn("liquid", F.coalesce(F.col("avg_value_3m") >= min_value_try, F.lit(False)))
    )
    p = ["liquid"]
    df = rank_columns(
        df,
        "symbol",
        [
            "earnings_yield",
            "book_to_price",
            "fcf_yield",
            "roe",
            "op_margin",
            "debt_to_equity",
            "revenue_growth_real",
            "mom_12_1",
            "ret_6m",
            "vol_3m",
        ],
        p,
    )
    df = (
        df.withColumn(
            "value_score",
            F.coalesce(
                (
                    F.coalesce(F.col("_pr_earnings_yield"), F.lit(MISSING_SCORE))
                    + F.coalesce(F.col("_pr_book_to_price"), F.lit(MISSING_SCORE))
                    + F.coalesce(F.col("_pr_fcf_yield"), F.lit(MISSING_SCORE))
                )
                / 3,
                F.lit(MISSING_SCORE),
            ),
        )
        .withColumn(
            "quality_score",
            (
                F.coalesce(F.col("_pr_roe"), F.lit(MISSING_SCORE))
                + F.coalesce(F.col("_pr_op_margin"), F.lit(MISSING_SCORE))
                + (1 - F.coalesce(F.col("_pr_debt_to_equity"), F.lit(MISSING_SCORE)))
            )
            / 3,
        )
        .withColumn(
            "growth_score", F.coalesce(F.col("_pr_revenue_growth_real"), F.lit(MISSING_SCORE))
        )
        .withColumn(
            "momentum_score",
            (
                F.coalesce(F.col("_pr_mom_12_1"), F.lit(MISSING_SCORE))
                + F.coalesce(F.col("_pr_ret_6m"), F.lit(MISSING_SCORE))
            )
            / 2,
        )
        .withColumn("risk_score", 1 - F.coalesce(F.col("_pr_vol_3m"), F.lit(MISSING_SCORE)))
    )
    out = add_composite(df, "symbol")
    return out.drop(*[c for c in out.columns if c.startswith("_pr_")])


F_FULL = len(F_CRITERIA)


def add_composite(
    df: DataFrame,
    key: str,
    growth_reason: str = "güçlü reel büyüme",
    no_accounts: Column | None = None,
) -> DataFrame:
    """`no_accounts`: "bilanço verisi yok" uyarısının koşulu (varsayılan: F/K ve kâr verimi boş)."""
    has_f = "f_score" in df.columns
    if no_accounts is None:
        no_accounts = F.col("pe").isNull() & F.col("earnings_yield").isNull()
    composite = (
        0.25 * F.col("value_score")
        + 0.25 * F.col("quality_score")
        + 0.15 * F.col("growth_score")
        + 0.25 * F.col("momentum_score")
        + 0.10 * F.col("risk_score")
    )
    reasons = F.concat_ws(
        ", ",
        F.array_compact(
            F.array(
                F.when(F.col("value_score") >= 0.8, F.lit("ucuz değerleme")),
                F.when(F.col("quality_score") >= 0.8, F.lit("yüksek kârlılık/sağlam bilanço")),
                F.when(F.col("growth_score") >= 0.8, F.lit(growth_reason)),
                F.when(F.col("momentum_score") >= 0.8, F.lit("güçlü momentum")),
                F.when(F.col("risk_score") >= 0.8, F.lit("düşük oynaklık")),
                *(
                    [
                        F.when(
                            (F.col("f_score_n") == F_FULL) & (F.col("f_score") >= 8),
                            F.lit("F-skoru yüksek"),
                        )
                    ]
                    if has_f
                    else []
                ),
            )
        ),
    )
    warnings = F.concat_ws(
        ", ",
        F.array_compact(
            F.array(
                F.when(~F.col("liquid"), F.lit("düşük likidite")),
                F.when(F.col("earnings_yield") <= 0, F.lit("zarar ediyor")),
                F.when(F.col("book_to_price") <= 0, F.lit("negatif özkaynak")),
                F.when(no_accounts, F.lit("bilanço verisi yok")),
                F.when(F.col("max_dd_1y") < -0.5, F.lit("1 yılda %50+ düşüş")),
                *(
                    [
                        F.when(
                            (F.col("f_score_n") >= F_FULL - 2) & (F.col("f_score") <= 2),
                            F.lit("F-skoru zayıf"),
                        )
                    ]
                    if has_f
                    else []
                ),
            )
        ),
    )
    rank = Window.partitionBy("liquid").orderBy(F.col("composite_score").desc_nulls_last())
    ranked = F.col("liquid") & F.col("composite_score").isNotNull()
    return (
        df.withColumn("composite_score", composite)
        .withColumn("reasons", reasons)
        .withColumn("warnings", warnings)
        .withColumn("rank", F.when(ranked, F.row_number().over(rank)))
    )


# ---------------------------------------------------------------- ABD
US_PRICE_COLS = ["ticker", "date", "open", "high", "low", "close", "volume"]


def tiingo_ticker(col: str = "symbol") -> Column:
    """Tiingo 'BRK-B' -> Wikipedia/Massive 'BRK.B'."""
    return F.regexp_replace(F.col(col), "-", ".")


def us_prices_raw(
    massive: DataFrame | None, tiingo: DataFrame | None, universe: DataFrame | None = None
) -> DataFrame:
    """Massive (son 2 yıl, tüm hisseler) ile Tiingo (1962'ye kadar) birleşimi.

    Bir hisseyi Tiingo kapsıyorsa o hissede Massive yalnızca Tiingo'nun son gününden sonra
    kullanılır (temettülerdeki kuralın aynısı, ADR-038). Massive sembolü o günkü sahibine göre
    verir: sembol başka bir menkul kıymetten devralınmışsa (ör. bir fonun eski sembolü) çakışan
    günlerde Massive başka bir şirketin fiyatını getirip Tiingo'nun doğru geçmişini eziyordu.

    Evren verilirse pencere işlemlerinden önce süzülür: Massive tüm ABD'yi (~11 bin sembol)
    getirdiği için süzmeden çalışmak sürücü belleğini aşıyordu.
    """
    keep = (
        universe.select(F.col("symbol").alias("ticker")).distinct()
        if universe is not None
        else None
    )
    parts = []
    last_tiingo = None
    if tiingo is not None:
        t = tiingo.withColumn("ticker", tiingo_ticker())
        t = t if keep is None else t.join(F.broadcast(keep), "ticker")
        t = drop_meta(latest(t, ["symbol", "date"]))
        last_tiingo = t.groupBy(F.col("ticker").alias("_t")).agg(F.max("date").alias("_last"))
        parts.append(t.select(*US_PRICE_COLS).withColumn("source", F.lit("tiingo")))
    if massive is not None:
        m = massive if keep is None else massive.join(F.broadcast(keep), "ticker")
        m = drop_meta(latest(m, ["date", "ticker"]))
        if last_tiingo is not None:
            m = _after_tiingo(m, last_tiingo, "date")
        parts.append(m.select(*US_PRICE_COLS).withColumn("source", F.lit("massive")))
    if not parts:
        raise ValueError("ABD fiyat kaynağı yok")
    df = parts[0]
    for p in parts[1:]:
        df = df.unionByName(p)
    w = Window.partitionBy("ticker", "date").orderBy(
        F.when(F.col("source") == "massive", 0).otherwise(1)
    )
    return df.withColumn("_rn", F.row_number().over(w)).where(F.col("_rn") == 1).drop("_rn")


def _after_tiingo(df: DataFrame, last_tiingo: DataFrame, date_col: str) -> DataFrame:
    """Tiingo'nun kapsadığı hisselerde yalnızca son Tiingo gününden sonraki satırlar."""
    return (
        df.join(last_tiingo, df.ticker == last_tiingo._t, "left")
        .where(F.col("_last").isNull() | (F.col(date_col) > F.col("_last")))
        .drop("_t", "_last")
    )


def us_split_events(massive_splits: DataFrame | None, tiingo: DataFrame | None) -> DataFrame | None:
    """Bölünme olayları: ratio = yeni pay / eski pay (4:1 bölünmede 4).

    Fiyatlardaki gibi: Tiingo'nun kapsadığı günlerde Tiingo `split_factor`, sonrasında Massive.
    """
    parts = []
    last_tiingo = None
    if tiingo is not None:
        t = drop_meta(latest(tiingo, ["symbol", "date"])).withColumn("ticker", tiingo_ticker())
        last_tiingo = t.groupBy(F.col("ticker").alias("_t")).agg(F.max("date").alias("_last"))
        parts.append(
            t.where((F.col("split_factor") > 0) & (F.col("split_factor") != 1)).select(
                "ticker",
                F.col("date").alias("execution_date"),
                F.col("split_factor").alias("ratio"),
            )
        )
    if massive_splits is not None:
        m = (
            drop_meta(massive_splits)
            .where((F.col("split_from") > 0) & (F.col("split_to") > 0))
            .select("ticker", "execution_date", div("split_to", "split_from").alias("ratio"))
        )
        parts.append(m if last_tiingo is None else _after_tiingo(m, last_tiingo, "execution_date"))
    if not parts:
        return None
    df = parts[0]
    for p in parts[1:]:
        df = df.unionByName(p)
    return df.where(F.col("ratio") > 0).dropDuplicates(["ticker", "execution_date"])


def us_dividend_events(
    massive_dividends: DataFrame | None, tiingo: DataFrame | None
) -> DataFrame | None:
    """Nakit dağıtımlar: (ticker, ex_date, cash). cash hisse başına, o günün düzeltilmemiş doları.

    İki kaynak aynı temettüyü üst üste saymasın diye her hissede Tiingo'nun kapsadığı günlerde
    Tiingo (`div_cash`), Tiingo verisinin bittiği günden sonra Massive kullanılır. Aynı güne düşen
    birden çok dağıtım (olağan + özel) toplanır.
    """
    parts = []
    last_tiingo = None
    if tiingo is not None:
        t = drop_meta(latest(tiingo, ["symbol", "date"])).withColumn("ticker", tiingo_ticker())
        last_tiingo = t.groupBy(F.col("ticker").alias("_t")).agg(F.max("date").alias("_last"))
        parts.append(
            t.where(F.col("div_cash") > 0).select(
                "ticker", F.col("date").alias("ex_date"), F.col("div_cash").alias("cash")
            )
        )
    if massive_dividends is not None:
        m = (
            drop_meta(massive_dividends)
            .where((F.col("cash_amount") > 0) & F.col("ex_dividend_date").isNotNull())
            .where(F.col("currency").isNull() | (F.upper("currency") == "USD"))
            .dropDuplicates(["ticker", "ex_dividend_date", "cash_amount", "dividend_type"])
            .select(
                "ticker",
                F.col("ex_dividend_date").alias("ex_date"),
                F.col("cash_amount").alias("cash"),
            )
        )
        if last_tiingo is not None:
            m = _after_tiingo(m, last_tiingo, "ex_date")
        parts.append(m)
    if not parts:
        return None
    df = parts[0]
    for p in parts[1:]:
        df = df.unionByName(p)
    return df.groupBy("ticker", "ex_date").agg(F.sum("cash").alias("cash"))


def us_prices(
    px: DataFrame,
    universe: DataFrame | None,
    splits: DataFrame | None,
    dividends: DataFrame | None = None,
) -> DataFrame:
    """Evren içi ABD fiyatları; adj_close bölünme ve nakit temettüye göre düzeltilmiş kapanıştır.

    Temettü düzeltmesi (toplam getiri): temettüsüz ilk işlem gününde (ex-date) hisse başına D
    dağıtılmışsa o günden önceki bütün fiyatlar (1 - D / önceki kapanış) ile çarpılır; böylece
    adj_close'un günlük değişimi, temettünün temettüsüz fiyattan (önceki kapanış - D) yeniden
    yatırıldığı getiriyi verir (yaygın geriye dönük çarpan yöntemi).
    `tr_factor` bu çarpanların birikimidir (temettü yoksa 1); adj_close / tr_factor yalnızca
    bölünmeye göre düzeltilmiş fiyattır. `div_cash` ex-date satırında, bugünkü pay sayısına göre
    (bölünme düzeltmeli) hisse başına temettüdür.

    Fiyat satırı olmayan bir güne düşen ya da önceki kapanışa göre anlamsız büyüklükte olan
    (D >= önceki kapanış) dağıtım yok sayılır.
    """
    if universe is not None:
        px = px.join(universe.select(F.col("symbol").alias("ticker")).distinct(), "ticker")
    px = px.withColumn("value_traded", F.col("close") * F.col("volume"))
    if splits is None:
        px = px.withColumn("_sf", F.lit(1.0))
    else:
        s = splits.select(
            F.col("ticker").alias("_t"), "execution_date", (-F.log("ratio")).alias("lf")
        )
        px = (
            px.join(s, (px.ticker == s._t) & (s.execution_date > px.date), "left")
            .groupBy(*px.columns)
            .agg(F.sum("lf").alias("lf"))
            .withColumn("_sf", F.exp(F.coalesce("lf", F.lit(0.0))))
            .drop("lf")
        )
    if dividends is None:
        px = px.withColumn("div_cash", F.lit(None).cast("double")).withColumn(
            "tr_factor", F.lit(1.0)
        )
    else:
        d = dividends.select(
            F.col("ticker").alias("_dt"),
            F.col("ex_date").alias("_dd"),
            F.col("cash").alias("_cash"),
        )
        w = Window.partitionBy("ticker").orderBy("date")
        later = (
            Window.partitionBy("ticker")
            .orderBy(F.col("date").desc())
            .rowsBetween(Window.unboundedPreceding, -1)
        )
        px = (
            px.join(d, (px.ticker == d._dt) & (px.date == d._dd), "left")
            .drop("_dt", "_dd")
            .withColumn("_prev", F.lag("close").over(w))
            .withColumn(
                "_y",
                F.when(
                    (F.col("_cash") > 0) & (F.col("_prev") > 0) & (F.col("_cash") < F.col("_prev")),
                    div("_cash", "_prev"),
                ),
            )
            .withColumn("div_cash", F.when(F.col("_y").isNotNull(), F.col("_cash") * F.col("_sf")))
            .withColumn(
                "tr_factor",
                F.exp(F.coalesce(F.sum(F.log1p(-F.col("_y"))).over(later), F.lit(0.0))),
            )
            .drop("_cash", "_prev", "_y")
        )
    return px.withColumn("adj_close", F.col("close") * F.col("_sf") * F.col("tr_factor")).drop(
        "_sf"
    )


def us_dividend_yield(prices: DataFrame) -> DataFrame:
    """Son 365 günde dağıtılan nakit temettünün son kapanışa oranı: (symbol, dividend_yield).

    Temettü dağıtmayan hissede 0'dır. div_cash bugünkü pay sayısına göre düzeltilmiş olduğundan
    son (düzeltilmemiş) kapanışla aynı tabandadır.
    """
    last_day = prices.agg(F.max("date").alias("_mx"))
    return (
        prices.crossJoin(F.broadcast(last_day))
        .where(F.col("date") > F.date_sub("_mx", 365))
        .groupBy(F.col("ticker").alias("symbol"))
        .agg(
            F.coalesce(F.sum("div_cash"), F.lit(0.0)).alias("_div"),
            F.max_by("close", "date").alias("_close"),
        )
        .select("symbol", div("_div", "_close").alias("dividend_yield"))
    )


def latest_snapshot(df: DataFrame) -> DataFrame:
    """Anlık görüntü veri setlerinde yalnızca en son çalıştırmanın satırları."""
    w = Window.partitionBy(F.lit(1))
    df = df.withColumn("_last", F.max("_ingested_at").over(w)).where(
        F.col("_ingested_at") == F.col("_last")
    )
    return drop_meta(df)


# Nasdaq sembol dizininde endekslerde olmayan adi hisselerin evren kodu (ADR-040)
US_LISTED_CODE = "LISTED"
# Dizinin Symbol sütunu: tercihli '$' (ABR$D), NYSE birim/varant/rüçhan '.U' '.W' '.WS' '.R' '.RT'
US_NON_COMMON_SYMBOL = r"\$|\.(U|W|WS|R|RT|WI)$"
# Adı adi hisse olmadığını söyleyenler: varant, rüçhan, birim (SPAC), imtiyazlı, borçlanma aracı,
# ETN, sertifika, fon (kapalı uçlu fonlar ve 'Closed End Fund' etiketli BDC'ler), kupon oranı.
# ADS'lerdeki "right to receive", "Unit Corporation" ve "... Bond, Inc." adi hissedir.
US_NON_COMMON_NAME = (
    r"(?i)\bwarrants?\b|\brights?\b(?! to receive)|\bunits?\b(?! corp)|\bpreferred\b"
    r"|\bpreference\b|\bpfd\b(?!.*ordinary)|\bnotes?\b|\bdebentures?\b|\bbonds?\b(?!,? inc)"
    r"|\betns?\b|exchange traded notes?|\bcertificates?\b|\bcerts\b|\bfund\b|\d%"
)


# Addan atılan tür bilgisi: "Abivax SA - American Depositary Shares" -> "Abivax SA". Hissenin
# sınıfı ("Class A") kalır.
US_NAME_SUFFIX = (
    r"(?i)[\s,;–-]*(\(each represent|\b(representing|american deposit[ao]ry (shares?|receipts?)"
    r"|(sponsored )?adrs?|ads(?!-)|common stock|ordinary shares?|common shares?|common units?"
    r"|shares of beneficial interest"
    r"|((subordinate|limited|non|multiple)[ -])?voting (common )?(shares?|stock))\b).*$"
)
# Amerikan depo sertifikası (ADS/ADR): bir ADS çoğu zaman bir adi hisseden fazlasını ya da azını
# temsil eder; SEC'teki hisse sayısı ve hisse başı kâr ise adi hisse içindir. Adında "bir hisse"
# yazmayanda oran bilinmez (24.12.2026 dizinindeki 325 ADS'nin 297'si, ADR-047).
US_ADS_NAME = r"(?i)\bdeposit[ao]ry\b|\beach represent|\bADSs?\b(?!-)|\bADRs?\b"
US_ADS_ONE_TO_ONE = (
    r"(?i)represent\w*\s+(an?\s+|the right to receive\s+)?(one|1)\s+(\(1\)\s+)?"
    r"(underlying\s+)?(class|ordinary|common|share)"
)
# Adında oran yazmayan ama bire bir olduğu bilinen büyük ADS'ler
US_ADS_KNOWN_ONE_TO_ONE = ("ARM",)


# Massive'in tür kodları (`massive.us_tickers`): HSBC, BP gibi adında yalnızca "Common Stock" yazan
# sertifikalar da böyle tanınır; FUND kapalı uçlu yatırım fonudur
US_ADS_TYPES = ("ADRC", "GDR")
US_FUND_TYPE = "FUND"


def us_security_flags(listings: DataFrame, types: DataFrame | None = None) -> DataFrame:
    """Adi hisse gibi okunamayacak semboller: (symbol, ads, fund), yalnızca biri doğru olanlar.

    `ads`: fiyatı ile SEC'in hisse başı değerleri aynı birimde olmayabilen sertifika.
    """
    df = listings.select("symbol", F.coalesce("name", F.lit("")).alias("name"))
    kind = F.lit("")
    if types is not None:
        df = df.join(
            latest_snapshot(types).select(F.col("ticker").alias("symbol"), "type"), "symbol", "left"
        )
        kind = F.coalesce("type", F.lit(""))
    one_to_one = F.col("name").rlike(US_ADS_ONE_TO_ONE) | F.col("symbol").isin(
        *US_ADS_KNOWN_ONE_TO_ONE
    )
    return (
        df.select(
            "symbol",
            ((F.col("name").rlike(US_ADS_NAME) | kind.isin(*US_ADS_TYPES)) & ~one_to_one).alias(
                "ads"
            ),
            (kind == US_FUND_TYPE).alias("fund"),
        )
        .where(F.col("ads") | F.col("fund"))
        .dropDuplicates(["symbol"])
    )


def us_common_stocks(listings: DataFrame) -> DataFrame:
    """Nasdaq sembol dizininden (`silver.us_listings`) adi hisseler: (symbol, name, exchange).

    Test hisseleri bağlayıcıda elenir; burada ETF'ler ile adı ya da sembolü adi hisse olmadığını
    söyleyenler (varant, rüçhan, birim, imtiyazlı, borçlanma aracı, fon) çıkar. Yabancı şirketlerin
    ADS'leri adi hisse sayılır. Ad, sondaki tür bilgisinden arınır (`US_NAME_SUFFIX`).
    """
    name = F.coalesce(F.col("name"), F.lit(""))
    return (
        listings.where(F.coalesce(F.col("is_etf"), F.lit(0)) == 0)
        .where(F.col("symbol").isNotNull() & ~F.col("symbol").rlike(US_NON_COMMON_SYMBOL))
        .where(~name.rlike(US_NON_COMMON_NAME))
        .select(
            "symbol",
            F.trim(F.regexp_replace(name, US_NAME_SUFFIX, "")).alias("name"),
            "exchange",
        )
        .dropDuplicates(["symbol"])
    )


def us_universe(
    read: Reader, listings: DataFrame | None = None, types: DataFrame | None = None
) -> DataFrame:
    """ABD evreni: endeks üyeleri (S&P 500, Nasdaq-100, izleme listesi) ve verilirse Nasdaq sembol
    dizinindeki diğer adi hisseler (`LISTED` koduyla).

    Endeks etiketleri korunur: bir sembol herhangi bir endeks satırında varsa dizinden ayrıca
    eklenmez. Dizinden gelen satırlarda sektör ve CIK boştur (sektör taramada SEC iş kolundan
    gelir). `ads`: oranı bilinmeyen depo sertifikası, `fund`: yatırım fonu.
    """
    idx = latest_snapshot(read("bronze.wikipedia_us_universe")).dropDuplicates(
        ["index_code", "symbol"]
    )
    if listings is None:
        return idx
    extra = (
        us_common_stocks(listings)
        .join(idx.select("symbol").distinct(), "symbol", "left_anti")
        .select(F.lit(US_LISTED_CODE).alias("index_code"), "symbol", "name")
    )
    return idx.unionByName(extra, allowMissingColumns=True).join(
        us_security_flags(listings, types), "symbol", "left"
    )


SEC_FACT_KEYS = ["cik", "concept", "unit", "start", "end", "accn"]
# Kapak sayfasındaki hisse sayısı çok sınıflı şirketlerde (BRK, FOX, GOOGL) sınıf başına ayrı
# satırdır; aynı anahtarla gelir ve eskiden biri rastgele seçiliyordu (ADR-041)
SEC_CLASS_SUMMED = ("EntityCommonStockSharesOutstanding",)


# Genel kurul belgeleri (DEF 14A vb.): yönetici ücreti tablosundaki net kâr bazı şirketlerde
# ölçeksiz yazılır (Medtronic: 4.801.000.000 yerine 4.801). 10-K'dan sonra verildiği için en yeni
# değer sanılıyor, son 12 ay kârını bozuyordu (ADR-047).
SEC_PROXY_FORM = r"14[AC]"


def sec_facts(read: Reader) -> DataFrame:
    # Takvim yılı etiketi (`frame`) dönemin yalnızca son verilen satırındadır; o satır genel kurul
    # belgesiyse etiket kaybolmasın diye önce dönemin bütün satırlarına yayılır
    period = Window.partitionBy("cik", "concept", "unit", "start", "end")
    raw = (
        read("bronze.sec_companyfacts")
        .withColumn("frame", F.max("frame").over(period))
        .where(~F.coalesce(F.col("form").rlike(SEC_PROXY_FORM), F.lit(False)))
        # Dönem sonu veriliş gününden sonra olamaz: yanlış yazılmış tarih "en yeni" sayılmasın
        .where(F.coalesce(F.col("end") <= F.col("filed"), F.lit(True)))
    )
    summed = F.col("concept").isin(*SEC_CLASS_SUMMED)
    base = drop_meta(latest(raw.where(~summed), SEC_FACT_KEYS, order="filed"))
    # Aynı rapordaki farklı sınıflar toplanır; aynı değerin yeniden indirilmiş kopyası bir kez
    classes = drop_meta(latest(raw.where(summed), [*SEC_FACT_KEYS, "value"], order="filed"))
    others = [c for c in base.columns if c not in (*SEC_FACT_KEYS, "value")]
    classes = classes.groupBy(*SEC_FACT_KEYS).agg(
        F.sum("value").alias("value"), *[F.first(c, ignorenulls=True).alias(c) for c in others]
    )
    df = base.unionByName(classes.select(*base.columns))
    return df.withColumn("duration_days", F.datediff("end", "start"))


# Banka ve fonlarda müşteri sözleşmesi geliri yalnızca komisyondur, asıl gelir faiz ve yatırım
# geliridir: ikisini de verip `Revenues` vermeyen 55 şirketin 46'sında faiz iki katından fazla.
# Bu yüzden yıllık değeri büyük olan kullanılır (`us_company_facts`, ADR-047).
US_CONTRACT_REVENUE = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
)
US_LENDING_REVENUE = (
    "InterestAndDividendIncomeOperating",
    "InterestIncomeOperating",
    "GrossInvestmentIncomeOperating",
)
# us-gaap kavramları önce; 20-F ile IFRS raporlayan şirketler için ifrs-full
# karşılıkları sonra gelir (ADR-041). İki taksonomide aynı adlı kavram (Assets) tek satırdır.
US_FLOW_CONCEPTS = {
    "revenue": [
        "Revenues",
        "RevenuesNetOfInterestExpense",
        "RegulatedAndUnregulatedOperatingRevenue",
        *US_CONTRACT_REVENUE,
        "SalesRevenueNet",
        *US_LENDING_REVENUE,
        "Revenue",
        "RevenueFromContractsWithCustomers",
    ],
    "operating_income": ["OperatingIncomeLoss", "ProfitLossFromOperatingActivities"],
    "net_income": ["NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent", "ProfitLoss"],
    "eps_diluted": [
        "EarningsPerShareDiluted",
        "EarningsPerShareBasic",
        "DilutedEarningsLossPerShare",
        "BasicEarningsLossPerShare",
    ],
    "cfo": ["NetCashProvidedByUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivities"],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
    ],
}
US_STOCK_CONCEPTS = {
    "equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "EquityAttributableToOwnersOfParent",
        "Equity",
    ],
    "assets": ["Assets"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashAndCashEquivalents"],
    "lt_debt": [
        "LongTermDebtNoncurrent",
        "LongTermDebt",
        "NoncurrentPortionOfNoncurrentBorrowings",
        "LongtermBorrowings",
    ],
    "shares_out": ["EntityCommonStockSharesOutstanding"],
}
# Fiyatla karşılaştırılan birimler: dolar dışı raporlayan yabancı şirketin tutarı dolar fiyatla
# karışmasın
US_UNITS = ("USD", "USD/shares", "shares")
# Hisse başı ve hisse sayısı kalemleri bölünmede düzeltilir (ADR-041)
US_PER_SHARE = tuple(US_FLOW_CONCEPTS["eps_diluted"])
US_SHARE_COUNTS = ("EntityCommonStockSharesOutstanding",)


def split_adjust_facts(facts: DataFrame, splits: DataFrame | None) -> DataFrame:
    """SEC kalemlerini bugünkü pay bazına çevirir.

    Bir değer, `filed` gününden sonra gerçekleşen bölünmelerin çarpanıyla düzeltilir: hisse başı
    kalemler (EPS) bölünür, hisse sayıları çarpılır. Bölünmeden sonra verilmiş raporlar zaten yeni
    bazdadır (önceki dönemleri yeniden yazılmış olsa bile `filed` bölünmeden sonradır), bu yüzden
    iki kez düzeltilmez. Fiyat tarafı da aynı olaylarla düzeltildiği için (us_prices) F/K, piyasa
    değeri ve PD/DD bölünme gününde sıçramaz. Örnek: 20.11.2026'da 8:1 bölünen bir hisse; Kasım başındaki 10-Q
    EPS'i 8'e bölünür, kapaktaki hisse sayısı 8 ile çarpılır.
    """
    if splits is None:
        return facts
    sp = splits.select(
        F.regexp_replace("ticker", r"\.", "-").alias("_sym"),
        F.col("execution_date").alias("_ex"),
        F.col("ratio").alias("_r"),
    ).where((F.col("_r") > 0) & (F.col("_ex") <= F.current_date()))
    # Çarpan yalnızca hisseye ve veriliş gününe bağlıdır. Satır numarasıyla eşleme güvenli değildi:
    # iki kol ayrı planlanınca aynı satır farklı numara alabiliyor (ADR-047)
    factor = (
        facts.select("ticker", "filed")
        .distinct()
        .join(sp, (F.col("ticker") == F.col("_sym")) & (F.col("_ex") > F.col("filed")))
        .groupBy("ticker", "filed")
        .agg(F.exp(F.sum(F.log("_r"))).alias("_k"))
    )
    k = F.coalesce(F.col("_k"), F.lit(1.0))
    return (
        facts.join(factor, ["ticker", "filed"], "left")
        .withColumn(
            "value",
            F.when(F.col("concept").isin(*US_PER_SHARE), F.col("value") / k)
            .when(F.col("concept").isin(*US_SHARE_COUNTS), F.col("value") * k)
            .otherwise(F.col("value")),
        )
        .drop("_k")
    )


US_GROWTH_ITEMS = ("revenue", "net_income")

# SEC iş kolu kodu (SIC), bağlayıcının kalem tablosuna eklediği satır (`edgar` taksonomisi)
US_SIC_CONCEPT = "StandardIndustrialClassification"
US_BLANK_CHECK = "Blank Check"
US_FUND_SECTOR = "Fund"
# SIC aralığı -> Wikipedia listelerindeki sektör adı (GICS). İlk uyan aralık geçerlidir: özel
# kodlar genişlerden önce gelir. Liste: sec.gov "Standard Industrial Classification (SIC) Code List".
# S&P 600'den rastgele 230 şirketin 198'inde (%86) gerçek sektörle aynı (24.12.2026).
US_SIC_SECTORS: tuple[tuple[int, int, str], ...] = (
    (6770, 6770, US_BLANK_CHECK),
    (9995, 9995, US_BLANK_CHECK),
    (100, 999, "Consumer Staples"),
    (1220, 1221, "Energy"),
    (1300, 1399, "Energy"),
    (1000, 1499, "Materials"),
    (1520, 1531, "Consumer Discretionary"),
    (1500, 1799, "Industrials"),
    (2000, 2199, "Consumer Staples"),
    (2200, 2399, "Consumer Discretionary"),
    (2450, 2459, "Consumer Discretionary"),
    (2400, 2499, "Materials"),
    (2500, 2599, "Consumer Discretionary"),
    (2600, 2699, "Materials"),
    (2700, 2799, "Communication Services"),
    (2833, 2836, "Health Care"),
    (2840, 2844, "Consumer Staples"),
    (2800, 2899, "Materials"),
    (2900, 2999, "Energy"),
    (3021, 3021, "Consumer Discretionary"),
    (3100, 3199, "Consumer Discretionary"),
    (3000, 3399, "Materials"),
    (3410, 3412, "Materials"),
    (3533, 3533, "Energy"),
    (3559, 3559, "Information Technology"),
    (3570, 3579, "Information Technology"),
    (3400, 3599, "Industrials"),
    (3630, 3639, "Consumer Discretionary"),
    (3651, 3652, "Consumer Discretionary"),
    (3661, 3679, "Information Technology"),
    (3600, 3699, "Industrials"),
    (3711, 3716, "Consumer Discretionary"),
    (3751, 3751, "Consumer Discretionary"),
    (3790, 3799, "Consumer Discretionary"),
    (3700, 3799, "Industrials"),
    (3812, 3812, "Industrials"),
    (3826, 3826, "Health Care"),
    (3841, 3851, "Health Care"),
    (3873, 3873, "Consumer Discretionary"),
    (3800, 3899, "Information Technology"),
    (3900, 3999, "Consumer Discretionary"),
    (4600, 4699, "Energy"),
    (4700, 4729, "Consumer Discretionary"),
    (4000, 4799, "Industrials"),
    (4800, 4899, "Communication Services"),
    (4922, 4922, "Energy"),
    (4950, 4959, "Industrials"),
    (4900, 4999, "Utilities"),
    (5010, 5029, "Consumer Discretionary"),
    (5045, 5045, "Information Technology"),
    (5047, 5047, "Health Care"),
    (5050, 5051, "Materials"),
    (5065, 5065, "Information Technology"),
    (5122, 5122, "Health Care"),
    (5140, 5159, "Consumer Staples"),
    (5160, 5169, "Materials"),
    (5170, 5172, "Energy"),
    (5180, 5189, "Consumer Staples"),
    (5000, 5199, "Industrials"),
    (5331, 5331, "Consumer Staples"),
    (5400, 5499, "Consumer Staples"),
    (5912, 5912, "Consumer Staples"),
    (5200, 5999, "Consumer Discretionary"),
    (6324, 6324, "Health Care"),
    (6500, 6599, "Real Estate"),
    (6798, 6798, "Real Estate"),
    (6792, 6792, "Energy"),
    (6795, 6795, "Materials"),
    (6000, 6799, "Financials"),
    (7000, 7299, "Consumer Discretionary"),
    (7310, 7319, "Communication Services"),
    (7370, 7370, "Communication Services"),
    (7371, 7379, "Information Technology"),
    (7500, 7599, "Consumer Discretionary"),
    (7300, 7699, "Industrials"),
    (7800, 7899, "Communication Services"),
    (7900, 7999, "Consumer Discretionary"),
    (8000, 8099, "Health Care"),
    (8200, 8399, "Consumer Discretionary"),
    (8731, 8734, "Health Care"),
    (8100, 8999, "Industrials"),
)


def us_sic_sector(sic: Column) -> Column:
    """SEC iş kolu kodundan sektör adı; bilinmeyen kodda boş."""
    out = None
    for lo, hi, name in US_SIC_SECTORS:
        cond = sic.between(lo, hi)
        out = F.when(cond, F.lit(name)) if out is None else out.when(cond, F.lit(name))
    return out


def _concept_priority(mapping: dict[str, list[str]]) -> DataFrame | list[tuple[str, str, int]]:
    return [
        (item, concept, i)
        for item, concepts in mapping.items()
        for i, concept in enumerate(concepts)
    ]


# Bir kalemin son değeri, şirketin en yeni döneminden en çok bu kadar eski olabilir. Şirket kalemi
# bırakmış ya da başka adla vermeye başlamışsa (Berkshire'ın hisse sayısı 2011'de, Coca-Cola
# Consolidated'ın hisse başı kârı 2019'da kalmış) yıllar önceki sayı bugünkü fiyatla kıyaslanmaz.
US_ITEM_STALE_DAYS = 400


def us_company_facts(facts: DataFrame) -> DataFrame:
    """Şirket başına tek satır: (cik, sic, currency, _newest, _lender).

    `_newest`: en yeni dönem sonu. `_lender`: faiz ve yatırım geliri sözleşme gelirinden büyük.
    Pencere yerine tek özet: sonuç küçük olduğu için kalemlere yayın birleşimiyle eklenir.
    """

    def last(value: str, by: str, when: Column) -> Column:
        return F.max_by(F.when(when, F.col(value)), F.when(when, F.col(by)))

    def last_year(names: tuple[str, ...]) -> Column:
        yearly = (F.col("unit") == "USD") & F.col("duration_days").between(350, 380)
        return last("value", "end", yearly & F.col("concept").isin(*names))

    # Kapaktaki hisse sayısı dönem sonundan haftalar sonrasının tarihini taşır, ölçü o değildir
    period_end = F.when(~F.col("concept").isin(*US_SHARE_COUNTS), F.col("end"))
    return facts.groupBy("cik").agg(
        last("value", "filed", F.col("concept") == US_SIC_CONCEPT).cast("int").alias("sic"),
        last("unit", "end", F.col("unit").rlike("^[A-Z]{3}$")).alias("currency"),
        F.max(period_end).alias("_newest"),
        F.coalesce(
            last_year(US_LENDING_REVENUE) > last_year(US_CONTRACT_REVENUE), F.lit(False)
        ).alias("_lender"),
    )


def us_fundamentals(facts: DataFrame, splits: DataFrame | None = None) -> DataFrame:
    """SEC XBRL'den TTM akış kalemleri ve son bilanço kalemleri (şirket başına tek satır).

    TTM = son yıllık + son YTD - önceki yılın aynı YTD'si (yalnızca bilinen 'filed' verisiyle).
    Bir yıl önceki TTM aynı yolla bir yıl geriden kurulur (önceki yıllık + önceki YTD - iki yıl
    önceki YTD); büyüme = TTM / bir yıl önceki TTM - 1. İki yıl önceki ara dönem bulunamazsa
    son mali yılın bir öncekine oranı kullanılır. Tutarlar nominal USD'dir. `sic`: SEC iş kolu
    kodu, `sic_sector`: ondan çıkan sektör; `currency`: raporun para birimi (dolar değilse tutarlar
    boştur).
    """
    spark = facts.sparkSession
    about = us_company_facts(facts)
    facts = split_adjust_facts(facts.where(F.col("unit").isin(*US_UNITS)), splits).join(
        F.broadcast(about.select("cik", "_newest", "_lender")), "cik"
    )
    current = F.coalesce(F.datediff("_newest", "end") <= US_ITEM_STALE_DAYS, F.lit(True))
    flow_map = spark.createDataFrame(
        _concept_priority(US_FLOW_CONCEPTS), "item string, concept string, prio int"
    )
    stock_map = spark.createDataFrame(
        _concept_priority(US_STOCK_CONCEPTS), "item string, concept string, prio int"
    )

    flows = facts.join(F.broadcast(flow_map), "concept").where(
        F.col("start").isNotNull()
        & ~(F.col("_lender") & F.col("concept").isin(*US_CONTRACT_REVENUE))
    )
    annual = flows.where(F.col("duration_days").between(350, 380) & current)
    w_a = Window.partitionBy("cik", "item").orderBy(
        F.col("end").desc(), "prio", F.col("filed").desc()
    )
    annual = (
        annual.withColumn("_rn", F.row_number().over(w_a))
        .where("_rn = 1")
        .select(
            "cik",
            "item",
            F.col("end").alias("a_end"),
            F.col("value").alias("a_val"),
            F.col("concept").alias("a_concept"),
        )
    )

    ytd = flows.where(F.col("form").startswith("10-Q") & F.col("duration_days").between(80, 290))
    w_y = Window.partitionBy("cik", "item").orderBy(
        F.col("end").desc(), F.col("duration_days").desc(), "prio"
    )
    ytd = (
        ytd.withColumn("_rn", F.row_number().over(w_y))
        .where("_rn = 1")
        .select(
            "cik",
            "item",
            "concept",
            F.col("end").alias("y_end"),
            F.col("duration_days").alias("y_dur"),
            F.col("value").alias("y_val"),
        )
    )

    prior = flows.select(
        "cik",
        "concept",
        F.col("end").alias("p_end"),
        F.col("duration_days").alias("p_dur"),
        F.col("value").alias("p_val"),
        "filed",
    )
    yp = ytd.join(prior, ["cik", "concept"]).where(
        (F.abs(F.datediff("p_end", F.add_months("y_end", -12))) <= 15)
        & (F.abs(F.col("p_dur") - F.col("y_dur")) <= 15)
    )
    w_p = Window.partitionBy("cik", "item").orderBy(F.col("filed").desc())
    yp = (
        yp.withColumn("_rn", F.row_number().over(w_p))
        .where("_rn = 1")
        .select("cik", "item", "y_end", "y_val", "p_val")
    )
    # İki yıl önceki aynı ara dönem ve bir önceki mali yıl: bir yıl önceki TTM için
    ypp = ytd.join(prior, ["cik", "concept"]).where(
        (F.abs(F.datediff("p_end", F.add_months("y_end", -24))) <= 15)
        & (F.abs(F.col("p_dur") - F.col("y_dur")) <= 15)
    )
    ypp = (
        ypp.withColumn("_rn", F.row_number().over(w_p))
        .where("_rn = 1")
        .select("cik", "item", F.col("p_val").alias("pp_val"))
    )
    pa = annual.join(prior.withColumnRenamed("concept", "a_concept"), ["cik", "a_concept"]).where(
        (F.abs(F.datediff("p_end", F.add_months("a_end", -12))) <= 15)
        & F.col("p_dur").between(350, 380)
    )
    pa = (
        pa.withColumn("_rn", F.row_number().over(w_p))
        .where("_rn = 1")
        .select("cik", "item", F.col("p_val").alias("pa_val"))
    )

    interim = F.col("y_end") > F.col("a_end")
    ttm = (
        annual.join(yp, ["cik", "item"], "left")
        .join(ypp, ["cik", "item"], "left")
        .join(pa, ["cik", "item"], "left")
        .withColumn(
            "ttm",
            F.when(interim, F.col("a_val") + F.col("y_val") - F.col("p_val")).otherwise(
                F.col("a_val")
            ),
        )
        .withColumn(
            "ttm_prior",
            F.when(interim, F.col("pa_val") + F.col("p_val") - F.col("pp_val")).otherwise(
                F.col("pa_val")
            ),
        )
        .withColumn(
            "growth",
            F.coalesce(
                F.when(F.col("ttm_prior") > 0, div("ttm", "ttm_prior") - 1),
                F.when(F.col("pa_val") > 0, div("a_val", "pa_val") - 1),
            ),
        )
    )
    flows_wide = (
        ttm.groupBy("cik")
        .pivot("item", list(US_FLOW_CONCEPTS))
        .agg(
            F.first("ttm").alias("ttm"),
            F.first("ttm_prior").alias("ttm_prior"),
            F.first("growth").alias("growth"),
        )
    )
    flows_wide = flows_wide.select(
        "cik",
        *[f"{c}_ttm" for c in US_FLOW_CONCEPTS],
        *[f"{c}_{kind}" for c in US_GROWTH_ITEMS for kind in ("ttm_prior", "growth")],
    )

    stocks = facts.join(F.broadcast(stock_map), "concept").where(F.col("start").isNull() & current)
    w_s = Window.partitionBy("cik", "item").orderBy(
        F.col("end").desc(), "prio", F.col("filed").desc()
    )
    stocks = stocks.withColumn("_rn", F.row_number().over(w_s)).where("_rn = 1")
    stocks_wide = stocks.groupBy("cik").pivot("item", list(US_STOCK_CONCEPTS)).agg(F.first("value"))
    tickers = facts.groupBy("cik").agg(
        F.first("ticker", ignorenulls=True).alias("ticker"),
        F.first("entity_name", ignorenulls=True).alias("entity_name"),
        F.max("filed").alias("last_filed"),
    )
    return (
        tickers.join(flows_wide, "cik", "left")
        .join(stocks_wide, "cik", "left")
        .join(about.select("cik", "sic", "currency"), "cik", "left")
        .withColumn("sic_sector", us_sic_sector(F.col("sic")))
    )


# ABD likidite süzgeci (ADR-040): son 20 işlem gününün ortalama işlem hacmi ve son kapanış
US_MIN_VALUE_USD = 5e6
US_MIN_CLOSE_USD = 1.0


def us_screen(
    features: DataFrame,
    fundamentals: DataFrame,
    universe: DataFrame,
    prices: DataFrame | None = None,
    min_value_usd: float = US_MIN_VALUE_USD,
    min_close_usd: float = US_MIN_CLOSE_USD,
    tickers: DataFrame | None = None,
) -> DataFrame:
    """Değer, kalite, büyüme, momentum ve risk skorlarıyla ABD taraması.

    Evren S&P 500, Nasdaq-100, izleme listesi ve Nasdaq dizinindeki diğer adi hisselerdir.
    Likit hisse: son 20 işlem gününün ortalama işlem hacmi en az `min_value_usd` ve son kapanış
    en az `min_close_usd`. Skorların yüzdelik sıraları ve `rank` yalnızca likitler arasında
    hesaplanır (BIST taramasıyla aynı düzen); likit olmayanlar "düşük likidite" uyarısı alır.
    Büyüme skoru son 12 ay satışlarının bir yıl öncesine oranından gelir (nominal USD).
    Fiyat tablosu verilirse son 12 ayın temettü verimi (`dividend_yield`) bilgi sütunu olarak
    eklenir; skorlara katılmaz. SEC sembol listesi (`tickers`) verilirse şirketin ikinci sınıf
    hissesi de (GOOG, LEN.B) aynı bilançoyu alır. Yatırım fonları ve birleşme şirketleri (SPAC)
    listede kalır ama kendi işleri olmadığı için not ve sıra almaz, ötekilerin sırasını da bozmaz.
    """
    feats = recent_only(features, "date")
    if prices is not None:
        dy = us_dividend_yield(prices).withColumnRenamed("symbol", "ticker")
        feats = feats.join(dy, "ticker", "left")
    uni = universe.groupBy("symbol").agg(
        F.first("name", ignorenulls=True).alias("name"),
        F.first("sector", ignorenulls=True).alias("sector"),
        F.collect_set("index_code").alias("indices"),
        *[
            (F.max(c) if c in universe.columns else F.lit(None).cast("boolean")).alias(c)
            for c in ("ads", "fund")
        ],
    )
    # SEC'in sembolü (BRK-B) ayrı tutulur; `ticker` fiyat tablosunun sembolüdür (BRK.B) ve SEC
    # verisi olmayan hissede de dolu kalır (site hisseyi bununla bulur)
    fund = us_fund_by_symbol(us_current_only(fundamentals), tickers)
    for col in ("sic_sector", "currency"):
        if col not in fund.columns:
            fund = fund.withColumn(col, F.lit(None).cast("string"))
    df = (
        feats.withColumnRenamed("ticker", "symbol")
        .join(uni, "symbol")
        .join(fund, "symbol", "left")
        .withColumn("ticker", F.col("symbol"))
        .withColumn("ads", F.coalesce("ads", F.lit(False)))
        .withColumn("fund", F.coalesce("fund", F.lit(False)))
        .withColumn(
            "sector",
            F.coalesce("sector", F.when(F.col("fund"), F.lit(US_FUND_SECTOR)), "sic_sector"),
        )
        # Birleşmesini tamamlayan şirketin kodu bir süre daha "birleşme şirketi" kalabiliyor
        .withColumn(
            "sector",
            F.when(
                (F.col("sector") != US_BLANK_CHECK)
                | ~F.coalesce(F.col("revenue_ttm") > 0, F.lit(False)),
                F.col("sector"),
            ),
        )
        .withColumn("shares_out", us_share_count())
        .withColumn(
            "_operating",
            ~F.col("fund") & F.coalesce(F.col("sector") != US_BLANK_CHECK, F.lit(True)),
        )
    )
    df = us_sec_checks(df)
    ok_sh, ok_ni = F.col("_shares_ok"), F.col("_earnings_ok")
    df = (
        df.withColumn("market_cap", F.when(ok_sh, F.col("close") * F.col("shares_out")))
        .withColumn(
            "pe",
            F.when(
                ok_sh & ok_ni & (F.col("eps_diluted_ttm") > 0),
                F.col("close") / F.col("eps_diluted_ttm"),
            ),
        )
        .withColumn("earnings_yield", F.when(ok_ni, div("net_income_ttm", "market_cap")))
        .withColumn("book_to_price", div("equity", "market_cap"))
        .withColumn("pb", F.when(F.col("equity") > 0, div("market_cap", "equity")))
        .withColumn(
            "fcf_yield", div(F.col("cfo_ttm") - F.coalesce("capex_ttm", F.lit(0)), "market_cap")
        )
        .withColumn(
            "roe",
            F.when(ok_ni & (F.col("equity") > 0), F.col("net_income_ttm") / F.col("equity")),
        )
        .withColumn(
            "op_margin",
            F.when(F.col("revenue_ttm") > 0, F.col("operating_income_ttm") / F.col("revenue_ttm")),
        )
        .withColumn(
            "debt_to_equity",
            F.when(
                F.col("equity") > 0,
                (F.coalesce("lt_debt", F.lit(0)) - F.coalesce("cash", F.lit(0))) / F.col("equity"),
            ),
        )
        .withColumn(
            "liquid",
            F.coalesce(
                (F.col("avg_value_20d") >= min_value_usd) & (F.col("close") >= min_close_usd),
                F.lit(False),
            ),
        )
    )
    df = us_outliers(df)
    p = ["liquid", "_operating"]
    df = rank_columns(
        df,
        "symbol",
        [
            "earnings_yield",
            "book_to_price",
            "fcf_yield",
            "roe",
            "op_margin",
            "debt_to_equity",
            "revenue_growth",
            "mom_12_1",
            "ret_6m",
            "vol_3m",
        ],
        p,
    )
    df = (
        df.withColumn(
            "value_score",
            (
                F.coalesce(F.col("_pr_earnings_yield"), F.lit(MISSING_SCORE))
                + F.coalesce(F.col("_pr_book_to_price"), F.lit(MISSING_SCORE))
                + F.coalesce(F.col("_pr_fcf_yield"), F.lit(MISSING_SCORE))
            )
            / 3,
        )
        .withColumn(
            "quality_score",
            (
                F.coalesce(F.col("_pr_roe"), F.lit(MISSING_SCORE))
                + F.coalesce(F.col("_pr_op_margin"), F.lit(MISSING_SCORE))
                + (1 - F.coalesce(F.col("_pr_debt_to_equity"), F.lit(MISSING_SCORE)))
            )
            / 3,
        )
        .withColumn("growth_score", F.coalesce(F.col("_pr_revenue_growth"), F.lit(MISSING_SCORE)))
        .withColumn(
            "momentum_score",
            (
                F.coalesce(F.col("_pr_mom_12_1"), F.lit(MISSING_SCORE))
                + F.coalesce(F.col("_pr_ret_6m"), F.lit(MISSING_SCORE))
            )
            / 2,
        )
        .withColumn("risk_score", 1 - F.coalesce(F.col("_pr_vol_3m"), F.lit(MISSING_SCORE)))
    )
    for part in ("value", "quality", "growth", "momentum", "risk"):
        df = df.withColumn(f"{part}_score", F.when(F.col("_operating"), F.col(f"{part}_score")))
    out = add_composite(
        df,
        "symbol",
        growth_reason="güçlü satış büyümesi",
        no_accounts=~us_has_accounts() & ~F.col("fund"),
    )
    out = out.withColumn(
        "warnings",
        F.concat_ws(
            ", ",
            F.array_compact(
                F.array(
                    F.when(F.col("warnings") != "", F.col("warnings")),
                    F.when(F.col("_sec_note") != "", F.col("_sec_note")),
                )
            ),
        ),
    )
    return out.drop(*[c for c in out.columns if c.startswith("_")])


# SEC verisinin kendi içinde tutarlılığı (ADR-041): hisse sayısı × EPS ≈ net kâr olmalı. Çok
# sınıflı şirketlerde EPS bir sınıfın (BRK: A hissesi), fiyat başka sınıfın (BRK.B) olabilir;
# bölünmesi işlenmemiş EPS ya da hisse sayısı da oranı bozar. Bu oran [1/3, 3] dışındaysa piyasa
# değerine ve F/K'ya dayanan oranlar boş kalır (skorda eksik veri gibi nötr).
US_SHARE_RATIO_MAX = 3.0
# Sitedeki karne bu notları tanır ve sade dille açıklar (web/app/plain.py `data_gaps`)
US_FUND_NOTE = "yatırım fonu"
US_SPAC_NOTE = "işi olmayan birleşme şirketi (SPAC)"
US_ADS_NOTE = "yabancı hisse sertifikası (ADR), oranı bilinmiyor"
US_SHARES_NOTE = "hisse sayısı bilinmiyor"
US_CURRENCY_NOTE = "dolar dışında raporluyor"


# En yeni rapora göre bu kadar eski kalan şirketin bilançosu güncel sayılmaz (20-F yılda bir gelir)
US_STALE_DAYS = 550


def us_current_only(fundamentals: DataFrame) -> DataFrame:
    """Rapor vermeyi bırakmış şirketler çıkar: yıllar önceki kârla bugünkü fiyat kıyaslanmasın."""
    newest = fundamentals.agg(F.max("last_filed").alias("_newest"))
    return (
        fundamentals.crossJoin(F.broadcast(newest))
        .where(F.datediff("_newest", "last_filed") <= US_STALE_DAYS)
        .drop("_newest")
    )


def us_fund_by_symbol(fundamentals: DataFrame, tickers: DataFrame | None) -> DataFrame:
    """Şirket başına tek satırı borsadaki her sembolüne dağıtır: sütunlar + (symbol, sec_ticker).

    Sembol birden çok şirkete bağlıysa (yeniden yapılanma) SEC'in güncel listesi geçerlidir.
    """
    dotted = F.regexp_replace("ticker", "-", ".").alias("symbol")
    links = fundamentals.select("cik", dotted, F.lit(1).alias("_prio"))
    if tickers is not None:
        links = links.unionByName(
            latest_snapshot(tickers).select("cik", dotted, F.lit(0).alias("_prio"))
        )
    known = fundamentals.select("cik").distinct()
    w = Window.partitionBy("symbol").orderBy("_prio", "cik")
    links = (
        links.join(known, "cik", "left_semi")
        .withColumn("_rn", F.row_number().over(w))
        .where("_rn = 1")
        .select("symbol", "cik")
    )
    return fundamentals.withColumnRenamed("ticker", "sec_ticker").join(links, "cik")


def us_has_accounts() -> Column:
    """Şirketin dolar cinsinden en az bir ana kalemi var mı?"""
    return F.coalesce("revenue_ttm", "net_income_ttm", "equity").isNotNull()


def us_share_count() -> Column:
    """Kapaktaki hisse sayısı; yoksa net kâr / hisse başı kâr.

    Birden çok hisse sınıfı olan şirketlerde (CATO, HOV) kapak sayısı sınıf kırılımıyla verilir ve
    `companyfacts`'te yer almaz. Hisse başı kâr iki basamağa yuvarlandığı için 0,10 $'ın altında
    bölme güvenilmez, sayı boş kalır.
    """
    implied = F.when(
        F.abs(F.col("eps_diluted_ttm")) >= 0.10,
        div("net_income_ttm", "eps_diluted_ttm"),
    )
    return F.coalesce(F.col("shares_out"), F.when(implied > 0, implied))


def us_sec_checks(df: DataFrame) -> DataFrame:
    """_shares_ok, _earnings_ok ve açıklama (_sec_note) sütunlarını ekler."""
    implied = F.when(
        (F.col("eps_diluted_ttm") != 0) & (F.abs(F.col("net_income_ttm")) > 0),
        F.col("net_income_ttm") / F.col("eps_diluted_ttm"),
    )
    ratio = div(F.col("shares_out"), implied)
    consistent = implied.isNull() | ratio.between(1 / US_SHARE_RATIO_MAX, US_SHARE_RATIO_MAX)
    shares_ok = (F.col("shares_out") > 0) & consistent & ~F.col("ads")
    # Kâr hasılatın iki katını aşamaz (çeyrek/yıllık karışması, ölçek hatası). Zarar aşabilir:
    # satışı yeni başlayan ilaç ve teknoloji şirketlerinde olağandır. Finans ve gayrimenkulde
    # satış kalemi yalnızca komisyon olabildiği için bakılmaz (ADR-047).
    earnings_ok = (
        F.col("net_income_ttm").isNull()
        | F.col("revenue_ttm").isNull()
        | (F.col("revenue_ttm") <= 0)
        | (F.col("net_income_ttm") <= 2 * F.col("revenue_ttm"))
        | F.coalesce(F.col("sector").isin("Financials", "Real Estate"), F.lit(False))
    )
    note = F.concat_ws(
        ", ",
        F.array_compact(
            F.array(
                F.when(
                    F.col("shares_out").isNotNull() & ~F.coalesce(consistent, F.lit(False)),
                    F.lit("SEC hisse sayısı/EPS tutarsız"),
                ),
                F.when(~earnings_ok, F.lit("SEC kâr verisi tutarsız")),
                F.when(F.col("fund"), F.lit(US_FUND_NOTE)),
                F.when(F.col("sector") == US_BLANK_CHECK, F.lit(US_SPAC_NOTE)),
                F.when(F.col("ads") & us_has_accounts(), F.lit(US_ADS_NOTE)),
                F.when(
                    us_has_accounts()
                    & F.col("shares_out").isNull()
                    & ~F.col("ads")
                    & ~F.coalesce(F.col("sector") == US_BLANK_CHECK, F.lit(False)),
                    F.lit(US_SHARES_NOTE),
                ),
                F.when(
                    ~us_has_accounts() & (F.col("currency") != "USD"),
                    F.concat(F.lit(US_CURRENCY_NOTE + " ("), F.col("currency"), F.lit(")")),
                ),
            )
        ),
    )
    return (
        df.withColumn("_shares_ok", F.coalesce(shares_ok, F.lit(False)))
        .withColumn("_earnings_ok", F.coalesce(earnings_ok, F.lit(True)))
        .withColumn("_sec_note", note)
    )


# Gerçekçi aralığın dışındaki oranlar veri hatası sayılır ve boş kalır (0 ya da uç değer
# yerine). F/K < 1 bir yılda piyasa değeri kadar kâr demektir; PD/DD < 0,05 ya da > 200,
# |ROE| > %500 genellikle sınıf, birim ya da bölünme hatasıdır.
US_BOUNDS = {
    "pe": (1.0, 1000.0),
    "earnings_yield": (-5.0, 1.0),
    "pb": (0.05, 200.0),
    "book_to_price": (-20.0, 20.0),
    "fcf_yield": (-5.0, 1.0),
    "roe": (-5.0, 5.0),
}


def us_outliers(df: DataFrame) -> DataFrame:
    for col, (lo, hi) in US_BOUNDS.items():
        df = df.withColumn(col, F.when(F.col(col).between(lo, hi), F.col(col)))
    return df


# ---------------------------------------------------------------- TSB kasko
def kasko_values(read: Reader) -> DataFrame:
    """Her ay için en son yayın (R1/R2/R3) tutulur."""
    df = drop_meta(latest(read("bronze.tsb_kasko_values"), ["release", "type_code", "model_year"]))
    df = df.withColumn("list_month", to_date_safe(F.substring("release", 1, 6), "yyyyMM"))
    df = df.withColumn("release_no", F.substring("release", 8, 2).try_cast("int"))
    w = Window.partitionBy("list_month").orderBy(F.col("release_no").desc())
    last = (
        df.select("list_month", "release_no").distinct().withColumn("_rn", F.row_number().over(w))
    )
    keep = last.where("_rn = 1").select("list_month", "release_no")
    return df.join(keep, ["list_month", "release_no"]).withColumn(
        "age_years", F.year("list_month") - F.col("model_year")
    )


def kasko_index(kasko: DataFrame) -> DataFrame:
    """Aynı model/model yılı için ardışık aylardaki ortalama log değişimden zincirlenmiş endeks."""
    w = Window.partitionBy("type_code", "model_year").orderBy("list_month")
    df = kasko.withColumn("_prev", F.lag("value_try").over(w)).withColumn(
        "_pm", F.lag("list_month").over(w)
    )
    df = df.where((F.months_between("list_month", "_pm") == 1) & (F.col("_prev") > 0))
    df = df.withColumn("lr", F.log(F.col("value_try") / F.col("_prev")))
    df = df.where(F.abs("lr") < 0.3)
    monthly = df.groupBy("list_month").agg(F.avg("lr").alias("lr"), F.count("*").alias("pairs"))
    cum = Window.orderBy("list_month").rowsBetween(Window.unboundedPreceding, 0)
    return monthly.withColumn("index_value", 100 * F.exp(F.sum("lr").over(cum)))


def kasko_models(kasko: DataFrame, cpi: DataFrame, fx: DataFrame) -> DataFrame:
    """Son ay: her model/model yılının 12 aylık nominal, reel (TÜFE) ve USD değişimi.

    TÜFE bir ay gecikmeli yayımlanır: reel değişimde TÜFE'nin mevcut son 12 aylık oranı kullanılır.
    """
    one = Window.partitionBy(F.lit(1))
    k = kasko.withColumn("last_month", F.max("list_month").over(one))
    now = k.where(F.col("list_month") == F.col("last_month"))
    ago = k.where(F.col("list_month") == F.add_months("last_month", -12)).select(
        "type_code", "model_year", F.col("value_try").alias("value_12m_ago")
    )

    tufe = (
        cpi.where(F.col("index_type") == "tufe")
        .select(F.trunc("date", "month").alias("m"), "index_level")
        .withColumn("_last", F.max("m").over(one))
    )
    c1 = tufe.where(F.col("m") == F.col("_last")).select(F.col("index_level").alias("c1"))
    c0 = tufe.where(F.col("m") == F.add_months("_last", -12)).select(
        F.col("index_level").alias("c0")
    )

    usd = month_end_values(fx.where(F.col("currency") == "USD"), "date", "mid", [])
    u = (
        usd.crossJoin(now.select("last_month").limit(1))
        .groupBy()
        .agg(
            F.max(F.when(F.col("month") == F.trunc("last_month", "month"), F.col("value"))).alias(
                "u1"
            ),
            F.max(
                F.when(
                    F.col("month") == F.add_months(F.trunc("last_month", "month"), -12),
                    F.col("value"),
                )
            ).alias("u0"),
        )
    )

    df = now.join(ago, ["type_code", "model_year"], "left").crossJoin(c1).crossJoin(c0).crossJoin(u)
    nominal = F.col("value_try") / F.col("value_12m_ago") - 1
    return (
        df.withColumn("chg_12m_nominal", nominal)
        .withColumn("chg_12m_real", (1 + nominal) / (F.col("c1") / F.col("c0")) - 1)
        .withColumn("chg_12m_usd", (1 + nominal) / (F.col("u1") / F.col("u0")) - 1)
        .drop("c0", "c1", "u0", "u1", "last_month")
    )


def kasko_brand_retention(models: DataFrame) -> DataFrame:
    """1-5 yaşındaki modellerde markaların 12 aylık reel değer değişimi (medyan)."""
    return (
        models.where(F.col("age_years").between(1, 5) & F.col("chg_12m_real").isNotNull())
        .groupBy("brand")
        .agg(
            F.percentile_approx("chg_12m_real", 0.5).alias("median_real_12m"),
            F.percentile_approx("chg_12m_usd", 0.5).alias("median_usd_12m"),
            F.percentile_approx("value_try", 0.5).alias("median_value_try"),
            F.count("*").alias("models"),
        )
        .where(F.col("models") >= 5)
    )


# ---------------------------------------------------------------- varlık sınıfları
def asset_monthly(parts: dict[str, DataFrame]) -> DataFrame:
    """Varlık sınıflarının ay sonu değerleri (TL). Girdi: ad -> (month, value) DataFrame."""
    frames = [df.select("month", F.lit(name).alias("asset"), "value") for name, df in parts.items()]
    out = frames[0]
    for f in frames[1:]:
        out = out.unionByName(f)
    return out.where(F.col("value") > 0)


def asset_returns(assets: DataFrame, cpi: DataFrame, usd: DataFrame) -> DataFrame:
    """Her varlık, ay ve vade için nominal TL, reel TL (TÜFE) ve USD getirisi."""
    spark = assets.sparkSession
    hz = spark.createDataFrame([(h,) for h in HORIZONS], "horizon int")
    cpi_m = cpi.where(F.col("index_type") == "tufe").select(
        F.trunc("date", "month").alias("month"), F.col("index_level").alias("cpi")
    )
    usd_m = usd.select("month", F.col("value").alias("usd"))
    a = assets.alias("a").crossJoin(hz)
    b = assets.select(
        F.col("asset").alias("b_asset"),
        F.col("month").alias("b_month"),
        F.col("value").alias("b_value"),
    )
    df = a.join(
        b,
        (F.col("asset") == F.col("b_asset"))
        & (F.col("b_month") == F.add_months("month", -F.col("horizon"))),
    )
    df = (
        df.join(cpi_m, "month", "left")
        .join(
            cpi_m.select(F.col("month").alias("b_month"), F.col("cpi").alias("b_cpi")),
            "b_month",
            "left",
        )
        .join(usd_m, "month", "left")
        .join(
            usd_m.select(F.col("month").alias("b_month"), F.col("usd").alias("b_usd")),
            "b_month",
            "left",
        )
    )
    nominal = F.col("value") / F.col("b_value") - 1
    return df.select(
        "asset",
        "month",
        "horizon",
        nominal.alias("nominal_try"),
        ((1 + nominal) / (F.col("cpi") / F.col("b_cpi")) - 1).alias("real_try"),
        ((1 + nominal) / (F.col("usd") / F.col("b_usd")) - 1).alias("usd"),
    )


def sdmx_period_start(col: str = "time_period") -> Column:
    """SDMX dönemi -> dönem başı tarihi: 2026-11, 2026-Q3, 2026-S1, 2026, 2026-11-30."""
    p = F.col(col)
    year = F.regexp_extract(p, r"^(\d{4})", 1)
    sub = F.regexp_extract(p, r"^\d{4}-[QS](\d)$", 1)
    span = F.when(p.rlike(r"^\d{4}-Q\d$"), F.lit(3)).when(p.rlike(r"^\d{4}-S\d$"), F.lit(6))
    y = F.when(year != "", year).cast("int")
    k = F.when(sub != "", sub).cast("int")
    return F.coalesce(
        to_date_safe(p, "yyyy-MM-dd"),
        to_date_safe(p, "yyyy-MM"),
        F.when(span.isNotNull() & k.isNotNull(), F.make_date(y, (k - 1) * span + 1, F.lit(1))),
        to_date_safe(year, "yyyy"),
    )


def tuik_series(data: DataFrame, flows: DataFrame) -> DataFrame:
    """TÜİK SDMX gözlemleri: son indirme, akış adı ve dönem başı tarihi."""
    df = drop_meta(latest(data, ["dataflow_id", "series_key", "time_period"]))
    names = latest_snapshot(flows).select("dataflow_id", "name_tr", "name_en").distinct()
    return df.join(names, "dataflow_id", "left").withColumn("period_start", sdmx_period_start())


# ---------------------------------------------------------------- konut (EVDS)
IL_NAMES = {
    "TR": "Türkiye",
    "ADANA": "Adana",
    "ADIYAMAN": "Adıyaman",
    "AFYONKARAHISAR": "Afyonkarahisar",
    "AGRI": "Ağrı",
    "AKSARAY": "Aksaray",
    "AMASYA": "Amasya",
    "ANKARA": "Ankara",
    "ANTALYA": "Antalya",
    "ARDAHAN": "Ardahan",
    "ARTVIN": "Artvin",
    "AYDIN": "Aydın",
    "BALIKESIR": "Balıkesir",
    "BARTIN": "Bartın",
    "BATMAN": "Batman",
    "BAYBURT": "Bayburt",
    "BILECIK": "Bilecik",
    "BINGOL": "Bingöl",
    "BITLIS": "Bitlis",
    "BOLU": "Bolu",
    "BURDUR": "Burdur",
    "BURSA": "Bursa",
    "CANAKKALE": "Çanakkale",
    "CANKIRI": "Çankırı",
    "CORUM": "Çorum",
    "DENIZLI": "Denizli",
    "DIYARBAKIR": "Diyarbakır",
    "DUZCE": "Düzce",
    "EDIRNE": "Edirne",
    "ELAZIG": "Elazığ",
    "ERZINCAN": "Erzincan",
    "ERZURUM": "Erzurum",
    "ESKISEHIR": "Eskişehir",
    "GAZIANTEP": "Gaziantep",
    "GIRESUN": "Giresun",
    "GUMUSHANE": "Gümüşhane",
    "HAKKARI": "Hakkari",
    "HATAY": "Hatay",
    "IGDIR": "Iğdır",
    "ISPARTA": "Isparta",
    "ISTANBUL": "İstanbul",
    "IZMIR": "İzmir",
    "KAHRAMANMARAS": "Kahramanmaraş",
    "KARABUK": "Karabük",
    "KARAMAN": "Karaman",
    "KARS": "Kars",
    "KASTAMONU": "Kastamonu",
    "KAYSERI": "Kayseri",
    "KILIS": "Kilis",
    "KIRIKKALE": "Kırıkkale",
    "KIRKLARELI": "Kırklareli",
    "KIRSEHIR": "Kırşehir",
    "KOCAELI": "Kocaeli",
    "KONYA": "Konya",
    "KUTAHYA": "Kütahya",
    "MALATYA": "Malatya",
    "MANISA": "Manisa",
    "MARDIN": "Mardin",
    "MERSIN": "Mersin",
    "MUGLA": "Muğla",
    "MUS": "Muş",
    "NEVSEHIR": "Nevşehir",
    "NIGDE": "Niğde",
    "ORDU": "Ordu",
    "OSMANIYE": "Osmaniye",
    "RIZE": "Rize",
    "SAKARYA": "Sakarya",
    "SAMSUN": "Samsun",
    "SANLIURFA": "Şanlıurfa",
    "SIIRT": "Siirt",
    "SINOP": "Sinop",
    "SIRNAK": "Şırnak",
    "SIVAS": "Sivas",
    "TEKIRDAG": "Tekirdağ",
    "TOKAT": "Tokat",
    "TRABZON": "Trabzon",
    "TUNCELI": "Tunceli",
    "USAK": "Uşak",
    "VAN": "Van",
    "YALOVA": "Yalova",
    "YOZGAT": "Yozgat",
    "ZONGULDAK": "Zonguldak",
}
# EVDS birim fiyat serilerindeki kısaltmalar -> il anahtarı
IL_ALIASES = {
    "AFYON": "AFYONKARAHISAR",
    "ANK": "ANKARA",
    "ANTEP": "GAZIANTEP",
    "IST": "ISTANBUL",
    "IZM": "IZMIR",
    "MARAS": "KAHRAMANMARAS",
    "URFA": "SANLIURFA",
}
KFE_REGIONS = {
    "TR": "Türkiye",
    "TR10": "İstanbul",
    "TR21": "Tekirdağ, Edirne, Kırklareli",
    "TR22": "Balıkesir, Çanakkale",
    "TR31": "İzmir",
    "TR32": "Aydın, Denizli, Muğla",
    "TR33": "Manisa, Afyonkarahisar, Kütahya, Uşak",
    "TR41": "Bursa, Eskişehir, Bilecik",
    "TR42": "Kocaeli, Sakarya, Düzce, Bolu, Yalova",
    "TR51": "Ankara",
    "TR52": "Konya, Karaman",
    "TR61": "Antalya, Isparta, Burdur",
    "TR62": "Adana, Mersin",
    "TR63": "Hatay, Kahramanmaraş, Osmaniye",
    "TR7": "Orta Anadolu",
    "TR8": "Batı Karadeniz",
    "TR9": "Doğu Karadeniz",
    "TRA": "Kuzeydoğu Anadolu",
    "TRB": "Ortadoğu Anadolu",
    "TRC": "Güneydoğu Anadolu",
}


def _map(d: dict[str, str]) -> Column:
    return F.create_map(*[F.lit(x) for kv in d.items() for x in kv])


def _deflators(cpi: DataFrame, fx: DataFrame) -> DataFrame:
    """Ay başı -> TÜFE endeksi ve ay sonu USD/TRY."""
    t = cpi.where(F.col("index_type") == "tufe").select(
        F.trunc("date", "month").alias("month"), F.col("index_level").alias("cpi")
    )
    u = month_end_values(fx.where(F.col("currency") == "USD"), "date", "mid", []).select(
        "month", F.col("value").alias("usdtry")
    )
    return t.join(u, "month", "full")


def _with_changes(
    df: DataFrame, keys: list[str], value: str, months: int, defl: DataFrame
) -> DataFrame:
    """`months` önceki değere göre nominal, reel (TÜFE) ve USD bazlı değişim."""
    d0 = defl.select(
        F.col("month").alias("_m0"), F.col("cpi").alias("_c0"), F.col("usdtry").alias("_u0")
    )
    d1 = defl.select(
        F.col("month").alias("_m1"), F.col("cpi").alias("_c1"), F.col("usdtry").alias("_u1")
    )
    prev = df.select(*keys, F.add_months("month", months).alias("month"), F.col(value).alias("_v0"))
    out = (
        df.join(prev, [*keys, "month"], "left")
        .join(d1, F.col("month") == F.col("_m1"), "left")
        .join(d0, F.add_months(F.col("month"), -months) == F.col("_m0"), "left")
    )
    nominal = div(value, "_v0") - 1
    return (
        out.withColumn(f"chg_{months}m_nominal", nominal)
        .withColumn(f"chg_{months}m_real", div(div(value, "_v0"), div("_c1", "_c0")) - 1)
        .withColumn(f"chg_{months}m_usd", div(div(value, "_v0"), div("_u1", "_u0")) - 1)
        .withColumn("usd_value", div(value, "_u1"))
        .drop("_v0", "_m0", "_c0", "_u0", "_m1", "_c1", "_u1")
    )


def housing_by_province(evds: DataFrame, cpi: DataFrame, fx: DataFrame) -> DataFrame:
    """İl bazında konut m² fiyatı, m² kirası, brüt kira getirisi ve 12 aylık değişimler (çeyreklik)."""
    key = F.regexp_extract("series_key", r"^TP_[A-Z]+_(.*)$", 1)
    key = F.coalesce(_map(IL_ALIASES)[key], key)
    base = evds.withColumn("il_key", key).withColumn("month", F.trunc("date", "month"))
    price = base.where(F.col("datagroup_code") == "bie_birimfiyat").select(
        "il_key", "month", F.col("value").alias("price_m2")
    )
    rent = base.where(F.col("datagroup_code") == "bie_bk").select(
        "il_key", "month", F.col("value").alias("rent_m2")
    )
    df = price.join(rent, ["il_key", "month"], "left")
    df = df.withColumn("il", F.coalesce(_map(IL_NAMES)[F.col("il_key")], F.col("il_key")))
    df = df.withColumn("gross_yield", div(F.col("rent_m2") * 12, "price_m2")).withColumn(
        "payback_years", div("price_m2", F.col("rent_m2") * 12)
    )
    return _with_changes(df, ["il_key"], "price_m2", 12, _deflators(cpi, fx))


def housing_price_index(evds: DataFrame, cpi: DataFrame, fx: DataFrame) -> DataFrame:
    """TCMB Konut Fiyat Endeksi: bölge bazında aylık, 12 aylık nominal/reel/USD değişim."""
    df = evds.where(F.col("datagroup_code") == "bie_kfe").select(
        F.regexp_extract("series_key", r"^TP_KFE_(.*)$", 1).alias("region_code"),
        F.trunc("date", "month").alias("month"),
        F.col("value").alias("kfe"),
    )
    df = df.withColumn(
        "region", F.coalesce(_map(KFE_REGIONS)[F.col("region_code")], F.col("region_code"))
    )
    return _with_changes(df, ["region_code"], "kfe", 12, _deflators(cpi, fx))


def latest_per(df: DataFrame, keys: list[str], order: str = "month") -> DataFrame:
    """Her anahtar için en son dönemin satırı."""
    w = Window.partitionBy(*keys).orderBy(F.col(order).desc())
    return df.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")


# ---------------------------------------------------------------- konut satışları (TÜİK)
SALES_FLOW = "DF_SATIS_SEKLI_DURUMU_ILILCE_V3"


def sdmx_dim(key: str, col: str = "dimensions") -> Column:
    """'A=1;REF_AREA=TR100;...' içinden bir boyutun kodu."""
    return F.regexp_extract(F.col(col), rf"(?:^|;){key}=([^;]*)", 1)


def housing_sales(tuik: DataFrame, codes: DataFrame) -> DataFrame:
    """İl bazında aylık konut satışları: toplam, ipotekli, ilk el, ikinci el; 12 aylık toplam ve değişim."""
    df = (
        tuik.where(F.col("dataflow_id") == SALES_FLOW)
        .where((sdmx_dim("FREQ") == "M") & (sdmx_dim("INDICATOR") == "MII_KSS"))
        .withColumn("area_code", sdmx_dim("REF_AREA"))
        .withColumn("sale", sdmx_dim("SATIS_TURU"))
        .withColumn("view", sdmx_dim("KONUT_ISYERI_GSTERGE"))
        .withColumn("month", F.col("period_start"))
    )
    pick = lambda view, sale, name: F.max(  # noqa: E731
        F.when((F.col("view") == view) & (F.col("sale") == sale), F.col("value"))
    ).alias(name)
    wide = df.groupBy("area_code", "month").agg(
        F.coalesce(pick("2", "_T", "_a"), pick("3", "_T", "_b")).alias("sales"),
        pick("2", "1", "mortgage_sales"),
        pick("3", "2", "first_hand_sales"),
        pick("3", "3", "second_hand_sales"),
    )
    names = (
        codes.where(F.col("dimension_id") == "REF_AREA")
        .groupBy(F.col("code_id").alias("area_code"))
        .agg(F.first("name_tr", ignorenulls=True).alias("area"))
    )
    w12 = Window.partitionBy("area_code").orderBy("month").rowsBetween(-11, 0)
    w = Window.partitionBy("area_code").orderBy("month")
    out = (
        wide.join(names, "area_code", "left")
        .withColumn("area", F.coalesce("area", "area_code"))
        .withColumn("sales_12m", F.sum("sales").over(w12))
        .withColumn("mortgage_12m", F.sum("mortgage_sales").over(w12))
        .withColumn("first_hand_12m", F.sum("first_hand_sales").over(w12))
        .withColumn("_months", F.count("sales").over(w12))
    )
    return (
        out.withColumn("sales_12m_prev", F.lag("sales_12m", 12).over(w))
        .withColumn("sales_yoy", div("sales", F.lag("sales", 12).over(w)) - 1)
        .withColumn("sales_12m_chg", div("sales_12m", "sales_12m_prev") - 1)
        .withColumn("mortgage_share_12m", div("mortgage_12m", "sales_12m"))
        .withColumn("first_hand_share_12m", div("first_hand_12m", "sales_12m"))
        .withColumn("sales_12m", F.when(F.col("_months") == 12, F.col("sales_12m")))
        .drop("_months")
    )


def kap_disclosures(df: DataFrame) -> DataFrame:
    """KAP bildirimleri, her ilgili hisse için bir satır."""
    d = drop_meta(latest(df, ["disclosure_index"]))
    return d.withColumn(
        "symbol", F.explode(F.split(F.regexp_replace("stock_codes", r"\s", ""), ","))
    ).where(F.col("symbol") != "")


def kap_report_dates(df: DataFrame) -> DataFrame:
    """Finansal rapor takvimi, her ilgili hisse için bir satır (içerik yok, ADR-043).

    Aynı dönem için birden çok bildirim olabilir (tablolar ayrı ayrı, konsolide ve solo, düzeltme):
    hepsi durur, `first_publish_ts` o hissenin o dönemi ilk yayımladığı andır.
    """
    d = kap_disclosures(df).where(F.col("publish_ts").isNotNull())
    w = Window.partitionBy("symbol", "year", "period")
    return d.withColumn("first_publish_ts", F.min("publish_ts").over(w))


def sec_filings(df: DataFrame) -> DataFrame:
    return drop_meta(latest(df, ["accession", "ticker"]))
