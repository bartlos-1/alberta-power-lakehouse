from datetime import datetime

from conftest import envelope, load_fixture

from aeso_lakehouse.transforms import parsing as P


def rows(df, *cols):
    return [tuple(r[c] for c in cols) for r in df.collect()]


def test_envelope_keeps_payload_as_raw_json(bronze):
    env = P.parse_envelope(
        bronze(
            envelope(
                "pool_price",
                load_fixture("pool_price"),
                params={"startDate": "2024-11-03", "endDate": "2024-11-03"},
            )
        )
    )
    r = env.collect()[0]
    assert r.dataset == "pool_price"
    assert r.params["startDate"] == "2024-11-03"
    assert r.extracted_at == datetime(2024, 11, 3, 10, 0)
    assert r.payload.startswith("{") and "Pool Price Report" in r.payload
    assert r._source_file.endswith(".json")


def test_pool_price_types_dst_and_unsettled(bronze):
    df = P.parse_pool_price(
        P.parse_envelope(bronze(envelope("pool_price", load_fixture("pool_price"))))
    )
    got = sorted(rows(df, "interval_start_utc", "interval_start_mpt", "pool_price", "is_settled"))
    assert len(got) == 4
    # DST ends 2024-11-03: 07:00 and 08:00 UTC are both 01:00 in Alberta, but stay distinct keys.
    assert got[1][:2] == (datetime(2024, 11, 3, 7), datetime(2024, 11, 3, 1))
    assert got[2][:2] == (datetime(2024, 11, 3, 8), datetime(2024, 11, 3, 1))
    assert got[0][2] == 41.27 and got[0][3] is True
    # Blank price = not settled yet: NULL price, forecast still present.
    assert got[3][2] is None and got[3][3] is False
    assert (
        df.where("interval_start_utc = '2024-11-03 09:00:00'").first().forecast_pool_price == 35.25
    )


def test_smp_and_load(bronze):
    smp = P.parse_smp(P.parse_envelope(bronze(envelope("smp", load_fixture("smp")))))
    assert smp.count() == 4
    first = smp.orderBy("interval_start_utc").first()
    assert (first.system_marginal_price, first.volume_mw) == (40.0, 75.0)
    assert first.interval_end_utc == datetime(2024, 11, 3, 6, 17)

    load = P.parse_load(P.parse_envelope(bronze(envelope("load", load_fixture("load")))))
    got = sorted(rows(load, "interval_start_utc", "actual_load_mw", "forecast_load_mw"))
    assert got[0][1:] == (9812.0, 9750.0)
    assert got[2][1] is None  # blank actual -> NULL


def test_fuel_mix_and_interchange_from_one_snapshot(bronze):
    env = P.parse_envelope(bronze(envelope("csd_summary", load_fixture("csd_summary"))))
    mix = P.parse_fuel_mix(env)
    assert mix.count() == 6
    gas = mix.where("fuel_type = 'COMBINED CYCLE'").first()
    assert gas.effective_at_utc == datetime(2024, 11, 3, 15, 5)
    assert gas.effective_at_mpt == datetime(2024, 11, 3, 8, 5)
    assert (gas.net_generation_mw, gas.max_capability_mw) == (7650.0, 12120.0)
    assert mix.where("fuel_type = 'ENERGY STORAGE'").first().net_generation_mw == -20.0

    ic = P.parse_interchange(env)
    assert dict(rows(ic, "path", "actual_flow_mw")) == {
        "British Columbia": -150.0,
        "Montana": -60.0,
        "Saskatchewan": 0.0,
    }


def test_asset_generation_ids_and_fuel_technology(bronze):
    df = P.parse_asset_generation(
        P.parse_envelope(bronze(envelope("csd_assets", load_fixture("csd_assets"))))
    )
    got = {r.asset_id: (r.fuel_type, r.sub_fuel_type, r.fuel_technology) for r in df.collect()}
    # Gas units: COMBINED_CYCLE normalised to the fuel-mix spelling; blank sub type -> NULL.
    assert got["EC04"] == ("GAS", "COMBINED CYCLE", "COMBINED CYCLE")
    assert got["WHT1"] == ("WIND", None, "WIND")
    assert set(got) == {"EC04", "WHT1", "TVS1", "SUM1"}


def test_asset_id_from_label(spark):
    df = spark.createDataFrame([("Battle River #5 (BR5)",), ("ACD1",), (" EC04 ",)], "label string")
    ids = [r[0] for r in df.select(P.asset_id_from_label(df.label)).collect()]
    assert ids == ["BR5", "ACD1", "EC04"]


def test_asset_list_flags_and_shared_assets(bronze):
    df = P.parse_asset_list(
        P.parse_envelope(bronze(envelope("asset_list", load_fixture("asset_list"))))
    )
    assert df.count() == df.select("asset_id").distinct().count() == 6
    battery = df.where("asset_id = 'SUM1'").first()
    assert battery.includes_storage is True and battery.is_net_to_grid is True
    ec04 = df.where("asset_id = 'EC04'").first()
    assert ec04.includes_storage is False and ec04.has_multiple_participants is False
    # Listed twice (one row per participant): kept once, lowest participant ID, flagged.
    nx01 = df.where("asset_id = 'NX01'").first()
    assert (nx01.pool_participant_id, nx01.has_multiple_participants) == ("CCMC", True)
    assert df.where("asset_id = '101A'").first().operating_status == "Retired"


def test_malformed_file_yields_no_rows_instead_of_failing(bronze):
    df = P.parse_pool_price(
        P.parse_envelope(bronze("not json at all", envelope("pool_price", {"return": {}})))
    )
    assert df.count() == 0
