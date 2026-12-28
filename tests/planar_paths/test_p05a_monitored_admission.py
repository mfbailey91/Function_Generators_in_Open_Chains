"""Bounded timing uses a positive, exclusive admission and full reader staging."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from inequality_mechanisms.audits import p05a_monitored_admission as monitored
from inequality_mechanisms.audits.p05a_monitored_admission import (
    BUDGET,
    MEMORY,
    MODE,
    ORIGINAL_ADMISSION,
    PREDECESSOR,
    SUCCESSOR_ID,
    TIMING_ID,
    budget,
    config_body,
    memory_path,
    mission_pin,
    monitored_registry,
    pointer,
    validate_selector,
    validate_workload,
    verify_successor_predecessor,
)
from inequality_mechanisms.audits.planar_p05a import (
    _verify_diagnostic_capacity,
    _work_contract,
)
from inequality_mechanisms.audits.planar_paths import (
    PlanarRunAdmission,
    RunAdmissionError,
    RunInput,
)
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_ATTEMPT_JOURNAL,
    P05A_RESULT_PARENT,
)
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


def test_successor_preserves_budget_and_requires_its_own_receipt_pin(contract):
    original, old, old_spec = contract
    spec = budget(REPO, SUCCESSOR_ID)
    assert spec["run"] == old_spec["run"] | {"run_id": SUCCESSOR_ID}
    for field in (
        "allowance",
        "recovery_limits",
        "lifecycle",
        "per_phase_work_template",
    ):
        assert spec[field] == old_spec[field]
    predecessor = pointer(PREDECESSOR, {"independently_authenticated": True})
    config = config_body(spec, spec["baseline"], predecessor=predecessor)
    for name, row in config["timing_work"].items():
        row["execution_sha256"] = old["timing_work"][name]["execution_sha256"]
    config["memory_preflight"] = pointer(memory_path(SUCCESSOR_ID), {})
    mission = copy.deepcopy(original)
    mission["run_admissions"][SUCCESSOR_ID] = {"status": "admitted"}
    mission["monitored_admissions"][SUCCESSOR_ID] = mission_pin(config)
    assert validate_selector(mission, old)
    assert validate_selector(mission, config)
    assert validate_workload(config, spec) == spec["baseline"]
    with pytest.raises(RunAdmissionError, match="selector"):
        validate_selector(mission, config | {"predecessor": pointer(PREDECESSOR, {})})
    with pytest.raises(RunAdmissionError, match="selector"):
        validate_selector(mission, old | {"run_id": SUCCESSOR_ID})
    with pytest.raises(RunAdmissionError, match="predecessor"):
        config_body(spec, spec["baseline"])


@pytest.mark.parametrize("run_id", [TIMING_ID, SUCCESSOR_ID])
def test_historical_timing_writer_is_always_retired(tmp_path, run_id):
    run = PlanarRunAdmission(
        run_id,
        (P05A_RESULT_PARENT / run_id).as_posix(),
        "admitted",
        "historical",
        config=RunInput("config", "a" * 64),
        bank=RunInput("bank", "b" * 64),
        task=RunInput("task", "c" * 64),
    )
    from inequality_mechanisms.audits.planar_p05a import verify_p05a_admitted_inputs

    with pytest.raises(RunAdmissionError, match="historical and cannot restart"):
        verify_p05a_admitted_inputs(tmp_path, run)
    assert list(tmp_path.iterdir()) == []


def test_successor_predecessor_requires_preserved_interrupted_bytes(
    tmp_path, monkeypatch
):
    archive = tmp_path / P05A_RESULT_PARENT / TIMING_ID
    archive.mkdir(parents=True)
    ledger, journal = archive / "resume.json", archive / P05A_ATTEMPT_JOURNAL
    ledger.write_bytes(b"one interrupted generation")
    journal.write_bytes(b"sealed custody log")
    fields = {name: {"sha256": name * 16} for name in ("bank", "task", "config")}
    original = {
        "run_admissions": {
            TIMING_ID: {"inputs": fields, "expected_shards": {"slot": "shard.json"}}
        }
    }
    record = {
        "schema_version": "planar.paths.p05a.interrupted_predecessor.v1",
        "run_id": TIMING_ID,
        "identity": {
            "source_revision": ORIGINAL_ADMISSION,
            "campaign_id": f"{P05A_RESULT_PARENT.name}/{TIMING_ID}",
            **{f"{key}_digest": value["sha256"] for key, value in fields.items()},
        },
        "attempt_id": "attempt_0001",
        "status": "interrupted",
        "cpu_microseconds": 505_667_569,
        "published_shards": 0,
        "replay_attempts": 0,
        "sealed_readbacks": 0,
        "ledger_sha256": hashlib.sha256(ledger.read_bytes()).hexdigest(),
        "attempt_journal_sha256": hashlib.sha256(journal.read_bytes()).hexdigest(),
    }
    sidecar = tmp_path / "predecessor.json"
    sidecar.write_text(json.dumps(record))
    monkeypatch.setattr(monitored, "_verified_input_file", lambda *_: sidecar)
    monkeypatch.setattr(monitored, "original_admission", lambda *_: original)
    locked = pointer(PREDECESSOR, record)
    verify_successor_predecessor(tmp_path, locked)
    (archive / "shard.json").write_bytes(b"unexpected publication")
    with pytest.raises(RunAdmissionError, match="published shards"):
        verify_successor_predecessor(tmp_path, locked)
    (archive / "shard.json").unlink()
    ledger.write_bytes(b"foreign custody")
    with pytest.raises(RunAdmissionError, match="custody bytes differ"):
        verify_successor_predecessor(tmp_path, locked)
    verify_successor_predecessor(tmp_path, locked, check_archive=False)
