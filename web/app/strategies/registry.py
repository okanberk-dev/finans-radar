"""Ön kayıtlı stratejiler ve test ayarları (ADR-042).

Buradaki stratejiler, parametreler ve "işe yarıyor mu?" kuralı gerçek veride hiçbir sonuç
görülmeden sabitlendi. Bir değer değişirse ADR-042'e "Değişiklik" olarak yazılır ve deneme sayısı
(Deflated Sharpe'taki N) büyür; sonuca bakarak parametre aramak geçmiş testi anlamsızlaştırır.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date

# ----------------------------------------------------------------- test ayarları
START = date(2005, 1, 1)  # değerlendirme ızgarasının başlangıcı
WARMUP = date(2003, 1, 1)  # göstergeler bu günden itibaren ısınır
HOLDOUT = date(2024, 1, 1)  # bu gün ve sonrası test dönemi (seçimde kullanılmaz)
HORIZONS = (5, 15, 21)  # girişten sonra işlem günü
PRIMARY_H = 15  # Sharpe, düşüş, Deflated Sharpe ve PBO bu ufukta (adımla örtüşmez)
LAG = 1  # sinyal t kapanışında, işlem t+1 kapanışında
RECENT_YEARS = 5  # kartta gösterilen karne dönemi
STEP_DAYS = int(os.environ.get("STRATEGY_STEP_DAYS", "15") or 15)
# Temel veriye dayalı stratejiler (kârlılık): SEC/KAP ve bölünme düzeltmeleri (#6, ADR-041)
# birleştiği için varsayılan açık; "0" ile kapatılabilir (ADR-042 Değişiklik 1).
FUNDAMENTALS = os.environ.get("STRATEGY_FUNDAMENTALS", "1").strip() not in ("0", "false", "hayir")

QUINTILE = 0.2  # kesitsel stratejilerde AL en üst, SAT en alt %20
STALE_REPORT_DAYS = 460
PEAD_ACTIVE_DAYS = 60
PEAD_VOL_DAYS = 60
PEAD_Z = 1.0
RSI_N = 14
RSI_LOW, RSI_HIGH = 30.0, 70.0
LLM_HOLD_DAYS = 5
LLM_THRESHOLD = 0.5

# Yayın kuralı (birincil ufuk, seçim dönemi; test dönemi doğrulama)
RULE_T = 2.0
RULE_DSR = 0.95
WEAK_T = 1.0
MIN_DATES = 36
MIN_SIGNALS = 200
PBO_PARTS = 16


@dataclass(frozen=True)
class Market:
    key: str  # bist | abd
    label: str
    table: str
    col: str  # sembol sütunu
    value: str  # işlem hacmi sütunu
    bench: str
    bench_label: str
    top: int  # evren büyüklüğü
    liq_days: int  # likidite ortalaması (işlem günü)
    min_price: float
    cost: float  # tek yön (komisyon + yarım spread)
    tz: str
    close_hour: int
    currency: str


MARKETS: dict[str, Market] = {
    "bist": Market(
        "bist",
        "BIST",
        "bist_prices",
        "symbol",
        "traded_value",
        "bist_ew",
        "en likit 100 BIST hissesinin eşit ağırlıklı sepeti",
        100,
        63,
        0.0,
        0.002,
        "Europe/Istanbul",
        18,
        "TL",
    ),
    "abd": Market(
        "abd",
        "ABD",
        "us_prices",
        "ticker",
        "value_traded",
        "us_ew",
        "en likit 500 ABD hissesinin eşit ağırlıklı sepeti",
        500,
        20,
        1.0,
        0.001,
        "America/New_York",
        16,
        "USD",
    ),
}


@dataclass(frozen=True)
class Strategy:
    key: str
    name: str
    short: str  # kartta
    rule: str  # tek cümle kural
    al: str
    sat: str
    family: str  # trend | kesitsel | olay | temel | karşılaştırma | haber
    source: str
    evidence: str  # literatürde kanıtın gücü (kısa)
    backtest: bool = True
    fundamentals: bool = False
    markets: tuple[str, ...] = ("bist", "abd")


STRATEGIES: dict[str, Strategy] = {
    s.key: s
    for s in (
        Strategy(
            "trend",
            "Trend (200 gün + 3 ay)",
            "Trend",
            "Fiyat 200 günlük ortalamanın üstünde ve son 3 ay artıdaysa AL, ikisi de tersiyse SAT.",
            "fiyat 200 günlük ortalamanın üstünde ve 3 aylık getiri artı",
            "fiyat 200 günlük ortalamanın altında ve 3 aylık getiri eksi",
            "trend",
            "Faber 2007 (10 aylık ortalama); sitenin portföy tarama sinyali (ADR-036)",
            "Endekslerde ve varlık sınıflarında düşüşleri sınırladığı gösterilmiş; tek hisse "
            "düzeyinde kanıt daha zayıf.",
        ),
        Strategy(
            "tsmom",
            "Zaman serisi momentumu (12 ay)",
            "12 ay momentum",
            "Son 12 ayın getirisi aynı dönemin risksiz faizini geçtiyse AL, geçmediyse SAT.",
            "12 aylık getiri risksiz faizin üstünde",
            "12 aylık getiri risksiz faizin altında",
            "trend",
            "Moskowitz, Ooi, Pedersen 2012; eleştiri: Huang, Li, Wang, Zhou 2020",
            "Vadeli piyasalarda güçlü; tek tek varlıkların kendi geçmişiyle tahmin gücü "
            "tartışmalı.",
        ),
        Strategy(
            "momentum",
            "Momentum 12-1, oynaklığa göre",
            "Momentum",
            "Son 12 ayın (son ay hariç) getirisi oynaklığa bölünür; evrenin en iyi %20'si AL, "
            "en kötü %20'si SAT.",
            "riskine göre son 12 ayın en çok yükselenleri arasında",
            "riskine göre son 12 ayın en çok düşenleri arasında",
            "kesitsel",
            "Jegadeesh, Titman 1993; Barroso, Santa-Clara 2015; Baltussen ve ark. 2025",
            "En çok sınanmış etkilerden; ani çöküşleri (momentum crash) var, yayından sonra "
            "zayıfladı.",
        ),
        Strategy(
            "dusuk_oynaklik",
            "Düşük oynaklık",
            "Düşük oynaklık",
            "Son bir yılda en az oynayan %20 AL, en çok oynayan %20 SAT.",
            "son bir yılın en sakin hisseleri arasında",
            "son bir yılın en oynak hisseleri arasında",
            "kesitsel",
            "Ang ve ark. 2006; Blitz, van Vliet 2007; Frazzini, Pedersen 2014",
            "Riske göre getiride kalıcı; ham getiride yükselen piyasada geride kalabilir.",
        ),
        Strategy(
            "karlilik",
            "Kârlılık (brüt kâr / varlıklar)",
            "Kârlılık",
            "Yayımlanmış son bilançoda brüt kârı varlıklarına göre en yüksek %20 AL, en düşük "
            "%20 SAT.",
            "brüt kârı varlıklarına göre en yüksek şirketler arasında",
            "brüt kârı varlıklarına göre en düşük şirketler arasında",
            "temel",
            "Novy-Marx 2013",
            "Kalite etkisinin en sade ölçüsü; değerle birlikte güçlü.",
            fundamentals=True,
        ),
        Strategy(
            "bilanco_kaymasi",
            "Bilanço sonrası kayma",
            "Bilanço tepkisi",
            "Bilanço açıklamasına fiyatın tepkisi oynaklığına göre güçlü olumluysa 60 işlem günü "
            "AL, güçlü olumsuzsa SAT.",
            "son bilançoya güçlü olumlu tepki verdi (60 gün geçerli)",
            "son bilançoya güçlü olumsuz tepki verdi (60 gün geçerli)",
            "olay",
            "Ball, Brown 1968; Bernard, Thomas 1989; Chan, Jegadeesh, Lakonishok 1996; "
            "Brandt ve ark. (SSRN); BIST: Ahlatcıoğlu, Okay 2021",
            "Klasik etki; ABD büyük hisselerinde son yıllarda büyük ölçüde kayboldu.",
        ),
        Strategy(
            "rsi",
            "RSI(14) 30/70",
            "RSI",
            "14 günlük RSI 30'un altındaysa AL (aşırı satım), 70'in üstündeyse SAT (aşırı alım).",
            "RSI 30'un altında (aşırı satım)",
            "RSI 70'in üstünde (aşırı alım)",
            "karşılaştırma",
            "Wilder 1978",
            "Kanıtı zayıf; maliyet sonrası işe yaramadığını gösteren çalışmalar çok. "
            "Karşılaştırma için.",
        ),
        Strategy(
            "haber_llm",
            "Haber puanı (Claude)",
            "Haber puanı",
            "Şirketin ABD sermaye piyasası kurumuna yaptığı yeni bildirim (SEC 8-K) Claude ile "
            "-1..+1 puanlanır; +0,5 ve üstü 5 işlem günü AL, -0,5 ve altı SAT.",
            "son haberi olumlu puanlandı",
            "son haberi olumsuz puanlandı",
            "haber",
            "Lopez-Lira, Tang; Glasserman, Lin (geleceği görme yanlılığı)",
            "Model geçmişi bildiği için geçmişte test edilemez; yalnızca ileriye dönük kayıt.",
            backtest=False,
            markets=("abd",),  # Claude yalnızca ABD hisselerine bakar (ADR-040 Değişiklik 3)
        ),
    )
}

BACKTESTED = tuple(k for k, s in STRATEGIES.items() if s.backtest)
SIGNALS = ("AL", "SAT", "BEKLE")
TONES = {"AL": "pos", "SAT": "neg", "BEKLE": ""}  # sitenin .pf-verdict sınıfları

STATUS = {
    "kanit": ("Kanıt var", "pos"),
    "zayif": ("Kanıt zayıf", "warn"),
    "yaramadi": ("İşe yaramadı", "neg"),
    "yetersiz": ("Yetersiz veri", ""),
    "beklemede": ("Temel veri bekleniyor", ""),
    "veri_yok": ("Veri yok", ""),
    "ileriye": ("Yalnızca ileriye dönük", ""),
}


def enabled(key: str, market: str) -> bool:
    s = STRATEGIES[key]
    if market not in s.markets:
        return False
    return not (s.fundamentals and not FUNDAMENTALS)
