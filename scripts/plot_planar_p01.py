#!/usr/bin/env python3
"""Render a verified P01 spatial comparison as a standalone PNG."""

from __future__ import annotations

import argparse
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
from matplotlib import colormaps
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import Normalize, TwoSlopeNorm
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter
from numpy.typing import NDArray

from inequality_mechanisms.audits.planar_paths import inspect_planar_run
from inequality_mechanisms.audits.planar_static import verify_planar_static
from inequality_mechanisms.audits.v4_production_guard import (
    _assert_no_symlink_components,
)
from inequality_mechanisms.experiments.planar_paths.protocol import (
    FULL_DOMAIN_ID,
    HISTORICAL_DOMAIN_ID,
    load_planar_protocol,
)
from inequality_mechanisms.experiments.planar_paths.static_study import (
    PACKET,
    STATIC_RUN_ID,
    static_shards,
)
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS

FloatArray = NDArray[np.float64]
Panel = tuple[FloatArray, FloatArray, tuple[float, float, float, float]]


def _output_path(repo: Path, supplied: Path) -> Path:
    path = repo / supplied
    if (
        not path.is_relative_to(repo / PACKET)
        or ".." in path.parts
        or path.suffix.lower() != ".png"
        or not path.parent.is_dir()
    ):
        raise ValueError(f"Choose a new PNG in the existing {PACKET} review packet")
    _assert_no_symlink_components(repo, path, label="P01 derived plot")
    if path.exists():
        raise FileExistsError(path)
    return path


def _read_panel(
    path: Path,
    direction: FloatArray | None,
    metric_index: int,
    effort: FloatArray,
    sheet: str,
) -> Panel:
    with np.load(path, allow_pickle=False) as raw:
        j_xu = raw["j_xu"][:, :2]
        n = int(raw["grid_n"])
        lo = raw["lower"]
        hi = raw["upper"]
        if sheet == "best":
            cells = raw["best_sample_index"]
            selected = raw["best_row"][:, :2, metric_index]
        else:
            mask = raw["sheet"] == (1 if sheet == "positive" else -1)
            cells = raw["sample_index"][mask]
            selected = np.flatnonzero(mask)[:, None]
            selected = np.where(raw["status"][mask, :2] == 0, selected, -1)
    if direction is None:
        actuator_demand = np.linalg.norm(j_xu, axis=2)
    else:
        actuator_demand = np.abs(np.einsum("naij,i->naj", j_xu, direction))
    effort_peak = np.max(
        np.where(actuator_demand > DIRECTION_EPS, actuator_demand / effort, 0.0),
        axis=-1,
    )
    images = np.full((2, n, n), np.nan)
    for arm in range(2):
        available = selected[:, arm] >= 0
        peak = effort_peak[selected[available, arm], arm]
        positive = peak > 0
        images[arm].flat[cells[available][positive]] = 1.0 / peak[positive]
    return (
        images[0],
        images[1],
        (float(lo[0]), float(hi[0]), float(lo[1]), float(hi[1])),
    )


def _plot(
    panels: tuple[Panel, Panel],
    *,
    caption: str,
    source: str,
    predecessor: str,
    metric_title: str,
) -> bytes:
    absolute_max = max(
        float(np.max(arm[np.isfinite(arm)], initial=0.0))
        for panel in panels
        for arm in panel[:2]
    )
    log_ratios = [np.log2(panel[0] / panel[1]) for panel in panels]
    ratio_range = max(
        float(np.max(np.abs(r[np.isfinite(r)]), initial=0.0)) for r in log_ratios
    )
    if not absolute_max:
        raise ValueError("No regular finite positive capacity in the selected panels")
    ratio_range = ratio_range or 1.0
    absolute_norm = Normalize(vmin=0.0, vmax=absolute_max, clip=False)
    ratio_norm = TwoSlopeNorm(vmin=-ratio_range, vcenter=0.0, vmax=ratio_range)
    absolute_cmap = colormaps["viridis"].with_extremes(bad="#dedede")
    ratio_cmap = colormaps["RdBu_r"].with_extremes(bad="#dedede")
    fig = Figure(figsize=(12, 8.8), layout="constrained")
    FigureCanvasAgg(fig)
    axes = fig.subplots(2, 3, sharex=True, sharey=True)
    capacity_artist = ratio_artist = None
    for row, (fourbar, gearbox, extent) in enumerate(panels):
        for column, data in enumerate((fourbar, gearbox)):
            capacity_artist = axes[row, column].imshow(
                data.T,
                origin="lower",
                extent=extent,
                interpolation="nearest",
                norm=absolute_norm,
                cmap=absolute_cmap,
            )
        ratio_artist = axes[row, 2].imshow(
            log_ratios[row].T,
            origin="lower",
            extent=extent,
            interpolation="nearest",
            norm=ratio_norm,
            cmap=ratio_cmap,
        )
        domain = "Historical B" if row == 0 else "Full paired domain"
        axes[row, 0].set_ylabel(f"{domain}\nWorld y (link units)")
    for axis, label in zip(
        axes[0], ("Four-bar", "Span-matched gearbox", "Four-bar / gearbox"), strict=True
    ):
        axis.set_title(label)
    for axis in axes[1]:
        axis.set_xlabel("World x (link units)")
    assert capacity_artist is not None and ratio_artist is not None
    fig.colorbar(
        capacity_artist,
        ax=axes[:, :2],
        shrink=0.75,
        label=f"{metric_title} (normalized force)",
    )
    fig.colorbar(
        ratio_artist,
        ax=axes[:, 2],
        shrink=0.75,
        ticks=np.linspace(-ratio_range, ratio_range, 5),
        format=FuncFormatter(lambda x, _: f"{2**x:.3g}×"),
        label="Force capacity ratio (log scale)",
    )
    fig.suptitle(
        f"{caption}\nGray indicates no eligible regular value in a cell", fontsize=13
    )
    buffer = BytesIO()
    fig.savefig(
        buffer,
        format="png",
        dpi=130,
        metadata={
            "Title": caption,
            "Source": source,
            "Description": f"P01 manifest {predecessor}",
        },
    )
    return buffer.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "output", type=Path, help="new PNG path inside the P01 review packet"
    )
    parser.add_argument("--case", help="registered case ID, default first sorted case")
    parser.add_argument("--bins", type=int, help="frozen Cartesian bin count per axis")
    parser.add_argument(
        "--metric", default="world_plus_y", help="heading ID or isotropic_radius"
    )
    parser.add_argument(
        "--sheet", default="best", choices=("best", "positive", "negative")
    )
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    path = _output_path(repo, args.output)
    protocol = load_planar_protocol(repo)
    p01 = protocol.config["p01_force_atlas"]
    directions: list[dict[str, Any]] = [*p01["directions"], p01["additional_direction"]]
    metric_ids = [*[row["id"] for row in directions], "isotropic_radius"]
    if args.metric not in metric_ids:
        parser.error(
            f"unknown metric {args.metric}; expected one of {', '.join(metric_ids)}"
        )
    index = metric_ids.index(args.metric)
    direction = None
    if index < len(directions):
        direction = np.asarray(directions[index]["world"], dtype=np.float64)
        direction /= np.linalg.norm(direction)
    metric_title = (
        "Isotropic radius" if direction is None else "Directional ray capacity"
    )
    checks = verify_planar_static(repo)
    admission = inspect_planar_run(repo, STATIC_RUN_ID)
    result_root = repo / admission.registered_root
    shards = static_shards(protocol.config)
    case_id = args.case or sorted(protocol.config["matrix"]["case_ids"])[0]
    bins = args.bins or p01["unique_x_grid"]["bins_per_axis_ladder"][-1]
    keys = [
        f"{case_id}/{domain}/cartesian_{bins}"
        for domain in (HISTORICAL_DOMAIN_ID, FULL_DOMAIN_ID)
    ]
    if any(key not in shards for key in keys):
        parser.error(
            "case or Cartesian resolution is outside the frozen spatial roster"
        )
    effort = np.asarray(protocol.config["robot"]["effort_box_each_axis"])
    historical, full = (
        _read_panel(result_root / shards[key], direction, index, effort, args.sheet)
        for key in keys
    )
    caption = f"{case_id} · {args.metric} · {args.sheet} elbow · {bins} bins per axis"
    plot = _plot(
        (historical, full),
        caption=caption,
        source=checks["source_revision"],
        predecessor=checks["manifest_sha256"],
        metric_title=metric_title,
    )
    with path.open("xb") as stream:
        stream.write(plot)
    print(path)


if __name__ == "__main__":
    main()
