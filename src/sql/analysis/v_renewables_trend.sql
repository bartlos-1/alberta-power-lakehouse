CREATE OR REPLACE VIEW ${aeso_catalog}.${aeso_gold_schema}.v_renewables_trend
COMMENT 'Daily wind/solar/hydro share of generation with 7- and 30-day rolling averages'
AS
WITH daily AS (
  SELECT
    CAST(m.interval_start_mpt AS DATE)                                              AS date_mpt,
    SUM(CASE WHEN ft.fuel_type = 'WIND'  THEN GREATEST(m.avg_net_generation_mw, 0) END) AS wind_mwh,
    SUM(CASE WHEN ft.fuel_type = 'SOLAR' THEN GREATEST(m.avg_net_generation_mw, 0) END) AS solar_mwh,
    SUM(CASE WHEN ft.is_renewable        THEN GREATEST(m.avg_net_generation_mw, 0) END) AS renewable_mwh,
    SUM(GREATEST(m.avg_net_generation_mw, 0))                                         AS total_mwh
  FROM ${aeso_catalog}.${aeso_gold_schema}.fact_fuel_mix_hourly m
  JOIN ${aeso_catalog}.${aeso_gold_schema}.dim_fuel_type ft ON ft.fuel_type = m.fuel_type
  GROUP BY 1
)
-- unix_date() = days since 1970-01-01, so RANGE frames cover calendar days even when some days are missing.
SELECT
  date_mpt,
  ROUND(wind_mwh / NULLIF(total_mwh, 0), 4)       AS wind_share,
  ROUND(solar_mwh / NULLIF(total_mwh, 0), 4)      AS solar_share,
  ROUND(renewable_mwh / NULLIF(total_mwh, 0), 4)  AS renewable_share,
  ROUND(AVG(renewable_mwh / NULLIF(total_mwh, 0)) OVER (
    ORDER BY unix_date(date_mpt) RANGE BETWEEN 6 PRECEDING AND CURRENT ROW), 4)  AS renewable_share_7d,
  ROUND(AVG(renewable_mwh / NULLIF(total_mwh, 0)) OVER (
    ORDER BY unix_date(date_mpt) RANGE BETWEEN 29 PRECEDING AND CURRENT ROW), 4) AS renewable_share_30d,
  ROUND(total_mwh, 0)                             AS total_mwh
FROM daily
