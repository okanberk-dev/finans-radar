"""Grafiklerde gösterilen kriz ve şok dönemleri.

Pencereler yaklaşıktır: başlangıç şokun ilk günü (ya da piyasa zirvesi), bitiş ilgili piyasa
dibinin ya da politika yanıtının günüdür. Bölge: TR (Türkiye), US (ABD), G (küresel).
"""

from __future__ import annotations

from datetime import date

# (başlangıç, bitiş, ad, bölge, açıklama)
CRISES: list[tuple[date, date, str, str, str]] = [
    (
        date(1973, 10, 17),
        date(1974, 10, 3),
        "Petrol krizi",
        "G",
        "OPEC ambargosu ve 1973-74 ayı piyasası",
    ),
    (
        date(1987, 10, 13),
        date(1987, 12, 4),
        "Kara Pazartesi",
        "US",
        "19 Ekim 1987 çöküşü ve sonrasındaki dip",
    ),
    (
        date(1990, 7, 16),
        date(1990, 10, 11),
        "Körfez Savaşı",
        "G",
        "Irak'ın Kuveyt'i işgali, petrol şoku",
    ),
    (
        date(1998, 7, 17),
        date(1998, 10, 8),
        "Rusya ve LTCM",
        "G",
        "Rusya'nın borç temerrüdü, LTCM fonunun çöküşü",
    ),
    (date(1999, 8, 17), date(1999, 9, 17), "Marmara depremi", "TR", "17 Ağustos 1999 depremi"),
    (
        date(2000, 3, 10),
        date(2002, 10, 9),
        "Dot-com çöküşü",
        "US",
        "Nasdaq zirvesinden S&P 500 dibine",
    ),
    (
        date(2000, 11, 20),
        date(2000, 12, 6),
        "Kasım 2000 krizi",
        "TR",
        "Bankacılık likidite krizi, IMF desteği",
    ),
    (
        date(2001, 2, 19),
        date(2001, 3, 31),
        "Şubat 2001 krizi",
        "TR",
        "MGK tartışması, kurun serbest bırakılması",
    ),
    (
        date(2001, 9, 11),
        date(2001, 9, 21),
        "11 Eylül",
        "G",
        "Saldırılar, ABD borsalarının kapanması",
    ),
    (
        date(2006, 5, 11),
        date(2006, 6, 13),
        "2006 gelişen piyasa satışı",
        "TR",
        "Küresel faiz artışı beklentisiyle gelişen piyasalardan çıkış",
    ),
    (
        date(2008, 9, 15),
        date(2009, 3, 9),
        "Küresel finans krizi",
        "G",
        "Lehman Brothers iflasından piyasa dibine",
    ),
    (date(2010, 4, 23), date(2010, 7, 2), "Avro borç krizi", "G", "Yunanistan'ın kurtarma talebi"),
    (
        date(2011, 8, 5),
        date(2011, 10, 3),
        "ABD not indirimi",
        "G",
        "S&P'nin ABD notunu indirmesi, Avro krizi",
    ),
    (
        date(2013, 5, 22),
        date(2013, 6, 24),
        "Fed sinyali ve Gezi",
        "TR",
        "Tahvil alımlarının azaltılacağı sinyali, Gezi protestoları",
    ),
    (
        date(2013, 12, 17),
        date(2014, 1, 31),
        "17-25 Aralık ve Ocak 2014",
        "TR",
        "Yolsuzluk operasyonları, Merkez Bankası'nın acil faiz artışı",
    ),
    (
        date(2015, 8, 11),
        date(2015, 8, 24),
        "Çin devalüasyonu",
        "G",
        "Yuanın devalüasyonu, 24 Ağustos ani düşüşü",
    ),
    (date(2016, 7, 15), date(2016, 7, 29), "Darbe girişimi", "TR", "15 Temmuz darbe girişimi"),
    (
        date(2018, 8, 10),
        date(2018, 9, 13),
        "2018 kur krizi",
        "TR",
        "TL'deki çöküş, Merkez Bankası'nın %24'e faiz artışı",
    ),
    (
        date(2018, 9, 20),
        date(2018, 12, 24),
        "2018 son çeyrek satışı",
        "US",
        "Fed faiz artışları ve ticaret savaşı",
    ),
    (
        date(2020, 2, 20),
        date(2020, 3, 23),
        "COVID-19 çöküşü",
        "G",
        "Salgın şoku, küresel piyasa dibi",
    ),
    (
        date(2021, 11, 18),
        date(2021, 12, 20),
        "Aralık 2021 TL krizi",
        "TR",
        "Faiz indirimleri, kur korumalı mevduatın duyurulması",
    ),
    (
        date(2022, 1, 3),
        date(2022, 10, 12),
        "2022 Fed sıkılaşması",
        "US",
        "Enflasyonla mücadelede hızlı faiz artışları",
    ),
    (
        date(2022, 2, 24),
        date(2022, 3, 8),
        "Ukrayna işgali",
        "G",
        "Rusya'nın Ukrayna'yı işgali, emtia şoku",
    ),
    (
        date(2023, 2, 6),
        date(2023, 2, 15),
        "Kahramanmaraş depremleri",
        "TR",
        "6 Şubat depremleri; borsa 8-14 Şubat kapalı",
    ),
    (
        date(2023, 3, 9),
        date(2023, 3, 17),
        "ABD bölgesel banka krizi",
        "US",
        "Silicon Valley Bank'ın çöküşü",
    ),
    (
        date(2025, 3, 19),
        date(2025, 4, 7),
        "Mart 2025 şoku",
        "TR",
        "İstanbul Büyükşehir Belediye Başkanı'nın gözaltısı, sert satış",
    ),
    (
        date(2025, 4, 2),
        date(2025, 4, 8),
        "ABD gümrük tarifeleri",
        "G",
        "Kapsamlı tarifelerin açıklanması ve piyasa dibi",
    ),
]


def for_market(market: str) -> list[dict]:
    """BIST: Türkiye + küresel; ABD: ABD + küresel."""
    keep = {"bist": {"TR", "G"}, "abd": {"US", "G"}}.get(market, {"TR", "US", "G"})
    return [
        {"start": s, "end": e, "name": n, "region": r, "note": d}
        for s, e, n, r, d in CRISES
        if r in keep
    ]


def all_crises() -> list[dict]:
    return [{"start": s, "end": e, "name": n, "region": r, "note": d} for s, e, n, r, d in CRISES]
