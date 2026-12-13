"""HTML atlas figures and assets for the V4.4 intrinsic velocity package."""

from __future__ import annotations

import gzip
import hashlib
import html
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote

import numpy as np

from inequality_mechanisms.audits.v4_4_artifact import (
    DIRECTIONS,
    POLICIES,
    RATE_POLICIES,
    strict_json,
)
from inequality_mechanisms.audits.v4_4_atlas_artifact import (
    ATLAS_FIGURES,
    PRIMARY_MECHANISM_PAIR,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)

POLYGON_STRIDE = 4
INSPECTOR_SCHEMA_VERSION = "v4.4.velocity_atlas.inspector.v2"
INSPECTOR_PROJECTION_PROFILE = "full_three_arm_directional_ik.v1"
INSPECTOR_INDEX_SCHEMA_VERSION = "v4.4.velocity_atlas.inspector_index.v1"
INSPECTOR_SHARD_SCHEMA_VERSION = "v4.4.velocity_atlas.inspector_shard.v1"
INSPECTOR_SHARDED_PROJECTION_PROFILE = "full_three_arm_directional_ik_sharded.v1"
INSPECTOR_SHARD_AXIS = "grid_i_block"
INSPECTOR_GRID_I_BLOCK_WIDTH = 3
INSPECTOR_SHARD_COUNT = 11
INSPECTOR_ROWS_PER_SHARD = INSPECTOR_GRID_I_BLOCK_WIDTH * 33 * len(FROZEN_MECHANISM_IDS)
INSPECTOR_MAX_SHARD_BYTES = 20_000_000
INSPECTOR_MAX_PACKAGE_FILE_BYTES = 90_000_000
INSPECTOR_UNITS = {
    "velocity": "length_per_normalized_time",
    "actuator_rate": "normalized_actuator_coordinate_rate",
}


def inspector_transport_contract() -> dict[str, Any]:
    """Return the exact prospective corrective inspector transport."""
    return {
        "index_schema_version": INSPECTOR_INDEX_SCHEMA_VERSION,
        "page_schema_version": INSPECTOR_SHARD_SCHEMA_VERSION,
        "projection_profile": INSPECTOR_SHARDED_PROJECTION_PROFILE,
        "shard_axis": INSPECTOR_SHARD_AXIS,
        "grid_i_block_width": INSPECTOR_GRID_I_BLOCK_WIDTH,
        "grid_shape": [33, 33],
        "expected_shards_per_case": INSPECTOR_SHARD_COUNT,
        "expected_rows_per_shard": INSPECTOR_ROWS_PER_SHARD,
        "expected_physical_samples_per_shard": 99,
        "expected_ik_requests_per_shard": INSPECTOR_ROWS_PER_SHARD * 24,
        "max_shard_bytes": INSPECTOR_MAX_SHARD_BYTES,
        "max_package_file_bytes": INSPECTOR_MAX_PACKAGE_FILE_BYTES,
        "html_transport": "catalog_links_to_bounded_inline_shard_pages",
        "external_transport": "deterministic_gzip_json",
        "shards": [
            {
                "shard_id": f"i_{start:02d}_{start + 2:02d}",
                "grid_i_start": start,
                "grid_i_end": start + 2,
                "data_path": (
                    f"inspector/shards/i_{start:02d}_{start + 2:02d}.json.gz"
                ),
                "html_path": (f"inspector/shards/i_{start:02d}_{start + 2:02d}.html"),
            }
            for start in range(0, 33, INSPECTOR_GRID_I_BLOCK_WIDTH)
        ],
    }


_ATLAS_JS = r"""
(() => {
  'use strict';
  const EXPECTED_SCHEMA = 'v4.4.velocity_atlas.inspector.v2';
  const EXPECTED_PROFILE = 'full_three_arm_directional_ik.v1';
  const SHARD_SCHEMA = 'v4.4.velocity_atlas.inspector_shard.v1';
  const SHARD_PROFILE = 'full_three_arm_directional_ik_sharded.v1';

  function requireUnique(items, description) {
    if (items.length !== 1) {
      throw new Error(description + ': expected exactly one record, found ' +
        items.length);
    }
    return items[0];
  }

  function selectedMetric(capability, metric, direction) {
    if (metric === 'isotropic_speed') {
      return {name: metric, direction: null, status: capability.status,
        value: capability.isotropic_speed};
    }
    if (metric !== 'directional_support' && metric !== 'directional_ray_speed') {
      throw new Error('unknown capability metric ' + metric);
    }
    return {name: metric, direction,
      status: capability.direction_status[direction],
      value: capability[metric][direction]};
  }

  function selectPacket(data, selection) {
    const profileOk =
      (data.schema_version === EXPECTED_SCHEMA &&
       data.projection_profile === EXPECTED_PROFILE) ||
      (data.schema_version === SHARD_SCHEMA &&
       data.projection_profile === SHARD_PROFILE);
    if (!profileOk) {
      throw new Error('unsupported inspector projection profile');
    }
    if (!data.mechanism_ids.includes(selection.mechanism_id || data.mechanism_ids[0])) {
      throw new Error('unknown mechanism selection');
    }
    if (!data.directions.includes(selection.direction)) {
      throw new Error('unknown direction ' + selection.direction);
    }
    if (!data.ik_policies.includes(selection.ik_policy)) {
      throw new Error('unknown IK policy ' + selection.ik_policy);
    }
    if (!data.rate_policies.includes(selection.rate_policy)) {
      throw new Error('unknown rate policy ' + selection.rate_policy);
    }
    const rows = data.mechanism_ids.map(mechanism => requireUnique(
      data.rows.filter(row => row.q_sample_id === selection.q_sample_id &&
        row.mechanism_id === mechanism),
      'sample ' + selection.q_sample_id + ', mechanism ' + mechanism
    ));
    const gridKey = JSON.stringify(rows[0].grid_index);
    if (rows.some(row => JSON.stringify(row.grid_index) !== gridKey)) {
      throw new Error('selected arms disagree on grid identity');
    }
    const arms = {};
    rows.forEach(row => {
      const request = requireUnique(row.ik_requests.filter(item =>
        item.direction === selection.direction &&
        item.policy === selection.ik_policy &&
        item.rate_policy === selection.rate_policy),
      'IK selection for ' + row.mechanism_id);
      const cap = row.capability;
      arms[row.mechanism_id] = {
        mechanism_id: row.mechanism_id,
        primary_eligible: row.primary_eligible,
        physical_status: cap.status,
        rank: cap.rank,
        capability: {
          metric: selectedMetric(cap, selection.metric, selection.direction),
          direction_vector: cap.directions[selection.direction],
          direction_status: cap.direction_status[selection.direction],
          directional_support: cap.directional_support[selection.direction],
          directional_ray_speed: cap.directional_ray_speed[selection.direction]
        },
        ik: request
      };
    });
    return {status: 'ok', case_id: data.case_id,
      q_sample_id: selection.q_sample_id, grid_index: rows[0].grid_index,
      selection, units: data.units, arms};
  }

  function shown(value) {
    if (value === undefined) return 'not_recorded';
    return JSON.stringify(value);
  }

  function addRow(documentObject, body, label, mechanisms, getter) {
    const tr = documentObject.createElement('tr');
    const th = documentObject.createElement('th');
    th.textContent = label;
    tr.appendChild(th);
    mechanisms.forEach(mechanism => {
      const td = documentObject.createElement('td');
      td.textContent = shown(getter(mechanism));
      tr.appendChild(td);
    });
    body.appendChild(tr);
  }

  function comparisonTable(documentObject, packet, mechanisms) {
    const table = documentObject.createElement('table');
    table.className = 'comparison-inspector';
    const caption = documentObject.createElement('caption');
    caption.textContent = packet.q_sample_id + ' at (i, j) = (' +
      packet.grid_index.join(', ') + ')';
    table.appendChild(caption);
    const head = documentObject.createElement('thead');
    const header = documentObject.createElement('tr');
    ['Field', ...mechanisms].forEach(value => {
      const th = documentObject.createElement('th');
      th.textContent = value;
      header.appendChild(th);
    });
    head.appendChild(header);
    table.appendChild(head);
    const body = documentObject.createElement('tbody');
    const result = mechanism => packet.arms[mechanism].ik.result;
    addRow(documentObject, body, 'Physical status', mechanisms,
      mechanism => packet.arms[mechanism].physical_status);
    addRow(documentObject, body, 'Selected metric status', mechanisms,
      mechanism => packet.arms[mechanism].capability.metric.status);
    addRow(documentObject, body, 'Selected metric value', mechanisms,
      mechanism => packet.arms[mechanism].capability.metric.value);
    addRow(documentObject, body, 'Direction vector', mechanisms,
      mechanism => packet.arms[mechanism].capability.direction_vector);
    addRow(documentObject, body, 'Directional support', mechanisms,
      mechanism => packet.arms[mechanism].capability.directional_support);
    addRow(documentObject, body, 'Directional ray speed', mechanisms,
      mechanism => packet.arms[mechanism].capability.directional_ray_speed);
    addRow(documentObject, body, 'IK request status', mechanisms,
      mechanism => packet.arms[mechanism].ik.status);
    addRow(documentObject, body, 'IK failure code', mechanisms,
      mechanism => packet.arms[mechanism].ik.failure_code);
    addRow(documentObject, body, 'IK failure detail', mechanisms,
      mechanism => packet.arms[mechanism].ik.failure_detail);
    addRow(documentObject, body, 'Solver status', mechanisms,
      mechanism => result(mechanism) && result(mechanism).solver_status);
    addRow(documentObject, body, 'Command status', mechanisms,
      mechanism => result(mechanism) && result(mechanism).command_status);
    addRow(documentObject, body, 'Requested rates', mechanisms,
      mechanism => result(mechanism) && result(mechanism).requested_rates);
    addRow(documentObject, body, 'Commanded rates', mechanisms,
      mechanism => result(mechanism) && result(mechanism).commanded_rates);
    addRow(documentObject, body, 'Achieved velocity', mechanisms,
      mechanism => result(mechanism) && result(mechanism).achieved_velocity);
    addRow(documentObject, body, 'Residual', mechanisms,
      mechanism => result(mechanism) && result(mechanism).residual);
    addRow(documentObject, body, 'Residual norm', mechanisms,
      mechanism => result(mechanism) && result(mechanism).residual_norm);
    addRow(documentObject, body, 'Applied scale', mechanisms,
      mechanism => result(mechanism) && result(mechanism).applied_scale);
    addRow(documentObject, body, 'Requested utilization', mechanisms,
      mechanism => result(mechanism) && result(mechanism).utilization_requested);
    addRow(documentObject, body, 'Commanded utilization', mechanisms,
      mechanism => result(mechanism) && result(mechanism).utilization_commanded);
    addRow(documentObject, body, 'Requested peak utilization', mechanisms,
      mechanism => result(mechanism) && result(mechanism).requested_peak_utilization);
    addRow(documentObject, body, 'Commanded peak utilization', mechanisms,
      mechanism => result(mechanism) && result(mechanism).commanded_peak_utilization);
    table.appendChild(body);
    return table;
  }

  globalThis.V44VelocityAtlas = Object.freeze({selectPacket});
  const dataNode = document.getElementById('atlas-data');
  const sampleSelect = document.getElementById('sample-select');
  const metricSelect = document.getElementById('metric-select');
  const directionSelect = document.getElementById('direction-select');
  const ikPolicySelect = document.getElementById('ik-policy-select');
  const ratePolicySelect = document.getElementById('rate-policy-select');
  const out = document.getElementById('inspector');
  function selection() {
    return {q_sample_id: sampleSelect.value, metric: metricSelect.value,
      direction: directionSelect.value, ik_policy: ikPolicySelect.value,
      rate_policy: ratePolicySelect.value};
  }
  function renderData(data) {
    try {
      const selected = selection();
      if (!selected.q_sample_id) {
        const prompt = document.createElement('p');
        prompt.className = 'inspector-prompt';
        prompt.textContent = 'Choose a physical sample to inspect.';
        out.replaceChildren(prompt);
        return;
      }
      const packet = selectPacket(data, selected);
      const raw = document.createElement('pre');
      raw.className = 'inspector-raw';
      raw.textContent = JSON.stringify(packet, null, 2);
      out.replaceChildren(comparisonTable(document, packet, data.mechanism_ids), raw);
    } catch (error) {
      const raw = document.createElement('pre');
      raw.className = 'inspector-error';
      raw.textContent = JSON.stringify({status: 'selection_error',
        detail: String(error && error.message ? error.message : error)}, null, 2);
      out.replaceChildren(raw);
    }
  }
  const controls = [sampleSelect, metricSelect, directionSelect,
    ikPolicySelect, ratePolicySelect];
  if (dataNode) {
    const data = JSON.parse(dataNode.textContent);
    const render = () => renderData(data);
    controls.forEach(control => control.addEventListener('change', render));
    render();
    return;
  }
  const indexUrl = out && out.dataset && out.dataset.inspectorIndex;
  if (!indexUrl || typeof fetch !== 'function') return;
  let index = null;
  let renderGeneration = 0;
  async function renderRemote() {
    const generation = ++renderGeneration;
    try {
      if (!index) {
        const response = await fetch(indexUrl);
        if (!response.ok) throw new Error('inspector index fetch failed');
        index = await response.json();
      }
      const sampleId = sampleSelect.value;
      const matches = index.shards.filter(shard =>
        shard.q_sample_ids.includes(sampleId));
      const shard = requireUnique(matches, 'inspector shard for ' + sampleId);
      const base = indexUrl.slice(0, indexUrl.lastIndexOf('/') + 1);
      const response = await fetch(base + shard.path);
      if (!response.ok) throw new Error('inspector page fetch failed');
      const data = await response.json();
      if (generation === renderGeneration) renderData(data);
    } catch (error) {
      if (generation !== renderGeneration) return;
      const raw = document.createElement('pre');
      raw.className = 'inspector-error';
      raw.textContent = JSON.stringify({status: 'transport_error',
        detail: String(error && error.message ? error.message : error)}, null, 2);
      out.replaceChildren(raw);
    }
  }
  controls.forEach(control => control.addEventListener('change', renderRemote));
  renderRemote();
})();
""".strip()


def _require_matplotlib() -> Any:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def write_local_assets(root: Path) -> None:
    assets = root / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "atlas.css").write_text(
        """
body{font:16px/1.5 system-ui,sans-serif;color:#24324a;margin:0;padding:24px}
main{max-width:1100px;margin:0 auto}
h1,h2{line-height:1.2}
nav a{margin-right:12px;color:#176a94}
figure{margin:18px 0}
img{max-width:100%;height:auto}
select,button{font:inherit;margin:4px 6px 4px 0}
.table-scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border:1px solid #d7dfe7;padding:6px;text-align:left}
th{background:#edf2f7}
#inspector{background:#f7fafc;border:1px solid #d7dfe7;padding:12px;margin-top:12px}
.comparison-inspector caption{text-align:left;font-weight:700;margin-bottom:8px}
.inspector-raw{overflow:auto;max-height:32rem;background:#fff;padding:8px}
.inspector-error{color:#8b1e2d;background:#fff0f1;padding:8px}
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (assets / "atlas.js").write_text(_ATLAS_JS + "\n", encoding="utf-8")


def finite_color_limits(values: np.ndarray) -> list[float]:
    finite = values[np.isfinite(values)]
    if not finite.size:
        return [0.0, 1.0]
    low, high = float(np.min(finite)), float(np.max(finite))
    if high <= low:
        high = low + max(abs(low) * 1e-12, 1e-12)
    return [low, high]


def _grid_index_mesh(shape: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
    """Map stored ``grid[i, j]`` cells to plot coordinates ``x=i, y=j``."""
    if len(shape) != 2 or any(
        isinstance(value, bool) or not isinstance(value, int) or value <= 0
        for value in shape
    ):
        raise ValueError("grid shape must contain two positive integers")
    return np.meshgrid(np.arange(shape[0]), np.arange(shape[1]), indexing="ij")


def _field_grid(
    records: Sequence[Mapping[str, Any]],
    *,
    mechanism_id: str,
    key: str,
    shape: tuple[int, int] = (33, 33),
    primary_only: bool = True,
) -> np.ndarray:
    grid = np.full(shape, np.nan, dtype=np.float64)
    for row in records:
        if row["mechanism_id"] != mechanism_id:
            continue
        if primary_only and not row.get("primary_eligible"):
            continue
        cap = row["capability"]
        if key == "isotropic_speed":
            value = cap.get("isotropic_speed")
        else:
            value = (cap.get("directional_ray_speed") or {}).get(key)
            status = (cap.get("direction_status") or {}).get(key)
            if status not in {None, "defined", "defined_in_inherited_range"}:
                value = None
        if value is None or not math.isfinite(float(value)):
            continue
        i, j = row["grid_index"]
        grid[int(i), int(j)] = float(value)
    return grid


def write_paired_heatmap(
    path: Path,
    *,
    qq1: np.ndarray,
    qq2: np.ndarray,
    grids: Mapping[str, np.ndarray],
    title: str,
    vmin: float,
    vmax: float,
) -> None:
    plt = _require_matplotlib()
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 3.6), squeeze=False)
    for ax, key in zip(axes[0], PRIMARY_MECHANISM_PAIR, strict=True):
        mesh = ax.pcolormesh(
            qq1,
            qq2,
            grids[key],
            shading="nearest",
            cmap="viridis",
            vmin=vmin,
            vmax=vmax,
        )
        ax.set_title(key)
        ax.set_xlabel("mounted-Q grid index i")
        ax.set_ylabel("mounted-Q grid index j")
        ax.set_aspect("equal")
        fig.colorbar(mesh, ax=ax, fraction=0.046, pad=0.04)
    fig.suptitle(title)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=110)
    plt.close(fig)


def write_identity_heatmap(
    path: Path,
    *,
    qq1: np.ndarray,
    qq2: np.ndarray,
    grid: np.ndarray,
    title: str,
    vmin: float,
    vmax: float,
) -> None:
    plt = _require_matplotlib()
    fig, ax = plt.subplots(figsize=(4.2, 3.6))
    mesh = ax.pcolormesh(
        qq1, qq2, grid, shading="nearest", cmap="viridis", vmin=vmin, vmax=vmax
    )
    ax.set_title(title)
    ax.set_xlabel("mounted-Q grid index i")
    ax.set_ylabel("mounted-Q grid index j")
    ax.set_aspect("equal")
    fig.colorbar(mesh, ax=ax, fraction=0.046, pad=0.04)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=110)
    plt.close(fig)


def write_status_heatmap(
    path: Path,
    *,
    records: Sequence[Mapping[str, Any]],
    shape: tuple[int, int] = (33, 33),
) -> None:
    plt = _require_matplotlib()
    labels = {
        "regular": 0.0,
        "near_singular": 1.0,
        "bounded_rank_deficient": 2.0,
        "bounded_zero_rank": 3.0,
    }
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 3.6), squeeze=False)
    qq1, qq2 = _grid_index_mesh(shape)
    for ax, mech in zip(axes[0], PRIMARY_MECHANISM_PAIR, strict=True):
        grid = np.full(shape, np.nan)
        for row in records:
            if row["mechanism_id"] != mech:
                continue
            i, j = row["grid_index"]
            grid[int(i), int(j)] = labels.get(row["capability"]["status"], np.nan)
        mesh = ax.pcolormesh(
            qq1,
            qq2,
            grid,
            shading="nearest",
            cmap="tab10",
            vmin=0,
            vmax=3,
        )
        ax.set_title(mech)
        ax.set_xlabel("mounted-Q grid index i")
        ax.set_ylabel("mounted-Q grid index j")
        ax.set_aspect("equal")
        fig.colorbar(mesh, ax=ax, fraction=0.046, pad=0.04)
    fig.suptitle("Physical velocity status")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=110)
    plt.close(fig)


def write_polygon_glyphs(
    path: Path, *, records: Sequence[Mapping[str, Any]], stride: int = POLYGON_STRIDE
) -> None:
    plt = _require_matplotlib()
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 3.6), squeeze=False)
    for ax, mech in zip(axes[0], PRIMARY_MECHANISM_PAIR, strict=True):
        for row in records:
            if row["mechanism_id"] != mech:
                continue
            i, j = row["grid_index"]
            if (i + j) % stride != 0 or not row.get("primary_eligible"):
                continue
            corners = np.asarray(row["capability"]["velocity_corners"], dtype=float)
            center = corners.mean(axis=0)
            centered = corners - center
            scale = np.max(np.linalg.norm(centered, axis=1))
            if scale <= 0:
                continue
            glyph = centered / scale * 0.35
            closed = np.vstack([glyph, glyph[0]])
            ax.plot(i + closed[:, 0], j + closed[:, 1], color="#176a94", linewidth=0.8)
        ax.set_title(mech)
        ax.set_xlabel("mounted-Q grid index i")
        ax.set_ylabel("mounted-Q grid index j")
        ax.set_aspect("equal")
    fig.suptitle("Shape-normalized velocity polygons")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=110)
    plt.close(fig)


def write_true_scale_detail(
    path: Path, *, records: Sequence[Mapping[str, Any]], q_sample_id: str
) -> dict[str, Any] | None:
    selected = [row for row in records if row["q_sample_id"] == q_sample_id]
    if len(selected) < 2:
        return None
    selected = sorted(
        selected, key=lambda row: FROZEN_MECHANISM_IDS.index(row["mechanism_id"])
    )
    plt = _require_matplotlib()
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 3.6), squeeze=False)
    bound = 1.1 * max(
        float(np.max(np.abs(row["capability"]["velocity_corners"])))
        for row in selected[:2]
    )
    bound = max(bound, 1e-12)
    colors = ("#176a94", "#a13e62")
    for ax, row, color in zip(axes[0], selected[:2], colors, strict=True):
        verts = np.asarray(row["capability"]["velocity_corners"], float)
        closed = np.vstack([verts, verts[0]])
        ax.fill(verts[:, 0], verts[:, 1], color=color, alpha=0.15)
        ax.plot(closed[:, 0], closed[:, 1], color=color, linewidth=1.5)
        ax.set_xlim(-bound, bound)
        ax.set_ylim(-bound, bound)
        ax.set_aspect("equal")
        ax.set_title(row["mechanism_id"])
    fig.suptitle(f"True-scale velocity polygons · {q_sample_id}")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return {"force_bounds": {"xlim": [-bound, bound], "ylim": [-bound, bound]}}


def write_comparison_heatmaps(
    path_delta: Path,
    path_ratio: Path,
    *,
    records: Sequence[Mapping[str, Any]],
    shape: tuple[int, int] = (33, 33),
) -> None:
    left = {
        tuple(row["grid_index"]): row
        for row in records
        if row["mechanism_id"] == "fourbar" and row.get("primary_eligible")
    }
    right = {
        tuple(row["grid_index"]): row
        for row in records
        if row["mechanism_id"] == "span_matched_gearbox" and row.get("primary_eligible")
    }
    delta = np.full(shape, np.nan)
    ratio = np.full(shape, np.nan)
    for index, left_row in left.items():
        right_row = right.get(index)
        if right_row is None:
            continue
        va = left_row["capability"]["isotropic_speed"]
        vb = right_row["capability"]["isotropic_speed"]
        if va is None or vb is None:
            continue
        i, j = index
        delta[i, j] = float(va) - float(vb)
        ratio[i, j] = float(va) / float(vb) if float(vb) != 0 else np.nan
    qq1, qq2 = _grid_index_mesh(shape)
    panels: list[tuple[Path, np.ndarray, str]] = [
        (path_delta, delta, "Isotropic speed delta (fourbar - gearbox)"),
        (path_ratio, ratio, "Isotropic speed ratio (fourbar / gearbox)"),
    ]
    for path, field, title in panels:
        lim = finite_color_limits(field)
        write_identity_heatmap(
            path,
            qq1=qq1,
            qq2=qq2,
            grid=field,
            title=title,
            vmin=lim[0],
            vmax=lim[1],
        )


def write_case_figures(
    case_dir: Path, *, records: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    fig_dir = case_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    shape = (33, 33)
    qq1, qq2 = _grid_index_mesh(shape)
    assets: dict[str, Any] = {}
    color_limits: dict[str, list[float]] = {}

    primary = {
        mech: _field_grid(
            records, mechanism_id=mech, key="isotropic_speed", primary_only=True
        )
        for mech in PRIMARY_MECHANISM_PAIR
    }
    vals = np.concatenate(
        [primary[m][np.isfinite(primary[m])] for m in PRIMARY_MECHANISM_PAIR]
    )
    vmin, vmax = finite_color_limits(vals)
    color_limits["isotropic_speed"] = [vmin, vmax]
    write_paired_heatmap(
        fig_dir / "scalar.png",
        qq1=qq1,
        qq2=qq2,
        grids=primary,
        title="Isotropic speed (regular-finite)",
        vmin=vmin,
        vmax=vmax,
    )
    assets["scalar"] = {
        "src": "figures/scalar.png",
        "alt": "isotropic speed",
        "caption": "Primary isotropic speed on regular cells only.",
    }

    identity = _field_grid(
        records,
        mechanism_id="identity_on_shared_q",
        key="isotropic_speed",
        primary_only=False,
    )
    ilim = finite_color_limits(identity)
    color_limits["identity_isotropic_speed"] = ilim
    write_identity_heatmap(
        fig_dir / "identity_scalar.png",
        qq1=qq1,
        qq2=qq2,
        grid=identity,
        title="Identity isotropic speed",
        vmin=ilim[0],
        vmax=ilim[1],
    )
    assets["identity_scalar"] = {
        "src": "figures/identity_scalar.png",
        "alt": "identity isotropic speed",
        "caption": "Identity-on-shared-Q reference with its own full finite range.",
    }

    write_status_heatmap(fig_dir / "status.png", records=records)
    assets["status"] = {
        "src": "figures/status.png",
        "alt": "status",
        "caption": "Physical velocity status by mechanism.",
    }

    for direction in DIRECTIONS:
        grids = {
            mech: _field_grid(
                records, mechanism_id=mech, key=direction, primary_only=True
            )
            for mech in PRIMARY_MECHANISM_PAIR
        }
        lim = finite_color_limits(
            np.concatenate(
                [grids[m][np.isfinite(grids[m])] for m in PRIMARY_MECHANISM_PAIR]
            )
        )
        color_limits[direction] = lim
        write_paired_heatmap(
            fig_dir / f"{direction}.png",
            qq1=qq1,
            qq2=qq2,
            grids=grids,
            title=f"Ray speed: {direction}",
            vmin=lim[0],
            vmax=lim[1],
        )
        assets[direction] = {
            "src": f"figures/{direction}.png",
            "alt": direction,
            "caption": f"Primary ray speed ({direction}) on regular-finite cells.",
        }
        diag = {
            mech: _field_grid(
                records, mechanism_id=mech, key=direction, primary_only=False
            )
            for mech in PRIMARY_MECHANISM_PAIR
        }
        dlim = finite_color_limits(
            np.concatenate(
                [diag[m][np.isfinite(diag[m])] for m in PRIMARY_MECHANISM_PAIR]
            )
        )
        name = f"{direction}_diagnostic"
        write_paired_heatmap(
            fig_dir / f"{name}.png",
            qq1=qq1,
            qq2=qq2,
            grids=diag,
            title=f"Diagnostic full-finite ray speed: {direction}",
            vmin=dlim[0],
            vmax=dlim[1],
        )
        assets[name] = {
            "src": f"figures/{name}.png",
            "alt": name,
            "caption": (
                f"Diagnostic {direction} including near-singular finite values."
            ),
        }

    write_polygon_glyphs(fig_dir / "polygons.png", records=records)
    assets["polygons"] = {
        "src": "figures/polygons.png",
        "alt": "polygons",
        "caption": "Shape-normalized velocity polygons (not magnitude).",
    }

    detail_rows = sorted(
        (
            row
            for row in records
            if row["mechanism_id"] == "fourbar" and row.get("primary_eligible")
        ),
        key=lambda row: (
            sum(abs(int(v) - 16) for v in row["grid_index"]),
            tuple(row["grid_index"]),
        ),
    )
    if detail_rows:
        write_true_scale_detail(
            fig_dir / "true_scale_detail.png",
            records=records,
            q_sample_id=str(detail_rows[0]["q_sample_id"]),
        )
    else:
        # Placeholder empty figure for inventory completeness.
        plt = _require_matplotlib()
        fig, ax = plt.subplots()
        ax.set_axis_off()
        fig.savefig(fig_dir / "true_scale_detail.png", dpi=110)
        plt.close(fig)
    assets["true_scale_detail"] = {
        "src": "figures/true_scale_detail.png",
        "alt": "true scale detail",
        "caption": "True-scale paired velocity polygons near grid center.",
    }

    write_comparison_heatmaps(
        fig_dir / "delta.png", fig_dir / "ratio.png", records=records
    )
    assets["delta"] = {
        "src": "figures/delta.png",
        "alt": "delta",
        "caption": "Paired isotropic-speed difference on regular cells.",
    }
    assets["ratio"] = {
        "src": "figures/ratio.png",
        "alt": "ratio",
        "caption": "Paired isotropic-speed ratio on regular cells.",
    }
    if set(assets) != set(ATLAS_FIGURES):
        raise ValueError(f"figure inventory mismatch: {sorted(assets)}")
    return {"assets": assets, "color_limits": color_limits}


_INSPECTOR_RESULT_FIELDS = (
    "solver_status",
    "physical_status",
    "command_status",
    "requested_rates",
    "commanded_rates",
    "requested_achieved_velocity",
    "achieved_velocity",
    "requested_residual",
    "requested_residual_norm",
    "residual",
    "residual_norm",
    "applied_scale",
    "utilization_requested",
    "utilization_commanded",
    "requested_peak_utilization",
    "commanded_peak_utilization",
    "requested_feasible",
    "commanded_feasible",
    "damping",
)


def _project_ik_request(request: Mapping[str, Any]) -> dict[str, Any]:
    result = request["result"]
    projected_result = (
        None
        if result is None
        else {field: result[field] for field in _INSPECTOR_RESULT_FIELDS}
    )
    return {
        "direction": request["direction"],
        "policy": request["policy"],
        "rate_policy": request["rate_policy"],
        "status": request["status"],
        "failure_code": request["failure_code"],
        "failure_detail": request["failure_detail"],
        "target_velocity": request["target_velocity"],
        "result": projected_result,
    }


def _project_ik_requests(requests: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    expected = {
        (direction, policy, rate_policy)
        for direction in DIRECTIONS
        for policy in POLICIES
        for rate_policy in RATE_POLICIES
    }
    indexed: dict[tuple[str, str, str], Mapping[str, Any]] = {}
    for request in requests:
        key = (
            str(request["direction"]),
            str(request["policy"]),
            str(request["rate_policy"]),
        )
        if key in indexed:
            raise ValueError(f"duplicate inspector IK request {key}")
        indexed[key] = request
    if set(indexed) != expected:
        missing = sorted(expected - set(indexed))
        extra = sorted(set(indexed) - expected)
        raise ValueError(
            f"inspector IK request coverage mismatch: {missing=}, {extra=}"
        )
    return [
        _project_ik_request(indexed[(direction, policy, rate_policy)])
        for direction in DIRECTIONS
        for policy in POLICIES
        for rate_policy in RATE_POLICIES
    ]


def _legacy_positive_x(
    projected_requests: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Retain the old compact field for pinned historical-reader compatibility."""
    compact = []
    for request in projected_requests:
        if request["direction"] != "positive_x":
            continue
        result = request["result"]
        compact.append(
            {
                "policy": request["policy"],
                "rate_policy": request["rate_policy"],
                "status": request["status"],
                "failure_code": request["failure_code"],
                "requested_peak": None
                if result is None
                else result["requested_peak_utilization"],
                "commanded_peak": None
                if result is None
                else result["commanded_peak_utilization"],
                "residual_norm": None if result is None else result["residual_norm"],
            }
        )
    return compact


def _inspector_rows(records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    compact = []
    ordered = sorted(
        records,
        key=lambda row: (
            int(row["grid_index"][0]),
            int(row["grid_index"][1]),
            FROZEN_MECHANISM_IDS.index(str(row["mechanism_id"])),
        ),
    )
    for row in ordered:
        capability = row["capability"]
        ik_requests = _project_ik_requests(row["ik_requests"])
        compact.append(
            {
                "q_sample_id": row["q_sample_id"],
                "grid_index": row["grid_index"],
                "mechanism_id": row["mechanism_id"],
                "primary_eligible": row["primary_eligible"],
                "capability": {
                    "status": capability["status"],
                    "rank": capability["rank"],
                    "isotropic_speed": capability["isotropic_speed"],
                    "directions": capability["directions"],
                    "direction_status": capability["direction_status"],
                    "directional_support": capability["directional_support"],
                    "directional_ray_speed": capability["directional_ray_speed"],
                    "rate_limits": capability["rate_limits"],
                    "velocity_corners": capability["velocity_corners"],
                },
                "ik_requests": ik_requests,
                "ik_positive_x": _legacy_positive_x(ik_requests),
            }
        )
    return compact


def inspector_payload(
    *, case_id: str, records: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Build the complete three-arm corrective inspector projection."""
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in records:
        mechanism = str(row["mechanism_id"])
        if mechanism not in FROZEN_MECHANISM_IDS:
            raise ValueError(f"unknown inspector mechanism {mechanism!r}")
        grouped.setdefault(str(row["q_sample_id"]), []).append(row)
    if not grouped:
        raise ValueError("inspector requires at least one physical sample")
    expected_mechanisms = set(FROZEN_MECHANISM_IDS)
    for sample_id, sample_rows in grouped.items():
        mechanisms = [str(row["mechanism_id"]) for row in sample_rows]
        if len(mechanisms) != len(set(mechanisms)):
            raise ValueError(f"duplicate inspector arm for sample {sample_id}")
        if set(mechanisms) != expected_mechanisms:
            raise ValueError(f"incomplete three-arm inspector sample {sample_id}")
        grid_indices = {tuple(row["grid_index"]) for row in sample_rows}
        if len(grid_indices) != 1:
            raise ValueError(f"inspector arms disagree on grid index for {sample_id}")
    return {
        "schema_version": INSPECTOR_SCHEMA_VERSION,
        "projection_profile": INSPECTOR_PROJECTION_PROFILE,
        "case_id": case_id,
        "mechanism_ids": list(FROZEN_MECHANISM_IDS),
        "directions": list(DIRECTIONS),
        "ik_policies": list(POLICIES),
        "rate_policies": list(RATE_POLICIES),
        "units": dict(INSPECTOR_UNITS),
        "rows": _inspector_rows(records),
    }


def _sharded_inspector_payload(
    *, case_id: str, records: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    payload = inspector_payload(case_id=case_id, records=records)
    payload["schema_version"] = INSPECTOR_SHARD_SCHEMA_VERSION
    payload["projection_profile"] = INSPECTOR_SHARDED_PROJECTION_PROFILE
    for row in payload["rows"]:
        row.pop("ik_positive_x")
    return payload


def _write_sharded_inspector(
    case_dir: Path,
    *,
    case_id: str,
    records: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    inspector_dir = case_dir / "inspector"
    shards_dir = inspector_dir / "shards"
    shards_dir.mkdir(parents=True, exist_ok=True)
    shards: list[dict[str, Any]] = []
    total_rows = 0
    total_samples = 0
    contract = inspector_transport_contract()
    for declared in contract["shards"]:
        grid_i_start = int(declared["grid_i_start"])
        grid_i_end = int(declared["grid_i_end"])
        page_records = [
            row
            for row in records
            if grid_i_start <= int(row["grid_index"][0]) <= grid_i_end
        ]
        payload = _sharded_inspector_payload(case_id=case_id, records=page_records)
        if len(payload["rows"]) != INSPECTOR_ROWS_PER_SHARD:
            raise ValueError(
                f"inspector {declared['shard_id']} expected "
                f"{INSPECTOR_ROWS_PER_SHARD} rows"
            )
        sample_ids = sorted({str(row["q_sample_id"]) for row in payload["rows"]})
        if len(sample_ids) != INSPECTOR_GRID_I_BLOCK_WIDTH * 33:
            raise ValueError(
                f"inspector {declared['shard_id']} sample coverage changed"
            )
        canonical = (strict_json(payload) + "\n").encode("utf-8")
        inline_payload = strict_json(payload, indent=None)
        sample_options = '<option value="">Choose a sample</option>' + "".join(
            f'<option value="{html.escape(sample)}">{html.escape(sample)}</option>'
            for sample in sample_ids
        )
        page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(case_id)} · {html.escape(str(declared["shard_id"]))}</title>
<link rel="stylesheet" href="../../../../assets/atlas.css">
</head><body><main>
<p><a href="../../index.html">Case overview</a></p>
<h1>{html.escape(case_id)} · grid i {grid_i_start}–{grid_i_end}</h1>
<label>Sample <select id="sample-select">{sample_options}</select></label>
<label>Metric <select id="metric-select">
<option value="isotropic_speed">isotropic_speed</option>
<option value="directional_support">directional_support</option>
<option value="directional_ray_speed">directional_ray_speed</option>
</select></label>
<label>Direction <select id="direction-select">{
            "".join(f'<option value="{name}">{name}</option>' for name in DIRECTIONS)
        }</select></label>
<label>IK policy <select id="ik-policy-select">{
            "".join(f'<option value="{name}">{name}</option>' for name in POLICIES)
        }</select></label>
<label>Rate policy <select id="rate-policy-select">{
            "".join(f'<option value="{name}">{name}</option>' for name in RATE_POLICIES)
        }</select></label>
<div id="inspector"></div>
<script id="atlas-data" type="application/json">{inline_payload}</script>
<script>(()=>{{const s=document.getElementById('sample-select');
const q=decodeURIComponent(location.hash.slice(1));
if(q&&Array.from(s.options).some(o=>o.value===q))s.value=q;}})();</script>
<script src="../../../../assets/atlas.js"></script>
</main></body></html>
"""
        html_bytes = page.encode("utf-8")
        if len(html_bytes) > INSPECTOR_MAX_SHARD_BYTES:
            raise ValueError(
                f"inspector page {declared['html_path']} exceeds frozen "
                f"{INSPECTOR_MAX_SHARD_BYTES}-byte ceiling"
            )
        data_path = case_dir / str(declared["data_path"])
        with (
            data_path.open("wb") as raw,
            gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream,
        ):
            stream.write(canonical)
        data_size = data_path.stat().st_size
        if data_size > INSPECTOR_MAX_SHARD_BYTES:
            raise ValueError(
                f"inspector data {declared['data_path']} exceeds frozen "
                f"{INSPECTOR_MAX_SHARD_BYTES}-byte ceiling"
            )
        with data_path.open("rb") as stream:
            data_bytes = stream.read(INSPECTOR_MAX_SHARD_BYTES + 1)
        if len(data_bytes) != data_size:
            raise ValueError(
                f"inspector data {declared['data_path']} changed while hashing"
            )
        html_path = case_dir / str(declared["html_path"])
        html_path.write_bytes(html_bytes)
        shards.append(
            {
                **declared,
                "n_rows": len(payload["rows"]),
                "n_physical_samples": len(sample_ids),
                "q_sample_ids": sample_ids,
                "data_byte_count": len(data_bytes),
                "data_sha256": hashlib.sha256(data_bytes).hexdigest(),
                "html_byte_count": len(html_bytes),
                "html_sha256": hashlib.sha256(html_bytes).hexdigest(),
            }
        )
        total_rows += len(payload["rows"])
        total_samples += len(sample_ids)
    index = {
        "schema_version": INSPECTOR_INDEX_SCHEMA_VERSION,
        "inspector_schema_version": INSPECTOR_SHARD_SCHEMA_VERSION,
        "projection_profile": INSPECTOR_SHARDED_PROJECTION_PROFILE,
        "case_id": case_id,
        "mechanism_ids": list(FROZEN_MECHANISM_IDS),
        "directions": list(DIRECTIONS),
        "ik_policies": list(POLICIES),
        "rate_policies": list(RATE_POLICIES),
        "units": dict(INSPECTOR_UNITS),
        "shard_axis": INSPECTOR_SHARD_AXIS,
        "grid_i_block_width": INSPECTOR_GRID_I_BLOCK_WIDTH,
        "grid_shape": [33, 33],
        "max_shard_bytes": INSPECTOR_MAX_SHARD_BYTES,
        "max_package_file_bytes": INSPECTOR_MAX_PACKAGE_FILE_BYTES,
        "n_rows": total_rows,
        "n_physical_samples": total_samples,
        "shards": shards,
    }
    encoded_index = (strict_json(index) + "\n").encode("utf-8")
    if len(encoded_index) > INSPECTOR_MAX_SHARD_BYTES:
        raise ValueError("inspector index exceeds frozen byte ceiling")
    (inspector_dir / "catalog.json").write_bytes(encoded_index)
    return index


def write_case_package(
    case_dir: Path,
    *,
    case_id: str,
    rows: Sequence[Mapping[str, Any]],
    inspector_transport: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    figures = write_case_figures(case_dir, records=rows)
    sharded = inspector_transport is not None
    if inspector_transport is not None:
        if dict(inspector_transport) != inspector_transport_contract():
            raise ValueError("corrective inspector transport contract changed")
        inspector = None
        inspector_index = _write_sharded_inspector(
            case_dir, case_id=case_id, records=rows
        )
    else:
        inspector = inspector_payload(case_id=case_id, records=rows)
        inspector_index = None
        (case_dir / "inspector.json").write_text(
            strict_json(inspector) + "\n", encoding="utf-8"
        )
    samples = sorted({row["q_sample_id"] for row in rows})
    options = "".join(
        f'<option value="{html.escape(sample)}">{html.escape(sample)}</option>'
        for sample in samples
    )
    metric_options = "".join(
        f'<option value="{html.escape(name)}">{html.escape(name)}</option>'
        for name in (
            "isotropic_speed",
            "directional_support",
            "directional_ray_speed",
        )
    )
    direction_options = "".join(
        f'<option value="{html.escape(name)}">{html.escape(name)}</option>'
        for name in DIRECTIONS
    )
    policy_options = "".join(
        f'<option value="{html.escape(name)}">{html.escape(name)}</option>'
        for name in POLICIES
    )
    rate_policy_options = "".join(
        f'<option value="{html.escape(name)}">{html.escape(name)}</option>'
        for name in RATE_POLICIES
    )
    figure_block = "".join(
        (
            f"<figure><img src='{html.escape(asset['src'])}' "
            f"alt='{html.escape(asset['alt'])}'>"
            f"<figcaption>{html.escape(asset['caption'])}</figcaption></figure>"
        )
        for asset in figures["assets"].values()
    )
    if sharded:
        assert inspector_index is not None
        sample_href = {
            sample: f"{shard['html_path']}#{quote(sample, safe='')}"
            for shard in inspector_index["shards"]
            for sample in shard["q_sample_ids"]
        }
        sample_by_grid = {
            tuple(int(value) for value in row["grid_index"]): str(row["q_sample_id"])
            for row in rows
        }
        grid_links = "".join(
            "<tr>"
            + "".join(
                (
                    f'<td><a href="{html.escape(sample_href[sample])}">'
                    f"({grid_i},{grid_j})</a></td>"
                )
                for grid_j in range(33)
                for sample in (sample_by_grid[(grid_i, grid_j)],)
            )
            + "</tr>"
            for grid_i in range(33)
        )
        controls_block = (
            "<h2>Inspector pages</h2>"
            "<p>Choose an exact grid cell. Each link opens one bounded, "
            "offline-capable inspector shard; no arbitrary sample is selected.</p>"
            f'<div class="table-scroll"><table class="inspector-grid">'
            f"<tbody>{grid_links}</tbody></table></div>"
        )
        inspector_script = ""
    else:
        controls_block = f"""
<label>Sample <select id="sample-select">{options}</select></label>
<label>Metric <select id="metric-select">{metric_options}</select></label>
<label>Direction <select id="direction-select">{direction_options}</select></label>
<label>IK policy <select id="ik-policy-select">{policy_options}</select></label>
<label>Rate policy
<select id="rate-policy-select">{rate_policy_options}</select></label>
<p>Support and ray speed are distinct. The table compares the same selected
direction and inverse/rate policy across all three arms.</p>
<div id="inspector"></div>
"""
        inspector_script = (
            '<script id="atlas-data" type="application/json">'
            f"{strict_json(inspector, indent=None)}</script>"
            '<script src="../../assets/atlas.js"></script>'
        )
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(case_id)} · V4.4 velocity atlas</title>
<link rel="stylesheet" href="../../assets/atlas.css">
</head><body><main>
<p><a href="../../index.html">All cases</a></p>
<h1>{html.escape(case_id)}</h1>
<p>{len(rows)} retained velocity records · three arms · stored-data inspector.</p>
{controls_block}
{figure_block}
{inspector_script}
</main></body></html>
"""
    (case_dir / "index.html").write_text(page, encoding="utf-8")
    summary = {
        "case_id": case_id,
        "n_records": len(rows),
        "assets": figures["assets"],
        "color_limits": figures["color_limits"],
        "samples_href": "velocity_samples.jsonl.gz",
    }
    if sharded:
        assert inspector_index is not None
        summary.update(
            {
                "inspector_index_href": "inspector/catalog.json",
                "n_inspector_shards": len(inspector_index["shards"]),
                "inspector_max_shard_bytes": INSPECTOR_MAX_SHARD_BYTES,
            }
        )
    (case_dir / "summary.json").write_text(
        strict_json(summary) + "\n", encoding="utf-8"
    )
    result = {
        "assets": figures["assets"],
        "color_limits": figures["color_limits"],
        "n_records": len(rows),
    }
    if sharded:
        result.update(
            {
                "inspector_index_href": "inspector/catalog.json",
                "n_inspector_shards": INSPECTOR_SHARD_COUNT,
                "inspector_max_shard_bytes": INSPECTOR_MAX_SHARD_BYTES,
            }
        )
    return result


def write_index_html(
    root: Path,
    *,
    cases: Sequence[Mapping[str, Any]],
    aggregate: Mapping[str, Any],
    config: Mapping[str, Any],
) -> None:
    links = "".join(
        f"<li><a href='{html.escape(case['href'])}'>"
        f"{html.escape(case['case_id'])}</a> · {case['n_records']} records</li>"
        for case in cases
    )
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>V4.4 intrinsic velocity atlas</title>
<link rel="stylesheet" href="assets/atlas.css">
</head><body><main>
<h1>V4.4 intrinsic velocity atlas</h1>
<p>{html.escape(config["no_inference_statement"])}</p>
<p><strong>{aggregate["n_rows"]} rows · {aggregate["n_pairs"]} pairs ·
{aggregate["n_ik_requests"]} IK requests · {len(cases)} cases.</strong></p>
<nav>
<a href="aggregate.json">aggregate</a>
<a href="validation.json">validation</a>
<a href="manifest.json">manifest</a>
</nav>
<h2>Cases</h2>
<ul>{links}</ul>
</main></body></html>
"""
    (root / "index.html").write_text(page, encoding="utf-8")


__all__ = [
    "INSPECTOR_PROJECTION_PROFILE",
    "INSPECTOR_SCHEMA_VERSION",
    "inspector_payload",
    "write_case_figures",
    "write_case_package",
    "write_index_html",
    "write_local_assets",
]
