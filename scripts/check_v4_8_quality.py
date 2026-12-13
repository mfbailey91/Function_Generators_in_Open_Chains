#!/usr/bin/env python3
"""Check the V4.8 evidence audit, research report, and reproduction source."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "scripts/generate_v4_8_trade_space_closeout.py",
    "scripts/reproduce_v4_8.py",
    "src/inequality_mechanisms/analysis/v4/evidence_claim_contract.py",
    "src/inequality_mechanisms/analysis/v4/trade_space_claims.py",
    "src/inequality_mechanisms/analysis/v4/trade_space_comparisons.py",
    "src/inequality_mechanisms/analysis/v4/trade_space_report.py",
    "src/inequality_mechanisms/audits/v4_8_evidence_claim_audit.py",
    "src/inequality_mechanisms/audits/v4_8_reproducibility.py",
    "src/inequality_mechanisms/experiments/v4/trade_space_closeout.py",
    "src/inequality_mechanisms/experiments/v4/trade_space_provenance.py",
    "src/inequality_mechanisms/experiments/v4/trade_space_sources.py",
    "src/inequality_mechanisms/visualization/v4/trade_space_closeout.py",
    "src/inequality_mechanisms/visualization/v4/trade_space_inspector.py",
)


def main() -> int:
    checked = [
        *SOURCES,
        "scripts/check_v4_8_quality.py",
        *sorted(
            path.relative_to(ROOT).as_posix()
            for path in (ROOT / "tests/v4").glob("test_v4_8*.py")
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
