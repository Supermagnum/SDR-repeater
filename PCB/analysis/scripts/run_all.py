#!/usr/bin/env python3
"""Run the full schematic-level RF analysis suite."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
PY = sys.executable


def run(name: str) -> None:
    print("=" * 60, name)
    subprocess.check_call([PY, str(SCRIPTS / name)], cwd=str(SCRIPTS))


def main() -> None:
    run("build_models.py")
    run("sim_filters.py")
    run("sim_stress.py")
    run("sim_detectors.py")
    run("check_bom.py")
    print("Done. Results in PCB/analysis/results/ and docs/img/")


if __name__ == "__main__":
    main()
