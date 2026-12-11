#!/usr/bin/env python3
"""Execute and retain the fixed V4.6 planning calibration before evaluation."""

from __future__ import annotations

import argparse
import gzip
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from inequality_mechanisms.adapters.ompl._availability import ompl_version_string
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.integrated_calibration import (
    EDGE_SAMPLE_LADDER,
    GRID_LADDER,
    MAX_CALIBRATION_WORKERS,
    compare_integrated_planning_levels,
    iter_integrated_planning_calibration,
    resolve_integrated_planning_calibration,
)
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    CALIBRATION_BYTE_LIMIT,
    INTEGRATED_CALIBRATION_REL,
    INTEGRATED_CALIBRATION_STREAM_SCHEMA,
    INTEGRATED_EVALUATION_DEFAULTS_REL,
    INTEGRATED_EVALUATION_REL,
    INTEGRATED_EVALUATION_SCHEMA,
    MAX_CALIBRATION_LINE_BYTES,
    integrated_evaluation_digest,
    load_integrated_calibration_report,
    load_integrated_evaluation,
    load_verified_flow_identity,
    validate_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    BANK_REL,
    load_integrated_task_bank,
)

ROOT = CANONICAL_REPO_ROOT
PORTFOLIO = Path(
    "results/v4_review/v4_2c_ompl_planner_portfolio/stage_b/calibration_selection.json"
)


def _git(*args: str) -> str:
    return subprocess.run(
        ("git", "-C", str(ROOT), *args),
        capture_output=True,
        check=True,
        text=True,
    ).stdout.strip()


def _input_config_fields() -> dict[str, Any]:
    flow_digest, flow_dt = load_verified_flow_identity(ROOT)
    version = ompl_version_string()
    return {
        "schema_version": INTEGRATED_EVALUATION_SCHEMA,
        "defaults_sha256": sha256_file(
            ROOT / INTEGRATED_EVALUATION_DEFAULTS_REL, max_bytes=16_384
        ),
        "flow_package_digest": flow_digest,
        "flow_dt": flow_dt,
        "tracking_dt": 0.01,
        "ompl": {
            "status": "capability_not_available"
            if version is None
            else "demonstration_required",
            "version": version,
            "portfolio_selection_sha256": (
                None
                if version is None
                else sha256_file(ROOT / PORTFOLIO, max_bytes=1_000_000)
            ),
        },
    }


def _record(stream: gzip.GzipFile, kind: str, data: dict[str, Any]) -> None:
    row = (
        strict_json(
            {
                "schema_version": INTEGRATED_CALIBRATION_STREAM_SCHEMA,
                "record_kind": kind,
                "payload": data,
            },
            indent=None,
        )
        + "\n"
    ).encode("utf-8")
    if len(row) > MAX_CALIBRATION_LINE_BYTES:
        raise ValueError("calibration record exceeds the line ceiling")
    stream.write(row)


def _summary(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "config_path": INTEGRATED_EVALUATION_REL.as_posix(),
        "config_digest": integrated_evaluation_digest(result),
        "calibration_path": INTEGRATED_CALIBRATION_REL.as_posix(),
        "calibration_sha256": result["calibration_sha256"],
        "source_revision": result["source_revision"],
        "grid_n": result["grid_n"],
        "edge_n_samples": result["edge_n_samples"],
        "planning_resolution_status": result["planning_resolution_status"],
        "flow_dt": result["flow_dt"],
        "ompl_status": result["ompl"]["status"],
    }


def _write_config(config_path: Path, config: dict[str, Any]) -> None:
    with tempfile.NamedTemporaryFile(
        dir=config_path.parent, prefix=".v4-6-config-", delete=False
    ) as out:
        path = Path(out.name)
        try:
            out.write((strict_json(config) + "\n").encode("utf-8"))
            out.flush()
            os.fsync(out.fileno())
            os.link(path, config_path, follow_symlinks=False)
        finally:
            path.unlink()


def _freeze(*, workers: int = 1) -> dict[str, Any]:
    raw_path = ROOT / INTEGRATED_CALIBRATION_REL
    config_path = ROOT / INTEGRATED_EVALUATION_REL
    for path in (raw_path, config_path):
        if path.exists() or path.is_symlink():
            raise ValueError(f"refusing to overwrite {path.name}")
        if path.parent.resolve(strict=True) != path.parent:
            raise ValueError(
                "calibration parent must be the canonical config directory"
            )
    if _git("status", "--porcelain", "--untracked-files=all"):
        raise ValueError(
            "calibration requires a clean source commit and committed task bank"
        )
    revision = _git("rev-parse", "HEAD")
    _git("cat-file", "-e", f"{revision}:{BANK_REL.as_posix()}")
    bank = load_integrated_task_bank(ROOT)
    locked = {
        **_input_config_fields(),
        "source_revision": revision,
        "task_bank_digest": bank["sha256"],
    }
    levels: dict[tuple[int, int], list[dict[str, Any]]] = {}
    g33, g65, g129 = GRID_LADDER
    base_samples, fine_samples = EDGE_SAMPLE_LADDER

    with tempfile.NamedTemporaryFile(
        dir=raw_path.parent, prefix=".v4-6-calibration-", delete=False
    ) as out:
        temporary = Path(out.name)
        try:
            with gzip.GzipFile(fileobj=out, mode="wb", filename="", mtime=0) as stream:

                def collect(grid: int, samples: int) -> None:
                    retained: list[dict[str, Any]] = []
                    for item in iter_integrated_planning_calibration(
                        bank,
                        grid_n=grid,
                        edge_n_samples=samples,
                        repo_root=ROOT,
                        workers=workers,
                    ):
                        _record(stream, "arm_task", item)
                        retained.append(
                            {
                                **item,
                                "policies": {
                                    name: {
                                        "status": item["policies"][name]["status"],
                                        "objective_cost": item["policies"][name][
                                            "objective_cost"
                                        ],
                                    }
                                    for name in ("dijkstra", "astar")
                                },
                            }
                        )
                    levels[grid, samples] = retained

                _record(stream, "identity", locked)
                collect(g33, base_samples)
                collect(g65, base_samples)
                comparison = compare_integrated_planning_levels(
                    levels[g33, base_samples],
                    levels[g65, base_samples],
                    bank=bank,
                    axis="grid",
                )
                if comparison["passes"]:
                    grid = g33
                else:
                    collect(g129, base_samples)
                    retry = compare_integrated_planning_levels(
                        levels[g65, base_samples],
                        levels[g129, base_samples],
                        bank=bank,
                        axis="grid",
                    )
                    grid = g65 if retry["passes"] else g129
                collect(grid, fine_samples)
                decision = resolve_integrated_planning_calibration(levels, bank=bank)
                _record(stream, "decision", decision)
            out.flush()
            os.fsync(out.fileno())
            if _git("rev-parse", "HEAD") != revision or _git(
                "status",
                "--porcelain",
                "--untracked-files=all",
                "--",
                ".",
                f":(exclude){temporary.relative_to(ROOT).as_posix()}",
            ):
                raise ValueError("source changed during planning calibration")
            config = {
                **locked,
                "calibration_sha256": sha256_file(
                    temporary, max_bytes=CALIBRATION_BYTE_LIMIT
                ),
                **{
                    key: decision[key]
                    for key in (
                        "grid_n",
                        "edge_n_samples",
                        "planning_resolution_status",
                    )
                },
            }
            validate_integrated_evaluation(config)
            os.link(temporary, raw_path, follow_symlinks=False)
            _write_config(config_path, config)
        finally:
            temporary.unlink()
    return _summary(config)


def _verify() -> dict[str, Any]:
    config = load_integrated_evaluation(ROOT)
    load_integrated_calibration_report(
        config, load_integrated_task_bank(ROOT), repo_root=ROOT
    )
    return _summary(config)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--freeze", action="store_true")
    group.add_argument("--verify", action="store_true")
    parser.add_argument(
        "--workers",
        type=int,
        choices=range(1, MAX_CALIBRATION_WORKERS + 1),
        help="parallel case workers for --freeze (default: 1)",
    )
    args = parser.parse_args()
    if args.verify and args.workers is not None:
        parser.error("--workers requires --freeze")
    print(strict_json(_verify() if args.verify else _freeze(workers=args.workers or 1)))


if __name__ == "__main__":
    main()
