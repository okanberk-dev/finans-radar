# İlerleme

## Faz 0: ortam ve keşif (18 Aralık 2026, kısmen tamam)

Tamamlanan:

- Databricks CLI v1.32.0 kuruldu (resmi kurulum betiğindeki sürüm). `databricks bundle validate -t dev` bundle'ı okuyor; tek hata kimlik doğrulama eksikliği.
- Free Edition sınırları, GitHub Actions kimlik doğrulama seçenekleri, Files API, Lakeflow ve bundle sözdizimi resmi dokümanlardan doğrulandı (ADR-006, ADR-007).
- Tüm veri kaynakları için erişim yöntemi, robots.txt ve kullanım koşulları kontrol edildi (`docs/DATA_SOURCES.md`).
- **TSB kasko arşivi:** erişim kontrol edildi, indirme script'i yazıldı ve canlı çalıştırıldı (ADR-005). 16 birim testi, ağa çıkmıyor.
- Serverless dış erişim testi hazır: `scripts/phase0/run_net_probe.sh`.
- `docs/PLAN.md` yazıldı; onay bekliyor.

Bekleyen (Databricks girişi gerekiyor, PLAN K1):

- OAuth girişi: cihaz kodu akışı bu workspace'te kapalı ve bulut oturumunda tarayıcı yok.
- `bundle validate`, katalog / şema / volume doğrulaması, serverless dış erişim testi, ADR-002 ve ADR-006 güncellemesi.
- Service principal ve OAuth M2M'nin Free Edition'da çalıştığının doğrulanması.
- TSB dosyalarının `finans.bronze.manual/tsb_kasko/` volume'una yazılması.

Testler ve lint: `uv run pytest` 18 test yeşil; `ruff check` ve `ruff format --check` yeşil.

Kimlik bilgisi yenileme takvimi: henüz kimlik bilgisi oluşturulmadı. Oluşturulunca ömrü ve yenileme tarihi buraya yazılacak.
