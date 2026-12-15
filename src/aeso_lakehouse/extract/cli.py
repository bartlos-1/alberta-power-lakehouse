"""Command line entry point used by the GitHub Actions ingestion workflows.

aeso-extract init-landing
aeso-extract snapshot                      # csd_summary + csd_assets
aeso-extract daily [--lookback-days 3]     # range datasets for recent days + asset list
aeso-extract backfill --dataset pool_price --start 2020-01-01 --end 2024-12-31
aeso-extract ... --local-dir ./landing     # write to disk instead of Databricks
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import endpoints
from .client import AesoApiError, AesoClient, date_chunks
from .landing import LandingZone, LocalWriter, VolumeWriter, Writer, land

log = logging.getLogger("aeso_extract")
ALBERTA = ZoneInfo("America/Edmonton")


def _zone() -> LandingZone:
    return LandingZone(
        catalog=os.environ.get("LANDING_CATALOG", "workspace"),
        schema=os.environ.get("LANDING_SCHEMA", "raw"),
        volume=os.environ.get("LANDING_VOLUME", "landing"),
    )


def _writer(args: argparse.Namespace) -> Writer:
    return LocalWriter(args.local_dir) if args.local_dir else VolumeWriter(_zone())


def run_snapshot(client: AesoClient, writer: Writer) -> int:
    failures = 0
    for name in endpoints.SNAPSHOT_DATASETS:
        try:
            path = land(client.fetch(endpoints.get(name)), writer)
            log.info("landed %s", path)
        except AesoApiError as e:
            failures += 1
            log.error("%s failed: %s", name, e)
    return failures


def run_daily(
    client: AesoClient, writer: Writer, lookback_days: int, today: date | None = None
) -> int:
    """Re-pull the last `lookback_days` days (Alberta time) so revised prices are picked up."""
    today = today or datetime.now(ALBERTA).date()
    start = today - timedelta(days=lookback_days)
    failures = 0
    for name in endpoints.RANGE_DATASETS:
        try:
            for extract in client.fetch_range(endpoints.get(name), start, today):
                log.info("landed %s", land(extract, writer))
        except AesoApiError as e:
            failures += 1
            log.error("%s failed: %s", name, e)
    for name in endpoints.REFERENCE_DATASETS:
        try:
            log.info("landed %s", land(client.fetch(endpoints.get(name)), writer))
        except AesoApiError as e:
            failures += 1
            log.error("%s failed: %s", name, e)
    return failures


def run_backfill(client: AesoClient, writer: Writer, dataset: str, start: date, end: date) -> int:
    ds = endpoints.get(dataset)
    if ds.mode is not endpoints.Mode.RANGE:
        raise SystemExit(f"{dataset} is a {ds.mode.value} dataset and cannot be backfilled")
    failures = 0
    for chunk_start, chunk_end in date_chunks(start, end, ds.chunk_days):
        try:
            log.info("landed %s", land(client.fetch(ds, chunk_start, chunk_end), writer))
        except AesoApiError as e:
            # Keep going: one bad month should not abort a multi-year backfill.
            failures += 1
            log.error("%s %s..%s failed: %s", dataset, chunk_start, chunk_end, e)
    return failures


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aeso-extract", description=__doc__.split("\n")[0])
    p.add_argument("--local-dir", help="write files to this directory instead of the UC Volume")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init-landing", help="create the landing schema and volume")
    sub.add_parser("snapshot", help="land current supply/demand snapshots")
    d = sub.add_parser("daily", help="land recent range datasets and the asset list")
    d.add_argument("--lookback-days", type=int, default=3)
    b = sub.add_parser("backfill", help="land a historical date range for one dataset")
    b.add_argument("--dataset", required=True, choices=endpoints.RANGE_DATASETS)
    b.add_argument("--start", required=True, type=date.fromisoformat)
    b.add_argument("--end", required=True, type=date.fromisoformat)
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = build_parser().parse_args(argv)

    if args.command == "init-landing":
        writer = VolumeWriter(_zone())
        writer.ensure_landing()
        log.info("landing ready at %s", writer.zone.root)
        return 0

    client = AesoClient()
    writer = _writer(args)
    if args.command == "snapshot":
        failures = run_snapshot(client, writer)
    elif args.command == "daily":
        failures = run_daily(client, writer, args.lookback_days)
    else:
        failures = run_backfill(client, writer, args.dataset, args.start, args.end)

    if failures:
        log.error("%d request(s) failed", failures)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
