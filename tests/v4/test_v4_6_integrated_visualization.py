"""Stored-only V4.6 integrated view and inspector controls."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.integrated_application import (
    ArmTaskEnvelope,
    IntegratedAttempt,
    IntegratedCaseEvaluator,
)
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.integrated_planning import (
    build_integrated_planning_lattice,
)
from inequality_mechanisms.experiments.v4.integrated_transport import (
    IntegratedTaskShard,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import (
    arms_for_realized,
)
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.visualization.v4 import integrated_application as viz


def _source() -> dict[str, str]:
    return {
        "scope": "smoke",
        "mission_id": "v4_8_completion_drive",
        "source_git_revision": "c" * 40,
        "config_digest": "b" * 64,
        "bank_digest": "a" * 64,
        "task_digest": "d" * 64,
        "campaign_id": "v4_6_integrated_application_smoke",
        "calibration_sha256": "e" * 64,
        "raw_shard_sha256": "f" * 64,
    }


def _asymmetric_failure(
    envelopes: tuple[ArmTaskEnvelope, ...],
) -> tuple[ArmTaskEnvelope, ...]:
    output: list[ArmTaskEnvelope] = []
    for envelope in envelopes:
        if envelope.attempts[0].key.arm_id != "fourbar":
            output.append(envelope)
            continue
        attempts: list[IntegratedAttempt] = []
        for attempt in envelope.attempts:
            if (
                attempt.key.column_id == "planning"
                and attempt.key.policy_id == "dijkstra"
            ):
                attempts.append(
                    IntegratedAttempt(
                        attempt.key,
                        "unsolved",
                        {
                            "objective_cost": None,
                            "failure_message": (
                                "fixture failure </script><script>must stay "
                                "inert</script>"
                            ),
                        },
                    )
                )
            else:
                attempts.append(attempt)
        output.append(replace(envelope, attempts=tuple(attempts)))
    return tuple(output)


def _max_sampled_flow_paths(
    envelopes: tuple[ArmTaskEnvelope, ...],
) -> tuple[ArmTaskEnvelope, ...]:
    output: list[ArmTaskEnvelope] = []
    for envelope in envelopes:
        attempts: list[IntegratedAttempt] = []
        for attempt in envelope.attempts:
            if attempt.key.column_id != "flow":
                attempts.append(attempt)
                continue
            result = copy.deepcopy(attempt.result)
            specification = result["spec"]
            starts = {name: specification[f"start_{name}"] for name in ("u", "q", "x")}
            finals = {name: result[f"final_{name}"] for name in ("u", "q", "x")}
            template = copy.deepcopy(result["states"][0])
            states: list[dict[str, Any]] = []
            for index in range(viz.MAX_TRAJECTORY_POINTS):
                fraction = index / (viz.MAX_TRAJECTORY_POINTS - 1)
                state = copy.deepcopy(template)
                state["index"] = index
                state["t"] = fraction * float(result["final_t"])
                for coordinate in ("u", "q", "x"):
                    state[coordinate] = [
                        float(start + fraction * (final - start))
                        for start, final in zip(
                            starts[coordinate], finals[coordinate], strict=True
                        )
                    ]
                states.append(state)
            result["states"] = states
            attempts.append(IntegratedAttempt(attempt.key, attempt.status, result))
        output.append(replace(envelope, attempts=tuple(attempts)))
    return tuple(output)


@pytest.fixture(scope="module")
def retained_block() -> dict[str, Any]:
    case = realize_mounted_cases(load_frozen_v3_6d_registry())[0]
    arms = arms_for_realized(case, L1=1.0, L2=1.0)
    fk = Planar2R()
    start_q, goal_q = [-0.21, 0.11], [-0.24, 0.17]
    row = {
        "task_id": "fixture_001",
        "bank_id": "neutral",
        "weight": 1.0 / 64,
        "q_start": start_q,
        "q_goal": goal_q,
        "x_start": fk.forward(start_q).tolist(),
        "x_goal": fk.forward(goal_q).tolist(),
        "direction": [0.0, 1.0],
        "path_id": "axis_y",
        "length_scale": 2.0,
        "required_q_domain": {"lower": [-0.35, 0.06], "upper": [-0.14, 0.24]},
    }
    task = IntegratedMotionTask.from_bank_row(row)
    lattice = build_integrated_planning_lattice(
        arms, task.domain, n=5, edge_n_samples=8
    )
    evaluator = IntegratedCaseEvaluator(
        case.case.case_id,
        arms,
        lattice,
        "a" * 64,
        "b" * 64,
        flow_dt=1.0,
        tracking_dt=0.25,
    )
    envelopes = _asymmetric_failure(
        tuple(evaluator.evaluate(row, include_step_records=True))
    )
    shard = IntegratedTaskShard(
        case.case.case_id,
        "neutral",
        0,
        ("fixture_001",),
    )
    source = _source()
    payload = viz.build_integrated_application_block_view(
        shard,
        task_rows=(row,),
        envelopes=envelopes,
        source_identity=source,
    )
    return {
        "row": row,
        "shard": shard,
        "source": source,
        "envelopes": envelopes,
        "payload": payload,
    }


def test_view_retains_exact_three_arm_matrix_failure_and_witness(
    retained_block,
) -> None:
    payload = retained_block["payload"]
    assert payload["declared_inventory"]["n_trials"] == 21
    assert payload["declared_inventory"]["n_direct_references"] == 3
    assert len(payload["records"]) == 24
    assert payload["source_identity"] == retained_block["source"]
    task = payload["tasks"]["fixture_001"]
    witness = task["physical_witness"]
    assert witness["q_start"] == retained_block["row"]["q_start"]
    assert witness["q_goal"] == retained_block["row"]["q_goal"]
    assert "observed terminals" in witness["distinction"]

    selection = payload["inspector"]["selections"]["fixture_001::planning::dijkstra"]
    failed_id = selection["record_ids_by_arm"]["fourbar"]
    failed = payload["records"][failed_id]
    assert failed["status"] == "unsolved"
    assert failed["observed_terminal"] == {
        "kind": "not_reached",
        "q": None,
        "x": None,
    }
    view = payload["trajectory_views"][selection["view_id"]]
    assert set(view["traces"]) == set(FROZEN_MECHANISM_IDS)
    assert view["traces"]["fourbar"]["sample_indices"] == []
    for coordinate in ("U", "Q", "X"):
        scale = view["coordinate_scales"][coordinate]
        assert scale["eligible_arm_ids"] == list(FROZEN_MECHANISM_IDS)
        assert scale["scale_source_record_ids"] == [
            selection["record_ids_by_arm"][arm] for arm in FROZEN_MECHANISM_IDS
        ]
    strict_json(payload)


def test_asymmetric_coordinate_order_and_common_scale_are_not_transposed(
    retained_block,
) -> None:
    payload = retained_block["payload"]
    selection = payload["inspector"]["selections"][
        "fixture_001::planning_reference::direct_output_linear"
    ]
    view = payload["trajectory_views"][selection["view_id"]]
    arm_id = "span_matched_gearbox"
    envelope = next(
        item
        for item in retained_block["envelopes"]
        if item.attempts[0].key.arm_id == arm_id
    )
    canonical_q = envelope.direct_reference["trajectory"]["q"]
    q_trace = view["traces"][arm_id]["coordinates"]["Q"]
    assert q_trace["raw_points"] == canonical_q
    assert q_trace["raw_points"][0] == pytest.approx(
        retained_block["row"]["q_start"], abs=1e-15
    )
    assert q_trace["raw_points"][0] != list(reversed(retained_block["row"]["q_start"]))
    expected_display = [
        viz._display(point, view["coordinate_scales"]["Q"]["true_scale_axes"])
        for point in canonical_q
    ]
    assert q_trace["true_scale_display_points"] == expected_display
    assert view["coordinate_scales"]["Q"]["shared_normalization_divisor"] == max(
        view["coordinate_scales"]["Q"]["full_path_lengths"].values()
    )
    bounds = view["coordinate_scales"]["Q"]["full_recorded_bounds_by_arm"][arm_id]
    assert bounds["x"] == [
        min(point[0] for point in canonical_q),
        max(point[0] for point in canonical_q),
    ]
    assert bounds["y"] == [
        min(point[1] for point in canonical_q),
        max(point[1] for point in canonical_q),
    ]


def test_strict_rebuild_rejects_stale_payload_omission_and_false_source(
    retained_block,
) -> None:
    context = {
        "shard": retained_block["shard"],
        "task_rows": (retained_block["row"],),
        "envelopes": retained_block["envelopes"],
        "source_identity": retained_block["source"],
    }
    assert viz.verify_integrated_application_block_view(
        retained_block["payload"], **context
    ) == {
        "n_tasks": 1,
        "n_trials": 21,
        "n_records": 24,
        "n_selections": 8,
    }

    stale = copy.deepcopy(retained_block["payload"])
    first_record = next(iter(stale["records"]))
    stale["records"][first_record]["status"] = "fabricated_success"
    with pytest.raises(viz.IntegratedApplicationVisualizationError, match="differs"):
        viz.verify_integrated_application_block_view(stale, **context)

    omitted = copy.deepcopy(retained_block["payload"])
    omitted["records"].pop(first_record)
    with pytest.raises(viz.IntegratedApplicationVisualizationError, match="differs"):
        viz.verify_integrated_application_block_view(omitted, **context)

    false_source = {**retained_block["source"], "raw_shard_sha256": "0" * 64}
    with pytest.raises(viz.IntegratedApplicationVisualizationError, match="differs"):
        viz.verify_integrated_application_block_view(
            retained_block["payload"],
            **{**context, "source_identity": false_source},
        )


def test_changed_direct_witness_and_nonfinite_canonical_value_fail_closed(
    retained_block,
) -> None:
    envelopes = list(retained_block["envelopes"])
    direct = copy.deepcopy(envelopes[0].direct_reference)
    direct["trajectory"]["x"][0][0] += 0.01
    envelopes[0] = replace(envelopes[0], direct_reference=direct)
    with pytest.raises(
        viz.IntegratedApplicationVisualizationError,
        match="direct reference differs",
    ):
        viz.build_integrated_application_block_view(
            retained_block["shard"],
            task_rows=(retained_block["row"],),
            envelopes=envelopes,
            source_identity=retained_block["source"],
        )

    envelopes = list(retained_block["envelopes"])
    target = envelopes[1]
    attempts = list(target.attempts)
    force_index = next(
        index
        for index, attempt in enumerate(attempts)
        if attempt.key.column_id == "force"
    )
    force = copy.deepcopy(attempts[force_index].result)
    force["unit_force_peak_effort_utilization"] = float("nan")
    attempts[force_index] = IntegratedAttempt(
        attempts[force_index].key,
        attempts[force_index].status,
        force,
    )
    envelopes[1] = replace(target, attempts=tuple(attempts))
    with pytest.raises(ValueError, match="finite"):
        viz.build_integrated_application_block_view(
            retained_block["shard"],
            task_rows=(retained_block["row"],),
            envelopes=envelopes,
            source_identity=retained_block["source"],
        )


def test_offline_inspector_only_dereferences_stored_packets(
    tmp_path: Path, retained_block
) -> None:
    javascript = viz.integrated_application_view_assets()[
        "views/assets/integrated_application.js"
    ]
    assert "Math." not in javascript
    assert ".reduce(" not in javascript
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js required for the offline inspector control")
    script = tmp_path / "integrated-inspector.js"
    script.write_text(
        "const PAYLOAD="
        + json.dumps(retained_block["payload"])
        + ";\n"
        + javascript
        + r"""
const assert=require('node:assert/strict');
const selection=PAYLOAD.inspector.default_selection_id;
const arm=PAYLOAD.inspector.arm_ids[0];
const packet=V46Integrated.selectStoredPacket(PAYLOAD,selection,arm);
assert.equal(packet.selection_id,selection);
assert.equal(packet.arm_id,arm);
assert.equal(packet.selected_record.source_record_sha256.length,64);
assert.equal(packet.linked_planning_record.source_record_sha256.length,64);
assert.equal(packet.physical_witness.task_id,'fixture_001');
assert.deepEqual(Object.keys(packet.three_arm_records),PAYLOAD.inspector.arm_ids);
assert.deepEqual(Object.keys(packet.three_arm_linked_planning_records),
  PAYLOAD.inspector.arm_ids);
for(const candidateArm of PAYLOAD.inspector.arm_ids){
  assert.deepEqual(
    Object.keys(packet.three_arm_linked_planning_records[candidateArm]),
    ['dijkstra','astar','direct_output_linear']);
}
const fake=JSON.parse(JSON.stringify(PAYLOAD));
fake.inspector.selections[selection].record_ids_by_arm[arm]='fabricated-record';
assert.throws(()=>V46Integrated.selectStoredPacket(fake,selection,arm),
  /missing stored record/);
console.log('stored-only integrated inspector passed');
""",
        encoding="utf-8",
    )
    completed = subprocess.run(
        [node, str(script)], capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stderr
    assert "stored-only integrated inspector passed" in completed.stdout


def test_html_is_inert_payload_is_bounded_and_topology_matches_raw_blocks(
    retained_block,
) -> None:
    payload = retained_block["payload"]
    page = viz.integrated_application_block_html(payload)
    assert "fixture failure </script>" not in page
    assert '<script id="integrated-catalog" type="application/json">' in page
    assert "Separately normalized trajectory view" in page
    assert "Linked planning, witness, and diagnostic packet" in page
    encoded = strict_json(payload, indent=None).encode("utf-8")
    assert len(encoded) <= viz.MAX_VIEW_PAYLOAD_BYTES / 8

    case_ids = [f"span_j1_{95 + index:03d}_j2_145" for index in range(17)]
    bank = {
        "geometry": {"case_ids": case_ids},
        "banks": [
            {
                "bank_id": bank_id,
                "tasks": [{"task_id": f"{bank_id}_{index:03d}"} for index in range(64)],
            }
            for bank_id in ("neutral", "application")
        ],
    }
    paths = viz.integrated_application_view_shard_paths(bank, scope="smoke")
    assert len(paths) == 15
    assert paths["view::asset::css"] == "views/assets/integrated_application.css"
    first_case = sorted(case_ids)[0]
    prefix = f"view::case::{first_case}::bank::neutral::block::00"
    assert paths[f"{prefix}::payload"] == (
        f"views/cases/{first_case}/neutral/00/payload.json"
    )
    assert paths[f"{prefix}::html"] == (
        f"views/cases/{first_case}/neutral/00/index.html"
    )
    index = viz.integrated_application_view_index(bank, scope="smoke")
    assert index.count("<li>") == 6
    assert "V4.6 canonical integrated views" in index


def test_study_page_adds_unclipped_layout_and_legend_without_changing_smoke(
    retained_block,
) -> None:
    smoke_payload = retained_block["payload"]
    smoke_page = viz.integrated_application_block_html(smoke_payload)
    assert smoke_page.count('viewBox="0 0 360 360"') == 3
    assert "plot-legend" not in smoke_page

    study_payload = copy.deepcopy(smoke_payload)
    study_payload["source_identity"]["scope"] = "study"
    study_page = viz.integrated_application_block_html(study_payload)
    assert study_page.count('viewBox="-48 0 456 360"') == 3
    assert 'viewBox="0 0 360 360"' not in study_page
    assert 'aria-label="Trajectory arm legend"' in study_page
    assert "Trajectory arms" in study_page
    for arm_id, color in viz._ARM_COLORS.items():
        assert f"<code>{arm_id}</code>" in study_page
        assert f"border-top:3px solid {color}" in study_page

    nonstudy_payload = copy.deepcopy(smoke_payload)
    nonstudy_payload["source_identity"]["scope"] = "study_preview"
    assert (
        viz.integrated_application_block_html(nonstudy_payload).count(
            'viewBox="0 0 360 360"'
        )
        == 3
    )

    assets = viz.integrated_application_view_assets()
    css = assets["views/assets/integrated_application.css"].encode("utf-8")
    javascript = assets["views/assets/integrated_application.js"].encode("utf-8")
    assert hashlib.sha256(css).hexdigest() == (
        "f7928728d1aa074773dbf04d7fa914943b03ef67d6f2b8199151b33d321c09a3"
    )
    assert hashlib.sha256(javascript).hexdigest() == (
        "7e0af440b37e34c2a12b2c5ee21840e34072e4652a38e74cb7fbde7ffd5ff4a4"
    )
    decoded_javascript = javascript.decode("utf-8")
    assert 'appendStoredText(target,"37","318",labels.y_min,"end")' in (
        decoded_javascript
    )
    assert 'appendStoredText(target,"37","46",labels.y_max,"end")' in (
        decoded_javascript
    )


def test_maximum_sampled_trajectory_projection_fits_eight_task_block_bound(
    retained_block,
) -> None:
    envelopes = _max_sampled_flow_paths(retained_block["envelopes"])
    payload = viz.build_integrated_application_block_view(
        retained_block["shard"],
        task_rows=(retained_block["row"],),
        envelopes=envelopes,
        source_identity=retained_block["source"],
    )
    size = len(strict_json(payload, indent=None).encode("utf-8"))
    assert size <= viz.MAX_VIEW_PAYLOAD_BYTES / 8
    for view in payload["trajectory_views"].values():
        for trace in view["traces"].values():
            assert len(trace["sample_indices"]) <= viz.MAX_TRAJECTORY_POINTS
