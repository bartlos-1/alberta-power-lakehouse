# Databricks notebook source
# MAGIC %md
# MAGIC # Data quality summary
# MAGIC Reads expectation results from the pipeline event log and publishes a daily
# MAGIC summary table (rows passed / failed per expectation, per table) for the dashboard.

# COMMAND ----------

dbutils.widgets.text("pipeline_id", "")
dbutils.widgets.text("aeso_catalog", "workspace")
dbutils.widgets.text("aeso_gold_schema", "gold")

pipeline_id = dbutils.widgets.get("pipeline_id")
target = f"{dbutils.widgets.get('aeso_catalog')}.{dbutils.widgets.get('aeso_gold_schema')}.dq_daily_summary"
assert pipeline_id, "pipeline_id parameter is required"

# COMMAND ----------

spark.sql(f"""
CREATE OR REPLACE TABLE {target}
COMMENT 'Daily data quality results per table and expectation, from the pipeline event log'
AS
WITH flow_progress AS (
  SELECT
    timestamp,
    origin.flow_name AS flow_name,
    from_json(
      details:flow_progress:data_quality:expectations,
      'ARRAY<STRUCT<name STRING, dataset STRING, passed_records BIGINT, failed_records BIGINT>>'
    ) AS expectations,
    CAST(details:flow_progress:data_quality:dropped_records AS BIGINT) AS dropped_records
  FROM event_log('{pipeline_id}')
  WHERE event_type = 'flow_progress'
    AND details:flow_progress:data_quality IS NOT NULL
)
SELECT
  CAST(from_utc_timestamp(timestamp, 'America/Edmonton') AS DATE) AS run_date_mpt,
  e.dataset                                                       AS table_name,
  e.name                                                          AS expectation,
  SUM(e.passed_records)                                           AS passed_records,
  SUM(e.failed_records)                                           AS failed_records,
  ROUND(SUM(e.failed_records) / NULLIF(SUM(e.passed_records) + SUM(e.failed_records), 0), 6)
                                                                  AS failure_rate
FROM flow_progress
LATERAL VIEW explode(expectations) x AS e
GROUP BY 1, 2, 3
""")

display(spark.table(target).orderBy("run_date_mpt", ascending=False).limit(50))
