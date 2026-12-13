"""Server-free V4.8 canonical common-physical inspector."""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.analysis.v4.evidence_claim_contract import (
    canonical_digest,
)
from inequality_mechanisms.visualization.v4 import trade_space_closeout as closeout
from inequality_mechanisms.visualization.v4 import trade_space_inspector as inspector

_METRICS = {
    "actuator_travel": ("rad", "lower"),
    "tracking_requested_peak": ("fraction_of_unit_rate_box", "lower"),
    "tracking_cartesian_rms": ("link_length_unit", "lower"),
    "directional_force_capacity": (
        "unit_actuator_effort_per_link_length",
        "higher",
    ),
    "directional_ray_speed": (
        "link_length_unit_per_policy_second",
        "higher",
    ),
    "flow_convergence_time": ("policy_second", "lower"),
    "flow_actuator_travel": ("rad", "lower"),
}
_ARMS = ("fourbar", "span_matched_gearbox", "identity_on_shared_q")


def _joined_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for bank_index, bank in enumerate(("neutral", "application")):
        for task_index in range(2):
            for arm_index, arm in enumerate(_ARMS):
                metrics: dict[str, dict[str, Any]] = {}
                for metric_index, (metric, (unit, favorable)) in enumerate(
                    _METRICS.items()
                ):
                    value: float | None = (
                        0.25
                        + 2.0 * bank_index
                        + 0.12 * task_index
                        + 0.03 * arm_index
                        + 0.01 * metric_index
                    )
                    status = "ok"
                    if (
                        bank == "application"
                        and task_index == 1
                        and arm == "fourbar"
                        and metric in ("flow_convergence_time", "flow_actuator_travel")
                    ):
                        value = None
                        status = "timeout"
                    metrics[metric] = {
                        "value": value,
                        "unit": unit,
                        "favorable_direction": favorable,
                        "status": status,
                        "source_trial_id": (
                            f"trial::{bank}::{task_index}::{arm}::{metric}"
                        ),
                    }
                rows.append(
                    {
                        "schema_version": "v4.8.trade_space.arm_task.v1",
                        "bank_id": bank,
                        "task_id": f"{bank}_{task_index:03d}",
                        "case_id": "case_000",
                        "arm_id": arm,
                        "task_weight": 1.0 / 64.0,
                        "task_bank_digest": "3" * 64,
                        "config_digest": "4" * 64,
                        "policies": {
                            "planning": "dijkstra",
                            "tracking": "dls_0_05_uniform_scale",
                            "force": "unit_task_direction",
                            "flow": "u_euclidean",
                        },
                        "witness": {
                            "q": [-0.2 + 0.01 * task_index, 0.1],
                            "x": [1.7, -0.2 + 0.01 * task_index],
                            "direction": [0.0, 1.0],
                            "arm_id": arm,
                        },
                        "physical_status": {
                            "velocity": "regular",
                            "force": "regular",
                        },
                        "metrics": metrics,
                        "partial_tracking_metrics": None,
                        "partial_flow_metrics": (
                            {"path_length_u": 0.5}
                            if any(
                                metric_row["status"] == "timeout"
                                for metric_row in metrics.values()
                            )
                            else None
                        ),
                        "tracking_reference": {
                            "scale_anchor": "identity_on_shared_q",
                            "mode": "common_physical",
                            "speed": 0.2,
                            "path_id": "axis_y",
                        },
                        "raw_shard": f"cases/case_000/{bank}/00.jsonl.gz",
                    }
                )
    return rows


@pytest.fixture()
def retained_catalog(tmp_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = _joined_rows()
    return rows, closeout.plot_integrated_trade_space_comparisons(rows, tmp_path)


def _embedded_payload(document: str) -> dict[str, Any]:
    match = re.search(
        r'<script id="trade-space-inspector-data" '
        r'type="application/json">(.*?)</script>',
        document,
        re.DOTALL,
    )
    assert match is not None
    value = json.loads(match.group(1))
    assert isinstance(value, dict)
    return value


def test_inspector_topology_and_documents_are_deterministic_and_bounded(
    retained_catalog: tuple[list[dict[str, Any]], dict[str, Any]],
) -> None:
    rows, catalog = retained_catalog
    expected_paths = inspector.trade_space_inspector_paths(rows)
    first = list(inspector.iter_trade_space_inspector_documents(catalog))
    second = list(inspector.iter_trade_space_inspector_documents(catalog))
    assert first == second
    assert {path for path, _ in first} == expected_paths
    assert len(expected_paths) == 6
    assert all(
        len(document.encode()) <= inspector.MAX_DOCUMENT_BYTES for _, document in first
    )

    documents = dict(first)
    index = json.loads(documents["inspector/catalog.json"])
    assert index == inspector.build_trade_space_inspector_index(catalog)
    assert index["schema_version"] == inspector.INSPECTOR_INDEX_SCHEMA
    assert index["catalog_sha256"] == catalog["sha256"]
    assert index["bank_ids"] == ["neutral", "application"]
    assert index["mechanism_ids"] == list(_ARMS)
    assert index["comparison_ids"] == list(closeout.TRADE_SPACE_AXES)
    assert index["task_count"] == 4
    assert index["selection_count"] == 12
    assert index["block_count"] == 2
    assert len(index["tasks"]) == 4
    assert all(set(row["selection_ids"]) == set(_ARMS) for row in index["tasks"])
    assert index["sha256"] == canonical_digest(
        {key: value for key, value in index.items() if key != "sha256"}
    )


def test_block_inspector_exposes_exact_ids_statuses_and_portable_controls(
    retained_catalog: tuple[list[dict[str, Any]], dict[str, Any]],
) -> None:
    _, catalog = retained_catalog
    documents = dict(inspector.iter_trade_space_inspector_documents(catalog))
    index_html = documents["inspector/index.html"]
    javascript = documents["inspector/assets/trade_space_inspector.js"]
    stylesheet = documents["inspector/assets/trade_space_inspector.css"]
    assert 'data-inspector-page="index"' in index_html
    assert '<label>Physical task bank<select id="bank-select"' in index_html
    assert '<label>Mechanism<select id="arm-select"' in index_html
    assert '<button type="submit">Open selected canonical record</button>' in index_html
    assert 'role="status" aria-live="polite"' in index_html
    assert "addEventListener('submit'" in javascript
    assert "Math." not in javascript
    assert ".reduce(" not in javascript
    assert "table-layout:fixed" in stylesheet
    assert "overflow-wrap:anywhere;word-break:break-word" in stylesheet
    assert "text-overflow" not in stylesheet

    block_documents = {
        path: document
        for path, document in documents.items()
        if path.startswith("inspector/blocks/")
    }
    application_html = next(
        document
        for document in block_documents.values()
        if "cases/case_000/application/00.jsonl.gz" in document
    )
    payload = _embedded_payload(application_html)
    assert payload["schema_version"] == inspector.INSPECTOR_BLOCK_SCHEMA
    assert payload["bank_id"] == "application"
    assert payload["case_id"] == "case_000"
    assert payload["task_ids"] == ["application_000", "application_001"]
    assert payload["mechanism_ids"] == list(_ARMS)
    assert len(payload["selections"]) == 6
    assert payload["raw_source_href"].startswith(
        "../../../v4_6_integrated_application_study/"
    )
    assert payload["raw_source_repo_path"] == (
        "results/v4_review/v4_6_integrated_application_study/"
        "cases/case_000/application/00.jsonl.gz"
    )
    assert payload["numeric_export_href"] == "../../joined_comparisons.jsonl.gz"
    assert "Stable repository source path" in application_html
    assert "file://" not in application_html

    selected = next(
        row
        for row in payload["selections"]
        if row["selection_id"] == "application::case_000::application_001::fourbar"
    )
    assert len(selected["loaded_record_ids"]) == 6
    assert selected["loaded_record_ids"] == [
        row["record_id"] for row in selected["comparisons"]
    ]
    assert selected["physical_status"] == {
        "velocity": "regular",
        "force": "regular",
    }
    assert len(selected["source_row_sha256"]) == 64
    assert len(selected["physical_witness_sha256"]) == 64
    assert any(
        axis["x"]["status"] == "timeout" or axis["y"]["status"] == "timeout"
        for axis in selected["comparisons"]
    )
    assert any(
        axis["x"]["display_value"] == "typed gap"
        or axis["y"]["display_value"] == "typed gap"
        for axis in selected["comparisons"]
    )


def test_block_inspector_unknown_fragment_fails_closed_and_controls_recover(
    retained_catalog: tuple[list[dict[str, Any]], dict[str, Any]], tmp_path: Path
) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js required to execute offline inspector JavaScript")
    _, catalog = retained_catalog
    documents = dict(inspector.iter_trade_space_inspector_documents(catalog))
    block_html = next(
        document
        for path, document in documents.items()
        if path.startswith("inspector/blocks/")
    )
    payload = _embedded_payload(block_html)
    javascript = documents["inspector/assets/trade_space_inspector.js"]
    unknown_id = (
        f"{payload['bank_id']}::{payload['case_id']}::"
        f"{payload['task_ids'][0]}::unknown_mechanism"
    )
    script = tmp_path / "trade-space-inspector-fragment.js"
    script.write_text(
        "const PAYLOAD="
        + json.dumps(payload)
        + ";\nconst UNKNOWN_ID="
        + json.dumps(unknown_id)
        + ";\n"
        + r"""
const assert=require('node:assert/strict');
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.events={};this.textContent='';this.value='';this.className='';}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this.children=[...nodes];}
  addEventListener(name,handler){this.events[name]=handler;}
}
const ids=Object.fromEntries([
  'trade-space-inspector-data','inspector-state','inspector-form',
  'task-select','arm-select','selection-output','selection-json'
].map(id=>[id,new Element(id)]));
ids['trade-space-inspector-data'].textContent=JSON.stringify(PAYLOAD);
const listeners={};
let currentHash='#'+encodeURIComponent(UNKNOWN_ID);
let hashWrites=0;
const locationObject={};
Object.defineProperty(locationObject,'hash',{
  get(){return currentHash;},
  set(value){hashWrites+=1;currentHash=value.startsWith('#')?value:'#'+value;}
});
global.location=locationObject;
global.window={addEventListener:(name,handler)=>{listeners[name]=handler;}};
global.document={
  body:{dataset:{inspectorPage:'block'}},
  getElementById:id=>ids[id],
  createElement:tag=>new Element(tag)
};
"""
        + javascript
        + r"""
const state=ids['inspector-state'];
const form=ids['inspector-form'];
const task=ids['task-select'];
const arm=ids['arm-select'];
const output=ids['selection-output'];
const raw=ids['selection-json'];
assert.equal(currentHash,'#'+encodeURIComponent(UNKNOWN_ID));
assert.equal(hashWrites,0);
assert.equal(state.className,'error');
assert.match(state.textContent,/does not match a stored selection/);
assert.equal(output.children.length,0);
assert.equal(raw.textContent,'');
assert.equal(task.children.length,PAYLOAD.task_ids.length);
assert.equal(arm.children.length,PAYLOAD.mechanism_ids.length);
const chosen=PAYLOAD.selections[PAYLOAD.selections.length-1];
task.value=chosen.task_id;arm.value=chosen.arm_id;
form.events.submit({preventDefault(){}});
assert.equal(state.className,'status');
assert.match(state.textContent,/^Loaded /);
assert.ok(output.children.length>0);
assert.match(raw.textContent,new RegExp(chosen.selection_id));
assert.equal(currentHash,'#'+encodeURIComponent(chosen.selection_id));
const writesAfterSelection=hashWrites;
currentHash='#'+encodeURIComponent(UNKNOWN_ID);
listeners.hashchange();
assert.equal(hashWrites,writesAfterSelection);
assert.equal(currentHash,'#'+encodeURIComponent(UNKNOWN_ID));
assert.equal(state.className,'error');
assert.equal(output.children.length,0);
assert.equal(raw.textContent,'');
currentHash='';
listeners.hashchange();
assert.equal(currentHash,'#'+encodeURIComponent(PAYLOAD.default_selection_id));
assert.equal(state.className,'status');
assert.ok(output.children.length>0);
console.log('unknown inspector fragments fail closed and controls recover');
""",
        encoding="utf-8",
    )
    completed = subprocess.run(
        [node, str(script)], capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stderr
    assert "unknown inspector fragments fail closed" in completed.stdout


def test_inspector_fails_closed_on_unsafe_paths_and_rehashed_record_loss(
    retained_catalog: tuple[list[dict[str, Any]], dict[str, Any]],
) -> None:
    rows, catalog = retained_catalog
    unsafe_rows = copy.deepcopy(rows)
    unsafe_rows[0]["raw_shard"] = "../outside.jsonl.gz"
    with pytest.raises(inspector.TradeSpaceInspectorError, match="canonical"):
        inspector.trade_space_inspector_paths(unsafe_rows)

    unsafe_catalog = copy.deepcopy(catalog)
    unsafe_catalog["records"][0]["raw_shard"] = "../outside.jsonl.gz"
    unsafe_catalog["sha256"] = canonical_digest(
        {key: value for key, value in unsafe_catalog.items() if key != "sha256"}
    )
    with pytest.raises(inspector.TradeSpaceInspectorError, match="canonical"):
        list(inspector.iter_trade_space_inspector_documents(unsafe_catalog))

    missing_record = copy.deepcopy(catalog)
    missing_record["records"].pop()
    missing_record["sha256"] = canonical_digest(
        {key: value for key, value in missing_record.items() if key != "sha256"}
    )
    with pytest.raises(inspector.TradeSpaceInspectorError, match="exact six"):
        inspector.build_trade_space_inspector_index(missing_record)

    changed_definition = copy.deepcopy(catalog)
    changed_definition["records"][0]["jointly_defined"] = False
    changed_definition["sha256"] = canonical_digest(
        {key: value for key, value in changed_definition.items() if key != "sha256"}
    )
    with pytest.raises(inspector.TradeSpaceInspectorError, match="jointly-defined"):
        inspector.build_trade_space_inspector_index(changed_definition)
