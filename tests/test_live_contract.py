"""Contract tests against real AESO responses (tests/fixtures/live, recorded 2026-12-15).

If AESO renames a field or report, changes a timestamp format or adds a fuel type, these
fail before a pipeline run silently produces NULLs.
"""

import json
import re

import pytest
from conftest import FIXTURES, ROOT, envelope
from pyspark.sql import functions as F

from aeso_lakehouse.transforms import parsing as P

LIVE = FIXTURES / "live"

CASES = [
    # (fixture, parser, key columns, columns that must be populated)
    ("pool_price", P.parse_pool_price, ["interval_start_utc"], ["forecast_pool_price"]),
    ("smp", P.parse_smp, ["interval_start_utc"], ["system_marginal_price", "interval_end_utc"]),
    ("load", P.parse_load, ["interval_start_utc"], ["forecast_load_mw"]),
    ("csd_summary", P.parse_fuel_mix, ["effective_at_utc", "fuel_type"], ["net_generation_mw"]),
    ("csd_summary", P.parse_interchange, ["effective_at_utc", "path"], ["actual_flow_mw"]),
    (
        "csd_assets",
        P.parse_asset_generation,
        ["effective_at_utc", "asset_id"],
        ["fuel_technology", "max_capability_mw", "net_generation_mw"],
    ),
    ("asset_list", P.parse_asset_list, ["asset_id"], ["asset_name", "operating_status"]),
]


def parse_live(bronze, name, parser):
    payload = json.loads((LIVE / f"{name}.json").read_text())
    return parser(P.parse_envelope(bronze(envelope(name, payload))))


@pytest.mark.parametrize(
    "name,parser,keys,required", CASES, ids=[f"{c[0]}-{c[1].__name__}" for c in CASES]
)
def test_live_payload_parses(bronze, name, parser, keys, required):
    df = parse_live(bronze, name, parser)
    n = df.count()
    assert n > 0, f"{name}: parser produced no rows"
    for col in keys + required:
        assert df.where(F.col(col).isNull()).count() == 0, f"{name}.{col} has NULLs"
    assert df.select(*keys).distinct().count() == n, f"{name}: duplicate keys"


def test_live_pool_price_has_settled_and_unsettled_hours(bronze):
    df = parse_live(bronze, "pool_price", P.parse_pool_price)
    assert {r.is_settled for r in df.select("is_settled").collect()} == {True, False}


def mapped_fuel_codes() -> set[str]:
    sql = (ROOT / "src" / "pipeline" / "gold" / "dim_fuel_type.sql").read_text()
    return set(re.findall(r"\(\s*'([A-Z ]+)'\s*,", sql))


def test_every_live_fuel_type_is_mapped(bronze):
    mix = parse_live(bronze, "csd_summary", P.parse_fuel_mix)
    assets = parse_live(bronze, "csd_assets", P.parse_asset_generation)
    seen = {r[0] for r in mix.select("fuel_type").union(assets.select("fuel_technology")).collect()}
    assert seen - mapped_fuel_codes() == set(), "new AESO fuel codes: add them to dim_fuel_type"
