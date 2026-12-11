"""Bounded server-free inspector for retained V4.8 common-physical joins.

The browser only selects and displays precomputed catalog records.  It never
recomputes a metric, denominator, status, scale, comparison, or scientific
claim.  One self-contained HTML document is emitted per authenticated V4.6
raw shard so a ``file://`` review does not depend on fetch, a local server, or
an unbounded duplicate of the six-axis comparison catalog.
"""

# ruff: noqa: E501 -- portable CSS/JavaScript/HTML remain literal review assets.

from __future__ import annotations

import hashlib
import html
import math
import posixpath
import re
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, cast
from urllib.parse import quote

from inequality_mechanisms.analysis.v4.trade_space_comparisons import (
    TRADE_SPACE_AXES,
)
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.visualization.v4.trade_space_closeout import (
    INTEGRATED_COMPARISON_CATALOG_SCHEMA,
)

INSPECTOR_INDEX_SCHEMA = "v4.8.trade_space.inspector_index.v1"
INSPECTOR_BLOCK_SCHEMA = "v4.8.trade_space.inspector_block.v1"
REGISTERED_CLOSEOUT_ROOT = "results/v4_review/v4_8_trade_space_closeout"
REGISTERED_INTEGRATED_SOURCE_ROOT = (
    "results/v4_review/v4_6_integrated_application_study"
)

MAX_TASKS_PER_BLOCK = 8
MAX_RECORDS_PER_BLOCK = (
    MAX_TASKS_PER_BLOCK * len(FROZEN_MECHANISM_IDS) * len(TRADE_SPACE_AXES)
)
MAX_DOCUMENT_BYTES = 4_250_000

_STATIC_PATHS = {
    "inspector/catalog.json",
    "inspector/index.html",
    "inspector/assets/trade_space_inspector.css",
    "inspector/assets/trade_space_inspector.js",
}
_CATALOG_FIELDS = {
    "schema_version",
    "task_bank_digest",
    "config_digest",
    "comparison_axes",
    "metric_contract",
    "figures",
    "denominators",
    "records",
    "numeric_export_contract",
    "no_universal_score",
    "sha256",
}
_RECORD_FIELDS = {
    "record_id",
    "comparison_id",
    "bank_id",
    "case_id",
    "task_id",
    "arm_id",
    "task_weight",
    "task_bank_digest",
    "config_digest",
    "raw_shard",
    "source_row_sha256",
    "physical_witness_sha256",
    "physical_status",
    "x",
    "y",
    "jointly_defined",
}
_METRIC_FIELDS = {
    "metric_id",
    "value",
    "unit",
    "favorable_direction",
    "status",
    "source_trial_id",
}
_SHA256 = re.compile(r"[0-9a-f]{64}")
_BANK_IDS = ("neutral", "application")
_COMPARISON_IDS = tuple(TRADE_SPACE_AXES)


class TradeSpaceInspectorError(ValueError):
    """The retained joined catalog cannot support an exact offline inspector."""


@dataclass(frozen=True)
class _Selection:
    selection_id: str
    bank_id: str
    case_id: str
    task_id: str
    arm_id: str
    raw_shard: str
    task_weight: float
    source_row_sha256: str
    physical_witness_sha256: str
    physical_status: Mapping[str, str]
    records: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True)
class _Block:
    raw_shard: str
    path: str
    bank_id: str
    case_id: str
    task_ids: tuple[str, ...]
    selections: tuple[_Selection, ...]


@dataclass(frozen=True)
class _Plan:
    index: Mapping[str, Any]
    blocks: tuple[_Block, ...]


def _digest(value: Any) -> str:
    try:
        encoded = strict_json(value, indent=None).encode("utf-8")
    except ValueError as exc:
        raise TradeSpaceInspectorError(
            "trade-space inspector requires finite canonical JSON"
        ) from exc
    return hashlib.sha256(encoded).hexdigest()


def _text(value: Any, *, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TradeSpaceInspectorError(f"{label} must be a nonempty string")
    return value


def _sha256(value: Any, *, label: str) -> str:
    result = _text(value, label=label)
    if _SHA256.fullmatch(result) is None:
        raise TradeSpaceInspectorError(f"{label} must be a SHA-256")
    return result


def _finite(value: Any, *, label: str) -> float:
    if isinstance(value, bool) or type(value) not in (int, float):
        raise TradeSpaceInspectorError(f"{label} must be finite numeric")
    result = float(value)
    if not math.isfinite(result):
        raise TradeSpaceInspectorError(f"{label} must be finite numeric")
    return result


def _canonical_path(value: Any, *, label: str) -> str:
    result = _text(value, label=label)
    path = PurePosixPath(result)
    if (
        path.is_absolute()
        or path.as_posix() != result
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise TradeSpaceInspectorError(f"{label} must be a canonical relative path")
    return result


def _block_path(raw_shard: str) -> str:
    identifier = hashlib.sha256(raw_shard.encode("utf-8")).hexdigest()[:24]
    return f"inspector/blocks/block_{identifier}.html"


def trade_space_inspector_paths(
    rows: Sequence[Mapping[str, Any]],
) -> set[str]:
    """Return exact inspector package paths from unexpanded joined rows."""
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise TradeSpaceInspectorError(
            "inspector topology requires joined common-physical rows"
        )
    by_path: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            raise TradeSpaceInspectorError("inspector joined row must be an object")
        raw_shard = _canonical_path(row.get("raw_shard"), label="inspector raw shard")
        path = _block_path(raw_shard)
        previous = by_path.setdefault(path, raw_shard)
        if previous != raw_shard:
            raise TradeSpaceInspectorError("inspector block path digest collided")
    return set(_STATIC_PATHS) | set(by_path)


def _validated_metric(
    value: Any,
    *,
    expected_metric: str,
    metric_contract: Mapping[str, Any],
) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or set(value) != _METRIC_FIELDS:
        raise TradeSpaceInspectorError("inspector metric row schema changed")
    if value.get("metric_id") != expected_metric:
        raise TradeSpaceInspectorError("inspector comparison metric identity changed")
    contract = metric_contract.get(expected_metric)
    if (
        not isinstance(contract, Mapping)
        or value.get("unit") != contract.get("unit")
        or value.get("favorable_direction") != contract.get("favorable_direction")
    ):
        raise TradeSpaceInspectorError("inspector metric unit or direction changed")
    raw_value = value.get("value")
    if raw_value is not None:
        _finite(raw_value, label=f"inspector {expected_metric} value")
    _text(value.get("status"), label=f"inspector {expected_metric} status")
    _text(
        value.get("source_trial_id"),
        label=f"inspector {expected_metric} source trial ID",
    )
    return value


def _validated_catalog_records(
    catalog: Mapping[str, Any],
) -> tuple[Mapping[str, Any], ...]:
    if (
        set(catalog) != _CATALOG_FIELDS
        or catalog.get("schema_version") != INTEGRATED_COMPARISON_CATALOG_SCHEMA
        or catalog.get("comparison_axes")
        != {key: list(value) for key, value in TRADE_SPACE_AXES.items()}
        or catalog.get("no_universal_score") is not True
    ):
        raise TradeSpaceInspectorError("integrated inspector catalog schema changed")
    body = {key: value for key, value in catalog.items() if key != "sha256"}
    if catalog.get("sha256") != _digest(body):
        raise TradeSpaceInspectorError("integrated inspector catalog digest changed")
    task_bank_digest = _sha256(
        catalog.get("task_bank_digest"), label="inspector task-bank digest"
    )
    config_digest = _sha256(
        catalog.get("config_digest"), label="inspector config digest"
    )
    metric_contract = catalog.get("metric_contract")
    if not isinstance(metric_contract, Mapping):
        raise TradeSpaceInspectorError("inspector metric contract is missing")
    records = catalog.get("records")
    if (
        not isinstance(records, Sequence)
        or isinstance(records, (str, bytes))
        or not records
    ):
        raise TradeSpaceInspectorError("inspector catalog has no numeric records")
    output: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for raw in records:
        if not isinstance(raw, Mapping) or set(raw) != _RECORD_FIELDS:
            raise TradeSpaceInspectorError("inspector numeric record schema changed")
        comparison_id = _text(raw.get("comparison_id"), label="inspector comparison ID")
        axes = TRADE_SPACE_AXES.get(comparison_id)
        bank_id = _text(raw.get("bank_id"), label="inspector bank ID")
        case_id = _text(raw.get("case_id"), label="inspector case ID")
        task_id = _text(raw.get("task_id"), label="inspector task ID")
        arm_id = _text(raw.get("arm_id"), label="inspector mechanism ID")
        record_id = _text(raw.get("record_id"), label="inspector record ID")
        expected_id = f"{comparison_id}::{bank_id}::{case_id}::{task_id}::{arm_id}"
        if (
            axes is None
            or bank_id not in _BANK_IDS
            or arm_id not in FROZEN_MECHANISM_IDS
            or record_id != expected_id
            or record_id in seen
            or raw.get("task_bank_digest") != task_bank_digest
            or raw.get("config_digest") != config_digest
        ):
            raise TradeSpaceInspectorError(
                "inspector numeric record identity changed or duplicated"
            )
        x = _validated_metric(
            raw.get("x"), expected_metric=axes[0], metric_contract=metric_contract
        )
        y = _validated_metric(
            raw.get("y"), expected_metric=axes[1], metric_contract=metric_contract
        )
        jointly_defined = x.get("value") is not None and y.get("value") is not None
        if type(raw.get("jointly_defined")) is not bool or (
            raw.get("jointly_defined") != jointly_defined
        ):
            raise TradeSpaceInspectorError(
                "inspector jointly-defined status differs from stored metrics"
            )
        physical = raw.get("physical_status")
        if not isinstance(physical, Mapping) or set(physical) != {"velocity", "force"}:
            raise TradeSpaceInspectorError("inspector physical status schema changed")
        _text(physical.get("velocity"), label="inspector velocity status")
        _text(physical.get("force"), label="inspector force status")
        if _finite(raw.get("task_weight"), label="inspector task weight") <= 0.0:
            raise TradeSpaceInspectorError("inspector task weight must be positive")
        _canonical_path(raw.get("raw_shard"), label="inspector raw shard")
        _sha256(raw.get("source_row_sha256"), label="inspector source-row digest")
        _sha256(
            raw.get("physical_witness_sha256"),
            label="inspector witness digest",
        )
        seen.add(record_id)
        output.append(raw)
    return tuple(output)


def _selection_id(bank_id: str, case_id: str, task_id: str, arm_id: str) -> str:
    return "::".join((bank_id, case_id, task_id, arm_id))


def _plan(catalog: Mapping[str, Any]) -> _Plan:
    records = _validated_catalog_records(catalog)
    grouped: dict[tuple[str, str, str, str], list[Mapping[str, Any]]] = defaultdict(
        list
    )
    for record in records:
        key = (
            str(record["bank_id"]),
            str(record["case_id"]),
            str(record["task_id"]),
            str(record["arm_id"]),
        )
        grouped[key].append(record)

    selections: list[_Selection] = []
    for (bank_id, case_id, task_id, arm_id), selected in sorted(grouped.items()):
        by_comparison = {str(record["comparison_id"]): record for record in selected}
        if len(by_comparison) != len(selected) or set(by_comparison) != set(
            _COMPARISON_IDS
        ):
            raise TradeSpaceInspectorError(
                "inspector selection lacks the exact six comparison records"
            )
        ordered = tuple(by_comparison[name] for name in _COMPARISON_IDS)
        invariant_fields = (
            "raw_shard",
            "task_weight",
            "source_row_sha256",
            "physical_witness_sha256",
            "physical_status",
        )
        if any(
            record[field] != ordered[0][field]
            for record in ordered[1:]
            for field in invariant_fields
        ):
            raise TradeSpaceInspectorError(
                "inspector comparison records disagree on source-row identity"
            )
        selections.append(
            _Selection(
                selection_id=_selection_id(bank_id, case_id, task_id, arm_id),
                bank_id=bank_id,
                case_id=case_id,
                task_id=task_id,
                arm_id=arm_id,
                raw_shard=str(ordered[0]["raw_shard"]),
                task_weight=float(ordered[0]["task_weight"]),
                source_row_sha256=str(ordered[0]["source_row_sha256"]),
                physical_witness_sha256=str(ordered[0]["physical_witness_sha256"]),
                physical_status=cast(Mapping[str, str], ordered[0]["physical_status"]),
                records=ordered,
            )
        )

    by_task: dict[tuple[str, str, str], list[_Selection]] = defaultdict(list)
    by_raw: dict[str, list[_Selection]] = defaultdict(list)
    for selection in selections:
        by_task[(selection.bank_id, selection.case_id, selection.task_id)].append(
            selection
        )
        by_raw[selection.raw_shard].append(selection)
    for task_key, task_selections in by_task.items():
        if {selection.arm_id for selection in task_selections} != set(
            FROZEN_MECHANISM_IDS
        ) or len({selection.raw_shard for selection in task_selections}) != 1:
            raise TradeSpaceInspectorError(
                f"inspector task {task_key!r} lacks an exact co-sharded three-arm set"
            )

    blocks: list[_Block] = []
    block_paths: dict[str, str] = {}
    for raw_shard, raw_selections in sorted(by_raw.items()):
        banks = {selection.bank_id for selection in raw_selections}
        cases = {selection.case_id for selection in raw_selections}
        task_ids = tuple(sorted({selection.task_id for selection in raw_selections}))
        if len(banks) != 1 or len(cases) != 1:
            raise TradeSpaceInspectorError(
                "inspector raw shard mixes bank or case identities"
            )
        if (
            len(task_ids) > MAX_TASKS_PER_BLOCK
            or sum(len(selection.records) for selection in raw_selections)
            > MAX_RECORDS_PER_BLOCK
        ):
            raise TradeSpaceInspectorError(
                "inspector raw-shard block exceeds its bound"
            )
        path = _block_path(raw_shard)
        previous = block_paths.setdefault(path, raw_shard)
        if previous != raw_shard:
            raise TradeSpaceInspectorError("inspector block path digest collided")
        blocks.append(
            _Block(
                raw_shard=raw_shard,
                path=path,
                bank_id=next(iter(banks)),
                case_id=next(iter(cases)),
                task_ids=task_ids,
                selections=tuple(
                    sorted(
                        raw_selections,
                        key=lambda item: (
                            item.task_id,
                            FROZEN_MECHANISM_IDS.index(item.arm_id),
                        ),
                    )
                ),
            )
        )
    if {block.bank_id for block in blocks} != set(_BANK_IDS):
        raise TradeSpaceInspectorError("inspector requires both physical task banks")

    block_by_raw = {block.raw_shard: block for block in blocks}
    task_rows: list[dict[str, Any]] = []
    for (bank_id, case_id, task_id), task_selections in sorted(by_task.items()):
        block = block_by_raw[task_selections[0].raw_shard]
        task_rows.append(
            {
                "bank_id": bank_id,
                "case_id": case_id,
                "task_id": task_id,
                "block_path": block.path,
                "block_href": posixpath.relpath(block.path, start="inspector"),
                "selection_ids": {
                    selection.arm_id: selection.selection_id
                    for selection in sorted(
                        task_selections,
                        key=lambda item: FROZEN_MECHANISM_IDS.index(item.arm_id),
                    )
                },
            }
        )
    body = {
        "schema_version": INSPECTOR_INDEX_SCHEMA,
        "catalog_sha256": catalog["sha256"],
        "task_bank_digest": catalog["task_bank_digest"],
        "config_digest": catalog["config_digest"],
        "registered_integrated_source_root": REGISTERED_INTEGRATED_SOURCE_ROOT,
        "bank_ids": list(_BANK_IDS),
        "case_ids": sorted({selection.case_id for selection in selections}),
        "mechanism_ids": list(FROZEN_MECHANISM_IDS),
        "comparison_ids": list(_COMPARISON_IDS),
        "task_count": len(task_rows),
        "selection_count": len(selections),
        "block_count": len(blocks),
        "tasks": task_rows,
        "blocks": [
            {
                "block_path": block.path,
                "raw_shard": block.raw_shard,
                "raw_source_repo_path": (
                    f"{REGISTERED_INTEGRATED_SOURCE_ROOT}/{block.raw_shard}"
                ),
                "bank_id": block.bank_id,
                "case_id": block.case_id,
                "task_ids": list(block.task_ids),
                "selection_count": len(block.selections),
            }
            for block in blocks
        ],
        "browser_contract": (
            "selection and exact stored-record display only; no browser-side "
            "scientific calculation"
        ),
    }
    index = {**body, "sha256": _digest(body)}
    if len((strict_json(index, indent=None) + "\n").encode()) > MAX_DOCUMENT_BYTES:
        raise TradeSpaceInspectorError("inspector compact index exceeds byte bound")
    return _Plan(index=index, blocks=tuple(blocks))


def build_trade_space_inspector_index(
    catalog: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the compact selector index without copying six-axis records."""
    return dict(_plan(catalog).index)


def _display_value(value: Any) -> str:
    return "typed gap" if value is None else format(float(value), ".17g")


def _block_payload(block: _Block, catalog: Mapping[str, Any]) -> dict[str, Any]:
    page_dir = posixpath.dirname(f"{REGISTERED_CLOSEOUT_ROOT}/{block.path}")
    raw_repo_path = f"{REGISTERED_INTEGRATED_SOURCE_ROOT}/{block.raw_shard}"
    raw_href = posixpath.relpath(raw_repo_path, start=page_dir)
    numeric_path = "joined_comparisons.jsonl.gz"
    numeric_href = posixpath.relpath(numeric_path, start=posixpath.dirname(block.path))
    selection_rows: list[dict[str, Any]] = []
    for selection in block.selections:
        comparison_rows = []
        for record in selection.records:
            x = cast(Mapping[str, Any], record["x"])
            y = cast(Mapping[str, Any], record["y"])
            comparison_rows.append(
                {
                    "record_id": record["record_id"],
                    "comparison_id": record["comparison_id"],
                    "jointly_defined": record["jointly_defined"],
                    "x": {
                        **dict(x),
                        "display_value": _display_value(x["value"]),
                    },
                    "y": {
                        **dict(y),
                        "display_value": _display_value(y["value"]),
                    },
                }
            )
        selection_rows.append(
            {
                "selection_id": selection.selection_id,
                "bank_id": selection.bank_id,
                "case_id": selection.case_id,
                "task_id": selection.task_id,
                "arm_id": selection.arm_id,
                "task_weight": selection.task_weight,
                "source_row_sha256": selection.source_row_sha256,
                "physical_witness_sha256": selection.physical_witness_sha256,
                "physical_status": dict(selection.physical_status),
                "loaded_record_ids": [
                    record["record_id"] for record in selection.records
                ],
                "comparisons": comparison_rows,
            }
        )
    body = {
        "schema_version": INSPECTOR_BLOCK_SCHEMA,
        "catalog_sha256": catalog["sha256"],
        "index_sha256": None,
        "raw_shard": block.raw_shard,
        "raw_source_repo_path": raw_repo_path,
        "raw_source_href": raw_href,
        "numeric_export_repo_path": (f"{REGISTERED_CLOSEOUT_ROOT}/{numeric_path}"),
        "numeric_export_href": numeric_href,
        "bank_id": block.bank_id,
        "case_id": block.case_id,
        "task_ids": list(block.task_ids),
        "mechanism_ids": list(FROZEN_MECHANISM_IDS),
        "comparison_ids": list(_COMPARISON_IDS),
        "default_selection_id": block.selections[0].selection_id,
        "selection_ids": [selection.selection_id for selection in block.selections],
        "selections": selection_rows,
        "browser_contract": (
            "dereference preformatted retained selections only; no numeric science"
        ),
    }
    return {**body, "sha256": _digest(body)}


def _script_json(value: Mapping[str, Any]) -> str:
    return (
        strict_json(value, indent=None)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )


_CSS = """\
:root{color-scheme:light dark;font:15px/1.45 system-ui,sans-serif}
*,*::before,*::after{box-sizing:border-box}
body{max-width:1160px;margin:0 auto;padding:1.25rem;color:#17202a;background:#fff}
h1,h2{line-height:1.2}.status{padding:.7rem;border-left:5px solid #2563eb;background:#eff6ff}
form{display:grid;grid-template-columns:repeat(auto-fit,minmax(12rem,1fr));gap:.8rem;align-items:end;margin:1rem 0}
main,section,form>*{min-width:0}label{font-weight:650}select,button{display:block;width:100%;max-width:100%;font:inherit;margin-top:.25rem;padding:.45rem}
button,.button{background:#1d4ed8;color:#fff;border:0;border-radius:.25rem;padding:.55rem .8rem;text-decoration:none;cursor:pointer}
table{border-collapse:collapse;width:100%;max-width:100%;table-layout:fixed;font-size:.88rem}th,td{border:1px solid #cbd5e1;padding:.45rem;text-align:left;vertical-align:top;overflow-wrap:anywhere;word-break:break-word}th{background:#e2e8f0}
code,pre{overflow-wrap:anywhere;word-break:break-word}pre{white-space:pre-wrap;background:#f8fafc;border:1px solid #cbd5e1;padding:.75rem;max-width:100%;max-height:32rem;overflow:auto}
.muted{color:#475569}.error{color:#991b1b;background:#fef2f2;padding:.75rem}.links{display:flex;gap:1rem;flex-wrap:wrap}
@media(prefers-color-scheme:dark){body{color:#e2e8f0;background:#0f172a}.status,th,pre{background:#1e293b}.muted{color:#cbd5e1}}
"""

_JS = r"""'use strict';
(() => {
  const dataNode=document.getElementById('trade-space-inspector-data');
  const state=document.getElementById('inspector-state');
  function fail(message){ if(state){state.className='error';state.textContent=message;} }
  if(!dataNode){fail('Stored inspector payload is absent.');return;}
  let data;
  try{data=JSON.parse(dataNode.textContent);}catch(error){fail('Stored inspector payload is invalid.');return;}
  function option(select,value,label){const node=document.createElement('option');node.value=value;node.textContent=label;select.append(node);}
  function refill(select,values,preferred){select.replaceChildren();for(const value of values)option(select,value,value);select.value=values.includes(preferred)?preferred:(values[0]||'');}
  function unique(values){return [...new Set(values)];}
  function indexPage(){
    const form=document.getElementById('inspector-form');
    const bank=document.getElementById('bank-select');const caseSelect=document.getElementById('case-select');
    const task=document.getElementById('task-select');const arm=document.getElementById('arm-select');const link=document.getElementById('open-selection');
    if(!form||!bank||!caseSelect||!task||!arm||!link){fail('Inspector controls are incomplete.');return;}
    refill(bank,data.bank_ids,'');refill(arm,data.mechanism_ids,'');
    function sync(){
      const bankTasks=data.tasks.filter(row=>row.bank_id===bank.value);
      refill(caseSelect,unique(bankTasks.map(row=>row.case_id)),caseSelect.value);
      const caseTasks=bankTasks.filter(row=>row.case_id===caseSelect.value);
      refill(task,caseTasks.map(row=>row.task_id),task.value);
      const selected=caseTasks.find(row=>row.task_id===task.value);
      if(!selected){link.removeAttribute('href');state.textContent='No stored selection.';return;}
      const selectionId=selected.selection_ids[arm.value];
      link.href=selected.block_href+'#'+encodeURIComponent(selectionId);
      state.className='status';state.textContent='Ready to open '+selectionId+'.';
    }
    bank.addEventListener('change',sync);caseSelect.addEventListener('change',sync);task.addEventListener('change',sync);arm.addEventListener('change',sync);
    form.addEventListener('submit',event=>{event.preventDefault();if(link.href)window.location.assign(link.href);});sync();
  }
  function cell(row,text){const td=document.createElement('td');td.textContent=text;row.append(td);}
  function blockPage(){
    const form=document.getElementById('inspector-form');const task=document.getElementById('task-select');const arm=document.getElementById('arm-select');
    const output=document.getElementById('selection-output');const raw=document.getElementById('selection-json');
    if(!form||!task||!arm||!output||!raw){fail('Inspector controls are incomplete.');return;}
    refill(task,data.task_ids,'');refill(arm,data.mechanism_ids,'');
    function clearSelection(message){output.replaceChildren();raw.textContent='';fail(message);}
    function render(){
      const selectionId=[data.bank_id,data.case_id,task.value,arm.value].join('::');
      const selected=data.selections.find(row=>row.selection_id===selectionId);
      if(!selected){clearSelection('Stored selection '+selectionId+' is absent.');return;}
      state.className='status';state.textContent='Loaded '+selectionId+'.';
      const renderedHash='#'+encodeURIComponent(selectionId);if(location.hash!==renderedHash)location.hash=renderedHash;
      output.replaceChildren();
      const title=document.createElement('h2');title.textContent=selected.selection_id;output.append(title);
      const ids=document.createElement('p');ids.textContent='Loaded record IDs: '+selected.loaded_record_ids.join(', ');output.append(ids);
      const physical=document.createElement('p');physical.textContent='Typed physical status — velocity: '+selected.physical_status.velocity+'; force: '+selected.physical_status.force+'.';output.append(physical);
      const table=document.createElement('table');const head=document.createElement('thead');const header=document.createElement('tr');
      for(const label of ['Comparison','Joint status','X stored value / status','Y stored value / status','Source trial IDs']){const th=document.createElement('th');th.textContent=label;header.append(th);}head.append(header);table.append(head);
      const body=document.createElement('tbody');
      for(const record of selected.comparisons){const row=document.createElement('tr');cell(row,record.comparison_id+' · '+record.record_id);cell(row,record.jointly_defined?'jointly defined':'typed gap');cell(row,record.x.metric_id+': '+record.x.display_value+' ['+record.x.unit+']; '+record.x.status+'; '+record.x.favorable_direction);cell(row,record.y.metric_id+': '+record.y.display_value+' ['+record.y.unit+']; '+record.y.status+'; '+record.y.favorable_direction);cell(row,record.x.source_trial_id+' | '+record.y.source_trial_id);body.append(row);}table.append(body);output.append(table);
      const digests=document.createElement('p');digests.textContent='Source row SHA-256: '+selected.source_row_sha256+'; physical witness SHA-256: '+selected.physical_witness_sha256+'.';output.append(digests);
      raw.textContent=JSON.stringify(selected,null,2);
    }
    function applyFragment(){
      if(!location.hash){
        const initial=data.selections.find(row=>row.selection_id===data.default_selection_id);
        if(!initial){clearSelection('This retained block has no valid default selection.');return;}
        task.value=initial.task_id;arm.value=initial.arm_id;render();return;
      }
      let requested;
      try{requested=decodeURIComponent(location.hash.slice(1));}
      catch(error){clearSelection('This inspector link is malformed. Choose a valid task and mechanism, then load it.');return;}
      const selected=data.selections.find(row=>row.selection_id===requested);
      if(!selected){clearSelection('This inspector link does not match a stored selection in this block. Choose a valid task and mechanism, then load it.');return;}
      task.value=selected.task_id;arm.value=selected.arm_id;render();
    }
    task.addEventListener('change',render);arm.addEventListener('change',render);form.addEventListener('submit',event=>{event.preventDefault();render();});window.addEventListener('hashchange',applyFragment);applyFragment();
  }
  if(document.body.dataset.inspectorPage==='index')indexPage();else if(document.body.dataset.inspectorPage==='block')blockPage();else fail('Unknown inspector page.');
})();
"""


def trade_space_inspector_assets() -> dict[str, str]:
    """Return stable portable assets; JavaScript performs selection only."""
    return {
        "inspector/assets/trade_space_inspector.css": _CSS,
        "inspector/assets/trade_space_inspector.js": _JS,
    }


def _index_html(index: Mapping[str, Any]) -> str:
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>V4.8 canonical common-physical inspector</title>
<link rel="stylesheet" href="assets/trade_space_inspector.css">
<script defer src="assets/trade_space_inspector.js"></script></head>
<body data-inspector-page="index"><main>
<h1>V4.8 canonical common-physical inspector</h1>
<p class="status">Stored selection only. The browser performs no numeric science,
unit conversion, status inference, denominator calculation, or claim selection.</p>
<p>Catalog <code>{html.escape(str(index["catalog_sha256"]))}</code> · inspector
index <code>{html.escape(str(index["sha256"]))}</code>.</p>
<form id="inspector-form"><label>Physical task bank<select id="bank-select"></select></label>
<label>Case<select id="case-select"></select></label>
<label>Task<select id="task-select"></select></label>
<label>Mechanism<select id="arm-select"></select></label>
<button type="submit">Open selected canonical record</button></form>
<p id="inspector-state" class="status" role="status" aria-live="polite"></p>
<p><a id="open-selection" class="button">Open selected block</a></p>
<p class="muted">Native labeled controls, a submit button, and ordinary links support
keyboard review. With JavaScript disabled, use <a href="catalog.json">catalog.json</a>
to locate a bounded block.</p>
</main><script id="trade-space-inspector-data" type="application/json">{_script_json(index)}</script>
</body></html>"""


def _block_html(block: _Block, payload: Mapping[str, Any]) -> str:
    raw_href = quote(str(payload["raw_source_href"]), safe="/._-")
    numeric_href = quote(str(payload["numeric_export_href"]), safe="/._-")
    index_href = posixpath.relpath("inspector/index.html", start="inspector/blocks")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>V4.8 retained block {html.escape(block.raw_shard)}</title>
<link rel="stylesheet" href="../assets/trade_space_inspector.css">
<script defer src="../assets/trade_space_inspector.js"></script></head>
<body data-inspector-page="block"><main>
<p><a href="{html.escape(index_href)}">← Inspector index</a></p>
<h1>Retained common-physical block</h1>
<p class="status">Bank <code>{html.escape(block.bank_id)}</code> · case
<code>{html.escape(block.case_id)}</code>. Stored values and typed statuses are
displayed verbatim; browser code only dereferences the chosen selection.</p>
<p class="links"><a href="{html.escape(raw_href)}">Canonical V4.6 raw shard</a>
<a href="{html.escape(numeric_href)}">Full retained comparison export</a></p>
<p>Stable repository source path:
<code>{html.escape(str(payload["raw_source_repo_path"]))}</code>. This path remains
visible when an isolated derived render cannot resolve the canonical sibling link.</p>
<form id="inspector-form"><label>Task<select id="task-select"></select></label>
<label>Mechanism<select id="arm-select"></select></label>
<button type="submit">Load stored selection</button></form>
<p id="inspector-state" class="status" role="status" aria-live="polite"></p>
<section id="selection-output"></section>
<h2>Exact selected canonical projection</h2><pre id="selection-json"></pre>
<noscript><p class="error">JavaScript is disabled. The exact bounded payload remains
embedded below and the canonical raw-shard link remains available.</p></noscript>
</main><script id="trade-space-inspector-data" type="application/json">{_script_json(payload)}</script>
</body></html>"""


def iter_trade_space_inspector_documents(
    catalog: Mapping[str, Any],
) -> Iterator[tuple[str, str]]:
    """Yield compact index/assets then one bounded self-contained block at a time."""
    plan = _plan(catalog)
    index_text = strict_json(plan.index, indent=None) + "\n"
    yield "inspector/catalog.json", index_text
    yield from sorted(trade_space_inspector_assets().items())
    index_html = _index_html(plan.index)
    if len(index_html.encode()) > MAX_DOCUMENT_BYTES:
        raise TradeSpaceInspectorError("inspector index HTML exceeds byte bound")
    yield "inspector/index.html", index_html
    for block in plan.blocks:
        payload = _block_payload(block, catalog)
        payload["index_sha256"] = plan.index["sha256"]
        body = {key: value for key, value in payload.items() if key != "sha256"}
        payload["sha256"] = _digest(body)
        document = _block_html(block, payload)
        if len(document.encode()) > MAX_DOCUMENT_BYTES:
            raise TradeSpaceInspectorError(
                f"inspector block exceeds byte bound: {block.raw_shard}"
            )
        yield block.path, document


__all__ = [
    "INSPECTOR_BLOCK_SCHEMA",
    "INSPECTOR_INDEX_SCHEMA",
    "MAX_DOCUMENT_BYTES",
    "MAX_RECORDS_PER_BLOCK",
    "MAX_TASKS_PER_BLOCK",
    "REGISTERED_CLOSEOUT_ROOT",
    "REGISTERED_INTEGRATED_SOURCE_ROOT",
    "TradeSpaceInspectorError",
    "build_trade_space_inspector_index",
    "iter_trade_space_inspector_documents",
    "trade_space_inspector_assets",
    "trade_space_inspector_paths",
]
