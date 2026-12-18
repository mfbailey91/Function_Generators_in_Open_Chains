"""Read-only launch decisions must leave all registered outputs unopened."""

from pathlib import Path

import pytest

from inequality_mechanisms.audits.p05a_launch_readiness import launch_readiness
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_RESULT_PARENT,
    ProductionPathError,
)

REPO = Path(__file__).resolve().parents[2]


def test_reserved_timing_lists_independent_launch_blockers():
    assert not (REPO / P05A_RESULT_PARENT).exists()
    report = launch_readiness(REPO, "p05a_probe_timing_v1")
    assert report["verified_predecessor_locks"] == 36
    assert report["decision"] == "held"
    assert report["registry_status"] == "reserved"
    assert set(item["key"] for item in report["blockers"]) >= {
        "registered_admission",
        "phase_allowances",
        "clock_adoption",
        "whole_process_bounds",
        "deployed_execution",
    }
    assert not (REPO / P05A_RESULT_PARENT).exists()


def test_unknown_readiness_request_cannot_choose_an_output_path():
    with pytest.raises(ProductionPathError, match="unregistered"):
        launch_readiness(REPO, "../planar_2r_v1")
