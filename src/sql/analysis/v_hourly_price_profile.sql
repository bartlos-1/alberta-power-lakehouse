CREATE OR REPLACE VIEW ${aeso_catalog}.${aeso_gold_schema}.v_hourly_price_profile
COMMENT 'Average and median settled pool price by hour ending, season and weekday/weekend'
AS
SELECT
  d.season,
  d.hour_ending,
  CASE WHEN d.is_weekend THEN 'Weekend' ELSE 'Weekday' END  AS day_type,
  ROUND(AVG(f.pool_price), 2)                               AS avg_price,
  ROUND(percentile_approx(f.pool_price, 0.5), 2)            AS median_price,
  COUNT(*)                                                  AS hours
FROM ${aeso_catalog}.${aeso_gold_schema}.fact_pool_price_hourly f
JOIN ${aeso_catalog}.${aeso_gold_schema}.dim_datetime d ON d.datetime_key = f.datetime_key
WHERE f.is_settled
GROUP BY d.season, d.hour_ending, CASE WHEN d.is_weekend THEN 'Weekend' ELSE 'Weekday' END
