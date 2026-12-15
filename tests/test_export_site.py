import json

from aeso_lakehouse.export import site_data as S


def test_convert_restores_json_types():
    assert S.convert("42", "BIGINT") == 42
    assert S.convert("27.97", "DOUBLE") == 27.97
    assert S.convert("30.00", "DOUBLE") == 30.0 and isinstance(S.convert("30.00", "DOUBLE"), float)
    assert S.convert("12.50", "DECIMAL(10,2)") == 12.5
    assert S.convert("true", "BOOLEAN") is True
    assert S.convert("2026-12-15T14:00:00.000", "TIMESTAMP_NTZ") == "2026-12-15T14:00:00.000"
    assert S.convert(None, "DOUBLE") is None


def test_rows_to_records():
    cols = [("year", "INT"), ("avg_price", "DOUBLE")]
    assert S.rows_to_records(cols, [["2024", "62.78"], ["2025", None]]) == [
        {"year": 2024, "avg_price": 62.78},
        {"year": 2025, "avg_price": None},
    ]


class FakeWarehouse:
    def __init__(self):
        self.sql = []

    def query(self, sql):
        self.sql.append(sql)
        return [{"x": 1}]


def test_export_writes_every_dataset_and_meta(tmp_path):
    wh = FakeWarehouse()
    counts = S.export(wh, tmp_path, "workspace.gold")
    assert set(counts) == set(S.QUERIES)
    assert all("workspace.gold." in q and "{g}" not in q for q in wh.sql)
    for name in S.QUERIES:
        assert json.loads((tmp_path / f"{name}.json").read_text()) == [{"x": 1}]
    meta = json.loads((tmp_path / "meta.json").read_text())
    assert meta["source"] == "workspace.gold" and meta["row_counts"]["spikes"] == 1


def test_site_requests_only_exported_datasets():
    """app.js fetches data/<name>.json for each name; all must be produced by the export."""
    from conftest import ROOT

    app = (ROOT / "site" / "app.js").read_text()
    block = app[app.index("const DATASETS = [") : app.index("];", app.index("const DATASETS = ["))]
    names = {n.strip().strip('"') for n in block.split("[", 1)[1].split(",") if n.strip()}
    assert names - {"meta"} == set(S.QUERIES)
