"""Silver: typed, validated, deduplicated tables.

Pattern per dataset:
  bronze (raw text)  ->  staged view (parsed + expectations)  ->  AUTO CDC into silver

AUTO CDC keeps exactly one row per business key and resolves conflicts by
`extracted_at`, so overlapping daily pulls and AESO's own revisions (a forecast
pool price later replaced by the settled price) become upserts, not duplicates.
The asset list is stored as SCD Type 2 to keep the history of status/owner changes.
"""

import dlt

from aeso_lakehouse.transforms import parsing as P

CATALOG = spark.conf.get("aeso_catalog")  # noqa: F821
BRONZE = spark.conf.get("aeso_bronze_schema")  # noqa: F821
SILVER = spark.conf.get("aeso_silver_schema")  # noqa: F821

# Newer runtimes name this create_auto_cdc_flow; apply_changes is the older alias.
auto_cdc = getattr(dlt, "create_auto_cdc_flow", None) or dlt.apply_changes


def bronze_env(dataset: str):
    return P.parse_envelope(spark.readStream.table(f"{CATALOG}.{BRONZE}.{dataset}_raw"))  # noqa: F821


def silver_table(
    name: str,
    source_dataset: str,
    parser,
    keys: list[str],
    comment: str,
    drop_if: dict[str, str],
    warn_if: dict[str, str] | None = None,
    scd_type: int = 1,
) -> None:
    staged = f"{name}_staged"

    @dlt.view(name=staged, comment=f"Parsed {source_dataset} rows before dedup")
    @dlt.expect_all_or_drop(drop_if)
    @dlt.expect_all(warn_if or {})
    def _staged():
        return parser(bronze_env(source_dataset))

    target = f"{CATALOG}.{SILVER}.{name}"
    dlt.create_streaming_table(
        name=target,
        comment=comment,
        # *_mpt columns (Alberta local time) are TIMESTAMP_NTZ, a Delta feature enabled per table.
        table_properties={"quality": "silver", "delta.feature.timestampNtz": "supported"},
    )
    kwargs = {}
    if scd_type == 2:
        # Only real attribute changes open a new version, not a re-pull of the same values.
        kwargs["track_history_except_column_list"] = ["extracted_at", "_source_file"]
    auto_cdc(
        target=target,
        source=staged,
        keys=keys,
        sequence_by="extracted_at",
        stored_as_scd_type=scd_type,
        **kwargs,
    )


silver_table(
    "pool_price",
    "pool_price",
    P.parse_pool_price,
    keys=["interval_start_utc"],
    comment="Hourly pool price ($/MWh), latest revision per hour; is_settled = final price.",
    drop_if={"valid_interval": "interval_start_utc IS NOT NULL"},
    warn_if={
        "price_within_market_limits": "pool_price IS NULL OR pool_price BETWEEN 0 AND 999.99",
        "has_price_or_forecast": "pool_price IS NOT NULL OR forecast_pool_price IS NOT NULL",
    },
)

silver_table(
    "smp",
    "smp",
    P.parse_smp,
    keys=["interval_start_utc"],
    comment="System marginal price intervals ($/MWh): one row per price change.",
    drop_if={"valid_interval": "interval_start_utc IS NOT NULL"},
    warn_if={
        "smp_within_market_limits": "system_marginal_price BETWEEN 0 AND 999.99",
        "interval_ordered": "interval_end_utc IS NULL OR interval_end_utc >= interval_start_utc",
    },
)

silver_table(
    "load",
    "load",
    P.parse_load,
    keys=["interval_start_utc"],
    comment="Hourly Alberta internal load (MW), actual and AESO forecast.",
    drop_if={"valid_interval": "interval_start_utc IS NOT NULL"},
    warn_if={"positive_load": "actual_load_mw IS NULL OR actual_load_mw > 0"},
)

silver_table(
    "fuel_mix_snapshot",
    "csd_summary",
    P.parse_fuel_mix,
    keys=["effective_at_utc", "fuel_type"],
    comment="Generation by fuel type from ~15-minute supply/demand snapshots (MW).",
    drop_if={
        "valid_effective_time": "effective_at_utc IS NOT NULL",
        "has_fuel_type": "fuel_type IS NOT NULL AND fuel_type <> ''",
    },
    warn_if={
        "generation_within_capability": "net_generation_mw <= max_capability_mw * 1.05 + 1",
    },
)

silver_table(
    "interchange_snapshot",
    "csd_summary",
    P.parse_interchange,
    keys=["effective_at_utc", "path"],
    comment="Actual flow on each intertie (MW, + import / - export) from supply/demand snapshots.",
    drop_if={
        "valid_effective_time": "effective_at_utc IS NOT NULL",
        "has_path": "path IS NOT NULL",
    },
)

silver_table(
    "asset_generation_snapshot",
    "csd_assets",
    P.parse_asset_generation,
    keys=["effective_at_utc", "asset_id"],
    comment="Net generation per asset from ~15-minute snapshots (MW).",
    drop_if={
        "valid_effective_time": "effective_at_utc IS NOT NULL",
        "has_asset": "asset_id IS NOT NULL AND asset_id <> ''",
    },
    warn_if={
        "generation_within_capability": "net_generation_mw <= max_capability_mw * 1.05 + 1",
    },
)

silver_table(
    "asset_history",
    "asset_list",
    P.parse_asset_list,
    keys=["asset_id"],
    comment="SCD Type 2 history of registered assets (__START_AT / __END_AT validity window).",
    drop_if={"has_asset_id": "asset_id IS NOT NULL AND asset_id <> ''"},
    scd_type=2,
)
