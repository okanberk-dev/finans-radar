# Strateji sinyalleri: gerçek veride sonuçlar (ADR-042)

Tarama sinyalidir, yatırım tavsiyesi değildir; geçmiş performans geleceği göstermez.

## Güncel sonuçlar (2026-12-21 22:21 UTC derlemesi)

Kaynak: canlı sitenin derlemesi, `strateji` görevinin 2026-12-22 03:40 UTC çıktısı. Son veri günü BIST'te 2026-12-21, ABD'de 2026-12-18. Yöntem, eşikler ve dönemler değişmedi (ADR-042): 15 işlem günlük ufuk, maliyet düşülmüş, ölçüte göre fazla getiri; seçim dönemi 2024 öncesi, test dönemi 2024 ve sonrası.

| Strateji | Pazar | Durum | Bugün sinyal / evren | Seçim: n / isabet / ort. net / t / DSR | Test: n / isabet / ort. net / t |
|---|---|---|---|---|---|
| Trend (200 gün + 3 ay) | BIST | İşe yaramadı | 90 / 100 | 24.342 / %48 / +0,09% / 0,94 / 0,00 | 3.326 / %52 / +0,64% / 1,67 |
| Zaman serisi momentumu | BIST | İşe yaramadı | 89 / 100 | 30.038 / %49 / −0,01% / −0,03 / 0,00 | 4.020 / %53 / −0,05% / −0,13 |
| Momentum 12-1 (oynaklığa göre) | BIST | İşe yaramadı | 89 / 100 | 12.264 / %51 / −0,12% / −0,66 / 0,00 | 1.649 / %54 / −0,32% / −0,35 |
| Düşük oynaklık | BIST | **Kanıt zayıf** | 90 / 100 | 12.379 / %54 / +0,48% / 2,84 / 0,15 | 1.673 / %55 / +1,76% / 1,44 |
| Kârlılık (brüt kâr / varlıklar) | BIST | Yetersiz veri | 28 / 100 | 0 | 12 / %75 / +9,75% / – |
| Bilanço sonrası kayma | BIST | İşe yaramadı, **eksik takvimle** | 28 / 100 | 6.619 / %51 / +0,07% / −1,15 / 0,00 | 490 / %54 / +0,81% / 2,09 |
| RSI(14) 30/70 | BIST | İşe yaramadı | 95 / 100 | 4.245 / %50 / −0,69% / −3,78 / 0,00 | 615 / %45 / −3,66% / −3,48 |
| Trend (200 gün + 3 ay) | ABD | İşe yaramadı | 492 / 500 | 52.989 / %48 / −0,12% / −1,82 / 0,00 | 13.001 / %48 / −0,16% / −0,43 |
| Zaman serisi momentumu | ABD | İşe yaramadı | 490 / 500 | 64.470 / %49 / −0,09% / −1,94 / 0,00 | 14.855 / %49 / +0,02% / 0,46 |
| Momentum 12-1 (oynaklığa göre) | ABD | İşe yaramadı | 490 / 500 | 25.996 / %50 / −0,12% / −1,25 / 0,00 | 5.988 / %50 / +0,15% / 0,48 |
| Düşük oynaklık | ABD | İşe yaramadı | 492 / 500 | 26.096 / %47 / −0,45% / −2,75 / 0,00 | 6.372 / %49 / +0,15% / −0,44 |
| Kârlılık (brüt kâr / varlıklar) | ABD | İşe yaramadı | 175 / 500 | 9.020 / %51 / −0,07% / −0,45 / 0,00 | 2.906 / %49 / −0,54% / −1,38 |
| Bilanço sonrası kayma | ABD | İşe yaramadı | 377 / 500 | 36.076 / %49 / −0,12% / −2,29 / 0,00 | 9.010 / %50 / −0,05% / −0,15 |
| RSI(14) 30/70 | ABD | **Kanıt zayıf** | 497 / 500 | 6.441 / %52 / +0,25% / 1,03 / 0,00 | 1.937 / %53 / −0,03% / −0,71 |

`t` günlük serinin ortalamasından, "ort. net" sinyallerin ortalamasından gelir; bu yüzden işaretleri ayrılabilir. `haber_llm` geçmişe dönük test edilmez, yalnızca ileriye kaydedilir.

### Sonuç: açıkça

1. **Hiçbir strateji "Kanıt var" eşiğine ulaşmadı.** Sinyaller tek başına al ya da sat gerekçesi değildir.
2. **En iyisi yine BIST düşük oynaklık:** seçimde t 2,84, testte +1,76%. Deflated Sharpe 0,15, gereken 0,95: bu kadar deneme arasında şansla da çıkabilir.
3. **ABD RSI "zayıf" eşiğini kıl payı geçiyor** (t 1,03, eşik 1,0) ve test döneminde eksi. Pratikte işe yaramıyor.
4. **BIST trend artık "zayıf" değil** (t 1,34'ten 0,94'e indi). Kural ve eşik değişmedi; fark yenilenen fiyat verisinden geliyor, hangi günlerden geldiği ayrıca incelenmedi. Eşiğe bu kadar yakın bir sonuç zaten güvenilir değildi.
5. **ABD bilanço sonrası kayma ve ABD kârlılık artık ölçüldü ve işe yaramadı.** Bilanço kayması seçim döneminde anlamlı biçimde ters yönde (t −2,29).
6. **BIST bilanço sonrası kaymanın sonucu geçici.** KAP rapor takviminin bir kısmı inmedi (ADR-043 Değişiklik 1): 2012-02 ile 2024-11 arasında 25 ay eksik, 2024-12 ile 2026-11 arası hiç istenmedi. Test dönemi ve bugünkü sinyaller bu yüzden eksik. Takvim dolunca yeniden ölçülecek.
7. **BIST kârlılık sinyal üretmeye başladı ama karnesi yok.** 171 hissenin rapor içeriği var, hepsi 2026-11-09 sonrası. Testteki 12 sinyalden sonuç çıkmaz.
8. **ABD sonuçları temkinle okunmalı:** evren bugünkü endeks üyeleri, borsadan çıkanlar yok.
9. **Canlı karne henüz boş.** BIST'te 21 Aralık'a, ABD'de 18 Aralık'a kadar kayıt var; ilk puanlar 15 işlem günü dolunca gelir.

---

## İlk sonuçlar (2026-12-21, geçersiz)

ADR-042 Değişiklik 2 (#8) ve ADR-043'ten öncesine aittir; karşılaştırma için duruyor.

Çalıştırma: 2026-12-21, canlı sitenin verisi (son veri günü 2026-12-17), `python -m app.strategies rapor --adim 15`.

- **Kapsam:** BIST 873 hisse, ABD 516 hisse; sinyaller 2005-01-03'ten itibaren.
- **Dönemler:** seçim dönemi 2024 öncesi; test dönemi 2024-01-01 ve sonrası.
- **Ölçüm:** 15 işlem günlük ufuk; maliyet ve spread düşülmüş; ölçüte göre fazla getiri (`bist_ew`, `us_ew`). SAT sinyalinde işaret ters çevrilir, yani pozitif değer SAT'ın haklı çıktığını gösterir.
- **Çoklu test:** deneme sayısı N = 32. PBO: BIST 0,14, ABD 0,22.
- **Süre:** derleme 21 sn sürdü; bellek sınırı 320MB, tek iş parçacığı.

Tarama sinyalidir, yatırım tavsiyesi değildir; geçmiş performans geleceği göstermez.

> **Düzeltme (2026-12-21):** ilk sürümde "Kanıt var" eşiği yanlışlıkla t ≥ 2,5 yazılmıştı (doğrusu t ≥ 2,0) ve 17 Aralık kayıtlarının puanlanacağı söylenmişti (geç yazıldıkları için puanlanmazlar). Tablolardaki sayılar ve durumlar değişmedi.

### Birincil ufuk (15 gün), AL ve SAT birlikte

| Strateji | Pazar | Durum | Seçim: n / isabet / ort. net / t / DSR | Test: n / isabet / ort. net / t |
|---|---|---|---|---|
| Trend (200 gün + 3 ay) | BIST | Kanıt zayıf | 24.351 / %48 / +0,12% / 1,34 / 0,01 | 3.380 / %51 / +0,37% / 0,95 |
| Zaman serisi momentumu | BIST | İşe yaramadı | 29.964 / %49 / +0,06% / 0,76 / 0,00 | 4.092 / %53 / −0,00% / −0,08 |
| Momentum 12-1 (oynaklığa göre) | BIST | İşe yaramadı | 12.231 / %51 / −0,06% / −0,23 / 0,00 | 1.670 / %52 / −0,41% / −0,42 |
| Düşük oynaklık | BIST | Kanıt zayıf | 12.351 / %54 / +0,40% / 2,27 / 0,07 | 1.712 / %54 / +1,14% / 0,83 |
| Kârlılık (brüt kâr / varlıklar) | BIST | Yetersiz veri | 0 | 0 |
| Bilanço sonrası kayma | BIST | Yetersiz veri | 0 | 4 |
| RSI(14) 30/70 | BIST | İşe yaramadı | 4.142 / %50 / −0,47% / −2,99 / 0,00 | 660 / %42 / −3,05% / −2,47 |
| Trend (200 gün + 3 ay) | ABD | İşe yaramadı | 52.716 / %49 / −0,08% / −1,37 / 0,00 | 13.354 / %48 / −0,10% / −0,17 |
| Zaman serisi momentumu | ABD | İşe yaramadı | 64.488 / %49 / −0,07% / −1,46 / 0,00 | 15.583 / %49 / +0,11% / 0,97 |
| Momentum 12-1 (oynaklığa göre) | ABD | İşe yaramadı | 26.014 / %50 / −0,06% / −0,57 / 0,00 | 6.276 / %50 / +0,16% / 0,56 |
| Düşük oynaklık | ABD | İşe yaramadı | 26.106 / %47 / −0,51% / −3,12 / 0,00 | 6.610 / %47 / −0,94% / −1,83 |
| RSI(14) 30/70 | ABD | İşe yaramadı | 6.312 / %52 / +0,14% / 0,34 / 0,00 | 1.785 / %52 / −0,14% / −1,05 |

`haber_llm` bu sürümde kapalı. `karlilik` ABD'de yok: SEC verisinde yayım tarihli brüt kâr bulunmuyor.

### Ufuklara göre (seçim dönemi): ort. net / t

| Strateji | Pazar | 5 gün | 15 gün | 21 gün |
|---|---|---|---|---|
| Trend | BIST | −0,07% / −1,51 | +0,12% / 1,34 | +0,10% / 0,78 |
| Zaman serisi momentumu | BIST | −0,08% / −1,78 | +0,06% / 0,76 | +0,04% / 0,41 |
| Momentum 12-1 | BIST | −0,22% / −2,56 | −0,06% / −0,23 | −0,15% / −0,59 |
| Düşük oynaklık | BIST | +0,12% / 1,33 | +0,40% / 2,27 | +0,47% / 2,03 |
| RSI(14) 30/70 | BIST | −0,27% / −0,97 | −0,47% / −2,99 | −0,69% / −3,46 |
| Trend | ABD | −0,07% / −1,85 | −0,08% / −1,37 | −0,13% / −1,61 |
| Zaman serisi momentumu | ABD | −0,03% / −1,08 | −0,07% / −1,46 | −0,08% / −1,20 |
| Momentum 12-1 | ABD | −0,07% / −1,03 | −0,06% / −0,57 | −0,06% / −0,45 |
| Düşük oynaklık | ABD | −0,23% / −2,44 | −0,51% / −3,12 | −0,76% / −3,56 |
| RSI(14) 30/70 | ABD | +0,05% / −1,30 | +0,14% / 0,34 | +0,05% / 0,43 |

### AL sepeti ve ölçüt, yıllık bileşik (15 günlük örtüşmeyen pencereler, maliyetli)

| Strateji | Pazar | Dönem | AL: TL / reel TL / USD | Ölçüt: TL / reel TL / USD |
|---|---|---|---|---|
| Trend | BIST | seçim | +21,1% / +4,5% / +3,0% | +19,1% / +2,8% / +1,3% |
| Trend | BIST | test | −6,5% / −29,7% / −22,2% | −2,4% / −26,5% / −18,8% |
| Düşük oynaklık | BIST | seçim | +22,7% / +5,9% / +4,3% | +19,1% / +2,8% / +1,3% |
| Düşük oynaklık | BIST | test | +12,8% / −15,1% / −6,2% | −2,4% / −26,5% / −18,8% |
| Momentum 12-1 | BIST | test | −27,8% / −45,7% / −39,9% | −2,4% / −26,5% / −18,8% |
| RSI(14) 30/70 | BIST | test | −33,5% / −49,9% / −44,7% | −2,4% / −26,5% / −18,8% |
| Momentum 12-1 | ABD | test | +45,5% / +9,4% / +21,1% | +39,8% / +5,0% / +16,3% |
| Düşük oynaklık | ABD | test | +27,2% / −4,4% / +5,9% | +39,8% / +5,0% / +16,3% |

Tam tablo (tüm stratejiler, AL ve SAT ayrımı): `python -m app.strategies rapor`.

### O günkü sonuç

1. **Hiçbir strateji "Kanıt var" eşiğine ulaşmadı** (seçim döneminde t ≥ 2,0, DSR ≥ 0,95 ve test döneminde pozitif). En yakını BIST düşük oynaklık: t ve test koşulunu geçti, DSR koşulunda kaldı (0,07). Görülen en iyi sonuç bile şansla açıklanabilir.
2. **BIST düşük oynaklık** en umut verici olanı: seçimde +0,40%/15 gün (t 2,27), testte +1,14%, isabet %54. Ancak test döneminde anlamlı değil (t 0,83), DSR 0,07. Kazancın çoğu SAT tarafından geliyor: yüksek oynaklıklı hisseler ölçütün gerisinde kalıyor (SAT seçim +0,59%, test +1,29%). Bu sonuç, Türkiye literatüründeki pozitif IVOL bulgusuyla çelişiyor (bkz. araştırma notu); ileriye dönük kayıtta izlenmeli.
3. **BIST trend** zayıf (t 1,34). Test döneminde AL sepeti ölçütün gerisinde kaldı (yıllık TL −6,5% ve −2,4%).
4. **Momentum (12-1 ve 12 ay) BIST'te çalışmıyor.** Bu, Türkiye'de momentum bulunamayan önceki çalışmalarla uyumlu. Test döneminde BIST momentum AL sepeti yılda %28 kaybettirdi.
5. **RSI 30/70 iki pazarda da çalışmıyor.** BIST'te anlamlı biçimde ters yönde: seçim t −2,99, test t −2,47. Aşırı satılanı almak ve aşırı alınanı satmak kaybettirdi. Bu bir "ters çevir" önerisi değildir: kural ön kayıtlıdır ve sonradan çevirmek veri avcılığı olur.
6. **ABD'de hiçbir strateji çalışmadı.** Düşük oynaklık anlamlı biçimde negatif (t −3,12). ABD evreni bugünkü endeks üyelerinden oluştuğu için hayatta kalma yanlılığı var: bugüne kalmış yüksek oynaklıklı hisseler geçmişte kazanan görünür. Bu yüzden ABD sonuçları güvenilir değil, iki yönde de.
7. **Temel veriye dayalı iki strateji ölçülemedi.**
   - Kârlılık: evrende hiçbir tarihte, son 460 günde yayımlanmış raporu olan 20 hisse yok.
   - Bilanço sonrası kayma: seçim döneminde olay yok, testte yalnızca 4 olay.
   - Muhtemel neden, sitedeki KAP finansal rapor geçmişinin kısa olması. Bu, kuralın çıktısından çıkarıldı; tablodaki rapor sayısı ayrıca doğrulanmadı. Eşikler değiştirilmedi.
8. **Gerçek dış-örneklem testi ileriye dönük kayıttır.** İlk kayıtlar (2026-12-17 sinyalleri; BIST 463, ABD 2.464) 21 Aralık'ta, yani işlem günü olan 18 Aralık'ın kapanışından sonra yazıldı. Bu yüzden geç sayılır ve canlı karneye girmez. Karne, zamanında yazılan sonraki kayıtlarla başlar.
