import importlib.util
import sys
import zipfile

import pytest
from conftest import ROOT

APP_DIR = ROOT / "azure" / "function_app"


def load_function_app():
    spec = importlib.util.spec_from_file_location("function_app", APP_DIR / "function_app.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["function_app"] = module
    spec.loader.exec_module(module)
    return module


class Timer:
    def __init__(self, past_due=False):
        self.past_due = past_due


def test_timers_registered_with_expected_schedules():
    fa = load_function_app()
    triggers = {}
    for fn in fa.app.get_functions():
        binding = fn.get_bindings()[0]
        triggers[fn.get_function_name()] = binding.schedule
    assert triggers == {"snapshot": "0 */15 * * * *", "daily": "0 0 8 * * *"}


@pytest.mark.parametrize(
    "func_name,args",
    [("snapshot", ["snapshot"]), ("daily", ["daily", "--lookback-days", "3"])],
)
def test_functions_call_extractor(monkeypatch, func_name, args):
    fa = load_function_app()
    calls = []
    monkeypatch.setattr(fa.cli, "main", lambda a: calls.append(a) or 0)
    getattr(fa, func_name)(Timer(past_due=True))
    assert calls == [args]


def test_failed_extract_marks_invocation_failed(monkeypatch):
    fa = load_function_app()
    monkeypatch.setattr(fa.cli, "main", lambda a: 1)
    with pytest.raises(RuntimeError, match="exited with code 1"):
        fa.snapshot(Timer())


def test_package_contains_app_and_extractor_only(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "build_package", ROOT / "azure" / "build_package.py"
    )
    bp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bp)
    out = tmp_path / "app.zip"
    bp.build(out)
    names = set(zipfile.ZipFile(out).namelist())
    assert {"function_app.py", "host.json", "requirements.txt"} <= names
    assert "aeso_lakehouse/extract/cli.py" in names
    assert not any(
        n.startswith(("aeso_lakehouse/transforms", "aeso_lakehouse/export")) for n in names
    )
