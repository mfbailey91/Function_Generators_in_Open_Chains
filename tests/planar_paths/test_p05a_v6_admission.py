"""P05A v6 has a separate identity, approval and sampling policy."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from inequality_mechanisms.audits import p05a_monitored_admission as admission
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    V5_ID,
    V6_ID,
)

REPO = Path(__file__).resolve().parents[2]
RECEIPT = {
    "path": admission.V6_PREDECESSOR.as_posix(),
    "sha256": admission.V6_PREDECESSOR_SHA256,
}
POLICY = {
    "independent_monitor_poll_target_ms": 200,
    "independent_monitor_warning_gap_ms": 2_000,
    "independent_monitor_max_gap_ms": 5_000,
    "independent_monitor_cumulative_gap_ms": 10_000,
    "gap_clock": "max_monotonic_and_civil_interval",
    "gap_charge": "entire_interval_once_per_warning_per_phase",
    "phase_wall_termination_reserve_seconds": 12,
}


def test_only_v6_changes_the_gap_policy_and_requires_new_owner_approval():
    prior = admission.budget(REPO, V5_ID)
    spec = admission.budget(REPO, V6_ID)
    assert prior["lifecycle"]["independent_monitor_max_gap_ms"] == 2_000
    assert spec == {
        **prior,
        "run": prior["run"] | {"run_id": V6_ID},
        "destination": (admission.P05A_RESULT_PARENT / V6_ID).as_posix(),
        "clock_record_on_adoption": prior["clock_record_on_adoption"]
        | {"run_id": V6_ID},
        "lifecycle": prior["lifecycle"] | POLICY,
    }
    previous = json.loads((REPO / admission.authorization_path(V5_ID)).read_bytes())
    current = admission.authorization("e" * 40, V6_ID, predecessor=RECEIPT)
    assert current["instruction_date"] == "2026-12-21"
    assert current["owner_instruction"].startswith("Execute the attached P05A v6 plan")
    assert (
        "64 CPU-hours, 80 elapsed hours and zero retries"
        in current["owner_instruction"]
    )
    assert current["approved_budget"] == previous["approved_budget"] | POLICY
    assert current["predecessor"] == RECEIPT
    assert current["static_v3_qualified"] is False
    assert spec["lifecycle"]["numerical_retries"] == 0
    assert spec["lifecycle"]["phase_budgets"]["verify"]["worker_cpu_seconds"] == 82_800


@pytest.mark.parametrize(
    "receipt",
    [
        None,
        RECEIPT | {"path": admission.V5_PREDECESSOR.as_posix()},
        RECEIPT | {"sha256": admission.V5_PREDECESSOR_SHA256},
    ],
)
def test_v6_requires_the_v5_replay_censor_receipt(receipt):
    with pytest.raises(RunAdmissionError, match="predecessor"):
        admission.authorization("f" * 40, V6_ID, predecessor=receipt)


def _candidate():
    spec = admission.budget(REPO, V6_ID)
    config = admission.config_body(spec, "f" * 40, predecessor=RECEIPT)
    config["memory_preflight"] = admission.pointer(admission.memory_path(V6_ID), {})
    for phase in admission.PHASES:
        config["timing_work"][phase]["execution_sha256"] = "a" * 64
    return spec, config


@pytest.mark.parametrize(
    "field",
    [
        *(("lifecycle", key) for key in POLICY),
        ("limits", "worker_cpu_seconds"),
        ("lifecycle", "phase_budgets", "generation", "aggregate_cpu_seconds"),
        ("lifecycle", "phase_budgets", "independent_replay", "wall_seconds"),
        ("lifecycle", "phase_budgets", "verify", "worker_cpu_seconds"),
        ("lifecycle", "numerical_retries"),
        ("sealed_verification", "cpu_seconds"),
        ("worker_wall_seconds", "generation"),
    ],
)
def test_v6_policy_and_phase_limits_fail_closed_on_drift(field):
    spec, config = _candidate()
    assert admission.validate_workload(config, spec) == "f" * 40
    altered = copy.deepcopy(config)
    target = altered
    for name in field[:-1]:
        target = target[name]
    target[field[-1]] = None
    with pytest.raises(RunAdmissionError, match="differs from the bounded"):
        admission.validate_workload(altered, spec)


def test_v6_resource_plan_retains_five_distinct_spent_budgets():
    _, config = _candidate()
    old = json.loads(
        admission._git(
            REPO, "show", f"{admission.V5_ADMISSION}:{admission.RESOURCE_PLAN}"
        )
    )
    expected = admission._registered_resources(REPO, config, {"sha256": "f" * 64})
    assert expected["v5_spent_timing_registration"] == old["registered_budget"]
    for key, value in old.items():
        if key.endswith("_spent_timing_registration"):
            assert expected[key] == value
    assert expected["proposed_probes"] == [
        *old["proposed_probes"],
        old["proposed_probes"][-1] | {"run_id": V6_ID},
    ]
    assert expected["registered_budget"]["lifecycle"] == config["lifecycle"]
    assert expected["replay_and_retry_allowance"]["retry_cpu_seconds"] == 0


@pytest.mark.parametrize("run_id", sorted(admission.TIMING_IDS))
def test_preparation_cli_refuses_spent_ids_before_any_output(tmp_path, run_id):
    destination = tmp_path / "staging"
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "scripts/prepare_planar_p05a_monitored.py",
            "--run-id",
            run_id,
            "--output-dir",
            str(destination),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert (
        f"Prepare only the separately authorized {admission.SPATIAL_ID}"
        in result.stderr
    )
    assert not destination.exists()


@pytest.mark.parametrize("field", ["frozen_contracts", "protected_roots"])
def test_v6_rejects_a_different_lock_roster_with_the_same_size(field):
    previous = admission.v5_admission(REPO)
    current = json.loads((REPO / admission.P05A_MISSION_REL).read_bytes())
    admission._check_v5_locks(current, previous)
    current[field][0]["path"] = "replacement"
    with pytest.raises(RunAdmissionError, match="lock roster"):
        admission._check_v5_locks(current, previous)
