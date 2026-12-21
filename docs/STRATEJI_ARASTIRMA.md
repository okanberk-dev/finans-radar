# Strateji sinyalleri: literatür notu (ADR-042)

Bu not, `docs/DECISIONS.md` ADR-042'deki stratejilerin ve test yönteminin dayandığı literatürü
özetler. **Gerçek veride hiçbir sonuç görülmeden** (2026-12-21) yazıldı; strateji ve parametre
seçimi bu nottaki kanıta göre yapıldı, sonuçlara göre değil. Künyeler Crossref / OpenAlex DOI
kayıtlarından, sayılar mümkün olduğunda yazarların PDF'lerinden doğrulandı. Erişilemeyen
(ScienceDirect, SSRN, S&P sayfaları) ya da ikincil kaynaktan gelen bilgi öyle işaretlendi;
doğrulanamayan ayrıntı **DOĞRULANAMADI** diye yazıldı.

Tarama sinyalidir, yatırım tavsiyesi değildir; geçmiş performans geleceği göstermez.

## Özet: kanıt ve bu sitedeki beklenti

| Strateji (`anahtar`) | Genel kanıt | Türkiye / gelişen piyasa kanıtı | Ön kayıtlı beklenti |
|---|---|---|---|
| Trend 200 gün + 3 ay (`trend`) | Faber 2007: varlık sınıfı düzeyinde düşüşü azaltır; tek hisse düzeyinde isabet kanıtı zayıf | yok | Fazla getiri zayıf; düşüş azaltma beklenir |
| Zaman serisi momentumu (`tsmom`) | MOP 2012 güçlü (vadeli işlemler, brüt); HLWZ 2020: öngörü değil ortalama getiri | yok | Hisse düzeyinde zayıf |
| Momentum 12-1 / oynaklık (`momentum`) | JT 1993, Baltussen ve ark. 2025: 150 yıl, 40+ ülke, sağlam; oynaklık ölçekleme çöküşleri azaltır | Bildik-Gülay 2007, Atılgan-Günaydın 2020: BIST'te momentum yok, hatta ters | ABD'de artı, BIST'te işe yaramayabilir |
| Düşük oynaklık (`dusuk_oynaklik`) | Ang ve ark. 2006, Blitz-van Vliet 2007, BAB; eleştiri Novy-Marx-Velikov 2022 | Akarsu 2023: Türkiye'de IVOL-getiri ilişkisi pozitif (ters yön) | Karışık; BIST'te ters çıkabilir |
| Kârlılık GP/A (`karlilik`) | Novy-Marx 2013 | Atılgan-Günaydın 2020: Türkiye'de kârlılık primi var | BIST'te artı (temel veri düzeltmesinden sonra test edilir) |
| Bilanço sonrası kayma, EAR (`bilanco_kaymasi`) | Bernard-Thomas 1989, Brandt ve ark.; Martineau 2022: büyük hisselerde 2006'dan beri yok | Ahlatcıoğlu-Okay 2021: BIST'te var (EAR ile 60 günde %2,2) | ABD büyük hisselerde zayıf, BIST'te artı olabilir |
| RSI(14) 30/70 (`rsi`) | Kısa vadeli geri dönüş (Jegadeesh 1990, Lehmann 1990) maliyetle zayıflar; teknik kurallar veri madenciliği testlerinde dağılır (STW 1999, Bajgrowicz-Scaillet 2012) | Atılgan-Günaydın 2020: BIST'te 1 aylık geri dönüş var | Maliyet sonrası büyük olasılıkla işe yaramaz (karşılaştırma) |
| Haber puanı, Claude (`haber_llm`) | Lopez-Lira-Tang 2026; Anic ve ark. 2025; Chen-Pu 2026 (kısa dönem, hakemsiz) | yok | Geçmişte test edilmez; yalnızca ileriye dönük kayıt |

## 1. Trend takibi ve zaman serisi momentumu

**Moskowitz, Ooi, Pedersen (2012).** "Time series momentum." *JFE* 104(2), 228–250.
https://doi.org/10.1016/j.jfineco.2011.11.003
- 58 likit vadeli işlemde (endeks, döviz, emtia, tahvil; 1985–2009) son 12 ayın getirisi sonraki
  1–12 ayı öngörüyor; daha uzun ufukta kısmen tersine dönüyor.
- Pozisyonlar ex-ante %40 oynaklığa ölçekleniyor; çeşitlendirilmiş TSMOM'un brüt Sharpe'ı 1'in
  üzerinde. En iyi sonuçlar uç piyasalarda (2008), 2009 dönüşünde zarar.
- **Uyarı:** sonuçlar brüt (maliyetsiz) ve evren tek hisse değil, vadeli işlemler.

**Huang, Li, Wang, Zhou (2020).** "Time series momentum: Is it there?" *JFE* 135(3), 774–794.
https://doi.org/10.1016/j.jfineco.2019.08.004
- Varlık bazında regresyonlarda TSM kanıtı örneklem içinde de dışında da çok zayıf; havuzlanmış
  regresyonun büyük t'si bootstrap kritik değerlerinin altında.
- TSM stratejisinin kârı, öngörü gerektirmeyen "tarihsel ortalama" stratejisiyle aynı: kazanç
  öngörüden değil ortalama getiriden geliyor.
- **Bu site için:** tek hisse düzeyinde `tsmom` ve `trend` isabetinin zayıf çıkması beklenir.
  Bu yüzden fazla getiri, ölçüte göre ve maliyet sonrası ölçülür.

**Faber (2007).** "A Quantitative Approach to Tactical Asset Allocation." *Journal of Wealth
Management* 9(4), 69–79. https://doi.org/10.3905/jwm.2007.674809 ; güncelleme: "... Revisited
10 Years Later," *JPM* 44(2), 156–167, 2018. https://doi.org/10.3905/jpm.2018.44.2.156
- Kural: ay sonu kapanışı 10 aylık ortalamanın üstündeyse tut, altındaysa T-bill. Beş varlıklı
  portföyde "hisse benzeri getiri, tahvil benzeri oynaklık ve düşüş".
- 2013 SSRN güncellemesi (CXO özetinden, ikincil): 1973–2012 zamanlama yılda %10,5, al-tut %9,9;
  maliyet ve vergi öncesi; 10 ay seçiminde veri madenciliği riski kabul ediliyor. 2018 makalesi
  kuralın yayından sonra da gerçek zamanlı çalıştığını söylüyor. 2013 sürümündeki en büyük düşüş
  rakamları DOĞRULANAMADI.
- **Bu site için:** `trend` (ADR-036'daki sitenin kendi kuralı: 200 gün ortalaması + 63 gün
  getirisi) bu ailedendir; Faber'in kanıtı varlık sınıfı içindir, tek hisse için değildir.

## 2. Kesitsel momentum ve oynaklığa göre ölçekleme

**Jegadeesh, Titman (1993).** "Returns to Buying Winners and Selling Losers." *JF* 48(1), 65–91.
https://doi.org/10.1111/j.1540-6261.1993.tb04702.x
- NYSE/AMEX 1965–1989: 6/6 strateji ayda ≈ %1; 12/3 ayda %1,31, bir hafta atlamalı %1,49.
  Yarıyıllık devir %84,8; %0,5 tek yön maliyetle yıllık %9,29, hâlâ anlamlı. Ocak'ta ≈ %7 kayıp;
  ilk yılın fazla getirisinin bir kısmı sonraki iki yılda geri veriliyor.

**Baltussen, Dom, van Vliet, Vidojevic.** "Momentum Factor Investing: Evidence and Evolution."
*JPM* 52(3), 171–194 (çevrimiçi 9 Aralık 2025; bazı kaynaklar "2026" diye atıf veriyor).
https://doi.org/10.3905/jpm.2025.1.797 ; SSRN https://doi.org/10.2139/ssrn.5561720
- Özet: 150 yılı aşan veride ve 40'tan fazla ülkede momentum tasarım seçimlerine karşı sağlam;
  fiyattan temel, firmaya özgü ve ağ tabanlı trendlere evrildi; çöküş riski var, risk yönetimli
  momentum bu riski azaltıyor.
- İkincil sayılar (CFA Enterprising Investor, FA Mag; tam metin ücretli): ABD 1866–2024 uzun-kısa
  yılda ≈ %8–9 brüt; 4.096 tasarım varyantının hepsinde Sharpe artı (0,38–0,94, medyan 0,61);
  en büyük düşüş ≈ −%88 (1929, 2009); yayından sonra zayıflamaya az kanıt; 1990'dan beri verisi
  yeten 31 ülkenin hepsinde artı. Temel tasarım 12-1 ay, beşte birlik dilimler.
- Öneri: hisse ve portföy düzeyinde oynaklık ölçekleme (düşüşler ≈ yarıya iniyor); fiyat
  momentumunu 10 alternatif sinyalle (kazanç sonrası momentum, analist revizyonu, residual,
  sanayi ve ağ momentumu, 52 hafta zirvesi) birleştirme.

**Barroso, Santa-Clara (2015).** "Momentum has its moments." *JFE* 116(1), 111–120.
https://doi.org/10.1016/j.jfineco.2014.11.010 — momentumun riski öngörülebilir; hedef oynaklığa
ölçekleme çöküşleri büyük ölçüde siliyor, Sharpe ≈ iki katına çıkıyor (ikincil: 1927–2011
0,53 → 0,97; hedef yıllık %12). Pencere uzunluğu (126 gün) DOĞRULANAMADI.

**Daniel, Moskowitz (2016).** "Momentum crashes." *JFE* 122(2), 221–247.
https://doi.org/10.1016/j.jfineco.2015.12.002 — çöküşler panik dönemlerinde, piyasa düşüp
oynaklık yüksekken toparlanma başladığında (Temmuz–Ağustos 1932; Mart–Mayıs 2009: kaybedenler
+%163, kazananlar +%8). Çalışma makalesi sürümünden: WML Sharpe 0,71.

**Bu site için:** `momentum` puanı (t−21 / t−252 getirisi) / 252 günlük yıllık oynaklık; bu,
Barroso-Santa-Clara'nın portföy düzeyinde ölçeklemesinin hisse düzeyindeki basit karşılığıdır
(Baltussen ve ark. hisse düzeyinde ölçeklemeyi de önerir). Parametreler literatürün standart
12-1 ve beşte birlik tasarımıdır; ayar yapılmadı.

## 3. Düşük oynaklık

- **Ang, Hodrick, Xing, Zhang (2006).** "The Cross-Section of Volatility and Expected Returns."
  *JF* 61(1), 259–299. https://doi.org/10.1111/j.1540-6261.2006.00836.x — yüksek idiyosenkratik
  oynaklıklı hisselerin getirisi "abysmally low"; büyüklük, B/M, momentum ve likidite açıklamıyor
  (NBER WP sürümü: uç beşte birlikler farkı ayda −%1,06).
- **Blitz, van Vliet (2007).** "The Volatility Effect." *JPM* 34(1), 102–113.
  https://doi.org/10.3905/jpm.2007.698039 — küresel 1986–2006, düşük ve yüksek oynaklık ondalıkları
  arasında yıllık 12 puan alfa farkı. "Revisited" (*JPM* 46(2), 2019,
  https://doi.org/10.3905/jpm.2019.1.114): devir düşük, arbitrajla kaybolduğuna az kanıt.
- **Frazzini, Pedersen (2014).** "Betting against beta." *JFE* 111(1), 1–25.
  https://doi.org/10.1016/j.jfineco.2013.10.005 — ABD BAB Sharpe 0,78 (1926–2012).
- **Eleştiri:** Novy-Marx, Velikov (2022), "Betting against betting against beta," *JFE* 143(1),
  80–106, https://doi.org/10.1016/j.jfineco.2021.05.023 — BAB'ın performansı büyük ölçüde mikro
  hisselerin ağırlığından (ikincil özet).
- **S&P 500 Low Volatility Index** (2012 SEC FWP metni,
  https://www.sec.gov/Archives/edgar/data/83246/000114420412016831/v306941_fwp.htm): S&P 500'ün
  son 252 işlem günü günlük getiri standart sapması en düşük 100 hissesi. Güncel metodoloji
  belgesi DOĞRULANAMADI (erişim engellendi).
- **Türkiye:** Akarsu (2023), "Idiosyncratic volatility, network centrality, and stock returns,"
  *Borsa Istanbul Review* 23(5), 1191–1206, https://doi.org/10.1016/j.bir.2023.07.006 — Türkiye'de
  geçmiş ayın IVOL'u ile getiri ilişkisi **pozitif** (Ang ve ark.'nın tersi).
- **Bu site için:** `dusuk_oynaklik` 252 günlük toplam oynaklık (S&P endeks tanımıyla aynı
  pencere), evrende en düşük %20 AL. BIST'te ters çıkması ön kayıtlı bir olasılıktır.

## 4. Kalite / kârlılık

**Novy-Marx (2013).** "The other side of value: The gross profitability premium." *JFE* 108(1),
1–28. https://doi.org/10.1016/j.jfineco.2013.01.003
- GP/A = (hasılat − satışların maliyeti) / toplam varlıklar; 1963–2010, finansallar hariç.
  Değer ağırlıklı beşte birlik farkı ayda %0,31 (t = 2,49), FF3 alfası %0,52 (t = 4,49).
  Büyüme stratejisidir (HML yüklemesi negatif); değerle birleşince güçlü bir hedge.
- **Türkiye:** Atılgan, Günaydın (2020), "Türkiye Piyasalarında Pay Getirisi Anomalileri,"
  *Journal of Economics, Finance and Accounting* 7(4), 409–418,
  https://doi.org/10.17261/Pressacademia.2020.1372 — Sabancı 2019 raporundaki rakamlarla
  (Datastream, USD bazlı, 1988–2018): kârlılık ayda +%1,71 (t = 2,11). Dergi sürümünde rakamlar
  farklı olabilir.
- **Bu site için:** `karlilik` yalnızca BIST'te (KAP yayın zamanıyla, bankalar hariç, 460 günden
  eski rapor kullanılmaz). Bilanço verisindeki bölünme ve yayın tarihi düzeltmeleri diğer PR'da
  olduğundan `STRATEGY_FUNDAMENTALS` açılana kadar test edilmez.

## 5. Bilanço sonrası fiyat kayması (PEAD)

- **Ball, Brown (1968).** *Journal of Accounting Research* 6(2), 159–178.
  https://doi.org/10.2307/2490232 — kazanç sürprizi ile fiyat tepkisi arasındaki ilk sistematik
  kanıt.
- **Bernard, Thomas (1989).** *JAR* 27 (Ek), 1–36. https://doi.org/10.2307/2491062 — SUE uç
  ondalıklarında 60 işlem gününde ≈ ±%2 kayma (Fink 2020 derlemesinden, ikincil).
- **Chan, Jegadeesh, Lakonishok (1996).** "Momentum Strategies." *JF* 51(5), 1681–1713.
  https://doi.org/10.1111/j.1540-6261.1996.tb05222.x — geçmiş getiri ve kazanç sürprizi kaymayı
  ayrı ayrı öngörüyor.
- **Brandt, Kishore, Santa-Clara, Venkatachalam.** "Earnings Announcements are Full of
  Surprises." SSRN çalışma makalesi (2006–2008), https://doi.org/10.2139/ssrn.909563; dergi yayını
  bulunamadı. İkincil özete göre duyuru çevresindeki fiyat tepkisi (EAR) ile sıralama yılda ≈ %7,55
  anormal getiri, SUE'den güçlü ve tersine dönmüyor (1987–2004).
- **Eleştiri:** Martineau (2022), "Rest in Peace Post-Earnings Announcement Drift," *Critical
  Finance Review* 11(3–4), 613–646, https://doi.org/10.1561/104.00000122 — büyük hisselerde PEAD
  2006'dan beri yok, mikro hisselerde de yakın zamanda kayboldu. Subrahmanyam (2025, SSRN 5930255,
  hakemsiz; ikincil): 2001–2024 t = 2,18, mikrolar çıkınca t = 1,43. Meursault ve ark. (2023),
  "PEAD.txt," *JFQA* 58(6), 2299–2326: metinden ölçülen sürprizin kayması klasik PEAD'den büyük.
- **Türkiye:** Ahlatcıoğlu, Okay (2021), "Post-earnings announcement drift: Evidence from Turkey,"
  *Borsa Istanbul Review* 21(1), 92–103, https://doi.org/10.1016/j.bir.2020.09.001 — BIST'te PEAD
  var: 60 günlük üçte birlik farkı SUE ile %2,9, EAR ile %2,2; büyüklük etkiyi zayıflatıyor.
- **Bu site için:** analist beklentisi ve tutarlı bir kazanç sürprizi verisi olmadığından sürpriz
  EAR ile ölçülür (Brandt ve ark.; Ahlatcıoğlu-Okay'ın EAR sürümü): açıklamadan önceki son
  kapanıştan tepki gününün ertesine hisse − ölçüt log getirisi, önceki 60 günün fazla getiri
  oynaklığıyla z'ye çevrilir. 60 işlem günü geçerli (Bernard-Thomas penceresi). Olaylar: BIST'te
  KAP finansal rapor yayın zamanı, ABD'de SEC 8-K madde 2.02 kabul zamanı.

## 6. Kısa vadeli geri dönüş ve teknik kurallar (karşılaştırma)

- **Jegadeesh (1990)**, *JF* 45(3), 881–898, https://doi.org/10.1111/j.1540-6261.1990.tb05110.x —
  aylık getirilerde negatif otokorelasyon; uç ondalık farkı ayda %2,49 (1934–1987).
- **Lehmann (1990)**, "Fads, Martingales, and Market Efficiency," *QJE* 105(1),
  https://doi.org/10.2307/2937816 — haftalık kazanan/kaybedenler ertesi hafta tersine dönüyor.
- **Brock, Lakonishok, LeBaron (1992)**, *JF* 47(5), 1731–1764,
  https://doi.org/10.1111/j.1540-6261.1992.tb04681.x — DJIA 1897–1986 hareketli ortalama ve
  kırılım kurallarını destekliyor (maliyetsiz).
- **Sullivan, Timmermann, White (1999)**, *JF* 54(5), 1647–1691,
  https://doi.org/10.1111/0022-1082.00163 — 7.846 kural; örneklem dışı 1987–1996'da en iyi kural
  başarısız (p = 0,322); 100 yılın en iyi kuralının başabaş maliyeti işlem başına %0,27.
- **Bajgrowicz, Scaillet (2012)**, *JFE* 106(3), 473–491,
  https://doi.org/10.1016/j.jfineco.2012.06.001 — yanlış keşif oranı düzeltmesiyle en iyi kurallar
  önceden seçilemiyor; düşük maliyetler bile performansı siliyor.
- **RSI:** Wilder (1978), *New Concepts in Technical Trading Systems* (kitap). RSI'ye özgü hakemli
  bir test DOĞRULANAMADI.
- **Türkiye:** Bildik, Gülay (2007), *International Review of Finance* 7(1–2), 61–87,
  https://doi.org/10.1111/j.1468-2443.2007.00068.x — İMKB'de karşıt strateji yılda ≈ %15
  (1–36 ay). Atılgan-Günaydın (2020): 1 aylık geri dönüş −%1,10 (t = −2,04).
- **Bu site için:** `rsi` (Wilder 14, 30/70) kanıtı zayıf bir karşılaştırma kuralıdır; BIST'teki
  geri dönüş kanıtı nedeniyle orada brüt artı çıkabilir, ama sık sinyal değişimi maliyetle
  sonucu siler. Beklenti "işe yaramadı"dır.

## 7. Haber ve LLM tabanlı sinyaller

- **Lopez-Lira, Tang.** "Can ChatGPT forecast stock price movements? Return predictability and
  large language models." *JFE* 184 (2026), 104335. https://doi.org/10.1016/j.jfineco.2026.104335 ;
  arXiv 2304.07619 — modelin bilgi kesiminden sonraki başlıklarla ilk tepki ve sonraki kayma
  öngörülüyor (özellikle küçük hisseler ve olumsuz haber); kullanım yaygınlaştıkça getiri düşüyor.
- **Glasserman, Lin (2024).** "Assessing Look-Ahead Bias in Stock Return Predictions Generated by
  GPT Sentiment Analysis." *Journal of Financial Data Science* 6(1), 25–42.
  https://doi.org/10.3905/jfds.2023.1.143 — örneklem içinde şirket adı çıkarılmış başlıklar daha iyi;
  geçmiş testte modelin bilgisi sızar, örneklem dışında sorun değil.
- **Anic, Barbon, Seiz, Zarattini (2025).** "ChatGPT in Systematic Investing — Enhancing
  Risk-Adjusted Returns with LLMs." arXiv 2510.26228 (hakemsiz). https://arxiv.org/abs/2510.26228 —
  S&P 500 12-1 momentumun üst iki ondalığı LLM haber puanıyla süzülüyor; test Oca 2024–Mar 2025'te
  Sharpe 0,79 → 1,06; alfa yılda %3,26 ama yalnızca %10 düzeyinde anlamlı; test dönemi kısa.
- **Chen, Pu (2026).** "Autonomous Market Intelligence: Agentic AI Nowcasting Predicts Stock
  Returns." arXiv 2601.11958 (hakemsiz). https://arxiv.org/abs/2601.11958 — Russell 1000, Nisan
  2025–Ocak 2026, gerçek zamanlı; en iyi 20 hisse günlük alfa 18,4 bp (t = 2,46). ≈ 158 gözlem,
  tablo ile metin arasında tutarsızlık var. Dergi yayını DOĞRULANAMADI.
- **Ek uyarı:** Wang, "LLM Trading Agents Earn Beta, Not Alpha," arXiv 2611.19530 (Kasım 2026,
  hakemsiz): 91 çalıştırmanın hiçbirinde anlamlı alfa yok.
- **Bu site için:** `haber_llm` geçmişte test **edilmez** (model geçmişi bilir; Glasserman-Lin).
  Yalnızca ileriye dönük kayıtla, haberin işlem görebildiği ilk günden sonra, Batch API ve ayrı
  bir alt tavanla (ADR-040 günlük tavanının içinde) puanlanır; varsayılan kapalıdır.

## 8. Aşırı uydurma ve çoklu test

- **McLean, Pontiff (2016).** "Does Academic Research Destroy Stock Return Predictability?"
  *JF* 71(1), 5–32. https://doi.org/10.1111/jofi.12365 — 97 değişken; getiriler örneklem dışında
  %26, yayından sonra %58 düşüyor. Bu yüzden karnede seçim ve test dönemi ayrı gösterilir.
- **Harvey, Liu, Zhu (2016).** "... and the Cross-Section of Expected Returns." *RFS* 29(1), 5–68.
  https://doi.org/10.1093/rfs/hhv059 — yeni faktör için t > 3,0; iddiaların çoğu muhtemelen yanlış.
  Bizim "kanıt var" eşiğimiz (t ≥ 2) bu yüzden ayrıca Deflated Sharpe ≥ 0,95 ve test döneminde
  artı ortalama ister.
- **Bailey, López de Prado (2014).** "The Deflated Sharpe Ratio." *JPM* 40(5), 94–107.
  https://doi.org/10.3905/jpm.2014.40.5.094 (yazar PDF'i: https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf)
  - SR₀ = √V[SR̂ₙ] · [(1 − γ)·Φ⁻¹(1 − 1/N) + γ·Φ⁻¹(1 − 1/(N·e))], γ ≈ 0,5772 (Euler–Mascheroni).
  - DSR = Φ((SR̂ − SR₀)·√(T − 1) / √(1 − γ̂₃·SR̂ + ((γ̂₄ − 1)/4)·SR̂²)); γ̂₃ çarpıklık, γ̂₄ ham
    basıklık (normalde 3); SR ve V dönemlik ölçekte.
  - Makalenin sayısal örneği yeniden hesaplandı (DSR ≈ 0,90); `web/app/strategies/stats.py`
    bu formülü uygular ve testi vardır.
- **Bailey, Borwein, López de Prado, Zhu (2017).** "The probability of backtest overfitting."
  *Journal of Computational Finance* 20(4). https://doi.org/10.21314/JCF.2016.322 — CSCV: T × N
  matris S parçaya bölünür, C(S, S/2) kombinasyonun her birinde eğitimde en iyi stratejinin
  testteki göreli sırası; PBO = logit ≤ 0 oranı. S = 16 için C(16, 8) = 12.870 (makaledeki 12.780
  yazım hatası). Sayfa aralığı DOĞRULANAMADI.

## 9. Gelişen piyasalar ve Türkiye (diğer)

- **Rouwenhorst (1999)**, *JF* 54(4), 1439–1464, https://doi.org/10.1111/0022-1082.00151 — 20
  gelişen piyasada momentum, küçük hisse ve değer primleri; Türkiye'nin örneklemde olup olmadığı
  DOĞRULANAMADI.
- **Griffin, Ji, Martin (2003)**, *JF* 58(6), 2515–2547,
  https://doi.org/10.1046/j.1540-6261.2003.00614.x — uluslararası momentum makro riskle
  açıklanmıyor; 1–5 yılda tersine dönüyor.
- **Cakici, Fabozzi, Tan (2013)**, *Emerging Markets Review* 16, 46–65,
  https://doi.org/10.1016/j.ememar.2013.03.001 — 18 gelişen piyasa; değer her bölgede güçlü,
  momentum Doğu Avrupa dışında var. Türkiye'nin grubu DOĞRULANAMADI.

## 10. Bu kanıttan çıkan tasarım kararları

1. Bütün stratejiler literatürdeki standart parametrelerle, **ayarsız** ön kaydedildi (ADR-042);
   deneme sayısı Deflated Sharpe'ta N olarak cezalandırılır.
2. Getiri **ölçüte göre fazla** ve **maliyet sonrası** ölçülür (Faber, MOP, BLL sonuçları brüt).
3. 2024 ve sonrası test dönemi olarak ayrılır (McLean-Pontiff: yayından sonra zayıflama).
4. Haber ve LLM sinyali yalnızca ileriye dönük kayıtla değerlendirilir (Glasserman-Lin).
5. BIST için yerel kanıt (momentum yok, geri dönüş ve kârlılık var, IVOL ters) ön kayıtlı
   beklenti olarak yazıldı; sonuç bunu doğrulasa da çürütse de olduğu gibi raporlanır.
