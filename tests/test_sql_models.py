"""Runs the real gold and analysis SQL files on local Spark.

Silver tables are emulated from the parsed fixtures (latest row per key, as AUTO CDC
would produce), then every gold model and analysis view is executed in dependency
order. This catches SQL errors and checks the key business rules.
"""

from datetime import datetime, timedelta

import pytest
from conftest import ROOT, envelope, load_fixture, render_sql
from pyspark.sql import Window
from pyspark.sql import functions as F

from aeso_lakehouse.transforms import parsing as P

GOLD_DIR = ROOT / "src" / "pipeline" / "gold"
ANALYSIS_DIR = ROOT / "src" / "sql" / "analysis"
GOLD_ORDER = [
    "dim_datetime",
    "dim_fuel_type",
    "dim_asset",
    "fact_pool_price_hourly",
    "fact_load_hourly",
    "fact_fuel_mix_hourly",
    "fact_generation_snapshot",
]


def latest_per_key(df, keys):
    w = Window.partitionBy(*keys).orderBy(F.col("extracted_at").desc())
    return df.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")


@pytest.fixture(scope="module")
def models(spark):
    def env(dataset, fixture, extracted_at="2024-11-03T10:00:00.000000Z", payload=None):
        rows = [
            (
                envelope(dataset, payload or load_fixture(fixture), extracted_at),
                "f",
                datetime(2024, 1, 1),
            )
        ]
        df = spark.createDataFrame(
            rows, "value string, _source_file string, _ingested_at timestamp"
        )
        return P.parse_envelope(df)

    # A later pull revises the unsettled 09:00 hour: silver must keep only the revision.
    revised = load_fixture("pool_price")
    revised["return"]["Pool Price Report"] = [
        {
            "begin_datetime_utc": "2024-11-03 09:00",
            "pool_price": "812.50",
            "forecast_pool_price": "35.25",
            "rolling_30day_avg": "64.10",
        }
    ]
    pool = P.parse_pool_price(env("pool_price", "pool_price")).unionByName(
        P.parse_pool_price(env("pool_price", None, "2024-11-03T12:00:00.000000Z", revised))
    )

    silver = {
        "pool_price": latest_per_key(pool, ["interval_start_utc"]),
        "smp": P.parse_smp(env("smp", "smp")),
        "load": P.parse_load(env("load", "load")),
        "fuel_mix_snapshot": P.parse_fuel_mix(env("csd_summary", "csd_summary")),
        "asset_generation_snapshot": P.parse_asset_generation(env("csd_assets", "csd_assets")),
    }
    # SCD2 history as AUTO CDC would store it: EC04 changed owner at 2024-11-03 12:00 UTC,
    # before the 15:05 snapshot, so that snapshot must join to version 2.
    assets = P.parse_asset_list(env("asset_list", "asset_list"))
    v1 = assets.withColumn("__START_AT", F.lit(datetime(2024, 10, 1)).cast("timestamp")).withColumn(
        "__END_AT",
        F.when(F.col("asset_id") == "EC04", F.lit(datetime(2024, 11, 3, 12))).cast("timestamp"),
    )
    v2 = (
        assets.where("asset_id = 'EC04'")
        .withColumn("pool_participant_name", F.lit("New Owner Inc"))
        .withColumn("__START_AT", F.lit(datetime(2024, 11, 3, 12)).cast("timestamp"))
        .withColumn("__END_AT", F.lit(None).cast("timestamp"))
    )
    silver["asset_history"] = v1.unionByName(v2)

    for name, df in silver.items():
        df.createOrReplaceTempView(f"silver_{name}")

    out = {}
    for name in GOLD_ORDER:
        df = spark.sql(render_sql(GOLD_DIR / f"{name}.sql"))
        df.createOrReplaceTempView(f"gold_{name}")
        out[name] = df
    for path in sorted(ANALYSIS_DIR.glob("*.sql")):
        df = spark.sql(render_sql(path))
        df.createOrReplaceTempView(f"gold_{path.stem}")
        out[path.stem] = df
    return out


def test_every_model_executes(models):
    for name, df in models.items():
        df.limit(5).collect()  # forces analysis + execution
        assert df.columns, name


def test_dim_datetime_keys_unique_and_dst_handled(models):
    d = models["dim_datetime"]
    assert d.count() == d.select("datetime_key").distinct().count()
    nov3 = d.where("date_mpt = '2024-11-03'")
    assert nov3.count() == 25  # the DST fall-back day has 25 hours
    assert nov3.where("is_repeated_dst_hour").count() == 1
    mar10 = d.where("date_mpt = '2024-03-10'")
    assert mar10.count() == 23  # spring-forward day has 23 hours
    he = d.where("interval_start_utc = '2024-11-03 06:00:00'").first()
    assert (he.hour_ending, he.day_name, he.is_weekend, he.is_on_peak) == (1, "Sunday", True, False)


def test_pool_price_fact_uses_latest_revision_and_smp_stats(models):
    f = models["fact_pool_price_hourly"]
    assert f.count() == 4
    revised = f.where("interval_start_utc = '2024-11-03 09:00:00'").first()
    assert revised.pool_price == 812.5 and revised.is_settled
    h6 = f.where("interval_start_utc = '2024-11-03 06:00:00'").first()
    assert (h6.smp_min, h6.smp_max, h6.smp_changes) == (40.0, 41.75, 2)
    # 17 min at 40.00 and 43 min at 41.75
    assert h6.smp_time_weighted_avg == pytest.approx((40 * 17 + 41.75 * 43) / 60)
    assert h6.forecast_error == pytest.approx(41.27 - 40.10)
    assert h6.datetime_key == 2024110306
    # The interval still in effect has a placeholder end (next day 06:59 UTC): capped at 09:00.
    h8 = f.where("interval_start_utc = '2024-11-03 08:00:00'").first()
    assert (h8.smp_time_weighted_avg, h8.smp_changes) == (50.0, 1)


def test_fuel_mix_shares_exclude_storage_charging(models):
    m = models["fact_fuel_mix_hourly"]
    total_share = m.agg(F.sum("generation_share")).first()[0]
    assert total_share == pytest.approx(1.0)
    assert m.where("fuel_type = 'ENERGY STORAGE'").first().generation_share == 0.0
    gas = m.where("fuel_type = 'COMBINED CYCLE'").first()
    assert gas.generation_share == pytest.approx(7650 / (7650 + 2210 + 310 + 201 + 60))


def test_scd2_join_picks_version_valid_at_snapshot_time(models):
    dim = models["dim_asset"]
    assert dim.where("asset_id = 'EC04'").count() == 2
    assert (
        dim.where("asset_id = 'EC04' AND is_current").first().pool_participant_name
        == "New Owner Inc"
    )
    g = models["fact_generation_snapshot"]
    assert g.count() == 4  # no fan-out from the range join
    ec04 = g.where("asset_id = 'EC04'").first()
    current_key = dim.where("asset_id = 'EC04' AND is_current").first().asset_key
    assert ec04.asset_key == current_key


def test_fuel_type_dimension_covers_observed_codes(models):
    ft = {r.fuel_type: r for r in models["dim_fuel_type"].collect()}
    assert ft["WIND"].is_renewable and not ft["COMBINED CYCLE"].is_renewable
    assert ft["COMBINED CYCLE"].fuel_group == "Fossil"
    assert ft["ENERGY STORAGE"].fuel_group == "Storage"


def test_price_spike_islands(models):
    spikes = models["v_price_spikes"].collect()
    # With 4 settled hours the P99 is the max price: one single-hour episode.
    assert len(spikes) == 1 and spikes[0].peak_price == 812.5 and spikes[0].duration_hours == 1


def test_load_accuracy_and_daily_summary(models):
    acc = models["v_load_forecast_accuracy"].collect()
    assert {r.hours for r in acc} == {1}  # two complete hours, different HE
    daily = models["v_daily_price_summary"].collect()
    assert sum(r.settled_hours for r in daily) == 4


def test_fuel_mix_price_bands_rank_only_hours_with_generation(spark):
    """The top-5% band is relative to hours that have generation data. Older hours, with
    much higher prices and no fuel mix, must not set the threshold."""
    hour = lambda h: datetime(2026, 12, 1) + timedelta(hours=h)  # noqa: E731
    old = [(hour(h), 500.0, True) for h in range(20)]  # pricey history, no fuel mix
    recent = [(hour(100 + i), p, True) for i, p in enumerate([10.0, 20.0, 30.0, 90.0])]
    spark.createDataFrame(
        old + recent, "interval_start_utc timestamp, pool_price double, is_settled boolean"
    ).createOrReplaceTempView("band_fact_pool_price_hourly")
    spark.createDataFrame(
        [(ts, f, 0.5, 100.0, 0.4) for ts, _, _ in recent for f in ("WIND", "COGENERATION")],
        "interval_start_utc timestamp, fuel_type string, generation_share double, "
        "avg_net_generation_mw double, capacity_factor double",
    ).createOrReplaceTempView("band_fact_fuel_mix_hourly")
    spark.createDataFrame(
        [("WIND", "Wind", "Renewable"), ("COGENERATION", "Gas - cogeneration", "Fossil")],
        "fuel_type string, fuel_name string, fuel_group string",
    ).createOrReplaceTempView("band_dim_fuel_type")

    sql = render_sql(ANALYSIS_DIR / "v_fuel_mix_by_price_band.sql").replace("gold_", "band_")
    hours = {(r.price_band, r.fuel_name): r.hours for r in spark.sql(sql).collect()}
    assert hours[("Top 5% price hours", "Wind")] == 1  # the $90 hour
    assert hours[("Other hours", "Wind")] == 3
