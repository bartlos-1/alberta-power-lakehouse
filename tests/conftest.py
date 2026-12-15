import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

# PySpark converts collected TIMESTAMPs to the Python process's local time zone;
# pin it to UTC so assertions do not depend on the machine running the tests.
os.environ["TZ"] = "UTC"
time.tzset()

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def envelope(
    dataset: str,
    payload: dict,
    extracted_at: str = "2024-11-03T10:00:00.000000Z",
    params: dict | None = None,
) -> str:
    return json.dumps(
        {
            "dataset": dataset,
            "params": params or {},
            "extracted_at": extracted_at,
            "payload": payload,
        }
    )


def render_sql(path: Path) -> str:
    """Turn a pipeline/analysis SQL file into a plain SELECT runnable on local Spark:
    drop comments and the CREATE ... AS header, map catalog.schema.table -> layer_table."""
    sql = "\n".join(line.split("--", 1)[0] for line in path.read_text().splitlines())
    sql = re.sub(
        r"^\s*CREATE OR (?:REFRESH MATERIALIZED|REPLACE) VIEW\s+\S+\s+COMMENT\s+'[^']*'\s+"
        r"(?:TBLPROPERTIES\s*\([^)]*\)\s+)?AS\s+",
        "",
        sql,
        flags=re.S | re.I,
    )
    sql = sql.replace("${aeso_catalog}.${aeso_silver_schema}.", "silver_")
    sql = sql.replace("${aeso_catalog}.${aeso_gold_schema}.", "gold_")
    assert "${" not in sql, f"unrendered placeholder in {path.name}"
    return sql.strip().rstrip(";")


@pytest.fixture(scope="session")
def spark():
    from pyspark.sql import SparkSession

    session = (
        SparkSession.builder.master("local[1]")
        .appName("aeso-tests")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    session.sparkContext.setLogLevel("ERROR")
    yield session
    session.stop()


@pytest.fixture
def bronze(spark):
    """Factory: build a bronze-shaped DataFrame (one raw file per row) from envelopes."""

    def make(*envelopes: str):
        rows = [
            (e, f"/Volumes/test/landing/file_{i}.json", datetime.now(timezone.utc))
            for i, e in enumerate(envelopes)
        ]
        return spark.createDataFrame(
            rows, "value string, _source_file string, _ingested_at timestamp"
        )

    return make
