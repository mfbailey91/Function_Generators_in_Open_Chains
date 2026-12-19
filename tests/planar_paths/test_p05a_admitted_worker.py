"""Test admitted worker cases in isolated supervisor interpreters."""

from pathlib import Path

import pytest
from p05a4_supervisor_case import run_supervisor_case
from p05a_software_qualification_fixture import reserved_test_repo

from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import P05A_RESULT_PARENT
from inequality_mechanisms.experiments.planar_paths.p05a_execution import (
    execute_diagnostic_phase,
)
from inequality_mechanisms.experiments.planar_paths.p05a_meter import DurableSupervisor

REPO = Path(__file__).resolve().parents[2]
RESERVED = (
    "p05a_probe_timing_v1",
    "p05a_probe_timing_v2",
    "p05a_probe_timing_v3",
    "p05a_probe_spatial_v1",
    "p05a_calibration_v1",
    "p05a_deterministic_v1",
    "p05a_review_v1",
)


def test_admitted_worker_replays_and_reads_seal(request, tmp_path):
    run_supervisor_case(request, tmp_path, "p05a_admitted_worker_cases.py")


def test_admitted_worker_resumes_interrupted_publication(request, tmp_path):
    run_supervisor_case(request, tmp_path, "p05a_admitted_worker_cases.py")


def test_paid_replay_recovery_and_cli_receipt(request, tmp_path):
    run_supervisor_case(request, tmp_path, "p05a_admitted_worker_cases.py")


@pytest.mark.parametrize("run_id", RESERVED)
def test_reserved_science_cannot_spend_a_generation(run_id, tmp_path):
    repo = reserved_test_repo(REPO, tmp_path, run_id)
    authority = DurableSupervisor.provision(tmp_path / "custody.json", b"x" * 32)
    original = authority.path.read_bytes()
    with pytest.raises(RunAdmissionError):
        execute_diagnostic_phase(repo, run_id, authority, "generation")
    assert authority.path.read_bytes() == original
    assert not (repo / P05A_RESULT_PARENT / run_id).exists()
