-- Price duration curve: for each year, the price exceeded in X% of hours.
CREATE OR REPLACE VIEW ${aeso_catalog}.${aeso_gold_schema}.v_price_duration_curve
COMMENT 'Price duration curve per year: price at each percentile of hours, sorted high to low'
AS
WITH ranked AS (
  SELECT
    d.year,
    f.pool_price,
    NTILE(100) OVER (PARTITION BY d.year ORDER BY f.pool_price DESC) AS pct_of_hours
  FROM ${aeso_catalog}.${aeso_gold_schema}.fact_pool_price_hourly f
  JOIN ${aeso_catalog}.${aeso_gold_schema}.dim_datetime d ON d.datetime_key = f.datetime_key
  WHERE f.is_settled
)
SELECT year, pct_of_hours, MIN(pool_price) AS price_exceeded
FROM ranked
GROUP BY year, pct_of_hours
