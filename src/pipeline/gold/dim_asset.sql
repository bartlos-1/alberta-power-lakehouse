-- SCD Type 2 asset dimension. One row per version of an asset's registration
-- (status, owner, type); the fact tables join to the version valid at event time.
CREATE OR REFRESH MATERIALIZED VIEW ${aeso_catalog}.${aeso_gold_schema}.dim_asset
COMMENT 'Generating asset dimension, SCD Type 2 (valid_from/valid_to), with latest observed fuel type'
AS
WITH latest_fuel AS (
  SELECT
    asset_id,
    max_by(fuel_type, effective_at_utc)     AS fuel_type,
    max_by(sub_fuel_type, effective_at_utc) AS sub_fuel_type,
    max_by(fuel_technology, effective_at_utc) AS fuel_technology
  FROM ${aeso_catalog}.${aeso_silver_schema}.asset_generation_snapshot
  GROUP BY asset_id
)
SELECT
  xxhash64(h.asset_id, h.__START_AT)                                  AS asset_key,
  h.asset_id,
  h.asset_name,
  h.asset_type,
  h.operating_status,
  h.pool_participant_id,
  h.pool_participant_name,
  h.has_multiple_participants,
  h.is_net_to_grid,
  h.includes_storage,
  f.fuel_type,
  f.sub_fuel_type,
  f.fuel_technology,
  ROW_NUMBER() OVER (PARTITION BY h.asset_id ORDER BY h.__START_AT)   AS version_number,
  h.__START_AT                                                        AS valid_from,
  h.__END_AT                                                          AS valid_to,
  h.__END_AT IS NULL                                                  AS is_current
FROM ${aeso_catalog}.${aeso_silver_schema}.asset_history h
LEFT JOIN latest_fuel f ON f.asset_id = h.asset_id;
