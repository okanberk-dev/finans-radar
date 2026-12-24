"""Finans bilmeyen biri için kavramlar: sitede ipucu ve Rehber sayfasında kullanılır."""

from __future__ import annotations

# anahtar -> (başlık, kısa açıklama, uzun açıklama ve örnek)
TERMS: dict[str, tuple[str, str, str]] = {
    "nominal": (
        "TL olarak getiri (nominal)",
        "Fiyatın TL (ya da dolar) olarak ne kadar değiştiği. Enflasyonu hesaba katmaz.",
        "100 TL'ye aldığın hisse 150 TL olduysa getirin %50'dir. Ama aynı sürede her şeyin fiyatı "
        "da arttıysa bu %50 seni gerçekte zenginleştirmemiş olabilir. Bunu 'enflasyon sonrası' "
        "getiri gösterir.",
    ),
    "reel": (
        "Enflasyon sonrası getiri (reel)",
        "Enflasyon düşüldükten sonra kalan kazanç: paranın alım gücü ne kadar değişti?",
        "Örnek: hisse bir yılda %50 kazandırdı, aynı yıl fiyatlar (TÜFE) %60 arttı. Cebindeki TL "
        "artmış ama onunla alabildiğin şey azalmış: 1,50 ÷ 1,60 − 1 = −%6,25. Yani TL olarak "
        "kazanmış görünürken gerçekte kaybetmişsin. Grafikte "
        "'Enflasyon sonrası' seçince geçmiş fiyatlar bugünün TL'sine çevrilir: 2010'daki 5 TL, bugünün "
        "fiyatlarıyla kaç TL ediyorsa o gösterilir. Yükselen bir reel çizgi gerçek kazançtır.",
    ),
    "usd": (
        "Dolar olarak getiri",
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
        "Piyasa değeri, bir yıllık net kârın kaç katı?",
        "F/K 8 ise, şirket bugünkü kârıyla piyasa değeri kadar parayı 8 yılda kazanır. Düşük "
        "F/K ucuzluk olabileceği gibi piyasanın kârın düşeceğini beklediğini de gösterebilir. "
        "Yüksek enflasyonda muhasebe kârları (enflasyon düzeltmesi, kur farkları) dalgalandığı "
        "için F/K'ya tek başına güvenme. Kâr, ABD'de son 12 ayın toplamıdır; BIST'te son rapordaki "
        "kâr bir yıla oranlanır.",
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
        "Finansal borçtan kasadaki para çıkınca kalan, ortakların parasının (özkaynak) kaç katı?",
        "0,5 ise ortakların her 100 TL'sine karşılık 50 TL net borç vardır. 1'in üstü, şirketin "
        "ortaklarının parasından fazla borçla çalıştığını gösterir; faiz ve kur şoklarında bu "
        "risklidir. Bankalarda bu oran kullanılmaz, çünkü borç (mevduat) işin kendisidir.",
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
        "Hissenin kolay alınıp satılan hisseler arasında 0 (en kötü) ile 100 (en iyi) arasındaki sırası.",
        "Ucuzluk, sağlamlık (kârlılık, borç), büyüme (satışların bir yıl öncesine göre artışı; BIST'te "
        "enflasyon sonrası, ABD'de dolar olarak), gidişat (momentum) ve sakinlik (düşük oynaklık) için ayrı "
        "ayrı hesaplanır; genel not bunların ağırlıklı ortalamasıdır. "
        "90, hissenin o ölçüde hisselerin %90'ından iyi olduğu anlamına gelir. Bu bir "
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
        "muhasebesinde iki sütun da aynı satın alma gücündedir. 7-9 güçlenen, 0-3 zayıflayan "
        "bilançoya işaret eder. '7 / 9' yazıyorsa dokuz sorudan yedisi geçilmiştir; payda "
        "dokuzdan küçükse bazı sorular veri eksikliğinden yanıtlanamamıştır.",
    ),
    "adjusted": (
        "Düzeltilmiş fiyat",
        "Bedelsiz, bölünme ve temettü sonrası fiyat kırılmaları giderilmiş fiyat.",
        "%100 bedelsizde hisse fiyatı yarıya iner ama senin hisse sayın iki katına çıkar; "
        "servetin değişmez. Düzeltme yapılmasa grafik o gün −%50 gösterirdi. Düzeltilmiş "
        "fiyat, hisseyi baştan beri tutan birinin getirisini gösterir. BIST'te borsa temettü gününü "
        "bildirir ama tutarı bildirmez; tutar o günkü fiyat düşüşünden tahmin edilir. Aralık 2015'ten "
        "önceki temettüler hesapta yoktur, bu yüzden çok eski BIST getirileri biraz düşük görünür.",
    ),
    "market": (
        "Piyasa (eşit ağırlıklı)",
        "Her ay en çok işlem gören hisselerden kurulan, eşit ağırlıklı endeks.",
        "Borsa İstanbul'da her ay, bir önceki ayın en yüksek işlem hacimli 100 hissesi (BIST "
        "100'e benzer bir sepet), ABD'de 500 hissesi eşit tutarlarla alınmış gibi hesaplanır ve "
        "ay sonunda sepet yenilenir. Bir hissenin 'genel piyasadan' iyi mi kötü mü gittiğini "
        "görmek için kullanılır. Resmî BIST 100 endeks verisi lisanslı olduğu için kendi vekil "
        "endeksimizi hesaplıyoruz. ABD'de sepet bugün işlem gören şirketlerden kurulur; batanlar ve "
        "borsadan çıkanlar dahil olmadığı için geçmiş getiriyi olduğundan iyi gösterebilir.",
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
    "report": (
        "Bilanço (finansal rapor)",
        "Şirketin üç ayda bir yayımladığı karne: ne sattı, ne kazandı, ne kadar borcu var?",
        "Borsa İstanbul şirketleri KAP'ta, ABD şirketleri SEC'te yayımlar. Sitedeki 'sıradaki "
        "bilanço' günü tahmindir: şirket geçen yıl aynı dönemi hangi gün açıkladıysa bu yıl da o "
        "günlerde açıklayacağı varsayılır. Notlar yeni bilanço gelince değişebilir.",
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
        "Geçmişteki bir günün fiyatından alıp bugüne kadar hiç satmadan tutmuş olsaydın ne olurdu?",
        "Seçilen gün piyasa kapalıysa izleyen ilk işlem gününün kapanış fiyatı kullanılır. Hisselerde "
        "bedelli, bedelsiz ve temettüye göre düzeltilmiş fiyat alınır; yani temettüler yeniden "
        "yatırılmış sayılır (BIST'te Aralık 2015'ten beri ve yaklaşık olarak). Alım satım komisyonu "
        "ve vergi düşülmez. Reel sonuç için yatırılan her "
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
    "note": (
        "Genel not (100 üzerinden)",
        "Hissenin ucuzluk, sağlamlık, büyüme, gidişat ve sakinlik sıralarının tek sayıda özeti.",
        "Kolay alınıp satılan bütün hisseler beş ayrı ölçüde sıraya dizilir; genel not bu sıraların "
        "ağırlıklı ortalamasıdır (ucuzluk, sağlamlık ve gidişat %25'er, büyüme %15, sakinlik %10). "
        "81 notu 'çok iyi şirket' demek değil, 'bu ölçülerde çoğu hisseden önde' demektir. Not her "
        "gün değişir, geleceği söylemez. Bu bir tarama sinyalidir, al-sat önerisi değildir.",
    ),
    "score_value": (
        "Ucuzluk notu",
        "Fiyatı kârına, özkaynağına ve ürettiği nakde göre öteki hisselerden ne kadar ucuz?",
        "Üç sorunun sırası birleştirilir: her 100 liralık hisseye ne kadar kâr, ne kadar net varlık ve "
        "ne kadar serbest nakit düşüyor? Ucuzluk tek başına iyi haber değildir; piyasa kötü giden bir "
        "şirketi de ucuza satar.",
    ),
    "score_quality": (
        "Sağlamlık notu",
        "Şirket iyi kâr ediyor mu ve borcu taşınabilir mi?",
        "Özkaynak kârlılığı, faaliyet marjı ve borç birlikte sıralanır. Yüksek not, kârlı ve az "
        "borçlu şirket demektir.",
    ),
    "score_growth": (
        "Büyüme notu",
        "Satışlar bir yıl öncesine göre ne kadar arttı?",
        "BIST'te son raporun dönemi geçen yılın aynı dönemiyle, enflasyondan arındırılarak "
        "kıyaslanır; ABD'de son 12 ay önceki 12 ayla, dolar olarak. Sonra bütün hisselerle sıralanır. "
        "Tek seferlik satışlar ve birleşmeler bu notu geçici olarak şişirebilir.",
    ),
    "score_risk": (
        "Sakinlik notu",
        "Hissenin fiyatı öteki hisselere göre ne kadar az oynuyor?",
        "Son 3 ayın günlük hareketlerinden hesaplanır. 100'e yakınsa hisse sakindir, 0'a yakınsa "
        "fiyatı çok sert iner çıkar. Sakin hisse kazandırır demek değildir; daha az yıpratır demektir.",
    ),
    "trend": (
        "Fiyatın yönü (trend)",
        "Fiyat son bir yılda gerçekten yükseldi mi, düştü mü?",
        "BIST'te enflasyon düşüldükten sonraki, ABD'de dolar olarak değişime bakarız: %10'dan fazla "
        "artış 'yükselişte', %10'dan fazla kayıp 'düşüşte', arası 'yatay'. TL olarak artan bir hisse "
        "enflasyonun altında kaldıysa aslında değer kaybetmiştir.",
    ),
    "ma200": (
        "200 günlük ortalama",
        "Son 200 işlem gününün (yaklaşık 10 ay) ortalama fiyatı.",
        "Günlük iniş çıkışı süzüp uzun dönem yönünü gösterir. Fiyat ortalamanın üstündeyse hisse "
        "uzun süredir alanların çoğunu kârda tutuyordur; altındaysa çoğu zarardadır. Ortalamaya yakın "
        "seyreden fiyat kararsızlık işaretidir.",
    ),
    "beta": (
        "Piyasaya duyarlılık (beta)",
        "Piyasa %1 oynadığında portföyün ya da hissenin ortalama yüzde kaç oynadığı.",
        "1,5 ise piyasa %10 düştüğünde portföyün yaklaşık %15 düşmesi beklenir; yükselişte de aynı "
        "ölçüde hızlı çıkar. 0,5 ise piyasanın yarısı kadar oynar. Geçmiş hareketlerden hesaplanır, "
        "zamanla değişir.",
    ),
    "bad_day": (
        "Kötü bir gün",
        "Son bir yılda her 20 işlem gününden birinde görülen kayıp.",
        "Yaklaşık ayda bir kez kayıp bu sayıdan büyük olmuştur. En kötü gün değildir; ondan çok daha "
        "sert günler de yaşanabilir. 'Sıradan bir kötü günde ne kaybederim?' sorusunun cevabıdır.",
    ),
    "effective_n": (
        "Etkin hisse sayısı",
        "Portföyün, eşit paylı kaç hisse kadar dağılmış olduğu.",
        "10 hissen olsa bile paranın çoğu ikisindeyse portföyün 2-3 hisse gibi davranır. Bu sayı "
        "payların eşit olmamasını hesaba katar; hisse sayısına yakınsa para dengeli dağılmıştır.",
    ),
    "stop": (
        "Zarar-kes seviyesi",
        "Fiyat buraya inerse zararı büyütmeden durmak için önceden belirlediğin fiyat.",
        "Örnek: 100 TL'ye aldığın hisseye 85 TL zarar-kes koyarsan, fiyat 85'e inince uyarı görürsün "
        "ve en kötü durumda kaybını yaklaşık %15'te sınırlamayı düşünebilirsin. Site emir vermez, "
        "yalnızca uyarır.",
    ),
    "target": (
        "Hedef fiyat",
        "Fiyat buraya çıkınca durumu gözden geçirmek için önceden belirlediğin fiyat.",
        "Hedefe ulaşmak satmak zorunda olduğun anlamına gelmez; 'aldığımda aklımdaki fiyat buydu, "
        "şimdi ne değişti?' diye bakma anıdır.",
    ),
    "market_cap": (
        "Piyasa değeri",
        "Şirketin tamamını bugünkü borsa fiyatından satın almanın bedeli.",
        "Hisse fiyatı × toplam hisse sayısı. Bir hissenin fiyatının 10 TL, ötekinin 500 TL olması "
        "hangisinin büyük ya da pahalı olduğunu söylemez; şirketin büyüklüğü piyasa değerinden okunur.",
    ),
    "volume": (
        "Günlük işlem hacmi",
        "Bir günde o hissede ortalama ne kadarlık alım satım yapıldığı.",
        "Hacim yüksekse istediğin anda, fiyatı bozmadan alıp satabilirsin. Hacmi düşük hissede küçük "
        "bir satış bile fiyatı düşürebilir ve alıcı bulmak zorlaşır.",
    ),
    "net_debt": (
        "Net borç",
        "Şirketin finansal borcundan kasasındaki para çıkınca kalan.",
        "Eksi ise kasasındaki para borcundan fazladır. Borcun büyüklüğünü tek başına değil, şirketin "
        "özkaynağına ve kârına göre okumak gerekir.",
    ),
    "ev_ebit": (
        "Firma değeri / esas faaliyet kârı",
        "Şirketi borcuyla birlikte almanın bedeli, asıl işinden bir yılda kazandığının kaç katı?",
        "F/K'ya benzer ama borcu da hesaba katar ve faiz, kur farkı gibi iş dışı kalemlerden "
        "etkilenmez. Borcu çok farklı iki şirketi kıyaslamak için F/K'dan daha adildir.",
    ),
    "fcf": (
        "Serbest nakit",
        "Şirketin işinden giren nakitten, makine ve bina yatırımları çıkınca kalan para.",
        "Kâr kâğıt üzerinde bir hesaptır, serbest nakit ise gerçekten kasada kalan paradır; temettü, "
        "borç ödeme ve pay geri alımı bununla yapılır. 'Serbest nakit getirisi' bu paranın piyasa "
        "değerine oranıdır.",
    ),
    "dividend": (
        "Temettü (kâr payı)",
        "Şirketin kârından ortaklarına dağıttığı nakit.",
        "Temettü verimi %4 ise, 100 liralık hisse yılda 4 lira nakit ödemiştir. Ödeme günü hisse fiyatı "
        "dağıtılan tutar kadar düşer; bu yüzden temettü 'bedava para' değildir. Dağıtmayan şirket "
        "kötü demek değildir: parayı büyümek için içeride tutuyor olabilir. BIST'te ödeme günleri "
        "borsanın günlük bülteninden, düzenli ödeyenler temettü endekslerinden gelir. Bültende tutar "
        "yazmadığı için oran o günkü fiyat düşüşünden tahmin edilir ve 'yaklaşık' diye verilir.",
    ),
    "sector": (
        "Sektör (iş kolu)",
        "Şirketin asıl işi; kıyaslama yalnızca aynı işi yapanlar arasında anlamlıdır.",
        "Bankanın ucuzluğu ile teknoloji şirketinin ucuzluğu aynı sayılarla ölçülmez: bankalar "
        "genelde kârının birkaç katına, yazılım şirketleri çok daha yükseğe satılır. BIST'te sektörü "
        "Borsa İstanbul'un sektör endekslerinden okuyoruz. ABD'de büyük şirketlerinki endeks "
        "listelerinden, ötekilerinki şirketin resmî kuruma (SEC) bildirdiği iş kolu kodundan gelir.",
    ),
    "adr": (
        "ADR (yabancı hisse sertifikası)",
        "Yabancı bir şirketin ABD borsasında dolarla alınıp satılan temsilcisi.",
        "Alibaba ya da Toyota gibi şirketlerin asıl hissesi kendi ülkesindedir; ABD'de onu temsil "
        "eden bir sertifika satılır. Bir sertifika bazen bir, bazen sekiz ya da yüz hisseye denk "
        "gelir. Bu oranı bilmediğimiz sertifikalarda fiyatı kârla kıyaslamak yanlış sonuç verir, "
        "bu yüzden F/K ve piyasa değeri boş bırakılır.",
    ),
    "spac": (
        "Birleşme şirketi (SPAC)",
        "Kendi işi olmayan, başka bir şirketle birleşmek için para toplayan şirket.",
        "Halka açılırken topladığı parayı, genelde iki yıl içinde birleşeceği bir şirket bulana "
        "kadar bankada tutar. O güne kadar fiyatı çoğunlukla 10 dolar civarında kalır; ucuzluk, "
        "kârlılık ve büyüme gibi ölçüler bir şey söylemez. Birleşme bulunamazsa para geri ödenir.",
    ),
    "participation": (
        "Katılım esaslarına uygun",
        "Faizsiz finans ilkelerine uygun sayılan şirketler listesinde.",
        "Liste Borsa İstanbul'un BIST Katılım Tüm endeksinden gelir: şirketin işi ile faizli borç ve "
        "gelirinin payı belirli ölçütlere göre incelenir. Liste dönem dönem güncellenir. Uygunluk "
        "şirketin ucuz, kârlı ya da güvenli olduğu anlamına gelmez.",
    ),
    "sales_growth": (
        "Satış büyümesi",
        "Şirketin satışı bir yıl öncesine göre ne kadar arttı?",
        "BIST'te son raporun dönemi (örneğin yılın ilk 9 ayı) geçen yılın aynı dönemiyle, enflasyon "
        "düşülerek kıyaslanır: satış TL olarak %50 artmış ama enflasyon da %50 ise şirket aslında aynı "
        "miktarda mal satıyordur. ABD'de son 12 ay önceki 12 ayla, dolar olarak kıyaslanır. Bankalarda "
        "satış yerine faaliyet geliri kullanılır.",
    ),
    "revenue": (
        "Satış (hasılat)",
        "Şirketin mal ve hizmet satarak kazandığı para; henüz hiçbir gider düşülmemiş.",
        "Kâr değildir. 100 TL satıp 95 TL harcayan şirketin satışı 100, kârı 5 TL'dir.",
    ),
    "net_income": (
        "Net kâr",
        "Bütün giderler, faiz ve vergi çıktıktan sonra ortaklara kalan.",
        "Tek bir çeyreğin kârı yanıltabilir (bina satışı, kur farkı gibi bir kerelik kalemler). Bu "
        "yüzden sitede bir yıllık kâra bakılır: ABD'de son 12 ayın toplamı, BIST'te son raporun bir "
        "yıla oranlanmış hali.",
    ),
    "op_profit": (
        "Esas faaliyet kârı",
        "Şirketin asıl işinden kazandığı kâr; faiz ve vergi hesaba katılmadan.",
        "Fırının ekmek satarak kazandığıdır; dükkânı satarak kazandığı değil. İşin kendisinin iyi gidip "
        "gitmediğini net kârdan daha temiz gösterir.",
    ),
    "equity": (
        "Özkaynak",
        "Şirketin varlıklarından borçları çıkınca ortaklara kalan.",
        "Evinin değeri 5 milyon, kredi borcu 2 milyon ise senin özkaynağın 3 milyondur; şirkette de "
        "aynıdır. Eksiye düşmesi borcun varlıkları aştığını gösterir ve ciddi bir uyarıdır.",
    ),
    "cfo": (
        "Faaliyet nakit akışı",
        "Şirketin işinden kasasına gerçekten giren net para.",
        "Kâr yazıp nakit üretemeyen şirket, sattığı malın parasını toplayamıyor olabilir. Uzun süre "
        "kârın altında kalan nakit akışı dikkat ister.",
    ),
    "log": (
        "Logaritmik ölçek",
        "Grafikte eşit yüzde değişimlerin eşit yükseklikte görünmesi.",
        "Normal ölçekte 10 TL'den 20 TL'ye çıkış küçücük, 100 TL'den 200 TL'ye çıkış kocaman görünür; "
        "oysa ikisi de %100'dür. Uzun yılları kıyaslarken logaritmik ölçek daha dürüsttür.",
    ),
    "real_rate": (
        "Reel faiz",
        "Faizden enflasyon çıkınca kalan: para gerçekten değer kazanıyor mu?",
        "Faiz %40, enflasyon %45 ise reel faiz eksidir: bankadaki paran artar ama alabildiğin şey "
        "azalır. Artıysa parayı faizde tutmak enflasyonu yeniyor demektir.",
    ),
    "tlref": (
        "Para piyasası faizi (TLREF)",
        "Bankaların birbirine gecelik borç verirken uyguladığı faizin göstergesi.",
        "Kısa vadeli TL mevduat ve para piyasası fonlarının getirisine yakındır. Hisse, altın ya da "
        "doların faizi yenip yenmediğini görmek için kıyas olarak kullanılır.",
    ),
    "kfe": (
        "Konut fiyat endeksi (KFE)",
        "Merkez Bankası'nın, aynı özellikteki evlerin fiyatını izlediği ölçü.",
        "Kredi başvurularındaki ekspertiz değerlerinden hesaplanır ve evlerin büyüyüp yenilenmesinden "
        "arındırılır. İlan fiyatı değildir; ilan fiyatları genelde daha yüksektir.",
    ),
    "rent_yield": (
        "Yıllık kira getirisi",
        "Evin bir yıllık kirası, fiyatının yüzde kaçı?",
        "3 milyonluk evin aylık kirası 15 bin TL ise yılda 180 bin TL eder: %6. Aidat, vergi, tamir ve "
        "boş geçen aylar düşülmemiştir; elde kalan daha azdır.",
    ),
    "payback": (
        "Kirayla geri dönüş süresi",
        "Evin fiyatı, bugünkü kirayla kaç yılda çıkar?",
        "Fiyat ÷ yıllık kira. Kira ve fiyatlar değişeceği için kesin bir süre değil, ucuzluk "
        "ölçüsüdür: süre uzadıkça ev kirasına göre pahalıdır.",
    ),
    "kasko": (
        "Kasko değeri",
        "Sigorta şirketlerinin bir aracın değeri için kullandığı liste fiyatı.",
        "Türkiye Sigorta Birliği her ay yayımlar. İkinci el piyasasındaki pazarlık fiyatı değildir ama "
        "aynı modelin aydan aya nasıl değiştiğini izlemek için tutarlı bir ölçüdür.",
    ),
    "hit": (
        "Haklı çıkma oranı",
        "Geçmişte bu sinyal verildiğinde, sonrasının yüzde kaçında söylediği yön doğru çıktı?",
        "%50 yazı tura demektir. Oranın yüksek olması yetmez: haklı olduğunda az kazandırıp yanıldığında "
        "çok kaybettiren bir kural yine zarar ettirir. Bu yüzden yanındaki ortalama farka da bak.",
    ),
    "excess": (
        "Piyasaya göre fark",
        "Sinyalden sonraki getirinin, aynı sürede piyasanın genelinden ne kadar iyi ya da kötü olduğu.",
        "Borsa %10 yükselirken %12 kazandıran bir sinyalin farkı +2 puandır. Eksi fark, hiç uğraşmadan "
        "piyasanın tamamını almanın daha iyi sonuç verdiğini gösterir.",
    ),
}

# Sayıyı görünce ilk sorulan şey: yüksek olması iyi mi, kötü mü?
READ: dict[str, str] = {
    "reel": "Artı ise paranın alım gücü artmış, eksi ise azalmış demektir. Bakılacak asıl sayı budur.",
    "report": "Açıklandığı gün fiyat sert oynayabilir; beklentiden iyi mi kötü mü olduğuna bakılır.",
    "nominal": "Tek başına bakma: enflasyon bundan yüksekse artı görünse de kaybettirmiştir.",
    "usd": "Artı ise yatırım dolardan daha çok kazandırmış, eksi ise daha az kazandırmış demektir.",
    "tufe": "Yatırımının getirisi bunun altındaysa paran eriyordur.",
    "cagr": "Yüksek olması iyidir; enflasyon sonrası haline bak.",
    "vol": "Düşük = sakin, yüksek = fiyatı sert iner çıkar. %20 civarı sakin, %50 üstü çok oynaktır.",
    "max_dd": "Sıfıra yakın olması iyidir. −%50, bir ara parasının yarısını kaybedenler oldu demektir.",
    "recovery": "Kısa olması iyidir.",
    "pos_months": "%50'nin üstü iyi; ama kazandıran ayların ne kadar kazandırdığı da önemlidir.",
    "pe": "Düşük = kârına göre ucuz, yüksek = pahalı. Yalnızca aynı sektördeki şirketlerle kıyasla.",
    "pb": "Düşük = net varlığına göre ucuz, yüksek = pahalı.",
    "roe": "Yüksek olması iyidir: şirket ortaklarının parasını iyi çalıştırıyordur.",
    "op_margin": "Yüksek olması iyidir. Market gibi işlerde doğal olarak düşüktür.",
    "debt_to_equity": "Düşük olması güvenlidir. 1'in üstü borç yükünün ağırlaştığını gösterir. Eksi "
    "ise şirketin nakdi borcundan fazladır.",
    "momentum": "Yüksek = son bir yılda güçlü yükselmiş. Yükselen her zaman yükselmeye devam etmez.",
    "scores": "100'e yakın olması iyidir; 50 ortadaki hissedir.",
    "note": "100'e yakın olması iyidir; 50 ortadaki hissedir.",
    "score_value": "100'e yakınsa ucuz, 0'a yakınsa pahalı taraftadır.",
    "score_quality": "100'e yakınsa kârlı ve az borçlu, 0'a yakınsa zayıf taraftadır.",
    "score_growth": "100'e yakınsa satışları öteki şirketlerden hızlı büyüyordur.",
    "score_risk": "100'e yakınsa sakin, 0'a yakınsa çok oynaktır.",
    "fscore": "7-9 güçlenen, 4-6 karışık, 0-3 zayıflayan bilanço.",
    "trend": "Yükselişte olması geçmişi anlatır, devam edeceğinin garantisi değildir.",
    "ma200": "Fiyat üstündeyse uzun dönem yönü yukarı, altındaysa aşağı sayılır.",
    "beta": "1'in üstü piyasadan sert, altı piyasadan sakin demektir.",
    "bad_day": "Sıfıra yakın olması iyidir.",
    "effective_n": "Yüksek olması iyidir; 4'ün altı, birkaç hisseye çok bağlı olduğunu gösterir.",
    "liquid": "Kolay alınıp satılan hisseyi tercih etmek, acele çıkman gerektiğinde işini kolaylaştırır.",
    "volume": "Yüksek olması iyidir: kolay alınır, kolay satılır.",
    "net_debt": "Düşük ya da eksi olması güvenlidir.",
    "ev_ebit": "Düşük = ucuz, yüksek = pahalı; aynı sektörde kıyasla.",
    "fcf": "Artı ve yüksek olması iyidir.",
    "dividend": "Çok yüksek verim her zaman iyi değildir; fiyatı sert düşen hissede de verim yüksek "
    "görünür.",
    "sales_growth": "Artı olması iyidir; enflasyon sonrası sıfırın altı, işin küçüldüğünü gösterir.",
    "net_income": "Artı ve büyüyor olması iyidir.",
    "op_profit": "Artı ve büyüyor olması iyidir.",
    "equity": "Büyümesi iyi, eksiye düşmesi ciddi uyarıdır.",
    "cfo": "Artı ve net kâra yakın ya da üstünde olması iyidir.",
    "real_rate": "Artı = faiz enflasyonu yeniyor, eksi = yenemiyor.",
    "rent_yield": "Yüksekse ev kirasına göre ucuz, düşükse pahalıdır.",
    "payback": "Kısa olması ucuz, uzun olması pahalı demektir. 15-20 yıl Türkiye'de sık görülür.",
    "hit": "%50'nin belirgin üstünde olması iyidir.",
    "excess": "Artı = piyasadan iyi, eksi = piyasadan kötü.",
    "relative": "Hissenin çizgisi üstteyse piyasayı yenmiştir.",
    "xirr": "Aynı dönemin enflasyonundan yüksekse gerçekten kazandırmıştır.",
    "turnover": "Düşük olması iyidir: daha az komisyon ödenir.",
    "abnormal": "Fark büyükse hareketin nedeni büyük olasılıkla şirkete özgüdür.",
}

# Rehber sayfasının bölümleri: (kimlik, başlık, terimler). Her terim tam bir bölümde yer alır.
GROUPS: list[tuple[str, str, list[str]]] = [
    (
        "once",
        "Önce bunları bil",
        ["reel", "note", "pe", "roe", "debt_to_equity", "trend", "vol", "max_dd", "dividend"],
    ),
    ("temel", "TL, enflasyon ve dolar", ["nominal", "usd", "tufe", "real_rate", "tlref"]),
    (
        "radar",
        "Notlar nasıl veriliyor?",
        [
            "scores",
            "score_value",
            "score_quality",
            "score_growth",
            "momentum",
            "score_risk",
            "liquid",
        ],
    ),
    (
        "deger",
        "Şirketi tanımak",
        [
            "sector",
            "adr",
            "spac",
            "market_cap",
            "volume",
            "pb",
            "ev_ebit",
            "sales_growth",
            "op_margin",
            "fscore",
            "participation",
        ],
    ),
    (
        "bilanco",
        "Bilançodaki kalemler",
        ["report", "revenue", "op_profit", "net_income", "equity", "net_debt", "cfo", "fcf"],
    ),
    (
        "risk",
        "Risk ve getiri",
        [
            "cagr",
            "recovery",
            "pos_months",
            "drawdown",
            "beta",
            "bad_day",
            "effective_n",
            "after_1y",
        ],
    ),
    (
        "grafik",
        "Grafikleri okumak",
        ["adjusted", "ma200", "crisis", "market", "relative", "log"],
    ),
    ("portfoy", "Portföy kuralların", ["stop", "target"]),
    (
        "gecmis",
        "Geçmişe bakmak",
        ["whatif", "xirr", "rolling", "abnormal", "backtest", "hit", "excess", "turnover"],
    ),
    ("ev", "Ev ve otomobil", ["kfe", "rent_yield", "payback", "kasko"]),
    ("haber", "Haberler ve veri", ["kap", "sec", "delayed"]),
]


def short(key: str) -> str:
    t = TERMS.get(key)
    return t[1] if t else ""


def as_json() -> dict[str, dict[str, str]]:
    """Açıklama kutucuğunun okuduğu sözlük (/terimler.json): başlık, kısa, nasıl okunur, ayrıntı."""
    return {
        k: {"t": title, "s": brief, "r": READ.get(k, ""), "l": detail}
        for k, (title, brief, detail) in TERMS.items()
    }
