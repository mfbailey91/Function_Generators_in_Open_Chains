"""Check the isolated admission against the real registry and path guard."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from p05a4_rehearsal_fixture import REPO
from p05a_software_qualification_fixture import create_p05a_software_qualification

from inequality_mechanisms.audits.planar_p05a import (
    P05A_SOFTWARE_QUALIFICATION_ID,
    P05A_SOFTWARE_QUALIFICATION_SHARDS,
    inspect_p05a_run,
    load_p05a_diagnostic_admission,
    preflight_p05a_fresh,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_MISSION_REL,
    ProductionPathError,
)


def test_software_admission_checks_real_locks_and_preserves_reserved_runs(
    tmp_path: Path,
) -> None:
    run_id = P05A_SOFTWARE_QUALIFICATION_ID
    ordinary_runs = (
        "p05a_probe_spatial_v1",
        "p05a_probe_timing_v1",
        "p05a_review_v1",
        "p05a_calibration_v1",
        "p05a_deterministic_v1",
    )
    with pytest.raises(ProductionPathError, match="unregistered"):
        inspect_p05a_run(REPO, run_id)
    repo = create_p05a_software_qualification(REPO, tmp_path / "software-review")
    run, config = load_p05a_diagnostic_admission(repo, run_id, read_only=True)
    assert dict(run.expected_shards) == P05A_SOFTWARE_QUALIFICATION_SHARDS
    assert config["sealed_verification"] == {
        "cpu_seconds": 60,
        "wall_seconds": 90,
        "max_attempts": 1,
    }
    plan = preflight_p05a_fresh(repo, run_id)
    assert plan.verified_locks
    assert plan.registered_root == run.registered_root
    assert plan.destination == repo / run.registered_root
    assert not plan.destination.exists()
    with pytest.raises(ProductionPathError):
        preflight_p05a_fresh(repo, run_id, destination=plan.destination.parent)

    for ordinary in ordinary_runs:
        assert inspect_p05a_run(repo, ordinary).status == "reserved"
        with pytest.raises(RunAdmissionError, match="reserved"):
            preflight_p05a_fresh(repo, ordinary)

    mission = repo / P05A_MISSION_REL
    original = mission.read_bytes()
    altered = json.loads(original)
    admissions = altered["run_admissions"]
    admissions["p05a_probe_timing_v1"] = admissions[run_id]
    mission.write_text(json.dumps(altered), encoding="utf-8")
    try:
        with pytest.raises(RunAdmissionError, match="all five runs reserved"):
            inspect_p05a_run(repo, run_id)
    finally:
        mission.write_bytes(original)
