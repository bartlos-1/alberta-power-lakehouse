import json
from datetime import date, datetime, timezone

from aeso_lakehouse.extract import cli
from aeso_lakehouse.extract.client import AesoApiError, Extract
from aeso_lakehouse.extract.landing import LandingZone, LocalWriter, land, relative_path, serialize

TS = datetime(2024, 11, 3, 15, 5, 12, tzinfo=timezone.utc)


def test_landing_zone_root():
    assert LandingZone("workspace", "raw", "landing").root == "/Volumes/workspace/raw/landing"


def test_relative_path_range_and_snapshot():
    rng = Extract(
        "pool_price", {"startDate": "2024-11-01", "endDate": "2024-11-03"}, TS, {"return": 1}
    )
    snap = Extract("csd_summary", {}, TS, {"return": 1})
    assert relative_path(rng).startswith("pool_price/ingest_date=2024-11-03/2024-11-01_2024-11-03_")
    assert relative_path(snap).startswith("csd_summary/ingest_date=2024-11-03/20241103T1505_")


def test_same_payload_same_file_revised_payload_new_file():
    a = Extract(
        "pool_price", {"startDate": "2024-11-01", "endDate": "2024-11-03"}, TS, {"return": {"x": 1}}
    )
    a_again = Extract("pool_price", a.params, TS, {"return": {"x": 1}})
    revised = Extract("pool_price", a.params, TS, {"return": {"x": 2}})
    assert relative_path(a) == relative_path(a_again)
    assert relative_path(a) != relative_path(revised)


def test_serialized_envelope_roundtrip():
    ex = Extract(
        "smp", {"startDate": "2024-01-01", "endDate": "2024-01-02"}, TS, {"return": {"a": [1]}}
    )
    env = json.loads(serialize(ex))
    assert env == {
        "dataset": "smp",
        "params": {"startDate": "2024-01-01", "endDate": "2024-01-02"},
        "extracted_at": "2024-11-03T15:05:12.000000Z",
        "payload": {"return": {"a": [1]}},
    }


def test_local_writer(tmp_path):
    ex = Extract("asset_list", {}, TS, {"return": []})
    path = land(ex, LocalWriter(str(tmp_path)))
    assert json.loads((tmp_path / path).read_text())["dataset"] == "asset_list"


class FakeClient:
    """Records calls; fails for datasets listed in `fail`."""

    def __init__(self, fail=()):
        self.calls = []
        self.fail = set(fail)

    def fetch(self, ds, start=None, end=None):
        self.calls.append((ds.name, start, end))
        if ds.name in self.fail:
            raise AesoApiError("boom")
        params = {"startDate": start.isoformat(), "endDate": end.isoformat()} if start else {}
        return Extract(ds.name, params, TS, {"return": {}})

    def fetch_range(self, ds, start, end):
        yield self.fetch(ds, start, end)


def test_daily_pulls_lookback_window_and_reference(tmp_path):
    client = FakeClient()
    failures = cli.run_daily(
        client, LocalWriter(str(tmp_path)), lookback_days=3, today=date(2024, 11, 5)
    )
    assert failures == 0
    names = [c[0] for c in client.calls]
    assert names == ["pool_price", "smp", "load", "asset_list"]
    assert client.calls[0][1:] == (date(2024, 11, 2), date(2024, 11, 5))


def test_snapshot_continues_after_one_failure(tmp_path):
    client = FakeClient(fail={"csd_summary"})
    failures = cli.run_snapshot(client, LocalWriter(str(tmp_path)))
    assert failures == 1
    assert [c[0] for c in client.calls] == ["csd_summary", "csd_assets"]
    assert list(tmp_path.glob("csd_assets/*/*.json"))


def test_backfill_chunks_and_continues(tmp_path):
    client = FakeClient()
    failures = cli.run_backfill(
        client, LocalWriter(str(tmp_path)), "smp", date(2024, 1, 1), date(2024, 1, 20)
    )
    assert failures == 0
    assert len(client.calls) == 3  # 7-day chunks


def test_cli_rejects_backfill_of_snapshot_dataset():
    import pytest

    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(
            ["backfill", "--dataset", "csd_summary", "--start", "2024-01-01", "--end", "2024-01-02"]
        )
