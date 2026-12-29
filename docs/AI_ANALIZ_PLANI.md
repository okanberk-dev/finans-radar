# Claude ile ABD hisse analizi: plan ve devam talimatı

> **Duraklatıldı (2026-12-29, ADR-048).** Repo sahibi isteyene kadar bu planda çalışma yapılmaz ve Claude'a istek gönderilmez (`AI_ENABLED` kapalı).

**Güncel düzen (2026-12-24, ADR-040 "Değişiklik 3"):** yalnızca ABD hisseleri (BIST koddan kapalı), günlük tavan 2 USD. Aşağıdaki tablo günceldir; gerçek veride hisse başına ~0,01 USD ölçüldü.

Durum (2026-12-21 öğleden sonra): **kod yayında, Coolify görevleri eklendi, veri anahtarları eksik.** Kullanıcı kararıyla (ADR-040 "Değişiklik 2") günlük tavan 2 USD, BIST şimdilik kapalı (`AI_MARKETS=abd`), sıra önce portföy sonra Nasdaq'taki ABD adayları (`AI_CANDIDATE_EXCHANGE=NASDAQ`). İlk Batch 21 Aralık'ta 17 Aralık verisiyle gitti (18 sinyal, 0,172 USD). Veri çekme anahtarları (Engeller 1) girilene kadar ABD verisi eskir ve yeni sinyal üretilmez; anahtarlar gelince her işlem günü kendiliğinden sürer. Sitede `TIINGO_API_KEY` yokken seans içi fiyat çekilmez. Plan ve en kötü maliyet için `python -m app.ai_signals --kuru` (ücretsiz).

## İstenen

- Önce portföydeki hisseler, sonra genel ABD hisseleri; adaylar şimdilik yalnızca Nasdaq'tan. BIST şimdilik yok. Günlük tavan 2 USD (2026-12-21 öğleden sonra; önceki 3 USD ve BIST 100 kararı geri alındı).
- Portföydeki her ABD hissesi için her gün AL / TUT / SAT tarama sinyali.
- Bütün ABD hisseleri (Nasdaq listesinde ~5.700 adi hisse; evrende şu an S&P 500 + Nasdaq-100, ~520) geçmiş veriyle evrene girer; aralarından "AL adayı" çıkar.
- Seans içinde anlık fiyat ve uyarılar.

## Tasarım (karma düzen)

| İş | Ne zaman | Model / yöntem | Tahmini aylık |
|---|---|---|---|
| Portföyün her hissesine AL/TUT/SAT | Her işlem günü, Massive verisi gelince (08:30 TSİ) | `claude-sonnet-5-5`, effort `medium`, Batch API | ~2,2 USD (10 hisse; ölçülen ~0,01 USD/hisse) |
| ~5.700 hissenin taranması | Her gün, pipeline | Mevcut tarama skoru, Claude yok | 0 |
| AL adayı ilk 20'ye yeni girenler (en çok 5/gün) | Her işlem günü | Sonnet 5.5, effort `medium`, Batch API | ≤ ~1,1 USD |
| Anlık fiyat, kurallı uyarılar | Seans boyunca 10 dk'da bir | Tiingo IEX `GET /iex` (tüm semboller, `tngoLast`), mevcut ücretsiz anahtar | 0 |
| Uyarı tetiklenince yeniden bakış (en çok 2/gün) | Anında | Sonnet 5.5, effort `medium`, normal istek | ≤ ~0,9 USD |
| Haftalık derin analiz (yalnızca portföy ve izleme) | Pazar | `claude-opus-5-5`, effort `medium`, Batch API | ~1,5-3 USD (10 hisse; ölçülmedi) |
| Haftalık portföy özeti | Pazar | Opus 5.5, effort `low`, `max_tokens` 16000, streaming | ~0,2 USD |
| Haber puanı (SEC 8-K, portföy ve izleme) | Saat başı | `claude-haiku-5-5`, effort `low`, Batch API | ~0 |

Toplam on hisselik portföyde ~4-6 USD/ay (tahmin). İlk plandaki 55-80 USD, pilotun kurgusal verisindeki uzun yanıtlara dayanıyordu; gerçek veride yanıt çok daha kısa.

## Ölçümler (2026-12-21, kurgusal veriyle pilot, ~1,70 USD harcandı)

Hisse başına istek ~9.150 giriş token'ı (sistem ~1.460, önbelleğe alınır).

| Model, effort | Çıktı token | Hisse başına | Sonuç |
|---|---|---|---|
| Opus 5.5 xhigh | 32.000 (sınır) | 0,67 USD | Metin yok: hepsi düşünmeye gitti |
| Sonnet 5.5 medium | 11.805 | 0,137 USD | Tam ve iyi analiz |
| Haiku 5.5 medium | 16.000 (sınır) | 0,009 USD | Yarıda kesildi |

Kurgusal veri tutarsızdı (modeller bunu yakaladı), gerçek veride düşünme daha kısa olmalı. Opus 5.5 high ölçülmedi.

Fiyatlar (USD/MTok, giriş/çıktı): Opus 5.5 4/20, Sonnet 5.5 2/10, Haiku 5.5 0,10/0,50; Batch API %50 indirim; önbellek okuma Opus 0,20, Sonnet 0,10.

## Kurallar

- Anahtar Coolify'da `finans-radar-web` uygulamasında `ANTHROPIC_API_KEY` ortam değişkeni. Repoya asla yazılmaz.
- Testler Claude'u ağa çıkmadan, sahte istemciyle sınar. Ücretli çağrı yalnızca repo sahibinin onayıyla.
- Opus 5.5'te `thinking` kapatılamaz, `budget_tokens` 400 döner, forced `tool_choice` 400 döner. Çıktı için `output_config.format` (structured outputs) kullanılır. `max_tokens` yeterince yüksek olmalı, yoksa xhigh hiç metin üretmeden kesilir.
- Sinyal etiketi AL / TUT / SAT, "tarama sinyalidir, yatırım tavsiyesi değildir" notuyla (CLAUDE.md kural 11).
- Claude sinyalleri geçmiş veride test edilemez (model geçmişi eğitiminden bilir). Her sinyal tarih ve fiyatıyla kaydedilir; isabet ileriye dönük, S&P 500'e karşı ölçülür.

## Engeller

1. `finans-radar-ingest` konteynerinde veri anahtarları yok (yalnızca `WATCHLIST_US`, `DATABRICKS_HOST` var): `DATABRICKS_TOKEN`, `TIINGO_API_KEY`, `MASSIVE_API_KEY`, `SEC_USER_AGENT`, `EVDS_API_KEY`, `TUIK_API_KEY`. Veri 17 Aralık'ta duruyor; bunlar girilmeden sinyal üretilmemeli.
2. Tiingo ücretsiz plan: saatte 50, günde 1.000 istek, ayda 1 GB; ayda ~500 yeni sembol sınırı doğrulanmadı. `/iex` yanıt boyutu sunucuda ölçülmeli (aylık 1 GB'a sığmalı). Gece geçmiş işi de aynı kotayı kullanıyor.
3. 2 yıldan eski geçmiş: Massive ücretsiz plan 2 yıl veriyor (bronze'da tüm ABD zaten var, silver evrenle süzüyor). Daha eskisi Tiingo'yla ayda ~500 sembol ya da ücretli kaynak (sormadan eklenmez).
4. Databricks Free Edition kotası ve sitenin DuckDB belleği büyüyen tabloyla izlenmeli.

## Yapılacaklar (sırayla)

1. ✅ Silver'da ABD evrenini `us_listings`'ten adi hisselere genişlet (ETF, test, varant, rüçhan, imtiyazlı hariç); S&P 500/Nasdaq-100 etiketi korunur. `tests/test_transforms.py`'ye test.
2. ✅ `us_screen`'i tüm evrende çalıştır; likidite süzgeci (ör. 20 günlük ortalama işlem hacmi) ekle.
3. ✅ `web/app/realtime.py`: Tiingo `/iex` çekimi, önbellek, kurallı uyarılara bağlama; seans saatleri dışında çekme yok.
4. ✅ `web/app/ai_signals.py`: istem (sistem önbellekli), structured output şeması (sinyal, güven, gerekçeler, tetik seviyeleri, veri notları), Batch API gönder/al, sinyal kaydı (`/data` altında), bütçe sınırı (günlük USD tavanı ortam değişkeniyle).
5. ✅ Zamanlama: sitenin mevcut görev düzeni (bildirim görevi gibi) ya da `ops/schedule.yml`: `ops/web_tasks.yml` (Coolify'a henüz eklenmedi).
6. ✅ Portföy sayfasında sinyal kartı; Strateji sayfasında ileriye dönük isabet.
7. ✅ ADR-040'ı güncelle, `docs/PROGRESS.md`, testler ve ruff yeşil.

## Başka bir Claude hesabında devam için prompt

```
finans-radar reposunda (github.com/okanberk-dev/finans-radar) çalışıyoruz. Önce CLAUDE.md'yi,
sonra docs/AI_ANALIZ_PLANI.md, docs/DECISIONS.md (ADR-040) ve docs/PROGRESS.md'yi baştan sona oku.

Görev: docs/AI_ANALIZ_PLANI.md'deki "Yapılacaklar" listesini sırayla uygula. Claude API anahtarı
Coolify'da finans-radar-web uygulamasında ANTHROPIC_API_KEY olarak duruyor; repoya asla yazma,
benden anahtar isteme. Kod Anthropic Python SDK'sını kullanır; API'yi ezberden yazma, resmi
dokümandan doğrula. Testler ağa çıkmaz. Ücretli Claude çağrısı, ücretli veri planı, gizli değer
oluşturma ve yeniden dağıtımdan önce bana sor. Her adımı küçük commit'lerle yap, sonunda testler
ve ruff yeşil olsun, PROGRESS.md'yi güncelle. Veri çekme anahtarları girilmediyse (plandaki
Engeller 1) bunu bana hatırlat ve sinyal üretimini çalıştırma.
```
