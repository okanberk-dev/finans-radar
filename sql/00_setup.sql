-- finans-radar: Unity Catalog kurulumu
-- Databricks SQL editöründe bir kez çalıştırıldı. Tekrar çalıştırmak güvenlidir (IF NOT EXISTS).

CREATE CATALOG IF NOT EXISTS finans
  COMMENT 'finans-radar: BIST, ABD, TR makro, konut ve otomobil verileri';

CREATE SCHEMA IF NOT EXISTS finans.bronze
  COMMENT 'Ham veri: kaynaktan geldiği gibi, ingest metadata ile';
CREATE SCHEMA IF NOT EXISTS finans.silver
  COMMENT 'Temizlenmiş, tipli, tekilleştirilmiş veri';
CREATE SCHEMA IF NOT EXISTS finans.gold
  COMMENT 'Analitik tablolar: reel getiriler, faktör skorları, fırsat taraması';
CREATE SCHEMA IF NOT EXISTS finans.ops
  COMMENT 'Operasyon: ingest çalıştırma kayıtları, veri tazeliği, kalite';

CREATE VOLUME IF NOT EXISTS finans.bronze.raw
  COMMENT 'Otomatik veri çekmenin (GitHub Actions / job) yazdığı ham dosyalar';
CREATE VOLUME IF NOT EXISTS finans.bronze.manual
  COMMENT 'Elle yüklenen dosyalar: TSB kasko Excel arşivi, ilan CSV dışa aktarımları vb.';
