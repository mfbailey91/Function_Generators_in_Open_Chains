"""Verify the P00 manifest without evaluating any study routes."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.planar_paths.protocol import (
    FULL_DOMAIN_ID,
    HISTORICAL_DOMAIN_ID,
    PLANAR_PROTOCOL_REL,
    PlanarProtocol,
    PlanarProtocolError,
    extend_axis,
    load_planar_protocol,
)


@pytest.fixture(scope="module")
def protocol() -> PlanarProtocol:
    return load_planar_protocol(CANONICAL_REPO_ROOT)


def test_frozen_rosters_and_numerical_contract(protocol: PlanarProtocol) -> None:
    data = protocol.config
    matrix = data["matrix"]
    diagnostic = ["span_j1_095_j2_095", "span_j1_145_j2_145", "span_j1_175_j2_175"]
    assert matrix["domain_ids"] == [HISTORICAL_DOMAIN_ID, FULL_DOMAIN_ID]
    assert matrix["policy_ids"] == ["travel", "load", "loss"]
    for name, n_per_bank, combinations, attempts in (
        ("smoke", 2, 72, 216),
        ("calibration", 4, 144, 432),
        ("deterministic", 64, 13_056, 39_168),
    ):
        scope = matrix["scopes"][name]
        expected_cases = matrix["case_ids"] if name == "deterministic" else diagnostic
        assert scope["case_ids"] == expected_cases
        assert scope["task_ids_by_bank"] == {
            bank: [f"{bank}_{index:03}" for index in range(n_per_bank)]
            for bank in ("neutral", "application")
        }
        assert scope["arm_task_domain_combinations"] == combinations
        assert scope["primary_route_attempts"] == attempts
    assert data["numerics"]["historical_planner"] == {
        "grid_n": 129,
        "edge_n_samples": 32,
        "planning_resolution_status": "resolution_limited",
    }
    assert data["p03_load"]["frontier_loads"] == [0.25, 0.5, 0.75, 1.0]
    assert data["p04_losses"]["timed_sensitivity"]["tick_ladder"] == [32, 64, 128]


def test_certified_domains_enclose_exact_historical_endpoints(
    protocol: PlanarProtocol,
) -> None:
    assert len(protocol.full_domains) == 17
    for case_id in protocol.config["matrix"]["case_ids"]:
        historical = protocol.domain(case_id, HISTORICAL_DOMAIN_ID)
        assert historical.lower == (-0.6619575835217318, -0.6619575835217318)
        assert historical.upper == (0.6619575835217318, 0.6619575835217318)
        full = protocol.domain(case_id, FULL_DOMAIN_ID)
        assert full.contains(historical.lower) and full.contains(historical.upper)
        assert full.lower[0] < historical.lower[0]
        assert full.lower[1] < historical.lower[1]
        assert full.upper[0] > historical.upper[0]
        assert full.upper[1] > historical.upper[1]
    with pytest.raises(PlanarProtocolError, match="unknown planar case"):
        protocol.domain("unknown", HISTORICAL_DOMAIN_ID)
    with pytest.raises(PlanarProtocolError, match="unknown planar domain"):
        protocol.domain(protocol.config["matrix"]["case_ids"][0], "unknown")


def test_extension_retains_core_coordinates_and_spacing() -> None:
    base = (-1.0, -0.5, 0.0, 0.5, 1.0)
    extended = extend_axis(base, -1.2, 2.25)
    assert extended[0] == -1.2 and extended[-1] == 2.25
    assert extended[1:6] == base
    assert max(right - left for left, right in zip(extended, extended[1:])) <= 0.5
    assert extend_axis(base, -1.0, 1.0) == base
    assert extend_axis(base, -1.0, 1.2) == (*base, 1.2)
    with pytest.raises(PlanarProtocolError, match="contain"):
        extend_axis(base, -0.9, 2.0)
    with pytest.raises(PlanarProtocolError, match="increasing"):
        extend_axis((0.0, 0.0), -1.0, 1.0)


def test_frozen_inputs_fail_closed(tmp_path: Path) -> None:
    retained = CANONICAL_REPO_ROOT / PLANAR_PROTOCOL_REL
    config = tmp_path / PLANAR_PROTOCOL_REL
    config.parent.mkdir(parents=True)
    config.write_bytes(
        retained.read_bytes().replace(b'"q_feed": 0.1', b'"q_feed": 0.2')
    )
    with pytest.raises(PlanarProtocolError, match="frozen v1 bytes"):
        load_planar_protocol(tmp_path)

    shutil.copyfile(retained, config)
    evaluation = tmp_path / "configs/v4/integrated_evaluation_v1.json"
    evaluation.parent.mkdir()
    evaluation.write_text("{}")
    with pytest.raises(PlanarProtocolError, match="pinned planar input changed"):
        load_planar_protocol(tmp_path)

    config.unlink()
    config.symlink_to(retained)
    with pytest.raises(PlanarProtocolError, match="missing or aliased planar input"):
        load_planar_protocol(tmp_path)
