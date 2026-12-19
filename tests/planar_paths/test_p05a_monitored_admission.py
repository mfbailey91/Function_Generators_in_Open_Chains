"""Bounded timing uses a positive, exclusive admission and full reader staging."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from inequality_mechanisms.audits.p05a_monitored_admission import (
    BUDGET,
    MEMORY,
    MODE,
    TIMING_ID,
    config_body,
    mission_pin,
    monitored_registry,
    pointer,
    validate_selector,
    validate_workload,
)
from inequality_mechanisms.audits.planar_p05a import (
    _verify_diagnostic_capacity,
    _work_contract,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def contract():
    raw = (REPO / BUDGET.path).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == BUDGET.sha256
    spec = json.loads(raw)
    config = config_body(spec, spec["baseline"])
    for row in config["timing_work"].values():
        row["execution_sha256"] = hashlib.sha256(b"test only").hexdigest()
        assert _work_contract(row).shape == (65, 32, 512)
    config["memory_preflight"] = pointer(MEMORY, {"test_only": True})
    pending = {
        run_id: {"status": "reserved", "reason": "awaiting evidence"}
        for run_id in spec["other_run_ids_must_stay_reserved"]
    }
    mission = {
        "launch_authorization": "explicit_registered_admissions",
        "run_admissions": {TIMING_ID: {"status": "admitted"}, **pending},
        "monitored_admissions": {TIMING_ID: copy.deepcopy(mission_pin(config))},
    }
    return mission, config, spec


def test_one_monitored_id_requires_two_matching_pins(contract):
    mission, config, spec = contract
    assert validate_selector(mission, config)
    assert validate_workload(config, spec) == spec["baseline"]
    assert not validate_selector({}, {"run_id": TIMING_ID})
    del mission["monitored_admissions"]
    with pytest.raises(RunAdmissionError):
        validate_selector(mission, config)


@pytest.mark.parametrize(
    "key", ["resource_mode", "bounded_attempt", "authorization", "memory_preflight"]
)
def test_missing_or_mixed_positive_pins_fail_closed(contract, key):
    mission, config, _ = contract
    with pytest.raises(RunAdmissionError):
        validate_selector(mission, {k: v for k, v in config.items() if k != key})
    mission["monitored_admissions"][TIMING_ID][key] = "unknown"
    with pytest.raises(RunAdmissionError):
        validate_selector(mission, config)


def test_other_scopes_and_mixed_qualification_refused(contract):
    mission, config, _ = contract
    other = "p05a_probe_spatial_v1"
    with pytest.raises(RunAdmissionError):
        validate_selector(mission, config | {"run_id": other})
    with pytest.raises(RunAdmissionError):
        monitored_registry(mission | {"memory_qualifications": {TIMING_ID: {}}})
    mission["run_admissions"][other]["status"] = "admitted"
    with pytest.raises(RunAdmissionError):
        monitored_registry(mission)


@pytest.mark.parametrize(
    "path",
    [
        ("run_id",),
        ("settings",),
        ("case_id",),
        ("clock_adoption", "sha256"),
        ("allowance", "workers"),
        ("lifecycle", "observed_early_stop_bytes"),
        ("sealed_verification", "max_attempts"),
        ("transport", "max_single_reader_body_bytes"),
        ("timing_work", "independent_replay", "graph_sha256"),
        ("timing_work", "generation", "model_sha256"),
        ("timing_work", "independent_replay", "execution_sha256"),
        ("timing_work", "generation", "verifier", "block_cells"),
    ],
)
def test_mutated_workload_fails_even_with_valid_pins(contract, path):
    mission, original, spec = contract
    config = copy.deepcopy(original)
    row = config
    for key in path[:-1]:
        row = row[key]
    row[path[-1]] = True
    assert mission_pin(config) == mission["monitored_admissions"][TIMING_ID]
    with pytest.raises(RunAdmissionError):
        validate_workload(config, spec)


@pytest.mark.parametrize("field", ["temporary_bytes", "combined_bytes"])
def test_full_frame_staging_floor(contract, field):
    _, config, spec = contract
    assert config["resource_mode"] == MODE
    limits = PhaseBBudget(**config["limits"])
    recovery = config["recovery_limits"]
    minimum = spec["transport"]["min_full_frame_staging_bytes"]
    assert minimum == 67112964
    recovery[field] = minimum + (
        recovery["retained_bytes"] if field == "combined_bytes" else 0
    )
    _verify_diagnostic_capacity(config, config["allowance"], limits, recovery)
    recovery[field] -= 1
    with pytest.raises(RunAdmissionError, match="staging"):
        _verify_diagnostic_capacity(config, config["allowance"], limits, recovery)
