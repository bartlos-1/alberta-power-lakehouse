CREATE OR REFRESH MATERIALIZED VIEW ${aeso_catalog}.${aeso_gold_schema}.fact_load_hourly
COMMENT 'Hourly Alberta internal load (MW): actual vs AESO forecast'
TBLPROPERTIES ('delta.feature.timestampNtz' = 'supported')  -- Alberta local time is TIMESTAMP_NTZ
AS
SELECT
  CAST(date_format(interval_start_utc, 'yyyyMMddHH') AS BIGINT)    AS datetime_key,
  interval_start_utc,
  interval_start_mpt,
  actual_load_mw,
  forecast_load_mw,
  actual_load_mw - forecast_load_mw                                AS forecast_error_mw,
  ABS(actual_load_mw - forecast_load_mw) / NULLIF(actual_load_mw, 0) AS abs_pct_error,
  extracted_at                                                     AS last_extracted_at
FROM ${aeso_catalog}.${aeso_silver_schema}.load;
