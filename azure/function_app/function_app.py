"""Azure Functions entry point: runs the AESO extractor on reliable timer triggers.

The extraction logic is the same `aeso_lakehouse.extract` package GitHub Actions used;
only the scheduler changes. GitHub's cron is best-effort (runs are delayed or dropped),
while Functions timer triggers fire on schedule, which the 15-minute snapshot needs.

Schedules are NCRONTAB (6 fields, with seconds) in UTC.
"""

import logging

import azure.functions as func

from aeso_lakehouse.extract import cli

app = func.FunctionApp()
log = logging.getLogger("aeso_function")


def run_extract(args: list[str]) -> None:
    """Run one extractor command; raise so the invocation is recorded as failed."""
    code = cli.main(args)
    if code != 0:
        raise RuntimeError(f"aeso-extract {' '.join(args)} exited with code {code}")


@app.timer_trigger(schedule="0 */15 * * * *", arg_name="timer", use_monitor=True)
def snapshot(timer: func.TimerRequest) -> None:
    """Supply/demand and per-asset generation: only published as current values."""
    if timer.past_due:
        log.warning("snapshot timer is past due")
    run_extract(["snapshot"])


@app.timer_trigger(schedule="0 0 8 * * *", arg_name="timer", use_monitor=True)
def daily(timer: func.TimerRequest) -> None:
    """Re-pull the last 3 days of prices and load (AESO revises them) plus the asset list."""
    if timer.past_due:
        log.warning("daily timer is past due")
    run_extract(["daily", "--lookback-days", "3"])
