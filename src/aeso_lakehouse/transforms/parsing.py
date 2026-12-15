"""Parse raw landing envelopes into typed silver-ready DataFrames.

Bronze keeps each landed file as one row of raw text (`value`). These functions
are pure PySpark (no pipeline decorators) so they can be unit tested locally and
reused by the Lakeflow pipeline in `src/pipeline/silver.py`.

All functions expect `spark.sql.session.timeZone = UTC`; AESO publishes UTC
timestamps as "yyyy-MM-dd HH:mm" strings. Mountain-time columns are derived from
UTC (not parsed from the *_mpt strings) because local time repeats an hour when
daylight saving ends, so UTC is the only safe key.
"""

from __future__ import annotations

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F
from pyspark.sql import types as T

ALBERTA_TZ = "America/Edmonton"
AESO_TS_FORMAT = "yyyy-MM-dd HH:mm"

ENVELOPE_SCHEMA = T.StructType(
    [
        T.StructField("dataset", T.StringType()),
        T.StructField("params", T.MapType(T.StringType(), T.StringType())),
        T.StructField("extracted_at", T.StringType()),
        # StringType keeps the nested payload as raw JSON text for per-dataset parsing.
        T.StructField("payload", T.StringType()),
    ]
)


def _str_struct(*names: str) -> T.StructType:
    """Read every field as string: AESO mixes numbers and numeric strings, and
    blank strings mean "not yet available" (e.g. unsettled pool prices)."""
    return T.StructType([T.StructField(n, T.StringType()) for n in names])


def _report(report_name: str, row: T.StructType) -> T.StructType:
    return T.StructType(
        [T.StructField("return", T.StructType([T.StructField(report_name, T.ArrayType(row))]))]
    )


POOL_PRICE_SCHEMA = _report(
    "Pool Price Report",
    _str_struct("begin_datetime_utc", "pool_price", "forecast_pool_price", "rolling_30day_avg"),
)
SMP_SCHEMA = _report(
    "System Marginal Price Report",
    _str_struct("begin_datetime_utc", "end_datetime_utc", "system_marginal_price", "volume"),
)
LOAD_SCHEMA = _report(
    "Actual Forecast Report",
    _str_struct("begin_datetime_utc", "alberta_internal_load", "forecast_alberta_internal_load"),
)
CSD_SUMMARY_SCHEMA = T.StructType(
    [
        T.StructField(
            "return",
            T.StructType(
                [
                    T.StructField("effective_datetime_utc", T.StringType()),
                    T.StructField("alberta_internal_load", T.StringType()),
                    T.StructField("total_net_generation", T.StringType()),
                    T.StructField("net_actual_interchange", T.StringType()),
                    T.StructField(
                        "generation_data_list",
                        T.ArrayType(
                            _str_struct(
                                "fuel_type",
                                "aggregated_maximum_capability",
                                "aggregated_net_generation",
                                "aggregated_dispatched_contingency_reserve",
                            )
                        ),
                    ),
                    T.StructField(
                        "interchange_list", T.ArrayType(_str_struct("path", "actual_flow"))
                    ),
                ]
            ),
        )
    ]
)
CSD_ASSETS_SCHEMA = T.StructType(
    [
        T.StructField(
            "return",
            T.StructType(
                [
                    T.StructField("last_updated_datetime_utc", T.StringType()),
                    T.StructField(
                        "asset_list",
                        T.ArrayType(
                            _str_struct(
                                "asset",
                                "fuel_type",
                                "sub_fuel_type",
                                "maximum_capability",
                                "net_generation",
                                "dispatched_contingency_reserve",
                            )
                        ),
                    ),
                ]
            ),
        )
    ]
)
ASSET_LIST_SCHEMA = T.StructType(
    [
        T.StructField(
            "return",
            T.ArrayType(
                # Field order matters: array_sort orders structs field by field, so
                # rows for the same asset_ID end up adjacent (see parse_asset_list).
                _str_struct(
                    "asset_ID",
                    "pool_participant_ID",
                    "asset_name",
                    "asset_type",
                    "operating_status",
                    "pool_participant_name",
                    "net_to_grid_asset_flag",
                    "asset_incl_storage_flag",
                )
            ),
        )
    ]
)


# ---------- column helpers ----------


def aeso_ts(c: Column | str) -> Column:
    """'yyyy-MM-dd HH:mm' (UTC) -> TIMESTAMP."""
    return F.to_timestamp(F.col(c) if isinstance(c, str) else c, AESO_TS_FORMAT)


def to_mountain(utc: Column) -> Column:
    """UTC instant -> Alberta wall-clock time as TIMESTAMP_NTZ."""
    return F.from_utc_timestamp(utc, ALBERTA_TZ).cast("timestamp_ntz")


def num(c: str) -> Column:
    """Numeric string -> DOUBLE; blank or '-' become NULL."""
    trimmed = F.trim(F.col(c))
    return F.when(trimmed.isin("", "-"), None).otherwise(trimmed).cast("double")


def text(c: str) -> Column:
    """Trimmed, upper-cased string; blank becomes NULL."""
    t = F.upper(F.trim(F.col(c)))
    return F.when(t == "", None).otherwise(t)


# ---------- envelope ----------


def parse_envelope(bronze: DataFrame) -> DataFrame:
    """Bronze row (`value` = whole file) -> dataset, params, extracted_at, payload + lineage."""
    env = F.from_json(F.col("value"), ENVELOPE_SCHEMA)
    lineage = [c for c in ("_source_file", "_ingested_at") if c in bronze.columns]
    return bronze.select(
        env["dataset"].alias("dataset"),
        env["params"].alias("params"),
        F.to_timestamp(env["extracted_at"]).alias("extracted_at"),
        env["payload"].alias("payload"),
        *lineage,
    )


def _explode_report(env: DataFrame, schema: T.StructType, report: str) -> DataFrame:
    rows = F.from_json(F.col("payload"), schema)["return"][report]
    lineage = [c for c in ("_source_file",) if c in env.columns]
    return env.select("extracted_at", *lineage, F.explode_outer(rows).alias("r")).where(
        F.col("r").isNotNull()
    )


# ---------- per-dataset parsers ----------


def parse_pool_price(env: DataFrame) -> DataFrame:
    df = _explode_report(env, POOL_PRICE_SCHEMA, "Pool Price Report")
    utc = aeso_ts("r.begin_datetime_utc")
    return df.select(
        utc.alias("interval_start_utc"),
        to_mountain(utc).alias("interval_start_mpt"),
        num("r.pool_price").alias("pool_price"),
        num("r.forecast_pool_price").alias("forecast_pool_price"),
        num("r.rolling_30day_avg").alias("rolling_30day_avg"),
        "extracted_at",
        *[c for c in ("_source_file",) if c in df.columns],
    ).withColumn("is_settled", F.col("pool_price").isNotNull())


def parse_smp(env: DataFrame) -> DataFrame:
    df = _explode_report(env, SMP_SCHEMA, "System Marginal Price Report")
    utc = aeso_ts("r.begin_datetime_utc")
    end_utc = aeso_ts("r.end_datetime_utc")
    return df.select(
        utc.alias("interval_start_utc"),
        end_utc.alias("interval_end_utc"),
        to_mountain(utc).alias("interval_start_mpt"),
        num("r.system_marginal_price").alias("system_marginal_price"),
        num("r.volume").alias("volume_mw"),
        "extracted_at",
        *[c for c in ("_source_file",) if c in df.columns],
    )


def parse_load(env: DataFrame) -> DataFrame:
    df = _explode_report(env, LOAD_SCHEMA, "Actual Forecast Report")
    utc = aeso_ts("r.begin_datetime_utc")
    return df.select(
        utc.alias("interval_start_utc"),
        to_mountain(utc).alias("interval_start_mpt"),
        num("r.alberta_internal_load").alias("actual_load_mw"),
        num("r.forecast_alberta_internal_load").alias("forecast_load_mw"),
        "extracted_at",
        *[c for c in ("_source_file",) if c in df.columns],
    )


def _csd_summary(env: DataFrame) -> DataFrame:
    ret = F.from_json(F.col("payload"), CSD_SUMMARY_SCHEMA)["return"]
    lineage = [c for c in ("_source_file",) if c in env.columns]
    return env.select("extracted_at", *lineage, ret.alias("ret"))


def parse_fuel_mix(env: DataFrame) -> DataFrame:
    df = _csd_summary(env)
    utc = aeso_ts("ret.effective_datetime_utc")
    lineage = [c for c in ("_source_file",) if c in df.columns]
    return df.select(
        utc.alias("effective_at_utc"),
        "extracted_at",
        *lineage,
        F.explode("ret.generation_data_list").alias("r"),
    ).select(
        "effective_at_utc",
        to_mountain(F.col("effective_at_utc")).alias("effective_at_mpt"),
        text("r.fuel_type").alias("fuel_type"),
        num("r.aggregated_maximum_capability").alias("max_capability_mw"),
        num("r.aggregated_net_generation").alias("net_generation_mw"),
        num("r.aggregated_dispatched_contingency_reserve").alias("contingency_reserve_mw"),
        "extracted_at",
        *lineage,
    )


def parse_interchange(env: DataFrame) -> DataFrame:
    df = _csd_summary(env)
    utc = aeso_ts("ret.effective_datetime_utc")
    lineage = [c for c in ("_source_file",) if c in df.columns]
    return df.select(
        utc.alias("effective_at_utc"),
        "extracted_at",
        *lineage,
        F.explode("ret.interchange_list").alias("r"),
    ).select(
        "effective_at_utc",
        to_mountain(F.col("effective_at_utc")).alias("effective_at_mpt"),
        F.trim("r.path").alias("path"),
        # Positive = import into Alberta, negative = export.
        num("r.actual_flow").alias("actual_flow_mw"),
        "extracted_at",
        *lineage,
    )


def asset_id_from_label(c: Column) -> Column:
    """The CSD report labels units like 'Battle River #5 (BR5)'. Pull the ID out of the
    trailing parentheses when present, otherwise the label already is the ID."""
    extracted = F.regexp_extract(c, r"\(([A-Za-z0-9_]+)\)\s*$", 1)
    return F.when(extracted == "", F.trim(c)).otherwise(extracted)


def parse_asset_generation(env: DataFrame) -> DataFrame:
    ret = F.from_json(F.col("payload"), CSD_ASSETS_SCHEMA)["return"]
    lineage = [c for c in ("_source_file",) if c in env.columns]
    df = env.select(
        aeso_ts(ret["last_updated_datetime_utc"]).alias("effective_at_utc"),
        "extracted_at",
        *lineage,
        F.explode(ret["asset_list"]).alias("r"),
    )
    return df.select(
        "effective_at_utc",
        to_mountain(F.col("effective_at_utc")).alias("effective_at_mpt"),
        asset_id_from_label(F.col("r.asset")).alias("asset_id"),
        F.trim("r.asset").alias("asset_label"),
        text("r.fuel_type").alias("fuel_type"),
        # Gas units carry their technology here as e.g. COMBINED_CYCLE; normalise it to the
        # spelling the supply/demand summary uses ("COMBINED CYCLE"). Blank for other fuels.
        F.regexp_replace(text("r.sub_fuel_type"), "_", " ").alias("sub_fuel_type"),
        # Same granularity as fuel_mix_snapshot.fuel_type, so both join dim_fuel_type.
        F.coalesce(F.regexp_replace(text("r.sub_fuel_type"), "_", " "), text("r.fuel_type")).alias(
            "fuel_technology"
        ),
        num("r.maximum_capability").alias("max_capability_mw"),
        num("r.net_generation").alias("net_generation_mw"),
        num("r.dispatched_contingency_reserve").alias("contingency_reserve_mw"),
        "extracted_at",
        *lineage,
    )


def _flag(c: str) -> Column:
    return F.upper(F.trim(F.col(c))).isin("Y", "YES", "TRUE", "1")


def parse_asset_list(env: DataFrame) -> DataFrame:
    """One row per asset_id. A few assets (e.g. NX01) are listed once per pool participant;
    keep the participant with the lowest ID and flag the asset as shared, so asset_id stays
    a unique key for the SCD2 history. Done inside the array (sort, then compare neighbours)
    because an aggregation would not work on a stream without a watermark."""
    rows = F.array_sort(F.from_json(F.col("payload"), ASSET_LIST_SCHEMA)["return"])

    def same_asset(other: Column, x: Column) -> Column:
        return F.coalesce(other["asset_ID"] == x["asset_ID"], F.lit(False))

    tagged = F.transform(
        rows,
        lambda x, i: F.struct(
            x.alias("r"),
            (~same_asset(F.get(rows, i - 1), x)).alias("is_first"),
            same_asset(F.get(rows, i + 1), x).alias("is_shared"),
        ),
    )
    lineage = [c for c in ("_source_file",) if c in env.columns]
    df = env.select(
        "extracted_at", *lineage, F.explode(F.filter(tagged, lambda t: t["is_first"])).alias("t")
    )
    return df.select(
        F.trim("t.r.asset_ID").alias("asset_id"),
        F.trim("t.r.asset_name").alias("asset_name"),
        F.trim("t.r.asset_type").alias("asset_type"),
        F.trim("t.r.operating_status").alias("operating_status"),
        F.trim("t.r.pool_participant_ID").alias("pool_participant_id"),
        F.trim("t.r.pool_participant_name").alias("pool_participant_name"),
        F.col("t.is_shared").alias("has_multiple_participants"),
        _flag("t.r.net_to_grid_asset_flag").alias("is_net_to_grid"),
        _flag("t.r.asset_incl_storage_flag").alias("includes_storage"),
        "extracted_at",
        *lineage,
    )


PARSERS = {
    "pool_price": parse_pool_price,
    "smp": parse_smp,
    "load": parse_load,
    "fuel_mix": parse_fuel_mix,
    "interchange": parse_interchange,
    "asset_generation": parse_asset_generation,
    "asset_list": parse_asset_list,
}
