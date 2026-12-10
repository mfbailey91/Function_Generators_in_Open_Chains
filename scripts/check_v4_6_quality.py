#!/usr/bin/env python3
"""Check the source and fixtures for the V4.6 integrated application study."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "scripts/author_v4_6_integrated_tasks.py",
    "scripts/freeze_v4_6_integrated_evaluation.py",
    "scripts/generate_v4_6_integrated_application.py",
    "src/inequality_mechanisms/analysis/v4/integrated_application.py",
    "src/inequality_mechanisms/audits/v4_6_integrated_application_artifact.py",
    "src/inequality_mechanisms/experiments/v4/integrated_application.py",
    "src/inequality_mechanisms/experiments/v4/integrated_application_artifact.py",
    "src/inequality_mechanisms/experiments/v4/integrated_calibration.py",
    "src/inequality_mechanisms/experiments/v4/integrated_evaluation_config.py",
    "src/inequality_mechanisms/experiments/v4/integrated_motion.py",
    "src/inequality_mechanisms/experiments/v4/integrated_ompl.py",
    "src/inequality_mechanisms/experiments/v4/integrated_planning.py",
    "src/inequality_mechanisms/experiments/v4/integrated_task_bank.py",
    "src/inequality_mechanisms/experiments/v4/integrated_transport.py",
    "src/inequality_mechanisms/experiments/v4/population_cell_records.py",
    "src/inequality_mechanisms/experiments/v4/population_trajectory_codec.py",
    "src/inequality_mechanisms/visualization/v4/integrated_application.py",
)


def main() -> int:
    checked = [
        *SOURCES,
        "scripts/check_v4_6_quality.py",
        *sorted(
            path.relative_to(ROOT).as_posix()
            for path in (ROOT / "tests/v4").glob("test_v4_6*.py")
        ),
    ]
    for args in (
        ["ruff", "check", *checked],
        ["ruff", "format", "--check", *checked],
        ["mypy", "--strict", "--follow-imports=silent", *SOURCES],
    ):
        result = subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=False)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
