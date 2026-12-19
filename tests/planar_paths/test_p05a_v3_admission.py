"""Read-only checks on the retained v1/v2 contracts and single v3 admission."""

import json
from pathlib import Path

import pytest

from inequality_mechanisms.audits import p05a_monitored_admission as admission
from inequality_mechanisms.audits.planar_paths import RunAdmissionError

REPO = Path(__file__).resolve().parents[2]
V3 = admission.V3_ID
V2 = admission.SUCCESSOR_ID
V1 = admission.TIMING_ID
RECEIPT = {
    "path": admission.V3_PREDECESSOR.as_posix(),
    "sha256": admission.V3_PREDECESSOR_SHA256,
}


@pytest.mark.parametrize("run_id", [V1, V2])
def test_historical_inputs_still_authenticate_but_cannot_start(run_id):
    mission = admission.v2_admission(REPO)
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
