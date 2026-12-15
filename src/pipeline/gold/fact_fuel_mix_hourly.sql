-- Snapshots (~every 15 min) averaged to the hour: average MW over an hour ~= MWh produced.
CREATE OR REFRESH MATERIALIZED VIEW ${aeso_catalog}.${aeso_gold_schema}.fact_fuel_mix_hourly
COMMENT 'Hourly generation by fuel type (avg MW from snapshots), share of total and pool price'
TBLPROPERTIES ('delta.feature.timestampNtz' = 'supported')  -- Alberta local time is TIMESTAMP_NTZ
AS
WITH hourly AS (
  SELECT
    date_trunc('HOUR', effective_at_utc) AS interval_start_utc,
    fuel_type,
    AVG(net_generation_mw)               AS avg_net_generation_mw,
    AVG(max_capability_mw)               AS avg_capability_mw,
    COUNT(*)                             AS snapshot_count
  FROM ${aeso_catalog}.${aeso_silver_schema}.fuel_mix_snapshot
  GROUP BY 1, 2
)
SELECT
  CAST(date_format(h.interval_start_utc, 'yyyyMMddHH') AS BIGINT)  AS datetime_key,
  h.interval_start_utc,
  CAST(from_utc_timestamp(h.interval_start_utc, 'America/Edmonton') AS TIMESTAMP_NTZ) AS interval_start_mpt,
  h.fuel_type,
  h.avg_net_generation_mw,
  h.avg_capability_mw,
  h.avg_net_generation_mw / NULLIF(h.avg_capability_mw, 0)         AS capacity_factor,
  -- Share of positive generation (storage charging is negative and excluded from the total).
  GREATEST(h.avg_net_generation_mw, 0)
    / NULLIF(SUM(GREATEST(h.avg_net_generation_mw, 0)) OVER (PARTITION BY h.interval_start_utc), 0)
                                                                   AS generation_share,
  h.snapshot_count,
  p.pool_price
FROM hourly h
LEFT JOIN ${aeso_catalog}.${aeso_silver_schema}.pool_price p
  ON p.interval_start_utc = h.interval_start_utc;
