"""V4-500 retained-source bank, root, and denominator locks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.audits.v4_2b_artifact import expected_case_ids
from inequality_mechanisms.experiments.v4 import potential_flow_contract as contract


def _canonical_payload() -> dict[str, Any]:
    return json.loads(
        (
            contract.CANONICAL_REPO_ROOT / contract.POTENTIAL_FLOW_EXPERIMENT_REL
        ).read_text(encoding="utf-8")
    )


def _write_payload(tmp_path: Path, payload: dict[str, Any]) -> Path:
    path = tmp_path / "potential-flow-experiment.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_smoke_and_full_matrices_are_frozen_before_outcomes() -> None:
    config = contract.load_potential_flow_experiment()
    assert config["outputs"] == {
        "smoke": contract.POTENTIAL_FLOW_SMOKE_ROOT.as_posix(),
        "study": contract.POTENTIAL_FLOW_STUDY_ROOT.as_posix(),
    }
    assert contract.flow_case_ids(config, "smoke") == contract.SMOKE_CASE_IDS
    assert contract.flow_case_ids(config, "study") == expected_case_ids()
    assert contract.potential_ids(config) == contract.POTENTIAL_IDS
    assert contract.policy_ids(config) == contract.POLICY_IDS

    assert contract.expected_field_rows(config, "smoke") == 5_832
    assert contract.expected_primary_trajectory_attempts(config, "smoke") == 648
    assert contract.expected_field_rows(config, "study") == 24_786
    assert contract.expected_primary_trajectory_attempts(config, "study") == 2_754
    assert contract.expected_retained_refinement_attempts(config, "study") == 612
    assert len(contract.potential_flow_experiment_digest(config)) == 64


def test_exact_field_target_start_and_refinement_banks() -> None:
    config = contract.load_potential_flow_experiment()
    fields = contract.field_grid_indices(config)
    starts = contract.trajectory_start_indices(config)
    assert len(fields) == 81
    assert fields[:3] == ((0, 0), (0, 4), (0, 8))
    assert fields[-1] == (32, 32)
    assert len(starts) == 9
    assert starts == (
        (8, 8),
        (8, 16),
        (8, 24),
        (16, 8),
        (16, 16),
        (16, 24),
        (24, 8),
        (24, 16),
        (24, 24),
    )
    assert config["common"]["target_grid_index"] == [16, 24]
    assert tuple(config["common"]["target_grid_index"]) in starts
    refinement = config["study"]["refinement"]
    assert refinement["start_grid_index"] == [8, 24]
    assert refinement["expected_attempts_per_timestep"] == 306
    assert refinement["expected_additional_attempts"] == 612
    assert refinement["adaptive_attempt_count_is_not_predeclared"] is True


def test_source_lock_and_registered_roots_match_mission() -> None:
    config = contract.load_potential_flow_experiment()
    assert config["source"] == {
        "package": "v4_2b_span_controlled_corrective_closeout",
        "source_revision": "6680d648a0dc93d33f1cf34bb81cea69d6a44e80",
        "files_digest": (
            "ce7bbea03c9ac9ea77bad761e371d5abcd96965e7aa55daf76269ee51469be9a"
        ),
        "config_digest": (
            "ca632445469aa024c171fbc9d266ae58aeedf659e3ca3cbca5f16d70db1b6a9d"
        ),
        "registry_digest": (
            "456efd9f9472f8cee6271347e4e13bc750473bc186f752a254c526cc853296f0"
        ),
    }
    mission = json.loads(
        (
            contract.CANONICAL_REPO_ROOT
            / "docs/software/planning/codex/V4_8_COMPLETION/mission.json"
        ).read_text(encoding="utf-8")
    )
    v45 = next(stage for stage in mission["stages"] if stage["id"] == "V4.5")
    assert v45["result_roots"] == list(config["outputs"].values())


def test_contract_digest_count_and_target_mutations_fail_closed(tmp_path: Path) -> None:
    payload = _canonical_payload()
    payload["contract"]["sha256"] = "0" * 64
    with pytest.raises(contract.V4_5ContractError, match="digest"):
        contract.load_potential_flow_experiment(_write_payload(tmp_path, payload))

    payload = _canonical_payload()
    payload["study"]["expected_field_rows"] -= 1
    with pytest.raises(contract.V4_5ContractError, match="field count"):
        contract.load_potential_flow_experiment(_write_payload(tmp_path, payload))

    payload = _canonical_payload()
    payload["common"]["target_grid_index"] = [16, 16]
    with pytest.raises(contract.V4_5ContractError, match="target"):
        contract.load_potential_flow_experiment(_write_payload(tmp_path, payload))


def test_boolean_grid_and_timestep_mutations_fail_closed(tmp_path: Path) -> None:
    payload = _canonical_payload()
    payload["common"]["field_axis_indices"][0] = False
    with pytest.raises(contract.V4_5ContractError, match="booleans"):
        contract.load_potential_flow_experiment(_write_payload(tmp_path, payload))

    payload = _canonical_payload()
    payload["common"]["base_dt"] = 0.02
    with pytest.raises(contract.V4_5ContractError, match="timestep"):
        contract.load_potential_flow_experiment(_write_payload(tmp_path, payload))


def test_structurally_valid_alternate_smoke_is_rejected(tmp_path: Path) -> None:
    payload = _canonical_payload()
    payload["smoke"]["case_ids"] = list(reversed(payload["smoke"]["case_ids"]))
    with pytest.raises(contract.V4_5ContractError, match="selection"):
        contract.load_potential_flow_experiment(_write_payload(tmp_path, payload))


def test_scope_and_oversized_config_fail_closed(tmp_path: Path) -> None:
    config = contract.load_potential_flow_experiment()
    with pytest.raises(contract.V4_5ContractError, match="scope"):
        contract.expected_field_rows(config, "production")

    path = tmp_path / "oversized.json"
    path.write_bytes(b" " * (contract.MAX_CONFIG_BYTES + 1))
    with pytest.raises(contract.V4_5ContractError, match="byte ceiling"):
        contract.load_potential_flow_experiment(path)


def test_loading_config_does_not_create_result_roots() -> None:
    roots = (
        contract.CANONICAL_REPO_ROOT / contract.POTENTIAL_FLOW_SMOKE_ROOT,
        contract.CANONICAL_REPO_ROOT / contract.POTENTIAL_FLOW_STUDY_ROOT,
    )
    before = tuple(path.exists() for path in roots)
    contract.load_potential_flow_experiment()
    assert tuple(path.exists() for path in roots) == before
