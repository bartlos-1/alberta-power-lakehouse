CREATE OR REPLACE VIEW ${aeso_catalog}.${aeso_gold_schema}.v_load_forecast_accuracy
COMMENT 'AESO load forecast accuracy (MAPE, bias, RMSE) by hour ending and season'
AS
SELECT
  d.season,
  d.hour_ending,
  ROUND(AVG(f.abs_pct_error) * 100, 2)              AS mape_pct,
  ROUND(AVG(f.forecast_error_mw), 1)                AS bias_mw,  -- + = actual above forecast
  ROUND(SQRT(AVG(POW(f.forecast_error_mw, 2))), 1)  AS rmse_mw,
  COUNT(*)                                          AS hours
FROM ${aeso_catalog}.${aeso_gold_schema}.fact_load_hourly f
JOIN ${aeso_catalog}.${aeso_gold_schema}.dim_datetime d ON d.datetime_key = f.datetime_key
WHERE f.actual_load_mw IS NOT NULL AND f.forecast_load_mw IS NOT NULL
GROUP BY d.season, d.hour_ending
