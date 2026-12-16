"""Build the zip deployed to Azure Functions.

Layout inside the zip (what the Python worker expects at the app root):
    function_app.py, host.json, requirements.txt   from azure/function_app/
    aeso_lakehouse/__init__.py, aeso_lakehouse/extract/   from src/

Only the extractor is shipped: the pipeline and export code never run in Azure.

    python azure/build_package.py [--out build/function_app.zip]
"""

from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "azure" / "function_app"
PKG = ROOT / "src" / "aeso_lakehouse"
APP_FILES = ["function_app.py", "host.json", "requirements.txt"]
PKG_PARTS = ["__init__.py", "extract"]


def build(out: Path) -> list[str]:
    out.parent.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in APP_FILES:
            zf.write(APP_DIR / name, name)
            names.append(name)
        for part in PKG_PARTS:
            src = PKG / part
            files = [src] if src.is_file() else sorted(src.rglob("*.py"))
            for f in files:
                arc = f"aeso_lakehouse/{f.relative_to(PKG).as_posix()}"
                zf.write(f, arc)
                names.append(arc)
    return names


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", default=str(ROOT / "build" / "function_app.zip"))
    args = p.parse_args()
    names = build(Path(args.out))
    print(f"wrote {args.out} ({len(names)} files)")


if __name__ == "__main__":
    main()
