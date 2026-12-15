CREATE OR REPLACE VIEW ${aeso_catalog}.${aeso_gold_schema}.v_daily_price_summary
COMMENT 'Daily pool price statistics (settled hours only), split into on-peak and off-peak'
AS
SELECT
  d.date_mpt,
  ROUND(AVG(f.pool_price), 2)                                       AS avg_price,
  ROUND(AVG(CASE WHEN d.is_on_peak THEN f.pool_price END), 2)       AS on_peak_avg_price,
  ROUND(AVG(CASE WHEN NOT d.is_on_peak THEN f.pool_price END), 2)   AS off_peak_avg_price,
  MAX(f.pool_price)                                                 AS max_price,
  MIN(f.pool_price)                                                 AS min_price,
  ROUND(STDDEV(f.pool_price), 2)                                    AS price_stddev,
  COUNT(*)                                                          AS settled_hours
FROM ${aeso_catalog}.${aeso_gold_schema}.fact_pool_price_hourly f
JOIN ${aeso_catalog}.${aeso_gold_schema}.dim_datetime d ON d.datetime_key = f.datetime_key
WHERE f.is_settled
GROUP BY d.date_mpt
