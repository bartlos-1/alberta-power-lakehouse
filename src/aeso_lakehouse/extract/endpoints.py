"""Registry of AESO datasets this project ingests.

Adding a source means adding one entry here plus a parser in
`aeso_lakehouse.transforms.parsing`; the CLI, landing layout and bronze
tables pick it up from this registry.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Mode(str, Enum):
    RANGE = "range"  # accepts startDate/endDate, can be backfilled
    SNAPSHOT = "snapshot"  # "current state" only, history is built by polling
    REFERENCE = "reference"  # full reference list, pulled daily


@dataclass(frozen=True)
class Dataset:
    name: str
    path: str
    mode: Mode
    description: str
    # Max days per request when pulling a date range (keeps responses small
    # and lets a failed chunk be retried on its own).
    chunk_days: int = 31


DATASETS: dict[str, Dataset] = {
    d.name: d
    for d in [
        Dataset(
            name="pool_price",
            path="poolprice-api/v1.1/price/poolPrice",
            mode=Mode.RANGE,
            description="Hourly pool price, forecast pool price and rolling 30-day average",
        ),
        Dataset(
            name="smp",
            path="systemmarginalprice-api/v1.1/price/systemMarginalPrice",
            mode=Mode.RANGE,
            description="System marginal price, one row per price change within the hour",
            chunk_days=7,
        ),
        Dataset(
            name="load",
            path="actualforecast-api/v1/load/albertaInternalLoad",
            mode=Mode.RANGE,
            description="Hourly Alberta internal load, actual and AESO forecast",
        ),
        Dataset(
            name="csd_summary",
            path="currentsupplydemand-api/v2/csd/summary/current",
            mode=Mode.SNAPSHOT,
            description="Current supply/demand: generation by fuel type and interchange flows",
        ),
        Dataset(
            name="csd_assets",
            path="currentsupplydemand-api/v1/csd/generation/assets/current",
            mode=Mode.SNAPSHOT,
            description="Current net generation and capability for every generating asset",
        ),
        Dataset(
            name="asset_list",
            path="assetlist-api/v1/assetlist",
            mode=Mode.REFERENCE,
            description="Registered assets with type, status and pool participant",
        ),
    ]
}

RANGE_DATASETS = [d.name for d in DATASETS.values() if d.mode is Mode.RANGE]
SNAPSHOT_DATASETS = [d.name for d in DATASETS.values() if d.mode is Mode.SNAPSHOT]
REFERENCE_DATASETS = [d.name for d in DATASETS.values() if d.mode is Mode.REFERENCE]


def get(name: str) -> Dataset:
    try:
        return DATASETS[name]
    except KeyError:
        raise ValueError(f"Unknown dataset {name!r}; choose from {sorted(DATASETS)}") from None
