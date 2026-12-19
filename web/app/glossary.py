"""Finans bilmeyen biri için kavramlar: sitede ipucu ve Rehber sayfasında kullanılır."""

from __future__ import annotations

# anahtar -> (başlık, kısa açıklama, uzun açıklama ve örnek)
TERMS: dict[str, tuple[str, str, str]] = {
    "nominal": (
        "Nominal getiri",
        "Fiyatın TL (ya da dolar) olarak ne kadar değiştiği. Enflasyonu hesaba katmaz.",
        "100 TL'ye aldığınız hisse 150 TL olduysa nominal getiri %50'dir. Ekranda gördüğünüz "
        "fiyat değişimi budur. Ama aynı sürede her şeyin fiyatı da arttıysa, bu %50 sizi "
        "gerçekte zenginleştirmemiş olabilir. Bunu reel getiri gösterir.",
    ),
    "reel": (
        "Reel getiri",
        "Enflasyondan arındırılmış getiri: paranızın satın alma gücü ne kadar değişti?",
        "Hesap: (1 + nominal getiri) ÷ (1 + enflasyon) − 1. Örnek: hisse bir yılda %50 "
        "kazandırdı, aynı yıl fiyatlar (TÜFE) %60 arttı. 1,50 ÷ 1,60 − 1 = −%6,25. Cebinizdeki "
        "TL artmış ama onunla alabildiğiniz şey azalmış; reel olarak kaybetmişsiniz. Grafikte "
        "'Reel TL' seçince geçmiş fiyatlar bugünün TL'sine çevrilir: 2010'daki 5 TL, bugünün "
        "fiyatlarıyla kaç TL ediyorsa o gösterilir. Yükselen bir reel çizgi gerçek kazançtır.",
    ),
    "usd": (
        "Dolar bazlı getiri",
        "Değeri her gün o günkü dolar kuruna bölerek hesaplanan getiri.",
        "TL değer kaybederken hisse fiyatları TL olarak yükselir; bu yükselişin bir kısmı "
        "yalnızca kur etkisidir. Dolar bazında bakmak, 'TL'yi dolara çevirip tutsaydım ne "
        "olurdu?' sorusuyla kıyaslar. Örnek: hisse 10 TL'den 20 TL'ye çıktı (%100), dolar da "
        "5 TL'den 10 TL'ye çıktı. Dolar bazında hisse 2 $'dan 2 $'a: getiri sıfır.",
    ),
    "tufe": (
        "TÜFE (enflasyon)",
        "Tüketici fiyat endeksi: market, kira, ulaşım gibi bir sepetin fiyat değişimi.",
        "TÜİK her ay yayımlar ve bir ay gecikmeyle gelir. Henüz açıklanmamış son ay için "
        "enflasyon, bir önceki ayın artış hızı sürdürülerek tahmin edilir; aksi halde bugüne "
        "kadarki her reel getiri bir ay eksik enflasyonla hesaplanır ve olduğundan yüksek "
        "görünürdü. Resmî veri açıklanınca tahmin yerini ona bırakır. 2005 öncesi için OECD'nin "
        "aynı seriyi geriye uzattığı veriyi kullanıyoruz.",
    ),
    "cagr": (
        "Yıllık bileşik getiri",
        "Toplam getirinin, her yıl aynı hızla büyüseydi yıllık kaç olacağı.",
        "10 yılda 4 katına çıkan yatırım (%300 toplam getiri) yılda ortalama %14,9 büyümüş "
        "demektir, çünkü 1,149 üzeri 10 ≈ 4. Farklı uzunluktaki dönemleri kıyaslamanın en "
        "adil yolu budur.",
    ),
    "vol": (
        "Oynaklık",
        "Fiyatın ne kadar sert dalgalandığı, yıllık olarak.",
        "Günlük değişimlerin yayılımından hesaplanır. %20 oynaklık sakin, %50 üstü çok "
        "hareketli bir hisse demektir. Kabaca, yılların çoğunda fiyatın bu oran kadar yukarı "
        "ya da aşağı sapması olağandır. Yüksek oynaklık hem fırsat hem sinir demektir.",
    ),
    "max_dd": (
        "En büyük düşüş",
        "Bir zirveden sonraki en derin düşüş.",
        "−%60 ise, en tepeden alan biri bir noktada parasının %60'ını kâğıt üzerinde "
        "kaybetmiştir. Düşüşten geri dönmek düşüşten daha zordur: %50 kaybı telafi etmek için "
        "%100, %60 kaybı telafi etmek için %150 yükseliş gerekir. 'Bu hisseyi tutarken en kötü "
        "ne yaşardım?' sorusunun cevabıdır.",
    ),
    "drawdown": (
        "Zirveden uzaklık grafiği",
        "Her gün, o güne kadarki en yüksek değerin ne kadar altında olunduğu.",
        "Sıfır çizgisi yeni zirve demektir. Grafiğin aşağı sarktığı yerler zor dönemlerdir; "
        "sıfıra dönmesi ne kadar sürdüyse toparlanma o kadar uzun sürmüştür.",
    ),
    "recovery": (
        "Toparlanma süresi",
        "En büyük düşüşün dibinden eski zirveye dönüşün sürdüğü zaman.",
        "Henüz dönülmediyse 'dönmedi' yazar. Uzun toparlanma, sabırla tutmanın bedelidir.",
    ),
    "pos_months": (
        "Kazandıran ay oranı",
        "Ayların yüzde kaçında değer arttı?",
        "%55 ise, her 100 ayın 55'inde kazanç, 45'inde kayıp vardır. Uzun vadede iyi giden "
        "hisseler bile ayların çoğunda kaybettirebilir.",
    ),
    "pe": (
        "F/K (Fiyat/Kazanç)",
        "Piyasa değeri, son 12 aylık net kârın kaç katı?",
        "F/K 8 ise, şirket bugünkü kârıyla piyasa değeri kadar parayı 8 yılda kazanır. Düşük "
        "F/K ucuzluk olabileceği gibi piyasanın kârın düşeceğini beklediğini de gösterebilir. "
        "Yüksek enflasyonda muhasebe kârları (enflasyon düzeltmesi, kur farkları) dalgalandığı "
        "için F/K'ya tek başına güvenmeyin.",
    ),
    "pb": (
        "PD/DD (Piyasa değeri / Defter değeri)",
        "Borsa değeri, şirketin muhasebedeki net varlığının (özkaynak) kaç katı?",
        "1'in altı, şirketin borsada defterdeki net varlığından ucuza fiyatlandığını gösterir. "
        "Bankalar ve holdingler gibi varlığı ağır şirketlerde daha anlamlıdır.",
    ),
    "roe": (
        "Özkaynak kârlılığı (ROE)",
        "Ortakların şirkette bıraktığı her 100 TL'ye yılda kaç TL kâr düşüyor?",
        "Net kâr ÷ özkaynak. Türkiye'de enflasyonun altında kalan ROE, şirketin reel olarak "
        "değer kaybettirdiği anlamına gelebilir.",
    ),
    "op_margin": (
        "Faaliyet marjı",
        "Satışların yüzde kaçı esas faaliyetten kâra dönüşüyor?",
        "100 TL'lik satıştan 15 TL faaliyet kârı kalıyorsa marj %15'tir. Rakiplere göre "
        "yüksek ve istikrarlı marj, güçlü bir işin işaretidir.",
    ),
    "debt_to_equity": (
        "Borç / özkaynak",
        "Finansal borç, özkaynağın kaç katı?",
        "1'in üstü şirketin ortaklarının parasından fazla borçla çalıştığını gösterir. Faiz "
        "ve kur şoklarında yüksek borç risklidir.",
    ),
    "momentum": (
        "Momentum",
        "Son 12 ayın getirisi (son ay hariç).",
        "Güçlü giden hisselerin bir süre daha güçlü gitme eğilimine dayanan, akademik olarak "
        "çok incelenmiş bir göstergedir. Son ay, kısa vadeli geri dönüşleri dışarıda bırakmak "
        "için çıkarılır.",
    ),
    "scores": (
        "Radar skorları",
        "Hissenin likit hisseler arasında 0 (en kötü) ile 1 (en iyi) arasındaki sırası.",
        "Değer (ucuzluk), kalite (kârlılık, borç), büyüme (BIST'te reel, ABD'de dolar bazında "
        "son 12 ay satış artışı), momentum ve "
        "risk (düşük oynaklık) için ayrı ayrı hesaplanır; bileşik skor bunların ortalamasıdır. "
        "0,90, hissenin o ölçüde hisselerin %90'ından iyi olduğu anlamına gelir. Bu bir "
        "tarama sinyalidir, al-sat önerisi değildir.",
    ),
    "fscore": (
        "Piotroski F-skoru",
        "Bilançonun bir yıl öncesine göre güçlenip güçlenmediğini dokuz evet/hayır sorusuyla ölçer.",
        "Her 'evet' bir puandır. Kârlılık (4): dönem kârı var mı, faaliyetten nakit geliyor mu, "
        "varlık kârlılığı arttı mı, nakit akışı kârdan büyük mü? Bilanço (3): uzun vadeli borcun "
        "varlıklara oranı artmadı mı, cari oran yükseldi mi, nakit karşılığı yeni pay "
        "ihraç edilmedi mi (bedelsiz sayılmaz)? Verimlilik (2): brüt marj ve varlık devir hızı "
        "arttı mı? Karşılaştırma raporun kendi önceki dönem sütunlarıyla yapılır; enflasyon "
        "muhasebesinde iki sütun da aynı satın alma gücündedir. 8-9 güçlenen, 0-2 zayıflayan "
        "bilançoya işaret eder. '7 / 9' yazıyorsa dokuz sorudan yedisi geçilmiştir; payda "
        "dokuzdan küçükse bazı sorular veri eksikliğinden yanıtlanamamıştır.",
    ),
    "adjusted": (
        "Düzeltilmiş fiyat",
        "Bedelsiz, bölünme ve temettü sonrası fiyat kırılmaları giderilmiş fiyat.",
        "%100 bedelsizde hisse fiyatı yarıya iner ama sizin hisse sayınız iki katına çıkar; "
        "servetiniz değişmez. Düzeltme yapılmasa grafik o gün −%50 gösterirdi. Düzeltilmiş "
        "fiyat, hisseyi baştan beri tutan birinin gerçek getirisini gösterir.",
    ),
    "market": (
        "Piyasa (eşit ağırlıklı)",
        "Her ay en çok işlem gören hisselerden kurulan, eşit ağırlıklı endeks.",
        "Borsa İstanbul'da her ay, bir önceki ayın en yüksek işlem hacimli 100 hissesi (BIST "
        "100'e benzer bir sepet), ABD'de 500 hissesi eşit tutarlarla alınmış gibi hesaplanır ve "
        "ay sonunda sepet yenilenir. Bir hissenin 'genel piyasadan' iyi mi kötü mü gittiğini "
        "görmek için kullanılır. Resmî BIST 100 endeks verisi lisanslı olduğu için kendi vekil "
        "endeksimizi hesaplıyoruz. ABD'de evren bugünkü S&P 500 ve Nasdaq-100 üyeleridir; batan "
        "şirketler dahil olmadığı için geçmiş getiriyi olduğundan iyi gösterebilir.",
    ),
    "relative": (
        "Piyasaya karşı",
        "Hisse ve piyasa, seçili dönemin başında 100 kabul edilir.",
        "İki çizgi arasındaki açıklık, hissenin piyasadan ne kadar ayrıştığını gösterir. "
        "Hisse çizgisi üstteyse piyasayı yenmiştir.",
    ),
    "crisis": (
        "Kriz bantları",
        "Grafikteki gölgeli alanlar: Türkiye'yi ve dünyayı sarsan şok dönemleri.",
        "Başlangıç şokun ilk günü ya da piyasa zirvesi, bitiş ise piyasanın dip yaptığı ya da "
        "politika yanıtının geldiği gündür; pencereler yaklaşıktır. Hisselerin krizlerde nasıl "
        "davrandığı, bir sonraki krizde ne bekleyebileceğinize dair ipucu verir.",
    ),
    "after_1y": (
        "Krizden 1 yıl sonra",
        "Kriz penceresinin sonunda alan birinin bir yıl sonraki getirisi.",
        "Krizler çoğu zaman en iyi alım fırsatlarını da yaratmıştır; ama her zaman değil.",
    ),
    "kap": (
        "KAP bildirimleri",
        "Kamuyu Aydınlatma Platformu: şirketlerin yasal olarak yapmak zorunda olduğu açıklamalar.",
        "Özel durum açıklamaları (yeni iş, dava, sermaye artırımı, pay geri alımı...), "
        "finansal raporlar ve diğer bildirimler buradan yayımlanır. Fiyatı etkileyen haberlerin "
        "ilk ve resmî kaynağıdır.",
    ),
    "sec": (
        "SEC başvuruları",
        "ABD şirketlerinin ABD Sermaye Piyasası Kurulu'na (SEC) verdiği belgeler.",
        "10-K yıllık rapor, 10-Q çeyreklik rapor, 8-K ise önemli bir gelişme olduğunda "
        "birkaç gün içinde verilen bildirimdir (bilanço açıklaması, üst yönetim değişikliği, "
        "satın alma...).",
    ),
    "liquid": (
        "Likit hisse",
        "Günlük işlem hacmi yeterince yüksek, kolay alınıp satılabilen hisse.",
        "Hacmi düşük hisselerde fiyat birkaç işlemle oynayabilir; skorlar bu yüzden yalnızca "
        "likit hisseler arasında hesaplanır.",
    ),
    "delayed": (
        "Gecikmeli fiyat",
        "Borsa verisi ücretsiz yayınlarda en az 15 dakika gecikmeli gösterilir.",
        "Döviz, altın ve kripto fiyatları anlık; ABD hisseleri 15 dakika gecikmelidir. Borsa "
        "İstanbul anlık ya da gecikmeli verisi ücretsiz yayın araçlarında bulunmadığından BIST "
        "fiyatları son işlem gününün kapanışıdır.",
    ),
    "whatif": (
        "Ya alsaydım? hesabı",
        "Geçmişteki bir günün fiyatından alıp bugüne kadar hiç satmadan tutmuş olsaydınız ne olurdu?",
        "Seçilen gün piyasa kapalıysa izleyen ilk işlem gününün kapanış fiyatı kullanılır. Hisselerde "
        "bedelli, bedelsiz ve temettüye göre düzeltilmiş fiyat alınır; yani temettüler yeniden "
        "yatırılmış sayılır. Alım satım komisyonu ve vergi düşülmez. Reel sonuç için yatırılan her "
        "tutar o günün TÜFE'siyle bugünün parasına çevrilir; dolar sonucu için o günün kuruyla "
        "dolara çevrilir. Böylece 2015'te yatırılan 10.000 TL ile bugünkü 10.000 TL aynı sayılmaz.",
    ),
    "xirr": (
        "Yıllık getiri (düzenli alımda)",
        "Farklı tarihlerde yatırılan paraların hepsini aynı anda açıklayan yıllık bileşik getiri.",
        "Her ay alım yapıldığında paranın bir kısmı 10 yıl, bir kısmı 1 ay çalışmış olur; toplam "
        "getiriyi süreye bölmek yanıltır. Bu ölçü (para ağırlıklı getiri, XIRR), 'her taksit yılda "
        "yüzde kaç kazansaydı bugünkü tutara ulaşırdım?' sorusunun cevabıdır. Tek seferlik alımda "
        "yıllık bileşik getiriyle aynı sayıyı verir.",
    ),
    "rolling": (
        "Kayan dönemler",
        "Tek bir başlangıç tarihi yerine, mümkün olan bütün başlangıç aylarının sonucuna bakmak.",
        "'5 yıl tutsaydım' sorusunun cevabı ne zaman başladığınıza çok bağlıdır. Bu yüzden her ay "
        "sonunda başlayan bütün 5 yıllık dönemleri tek tek hesaplarız. 'Enflasyonu geçme oranı %70' "
        "demek, bu dönemlerin yüzde 70'inde satın alma gücünün arttığı demektir. Ortanca, dönemlerin "
        "yarısının üstünde yarısının altında kaldığı sonuçtur; 'en kötü' ise en talihsiz başlangıç "
        "ayının sonucudur. Dönemler birbiriyle örtüştüğü için bunlar bağımsız gözlemler değildir.",
    ),
    "abnormal": (
        "Piyasadan arındırılmış hareket",
        "Hissenin günlük değişiminden, aynı gün piyasanın genelinin değişimini çıkarınca kalan kısım.",
        "Borsa %5 düştüğü gün bir hissenin %6 düşmesi o hisseye özgü bir haber sayılmaz; herkes "
        "düşmüştür. Ama borsa yatayken %9 düşmesi büyük olasılıkla şirkete özgü bir gelişmedir. 'En "
        "sert günler' listesinde her hareketin altında piyasanın aynı günkü değişimi ve aradaki "
        "'fark' bu yüzden ayrıca gösterilir; fark küçükse nedeni şirkette değil piyasanın genelinde "
        "aramak gerekir. Bedelli, bedelsiz ve temettü günleri düzeltilmiş fiyat sayesinde sahte düşüş "
        "olarak görünmez.",
    ),
    "backtest": (
        "Geçmiş testi",
        "Basit bir seçim kuralını geçmiş veriye uygulayıp ne sonuç vereceğine bakmak.",
        "Her ay sonunda yalnızca o gün bilinen veriyle hisseler sıralanır, en üstteki 20 hisseye eşit "
        "para konur ve bir ay tutulur; sonra işlem yinelenir. Sıralama tek bir ölçüyle (momentum, "
        "oynaklık, PD/DD, F-skoru) ya da üç ölçünün sıra ortalamasıyla (çok etkenli) yapılır. "
        "Bilanço verisi KAP'ta yayımlandığı günden "
        "önce kullanılmaz, borsadan çıkmış hisseler evrende kalır. Yine de geçmişte işe yaramış bir "
        "kural gelecekte çalışmayabilir: kurallar geçmişe bakılarak seçildiği için sonuçlar olduğundan "
        "iyi görünür. Bu sayfa bir kuralın nasıl davrandığını anlamak içindir, alım satım önerisi değildir.",
    ),
    "turnover": (
        "Devir hızı",
        "Her ay sepetin ne kadarının değiştiği; işlem maliyetini belirler.",
        "%30 devir, her ay sepetin yaklaşık üçte birinin satılıp yerine yenisinin alındığı demektir. "
        "Her alım ve satım komisyon ile alış satış farkı kadar maliyet doğurur. Devri yüksek bir kural "
        "kâğıt üzerinde iyi görünse de maliyet düşüldükten sonra geride kalabilir; tabloda maliyet "
        "öncesi ve sonrası getiri bu yüzden ayrı gösterilir.",
    ),
}


def short(key: str) -> str:
    t = TERMS.get(key)
    return t[1] if t else ""
