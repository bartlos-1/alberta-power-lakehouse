"""Export gold-layer aggregates to small JSON files for the public GitHub Pages dashboard.

Runs in GitHub Actions once a day: one warehouse session, a handful of queries, a few
hundred KB of JSON. Visitors to the site never touch Databricks, so the page is fast,
needs no credentials and costs no compute.

    aeso-export-site --out site/data [--catalog workspace --schema gold]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

log = logging.getLogger("aeso_export_site")

WAREHOUSE_NAME = "Serverless Starter Warehouse"

# name -> SQL. `{g}` is the fully qualified gold schema. Keep results small: the
# browser downloads all of them on page load.
QUERIES: dict[str, str] = {
    "monthly_price": """
        SELECT date_trunc('MONTH', d.date_mpt)                  AS month,
               ROUND(AVG(f.pool_price), 2)                      AS avg_price,
               ROUND(AVG(CASE WHEN d.is_on_peak THEN f.pool_price END), 2)     AS on_peak_avg,
               ROUND(AVG(CASE WHEN NOT d.is_on_peak THEN f.pool_price END), 2) AS off_peak_avg,
               MAX(f.pool_price)                                AS max_price,
               COUNT(*)                                         AS hours
        FROM {g}.fact_pool_price_hourly f
        JOIN {g}.dim_datetime d ON d.datetime_key = f.datetime_key
        WHERE f.is_settled
        GROUP BY 1 ORDER BY 1""",
    "daily_price": """
        SELECT date_mpt, avg_price, on_peak_avg_price, off_peak_avg_price, max_price, min_price,
               settled_hours
        FROM {g}.v_daily_price_summary
        WHERE date_mpt >= date_sub(current_date(), 90)
        ORDER BY date_mpt""",
    "hourly_profile": """
        SELECT season, hour_ending, day_type, avg_price, median_price, hours
        FROM {g}.v_hourly_price_profile
        ORDER BY season, day_type, hour_ending""",
    "duration_curve": """
        SELECT year, pct_of_hours, price_exceeded
        FROM {g}.v_price_duration_curve
        ORDER BY year, pct_of_hours""",
    "spikes": """
        SELECT episode_start_mpt, episode_end_mpt, duration_hours, peak_price, avg_price,
               p99_threshold
        FROM {g}.v_price_spikes
        ORDER BY duration_hours DESC, avg_price DESC
        LIMIT 15""",
    "spikes_by_year": """
        SELECT year(episode_start_mpt) AS year, COUNT(*) AS episodes,
               SUM(duration_hours) AS spike_hours
        FROM {g}.v_price_spikes GROUP BY 1 ORDER BY 1""",
    "current_mix": """
        WITH latest AS (SELECT MAX(interval_start_utc) AS ts FROM {g}.fact_fuel_mix_hourly)
        SELECT m.interval_start_mpt, ft.fuel_name, ft.fuel_group, ft.is_renewable,
               ROUND(m.avg_net_generation_mw, 0) AS net_generation_mw,
               ROUND(m.avg_capability_mw, 0)     AS capability_mw,
               ROUND(m.generation_share, 4)      AS generation_share
        FROM {g}.fact_fuel_mix_hourly m
        JOIN latest l ON m.interval_start_utc = l.ts
        JOIN {g}.dim_fuel_type ft ON ft.fuel_type = m.fuel_type
        ORDER BY net_generation_mw DESC""",
    "fuel_mix_by_price_band": """
        SELECT price_band, fuel_name, fuel_group, avg_generation_share, avg_net_generation_mw,
               hours
        FROM {g}.v_fuel_mix_by_price_band
        ORDER BY price_band, avg_generation_share DESC""",
    "renewables_trend": """
        SELECT date_mpt, wind_share, solar_share, renewable_share, renewable_share_7d,
               renewable_share_30d
        FROM {g}.v_renewables_trend ORDER BY date_mpt""",
    "data_quality": """
        SELECT run_date_mpt, table_name, expectation, passed_records, failed_records
        FROM {g}.dq_daily_summary
        WHERE run_date_mpt = (SELECT MAX(run_date_mpt) FROM {g}.dq_daily_summary)
        ORDER BY failed_records DESC, table_name, expectation""",
    "coverage": """
        SELECT 'pool_price' AS dataset, MIN(interval_start_mpt) AS first_mpt,
               MAX(interval_start_mpt) AS last_mpt, COUNT(*) AS rows FROM {g}.fact_pool_price_hourly
        UNION ALL
        SELECT 'fuel_mix', MIN(interval_start_mpt), MAX(interval_start_mpt), COUNT(*)
        FROM {g}.fact_fuel_mix_hourly
        UNION ALL
        SELECT 'load', MIN(interval_start_mpt), MAX(interval_start_mpt), COUNT(*)
        FROM {g}.fact_load_hourly""",
}

NUMERIC_TYPES = {"INT", "LONG", "BIGINT", "SHORT", "BYTE", "DOUBLE", "FLOAT", "DECIMAL"}


def convert(value: str | None, type_name: str):
    """Statement API returns strings; restore JSON types the browser can use directly."""
    if value is None:
        return None
    t = type_name.upper().split("(")[0]  # DECIMAL(10,2) -> DECIMAL
    if t in NUMERIC_TYPES:
        num = Decimal(value)
        return int(num) if num == num.to_integral_value() and t != "DOUBLE" else float(num)
    if t == "BOOLEAN":
        return value.lower() == "true"
    return value


def rows_to_records(columns: list[tuple[str, str]], rows: list[list[str | None]]) -> list[dict]:
    return [
        {name: convert(v, typ) for (name, typ), v in zip(columns, row, strict=True)} for row in rows
    ]


class Warehouse:
    def __init__(self, workspace_client=None, warehouse_id: str | None = None) -> None:
        if workspace_client is None:
            from databricks.sdk import WorkspaceClient

            workspace_client = WorkspaceClient()
        self.w = workspace_client
        self.warehouse_id = warehouse_id or self._find_warehouse()

    def _find_warehouse(self) -> str:
        for wh in self.w.warehouses.list():
            if wh.name == WAREHOUSE_NAME:
                return wh.id
        raise RuntimeError(f"No SQL warehouse named {WAREHOUSE_NAME!r}; set WAREHOUSE_ID")

    def query(self, sql: str) -> list[dict]:
        from databricks.sdk.service.sql import Disposition, Format, StatementState

        resp = self.w.statement_execution.execute_statement(
            statement=sql,
            warehouse_id=self.warehouse_id,
            wait_timeout="50s",
            disposition=Disposition.INLINE,
            format=Format.JSON_ARRAY,
        )
        # A cold serverless warehouse can take longer than the synchronous wait.
        while resp.status.state in (StatementState.PENDING, StatementState.RUNNING):
            resp = self.w.statement_execution.get_statement(resp.statement_id)
        if resp.status.state != StatementState.SUCCEEDED:
            err = resp.status.error.message if resp.status.error else resp.status.state
            raise RuntimeError(f"Query failed: {err}\n{sql}")
        # Newer types (e.g. TIMESTAMP_NTZ) may have no type_name enum; type_text always exists.
        columns = [
            (c.name, c.type_name.value if c.type_name else (c.type_text or "STRING"))
            for c in resp.manifest.schema.columns
        ]
        rows = list(resp.result.data_array or []) if resp.result else []
        # Results over one chunk (~16 MB) are not expected here; fail loudly if they appear.
        if resp.manifest.total_chunk_count and resp.manifest.total_chunk_count > 1:
            raise RuntimeError("Result larger than one chunk; tighten the query")
        return rows_to_records(columns, rows)


def export(wh: Warehouse, out_dir: Path, gold: str) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for name, sql in QUERIES.items():
        records = wh.query(sql.format(g=gold))
        (out_dir / f"{name}.json").write_text(json.dumps(records, separators=(",", ":")))
        counts[name] = len(records)
        log.info("%-24s %6d rows", name, len(records))
    meta = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": gold,
        "row_counts": counts,
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1))
    return counts


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="aeso-export-site", description=__doc__.split("\n")[0])
    p.add_argument("--out", default="site/data")
    p.add_argument("--catalog", default=os.environ.get("EXPORT_CATALOG", "workspace"))
    p.add_argument("--schema", default=os.environ.get("EXPORT_SCHEMA", "gold"))
    args = p.parse_args(argv)
    wh = Warehouse(warehouse_id=os.environ.get("WAREHOUSE_ID"))
    export(wh, Path(args.out), f"{args.catalog}.{args.schema}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
