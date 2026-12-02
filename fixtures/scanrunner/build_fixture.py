"""Rebuild fixtures/scanrunner/1.7.3/scanrunner-results.zip deterministically.

Usage: python3 fixtures/scanrunner/build_fixture.py
"""

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "1.7.3"


def build() -> bytes:
    target = ROOT / "scanrunner-results.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted((ROOT / "results").iterdir()):
            info = zipfile.ZipInfo(
                f"results/{path.name}", date_time=(2026, 1, 15, 10, 5, 0)
            )
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    return target.read_bytes()


if __name__ == "__main__":
    build()
