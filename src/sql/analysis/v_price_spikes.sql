-- Price spike episodes: consecutive hours at or above the 99th percentile price,
-- collapsed into one row per episode with the gaps-and-islands technique.
CREATE OR REPLACE VIEW ${aeso_catalog}.${aeso_gold_schema}.v_price_spikes
COMMENT 'Spike episodes: runs of consecutive settled hours priced at or above the P99 pool price'
AS
WITH settled AS (
  SELECT interval_start_utc, interval_start_mpt, pool_price
  FROM ${aeso_catalog}.${aeso_gold_schema}.fact_pool_price_hourly
  WHERE is_settled
),
threshold AS (
  SELECT percentile_approx(pool_price, 0.99) AS p99_price FROM settled
),
spike_hours AS (
  SELECT
    s.*,
    t.p99_price,
    -- Consecutive hours share the same (hour number - row number) value: the island id.
    CAST(unix_timestamp(s.interval_start_utc) / 3600 AS BIGINT)
      - ROW_NUMBER() OVER (ORDER BY s.interval_start_utc)            AS island_id
  FROM settled s
  CROSS JOIN threshold t
  WHERE s.pool_price >= t.p99_price
)
SELECT
  MIN(interval_start_mpt)                    AS episode_start_mpt,
  MAX(interval_start_mpt) + INTERVAL 1 HOUR  AS episode_end_mpt,
  COUNT(*)                                   AS duration_hours,
  MAX(pool_price)                            AS peak_price,
  ROUND(AVG(pool_price), 2)                  AS avg_price,
  MAX(p99_price)                             AS p99_threshold
FROM spike_hours
GROUP BY island_id
