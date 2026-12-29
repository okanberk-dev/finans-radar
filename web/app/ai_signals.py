"""Claude ile tarama sinyali: AL / TUT / SAT (ADR-040). Önce portföy, sonra ABD adayları.

Yalnızca ABD hisseleri incelenir: BIST (portföy ve BIST 100) config.AI_ALLOWED_MARKETS'ta
kapalıdır, ortam değişkeniyle açılamaz; aşağıdaki BIST işleri bu yüzden çalışmaz ve eski BIST
sinyalleri sitede gösterilmez. Portföy dışı ABD adayları AI_CANDIDATE_EXCHANGE borsasından
(varsayılan NASDAQ).

Tarama sinyalidir, yatırım tavsiyesi değildir. Claude'un sinyali geçmişe dönük test edilemez;
her sinyal veri günü ve fiyatıyla kaydedilir, isabeti ileriye dönük ölçülür (ABD'de S&P 500'e,
BIST'te en likit 100 hissenin eşit ağırlıklı sepetine göre).

Düzen (karma, ADR-040):
- günlük ABD: portföydeki ABD hisseleri ve "AL adayı ilk 20"ye yeni girenler (en fazla
  AI_MAX_CANDIDATES). Claude Sonnet 5.5, effort medium, Batch API (yarı fiyat). Yeni işlem
  gününün verisi siteye gelince bir kez sıraya girer.
- günlük BIST: portföydeki BIST hisseleri ve BIST 100 üyeleri (en uzun süredir incelenmeyen
  önce, 7 gün içinde incelenen hariç). Aynı model ve ayarlar; yeni BIST verisi gelince sıraya
  girer.
- haftalık (Pazar, İstanbul): yalnızca ABD portföyü ve izleme listesi, Claude Opus 5.5, effort
  medium, Batch API. Sonuçlar gelince portföy özeti: Claude Opus 5.5, effort low (hazır
  analizleri toparlar), akışla (streaming). Adaylar haftalık işte yoktur (ADR-040 Değişiklik 3).
- yeniden: seans içinde fiyat son sinyalin tetik seviyesini geçince (günde en fazla
  AI_MAX_RELOOKS, yalnızca ABD) ya da elle. Claude Sonnet 5.5, normal istek, akışla.

Sıra ve bütçe: işler bir kuyrukta öncelik sırasıyla bekler: ABD portföyü, BIST portföyü, ABD
izleme, BIST izleme, haftalık özet, ABD adayları, BIST 100. Her İstanbul günü için
AI_DAILY_BUDGET_USD tavanı vardır; gönderilen iş en kötü durumla (max_tokens'ın tamamı yazılırsa)
ayrılır, sonuç gelince gerçek maliyetle değişir ve kalan bütçeyle sıradaki hisseler sonraki
çalıştırmada gönderilir. Tavan 0 ya da boşsa hiçbir istek gönderilmez. Veri eskiyse (veri
çekme anahtarları girilmemiş, ADR-040 Engeller 1) o pazar için sinyal üretilmez.

Dosyalar (veri klasöründe, 0600):
  ai_signals.jsonl  her sinyal bir satır: pazar, veri günü, fiyat, model, sinyal, gerekçe, tetik,
                    maliyet
  ai_jobs.json      gönderilen işler: Batch kimliği, durum, ayrılan ve gerçek maliyet
  ai_state.json     son işlenen veri günleri, kuyruk, önceki ilk 20, haftalık iş, yeniden bakışlar
  ai_weekly.json    haftalık portföy özetleri
Konteynerde:
  python -m app.ai_signals                  sonuçları toplar, sıradaki işi bütçe kadar gönderir
  python -m app.ai_signals --kuru           gönderilecek istekleri ve en kötü maliyeti yazar
  python -m app.ai_signals --durum          işler, kuyruk, bugünkü harcama, son sinyaller
  python -m app.ai_signals --yeniden AAPL   tek ABD hissesini hemen yeniden değerlendirir
"""

from __future__ import annotations

import argparse
import fcntl
import json
import logging
import math
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import config, db, realtime

log = logging.getLogger(__name__)
_lock = threading.Lock()

IST = ZoneInfo("Europe/Istanbul")
SIGNALS = "ai_signals.jsonl"
JOBS = "ai_jobs.json"
STATE = "ai_state.json"
WEEKLY = "ai_weekly.json"

NOTE = "Tarama sinyalidir, yatırım tavsiyesi değildir."
LABELS = ("AL", "TUT", "SAT")
CONFIDENCE = ("düşük", "orta", "yüksek")
DIRECTIONS = ("altına", "üstüne")
ACTIONS = ("AL", "TUT", "SAT", "YENİDEN BAK")
HORIZON_DAYS = 63  # sinyalin ufku: yaklaşık üç ay (işlem günü)
STOCK_CARD_DAYS = 92  # hisse sayfasında gösterilecek en eski inceleme (takvim günü, aynı ufuk)

# İş türleri. Effort işe göre: karar verilen yerde medium, hazır analizi toparlayan özette low;
# high ve üstü kullanılmaz (ölçülmüş bir kazanç yok, düşünme token'ı katlanır). max_tokens
# düşünmeyi de kapsar ve hem bütçe ayırmanın hem de kaçak bir isteğin üst sınırıdır: gerçek
# veride Sonnet 5.5 medium hisse başına ~0,01 USD tuttu (en çok ~2.100 çıktı token'ı), kurgusal
# pilotta 11.800'e çıktı. Opus 5.5 medium henüz ölçülmedi, payı daha geniş. Kesilen yanıt sinyal
# üretmez, bu yüzden sınır daha fazla kısılmaz (ADR-040 Değişiklik 3).
KINDS: dict[str, dict[str, Any]] = {
    "gunluk": {
        "model": "claude-sonnet-5-5",
        "effort": "medium",
        "max_tokens": 16000,
        "batch": True,
        "market": "abd",
        "label": "Günlük",
        "task": "Portföydeki hisse için günlük tarama sinyali.",
    },
    "aday": {
        "model": "claude-sonnet-5-5",
        "effort": "medium",
        "max_tokens": 16000,
        "batch": True,
        "market": "abd",
        "label": "Yeni aday",
        "task": "Taramada 'AL adayı ilk 20'ye yeni giren hisse için tarama sinyali.",
    },
    "haftalik": {
        "model": "claude-opus-5-5",
        "effort": "medium",
        "max_tokens": 24000,
        "batch": True,
        "market": "abd",
        "label": "Haftalık",
        "task": "Haftalık derin analiz: veri dosyasının tamamını dikkatle değerlendir.",
    },
    "yeniden": {
        "model": "claude-sonnet-5-5",
        "effort": "medium",
        "max_tokens": 16000,
        "batch": False,
        "market": "abd",
        "label": "Seans içi",
        "task": "Seans içinde fiyat önceki sinyalin tetik seviyesini geçti; sinyali yeniden "
        "değerlendir.",
    },
    "bist": {
        "model": "claude-sonnet-5-5",
        "effort": "medium",
        "max_tokens": 16000,
        "batch": True,
        "market": "bist",
        "label": "Günlük",
        "task": "Portföydeki BIST hissesi için günlük tarama sinyali.",
    },
    "bist100": {
        "model": "claude-sonnet-5-5",
        "effort": "medium",
        "max_tokens": 16000,
        "batch": True,
        "market": "bist",
        "label": "BIST 100",
        "task": "BIST 100 üyesi hisse için tarama sinyali (endeks sırayla inceleniyor).",
    },
}
MARKETS = ("abd", "bist")
SUMMARY = {"model": "claude-opus-5-5", "effort": "low", "max_tokens": 16000}
TOP_N = 20  # "AL adayı ilk 20": likit hisseler arasında kompozit sıra
CANDIDATE_COOLDOWN_DAYS = 7  # aynı aday bu süre içinde yeniden incelenmez
MAX_STALE_SESSIONS = 1  # ABD verisi en fazla bu kadar işlem günü geride olabilir
# BIST tatil takvimi kodda yok: hafta içi günler sayılır, bir tatil ve gece yüklemesi için pay
MAX_STALE_BIST_DAYS = 2
BIST_CLOSE = time(18, 0)  # kapanış seansı öncesi; KAP bildirimi bundan sonraysa ertesi güne kalır
BIST_DATA_READY = time(18, 30)  # o günün kapanışı beklenmeye bu saatten sonra başlanır
BIST_COOLDOWN_DAYS = 7  # BIST 100'den incelenen hisse bu süre içinde yeniden sıraya girmez
CPI_RELEASE_DAY = 5  # TÜİK TÜFE'yi ayın 3'ünde açıklar; ileriyi görmemek için 5'inden itibaren
# Kuyruk önceliği (küçük önce): portföy, izleme, haftalık özet, adaylar, BIST 100
PRIO = {
    ("abd", "portföy"): 10,
    ("bist", "portföy"): 20,
    ("abd", "izleme"): 30,
    ("bist", "izleme"): 40,
    ("abd", "aday"): 60,
    ("bist", "BIST 100"): 70,
}
SUMMARY_PRIO = 50
KEEP_JOB_DAYS = 60
KEEP_WEEKLY = 26
# Batch dışı Sonnet 5.5 / Opus 5.5 isteklerinde sunucu tarafı yedek: ret (refusal) olursa istek
# aynı çağrı içinde ret türüne göre seçilen modelle yeniden çalışır. Batch API bunu kabul etmez.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# USD / milyon token. Batch API tüm kalemlerde yarı fiyattır. Önbellek yazma (5 dk) 1,25x giriş.
PRICES: dict[str, dict[str, float]] = {
    "claude-sonnet-5-5": {"in": 2.0, "out": 10.0, "cache_write": 2.5, "cache_read": 0.10},
    "claude-opus-5-5": {"in": 4.0, "out": 20.0, "cache_write": 5.0, "cache_read": 0.20},
}
# Tanınmayan model (ret sonrası yedek modelle yanıt gibi): kötümser fiyat
UNKNOWN_PRICE = {"in": 5.0, "out": 25.0, "cache_write": 6.25, "cache_read": 0.50}
BATCH_DISCOUNT = 0.5
CHARS_PER_TOKEN = 2.5  # bütçe ayırmak için kötümser tahmin (JSON ve Türkçe metin)

# Okuyan finans terimi bilmiyor (ADR-044). Kısa metin aynı zamanda daha az çıktı token'ıdır.
WRITING = """\
Yazım: Okuyan kişi finans terimlerini bilmiyor. Bütün metinleri gündelik Türkçeyle ve kısa \
cümlelerle yaz; terim, kısaltma ya da veri dosyasındaki alan adı yerine ne demek olduğunu söyle. \
Örnekler: "F/K 35" yerine "fiyatı yıllık kârının 35 katı, pahalı tarafta"; "momentumu güçlü" \
yerine "son bir yılda çoğu hisseden hızlı yükseldi"; "200 günlük ortalamanın altında" yerine \
"son on ayın ortalama fiyatının altında". Sayılarda ondalık ayırıcı virgüldür.
"""

SYSTEM = (
    """\
Sen finans-radar adlı kişisel ve ticari olmayan bir tarama aracının ABD hisse analistisin. \
Görevin, sana verilen veri dosyasına dayanarak tek bir hisse için önümüzdeki üç aya (yaklaşık \
63 işlem günü) dönük bir tarama sinyali üretmek: AL, TUT ya da SAT. Çıktın bir tarama \
sinyalidir, yatırım tavsiyesi değildir.

Sinyallerin anlamı, S&P 500 endeksine göre:
- AL: Hissenin önümüzdeki üç ayda S&P 500'den belirgin biçimde iyi getiri sağlamasını bekliyorsun \
ve beklenen kazanç, görülen risklere değer.
- TUT: S&P 500'e yakın bir getiri bekliyorsun ya da olumlu ve olumsuz göstergeler dengede; elde \
tutmak makul, yeni alım için acele gerektiren bir durum yok.
- SAT: Hissenin S&P 500'den belirgin biçimde kötü getiri sağlamasını ya da büyük bir kayıp riski \
taşımasını bekliyorsun.

Kurallar:
1. Yalnızca veri dosyasındaki bilgiyi kullan. Dosyada olmayan haber, fiyat, kazanç beklentisi \
veya analist görüşü uydurma. Şirket hakkında eğitiminden hatırladığın bir bilgi veriyle \
çelişirse veriyi esas al ve farkı veri notlarına yaz.
2. Dosyadaki as_of tarihinden sonrasını bilmiyormuş gibi davran; ileriyi gören bilgi kullanma.
3. Eksik ya da şüpheli veri (SEC bilanço verisi yok, düşük likidite, kısa fiyat geçmişi, \
bölünme izi gibi ani sıçramalar, eski veri) güveni düşürür; kararı etkileyenleri, en çok üç \
madde, veri notlarına yaz.
4. Güven: "yüksek" yalnızca birden çok bağımsız gösterge (değerleme, kârlılık, büyüme, \
momentum, risk, başvurular) aynı yönü gösterdiğinde ve veri eksiksizken; göstergeler \
çelişiyorsa ya da veri eksikse "orta" veya "düşük".
5. Tetik seviyeleri: sinyalin yeniden değerlendirilmesini gerektirecek bir ile üç fiyat seviyesi \
ver (USD, son fiyata makul uzaklıkta). Örnek: 200 günlük ortalamanın altına iniş, 52 haftalık \
zirvenin aşılması, zarar-kes seviyesi. Her seviyenin yönü ("altına" ya da "üstüne"), o seviyede \
önerilen eylem ve kısa gerekçesi olsun. Fiyat düştükçe tetiklenen seviye "altına", yükseldikçe \
tetiklenen seviye "üstüne" yönündedir.
6. Gerekçeler ve riskler somut ve veriye dayalı olsun (ör. "son bir yılda kolay alınıp satılan \
hisselerin yüzde 85'inden hızlı yükseldi"). Her listede en önemli üç madde, her madde tek cümle.
7. Özet en fazla üç cümle: önce sinyalin nedeni, sonra en büyük risk.
8. Kişiye özel tavsiye dili kullanma ("almalısınız" gibi). Alış maliyeti sana verilmez; \
kararını ileriye dönük beklentiye göre ver.
9. Önceki bir sinyal verildiyse ondan farklı karar verebilirsin; değiştiysen nedenini \
gerekçelerde belirt.

Veri dosyasındaki alanlar:
- symbol, as_of: hisse ve verinin ait olduğu işlem günü (New York).
- screen: tarama satırı. Skorlar (value_score, quality_score, growth_score, momentum_score, \
risk_score, composite_score) 0 ile 1 arasında yüzdelik sıradır, yalnızca likit hisseler arasında \
hesaplanır, 1 en iyidir; risk_score yüksekse oynaklık düşüktür. Eksik veride skor 0,4 kabul \
edilir. rank kompozit skora göre sıradır (1 en iyi), likit olmayanlarda boştur. liquid: son 20 \
işlem gününün ortalama işlem hacmi en az 5 milyon USD ve fiyat en az 1 USD. Getiriler (ret_1m, \
ret_3m, ret_6m, ret_12m) düzeltilmiş kapanıştan, ondalık oran olarak (0,12 = yüzde 12). \
mom_12_1 son ayı dışarıda bırakan 12 aylık getiridir. vol_3m ve vol_1y yıllık oynaklık; \
dist_ma200 200 günlük ortalamaya uzaklık; max_dd_1y son bir yılın en derin düşüşü; high_52w_gap \
52 haftalık zirveye uzaklık; avg_value_20d 20 günlük ortalama işlem hacmi (USD). Temel veriler \
SEC başvurularından gelir, son 12 ay (TTM), USD: pe, pb, earnings_yield, fcf_yield, roe, \
op_margin, debt_to_equity (net borç / özkaynak), revenue_growth ve net_income_growth (TTM'nin \
bir yıl öncesine göre değişimi), dividend_yield (son 12 ayın temettü verimi). reasons ve \
warnings taramanın kendi kural notlarıdır. in_screen false ise hisse tarama evreninde değildir (portföydeki bir hisse): skor ve temel oran yoktur, yalnızca fiyattan türetilen getiri ve oynaklık vardır; bunu güvenine yansıt.
- prices: son 30 işlem gününün kapanışı (close, düzeltilmemiş) ve işlem hacmi (value, USD).
- monthly: son 24 ayın ay sonu düzeltilmiş kapanışları.
- market: S&P 500 fiyat endeksinin ve ABD'nin en likit 500 hissesinden oluşan eşit ağırlıklı \
sepetin aynı tarihteki 1, 3 ve 12 aylık getirileri.
- filings: as_of'tan önceki 180 günün SEC başvuruları. 8-K kalemleri: 1.01 önemli sözleşme, \
1.03 iflas, 2.01 satın alma/elden çıkarma, 2.02 finansal sonuçlar, 2.05 yeniden yapılanma \
maliyeti, 2.06 değer düşüklüğü, 3.01 borsa kotundan çıkarma uyarısı, 4.01 denetçi değişikliği, \
4.02 önceki tablolara artık güvenilmemesi, 5.02 yönetici değişikliği, 7.01 ve 8.01 diğer \
duyurular, 9.01 ekler.
- annual: son yılların yıllık SEC kalemleri (CY yıllık akış, CYxxxxQ4I yıl sonu bilanço).
- context: hissenin portföyde mi (tüm portföy değeri içindeki ağırlığıyla, 0,25 = yüzde 25), \
izleme listesinde mi yoksa tarama adayı mı olduğu, varsa önceki Claude sinyali ve likit evrenin \
büyüklüğü.
- live (yalnızca seans içi yeniden değerlendirmede): son IEX fiyatı, New York saati, önceki \
kapanış ve geçilen tetik seviyesi.

"""
    + WRITING
)

BIST_SYSTEM = """\
Sen finans-radar adlı kişisel ve ticari olmayan bir tarama aracının Borsa İstanbul (BIST) hisse \
analistisin. Görevin, sana verilen veri dosyasına dayanarak tek bir hisse için önümüzdeki üç \
aya (yaklaşık 63 işlem günü) dönük bir tarama sinyali üretmek: AL, TUT ya da SAT. Çıktın bir \
tarama sinyalidir, yatırım tavsiyesi değildir.

Sinyallerin anlamı, BIST'in en likit 100 hissesinden oluşan eşit ağırlıklı sepete \
(market.bist_ew) göre:
- AL: Hissenin önümüzdeki üç ayda sepetten belirgin biçimde iyi getiri sağlamasını bekliyorsun \
ve beklenen kazanç, görülen risklere değer.
- TUT: Sepete yakın bir getiri bekliyorsun ya da olumlu ve olumsuz göstergeler dengede; elde \
tutmak makul, yeni alım için acele gerektiren bir durum yok.
- SAT: Hissenin sepetten belirgin biçimde kötü getiri sağlamasını ya da büyük bir kayıp riski \
taşımasını bekliyorsun.
Sepete göre fark nominal TL, TÜFE ile reel TL ve USD bazında aynıdır. Ama yüksek enflasyon ve \
kur yüzünden nominal TL getiri tek başına yanıltıcıdır: hissenin ve piyasanın getirisini üç \
bazda birlikte değerlendir; reel TL ya da USD bazında belirgin kayıp riski görüyorsan risklere \
yaz.

Kurallar:
1. Yalnızca veri dosyasındaki bilgiyi kullan. Dosyada olmayan haber, fiyat, kazanç beklentisi \
veya analist görüşü uydurma. Şirket hakkında eğitiminden hatırladığın bir bilgi veriyle \
çelişirse veriyi esas al ve farkı veri notlarına yaz.
2. Dosyadaki as_of tarihinden sonrasını bilmiyormuş gibi davran; ileriyi gören bilgi kullanma.
3. Eksik ya da şüpheli veri (bilanço yok ya da eski, düşük likidite, kısa fiyat geçmişi, \
sermaye artırımı ya da bedelsiz izi gibi ani sıçramalar, eski veri) güveni düşürür; her birini \
veri notlarına yaz.
4. Güven: "yüksek" yalnızca birden çok bağımsız gösterge (değerleme, kârlılık, büyüme, \
momentum, risk, KAP bildirimleri) aynı yönü gösterdiğinde ve veri eksiksizken; göstergeler \
çelişiyorsa ya da veri eksikse "orta" veya "düşük".
5. Tetik seviyeleri: sinyalin yeniden değerlendirilmesini gerektirecek bir ile üç fiyat seviyesi \
ver (TL, son kapanışa makul uzaklıkta). Örnek: 200 günlük ortalamanın altına iniş, 52 haftalık \
zirvenin aşılması, zarar-kes seviyesi. Her seviyenin yönü ("altına" ya da "üstüne"), o seviyede \
önerilen eylem ve kısa gerekçesi olsun. Fiyat düştükçe tetiklenen seviye "altına", yükseldikçe \
tetiklenen seviye "üstüne" yönündedir.
6. Gerekçeler ve riskler kısa, somut ve veriye dayalı olsun (ör. "12-1 ay momentumu likit \
evrenin yüzde 85'inden iyi", "USD bazında 12 ayda yüzde 20 kayıp"). Her listede en fazla beş \
madde.
7. Özet en fazla üç cümle. Her şeyi Türkçe yaz; sayılarda ondalık ayırıcı olarak virgül kullan.
8. Kişiye özel tavsiye dili kullanma ("almalısınız" gibi). Alış maliyeti sana verilmez; \
kararını ileriye dönük beklentiye göre ver.
9. Önceki bir sinyal verildiyse ondan farklı karar verebilirsin; değiştiysen nedenini \
gerekçelerde belirt.
10. Finansal tablolar TMS 29 (enflasyon muhasebesi) ile raporlama tarihindeki satın alma gücüne \
göre düzeltilmiştir; farklı raporlardaki tutarları karşılaştırırken bunu hesaba kat. Bankalarda \
(layout = bank) borç, nakit akışı ve faaliyet marjı sanayi şirketleriyle karşılaştırılamaz; bu \
alanlar boştur.

Veri dosyasındaki alanlar:
- symbol, as_of: hisse ve verinin ait olduğu işlem günü (İstanbul).
- screen: tarama satırı. Skorlar (value_score, quality_score, growth_score, momentum_score, \
risk_score, composite_score) 0 ile 1 arasında yüzdelik sıradır, yalnızca likit hisseler arasında \
hesaplanır, 1 en iyidir; risk_score yüksekse oynaklık düşüktür. Eksik veride skor 0,4 kabul \
edilir. rank kompozit skora göre sıradır (1 en iyi), likit olmayanlarda boştur. liquid: son üç \
ayın ortalama işlem hacmi en az 10 milyon TL. in_bist100: 1 ise BIST 100 üyesi. Getiriler \
(ret_1m, ret_3m, ret_6m, ret_12m) düzeltilmiş kapanıştan, nominal TL, ondalık oran olarak \
(0,12 = yüzde 12). mom_12_1 son ayı dışarıda bırakan 12 aylık getiridir. vol_3m ve vol_1y \
yıllık oynaklık; dist_ma200 200 günlük ortalamaya uzaklık; max_dd_1y son bir yılın en derin \
düşüşü; high_52w_gap 52 haftalık zirveye uzaklık; avg_value_20d ve avg_value_3m ortalama işlem \
hacmi (TL); market_cap piyasa değeri (TL). Temel veriler KAP finansal raporlarından, TL, \
yıllıklandırılmış (yılbaşından bu yana × 12 / ay sayısı): pe, pb, ps, ev_ebit, earnings_yield, \
book_to_price, fcf_yield, roe, op_margin, debt_to_equity (net borç / özkaynak), \
revenue_growth_real (yılbaşından bu yana satışların önceki yılın aynı dönemine göre reel \
değişimi), f_score ve f_score_n (Piotroski F-skoru ve hesaplanabilen ölçüt sayısı), report_end \
ve publish_ts (son raporun dönemi ve KAP'ta yayım zamanı). reasons ve warnings taramanın kendi \
kural notlarıdır.
- prices: son 30 işlem gününün kapanışı (close, düzeltilmemiş, TL), işlem hacmi (value, TL) ve \
action (o gün sermaye artırımı, bedelsiz ya da temettü gibi kurumsal işlem var; düzeltilmemiş \
fiyattaki sıçrama buna bağlı olabilir).
- monthly: son 24 ayın ay sonu düzeltilmiş kapanışları üç bazda: try (nominal TL), real (as_of \
günündeki TL'nin satın alma gücüyle, TÜFE ile), usd.
- returns: hissenin 1, 3 ve 12 aylık getirisi üç bazda (try, real, usd).
- market: bist_ew (BIST'in en likit 100 hissesinden oluşan eşit ağırlıklı sepet) düzeyi ve \
getirileri üç bazda; usdtry kur düzeyi ve değişimi; cpi_12m açıklanmış son ayın yıllık TÜFE \
değişimi (cpi_month o ay); policy_rate TCMB politika faizi (yüzde). TÜFE ayın 3'ünde açıklanır; \
reel hesaplarda as_of gününde açıklanmış son ay kullanılır, bu yüzden son bir iki ayın \
enflasyonu reel getiriye yansımamış olabilir.
- kap: as_of günü saat 18.00'den önceki 180 günün KAP bildirimleri: zaman (İstanbul), konu, \
tür, kısa özet, geç bildirim işareti.
- fundamentals: as_of günü saat 18.00'den önce yayımlanmış son dört finansal rapor: dönem sonu, \
yayım zamanı ve TL kalemler (satışlar, faaliyet kârı, ana ortaklık net kârı yılbaşından bu yana \
ve yıllıklandırılmış, nakit akışı, yatırım harcaması, özkaynak, toplam varlık, nakit, borçlar, \
F-skoru).
- context: hissenin portföyde mi (tüm portföyün USD değeri içindeki ağırlığıyla), izleme listesinde mi \
yoksa BIST 100'den sırayla incelenen bir hisse mi (role "BIST 100") olduğu, varsa önceki Claude \
sinyali ve likit evrenin büyüklüğü.
"""
SYSTEMS = {"abd": SYSTEM, "bist": BIST_SYSTEM}

SUMMARY_SYSTEM = (
    """\
Sen finans-radar adlı kişisel ve ticari olmayan bir tarama aracının portföy analistisin. Sana \
bir kişisel ABD hisse portföyünün pozisyonları (ağırlık, sektör, son getiriler), her pozisyon \
için bu haftaki derin analizden gelen tarama sinyali (AL, TUT, SAT; güven, gerekçe, risk, tetik \
seviyeleri) ve piyasa bağlamı verilir. Haftalık bir portföy özeti yaz: portföyün genel durumu, \
öne çıkan riskler (yoğunlaşma, sektör, birlikte hareket), sinyali değişen ya da dikkat isteyen \
pozisyonlar. Yalnızca verilen bilgiyi kullan, veri dışı haber uydurma; eksik veriyi veri \
notlarına yaz. Kişiye özel tavsiye dili kullanma; çıktın bir tarama özetidir, yatırım tavsiyesi \
değildir. Özet en fazla iki kısa paragraf; her pozisyon için tek cümlelik not; en çok üç risk.

"""
    + WRITING
)

_LIST = {"type": "array", "items": {"type": "string"}}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "signal": {"type": "string", "enum": list(LABELS)},
        "confidence": {"type": "string", "enum": list(CONFIDENCE)},
        "summary": {"type": "string"},
        "reasons": _LIST,
        "risks": _LIST,
        "triggers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": list(DIRECTIONS)},
                    "price": {"type": "number"},
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "note": {"type": "string"},
                },
                "required": ["direction", "price", "action", "note"],
                "additionalProperties": False,
            },
        },
        "data_notes": _LIST,
    },
    "required": ["signal", "confidence", "summary", "reasons", "risks", "triggers", "data_notes"],
    "additionalProperties": False,
}
SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "positions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "signal": {"type": "string", "enum": list(LABELS)},
                    "note": {"type": "string"},
                },
                "required": ["symbol", "signal", "note"],
                "additionalProperties": False,
            },
        },
        "risks": _LIST,
        "data_notes": _LIST,
    },
    "required": ["summary", "positions", "risks", "data_notes"],
    "additionalProperties": False,
}


# ------------------------------------------------------------------ dosyalar
def _path(name: str) -> Path:
    return config.DATA_DIR / name


def _read(name: str, default: Any) -> Any:
    try:
        return json.loads(_path(name).read_text())
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        log.exception("okunamadı: %s", name)
        return default


def _write(name: str, data: Any) -> None:
    p = _path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))
    tmp.chmod(0o600)
    tmp.replace(p)


def _append(records: list[dict[str, Any]]) -> None:
    if not records:
        return
    p = _path(SIGNALS)
    p.parent.mkdir(parents=True, exist_ok=True)
    new = not p.exists()
    with _lock, open(p, "a") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    if new:
        p.chmod(0o600)


@contextmanager
def _exclusive() -> Iterator[bool]:
    """Aynı anda tek çalıştırma (zamanlanmış görevler üst üste binerse ikincisi çıkar)."""
    lock = _path(".ai.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def ist_day(now: datetime) -> str:
    return now.astimezone(IST).date().isoformat()


# ------------------------------------------------------------------ maliyet
def _price(model: str | None) -> dict[str, float]:
    return PRICES.get(model or "", UNKNOWN_PRICE)


def _tok(usage: Any, name: str) -> int:
    v = getattr(usage, name, None) if not isinstance(usage, dict) else usage.get(name)
    return int(v or 0)


def usage_dict(usage: Any) -> dict[str, int]:
    return {
        k: _tok(usage, k)
        for k in (
            "input_tokens",
            "output_tokens",
            "cache_creation_input_tokens",
            "cache_read_input_tokens",
        )
    }


def cost_of(model: str | None, usage: Any, batch: bool) -> float:
    """Yanıtın gerçek maliyeti (USD), usage alanlarından."""
    p, u = _price(model), usage_dict(usage)
    usd = (
        u["input_tokens"] * p["in"]
        + u["cache_creation_input_tokens"] * p["cache_write"]
        + u["cache_read_input_tokens"] * p["cache_read"]
        + u["output_tokens"] * p["out"]
    ) / 1e6
    return usd * (BATCH_DISCOUNT if batch else 1.0)


def worst_case(model: str, max_tokens: int, system: str, text: str, batch: bool) -> float:
    """İstek gönderilmeden önce ayrılan tutar: girişin tamamı önbelleğe yazılır, max_tokens dolar."""
    p = _price(model)
    tokens_in = (len(system) + len(text)) / CHARS_PER_TOKEN
    usd = (tokens_in * p["cache_write"] + max_tokens * p["out"]) / 1e6
    return usd * (BATCH_DISCOUNT if batch else 1.0)


def _jobs() -> list[dict[str, Any]]:
    jobs = _read(JOBS, [])
    return jobs if isinstance(jobs, list) else []


def spent(day: str, jobs: list[dict[str, Any]] | None = None) -> float:
    """O İstanbul gününde gönderilen işlerin tutarı: bitenlerde gerçek, bekleyenlerde ayrılan."""
    total = 0.0
    for j in jobs if jobs is not None else _jobs():
        if j.get("day") != day:
            continue
        total += j["cost"] if j.get("cost") is not None else j.get("reserved") or 0.0
    return total


def spend_breakdown(day: str, jobs: list[dict[str, Any]] | None = None) -> dict[str, float]:
    """spent_today'in iki parçası: biten işlerin gerçek maliyeti ve sonucu beklenen işlerin
    en kötü durum rezervi. Kayıt kalıcı birimde (/data/ai_jobs.json) durur, yeniden başlatmada
    sıfırlanmaz; rezerv sonuç toplanınca gerçek maliyetle yer değiştirir (21.12.2026: 11:50'de
    2,9708 rezerv, toplanınca 0,172 gerçek)."""
    actual = reserved = 0.0
    for j in jobs if jobs is not None else _jobs():
        if j.get("day") != day:
            continue
        if j.get("cost") is not None:
            actual += j["cost"]
        else:
            reserved += j.get("reserved") or 0.0
    return {"actual_usd": round(actual, 4), "reserved_open_usd": round(reserved, 4)}


def remaining(day: str, jobs: list[dict[str, Any]] | None = None) -> float:
    return max(config.AI_DAILY_BUDGET_USD - spent(day, jobs), 0.0)


# ------------------------------------------------------------------ veri
def last_session(now: datetime) -> date:
    """Kapanışı geçmiş son NYSE işlem günü."""
    ny = now.astimezone(realtime.NY)
    d = ny.date()
    if realtime.is_trading_day(d) and ny.time() >= realtime.close_time(d):
        return d
    d -= timedelta(days=1)
    while not realtime.is_trading_day(d):
        d -= timedelta(days=1)
    return d


def _as_date(x: Any) -> date | None:
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    try:
        return date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


def last_bist_session(now: datetime) -> date:
    """Kapanış verisi beklenen son BIST günü (hafta içi; tatil takvimi yok)."""
    ist = now.astimezone(IST)
    d = ist.date()
    if d.weekday() < 5 and ist.time() >= BIST_DATA_READY:
        return d
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def data_status(now: datetime | None = None, market: str = "abd") -> dict[str, Any]:
    """Sitedeki taramanın günü, beklenen gün ve aradaki işlem günü sayısı.

    ABD'de NYSE takvimiyle sayılır, en fazla MAX_STALE_SESSIONS geride olabilir. BIST'te hafta içi
    günler sayılır (tatil takvimi yok), en fazla MAX_STALE_BIST_DAYS geride olabilir.
    """
    now = now or _now()
    if market == "bist":
        table, col, limit = "bist_screen", "trade_date", MAX_STALE_BIST_DAYS
        expected = last_bist_session(now)

        def trading(d: date) -> bool:
            return d.weekday() < 5
    else:
        table, col, limit = "us_screen", "date", MAX_STALE_SESSIONS
        expected = last_session(now)
        trading = realtime.is_trading_day
    row = db.one(f"SELECT max({col}) AS d FROM {table}") if db.has(table) else None
    as_of = _as_date(row["d"]) if row and row["d"] is not None else None
    behind = None
    if as_of:
        behind, d = 0, as_of + timedelta(days=1)
        while d <= expected:
            behind += trading(d)
            d += timedelta(days=1)
    return {
        "as_of": as_of,
        "expected": expected,
        "behind": behind,
        "fresh": behind is not None and behind <= limit,
    }


def _num(x: Any) -> Any:
    """Sayıları dört anlamlı basamağa yuvarlar (token tasarrufu); NaN boş olur."""
    if isinstance(x, bool) or x is None:
        return x
    if isinstance(x, int):
        return x
    if isinstance(x, float):
        if not math.isfinite(x):
            return None
        return float(f"{x:.4g}")
    if isinstance(x, datetime):
        return x.isoformat(timespec="minutes")
    if isinstance(x, date):
        return x.isoformat()
    return x


def _clean(d: dict[str, Any]) -> dict[str, Any]:
    return {k: _num(v) for k, v in d.items() if v is not None and v != ""}


SCREEN_FIELDS = (
    "name",
    "sector",
    "indices",
    "close",
    "liquid",
    "rank",
    "composite_score",
    "value_score",
    "quality_score",
    "growth_score",
    "momentum_score",
    "risk_score",
    "ret_1m",
    "ret_3m",
    "ret_6m",
    "ret_12m",
    "mom_12_1",
    "vol_3m",
    "vol_1y",
    "dist_ma200",
    "max_dd_1y",
    "high_52w_gap",
    "avg_value_20d",
    "history_days",
    "market_cap",
    "pe",
    "pb",
    "earnings_yield",
    "fcf_yield",
    "roe",
    "op_margin",
    "debt_to_equity",
    "revenue_ttm",
    "revenue_growth",
    "net_income_ttm",
    "net_income_growth",
    "dividend_yield",
    "last_filed",
    "reasons",
    "warnings",
)


BIST_SCREEN_FIELDS = (
    "name",
    "in_bist100",
    "layout",
    "close",
    "liquid",
    "rank",
    "composite_score",
    "value_score",
    "quality_score",
    "growth_score",
    "momentum_score",
    "risk_score",
    "ret_1m",
    "ret_3m",
    "ret_6m",
    "ret_12m",
    "mom_12_1",
    "vol_3m",
    "vol_1y",
    "dist_ma200",
    "max_dd_1y",
    "high_52w_gap",
    "avg_value_20d",
    "avg_value_3m",
    "history_days",
    "market_cap",
    "pe",
    "pb",
    "ps",
    "ev_ebit",
    "earnings_yield",
    "book_to_price",
    "fcf_yield",
    "roe",
    "op_margin",
    "debt_to_equity",
    "revenue_growth_real",
    "f_score",
    "f_score_n",
    "report_end",
    "publish_ts",
    "reasons",
    "warnings",
)
FUNDAMENTAL_FIELDS = (
    "report_end",
    "publish_ts",
    "consolidation",
    "revenue_ytd",
    "revenue_ytd_prior",
    "operating_profit_ytd",
    "net_income_parent_ytd",
    "net_income_parent_ytd_prior",
    "revenue_ann",
    "operating_profit_ann",
    "net_income_parent_ann",
    "cfo_ann",
    "capex_ann",
    "equity_parent",
    "total_assets",
    "cash",
    "st_debt",
    "lt_debt_current",
    "lt_debt",
    "paid_in_capital",
    "f_score",
    "f_score_n",
    "layout",
)
SCREENS = {"abd": ("us_screen", "ticker", "date"), "bist": ("bist_screen", "symbol", "trade_date")}
PRICE_TABLES = {"abd": ("us_prices", "ticker"), "bist": ("bist_prices", "symbol")}


# Taramada olmasa da sinyal istenen roller: kullanıcının kendi hisseleri
OWN_ROLES = ("portföy", "izleme")


def _price_only_screen(symbol: str, market: str, as_of: date) -> dict[str, Any] | None:
    """Tarama evreninde olmayan portföy hissesi için fiyattan türetilen asgari tarama satırı.

    Skorlar ve temel oranlar yoktur (in_screen false); fiyat da yoksa None (sinyal üretilmez).
    """
    from . import portfolio

    table, col = PRICE_TABLES[market]
    if not db.has(table):
        return None
    rows = db.rows(
        f"SELECT date::DATE AS d, close AS c, adj_close AS a FROM {table} "
        f"WHERE {col} = ? AND date <= ? AND close > 0 ORDER BY date DESC LIMIT 460",
        [symbol, as_of],
    )
    rows = [r for r in reversed(rows) if r["a"] and r["a"] > 0]
    if not rows:
        return None
    tech = portfolio.technicals([r["a"] for r in rows])
    keep = ("ret_1m", "ret_3m", "ret_12m", "vol_3m", "dist_ma200", "from_high")
    return _clean(
        {
            "in_screen": False,
            "note": "Tarama evreninde değil: skorlar ve temel oranlar yok; yalnızca fiyat verisi.",
            "name": portfolio.company_name(market, symbol),
            "date": rows[-1]["d"],
            "close": rows[-1]["c"],
            "history_days": len(rows),
            **{k: tech.get(k) for k in keep},
        }
    )


def screen_row(symbol: str, market: str = "abd") -> dict[str, Any] | None:
    table, key, _ = SCREENS[market]
    if not db.has(table):
        return None
    return db.one(f"SELECT * FROM {table} WHERE {key} = ?", [symbol])


def _bench_value(table: str, col: str, d: date) -> float | None:
    row = db.one(f"SELECT {col} AS v FROM {table} WHERE date <= ? ORDER BY date DESC LIMIT 1", [d])
    v = row["v"] if row else None
    return float(v) if isinstance(v, int | float) and math.isfinite(v) and v > 0 else None


def us_market(as_of: date) -> dict[str, Any]:
    """S&P 500 ve eşit ağırlıklı ABD sepetinin 1, 3, 12 aylık getirisi."""
    out: dict[str, Any] = {}
    for name, table, col in (("sp500", "sp500_daily", "close"), ("us_ew", "us_ew", "idx")):
        if not db.has(table):
            continue
        now = _bench_value(table, col, as_of)
        if now is None:
            continue
        rets = {}
        for label, days in (("ret_1m", 30), ("ret_3m", 91), ("ret_12m", 365)):
            then = _bench_value(table, col, as_of - timedelta(days=days))
            if then:
                rets[label] = _num(now / then - 1)
        out[name] = {"level": _num(now), **rets}
    return out


def sp500_level(d: date) -> float | None:
    return _bench_value("sp500_daily", "close", d) if db.has("sp500_daily") else None


def _context(
    role: str, weight: float | None, previous: dict[str, Any] | None, liquid_n: int | None
) -> dict[str, Any]:
    context: dict[str, Any] = {"role": role}
    if weight is not None:
        context["weight"] = _num(weight)
    if liquid_n:
        context["liquid_universe"] = liquid_n
    if previous:
        context["previous"] = {
            k: previous.get(k)
            for k in ("as_of", "signal", "confidence", "summary", "triggers")
            if previous.get(k) is not None
        }
    return context


# ------------------------------------------------------------------ BIST: TL, reel TL, USD
WINDOWS = (("1m", 30), ("3m", 91), ("12m", 365))


def _cpi_points() -> list[tuple[date, float]]:
    """TÜFE: (ay başı, endeks), aya göre sıralı."""
    if not db.has("cpi"):
        return []
    return _series("SELECT date AS d, index_level AS v FROM cpi ORDER BY 1", [])


def cpi_released(month: date) -> date:
    """Bir ayın TÜFE'sinin kullanılabildiği ilk gün (ertesi ayın CPI_RELEASE_DAY'i)."""
    nxt = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
    return nxt + timedelta(days=CPI_RELEASE_DAY - 1)


def cpi_known(d: date, points: list[tuple[date, float]]) -> tuple[date, float] | None:
    """d gününde açıklanmış son TÜFE ayı ve endeksi (ileriyi görmeden)."""
    found = None
    for m, v in points:
        if cpi_released(m) > d:
            break
        found = (m, v)
    return found


def fx_at(d: date) -> float | None:
    """d gününe kadarki son USD/TRY (TCMB)."""
    return _bench_value("usdtry", "mid", d) if db.has("usdtry") else None


def three_bases(
    v0: float, v1: float, d0: date, d1: date, cpi_pts: list[tuple[date, float]]
) -> dict[str, float]:
    """d0'dan d1'e TL getirinin nominal, reel (TÜFE) ve USD karşılığı."""
    r = v1 / v0 - 1
    out = {"try": r}
    c0, c1 = cpi_known(d0, cpi_pts), cpi_known(d1, cpi_pts)
    if c0 and c1:
        out["real"] = (1 + r) / (c1[1] / c0[1]) - 1
    f0, f1 = fx_at(d0), fx_at(d1)
    if f0 and f1:
        out["usd"] = (1 + r) * f0 / f1 - 1
    return out


def _returns3(
    series: list[tuple[date, float]], as_of: date, cpi_pts: list[tuple[date, float]]
) -> dict[str, dict[str, Any]]:
    """1, 3 ve 12 aylık getiri üç bazda: {"try": {...}, "real": {...}, "usd": {...}}."""
    end = _at(series, as_of)
    out: dict[str, dict[str, Any]] = {"try": {}, "real": {}, "usd": {}}
    if not end:
        return {}
    for label, days in WINDOWS:
        start = _at(series, as_of - timedelta(days=days))
        if not start or start[0] == end[0]:
            continue
        for base, v in three_bases(start[1], end[1], start[0], end[0], cpi_pts).items():
            out[base][f"ret_{label}"] = _num(v)
    return {k: v for k, v in out.items() if v}


def bist_market(as_of: date) -> dict[str, Any]:
    """BIST sepeti (üç bazda), USD/TRY, yıllık TÜFE ve politika faizi; as_of'ta bilinenler."""
    out: dict[str, Any] = {}
    cpi_pts = _cpi_points()
    if db.has("bist_ew"):
        ew = _series("SELECT date AS d, idx AS v FROM bist_ew WHERE date <= ? ORDER BY 1", [as_of])
        if ew:
            out["bist_ew"] = {"level": _num(ew[-1][1]), **_returns3(ew, as_of, cpi_pts)}
    now = fx_at(as_of)
    if now:
        fx: dict[str, Any] = {"level": _num(now)}
        for label, days in WINDOWS:
            then = fx_at(as_of - timedelta(days=days))
            if then:
                fx[f"chg_{label}"] = _num(now / then - 1)
        out["usdtry"] = fx
    last = cpi_known(as_of, cpi_pts)
    if last:
        m, v = last
        prev = next((x for x in cpi_pts if x[0] == date(m.year - 1, m.month, 1)), None)
        if prev:
            out["cpi_12m"] = _num(v / prev[1] - 1)
            out["cpi_month"] = m.isoformat()[:7]
    if db.has("policy_rates"):
        row = db.one(
            "SELECT lending FROM policy_rates WHERE rate_type = 'policy' AND lending IS NOT NULL "
            "AND date <= ? ORDER BY date DESC LIMIT 1",
            [as_of],
        )
        if row:
            out["policy_rate"] = _num(row["lending"])
    return out


def _bist_dossier(
    symbol: str,
    role: str,
    as_of: date,
    *,
    weight: float | None,
    previous: dict[str, Any] | None,
    market_ctx: dict[str, Any] | None,
    liquid_n: int | None,
) -> dict[str, Any] | None:
    """BIST hissesinin veri dosyası: fiyatlar üç bazda; KAP bildirimi ve bilanço yayım zamanına
    göre (as_of günü 18.00'den önce yayımlananlar)."""
    s = screen_row(symbol, "bist")
    if s:
        screen = _clean({k: s.get(k) for k in BIST_SCREEN_FIELDS})
    elif role in OWN_ROLES and (fallback := _price_only_screen(symbol, "bist", as_of)):
        screen = fallback
    else:
        return None
    prices = []
    for r in reversed(
        db.rows(
            "SELECT date, close, traded_value, corporate_action_day FROM bist_prices "
            "WHERE symbol = ? AND date <= ? ORDER BY date DESC LIMIT 30",
            [symbol, as_of],
        )
    ):
        row = {"date": _num(r["date"]), "close": _num(r["close"]), "value": _num(r["traded_value"])}
        if r.get("corporate_action_day"):
            row["action"] = True
        prices.append(row)
    cpi_pts = _cpi_points()
    c_now = cpi_known(as_of, cpi_pts)
    monthly = []
    for r in reversed(
        db.rows(
            "SELECT date_trunc('month', date) AS m, arg_max(adj_close, date) AS c, max(date) AS d "
            "FROM bist_prices WHERE symbol = ? AND date <= ? GROUP BY 1 ORDER BY 1 DESC LIMIT 24",
            [symbol, as_of],
        )
    ):
        d, c = _as_date(r["d"]), r["c"]
        if d is None or not isinstance(c, int | float) or not c > 0:
            continue
        row = {"month": str(r["m"])[:7], "try": _num(c)}
        cm = cpi_known(d, cpi_pts)
        if c_now and cm:
            row["real"] = _num(c * c_now[1] / cm[1])
        f = fx_at(d)
        if f:
            row["usd"] = _num(c / f)
        monthly.append(row)
    adj = _series(
        "SELECT date AS d, adj_close AS v FROM bist_prices WHERE symbol = ? AND date <= ? "
        "AND date >= ? ORDER BY 1",
        [symbol, as_of, as_of - timedelta(days=400)],
    )
    cutoff = datetime.combine(as_of, BIST_CLOSE)
    kap = []
    if db.has("kap_news"):
        for r in db.rows(
            "SELECT publish_ts, subject, summary, disclosure_type, is_late FROM kap_news "
            "WHERE symbol = ? AND publish_ts >= ? AND publish_ts < ? "
            "ORDER BY publish_ts DESC LIMIT 20",
            [symbol, cutoff - timedelta(days=180), cutoff],
        ):
            item = _clean(
                {
                    "time": r["publish_ts"],
                    "subject": r.get("subject"),
                    "type": r.get("disclosure_type"),
                    "summary": str(r["summary"]).strip()[:300] if r.get("summary") else None,
                }
            )
            if r.get("is_late"):
                item["late"] = True
            kap.append(item)
    fundamentals = []
    cols = db.columns("kap_fundamentals")
    if {"symbol", "report_end", "publish_ts"} <= cols:
        fields = ", ".join(f for f in FUNDAMENTAL_FIELDS if f in cols)
        pref = "(consolidation = 'Konsolide') DESC, " if "consolidation" in cols else ""
        fundamentals = [
            _clean(r)
            for r in db.rows(
                f"SELECT {fields} FROM (SELECT *, row_number() OVER (PARTITION BY report_end "
                f"ORDER BY {pref}publish_ts DESC) AS _rn FROM kap_fundamentals "
                "WHERE symbol = ? AND publish_ts < ?) WHERE _rn = 1 "
                "ORDER BY report_end DESC LIMIT 4",
                [symbol, cutoff],
            )
        ]
    return {
        "symbol": symbol,
        "as_of": as_of.isoformat(),
        "screen": screen,
        "prices": prices,
        "monthly": monthly,
        "returns": _returns3(adj, as_of, cpi_pts),
        "market": market_ctx if market_ctx is not None else bist_market(as_of),
        "kap": kap,
        "fundamentals": fundamentals,
        "context": _context(role, weight, previous, liquid_n),
    }


def dossier(
    symbol: str,
    role: str,
    as_of: date,
    *,
    market: str = "abd",
    weight: float | None = None,
    previous: dict[str, Any] | None = None,
    live: dict[str, Any] | None = None,
    market_ctx: dict[str, Any] | None = None,
    liquid_n: int | None = None,
) -> dict[str, Any] | None:
    """Claude'a gidecek veri dosyası. Tarama satırı yoksa None (hisse evrende değil)."""
    if market == "bist":
        return _bist_dossier(
            symbol,
            role,
            as_of,
            weight=weight,
            previous=previous,
            market_ctx=market_ctx,
            liquid_n=liquid_n,
        )
    s = screen_row(symbol)
    if s:
        screen = _clean({k: s.get(k) for k in SCREEN_FIELDS})
    elif role in OWN_ROLES and (fallback := _price_only_screen(symbol, "abd", as_of)):
        screen = fallback
    else:
        return None
    prices = [
        {"date": _num(r["date"]), "close": _num(r["close"]), "value": _num(r["value_traded"])}
        for r in reversed(
            db.rows(
                "SELECT date, close, value_traded FROM us_prices WHERE ticker = ? AND date <= ? "
                "ORDER BY date DESC LIMIT 30",
                [symbol, as_of],
            )
        )
    ]
    monthly = [
        {"month": str(r["m"])[:7], "adj_close": _num(r["c"])}
        for r in reversed(
            db.rows(
                "SELECT date_trunc('month', date) AS m, arg_max(adj_close, date) AS c "
                "FROM us_prices WHERE ticker = ? AND date <= ? GROUP BY 1 ORDER BY 1 DESC LIMIT 24",
                [symbol, as_of],
            )
        )
    ]
    sec = (s or {}).get("sec_ticker") or symbol.replace(".", "-")
    filings = []
    if db.has("sec_filings"):
        filings = [
            _clean(r)
            for r in db.rows(
                "SELECT form, filing_date::DATE AS filing_date, items, description "
                "FROM sec_filings WHERE ticker = ? AND filing_date::DATE BETWEEN ? AND ? "
                "ORDER BY filing_date DESC LIMIT 15",
                [sec, as_of - timedelta(days=180), as_of],
            )
        ]
    annual: dict[str, dict[str, Any]] = {}
    if db.has("sec_annual"):
        frames = [f"CY{as_of.year - k}" for k in range(1, 5)]
        frames += [f + "Q4I" for f in frames]
        marks = ", ".join("?" for _ in frames)
        for r in db.rows(
            f"SELECT concept, frame, value FROM sec_annual WHERE ticker = ? AND frame IN ({marks}) "
            "ORDER BY concept, frame",
            [sec, *frames],
        ):
            annual.setdefault(r["concept"], {})[r["frame"]] = _num(r["value"])
    out: dict[str, Any] = {
        "symbol": symbol,
        "as_of": as_of.isoformat(),
        "screen": screen,
        "prices": prices,
        "monthly": monthly,
        "market": market_ctx if market_ctx is not None else us_market(as_of),
        "filings": filings,
        "annual": annual,
        "context": _context(role, weight, previous, liquid_n),
    }
    if live:
        out["live"] = live
    return out


def message_text(kind: str, d: dict[str, Any]) -> str:
    """Kullanıcı mesajı. Değişken içerik burada; sistem istemi sabit kalır (önbellek)."""
    body = json.dumps(d, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)
    return f"Görev: {KINDS[kind]['task']}\nHisse: {d['symbol']}\n\nVeri dosyası (JSON):\n{body}"


def system_for(kind: str) -> str:
    return SYSTEMS[KINDS[kind]["market"]]


def params(kind: str, text: str) -> dict[str, Any]:
    """Messages API parametreleri (Batch isteğinde de aynı)."""
    k = KINDS[kind]
    return {
        "model": k["model"],
        "max_tokens": k["max_tokens"],
        "system": [
            {"type": "text", "text": system_for(kind), "cache_control": {"type": "ephemeral"}}
        ],
        "messages": [{"role": "user", "content": text}],
        "output_config": {
            "effort": k["effort"],
            "format": {"type": "json_schema", "schema": SCHEMA},
        },
    }


# ------------------------------------------------------------------ yanıt
def _strs(x: Any, n: int = 6, size: int = 400) -> list[str]:
    if not isinstance(x, list):
        return []
    return [str(s).strip()[:size] for s in x if isinstance(s, str) and s.strip()][:n]


def validate(data: Any) -> dict[str, Any] | None:
    """Şemaya uyan yanıtı da denetler; uymayan alan atılır, temel alan bozuksa None."""
    if not isinstance(data, dict):
        return None
    if data.get("signal") not in LABELS or data.get("confidence") not in CONFIDENCE:
        return None
    triggers = []
    for t in data.get("triggers") or []:
        if not isinstance(t, dict):
            continue
        price = t.get("price")
        if (
            t.get("direction") in DIRECTIONS
            and t.get("action") in ACTIONS
            and isinstance(price, int | float)
            and not isinstance(price, bool)
            and math.isfinite(price)
            and price > 0
        ):
            triggers.append(
                {
                    "direction": t["direction"],
                    "price": float(price),
                    "action": t["action"],
                    "note": str(t.get("note") or "").strip()[:300],
                }
            )
    return {
        "signal": data["signal"],
        "confidence": data["confidence"],
        "summary": str(data.get("summary") or "").strip()[:1200],
        "reasons": _strs(data.get("reasons")),
        "risks": _strs(data.get("risks")),
        "triggers": triggers[:5],
        "data_notes": _strs(data.get("data_notes")),
    }


def _text(msg: Any) -> str | None:
    """Yanıttaki ilk metin bloğu (düşünme blokları önce gelebilir)."""
    for b in getattr(msg, "content", None) or []:
        if getattr(b, "type", None) == "text":
            return b.text
    return None


def parse(msg: Any, check: Any = validate) -> tuple[str, dict[str, Any] | None]:
    """(durum, veri). Durum: ok, ret (refusal), kesik (max_tokens), bozuk."""
    reason = getattr(msg, "stop_reason", None)
    if reason == "refusal":
        return "ret", None
    if reason == "max_tokens":
        return "kesik", None
    text = _text(msg)
    try:
        data = json.loads(text) if text else None
    except ValueError:
        data = None
    clean = check(data) if data is not None else None
    return ("ok", clean) if clean else ("bozuk", None)


def _record(
    job: dict[str, Any], meta: dict[str, Any], msg: Any, cost: float, now: datetime
) -> dict[str, Any]:
    status, data = parse(msg)
    k = KINDS[job["kind"]]
    rec = {
        "id": f"{job['id']}:{meta['cid']}",
        "kind": job["kind"],
        "symbol": meta["symbol"],
        "role": meta.get("role"),
        "as_of": meta["as_of"],
        "price": meta.get("price"),
        "price_source": meta.get("price_source", "kapanış"),
        "price_time": meta.get("price_time"),
        "spx": meta.get("spx"),
        "bench_level": meta.get("bench_level"),
        "market": meta.get("market") or k["market"],
        "weight": meta.get("weight"),
        "week": meta.get("week"),
        "model": getattr(msg, "model", None) or k["model"],
        "effort": k["effort"],
        "batch": k["batch"],
        "job": job["id"],
        "created_at": job["created_at"],
        "collected_at": _iso(now),
        "status": status,
        "usage": usage_dict(getattr(msg, "usage", None)),
        "cost_usd": round(cost, 5),
        "note": NOTE,
    }
    if data:
        rec.update(data)
    if status == "ret":
        details = getattr(msg, "stop_details", None)
        rec["refusal"] = getattr(details, "category", None)
    return rec


# ------------------------------------------------------------------ sinyal kaydı
def signals(symbol: str | None = None, ok_only: bool = True) -> list[dict[str, Any]]:
    """Kayıtlı sinyaller, yalnızca açık pazarlardan: kapatılan pazarın (BIST) eski sinyalleri
    dosyada kalır ama kartlarda, uyarılarda ve isabet tablosunda görünmez."""
    p = _path(SIGNALS)
    if not p.exists():
        return []
    open_markets = markets()
    out = []
    try:
        lines = p.read_text().splitlines()
    except OSError:
        log.exception("okunamadı: %s", p)
        return []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict) or (ok_only and r.get("status") != "ok"):
            continue
        if (r.get("market") or "abd") not in open_markets:
            continue
        if symbol and r.get("symbol") != symbol:
            continue
        out.append(r)
    return out


def _order(r: dict[str, Any]) -> tuple[str, str]:
    return (str(r.get("as_of") or ""), str(r.get("collected_at") or ""))


def key(market: str, symbol: str) -> str:
    """Sinyal anahtarı: aynı sembol iki pazarda olabilir."""
    return f"{market}:{symbol}"


def rkey(r: dict[str, Any]) -> str:
    return key(r.get("market") or "abd", r["symbol"])


def latest_by_key() -> dict[str, dict[str, Any]]:
    """Her hissenin en son geçerli sinyali (veri gününe, sonra toplanma zamanına göre)."""
    out: dict[str, dict[str, Any]] = {}
    for r in signals():
        k = rkey(r)
        cur = out.get(k)
        if cur is None or _order(r) >= _order(cur):
            out[k] = r
    return out


def latest(symbol: str, market: str = "abd") -> dict[str, Any] | None:
    return latest_by_key().get(key(market, symbol))


# ------------------------------------------------------------------ sayfa
MODEL_NAMES = {"claude-sonnet-5-5": "Claude Sonnet 5.5", "claude-opus-5-5": "Claude Opus 5.5"}
TONES = {"AL": "pos", "TUT": "info", "SAT": "neg"}
FRESH_DAYS = 5  # sinyal değişikliği bu kadar gün uyarı olarak gösterilir


def by_key() -> dict[str, list[dict[str, Any]]]:
    """Her hissenin geçerli sinyalleri, eskiden yeniye; anahtar `key(pazar, sembol)`."""
    out: dict[str, list[dict[str, Any]]] = {}
    for r in signals():
        out.setdefault(rkey(r), []).append(r)
    for recs in out.values():
        recs.sort(key=_order)
    return out


def card(recs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Portföy sayfasındaki sinyal kartı: son sinyal ve bir öncekiyle karşılaştırma."""
    if not recs:
        return None
    last, prev = recs[-1], (recs[-2] if len(recs) > 1 else None)
    return {
        **last,
        "tone": TONES.get(last.get("signal"), "info"),
        "model_name": MODEL_NAMES.get(last.get("model"), last.get("model")),
        "label": KINDS.get(last.get("kind"), {}).get("label", ""),
        "as_of_date": _as_date(last.get("as_of")),
        "previous": prev.get("signal") if prev else None,
        "changed": bool(prev and prev.get("signal") != last.get("signal")),
    }


def stock_card(symbol: str, last_day: date | None, market: str = "abd") -> dict[str, Any] | None:
    """Hisse sayfasındaki kutu: son sinyal ve yazılı inceleme. Adayların incelemesi yalnızca
    burada okunur. Beklenti üç ay içindir; hissenin son fiyat gününe göre daha eskisi gösterilmez.
    Yapay zekâ duraklatıldıysa (AI_ENABLED) kutu yok."""
    if not config.AI_ENABLED:
        return None
    mine = [r for r in signals(symbol) if (r.get("market") or "abd") == market]
    c = card(sorted(mine, key=_order))
    if c and last_day and c["as_of_date"] and (last_day - c["as_of_date"]).days > STOCK_CARD_DAYS:
        return None
    return c


def cards() -> dict[str, dict[str, Any]]:
    """Portföy kartları (uyarılar da bunlardan çıkar); anahtar `key(pazar, sembol)`.
    Yapay zekâ duraklatıldıysa (AI_ENABLED) boş."""
    if not config.AI_ENABLED:
        return {}
    return {k: c for k, recs in by_key().items() if (c := card(recs))}


def latest_weekly() -> dict[str, Any] | None:
    if not config.AI_ENABLED:
        return None
    ok = [w for w in weekly() if w.get("status") == "ok"]
    return {**ok[-1], "as_of_date": _as_date(ok[-1].get("as_of"))} if ok else None


def _series(sql: str, params: list[Any]) -> list[tuple[date, float]]:
    out = []
    for r in db.rows(sql, params):
        d, v = _as_date(r["d"]), r["v"]
        if d and isinstance(v, int | float) and math.isfinite(v) and v > 0:
            out.append((d, float(v)))
    return out


def _at(series: list[tuple[date, float]], d: date) -> tuple[date, float] | None:
    """d gününe kadar olan son değer (seri tarihe göre sıralı)."""
    found = None
    for item in series:
        if item[0] > d:
            break
        found = item
    return found


ACCURACY = {
    "abd": {
        "title": "ABD",
        "prices": "SELECT date AS d, adj_close AS v FROM us_prices WHERE ticker = ? ORDER BY 1",
        "table": "us_prices",
        "benches": (
            ("S&P 500", "sp500_daily", "SELECT date AS d, close AS v FROM sp500_daily ORDER BY 1"),
            ("ABD eşit ağırlıklı 500", "us_ew", "SELECT date AS d, idx AS v FROM us_ew ORDER BY 1"),
        ),
    },
    "bist": {
        "title": "BIST",
        "prices": "SELECT date AS d, adj_close AS v FROM bist_prices WHERE symbol = ? ORDER BY 1",
        "table": "bist_prices",
        "benches": (
            (
                "BIST eşit ağırlıklı 100",
                "bist_ew",
                "SELECT date AS d, idx AS v FROM bist_ew ORDER BY 1",
            ),
        ),
    },
}


def _accuracy_group(
    market: str, recs: list[dict[str, Any]], horizons: tuple[int, ...]
) -> dict[str, Any] | None:
    cfg = ACCURACY[market]
    bench_name, bench = None, []
    for name, table, sql in cfg["benches"]:
        if db.has(table):
            bench_name, bench = name, _series(sql, [])
            break
    if not bench or not db.has(cfg["table"]):
        return None
    cpi_pts = _cpi_points() if market == "bist" else []
    rows = []
    cache: dict[str, list[tuple[date, float]]] = {}
    for r in sorted(recs, key=_order, reverse=True):
        d0 = _as_date(r.get("as_of"))
        if d0 is None:
            continue
        if r["symbol"] not in cache:
            cache[r["symbol"]] = _series(cfg["prices"], [r["symbol"]])
        px = cache[r["symbol"]]
        start = _at(px, d0)
        b0 = _at(bench, d0)
        if not start or not b0:
            continue
        i0 = px.index(start)
        row: dict[str, Any] = {
            "symbol": r["symbol"],
            "market": market,
            "signal": r["signal"],
            "confidence": r.get("confidence"),
            "kind": r.get("kind"),
            "as_of": d0,
            "days": len(px) - 1 - i0,
        }
        for h in (*horizons, None):  # None: bugüne kadar
            j = len(px) - 1 if h is None else i0 + h
            if j >= len(px) or j <= i0:
                continue
            d1, v1 = px[j]
            b1 = _at(bench, d1)
            if not b1:
                continue
            ret, bret = v1 / start[1] - 1, b1[1] / b0[1] - 1
            row[f"ex_{h or 'now'}"] = (1 + ret) / (1 + bret) - 1
            row[f"ret_{h or 'now'}"] = ret
            if market == "bist" and h is None:
                # TL getiri üç bazda (fazla getiri ise sepete göre olduğundan bazdan bağımsız)
                three = three_bases(start[1], v1, start[0], d1, cpi_pts)
                row["ret_now_real"], row["ret_now_usd"] = three.get("real"), three.get("usd")
        rows.append(row)
    stats = []
    for label in LABELS:
        sub = [x for x in rows if x["signal"] == label]
        st: dict[str, Any] = {"signal": label, "n": len(sub), "tone": TONES[label]}
        for h in horizons:
            done = [x[f"ex_{h}"] for x in sub if f"ex_{h}" in x]
            st[f"n_{h}"] = len(done)
            st[f"avg_{h}"] = sum(done) / len(done) if done else None
            if label != "TUT" and done:
                hits = sum((x > 0) if label == "AL" else (x < 0) for x in done)
                st[f"hit_{h}"] = hits / len(done)
        stats.append(st)
    return {
        "market": market,
        "title": cfg["title"],
        "bench": bench_name,
        "rows": rows,
        "stats": stats,
        "n": len(rows),
    }


def accuracy(horizons: tuple[int, ...] = (21, HORIZON_DAYS)) -> dict[str, Any]:
    """İleriye dönük isabet, pazar başına: sinyal günündeki kapanıştan N işlem günü sonrasına
    hissenin getirisi, aynı dönemde ölçütün getirisiyle karşılaştırılır (fazla getiri).

    ABD'de ölçüt S&P 500 fiyat endeksi (FRED, temettüsüz); senkronlanmadıysa ABD eşit ağırlıklı
    sepet. BIST'te en likit 100 hissenin eşit ağırlıklı sepeti (sitenin vekili); TL getiri
    ayrıca reel TL ve USD bazında verilir. Hisse getirisi düzeltilmiş kapanıştan. AL'da fazla
    getiri artıysa, SAT'ta eksiyse isabet sayılır; TUT için yalnızca ortalama fazla getiri
    gösterilir. Aynı hisse ve gün için birden çok sinyal varsa (günlük ve haftalık) en son
    toplanan sayılır.
    """
    uniq: dict[tuple[str, str], dict[str, Any]] = {}
    for r in signals():
        k = (rkey(r), str(r.get("as_of")))
        if k not in uniq or _order(r) >= _order(uniq[k]):
            uniq[k] = r
    groups = []
    for market in MARKETS:
        recs = [r for r in uniq.values() if (r.get("market") or "abd") == market]
        g = _accuracy_group(market, recs, horizons)
        if g and (g["n"] or market == "abd"):
            groups.append(g)
    return {"groups": groups, "n": sum(g["n"] for g in groups), "horizons": horizons}


# ------------------------------------------------------------------ planlama
def _portfolio_items(as_of: date, market: str = "abd") -> list[dict[str, Any]]:
    """Portföydeki bir pazarın hisseleri: önce eldekiler (ağırlık sırasıyla), sonra izlenenler.

    Ağırlık portföy sayfasıyla aynıdır: tüm portföyün değeri üzerinden (çok pazarda USD), fiyatı
    elle girilen ya da taramada olmayan pozisyonlar dahil (ADR-041).
    """
    from . import portfolio

    hs = [h for h in portfolio.load().holdings if h.market == market]
    weights = portfolio.current_weights() if any(h.qty > 0 for h in hs) else {}
    held, watch = [], []
    for h in hs:
        base = {"symbol": h.symbol, "market": market}
        if h.qty > 0:
            w = weights.get((market, h.symbol))
            held.append({**base, "role": "portföy", "weight": _num(w) if w is not None else None})
        else:
            watch.append({**base, "role": "izleme", "weight": None})
    held.sort(key=lambda x: -(x["weight"] or 0))
    return held + watch


def top_candidates(n: int = TOP_N) -> list[str]:
    """Likit ABD hisseleri arasında kompozit sırayla ilk n.

    AI_CANDIDATE_EXCHANGE doluysa yalnızca o borsada listelenenler (Nasdaq sembol dizini,
    sitede `us_exchange`). Dizin yoksa NASDAQ için Nasdaq-100 üyeleri; o da yoksa aday yok
    (süzgeç sessizce bütün evrene genişlemez).
    """
    if not db.has("us_screen"):
        return []
    where, args = "liquid AND rank IS NOT NULL", []
    exchange = config.AI_CANDIDATE_EXCHANGE
    if exchange:
        if db.has("us_exchange"):
            # Dizin sınıf hisselerini BRK.B, fiyat tablosu kimi zaman BRK-B yazar
            where += (
                " AND EXISTS (SELECT 1 FROM us_exchange e WHERE upper(e.exchange) = ? AND "
                "e.symbol IN (s.ticker, replace(s.ticker, '-', '.'), replace(s.ticker, '.', '-')))"
            )
            args.append(exchange)
        elif exchange == "NASDAQ" and "indices" in db.columns("us_screen"):
            where += " AND indices LIKE '%NDX100%'"
        else:
            return []
    return [
        r["ticker"]
        for r in db.rows(
            f"SELECT s.ticker FROM us_screen s WHERE {where} ORDER BY s.rank LIMIT ?",
            [*args, n],
        )
    ]


def _liquid_n(market: str = "abd") -> int | None:
    table = SCREENS[market][0]
    if not db.has(table):
        return None
    row = db.one(f"SELECT count(*) AS n FROM {table} WHERE liquid")
    return int(row["n"]) if row else None


def _item(base: dict[str, Any], kind: str, as_of: date) -> dict[str, Any]:
    return {
        **base,
        "kind": kind,
        "as_of": as_of.isoformat(),
        "prio": PRIO[(base["market"], base["role"])],
    }


def plan(kind: str, as_of: date, state: dict[str, Any], today: date) -> list[dict[str, Any]]:
    """ABD işi (günlük ya da haftalık), öncelik sırasıyla.

    Haftalık iş yalnızca portföy ve izleme listesidir: aday ilk 20'ye girdiği gün zaten incelenir,
    sonucu da yalnızca isabet tablosunda görünür. Her Pazar 20 adayı Opus'a yeniden sormak
    haftalık isteklerin en büyük kalemiydi (ADR-040 Değişiklik 3).
    """
    items = _portfolio_items(as_of)
    if kind == "haftalik":
        return [_item(i, "haftalik", as_of) for i in items]
    # günlük: portföy + ilk 20'ye yeni girenler
    mine = {i["symbol"] for i in items}
    top = top_candidates()

    def cand(s: str) -> dict[str, Any]:
        return {"symbol": s, "market": "abd", "role": "aday", "weight": None}

    prev = set((state.get("top") or {}).get("symbols") or [])
    recent = {
        r["symbol"]
        for r in signals()
        if (r.get("market") or "abd") == "abd"
        and (_as_date(r.get("as_of")) or date.min) > today - timedelta(days=CANDIDATE_COOLDOWN_DAYS)
    }
    fresh = [s for s in top if s not in prev and s not in mine and s not in recent]
    return [_item(i, "gunluk", as_of) for i in items] + [
        _item(cand(s), "aday", as_of) for s in fresh[: max(config.AI_MAX_CANDIDATES, 0)]
    ]


def plan_bist(as_of: date, today: date) -> list[dict[str, Any]]:
    """BIST işi: portföy ve izleme, sonra BIST 100 üyeleri (en uzun süredir incelenmeyen önce,
    BIST_COOLDOWN_DAYS içinde incelenen hariç). Hepsi sıraya girer; bütçe kadarı gönderilir,
    kalanı yeni BIST verisi gelince yeniden sıralanır."""
    items = _portfolio_items(as_of, "bist")
    out = [_item(i, "bist", as_of) for i in items]
    cols = db.columns("bist_screen")
    if "in_bist100" not in cols:
        return out
    mine = {i["symbol"] for i in items}
    last: dict[str, str] = {}
    for r in signals():
        if r.get("market") == "bist":
            last[r["symbol"]] = max(last.get(r["symbol"], ""), str(r.get("as_of") or ""))
    cutoff = (today - timedelta(days=BIST_COOLDOWN_DAYS)).isoformat()
    rank = "rank" if "rank" in cols else "NULL AS rank"
    members = [
        m
        for m in db.rows(
            f"SELECT symbol, {rank} FROM bist_screen WHERE coalesce(in_bist100, 0) = 1"
        )
        if m["symbol"] not in mine and last.get(m["symbol"], "") <= cutoff
    ]
    members.sort(
        key=lambda m: (
            last.get(m["symbol"], ""),
            m["rank"] if m["rank"] is not None else 10**6,
            m["symbol"],
        )
    )
    base = {"market": "bist", "role": "BIST 100", "weight": None}
    return out + [_item({**base, "symbol": m["symbol"]}, "bist100", as_of) for m in members]


# Yeni iş aynı gruptaki eski işin yerini alır (yeni veri günü geldiyse eskisi beklemez)
GROUPS = {"gunluk": "abd", "aday": "abd", "haftalik": "hafta", "bist": "bist", "bist100": "bist"}


def merge_queue(
    queue: list[dict[str, Any]], new: list[dict[str, Any]], week: str
) -> list[dict[str, Any]]:
    """Kuyruğa yeni işleri ekler. Yeni iş geldiyse aynı gruptaki eski iş düşer; geçen haftanın
    haftalık işi düşer; aynı hisse ve veri günü iki kez sıradaysa haftalık derin analiz kalır."""
    groups = {GROUPS[i["kind"]] for i in new}
    keep = [
        i
        for i in queue
        if i.get("kind") in GROUPS
        and GROUPS[i["kind"]] not in groups
        and (i["kind"] != "haftalik" or i.get("week") == week)
    ]
    seq = max((i.get("seq", 0) for i in keep), default=0)
    for i in new:
        seq += 1
        keep.append({**i, "seq": seq})
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for i in keep:
        k = (key(i["market"], i["symbol"]), i["as_of"])
        cur = best.get(k)
        if cur is None or (i["kind"] == "haftalik" and cur["kind"] != "haftalik"):
            best[k] = i
    return sorted(best.values(), key=lambda i: (i["prio"], i["seq"]))


def pick(
    queue: list[dict[str, Any]], budget: float, waiting: bool, hold: int | None = None
) -> tuple[list[dict[str, Any]], list[str], float, list[dict[str, Any]]]:
    """Kuyruktan öncelik sırasıyla bütçeye sığan istekler: (istekler, atlananlar, ayrılan tutar,
    kalan kuyruk).

    Sığmayan öğede durulur ki sonrakiler öne geçmesin (gelen sonuçlar bütçeyi açınca sıra ondan
    sürer). Bekleyen iş yoksa bütçe bugün artmayacağından sonraki küçük işler kalan bütçeyi
    kullanabilir. hold: bu öncelik ve sonrası gönderilmez (haftalık özet bekleniyor).
    """
    ctx: dict[tuple[str, date], dict[str, Any]] = {}
    liquid: dict[str, int | None] = {}
    latest_map = latest_by_key()
    reqs: list[dict[str, Any]] = []
    skipped: list[str] = []
    rest: list[dict[str, Any]] = []
    total, stop = 0.0, False
    for item in queue:
        if stop or (hold is not None and item["prio"] >= hold):
            rest.append(item)
            continue
        m, as_of, k = item["market"], date.fromisoformat(item["as_of"]), item["kind"]
        if (m, as_of) not in ctx:
            ctx[(m, as_of)] = us_market(as_of) if m == "abd" else bist_market(as_of)
        if m not in liquid:
            liquid[m] = _liquid_n(m)
        d = dossier(
            item["symbol"],
            item["role"],
            as_of,
            market=m,
            weight=item.get("weight"),
            previous=latest_map.get(key(m, item["symbol"])),
            market_ctx=ctx[(m, as_of)],
            liquid_n=liquid[m],
        )
        if d is None:
            why = "fiyat verisi yok" if item["role"] in OWN_ROLES else "taramada yok"
            skipped.append(f"{item['symbol']}: {why}")
            continue
        cfg = KINDS[k]
        text = message_text(k, d)
        cost = worst_case(cfg["model"], cfg["max_tokens"], system_for(k), text, cfg["batch"])
        if total + cost > budget:
            rest.append(item)
            stop = waiting or bool(reqs)
            continue
        total += cost
        cid = f"{k}-{len(reqs):03d}-" + re.sub(r"[^A-Za-z0-9_-]", "_", item["symbol"])[:40]
        meta = {
            "cid": cid,
            "kind": k,
            "market": m,
            "symbol": item["symbol"],
            "role": item["role"],
            "as_of": item["as_of"],
            "price": d["screen"].get("close")
            or (d["prices"][-1]["close"] if d["prices"] else None),
            "weight": item.get("weight"),
            "week": item.get("week"),
        }
        if m == "abd":
            meta["spx"] = sp500_level(as_of)
        else:
            meta["bench_level"] = (ctx[(m, as_of)].get("bist_ew") or {}).get("level")
        reqs.append({"custom_id": cid, "params": params(k, text), "meta": meta, "cost": cost})
    return reqs, skipped, total, rest


# ------------------------------------------------------------------ Batch API
def _client() -> Any:
    """Bütün Claude istekleri buradan geçer; duraklatılmışken istemci hiç kurulmaz (ADR-048)."""
    if not config.AI_ENABLED:
        raise RuntimeError("yapay zekâ duraklatıldı (AI_ENABLED)")
    import anthropic

    return anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, max_retries=3)


def _counts(reqs: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in reqs:
        out[r["meta"]["kind"]] = out.get(r["meta"]["kind"], 0) + 1
    return out


def submit(
    client: Any, reqs: list[dict[str, Any]], reserved: float, now: datetime
) -> dict[str, Any]:
    """Batch işini gönderir ve kaydeder. Bir iş birden çok türü (ABD, BIST, haftalık) taşır."""
    batch = client.messages.batches.create(
        requests=[{"custom_id": r["custom_id"], "params": r["params"]} for r in reqs]
    )
    job = {
        "id": batch.id,
        "kind": "toplu",
        "batch": True,
        "kinds": _counts(reqs),
        "day": ist_day(now),
        "as_of": max(r["meta"]["as_of"] for r in reqs),
        "created_at": _iso(now),
        "status": "gönderildi",
        "reserved": round(reserved, 4),
        "cost": None,
        "items": {r["custom_id"]: r["meta"] for r in reqs},
    }
    jobs = _jobs()
    jobs.append(job)
    _write(JOBS, _prune(jobs, now))
    return job


def _prune(jobs: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    cutoff = (now - timedelta(days=KEEP_JOB_DAYS)).isoformat()
    return [j for j in jobs if j.get("status") == "gönderildi" or j.get("created_at", "") >= cutoff]


def _is_batch(job: dict[str, Any]) -> bool:
    return bool(job.get("batch") or KINDS.get(job.get("kind"), {}).get("batch"))


def collect(client: Any, now: datetime | None = None) -> list[dict[str, Any]]:
    """Biten Batch işlerinin sonuçlarını sinyal kaydına yazar; işin gerçek maliyetini işler."""
    now = now or _now()
    jobs = _jobs()
    done = []
    for job in jobs:
        if job.get("status") != "gönderildi" or not _is_batch(job):
            continue
        try:
            b = client.messages.batches.retrieve(job["id"])
        except Exception as e:
            log.warning("Batch okunamadı %s: %s", job["id"], type(e).__name__)
            if getattr(e, "status_code", None) == 404:  # silinmiş iş: ücret çıkmaz
                job.update(status="hata", cost=0.0, collected_at=_iso(now))
                done.append(job)
            continue
        if getattr(b, "processing_status", None) != "ended":
            continue
        records, cost, outcome = [], 0.0, {}
        for res in client.messages.batches.results(job["id"]):
            meta = job["items"].get(res.custom_id)
            if meta is None:
                continue
            kind = meta.get("kind", job["kind"])
            rtype = res.result.type
            if rtype == "succeeded":
                msg = res.result.message
                c = cost_of(getattr(msg, "model", None), msg.usage, batch=True)
                cost += c
                rec = _record({**job, "kind": kind}, meta, msg, c, now)
                records.append(rec)
                outcome[rec["status"]] = outcome.get(rec["status"], 0) + 1
            else:
                # errored / canceled / expired: ücretlendirilmez, sinyal yok
                meta["error"] = rtype
                outcome[rtype] = outcome.get(rtype, 0) + 1
        _append(records)
        job.update(status="toplandı", cost=round(cost, 5), collected_at=_iso(now), outcome=outcome)
        done.append(job)
    if done:
        _write(JOBS, _prune(jobs, now))
    return done


# ------------------------------------------------------------------ akışlı istekler
def _stream(client: Any, **kw: Any) -> Any:
    """Batch dışı istek: uzun yanıt için akışla, ret olursa sunucu tarafı yedek modelle."""
    with client.beta.messages.stream(**kw, betas=[FALLBACK_BETA], fallbacks="default") as stream:
        return stream.get_final_message()


def relook(
    symbol: str,
    client: Any | None = None,
    now: datetime | None = None,
    trigger: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tek hisseyi hemen yeniden değerlendirir (normal istek, tam fiyat)."""
    now = now or _now()
    day = ist_day(now)
    ds = data_status(now)
    if not ds["as_of"]:
        return {"status": "veri yok"}
    if not ds["fresh"]:
        return {"status": "veri eski", "as_of": str(ds["as_of"])}
    as_of = ds["as_of"]
    q = realtime.quote(symbol)
    live = None
    if q and q["date"] > as_of:
        live = _clean(
            {
                "last": q.get("last"),
                "time_ny": q.get("time_ny"),
                "date": q["date"],
                "prev_close": q.get("prev_close"),
            }
        )
        if trigger:
            live["trigger"] = trigger
    item = next((i for i in _portfolio_items(as_of) if i["symbol"] == symbol), None)
    role = item["role"] if item else "aday"
    d = dossier(
        symbol,
        role,
        as_of,
        weight=item.get("weight") if item else None,
        previous=latest(symbol),
        live=live,
        liquid_n=_liquid_n(),
    )
    if d is None:
        why = "fiyat verisi yok" if role in OWN_ROLES else "taramada yok"
        return {"status": why, "symbol": symbol}
    text = message_text("yeniden", d)
    cfg = KINDS["yeniden"]
    reserve = worst_case(cfg["model"], cfg["max_tokens"], SYSTEM, text, batch=False)
    if reserve > remaining(day):
        return {"status": "bütçe", "need": round(reserve, 3), "left": round(remaining(day), 3)}
    client = client or _client()
    job = {
        "id": f"yeniden-{now.strftime('%Y%m%dT%H%M%S')}-{symbol}",
        "kind": "yeniden",
        "day": day,
        "as_of": as_of.isoformat(),
        "created_at": _iso(now),
        "status": "gönderildi",
        "reserved": round(reserve, 4),
        "cost": None,
    }
    jobs = _jobs()
    jobs.append(job)
    _write(JOBS, jobs)  # istek sürerken tutar ayrılmış görünsün
    try:
        msg = _stream(client, **params("yeniden", text))
    except Exception:
        job.update(status="hata", cost=0.0)
        _write(JOBS, _prune(jobs, now))
        raise
    cost = cost_of(getattr(msg, "model", None), msg.usage, batch=False)
    meta = {
        "cid": "1",
        "market": "abd",
        "symbol": symbol,
        "role": role,
        "as_of": (live or {}).get("date") or as_of.isoformat(),
        "price": (live or {}).get("last") or d["screen"].get("close"),
        "price_source": "anlık" if live else "kapanış",
        "price_time": (live or {}).get("time_ny"),
        "spx": sp500_level(as_of),
    }
    rec = _record(job, meta, msg, cost, now)
    _append([rec])
    job.update(status="toplandı", cost=round(cost, 5), collected_at=_iso(now))
    _write(JOBS, _prune(jobs, now))
    return {"status": rec["status"], "symbol": symbol, "signal": rec.get("signal"), "cost": cost}


def crossed(sig: dict[str, Any], last: float) -> list[dict[str, Any]]:
    out = []
    for t in sig.get("triggers") or []:
        p = t.get("price")
        if not isinstance(p, int | float):
            continue
        if (t.get("direction") == "altına" and last <= p) or (
            t.get("direction") == "üstüne" and last >= p
        ):
            out.append(t)
    return out


def relook_due(client: Any | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    """Seans içi fiyat, portföydeki hissenin son sinyalindeki tetik seviyesini geçtiyse yeniden
    değerlendirir. Her tetik günde bir kez; günde en fazla AI_MAX_RELOOKS istek."""
    now = now or _now()
    if not _ready() or config.AI_MAX_RELOOKS <= 0:
        return []
    from . import portfolio

    day = ist_day(now)
    out = []
    with _exclusive() as ok:
        if not ok:
            return []
        state = _read(STATE, {})
        rl = state.get("relooks") if isinstance(state.get("relooks"), dict) else {}
        if rl.get("day") != day:
            rl = {"day": day, "done": []}
        latest_map = latest_by_key()
        for h in portfolio.load().holdings:
            if h.market != "abd" or len(rl["done"]) >= config.AI_MAX_RELOOKS:
                continue
            sig, q = latest_map.get(key("abd", h.symbol)), realtime.quote(h.symbol)
            if not sig or not q or str(q["date"]) <= str(sig.get("as_of")):
                continue
            for t in crossed(sig, q["last"]):
                tk = f"{h.symbol}|{t['direction']}|{t['price']}"
                if tk in rl["done"] or len(rl["done"]) >= config.AI_MAX_RELOOKS:
                    continue
                rl["done"].append(tk)
                state["relooks"] = rl
                _write(STATE, state)
                try:
                    out.append(relook(h.symbol, client, now, trigger=t))
                except Exception as e:  # bir hissenin hatası ötekileri durdurmasın
                    log.exception("yeniden değerlendirme başarısız: %s", h.symbol)
                    out.append({"status": "hata", "symbol": h.symbol, "type": type(e).__name__})
                break  # aynı hisse için tek istek
    return out


def summary_input(week: str) -> dict[str, Any] | None:
    """Haftalık özet için girdi: portföy pozisyonları ve bu haftanın derin analiz sinyalleri."""
    deep = {
        r["symbol"]: r
        for r in signals()
        if r.get("kind") == "haftalik"
        and r.get("week") == week
        and r.get("role") != "aday"
        and (r.get("market") or "abd") == "abd"
    }
    if not deep:
        return None
    positions = []
    for r in sorted(deep.values(), key=lambda x: -(x.get("weight") or 0)):
        s = screen_row(r["symbol"]) or {}
        positions.append(
            _clean(
                {
                    "symbol": r["symbol"],
                    "role": r.get("role"),
                    "weight": r.get("weight"),
                    "sector": s.get("sector"),
                    "ret_1m": s.get("ret_1m"),
                    "ret_12m": s.get("ret_12m"),
                    "vol_1y": s.get("vol_1y"),
                    "signal": r.get("signal"),
                    "confidence": r.get("confidence"),
                    "summary": r.get("summary"),
                    "risks": r.get("risks"),
                    "triggers": r.get("triggers"),
                }
            )
        )
    as_of = max(str(r.get("as_of")) for r in deep.values())
    return {
        "week": week,
        "as_of": as_of,
        "positions": positions,
        "market": us_market(date.fromisoformat(as_of)),
    }


def check_summary(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict) or not isinstance(data.get("summary"), str):
        return None
    positions = [
        {
            "symbol": str(p["symbol"])[:12],
            "signal": p["signal"],
            "note": str(p.get("note", ""))[:400],
        }
        for p in data.get("positions") or []
        if isinstance(p, dict) and p.get("signal") in LABELS and p.get("symbol")
    ]
    return {
        "summary": data["summary"].strip()[:3000],
        "positions": positions,
        "risks": _strs(data.get("risks")),
        "data_notes": _strs(data.get("data_notes")),
    }


def weekly_summary(client: Any, week: str, now: datetime) -> dict[str, Any]:
    inp = summary_input(week)
    if inp is None:
        return {"status": "derin analiz yok"}
    text = "Haftalık portföy verisi (JSON):\n" + json.dumps(
        inp, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str
    )
    day = ist_day(now)
    reserve = worst_case(SUMMARY["model"], SUMMARY["max_tokens"], SUMMARY_SYSTEM, text, False)
    if reserve > remaining(day):
        return {"status": "bütçe", "need": round(reserve, 3), "left": round(remaining(day), 3)}
    job = {
        "id": f"ozet-{week}",
        "kind": "ozet",
        "day": day,
        "as_of": inp["as_of"],
        "created_at": _iso(now),
        "status": "gönderildi",
        "reserved": round(reserve, 4),
        "cost": None,
    }
    jobs = _jobs()
    jobs.append(job)
    _write(JOBS, jobs)
    try:
        msg = _stream(
            client,
            model=SUMMARY["model"],
            max_tokens=SUMMARY["max_tokens"],
            system=[
                {"type": "text", "text": SUMMARY_SYSTEM, "cache_control": {"type": "ephemeral"}}
            ],
            messages=[{"role": "user", "content": text}],
            output_config={
                "effort": SUMMARY["effort"],
                "format": {"type": "json_schema", "schema": SUMMARY_SCHEMA},
            },
        )
    except Exception:
        job.update(status="hata", cost=0.0)
        _write(JOBS, _prune(jobs, now))
        raise
    cost = cost_of(getattr(msg, "model", None), msg.usage, batch=False)
    status, data = parse(msg, check_summary)
    job.update(status="toplandı", cost=round(cost, 5), collected_at=_iso(now))
    _write(JOBS, _prune(jobs, now))
    entry = {
        "week": week,
        "as_of": inp["as_of"],
        "created_at": _iso(now),
        "model": getattr(msg, "model", None) or SUMMARY["model"],
        "effort": SUMMARY["effort"],
        "status": status,
        "cost_usd": round(cost, 5),
        "note": NOTE,
        **(data or {}),
    }
    weekly = _read(WEEKLY, [])
    weekly = [w for w in (weekly if isinstance(weekly, list) else []) if w.get("week") != week]
    weekly.append(entry)
    _write(WEEKLY, weekly[-KEEP_WEEKLY:])
    return {"status": status, "week": week, "cost": cost}


def weekly() -> list[dict[str, Any]]:
    w = _read(WEEKLY, [])
    return w if isinstance(w, list) else []


# ------------------------------------------------------------------ çalıştırma
def markets() -> tuple[str, ...]:
    """Claude'un incelediği pazarlar (AI_MARKETS); yalnızca ABD olabilir (AI_ALLOWED_MARKETS)."""
    return tuple(m for m in MARKETS if m in config.AI_MARKETS)


def _ready() -> bool:
    return config.AI_ENABLED and bool(config.ANTHROPIC_API_KEY) and config.AI_DAILY_BUDGET_USD > 0


def iso_week(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def _fmt(ds: dict[str, Any]) -> dict[str, Any]:
    return {k: str(v) if v is not None else None for k, v in ds.items()}


def _deep_open(queue: list[dict[str, Any]], jobs: list[dict[str, Any]]) -> bool:
    """Haftalık derin analizde portföy hissesi sırada ya da sonucu bekleniyor mu?"""

    def deep(i: dict[str, Any]) -> bool:
        return i.get("kind") == "haftalik" and i.get("role") != "aday"

    return any(deep(i) for i in queue) or any(
        j.get("status") == "gönderildi" and any(deep(m) for m in (j.get("items") or {}).values())
        for j in jobs
    )


def run(
    client: Any | None = None, now: datetime | None = None, dry: bool = False
) -> dict[str, Any]:
    """Zamanlanmış görev: sonuçları toplar; yeni veri günü geldiyse (ABD, BIST) ve Pazar günü
    (haftalık) işleri kuyruğa ekler; haftalık portföy sonuçları geldiyse özeti yazdırır;
    kuyruktan bugünkü bütçeye sığanları tek Batch işiyle gönderir."""
    now = now or _now()
    out: dict[str, Any] = {"note": NOTE}
    if not dry and not config.AI_ENABLED:
        return {**out, "status": "duraklatıldı"}
    if not dry and not config.ANTHROPIC_API_KEY:
        return {**out, "status": "anahtar yok"}
    with _exclusive() as ok:
        if not ok:
            return {**out, "status": "başka çalıştırma sürüyor"}
        if not dry:
            client = client or _client()
            out["collected"] = [
                {"id": j["id"], "kind": j["kind"], "cost": j["cost"], "outcome": j.get("outcome")}
                for j in collect(client, now)
            ]
        ds = {m: data_status(now, m) for m in markets()}
        if "abd" in ds:
            out["data"] = _fmt(ds["abd"])
        if "bist" in ds:
            out["data_bist"] = _fmt(ds["bist"])
        if not any(x["fresh"] for x in ds.values()):
            # Veri çekme anahtarları girilmemiş olabilir (ADR-040 Engeller 1): sinyal üretilmez
            return {**out, "status": "veri eski"}
        if not dry and config.AI_DAILY_BUDGET_USD <= 0:
            return {**out, "status": "bütçe kapalı"}
        state = _read(STATE, {})
        today = now.astimezone(IST).date()
        day, week = ist_day(now), iso_week(today)
        new: list[dict[str, Any]] = []
        if "abd" in ds and ds["abd"]["fresh"]:
            a: date = ds["abd"]["as_of"]
            if dry or state.get("daily_as_of") != a.isoformat():
                new += plan("gunluk", a, state, today)
                state["daily_as_of"] = a.isoformat()
                state["top"] = {"as_of": a.isoformat(), "symbols": top_candidates()}
            if today.weekday() == 6 and (dry or state.get("weekly_week") != week):
                new += [{**i, "week": week} for i in plan("haftalik", a, state, today)]
                state["weekly_week"] = week
        if "bist" in ds and ds["bist"]["fresh"]:
            b: date = ds["bist"]["as_of"]
            if dry or state.get("bist_as_of") != b.isoformat():
                new += plan_bist(b, today)
                state["bist_as_of"] = b.isoformat()
        # Kapatılan pazarın (AI_MARKETS) bekleyen işleri düşer
        old = [i for i in state.get("queue") or [] if i.get("market", "abd") in ds]
        queue = merge_queue(old, new, week)
        if dry:
            return {**out, **_dry(queue, day), "status": "kuru"}
        jobs = _jobs()
        waiting = any(j.get("status") == "gönderildi" and _is_batch(j) for j in jobs)
        hold = None
        wk = state.get("weekly_week")
        if wk and state.get("summary_week") != wk:
            if _deep_open(queue, jobs):
                hold = SUMMARY_PRIO  # adaylar ve BIST 100 portföy özetinden sonra
            else:
                out["summary"] = weekly_summary(client, wk, now)
                if out["summary"]["status"] != "bütçe":
                    state["summary_week"] = wk
                elif waiting:
                    hold = SUMMARY_PRIO
        reqs, skipped, reserved, rest = pick(queue, remaining(day), waiting, hold)
        out["skipped"], out["submitted"] = skipped, []
        if reqs:
            job = submit(client, reqs, reserved, now)
            out["submitted"].append(
                {
                    "id": job["id"],
                    "n": len(reqs),
                    "kinds": job["kinds"],
                    "reserved": job["reserved"],
                }
            )
        state["queue"] = rest
        _write(STATE, state)
        out["queued"] = len(rest)
        out["spent_today"] = round(spent(day), 4)
        out["spent_detail"] = spend_breakdown(day)
        return {**out, "status": "tamam"}


def _dry(queue: list[dict[str, Any]], day: str) -> dict[str, Any]:
    """Kuru çalıştırma: kuyruğun tamamı türlere göre en kötü maliyetiyle ve bugünkü kalan
    bütçeyle şimdi gönderilecek ilk iş."""
    reqs, skipped, _, _ = pick(queue, float("inf"), waiting=False)
    plans: dict[str, dict[str, Any]] = {}
    for r in reqs:
        k = r["meta"]["kind"]
        e = plans.setdefault(k, {"kind": k, "symbols": [], "worst_case_usd": 0.0})
        e["symbols"].append(r["meta"]["symbol"])
        e["worst_case_usd"] += r["cost"]
    for e in plans.values():
        e["worst_case_usd"] = round(e["worst_case_usd"], 3)
    left = max(config.AI_DAILY_BUDGET_USD - spent(day), 0.0)
    first, total = [], 0.0
    for r in reqs:
        if total + r["cost"] > left:
            break
        total += r["cost"]
        first.append(f"{r['meta']['market']}:{r['meta']['symbol']}")
    return {
        "plan": list(plans.values()),
        "skipped": skipped,
        "first_batch": {"symbols": first, "worst_case_usd": round(total, 3), "budget_left": left},
    }


def status(now: datetime | None = None) -> dict[str, Any]:
    now = now or _now()
    day = ist_day(now)
    jobs = _jobs()
    state = _read(STATE, {})
    queue = state.pop("queue", None) or []
    by_kind: dict[str, int] = {}
    for i in queue:
        by_kind[i.get("kind", "?")] = by_kind.get(i.get("kind", "?"), 0) + 1
    return {
        "enabled": config.AI_ENABLED,
        "configured": bool(config.ANTHROPIC_API_KEY),
        "budget_usd": config.AI_DAILY_BUDGET_USD,
        "markets": list(markets()),
        "candidate_exchange": config.AI_CANDIDATE_EXCHANGE or None,
        "spent_today": round(spent(day, jobs), 4),
        "spent_detail": spend_breakdown(day, jobs),
        "pending": [j["id"] for j in jobs if j.get("status") == "gönderildi"],
        "queue": by_kind,
        "data": {m: _fmt(data_status(now, m)) for m in MARKETS},
        "state": state,
        "latest": {
            k: {f: r.get(f) for f in ("as_of", "signal", "confidence", "kind")}
            for k, r in sorted(latest_by_key().items())
        },
    }


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser(description="Claude ile ABD tarama sinyali (ADR-040)")
    ap.add_argument("--durum", action="store_true", help="işler, harcama ve son sinyaller")
    ap.add_argument("--kuru", action="store_true", help="göndermeden planı ve en kötü maliyeti yaz")
    ap.add_argument("--yeniden", metavar="SEMBOL", help="tek hisseyi hemen yeniden değerlendir")
    args = ap.parse_args()
    if args.durum:
        print(json.dumps(status(), ensure_ascii=False, indent=1, default=str))
        return
    if args.yeniden:
        if not _ready():
            why = "anahtar ya da bütçe yok" if config.AI_ENABLED else "duraklatıldı"
            print({"status": why})
            raise SystemExit(1)
        with _exclusive() as ok:
            if not ok:
                print({"status": "başka çalıştırma sürüyor"})
                return
            print(relook(args.yeniden.strip().upper()))
        return
    try:
        out = run(dry=args.kuru)
    except Exception as e:
        # Anahtar ya da istek ayrıntısı yazılmaz; yalnızca hata türü ve HTTP durumu
        print({"status": "hata", "type": type(e).__name__, "http": getattr(e, "status_code", None)})
        raise SystemExit(1) from None
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    if out.get("collected"):
        from . import notify

        print(notify.run())  # yeni sinyaller portföy uyarısı olarak telefona


if __name__ == "__main__":
    main()
