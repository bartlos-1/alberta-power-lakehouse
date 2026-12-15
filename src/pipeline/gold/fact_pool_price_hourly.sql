-- One row per settlement hour: pool price, forecast and system marginal price stats.
CREATE OR REFRESH MATERIALIZED VIEW ${aeso_catalog}.${aeso_gold_schema}.fact_pool_price_hourly
COMMENT 'Hourly pool price ($/MWh) with forecast error and system marginal price statistics'
TBLPROPERTIES ('delta.feature.timestampNtz' = 'supported')  -- Alberta local time is TIMESTAMP_NTZ
AS
WITH smp_intervals AS (
  SELECT
    date_trunc('HOUR', interval_start_utc) AS hour_utc,
    system_marginal_price,
    -- AESO splits SMP intervals at hour boundaries, except the interval still in effect,
    -- whose end is a placeholder (23:59 local). Capping at the hour end keeps it inside its hour.
    unix_timestamp(LEAST(interval_end_utc, date_trunc('HOUR', interval_start_utc) + INTERVAL 1 HOUR))
      - unix_timestamp(interval_start_utc) AS held_seconds
  FROM ${aeso_catalog}.${aeso_silver_schema}.smp
),
smp_hourly AS (
  SELECT
    hour_utc                                                     AS interval_start_utc,
    MIN(system_marginal_price)                                   AS smp_min,
    MAX(system_marginal_price)                                   AS smp_max,
    COUNT(*)                                                     AS smp_changes,
    -- Time-weighted average: each SMP weighted by how long it held within the hour.
    SUM(system_marginal_price * GREATEST(held_seconds, 0))
      / NULLIF(SUM(GREATEST(held_seconds, 0)), 0)                AS smp_time_weighted_avg
  FROM smp_intervals
  GROUP BY hour_utc
)
SELECT
  CAST(date_format(p.interval_start_utc, 'yyyyMMddHH') AS BIGINT)  AS datetime_key,
  p.interval_start_utc,
  p.interval_start_mpt,
  p.pool_price,
  p.forecast_pool_price,
  p.pool_price - p.forecast_pool_price                             AS forecast_error,
  p.rolling_30day_avg,
  p.pool_price / NULLIF(p.rolling_30day_avg, 0)                    AS price_to_30d_avg_ratio,
  p.is_settled,
  s.smp_min,
  s.smp_max,
  s.smp_time_weighted_avg,
  s.smp_changes,
  p.extracted_at                                                   AS last_extracted_at
FROM ${aeso_catalog}.${aeso_silver_schema}.pool_price p
LEFT JOIN smp_hourly s ON s.interval_start_utc = p.interval_start_utc;
