"""Bronze: ham Parquet dosyaları Auto Loader ile artımlı olarak tablolara alınır."""

from pipeline_env import BRONZE_DATASETS, RAW_ROOT, available, spark, table
from pyspark import pipelines as dp
from pyspark.sql import functions as F


def _bronze(source: str, dataset: str) -> None:
    @dp.table(
        name=table(f"bronze.{source}_{dataset}"),
        comment=f"Ham veri: {source}/{dataset} (finans-ingest)",
    )
    def _load():
        return (
            spark.readStream.format("cloudFiles")
            .option("cloudFiles.format", "parquet")
            # Aynı anahtarlı dosyanın üzerine yazılabilir; tekilleştirme silver'da
            .option("cloudFiles.allowOverwrites", "true")
            # 'cik=...' gibi klasör adlarından bölüm kolonu türetme
            .option("cloudFiles.partitionColumns", "")
            .option("cloudFiles.schemaEvolutionMode", "addNewColumns")
            .load(f"{RAW_ROOT}/{source}/{dataset}/")
            .withColumn("_file_path", F.col("_metadata.file_path"))
        )


for _source, _dataset in BRONZE_DATASETS:
    if available(_source, _dataset):
        _bronze(_source, _dataset)
