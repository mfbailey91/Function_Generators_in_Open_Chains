"""Canonical stored-record controls for V4.5 flow views."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.visualization.v4 import potential_flow as viz

CASE_ID = "asymmetric_fixture"
GRIDS = ((2, 7), (2, 11), (5, 7), (5, 11))
POLICIES = ("q_euclidean", "u_euclidean", "u_covariant_q_control")


def _stored_row(table: Mapping[str, Any], identity: str) -> dict[str, Any]:
    columns = table["columns"]
    return {
        table["identity_column"]: identity,
        **dict(zip(columns, table["rows"][identity], strict=True)),
    }


class _OneShot:
    def __init__(self, values: Sequence[Mapping[str, Any]]) -> None:
        self.values = values
        self.iterated = False

    def __iter__(self) -> Iterator[Mapping[str, Any]]:
        if self.iterated:
            raise AssertionError("canonical stream was iterated more than once")
        self.iterated = True
        yield from self.values


def _rank() -> dict[str, Any]:
    return {
        "shape": [2, 2],
        "rank": 2,
        "required_full_rank": 2,
        "singular_values": [2.0, 1.0],
        "tolerance": 1e-15,
        "full_rank": True,
        "condition_number": 2.0,
    }


def _field(
    mechanism: str,
    grid: tuple[int, int],
    policy_id: str,
) -> dict[str, Any]:
    arm = FROZEN_MECHANISM_IDS.index(mechanism)
    i, j = grid
    status = (
        "covariance_unavailable"
        if mechanism == "fourbar"
        and grid == (2, 11)
        and policy_id == "u_covariant_q_control"
        else "available"
    )
    field_id = f"field-{i}-{j}-{arm}-{policy_id}"
    policy = {
        "policy_id": policy_id,
        "integration_coordinate": "q" if policy_id == "q_euclidean" else "u",
        "status": status,
        "available": status == "available",
        "actuator_rate_status": "available",
        "raw_coordinate_rate": [float(i + arm + 1), float(j - arm + 1)],
        "commanded_coordinate_rate": [float(i + arm + 1), float(j - arm + 1)],
        "raw_u_dot": [float(i + arm + 1), float(j - arm + 1)],
        "commanded_u_dot": [float(i + arm + 1), float(j - arm + 1)],
        "q_dot": [float(i + 1), float(2 * j + arm + 1)],
        "x_dot": [float(i - j + arm), float(i + 2 * j + arm + 1)],
        "applied_scale": 1.0,
        "peak_rate_utilization": float(j + arm),
        "potential_derivative": -float(i + j + arm + 1),
        "predicted_potential_derivative": -float(i + j + arm + 1),
        "descent_identity_residual": 0.0,
        "rank_u_to_q": _rank(),
    }
    if status != "available":
        for key in (
            "raw_coordinate_rate",
            "commanded_coordinate_rate",
            "raw_u_dot",
            "commanded_u_dot",
            "q_dot",
            "x_dot",
        ):
            policy[key] = None
    return {
        "schema_version": "v4.5.potential_flow.run_envelope.v1",
        "record_kind": "field",
        "field_id": field_id,
        "case_id": CASE_ID,
        "mechanism_id": mechanism,
        "sample_id": f"sample-{i}-{j}",
        "potential_id": "phi_q",
        "policy_id": policy_id,
        "spec": {
            "schema_version": "v4.5.potential_flow.field_spec.v1",
            "field_id": field_id,
            "case_id": CASE_ID,
            "mechanism_id": mechanism,
            "arm_id": mechanism,
            "sample_id": f"sample-{i}-{j}",
            "goal_id": "sample-5-11",
            "grid_index": [i, j],
            "target_grid_index": [5, 11],
            "potential_id": "phi_q",
            "policy_id": policy_id,
            "u": [float(i + 10 * arm), float(j - 5 * arm)],
            "q": [float(i), float(j)],
            "x": [float(2 * i), float(3 * j)],
            "q_goal": [5.0, 11.0],
            "x_goal": [10.0, 33.0],
            "source_identity": {
                "source_revision": "source",
                "sample_grid_index": [i, j],
                "target_grid_index": [5, 11],
            },
        },
        "status": status,
        "failure_code": None if status == "available" else "inverse_unavailable",
        "failure_message": (
            None
            if status == "available"
            else "stored unavailable </script><script>not executed</script>"
        ),
        "potential": {
            "potential_id": "phi_q",
            "value": float(i * i + j),
            "gradient_q": [float(i - 5), float(j - 11)],
            "error_vector": [float(i - 5), float(j - 11)],
            "error_norm": float(abs(i - 5) + abs(j - 11)),
            "normalized_error": float(abs(i - 5) + abs(j - 11)),
            "normalization_scale": 1.0,
            "goal_reached": grid == (5, 11),
        },
        "policy": policy,
        "geometry": {
            "j_u_to_q": [[1.0 + arm, 0.0], [0.0, 2.0 + arm]],
            "j_q_to_x": [[1.0, 2.0], [3.0, 4.0]],
            "j_u_to_x": [[1.0 + arm, 2.0], [3.0, 8.0 + 4 * arm]],
            "rank_reports": {
                "u_to_q": _rank(),
                "q_to_x": _rank(),
                "u_to_x": _rank(),
            },
        },
    }


def _summary_payload(
    mechanism: str,
    policy_id: str,
    *,
    n_states: int,
    n_steps: int,
) -> dict[str, Any]:
    arm = FROZEN_MECHANISM_IDS.index(mechanism)
    run_id = f"run-{arm}-{policy_id}"
    return {
        "schema_version": "v4.5.potential_flow.result.v1",
        "spec": {
            "run_id": run_id,
            "mechanism_id": mechanism,
            "arm_id": mechanism,
            "case_id": CASE_ID,
            "start_id": "sample-2-7",
            "goal_id": "sample-5-11",
            "potential_id": "phi_q",
            "policy_id": policy_id,
            "integration_coordinate": ("q" if policy_id == "q_euclidean" else "u"),
            "start_u": [2.0 + arm, 7.0 - arm],
            "start_q": [2.0, 7.0],
            "start_x": [4.0, 21.0],
            "q_goal": [5.0, 11.0],
            "x_goal": [10.0, 33.0],
            "length_scale": 2.0,
            "dt": 0.01,
            "horizon": 1.0,
            "gain": 1.0,
            "source_identity": {
                "sample_grid_index": [2, 7],
                "target_grid_index": [5, 11],
                "run_kind": "primary",
            },
        },
        "run_id": run_id,
        "mechanism_id": mechanism,
        "arm_id": mechanism,
        "case_id": CASE_ID,
        "start_id": "sample-2-7",
        "goal_id": "sample-5-11",
        "potential_id": "phi_q",
        "policy_id": policy_id,
        "integration_coordinate": "q" if policy_id == "q_euclidean" else "u",
        "terminal_code": "success",
        "terminal_message": None,
        "final_t": 1.0,
        "final_u": [5.0 + arm, 11.0 - arm],
        "final_q": [5.0, 11.0],
        "final_x": [10.0, 33.0],
        "completed_steps": n_steps,
        "attempted_steps": n_steps,
        "metrics": {
            "elapsed_policy_time": 1.0,
            "terminal_error": 0.0,
            "normalized_terminal_error": 0.0,
            "initial_potential": 12.5,
            "final_potential": 0.0,
            "potential_decrease": 12.5,
            "path_length_u": 5.0 + arm,
            "path_length_q": 5.0,
            "path_length_x": 13.5,
            "peak_rate_utilization": 2.0 + arm,
            "potential_increase_count": 0,
            "max_coordinate_realization_residual": 0.0,
        },
        "retained_state_records": n_states,
        "retained_step_records": n_steps,
    }


def _trajectory_records(
    mechanism: str,
    policy_id: str,
    *,
    n_states: int = 5,
) -> list[dict[str, Any]]:
    n_steps = max(0, n_states - 1)
    summary = _summary_payload(
        mechanism,
        policy_id,
        n_states=n_states,
        n_steps=n_steps,
    )
    run_id = str(summary["run_id"])
    arm = FROZEN_MECHANISM_IDS.index(mechanism)

    def envelope(kind: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "schema_version": "v4.5.potential_flow.trajectory_record.v1",
            "record_kind": kind,
            "run_id": run_id,
            "case_id": CASE_ID,
            "mechanism_id": mechanism,
            "potential_id": "phi_q",
            "policy_id": policy_id,
            "run_kind": "primary",
            "dt": 0.01,
            "payload": dict(payload),
        }

    records = [envelope("attempt_summary", summary)]
    for index in range(n_states):
        fraction = 0.0 if n_states == 1 else index / (n_states - 1)
        records.append(
            envelope(
                "state",
                {
                    "schema_version": "v4.5.potential_flow.state.v1",
                    "index": index,
                    "t": fraction,
                    "u": [
                        2.0 + arm + 3.0 * fraction,
                        7.0 - arm + 4.0 * fraction,
                    ],
                    "q": [2.0 + 3.0 * fraction, 7.0 + 4.0 * fraction],
                    "x": [4.0 + 6.0 * fraction, 21.0 + 12.0 * fraction],
                    "potential": {
                        "value": (1.0 - fraction) ** 2,
                        "error_norm": 1.0 - fraction,
                    },
                    "coordinate_realization_residual": 0.0,
                },
            )
        )
    for index in range(n_steps):
        records.append(
            envelope(
                "step",
                {
                    "schema_version": "v4.5.potential_flow.step.v1",
                    "index": index,
                    "t": index * 0.01,
                    "u": [2.0 + arm, 7.0 - arm],
                    "q": [2.0, 7.0],
                    "x": [4.0, 21.0],
                    "potential": {"value": 1.0},
                    "policy": {
                        "policy_id": policy_id,
                        "status": "available",
                        "raw_u_dot": [1.0 + arm, 2.0 + arm],
                        "q_dot": [1.0, 2.0],
                        "x_dot": [3.0, 4.0],
                    },
                    "rank_reports": {
                        "u_to_q": _rank(),
                        "q_to_x": _rank(),
                        "u_to_x": _rank(),
                    },
                },
            )
        )
    records.append(
        envelope(
            "terminal_event",
            {
                "code": "success",
                "time": 1.0,
                "message": None,
                "accepted_u": [5.0 + arm, 11.0 - arm],
                "accepted_q": [5.0, 11.0],
                "attempted_u": None,
                "attempted_q": None,
                "policy_status": None,
                "detail": {},
            },
        )
    )
    return records


def _retag_field(
    mechanism: str,
    grid: tuple[int, int],
    policy_id: str,
    potential_id: str,
) -> dict[str, Any]:
    row = copy.deepcopy(_field(mechanism, grid, policy_id))
    field_id = f"field-{grid[0]}-{grid[1]}-{mechanism}-{potential_id}-{policy_id}"
    row["field_id"] = field_id
    row["potential_id"] = potential_id
    row["spec"]["field_id"] = field_id
    row["spec"]["potential_id"] = potential_id
    row["potential"]["potential_id"] = potential_id
    return row


def _retag_trajectory_records(
    mechanism: str,
    grid: tuple[int, int],
    potential_id: str,
    policy_id: str,
    *,
    run_kind: str,
    dt: float,
    n_states: int,
) -> list[dict[str, Any]]:
    records = copy.deepcopy(
        _trajectory_records(mechanism, policy_id, n_states=n_states)
    )
    run_id = (
        f"run-{grid[0]}-{grid[1]}-{mechanism}-{potential_id}-{policy_id}-"
        f"{run_kind}-{dt:.4f}"
    )
    start_id = f"sample-{grid[0]}-{grid[1]}"
    for record in records:
        record["run_id"] = run_id
        record["potential_id"] = potential_id
        record["run_kind"] = run_kind
        record["dt"] = dt
        if record["record_kind"] != "attempt_summary":
            continue
        summary = record["payload"]
        summary["run_id"] = run_id
        summary["start_id"] = start_id
        summary["potential_id"] = potential_id
        spec = summary["spec"]
        spec["run_id"] = run_id
        spec["start_id"] = start_id
        spec["potential_id"] = potential_id
        spec["dt"] = dt
        spec["source_identity"]["sample_grid_index"] = list(grid)
        spec["source_identity"]["run_kind"] = run_kind
    return records


@pytest.fixture(scope="module")
def canonical_records():
    fields = [
        _field(mechanism, grid, policy_id)
        for grid in GRIDS
        for policy_id in POLICIES
        for mechanism in FROZEN_MECHANISM_IDS
    ]
    trajectories: list[dict[str, Any]] = []
    for policy_id in POLICIES:
        for mechanism in FROZEN_MECHANISM_IDS:
            trajectories.extend(
                _trajectory_records(
                    mechanism,
                    policy_id,
                    n_states=(101 if policy_id == "q_euclidean" else 5),
                )
            )
    refinement = [
        {
            "schema_version": "v4.5.potential_flow.refinement.v1",
            "case_id": CASE_ID,
            "mechanism_id": mechanism,
            "start_id": "sample-2-7",
            "potential_id": "phi_q",
            "policy_id": policy_id,
            "dt": [0.01, 0.005, 0.0025],
            "terminal_codes": ["success", "success", "success"],
            "endpoint_q_coarse_half": 1e-3,
            "endpoint_q_half_quarter": 5e-4,
            "endpoint_x_normalized_coarse_half": 8e-4,
            "endpoint_x_normalized_half_quarter": 4e-4,
            "classification": "converged",
        }
        for mechanism in FROZEN_MECHANISM_IDS
        for policy_id in POLICIES
    ]
    return fields, trajectories, refinement


@pytest.fixture(scope="module")
def case_payload(canonical_records):
    fields, trajectories, refinement = canonical_records
    return viz.build_case_view_payload(
        CASE_ID,
        _OneShot(fields),
        _OneShot(trajectories),
        refinement_records=_OneShot(refinement),
    )


def test_asymmetric_status_grid_is_not_transposed(case_payload) -> None:
    view = case_payload["chunks"]["fields"]["views"]["status_maps"][
        "phi_q|u_covariant_q_control"
    ]
    assert view["axis_i_x"] == [2, 5]
    assert view["axis_j_y"] == [7, 11]
    assert view["orientation"] == (
        "grid_index [i,j] maps to x=i,y=j; matrix[row_j][column_i]"
    )
    matrix = view["status_matrix_by_mechanism"]["fourbar"]
    ids = view["field_id_matrix_by_mechanism"]["fourbar"]
    assert matrix[1][0] == "covariance_unavailable"  # grid (i=2, j=11)
    assert matrix[0][1] == "available"  # grid (i=5, j=7)
    assert ids[1][0] == "field-2-11-0-u_covariant_q_control"
    assert ids[0][1] == "field-5-7-0-u_covariant_q_control"
    assert "grid i is x and grid j is y" in viz.status_view_svg(view)


def test_true_scale_is_shared_and_direction_view_is_separate(case_payload) -> None:
    field_chunk = case_payload["chunks"]["fields"]
    view = field_chunk["views"]["vector_fields"]["phi_q|q_euclidean|q"]
    assert view["true_scale"]["shared_across_mechanisms"] == list(FROZEN_MECHANISM_IDS)
    assert "one shared arrow conversion" in view["true_scale"]["label"]
    assert "does not encode magnitude" in view["direction_only"]["label"]
    conversion = view["true_scale"]["arrow_conversion_plot_units_per_rate_unit"]
    assert view["cell_columns"] == [
        "field_id",
        "mechanism_id",
        "position",
        "true_scale_display_delta",
        "direction_only_display_delta",
        "direction_status",
    ]
    records = field_chunk["records"]
    cells = []
    for cell in view["cells"]:
        row = _stored_row(records, cell[0])
        if row["grid_index"] == [2, 7]:
            cells.append((cell, row))
    assert len(cells) == 3
    for cell, row in cells:
        raw = row["policy"]["q_dot"]
        delta = cell[3]
        assert delta == pytest.approx([conversion * raw[0], conversion * raw[1]])
    direction_lengths = [
        sum(value * value for value in cell[4]) ** 0.5 for cell, _row in cells
    ]
    assert direction_lengths == pytest.approx(
        [view["direction_only"]["fixed_display_length"]] * 3
    )
    true_svg = viz.vector_field_svg(view)
    direction_svg = viz.vector_field_svg(view, direction_only=True)
    assert "true-scale raw field" in true_svg
    assert "direction-only" in direction_svg


def test_trajectory_projection_is_one_pass_bounded_and_common_axis(
    case_payload,
) -> None:
    trajectory_chunk = case_payload["chunks"]["trajectories"]
    records = trajectory_chunk["records"]
    trajectories = {run_id: _stored_row(records, run_id) for run_id in records["rows"]}
    assert len(trajectories) == 9
    for run in trajectories.values():
        assert len(run["display_points"]) <= viz.MAX_TRAJECTORY_POINTS
        assert run["display_points"][0][0] == 0
        assert run["display_points"][-1][0] == (run["retained_state_records"] - 1)
        assert len(run["canonical_flattened_records_sha256"]) == 64
        assert {sample[0] for sample in run["command_samples"]}.issubset(
            {0, run["retained_step_records"] - 1}
        )
    view = next(
        item
        for item in trajectory_chunk["views"]["trajectories"].values()
        if item["policy_id"] == "q_euclidean"
    )
    assert view["axes_shared_across_mechanisms"] == list(FROZEN_MECHANISM_IDS)
    assert set(view["traces"]) == set(FROZEN_MECHANISM_IDS)
    assert set(view["common_axes"]) == {"U", "Q", "X"}
    for coordinate in ("u", "q", "x"):
        svg = viz.trajectory_svg(
            view,
            coordinate=coordinate,
            trajectory_records=records,
        )
        assert f"common-axis {coordinate.upper()} trajectories" in svg


def test_coordinate_and_refinement_views_preserve_canonical_outcomes(
    case_payload,
) -> None:
    views = case_payload["chunks"]["trajectories"]["views"]
    coordinate = views["coordinate_controls"]
    assert len(coordinate) == 3
    assert {row["mechanism_id"] for row in coordinate} == set(FROZEN_MECHANISM_IDS)
    assert all(row["terminal_codes"] == ["success", "success"] for row in coordinate)
    assert all(row["endpoint_q_discrepancy"] == 0.0 for row in coordinate)
    refinement = views["refinement"]
    assert len(refinement["records"]) == 9
    assert {row["classification"] for row in refinement["records"]} == {"converged"}
    assert all(
        len(row["canonical_record_sha256"]) == 64 for row in refinement["records"]
    )


def test_refinement_view_keeps_fixed_and_adaptive_records_at_one_start(
    canonical_records,
) -> None:
    _, _, refinement = canonical_records
    fixed = refinement[0]
    adaptive = {
        **fixed,
        "schema_version": "v4.5.potential_flow.adaptive_refinement.v1",
        "record_kind": "refinement_assessment",
    }
    view = viz._build_refinement_view([fixed, adaptive], case_id=CASE_ID)
    assert len(view["records"]) == 2
    assert view == viz._build_refinement_view([adaptive, fixed], case_id=CASE_ID)
    with pytest.raises(viz.PotentialFlowVisualizationError, match="duplicate"):
        viz._build_refinement_view([fixed, fixed], case_id=CASE_ID)


def _canonical_maps(canonical_records):
    fields, trajectories, refinement = canonical_records
    fields_by_id = {str(row["field_id"]): row for row in fields}
    runs_by_id: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for record in trajectories:
        runs_by_id[str(record["run_id"])].append(record)
    return fields_by_id, dict(runs_by_id), refinement


def test_independent_view_verifier_rejects_fake_payload_and_source(
    case_payload,
    canonical_records,
) -> None:
    fields, runs, refinement = _canonical_maps(canonical_records)
    summary = viz.verify_potential_flow_view_payload(
        case_payload,
        canonical_fields_by_id=fields,
        canonical_runs_by_id=runs,
        canonical_refinements=refinement,
    )
    assert summary == {
        "n_fields": 36,
        "n_runs": 9,
        "n_inspector_selections": 12,
    }

    fake_payload = copy.deepcopy(case_payload)
    first_view = next(
        iter(fake_payload["chunks"]["fields"]["views"]["vector_fields"].values())
    )
    first_view["cells"][0][3][0] += 99.0
    with pytest.raises(viz.PotentialFlowVisualizationError, match="differs"):
        viz.verify_potential_flow_view_payload(
            fake_payload,
            canonical_fields_by_id=fields,
            canonical_runs_by_id=runs,
            canonical_refinements=refinement,
        )

    fake_source = copy.deepcopy(fields)
    first_id = next(iter(fake_source))
    fake_source[first_id]["status"] = "snapshot_invalid"
    with pytest.raises(viz.PotentialFlowVisualizationError, match="differs"):
        viz.verify_potential_flow_view_payload(
            case_payload,
            canonical_fields_by_id=fake_source,
            canonical_runs_by_id=runs,
            canonical_refinements=refinement,
        )


def test_offline_inspector_javascript_only_dereferences_stored_ids(
    tmp_path: Path,
    case_payload,
) -> None:
    javascript = viz.potential_flow_view_assets()["views/assets/potential_flow.js"]
    assert "Math." not in javascript
    assert ".reduce(" not in javascript
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js required to execute offline inspector JavaScript")
    harness = """
const assert=require('node:assert/strict');
const DATA=PAYLOAD;
const inspector=DATA.inspector.inspector;
const selected=V45PotentialFlow.selectStoredPacket(
  DATA,inspector.default_selection_id);
assert.equal(selected.selection_id,inspector.default_selection_id);
assert.deepEqual(Object.keys(selected.arms),inspector.mechanism_ids);
for(const mechanism of inspector.mechanism_ids){
  const arm=selected.arms[mechanism];
  assert.equal(arm.field.field_id,arm.field_id);
  assert.equal(arm.field.canonical_record_sha256.length,64);
  for(const run of arm.trajectories){
    assert.ok(arm.run_ids.includes(run.run_id));
    assert.equal(run.canonical_flattened_records_sha256.length,64);
  }
}
const fake=JSON.parse(JSON.stringify(DATA));
fake.inspector.inspector.selections[inspector.default_selection_id]
  .field_ids_by_mechanism.fourbar='fabricated-field';
assert.throws(()=>V45PotentialFlow.selectStoredPacket(
  fake,inspector.default_selection_id),/missing stored field/);
console.log('stored-only three-arm inspector passed');
"""
    script = tmp_path / "flow-inspector.js"
    script.write_text(
        "const PAYLOAD="
        + json.dumps(case_payload["chunks"])
        + ";\n"
        + javascript
        + "\n"
        + harness,
        encoding="utf-8",
    )
    completed = subprocess.run(
        [node, str(script)], capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stderr
    assert "stored-only three-arm inspector passed" in completed.stdout


def test_case_html_is_inert_and_view_shard_topology_is_exact(case_payload) -> None:
    page = viz.case_view_html(case_payload)
    assert "stored unavailable </script>" not in page
    assert "not executed" not in page
    assert "True-scale raw field" in page
    assert "Direction-only normalized view" in page
    assert "Common-axis U/Q/X trajectories" in page
    assert '<script id="potential-flow-catalog" type="application/json">' in page
    assert len(page.encode("utf-8")) < 5_000_000
    study_page = viz.case_view_html(case_payload, scope="study")
    assert 'aria-label="Mechanism legend"' in study_page
    assert "Identity on shared Q" in study_page
    assert "· Direction-only normalized view</figcaption>" in study_page
    assert "shared arrow conversion</text>" not in study_page
    assert "arrow length does not encode magnitude</text>" not in study_page

    config = {"smoke": {"case_ids": [CASE_ID]}}
    expected_paths = {
        "view::asset::css": "views/assets/potential_flow.css",
        "view::asset::js": "views/assets/potential_flow.js",
        "view::index": "views/index.html",
        f"view::case::{CASE_ID}::fields": f"views/cases/{CASE_ID}/fields.json",
        f"view::case::{CASE_ID}::trajectories": (
            f"views/cases/{CASE_ID}/trajectories.json"
        ),
        f"view::case::{CASE_ID}::inspector": (f"views/cases/{CASE_ID}/inspector.json"),
        f"view::case::{CASE_ID}::html": f"views/cases/{CASE_ID}/index.html",
    }
    assert viz.potential_flow_view_shard_paths(config, scope="smoke") == expected_paths
    shards = viz.build_potential_flow_view_shards(
        config,
        scope="smoke",
        case_payloads={CASE_ID: case_payload},
    )
    assert set(shards) == set(expected_paths)
    for name in ("fields", "trajectories", "inspector"):
        assert shards[f"view::case::{CASE_ID}::{name}"][0] == "json"
    assert shards[f"view::case::{CASE_ID}::html"][0] == "text"


def test_case_chunks_are_independently_bounded_and_catalog_bound(
    case_payload,
) -> None:
    catalog = case_payload["catalog"]
    for name, chunk in case_payload["chunks"].items():
        encoded = viz.strict_json(chunk, indent=None).encode("utf-8")
        assert len(encoded) <= viz.MAX_CASE_PAYLOAD_BYTES
        assert catalog["chunk_sha256"][name] == viz._digest(chunk)

    oversized = copy.deepcopy(case_payload["chunks"]["fields"])
    oversized["padding"] = "x" * viz.MAX_CASE_PAYLOAD_BYTES
    with pytest.raises(viz.PotentialFlowVisualizationError, match="chunk ceiling"):
        viz.assemble_case_view_payload(
            CASE_ID,
            field_payload=oversized,
            trajectory_payload=case_payload["chunks"]["trajectories"],
            inspector_payload=case_payload["chunks"]["inspector"],
        )


def test_worst_case_adaptive_bank_retains_summaries_without_sampled_paths() -> None:
    grids = tuple((i, j) for i in (8, 16, 24) for j in (8, 16, 24))
    potentials = ("phi_q", "phi_x")
    fields = [
        _retag_field(mechanism, grid, policy_id, potential_id)
        for grid in grids
        for potential_id in potentials
        for policy_id in POLICIES
        for mechanism in FROZEN_MECHANISM_IDS
    ]
    trajectories: list[dict[str, Any]] = []
    for grid in grids:
        for potential_id in potentials:
            for policy_id in POLICIES:
                for mechanism in FROZEN_MECHANISM_IDS:
                    trajectories.extend(
                        _retag_trajectory_records(
                            mechanism,
                            grid,
                            potential_id,
                            policy_id,
                            run_kind="primary",
                            dt=0.01,
                            n_states=49,
                        )
                    )
                    for dt in (0.005, 0.0025):
                        trajectories.extend(
                            _retag_trajectory_records(
                                mechanism,
                                grid,
                                potential_id,
                                policy_id,
                                run_kind="adaptive_refinement",
                                dt=dt,
                                n_states=5,
                            )
                        )
    retained_grid = (8, 24)
    for potential_id in potentials:
        for policy_id in POLICIES:
            for mechanism in FROZEN_MECHANISM_IDS:
                for dt in (0.005, 0.0025):
                    trajectories.extend(
                        _retag_trajectory_records(
                            mechanism,
                            retained_grid,
                            potential_id,
                            policy_id,
                            run_kind="retained_refinement",
                            dt=dt,
                            n_states=49,
                        )
                    )

    payload = viz.build_case_view_payload(
        CASE_ID,
        _OneShot(fields),
        _OneShot(trajectories),
    )
    trajectory_chunk = payload["chunks"]["trajectories"]
    records = trajectory_chunk["records"]
    assert len(records["rows"]) == 522
    projections = {
        _stored_row(records, run_id)["run_kind"]: _stored_row(records, run_id)[
            "display_projection"
        ]
        for run_id in records["rows"]
    }
    assert projections == {
        "primary": "sampled_path",
        "retained_refinement": "sampled_path",
        "adaptive_refinement": "summary_only",
    }
    adaptive = [
        _stored_row(records, run_id)
        for run_id in records["rows"]
        if _stored_row(records, run_id)["run_kind"] == "adaptive_refinement"
    ]
    assert len(adaptive) == 324
    assert all(row["display_points"] == [] for row in adaptive)
    assert all(row["command_samples"] == [] for row in adaptive)
    assert all(len(row["canonical_flattened_records_sha256"]) == 64 for row in adaptive)
    assert all(
        view["run_kind"] != "adaptive_refinement"
        for view in trajectory_chunk["views"]["trajectories"].values()
    )
    encoded = viz.strict_json(trajectory_chunk, indent=None).encode("utf-8")
    assert len(encoded) <= viz.MAX_CASE_PAYLOAD_BYTES


def test_inspector_refuses_incomplete_three_arm_field_selection() -> None:
    fields = [
        _field(mechanism, (2, 7), "q_euclidean")
        for mechanism in FROZEN_MECHANISM_IDS[:-1]
    ]
    with pytest.raises(viz.PotentialFlowVisualizationError, match="three-arm"):
        viz.build_case_view_payload(CASE_ID, fields, ())
