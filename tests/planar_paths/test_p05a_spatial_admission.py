"""Validate the spatial contract without preparing a live registration."""

import copy
import json
from pathlib import Path

import pytest

from inequality_mechanisms.audits import p05a_monitored_admission as admission
from inequality_mechanisms.audits.p05a_spatial_admission import (
    SPATIAL_CONFIG,
    spatial_budget,
    spatial_registry,
)
from inequality_mechanisms.audits.planar_p05a import (
    _verify_diagnostic_capacity,
    _work_contract,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget

REPO = Path(__file__).resolve().parents[2]
RUN = admission.SPATIAL_ID


@pytest.fixture
def receipts():
    # Exercise validation of metadata only. No arrays, jobs, approvals or claims.
    ref = admission.PLAN / "timing_diagnostic/verification/verified-graph.json"
    old = json.loads((REPO / ref).read_bytes())["graph_identity"]
    geometry = {
        "revision": "e" * 40,
        "dirty": False,
        "shape": [129, 32, 256],
        "graph_identity": dict(
            old,
            grid_n=129,
            node_count=88211,
            edge_count=636592,
            start=88209,
            goal=88210,
            sha256="b" * 64,
        ),
        "nodes": 88211,
        "directed_edges": 636592,
        "historical_b_directed_edges": 66064,
        "aggregate_cpu_seconds": 123,
        "aggregate_wall_seconds": 130,
        "self_peak_rss_bytes_darwin": 1 << 30,
    }
    qualification = {
        "source_revision": geometry["revision"],
        "run_id": RUN,
        "status": "pass",
        "verified_disposable_rows": 30,
        "numerical_retries": 0,
        "tests_passed": 10,
        "tests_failed": 0,
        "tests_skipped": 0,
    }
    return {"geometry": geometry, "qualification": qualification}


@pytest.fixture
def contract(receipts):
    spec = spatial_budget(REPO, **receipts)
    config = admission.config_body(spec, spec["source_revision"])
    for phase in config["timing_work"].values():
        phase["execution_sha256"] = "a" * 64
    config["memory_preflight"] = admission.pointer(
        admission.memory_path(RUN), {"test": True}
    )
    return spec, config


def test_budget_does_not_allow_preparing_an_incomplete_proposal():
    spec = admission.budget(REPO, RUN)
    if "source_revision" not in spec:
        with pytest.raises(RunAdmissionError, match="source-bound"):
            admission.config_body(spec, "1" * 40)
    else:
        assert spec["geometry"] and spec["qualification"]
    assert spec["run"]["settings"] == [129, 32, 256]
    assert spec["resource_mode"] == admission.SPATIAL_MODE
    assert spec["lifecycle"]["phase_budgets"] == dict.fromkeys(
        ("generation", "independent_replay", "verify"),
        {
            "worker_cpu_seconds": 90000,
            "wall_seconds": 115200,
            "supervisor_cpu_seconds": 3000,
            "termination_margin_seconds": 600,
            "aggregate_cpu_seconds": 93600,
        },
    )
    budget = admission._approved_budget(RUN)
    assert budget["max_cpu_seconds"] == 288000 and budget["max_wall_seconds"] == 360000
    assert budget["observed_early_stop_bytes"] == 3584 * 2**20
    assert budget["observed_ceiling_bytes"] == 4 * 2**30
    assert budget["numerical_retries"] == 0
    assert spec["recovery_limits"]["cpu_microseconds"] == 187_200_000_000
    assert spec["recovery_limits"]["max_attempts"] == 2
    assert spec["sealed_verification"]["max_attempts"] == 1
    assert spec["clock_record_on_adoption"]["selected_ticks"] == 256
    assert spec["allowance"]["retry_cpu_seconds"] == 0


def test_bound_controls_and_spatial_approval(contract):
    spec, config = contract
    assert admission.validate_workload(config, spec) == spec["source_revision"]
    _verify_diagnostic_capacity(
        config,
        config["allowance"],
        PhaseBBudget(**config["limits"]),
        config["recovery_limits"],
    )
    for phase, row in config["timing_work"].items():
        work = _work_contract(row)
        assert work.phase == phase and work.shape == (129, 32, 256)
        assert work.max_attempts == 1 and work.graph_sha256 == spec["graph_sha256"]
        assert work.verifier.max_transition_cells == 46_934_858_771
        assert work.producer.max_duration_cells == 44_784_417_024
    assert config["preparation"] == {
        "aggregate_cpu_seconds": 123,
        "aggregate_wall_seconds": 130,
    }
    approval = admission.authorization(spec["source_revision"], RUN)
    assert approval["bounded_attempt"] == config["bounded_attempt"]
    assert approval["static_v3_qualified"] is False
    assert approval["selected_ticks"] == 256
    assert "129/32/256" in approval["owner_instruction"]
    with pytest.raises(RunAdmissionError, match="no timing predecessor"):
        admission.authorization(spec["source_revision"], RUN, predecessor={})


def test_registry_changes_only_spatial_and_preserves_all_timing_budgets(contract):
    _, config = contract
    mission = spatial_registry(REPO, config)
    original = admission._admission_at(REPO, admission.SPATIAL_BASELINE)
    assert admission.validate_selector(mission, config)
    for run_id, entry in original["run_admissions"].items():
        if run_id != RUN:
            assert mission["run_admissions"][run_id] == entry
    for run_id in admission.TIMING_IDS:
        assert (
            mission["monitored_admissions"][run_id]
            == original["monitored_admissions"][run_id]
        )
    old = json.loads(
        admission._git(
            REPO, "show", f"{admission.SPATIAL_BASELINE}:{admission.RESOURCE_PLAN}"
        )
    )
    resources = admission._registered_resources(
        REPO, config, admission.pointer(SPATIAL_CONFIG, config)
    )
    assert resources["proposed_probes"] == old["proposed_probes"]
    assert resources["v6_spent_timing_registration"] == old["registered_budget"]
    assert resources["registered_budget"]["run_id"] == RUN
    assert resources["process_tree_rss_max_bytes"] == 4 * 2**30
    del mission["monitored_admissions"][admission.V6_ID]
    with pytest.raises(RunAdmissionError):
        admission.monitored_registry(mission)


@pytest.mark.parametrize(
    "path,value",
    [
        (("geometry", "dirty"), True),
        (("geometry", "shape"), [129, 32, 512]),
        (("geometry", "revision"), "f" * 40),
        (("geometry", "historical_b_directed_edges"), 66065),
        (("geometry", "historical_b_directed_edges"), 66047),
        (("geometry", "directed_edges"), 636591),
        (("geometry", "graph_identity", "direction"), [1.0, 0.0]),
        (("geometry", "graph_identity", "grid_n"), 65),
        (("geometry", "graph_identity", "task_id"), "application_001"),
        (("geometry", "aggregate_cpu_seconds"), True),
        (("geometry", "aggregate_cpu_seconds"), 7200),
        (("geometry", "aggregate_wall_seconds"), 14400),
        (("geometry", "self_peak_rss_bytes_darwin"), 3584 << 20),
        (("qualification", "tests_passed"), 0),
        (("qualification", "tests_failed"), 1),
        (("qualification", "tests_skipped"), 1),
        (("qualification", "verified_disposable_rows"), 29),
        (("qualification", "numerical_retries"), 1),
        (("qualification", "run_id"), admission.V6_ID),
    ],
)
def test_unqualified_or_foreign_preparation_fails(receipts, path, value):
    target = receipts
    for name in path[:-1]:
        target = target[name]
    target[path[-1]] = value
    with pytest.raises(RunAdmissionError):
        spatial_budget(REPO, **receipts)


@pytest.mark.parametrize(
    "field",
    [
        "resource_mode",
        "geometry",
        "qualification",
        "preparation",
        "clock_adoption",
        "lifecycle",
        "bounded_attempt",
        "allowance",
        "reader_proof_work_across_both_phases",
    ],
)
def test_spatial_pins_and_budget_are_mandatory(contract, field):
    spec, config = contract
    altered = copy.deepcopy(config)
    del altered[field]
    with pytest.raises(RunAdmissionError):
        admission.validate_workload(altered, spec)


def test_v6_cannot_reopen_even_before_spatial_registration():
    original = admission._admission_at(REPO, admission.SPATIAL_BASELINE)
    config = original["run_admissions"][admission.V6_ID]["inputs"]["config"]
    with pytest.raises(RunAdmissionError, match="historical and cannot restart"):
        admission.verify_monitored_scope(
            REPO, original, json.loads((REPO / config["path"]).read_bytes())
        )
