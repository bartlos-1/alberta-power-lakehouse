-- Fuel types / generation technologies seen in the data, enriched with a grouping. The
-- supply/demand summary reports gas by technology (COGENERATION, COMBINED CYCLE, ...); assets
-- report GAS plus a sub type, normalised to the same technology names in silver. Unknown new codes still appear
-- (grouped as 'Other') so a new AESO fuel type never silently disappears from reports.
CREATE OR REFRESH MATERIALIZED VIEW ${aeso_catalog}.${aeso_gold_schema}.dim_fuel_type
COMMENT 'Fuel type dimension: AESO fuel codes with display name, group and renewable flag'
AS
WITH mapping AS (
  SELECT * FROM VALUES
    ('COGENERATION',    'Gas - cogeneration',    'Fossil',    false),
    ('COMBINED CYCLE',  'Gas - combined cycle',  'Fossil',    false),
    ('SIMPLE CYCLE',    'Gas - simple cycle',    'Fossil',    false),
    ('GAS FIRED STEAM', 'Gas - fired steam',     'Fossil',    false),
    ('GAS',             'Natural gas (other)',   'Fossil',    false),
    ('COAL',            'Coal',                  'Fossil',    false),
    ('DUAL FUEL',       'Dual fuel',             'Fossil',    false),
    ('WIND',            'Wind',                  'Renewable', true),
    ('SOLAR',           'Solar',                 'Renewable', true),
    ('HYDRO',           'Hydro',                 'Renewable', true),
    ('ENERGY STORAGE',  'Energy storage',        'Storage',   false),
    ('OTHER',           'Other (biomass etc.)',  'Other',     false)
  AS m(fuel_type, fuel_name, fuel_group, is_renewable)
),
observed AS (
  SELECT fuel_type FROM ${aeso_catalog}.${aeso_silver_schema}.fuel_mix_snapshot
  UNION
  SELECT fuel_technology FROM ${aeso_catalog}.${aeso_silver_schema}.asset_generation_snapshot
  UNION
  SELECT fuel_type FROM mapping
)
SELECT
  o.fuel_type,
  COALESCE(m.fuel_name, initcap(o.fuel_type)) AS fuel_name,
  COALESCE(m.fuel_group, 'Other')             AS fuel_group,
  COALESCE(m.is_renewable, false)             AS is_renewable
FROM observed o
LEFT JOIN mapping m ON m.fuel_type = o.fuel_type
WHERE o.fuel_type IS NOT NULL;
