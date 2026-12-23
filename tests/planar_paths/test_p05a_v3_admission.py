"""Read-only checks on the retained timing contracts and single v6 authorization."""

import copy
import json
from pathlib import Path

import pytest

from inequality_mechanisms.audits import p05a_monitored_admission as admission
from inequality_mechanisms.audits.planar_paths import RunAdmissionError

REPO = Path(__file__).resolve().parents[2]
V5 = admission.V5_ID
V4 = admission.V4_ID
V3 = admission.V3_ID
V2 = admission.SUCCESSOR_ID
V1 = admission.TIMING_ID
RECEIPT = {
    "path": admission.V3_PREDECESSOR.as_posix(),
    "sha256": admission.V3_PREDECESSOR_SHA256,
}


@pytest.mark.parametrize("run_id", [V1, V2, V3, V4, V5])
def test_historical_inputs_still_authenticate_but_cannot_start(run_id):
    mission = admission.v5_admission(REPO)
    config = json.loads(
        (
            REPO / mission["run_admissions"][run_id]["inputs"]["config"]["path"]
        ).read_bytes()
    )
    admission.verify_monitored_scope(REPO, mission, config, read_only=True)
    with pytest.raises(RunAdmissionError, match="historical and cannot restart"):
        admission.verify_monitored_scope(REPO, mission, config)


def test_new_timing_attempt_keeps_every_bound_and_pins_new_instruction():
    old = admission.budget(REPO, V2)
    spec = admission.budget(REPO, V3)
    assert spec == {
        **old,
        "run": {**old["run"], "run_id": V3},
        "destination": (admission.P05A_RESULT_PARENT / V3).as_posix(),
        "clock_record_on_adoption": {**old["clock_record_on_adoption"], "run_id": V3},
    }
    document = admission.authorization(spec["baseline"], V3, predecessor=RECEIPT)
    assert document["instruction_date"] == "2026-12-19"
    assert document["owner_instruction"] == (
        "Fix and launch one new local attempt here. I approve the same "
        "18 CPU-hour / 24 elapsed-hour limits, sampled memory monitoring "
        "and zero retries."
    )
    assert document["predecessor"] == RECEIPT
    assert document["static_v3_qualified"] is False
    assert spec["run"]["settings"] == [65, 32, 512]
    assert spec["lifecycle"]["numerical_retries"] == 0


@pytest.mark.parametrize(
    "predecessor",
    [
        None,
        RECEIPT | {"path": admission.PREDECESSOR.as_posix()},
        RECEIPT | {"sha256": "0" * 64},
    ],
)
def test_v3_rejects_wrong_or_missing_receipt_before_registration(predecessor):
    with pytest.raises(RunAdmissionError, match="predecessor"):
        admission.config_body(
            admission.budget(REPO, V3), "f" * 40, predecessor=predecessor
        )


@pytest.mark.parametrize("prior", [V1, V2])
def test_v3_requires_both_retained_mission_pins(prior):
    mission = admission.v2_admission(REPO)
    config = admission.config_body(
        admission.budget(REPO, V3), "f" * 40, predecessor=RECEIPT
    )
    config["memory_preflight"] = admission.pointer(admission.memory_path(V3), {})
    mission["run_admissions"][V3] = {"status": "admitted"}
    mission["monitored_admissions"][V3] = admission.mission_pin(config)
    assert admission.validate_selector(mission, config)
    old = mission["monitored_admissions"][prior]
    old["memory_preflight"]["sha256"] = "a" * 64
    with pytest.raises(RunAdmissionError, match="admission or pin differs"):
        admission.verify_monitored_scope(REPO, mission, config, read_only=True)
    del mission["monitored_admissions"][prior]
    del mission["run_admissions"][prior]
    with pytest.raises(RunAdmissionError, match="pinned monitored"):
        admission.validate_selector(mission, config)


V4_RECEIPT = {
    "path": admission.V4_PREDECESSOR.as_posix(),
    "sha256": admission.V4_PREDECESSOR_SHA256,
}


def test_v4_preserves_every_bound_and_uses_new_owner_instruction():
    prior = admission.budget(REPO, V3)
    spec = admission.budget(REPO, V4)
    assert spec == {
        **prior,
        "run": {**prior["run"], "run_id": V4},
        "destination": (admission.P05A_RESULT_PARENT / V4).as_posix(),
        "clock_record_on_adoption": {**prior["clock_record_on_adoption"], "run_id": V4},
    }
    document = admission.authorization("f" * 40, V4, predecessor=V4_RECEIPT)
    assert document["owner_instruction"] == (
        "After this fix I authorize another full size attempt"
    )
    assert document["predecessor"] == V4_RECEIPT
    assert document["static_v3_qualified"] is False
    assert spec["lifecycle"]["numerical_retries"] == 0


@pytest.mark.parametrize(
    "predecessor", [None, RECEIPT, V4_RECEIPT | {"sha256": "0" * 64}]
)
def test_v4_requires_exact_v3_failure_pin(predecessor):
    with pytest.raises(RunAdmissionError, match="predecessor"):
        admission.config_body(
            admission.budget(REPO, V4), "f" * 40, predecessor=predecessor
        )


@pytest.mark.parametrize("prior", [V1, V2, V3])
def test_v4_requires_every_retained_timing_admission(prior):
    mission = admission.v3_admission(REPO)
    config = admission.config_body(
        admission.budget(REPO, V4), "f" * 40, predecessor=V4_RECEIPT
    )
    config["memory_preflight"] = admission.pointer(admission.memory_path(V4), {})
    mission["run_admissions"][V4] = {"status": "admitted"}
    mission["monitored_admissions"][V4] = admission.mission_pin(config)
    assert admission.validate_selector(mission, config)
    mission["monitored_admissions"][prior]["memory_preflight"]["sha256"] = "a" * 64
    with pytest.raises(RunAdmissionError, match="admission or pin differs"):
        admission.verify_monitored_scope(REPO, mission, config, read_only=True)
    del mission["monitored_admissions"][prior]
    del mission["run_admissions"][prior]
    with pytest.raises(RunAdmissionError, match="pinned monitored"):
        admission.validate_selector(mission, config)


V5_RECEIPT = {
    "path": admission.V5_PREDECESSOR.as_posix(),
    "sha256": admission.V5_PREDECESSOR_SHA256,
}


def test_v5_has_exact_phase_and_lifecycle_budgets_only_for_new_identity():
    prior = admission.budget(REPO, V4)
    spec = admission.budget(REPO, V5)
    for field in (
        "credit",
        "transport",
        "expected_shards",
        "per_phase_work_template",
        "reader_proof_work_across_both_phases",
        "graph_sha256",
        "nominal_model_sha256",
    ):
        assert spec[field] == prior[field]
    assert spec["run"] == prior["run"] | {"run_id": V5}
    assert spec["lifecycle"]["numerical_retries"] == 0
    assert spec["lifecycle"]["max_cpu_seconds"] == 230_400
    assert spec["lifecycle"]["max_wall_seconds"] == 288_000
    assert spec["lifecycle"]["handoff_cpu_seconds"] == 7_200
    assert spec["lifecycle"]["handoff_wall_seconds"] == 14_400
    assert spec["worker_wall_seconds"] == dict.fromkeys(admission.PHASES, 82_800)
    expected_phase = {
        "aggregate_cpu_seconds": 68_400,
        "worker_cpu_seconds": 64_800,
        "wall_seconds": 82_800,
        "supervisor_cpu_seconds": 3_000,
        "termination_margin_seconds": 600,
    }
    phases = spec["lifecycle"]["phase_budgets"]
    assert phases == dict.fromkeys(admission.PHASES, expected_phase) | {
        "verify": expected_phase
        | {
            "aggregate_cpu_seconds": 86_400,
            "worker_cpu_seconds": 82_800,
            "wall_seconds": 108_000,
        }
    }
    assert spec["sealed_verification"] == {
        "cpu_seconds": 86_400,
        "wall_seconds": 108_000,
        "max_attempts": 1,
    }
    assert spec["recovery_limits"]["cpu_microseconds"] == 136_800_000_000
    assert spec["recovery_limits"]["max_attempts"] == 2
    document = admission.authorization("f" * 40, V5, predecessor=V5_RECEIPT)
    assert document["predecessor"] == V5_RECEIPT
    assert document["approved_budget"]["phase_budgets"] == phases
    assert document["approved_budget"]["max_cpu_seconds"] == 230_400
    assert document["approved_budget"]["max_wall_seconds"] == 288_000
    assert "zero retries" in document["owner_instruction"]
    assert prior["lifecycle"]["max_cpu_seconds"] == 64_800


@pytest.mark.parametrize(
    "field",
    [
        ("limits", "worker_cpu_seconds"),
        ("lifecycle", "max_cpu_seconds"),
        ("lifecycle", "handoff_wall_seconds"),
        ("lifecycle", "numerical_retries"),
        ("lifecycle", "phase_budgets", "verify", "worker_cpu_seconds"),
        ("worker_wall_seconds", "generation"),
        ("sealed_verification", "cpu_seconds"),
        ("recovery_limits", "cpu_microseconds"),
    ],
)
def test_v5_rejects_any_mismatched_registerable_resource_operand(field):
    spec = admission.budget(REPO, V5)
    config = admission.config_body(spec, "f" * 40, predecessor=V5_RECEIPT)
    config["memory_preflight"] = admission.pointer(admission.memory_path(V5), {})
    for phase in admission.PHASES:
        config["timing_work"][phase]["execution_sha256"] = "a" * 64
    assert admission.validate_workload(config, spec) == "f" * 40
    altered = copy.deepcopy(config)
    target = altered
    for name in field[:-1]:
        target = target[name]
    target[field[-1]] += 1
    with pytest.raises(RunAdmissionError, match="differs from the bounded"):
        admission.validate_workload(altered, spec)


@pytest.mark.parametrize(
    "predecessor", [None, V4_RECEIPT, V5_RECEIPT | {"sha256": "0" * 64}]
)
def test_v5_requires_exact_v4_censor_pin(predecessor):
    with pytest.raises(RunAdmissionError, match="predecessor"):
        admission.config_body(
            admission.budget(REPO, V5), "f" * 40, predecessor=predecessor
        )
