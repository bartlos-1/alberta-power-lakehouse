-- Asset-level generation at snapshot grain, linked to the asset version valid at that time.
CREATE OR REFRESH MATERIALIZED VIEW ${aeso_catalog}.${aeso_gold_schema}.fact_generation_snapshot
COMMENT 'Per-asset net generation (MW) at ~15-minute snapshot grain, joined to the SCD2 asset version'
TBLPROPERTIES ('delta.feature.timestampNtz' = 'supported')  -- Alberta local time is TIMESTAMP_NTZ
AS
SELECT
  CAST(date_format(date_trunc('HOUR', g.effective_at_utc), 'yyyyMMddHH') AS BIGINT) AS datetime_key,
  g.effective_at_utc,
  g.effective_at_mpt,
  g.asset_id,
  a.asset_key,
  g.fuel_type,
  g.sub_fuel_type,
  g.fuel_technology,  -- joins dim_fuel_type
  g.net_generation_mw,
  g.max_capability_mw,
  g.contingency_reserve_mw,
  g.net_generation_mw / NULLIF(g.max_capability_mw, 0)              AS capacity_factor
FROM ${aeso_catalog}.${aeso_silver_schema}.asset_generation_snapshot g
LEFT JOIN ${aeso_catalog}.${aeso_gold_schema}.dim_asset a
  ON  a.asset_id = g.asset_id
  AND (a.valid_to IS NULL OR g.effective_at_utc < a.valid_to)
  -- Snapshots taken before the asset list was first pulled fall back to version 1.
  AND (g.effective_at_utc >= a.valid_from OR a.version_number = 1);
