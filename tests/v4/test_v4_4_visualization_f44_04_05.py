"""Executable controls for V4.4 atlas findings F44-04 and F44-05."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from inequality_mechanisms.audits.v4_4_artifact import (
    DIRECTIONS,
    POLICIES,
    RATE_POLICIES,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.visualization.v4 import intrinsic_velocity_atlas as viz


def _request(
    *, arm_index: int, direction: str, policy: str, rate_policy: str
) -> dict[str, Any]:
    direction_index = DIRECTIONS.index(direction)
    policy_index = POLICIES.index(policy)
    rate_index = RATE_POLICIES.index(rate_policy)
    token = (
        (arm_index + 1) * 1000
        + (direction_index + 1) * 100
        + (policy_index + 1) * 10
        + (rate_index + 1)
    )
    unavailable = (
        arm_index == 2
        and direction == "positive_y"
        and policy == "exact"
        and rate_policy == "report_only"
    )
    target = [float(direction_index + 1), float(-(direction_index + 1))]
    if unavailable:
        return {
            "direction": direction,
            "policy": policy,
            "rate_policy": rate_policy,
            "status": "unavailable",
            "failure_code": "transmission_rank_deficient",
            "failure_detail": {"rank": 1},
            "target_velocity": target,
            "result": None,
        }
    value = float(token)
    return {
        "direction": direction,
        "policy": policy,
        "rate_policy": rate_policy,
        "status": "available",
        "failure_code": None,
        "failure_detail": None,
        "target_velocity": target,
        "result": {
            "solver_status": "regularized"
            if policy == "damped_least_squares"
            else "exact",
            "physical_status": ("regular", "near_singular", "bounded_rank_deficient")[
                arm_index
            ],
            "command_status": (
                "uniformly_scaled_to_rate_box"
                if rate_policy == "uniform_scale"
                else "outside_rate_box"
            ),
            "requested_rates": [value, -value],
            "commanded_rates": [value / 10.0, -value / 10.0],
            "requested_achieved_velocity": [value / 100.0, value / 200.0],
            "achieved_velocity": [value / 1000.0, value / 2000.0],
            "requested_residual": [value / 3000.0, -value / 3000.0],
            "requested_residual_norm": value / 2500.0,
            "residual": [value / 4000.0, -value / 4000.0],
            "residual_norm": value / 3500.0,
            "applied_scale": value / 10000.0,
            "utilization_requested": [value / 500.0, value / 600.0],
            "utilization_commanded": [value / 700.0, value / 800.0],
            "requested_peak_utilization": value / 500.0,
            "commanded_peak_utilization": value / 700.0,
            "requested_feasible": False,
            "commanded_feasible": rate_policy == "uniform_scale",
            "damping": 0.05 if policy == "damped_least_squares" else None,
        },
    }


def _rows(*, grid_index: tuple[int, int] = (2, 7)) -> list[dict[str, Any]]:
    rows = []
    statuses = ("bounded_rank_deficient", "near_singular", "regular")
    for arm_index, mechanism in enumerate(FROZEN_MECHANISM_IDS):
        base = float((arm_index + 1) * 10)
        direction_status = {direction: "defined" for direction in DIRECTIONS}
        support: dict[str, float | None] = {
            direction: base + index + 0.25 for index, direction in enumerate(DIRECTIONS)
        }
        ray: dict[str, float | None] = {
            direction: base + index + 0.75 for index, direction in enumerate(DIRECTIONS)
        }
        if mechanism == "identity_on_shared_q":
            direction_status["radial"] = "undefined_direction"
            support["radial"] = None
            ray["radial"] = None
        rows.append(
            {
                "q_sample_id": "fixture__q_0002_0007",
                "grid_index": list(grid_index),
                "mechanism_id": mechanism,
                "primary_eligible": arm_index != 0,
                "capability": {
                    "status": statuses[arm_index],
                    "rank": 1 if arm_index == 0 else 2,
                    "isotropic_speed": base + 0.5,
                    "directions": {
                        "positive_x": [1.0, 0.0],
                        "positive_y": [0.0, 1.0],
                        "radial": [0.6, 0.8],
                        "tangential": [-0.8, 0.6],
                    },
                    "direction_status": direction_status,
                    "directional_support": support,
                    "directional_ray_speed": ray,
                    "rate_limits": [1.0, 1.0],
                    "velocity_corners": [
                        [-base, -base],
                        [base, -base],
                        [base, base],
                        [-base, base],
                    ],
                },
                "ik_requests": [
                    _request(
                        arm_index=arm_index,
                        direction=direction,
                        policy=policy,
                        rate_policy=rate_policy,
                    )
                    for direction in DIRECTIONS
                    for policy in POLICIES
                    for rate_policy in RATE_POLICIES
                ],
            }
        )
    return rows


def test_status_map_uses_x_i_y_j_on_asymmetric_grid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    records: list[dict[str, Any]] = list(_rows())
    for i in range(4):
        for mechanism in ("fourbar", "span_matched_gearbox"):
            records.append(
                {
                    "q_sample_id": f"stripe_{i}_{mechanism}",
                    "grid_index": [i, 5],
                    "mechanism_id": mechanism,
                    "capability": {"status": "near_singular"},
                }
            )
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    captured = []
    monkeypatch.setattr(plt, "close", lambda figure: captured.append(figure))
    output = tmp_path / "asymmetric-status.png"
    viz.write_status_heatmap(output, records=records, shape=(4, 9))
    assert output.is_file()
    figure = captured[-1]
    axis = next(ax for ax in figure.axes if ax.get_title() == "fourbar")
    mesh = axis.collections[0]
    plotted = np.asarray(mesh.get_array())
    assert plotted.shape == (4, 9)
    assert plotted[2, 7] == 2.0
    assert np.array_equal(plotted[:, 5], np.ones(4))
    coordinates = mesh.get_coordinates()
    cell_corners = coordinates[2:4, 7:9, :].reshape(-1, 2)
    assert np.allclose(cell_corners.mean(axis=0), [2.0, 7.0])
    assert axis.get_xlabel() == "mounted-Q grid index i"
    assert axis.get_ylabel() == "mounted-Q grid index j"
    payload = viz.inspector_payload(case_id="fixture", records=_rows())
    selected = next(
        row
        for row in payload["rows"]
        if row["mechanism_id"] == "fourbar" and row["grid_index"] == [2, 7]
    )
    assert selected["capability"]["status"] == "bounded_rank_deficient"
    assert plotted[2, 7] == 2.0


def test_full_inspector_projection_covers_every_arm_direction_and_policy() -> None:
    payload = viz.inspector_payload(case_id="fixture", records=_rows())
    assert payload["schema_version"] == viz.INSPECTOR_SCHEMA_VERSION
    assert payload["projection_profile"] == viz.INSPECTOR_PROJECTION_PROFILE
    assert payload["mechanism_ids"] == list(FROZEN_MECHANISM_IDS)
    assert payload["directions"] == list(DIRECTIONS)
    assert payload["ik_policies"] == list(POLICIES)
    assert payload["rate_policies"] == list(RATE_POLICIES)
    assert len(payload["rows"]) == 3
    for row in payload["rows"]:
        assert len(row["ik_requests"]) == 24
        keys = {
            (item["direction"], item["policy"], item["rate_policy"])
            for item in row["ik_requests"]
        }
        assert keys == {
            (direction, policy, rate_policy)
            for direction in DIRECTIONS
            for policy in POLICIES
            for rate_policy in RATE_POLICIES
        }
        assert len(row["ik_positive_x"]) == 6
    identity = next(
        row for row in payload["rows"] if row["mechanism_id"] == "identity_on_shared_q"
    )
    assert identity["capability"]["direction_status"]["radial"] == "undefined_direction"
    unavailable = next(
        item
        for item in identity["ik_requests"]
        if (item["direction"], item["policy"], item["rate_policy"])
        == ("positive_y", "exact", "report_only")
    )
    assert unavailable["status"] == "unavailable"
    assert unavailable["failure_code"] == "transmission_rank_deficient"
    assert unavailable["result"] is None


def test_generated_dom_controls_select_exact_comparison_without_fallback(
    tmp_path: Path,
) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js required to execute offline atlas JavaScript")
    payload = viz.inspector_payload(case_id="fixture", records=_rows())
    viz.write_local_assets(tmp_path)
    javascript = (tmp_path / "assets" / "atlas.js").read_text(encoding="utf-8")
    harness = r"""
const assert = require('node:assert/strict');
class Element {
  constructor(tag) { this.tag=tag; this.children=[]; this.events={};
    this.textContent=''; this.value=''; this.className=''; }
  appendChild(node) { this.children.push(node); return node; }
  replaceChildren(...nodes) { this.children=nodes; }
  addEventListener(name, handler) { this.events[name]=handler; }
}
const ids=Object.fromEntries([
  'atlas-data','sample-select','metric-select','direction-select',
  'ik-policy-select','rate-policy-select','inspector'
].map(id=>[id,new Element(id)]));
global.document={getElementById:id=>ids[id], createElement:tag=>new Element(tag)};
ids['atlas-data'].textContent=JSON.stringify(PAYLOAD);
ids['sample-select'].value='fixture__q_0002_0007';
ids['metric-select'].value='directional_ray_speed';
ids['direction-select'].value='tangential';
ids['ik-policy-select'].value='damped_least_squares';
ids['rate-policy-select'].value='uniform_scale';
"""
    assertions = r"""
function packet() {
  const children=ids['inspector'].children;
  return JSON.parse(children[children.length-1].textContent);
}
let selected=packet();
assert.equal(selected.status,'ok');
assert.deepEqual(Object.keys(selected.arms),PAYLOAD.mechanism_ids);
assert.deepEqual(selected.grid_index,[2,7]);
for (const [index, mechanism] of PAYLOAD.mechanism_ids.entries()) {
  const token=(index+1)*1000+400+30+2;
  const arm=selected.arms[mechanism];
  assert.deepEqual(arm.ik.result.requested_rates,[token,-token]);
  assert.deepEqual(arm.ik.result.commanded_rates,[token/10,-token/10]);
  assert.deepEqual(arm.ik.result.achieved_velocity,[token/1000,token/2000]);
  assert.deepEqual(arm.ik.result.residual,[token/4000,-token/4000]);
  assert.equal(arm.ik.result.applied_scale,token/10000);
  assert.equal(arm.ik.result.requested_peak_utilization,token/500);
  assert.equal(arm.ik.result.commanded_peak_utilization,token/700);
  assert.notEqual(arm.capability.directional_support,
    arm.capability.directional_ray_speed);
}
const table=ids['inspector'].children[0];
const header=table.children[1].children[0];
assert.deepEqual(header.children.map(cell=>cell.textContent),
  ['Field',...PAYLOAD.mechanism_ids]);
const labels=table.children[2].children.map(row=>row.children[0].textContent);
for (const required of [
  'Physical status','IK request status','Requested rates','Commanded rates',
  'Achieved velocity','Residual','Applied scale','Requested utilization',
  'Commanded utilization','Requested peak utilization',
  'Commanded peak utilization'
]) assert.ok(labels.includes(required),required);
ids['direction-select'].value='radial';
ids['direction-select'].events.change();
selected=packet();
assert.equal(selected.arms.identity_on_shared_q.capability.direction_status,
  'undefined_direction');
assert.equal(selected.arms.identity_on_shared_q.capability.directional_support,null);
assert.equal(selected.arms.identity_on_shared_q.capability.directional_ray_speed,null);
ids['direction-select'].value='positive_y';
ids['ik-policy-select'].value='exact';
ids['rate-policy-select'].value='report_only';
ids['rate-policy-select'].events.change();
selected=packet();
const unavailable=selected.arms.identity_on_shared_q.ik;
assert.equal(unavailable.status,'unavailable');
assert.equal(unavailable.failure_code,'transmission_rank_deficient');
assert.equal(unavailable.result,null);
ids['sample-select'].value='missing_sample';
ids['sample-select'].events.change();
const error=JSON.parse(ids['inspector'].children[0].textContent);
assert.equal(error.status,'selection_error');
assert.match(error.detail,/expected exactly one record, found 0/);
assert.throws(()=>V44VelocityAtlas.selectPacket(
  {...PAYLOAD,rows:[...PAYLOAD.rows,PAYLOAD.rows[0]]},
  {q_sample_id:'fixture__q_0002_0007',metric:'isotropic_speed',
   direction:'positive_x',ik_policy:'exact',rate_policy:'report_only'}
),/expected exactly one record, found 2/);
console.log('three-arm direction/policy selection and typed failures passed');
"""
    script = tmp_path / "inspector-test.js"
    script.write_text(
        "const PAYLOAD="
        + json.dumps(payload)
        + ";\n"
        + harness
        + javascript
        + assertions,
        encoding="utf-8",
    )
    completed = subprocess.run([node, str(script)], capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    assert "three-arm direction/policy selection" in completed.stdout
