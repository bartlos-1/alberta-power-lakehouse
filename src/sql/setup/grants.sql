-- Governance: read access to the curated layer only. Raw and intermediate layers stay
-- private to the pipeline owner; analysts and dashboards read gold.
GRANT USE CATALOG ON CATALOG ${aeso_catalog} TO `account users`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${aeso_catalog}.${aeso_gold_schema} TO `account users`;
COMMENT ON SCHEMA ${aeso_catalog}.${aeso_gold_schema} IS 'Curated star schema for Alberta power market analytics (facts, dims, analysis views)';
COMMENT ON SCHEMA ${aeso_catalog}.${aeso_silver_schema} IS 'Typed, validated and deduplicated AESO data (one row per business key)';
COMMENT ON SCHEMA ${aeso_catalog}.${aeso_bronze_schema} IS 'Raw landed API responses, append-only, one row per file';
