-- What is running when prices are high? Compares each fuel's average share of
-- generation in the most expensive 5% of hours against all other hours. Prices are
-- ranked only among hours that have fuel-mix data: ranking over the full price history
-- (from 2020) would set the threshold from the 2021-2023 price spikes, which the
-- snapshot period (from December 2026) almost never reaches.
CREATE OR REPLACE VIEW ${aeso_catalog}.${aeso_gold_schema}.v_fuel_mix_by_price_band
COMMENT 'Average generation share by fuel type in the top-5% price hours vs all other hours, ranked among hours with fuel-mix data'
AS
WITH ranked AS (
  SELECT
    interval_start_utc,
    PERCENT_RANK() OVER (ORDER BY pool_price) AS price_pct_rank
  FROM ${aeso_catalog}.${aeso_gold_schema}.fact_pool_price_hourly
  WHERE is_settled
    AND interval_start_utc IN (
      SELECT interval_start_utc FROM ${aeso_catalog}.${aeso_gold_schema}.fact_fuel_mix_hourly
    )
),
banded AS (
  SELECT
    interval_start_utc,
    CASE WHEN price_pct_rank >= 0.95 THEN 'Top 5% price hours' ELSE 'Other hours' END AS price_band
  FROM ranked
)
SELECT
  b.price_band,
  ft.fuel_name,
  ft.fuel_group,
  ROUND(AVG(m.generation_share), 4)          AS avg_generation_share,
  ROUND(AVG(m.avg_net_generation_mw), 1)     AS avg_net_generation_mw,
  ROUND(AVG(m.capacity_factor), 3)           AS avg_capacity_factor,
  COUNT(DISTINCT m.interval_start_utc)       AS hours
FROM ${aeso_catalog}.${aeso_gold_schema}.fact_fuel_mix_hourly m
JOIN banded b ON b.interval_start_utc = m.interval_start_utc
JOIN ${aeso_catalog}.${aeso_gold_schema}.dim_fuel_type ft ON ft.fuel_type = m.fuel_type
GROUP BY b.price_band, ft.fuel_name, ft.fuel_group
