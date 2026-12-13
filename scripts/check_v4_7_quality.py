#!/usr/bin/env python3
"""Check the V4.7 geometry, numerical, inference, and campaign source."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "scripts/author_v4_7_population_geometry.py",
    "scripts/generate_v4_7_paired_population.py",
    "scripts/generate_v4_7_budget_profile.py",
    "scripts/generate_v4_7_phase_b_diagnostic.py",
    "scripts/generate_v4_7_phase_c_mixed_diagnostic.py",
    "scripts/generate_v4_7_phase_c_mixed_resume.py",
    "src/inequality_mechanisms/analysis/v4/paired_population.py",
    "src/inequality_mechanisms/analysis/v4/population_descriptor_confirmation.py",
    "src/inequality_mechanisms/analysis/v4/population_outcomes.py",
    "src/inequality_mechanisms/audits/v4_7_population_campaign.py",
    "src/inequality_mechanisms/experiments/v4/paired_population_bank.py",
    "src/inequality_mechanisms/experiments/v4/paired_population_calibration.py",
    "src/inequality_mechanisms/experiments/v4/paired_population_matrix.py",
    "src/inequality_mechanisms/experiments/v4/population_bank_artifact.py",
    "src/inequality_mechanisms/experiments/v4/population_budget_profile.py",
    "src/inequality_mechanisms/experiments/v4/population_budget_profile_roster.py",
    "src/inequality_mechanisms/experiments/v4/population_budget_profile_worker.py",
    "src/inequality_mechanisms/experiments/v4/population_campaign.py",
    "src/inequality_mechanisms/experiments/v4/population_campaign_calibration.py",
    "src/inequality_mechanisms/experiments/v4/population_campaign_design.py",
    "src/inequality_mechanisms/experiments/v4/population_campaign_runtime.py",
    "src/inequality_mechanisms/experiments/v4/population_cell_records.py",
    "src/inequality_mechanisms/experiments/v4/population_evaluation.py",
    "src/inequality_mechanisms/experiments/v4/population_execution_identity.py",
    "src/inequality_mechanisms/experiments/v4/population_measurement.py",
    "src/inequality_mechanisms/experiments/v4/population_phase_artifact.py",
    "src/inequality_mechanisms/experiments/v4/population_phase_b.py",
    "src/inequality_mechanisms/experiments/v4/population_phase_b_limits.py",
    "src/inequality_mechanisms/experiments/v4/population_phase_b_worker.py",
    "src/inequality_mechanisms/experiments/v4/population_phase_c.py",
    "src/inequality_mechanisms/experiments/v4/population_phase_c_resume.py",
    "src/inequality_mechanisms/experiments/v4/population_phase_c_resume_worker.py",
    "src/inequality_mechanisms/experiments/v4/population_phase_c_worker.py",
    "src/inequality_mechanisms/experiments/v4/population_resource_projection.py",
    "src/inequality_mechanisms/experiments/v4/population_trajectory_codec.py",
    "src/inequality_mechanisms/visualization/v4/paired_population.py",
)


def main() -> int:
    checked = [
        *SOURCES,
        "docs/software/planning/codex/V4_8_PHASE_B/verify_diagnostic.py",
        "docs/software/planning/codex/V4_8_PHASE_B/verification/phase_c_mixed_readback.py",
        "docs/software/planning/codex/V4_8_PHASE_B/verification/phase_c_mixed_resume_readback.py",
        "docs/software/planning/codex/V4_8_PHASE_B/verification/phase_c_mixed_retry_readback.py",
        "docs/software/planning/codex/V4_8_CONTINUATION/verification/profile_budget_readback.py",
        "docs/software/planning/codex/V4_8_CONTINUATION/audit_campaign_ledger.py",
        "docs/software/planning/codex/V4_8_CONTINUATION/reconstruct_workload.py",
        "docs/software/planning/codex/V4_8_CONTINUATION/read_observed_costs.py",
        "scripts/check_v4_7_quality.py",
        *sorted(
            path.relative_to(ROOT).as_posix()
            for path in (ROOT / "tests/v4").glob("test_v4_7*.py")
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
