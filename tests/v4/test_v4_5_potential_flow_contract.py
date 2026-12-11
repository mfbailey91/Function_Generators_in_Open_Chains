"""V4-500 prospective potential-flow scientific-contract checks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4 import potential_flow_contract as contract


def test_canonical_contract_matches_adr_035_defaults() -> None:
    loaded = contract.load_potential_flow_contract()
    assert loaded == contract.default_potential_flow_contract()
    assert loaded["schema_version"] == contract.POTENTIAL_FLOW_CONTRACT_SCHEMA
    assert loaded["adr"] == "ADR-035"
    assert loaded["reserved_outputs"] == {
        "smoke": contract.POTENTIAL_FLOW_SMOKE_ROOT.as_posix(),
        "study": contract.POTENTIAL_FLOW_STUDY_ROOT.as_posix(),
    }
    assert len(contract.potential_flow_contract_digest(loaded)) == 64


def test_potentials_and_three_policy_meanings_are_frozen() -> None:
    payload = contract.default_potential_flow_contract()
    assert tuple(payload["potentials"]["ids"]) == contract.POTENTIAL_IDS
    assert payload["potentials"]["definitions"]["phi_q"] == {
        "coordinate": "mounted_q",
        "value": "0.5 * dot(q - q_goal, q - q_goal)",
        "gradient_q": "q - q_goal",
        "success_measure": "norm(q - q_goal)",
        "success_tolerance": 1e-3,
        "success_units": "radians",
    }
    phi_x = payload["potentials"]["definitions"]["phi_x"]
    assert phi_x["value"] == "dot(x - x_goal, x - x_goal) / (2 * L^2)"
    assert phi_x["gradient_q"] == "J_f^T * (x - x_goal) / L^2"
    assert tuple(payload["policies"]["ids"]) == contract.POLICY_IDS
    covariance = payload["policies"]["definitions"]["u_covariant_q_control"]
    assert covariance["evolution"] == "solve J_g * u_dot = -k * h"
    assert covariance["pseudoinverse_fallback"] is False
    assert covariance["damped_fallback"] is False


def test_timing_stopping_rank_and_rate_thresholds_are_frozen() -> None:
    payload = contract.default_potential_flow_contract()
    assert payload["common"]["gain_k"] == 1.0
    assert payload["common"]["actuator_weight"] == [[1.0, 0.0], [0.0, 1.0]]
    assert payload["timing"] == {
        "integrator": "fixed_step_explicit_euler",
        "horizon": 20.0,
        "base_dt": 0.01,
        "refinement_dt": [0.005, 0.0025],
        "evaluate_fresh_certified_geometry_each_step": True,
        "nearest_field_cell_lookup": False,
    }
    assert payload["terminal_rules"]["stationary_non_goal_gradient_norm_max"] == 1e-10
    assert payload["terminal_rules"]["stall"]["relative_tolerance"] == 1e-8
    assert payload["terminal_rules"]["stall"]["window_duration"] == 1.0
    assert payload["rate_reporting"]["comparison_box"] == [1.0, 1.0]
    assert payload["rate_reporting"]["primary_command"] == ("unscaled_raw_policy_rate")
    assert payload["geometry"]["rank_tolerance_policy"] == {
        "mode": "default_scale_aware",
        "factor": 1.0,
        "inherit_source_decisions": True,
        "retune_for_flow": False,
    }
    assert payload["geometry"]["diagnostic_near_singular_condition"] == 1e6


def test_outcomes_and_convergence_controls_are_closed() -> None:
    payload = contract.default_potential_flow_contract()
    assert tuple(payload["failure_codes"]) == contract.FAILURE_CODES
    assert tuple(payload["field_status_codes"]) == contract.FIELD_STATUS_CODES
    assert payload["terminal_rules"]["initial_success"] == {
        "duration": 0.0,
        "invent_command": False,
        "path_lengths": [0.0, 0.0, 0.0],
    }
    convergence = payload["convergence"]
    assert convergence["freeze_report_before_full_run"] is True
    assert convergence["analytic_first_order_ratio_range"] == [1.5, 2.5]
    assert convergence["roundoff_floor"] == 1e-12
    assert convergence["finest_q_discrepancy_max"] == 1e-3
    assert convergence["finest_x_over_L_discrepancy_max"] == 1e-3


def test_adaptive_refinement_selection_is_prospective_and_closed() -> None:
    experiment = contract.load_potential_flow_experiment()
    adaptive = experiment["study"]["refinement"]["adaptive_selection"]
    assert tuple(adaptive["numerical_failure_codes"]) == (
        contract.ADAPTIVE_NUMERICAL_FAILURE_CODES
    )
    assert tuple(adaptive["event_sensitive_codes"]) == (
        contract.ADAPTIVE_EVENT_SENSITIVE_CODES
    )
    assert adaptive["coordinate_disagreement"] == {
        "terminal_status_mismatch": True,
        "endpoint_q_max": 1e-3,
        "endpoint_x_over_l_max": 1e-3,
    }
    assert adaptive["select_both_coordinate_pair_members"] is True
    assert tuple(adaptive["successor_dt"]) == contract.REFINEMENT_DT
    assert adaptive["run_kind"] == contract.ADAPTIVE_RUN_KIND


def test_tampered_adaptive_refinement_selection_fails_closed(tmp_path: Path) -> None:
    experiment = contract.load_potential_flow_experiment()
    experiment["study"]["refinement"]["adaptive_selection"]["event_sensitive_codes"] = [
        "timeout"
    ]
    path = tmp_path / "tampered_experiment.json"
    path.write_text(strict_json(experiment) + "\n", encoding="utf-8")
    with pytest.raises(contract.V4_5ContractError, match="adaptive event outcomes"):
        contract.load_potential_flow_experiment(path)


def test_tampered_contract_fails_closed(tmp_path: Path) -> None:
    payload = contract.default_potential_flow_contract()
    payload["common"]["gain_k"] = 2.0
    path = tmp_path / "tampered.json"
    path.write_text(strict_json(payload) + "\n", encoding="utf-8")
    with pytest.raises(contract.V4_5ContractError, match="ADR-035"):
        contract.load_potential_flow_contract(path)


def test_nonfinite_and_duplicate_json_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "invalid.json"
    path.write_text('{"schema_version": NaN}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="nonfinite"):
        contract.load_potential_flow_contract(path)
    path.write_text('{"schema_version": 1, "schema_version": 2}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        contract.load_potential_flow_contract(path)


def test_contract_loading_does_not_create_reserved_roots() -> None:
    roots = (
        contract.CANONICAL_REPO_ROOT / contract.POTENTIAL_FLOW_SMOKE_ROOT,
        contract.CANONICAL_REPO_ROOT / contract.POTENTIAL_FLOW_STUDY_ROOT,
    )
    before = tuple(path.exists() for path in roots)
    contract.load_potential_flow_contract()
    assert tuple(path.exists() for path in roots) == before
    assert (
        json.loads(
            (
                contract.CANONICAL_REPO_ROOT / contract.POTENTIAL_FLOW_CONTRACT_REL
            ).read_text(encoding="utf-8")
        )["adr"]
        == "ADR-035"
    )
