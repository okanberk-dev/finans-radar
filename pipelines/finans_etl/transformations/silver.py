"""Silver: tekilleştirilmiş, tipli, düzeltilmiş tablolar."""

import finans_logic as L
from pipeline_env import has, read, table
from pyspark import pipelines as dp


def mv(name: str, comment: str):
    return dp.materialized_view(name=table(f"silver.{name}"), comment=comment)


if has(("bist", "equity_daily")):

    @mv("bist_equity_daily", "BIST hisse gün sonu fiyatları, kurumsal işlem düzeltmeli kapanış")
    def bist_equity_daily():
        return L.bist_equity_daily(read)

    @mv("bist100_ew_index", "BIST 100 üyelerinin eşit ağırlıklı vekil endeksi (2016'dan)")
    def bist100_ew_index():
        return L.bist100_ew_index(read("silver.bist_equity_daily"))


if has(("bist", "indices_daily")):

    @mv("bist_indices_daily", "BIST endeks kapanışları (fiyat ve getiri)")
    def bist_indices_daily():
        return L.bist_indices_daily(read)


if has(("bist", "index_members")):

    @mv("bist_index_members", "Endeks bileşenleri")
    def bist_index_members():
        return L.bist_index_members(read)


if has(("bist", "gold_daily")):

    @mv("gold_prices_daily", "Altın: TL/gram, TL/kg ve USD/ons (Kıymetli Madenler Piyasası)")
    def gold_prices_daily():
        return L.gold_prices_daily(read)


if has(("bist", "tlref_index")):

    @mv("tlref_index", "BIST TLREF endeksi (gecelik TL getirisi)")
    def tlref_index():
        return L.tlref_index(read)


if has(("tcmb", "fx_daily")):

    @mv("fx_daily", "TCMB gösterge kurları (orta kur)")
    def fx_daily():
        return L.fx_daily(read)


if has(("tcmb", "inflation_monthly")):

    @mv("cpi_monthly", "TÜFE ve Yİ-ÜFE: aylık değişim ve zincirlenmiş endeks")
    def cpi_monthly():
        fred = L.fred_series(read) if has(("fred", "series")) else None
        return L.cpi_monthly(read, fred)


if has(("tcmb", "policy_rates")):

    @mv("policy_rates", "TCMB politika, gecelik ve geç likidite faizleri")
    def policy_rates():
        return L.policy_rates(read)


if has(("fred", "series")):

    @mv("fred_series", "FRED serileri")
    def fred_series():
        return L.fred_series(read)


if has(("evds", "datagroups")):

    @mv("evds_series", "EVDS serileri (konut, kira, faiz)")
    def evds_series():
        return L.evds_series(read)


if has(("kap", "financial_reports")):

    @mv("kap_financial_items", "KAP finansal raporlarından standart kalemler")
    def kap_financial_items():
        return L.kap_financial_items(read)

    @mv("kap_fundamentals", "Rapor başına temel veriler (bilanço, YTD, yıllıklandırılmış)")
    def kap_fundamentals():
        return L.kap_fundamentals(read("silver.kap_financial_items"))


if has(("tsb", "kasko_values")):

    @mv("kasko_values", "TSB kasko değerleri (her ayın son yayını)")
    def kasko_values():
        return L.kasko_values(read)


if has(("wikipedia", "us_universe")):

    @mv(
        "us_universe",
        "ABD evreni: S&P 500, Nasdaq-100, izleme listesi ve Nasdaq dizinindeki diğer adi hisseler",
    )
    def us_universe():
        listings = read("silver.us_listings") if has(("nasdaqtrader", "us_listings")) else None
        types = read("bronze.massive_us_tickers") if has(("massive", "us_tickers")) else None
        return L.us_universe(read, listings, types)


if has(("sec", "companyfacts")):

    @mv("sec_facts", "SEC XBRL kalemleri (filed tarihli)")
    def sec_facts():
        return L.sec_facts(read)


HAS_US_PX = has(("massive", "us_daily")) or has(("tiingo", "us_history"))
HAS_US_SPLITS = has(("massive", "us_splits")) or has(("tiingo", "us_history"))

if HAS_US_SPLITS:

    @mv(
        "us_splits",
        "ABD bölünme olayları (Tiingo dönemi Tiingo, sonrası Massive); ratio = yeni/eski",
    )
    def us_splits():
        return L.us_split_events(
            read("bronze.massive_us_splits") if has(("massive", "us_splits")) else None,
            read("bronze.tiingo_us_history") if has(("tiingo", "us_history")) else None,
        )


if HAS_US_PX:

    @mv(
        "us_prices_daily",
        "ABD hisse fiyatları (Massive + Tiingo, evren içi, bölünme ve temettü düzeltmeli)",
    )
    def us_prices_daily():
        massive = read("bronze.massive_us_daily") if has(("massive", "us_daily")) else None
        tiingo = read("bronze.tiingo_us_history") if has(("tiingo", "us_history")) else None
        universe = read("silver.us_universe") if has(("wikipedia", "us_universe")) else None
        splits = read("silver.us_splits") if HAS_US_SPLITS else None
        dividends = L.us_dividend_events(
            read("bronze.massive_us_dividends") if has(("massive", "us_dividends")) else None,
            tiingo,
        )
        return L.us_prices(L.us_prices_raw(massive, tiingo, universe), universe, splits, dividends)


if has(("nasdaqtrader", "us_listings")):

    @mv("us_listings", "ABD'de işlem gören tüm hisse ve ETF'ler (son anlık görüntü)")
    def us_listings():
        return L.latest_snapshot(read("bronze.nasdaqtrader_us_listings"))


if has(("wikipedia", "de_universe")):

    @mv("de_universe", "Almanya: DAX, MDAX, SDAX bileşenleri (son anlık görüntü)")
    def de_universe():
        return L.latest_snapshot(read("bronze.wikipedia_de_universe"))


if has(("wikipedia", "dax_annual")):

    @mv("dax_annual", "DAX yıllık kapanışları (1950'den beri)")
    def dax_annual():
        return L.latest_snapshot(read("bronze.wikipedia_dax_annual"))


if has(("tuik", "housing")):

    @mv("tuik_housing", "TÜİK konut, kira, yapı izni ve inşaat serileri (uzun biçim)")
    def tuik_housing():
        return L.tuik_series(read("bronze.tuik_housing"), read("bronze.tuik_dataflows"))


if has(("tuik", "vehicles")):

    @mv("tuik_vehicles", "TÜİK motorlu taşıt kayıtları ve devirleri (marka, model yılı, il)")
    def tuik_vehicles():
        return L.tuik_series(read("bronze.tuik_vehicles"), read("bronze.tuik_dataflows"))


if has(("tuik", "codelists")):

    @mv("tuik_codes", "TÜİK boyut kodlarının adları (il/ilçe, satış türü, marka...)")
    def tuik_codes():
        return L.drop_meta(
            L.latest(read("bronze.tuik_codelists"), ["dsd_id", "dimension_id", "code_id"])
        )


if has(("kap", "disclosures")):

    @mv("kap_disclosures", "KAP şirket bildirimleri (haber akışı), hisse başına satır")
    def kap_disclosures():
        return L.kap_disclosures(read("bronze.kap_disclosures"))


if has(("kap", "report_dates")):

    @mv("kap_report_dates", "KAP finansal rapor takvimi: hisse, dönem ve yayım zamanı")
    def kap_report_dates():
        return L.kap_report_dates(read("bronze.kap_report_dates"))


if has(("sec", "filings")):

    @mv("sec_filings", "ABD şirketlerinin önemli SEC başvuruları (8-K, 10-K, 10-Q)")
    def sec_filings():
        return L.sec_filings(read("bronze.sec_filings"))
