#!/usr/bin/env python3
"""Run the V4.5 continuous-flow lint, format and strict typing gates."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "src/inequality_mechanisms/analysis/v4/potential_flow.py",
    "src/inequality_mechanisms/audits/v4_5_potential_flow_artifact.py",
    "src/inequality_mechanisms/experiments/v4/potential_flow.py",
    "src/inequality_mechanisms/experiments/v4/potential_flow_artifact.py",
    "src/inequality_mechanisms/experiments/v4/potential_flow_contract.py",
    "src/inequality_mechanisms/flows",
    "src/inequality_mechanisms/visualization/v4/potential_flow.py",
    "scripts/generate_v4_5_potential_flow.py",
)


def main() -> int:
    paths = [
        *SOURCES,
        "tests/flows",
        "scripts/check_v4_5_quality.py",
        *sorted(
            path.relative_to(ROOT).as_posix()
            for path in (ROOT / "tests/v4").glob("test_v4_5_potential_flow*.py")
        ),
    ]
    for args in (
        ["ruff", "check", *paths],
        ["ruff", "format", "--check", *paths],
        ["mypy", "--strict", "--follow-imports=silent", *SOURCES],
    ):
        result = subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=False)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
