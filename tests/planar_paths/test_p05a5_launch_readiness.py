"""Read-only launch decisions must leave all registered outputs unopened."""

from pathlib import Path

import pytest

from inequality_mechanisms.audits import p05a_launch_readiness as readiness
from inequality_mechanisms.audits.p05a_launch_readiness import launch_readiness
from inequality_mechanisms.audits.p05a_monitored_admission import (
    MODE,
    MONITORED_IDS,
    SPATIAL_MODE,
    SUCCESSOR_ID,
    TIMING_ID,
    TIMING_IDS,
    V3_ID,
    V4_ID,
    V5_ID,
    V6_ID,
    mode_for,
)
from inequality_mechanisms.audits.planar_p05a import inspect_p05a_run
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_RESULT_PARENT,
    ProductionPathError,
    ProductionSourceError,
)

REPO = Path(__file__).resolve().parents[2]
SPATIAL = "p05a_probe_spatial_v1"
RESERVED_BLOCKERS = {
    "registered_admission",
    "phase_allowances",
    "clock_adoption",
    "whole_process_bounds",
}


def _outputs() -> tuple[bool, ...]:
    parent = REPO / P05A_RESULT_PARENT
    return (
        parent.exists(),
        (parent / TIMING_ID).exists(),
        (parent / SPATIAL).exists(),
        (parent / SUCCESSOR_ID).exists(),
        (parent / V3_ID).exists(),
        (parent / V4_ID).exists(),
        (parent / V5_ID).exists(),
        (parent / V6_ID).exists(),
    )


@pytest.mark.parametrize(
    "run_id", [SPATIAL, TIMING_ID, SUCCESSOR_ID, V3_ID, V4_ID, V5_ID, V6_ID]
)
def test_diagnostic_readiness_respects_the_registered_stage(run_id):
    before = _outputs()
    run = inspect_p05a_run(REPO, run_id)
    report = launch_readiness(REPO, run_id)
    assert _outputs() == before
    assert report["verified_predecessor_locks"] == 36
    assert report["registry_status"] == run.status
    assert report["execution_adapter"] == "diagnostic"
    blockers = {item["key"] for item in report["blockers"]}
    assert report["decision"] == ("held" if blockers else "ready")
    if run.status == "reserved":
        assert blockers >= RESERVED_BLOCKERS
        assert not (REPO / run.registered_root).exists()
    elif run_id == SPATIAL:
        assert run.status == "admitted" and report["resource_mode"] == SPATIAL_MODE
        assert not blockers.intersection(RESERVED_BLOCKERS)
        assert tuple(report["shape"]) == (129, 32, 256)
        assert report["static_v3_qualified"] is False
        assert report["approved_budget"]["max_cpu_seconds"] == 288000
        assert report["approved_budget"]["max_wall_seconds"] == 360000
        assert report["approved_budget"]["observed_early_stop_bytes"] == 3584 * 2**20
        assert "live_monitor" in report
        assert ("fresh_destination" in blockers) == (
            REPO / run.registered_root
        ).exists()
    else:
        assert run_id in TIMING_IDS and run.status == "admitted"
        assert report["resource_mode"] == MODE
        assert report["static_v3_qualified"] is False
        assert tuple(report["shape"]) == (65, 32, 512)
        assert not blockers.intersection(RESERVED_BLOCKERS)
        assert ("fresh_destination" in blockers) == (
            REPO / run.registered_root
        ).exists()
        assert ("historical_interruption" in blockers) == (run_id == TIMING_ID)
        assert ("historical_failure" in blockers) == (run_id in (SUCCESSOR_ID, V3_ID))
        assert ("historical_censor" in blockers) == (run_id in (V4_ID, V5_ID))
        assert ("live_monitor" in report) == (run_id == V6_ID)
        if run_id == V6_ID:
            assert "historical_completion" in blockers
            assert report["approved_budget"]["max_cpu_seconds"] == 230_400
            assert report["approved_budget"]["max_wall_seconds"] == 288_000
            assert report["approved_budget"]["independent_monitor_max_gap_ms"] == 5000
        if run_id in (TIMING_ID, SUCCESSOR_ID, V3_ID, V4_ID, V5_ID):
            assert report["decision"] == "held"


def test_unknown_readiness_request_cannot_choose_an_output_path():
    with pytest.raises(ProductionPathError, match="unregistered"):
        launch_readiness(REPO, "../planar_2r_v1")


@pytest.mark.parametrize(
    "run_id", [SPATIAL, TIMING_ID, SUCCESSOR_ID, V3_ID, V4_ID, V5_ID, V6_ID]
)
def test_failed_identity_checks_keep_other_blockers_visible(monkeypatch, run_id):
    def invalid_protocol(_repo):
        raise FileNotFoundError("missing protocol")

    def invalid_locks(_repo, _registry):
        raise ProductionSourceError("predecessor lock differs")

    monkeypatch.setattr(readiness, "load_p05a_protocol", invalid_protocol)
    monkeypatch.setattr(readiness, "verify_mission_locks", invalid_locks)
    before = _outputs()
    report = launch_readiness(REPO, run_id)
    assert report["decision"] == "held"
    assert report["verified_predecessor_locks"] == 0
    blockers = {item["key"] for item in report["blockers"]}
    assert blockers >= {"frozen_protocol", "predecessor_locks"}
    if report["registry_status"] == "reserved":
        assert blockers >= RESERVED_BLOCKERS
    else:
        assert run_id in MONITORED_IDS and report["resource_mode"] == mode_for(run_id)
        assert not blockers.intersection(RESERVED_BLOCKERS)
    assert _outputs() == before
