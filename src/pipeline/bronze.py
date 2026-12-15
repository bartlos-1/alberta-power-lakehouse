"""Bronze: one streaming table per landed dataset, raw and append-only.

Auto Loader reads each landing folder incrementally (only new files are
processed on each triggered run). Every file is kept as a single row of raw
text plus lineage columns, so bronze never fails on an upstream schema change;
parsing and typing happen in silver, where expectations can catch problems.
"""

import dlt
from pyspark.sql import functions as F

CATALOG = spark.conf.get("aeso_catalog")  # noqa: F821  (spark is injected by the pipeline runtime)
BRONZE = spark.conf.get("aeso_bronze_schema")  # noqa: F821
LANDING = spark.conf.get("aeso_landing_path")  # noqa: F821

DATASETS = {
    "pool_price": "Hourly pool price API responses",
    "smp": "System marginal price API responses",
    "load": "Alberta internal load (actual + forecast) API responses",
    "csd_summary": "Current supply/demand summary snapshots (fuel mix, interchange)",
    "csd_assets": "Current per-asset generation snapshots",
    "asset_list": "Daily asset list pulls (source for the SCD2 asset dimension)",
}


def bronze_table(dataset: str, comment: str) -> None:
    @dlt.table(
        name=f"{CATALOG}.{BRONZE}.{dataset}_raw",
        comment=f"{comment}. One row per landed file; raw JSON envelope in `value`.",
        table_properties={"quality": "bronze"},
    )
    def _raw():
        return (
            spark.readStream.format("cloudFiles")  # noqa: F821
            .option("cloudFiles.format", "text")
            .option("wholetext", "true")
            .load(f"{LANDING}/{dataset}/")
            .select(
                F.col("value"),
                F.col("_metadata.file_path").alias("_source_file"),
                F.col("_metadata.file_modification_time").alias("_file_modified_at"),
                F.current_timestamp().alias("_ingested_at"),
            )
        )


for _name, _comment in DATASETS.items():
    bronze_table(_name, _comment)
