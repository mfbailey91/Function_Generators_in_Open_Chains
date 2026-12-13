"""Read the V4.6 evaluation settings that bind calibration and the task bank."""

from __future__ import annotations

import gzip
import hashlib
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.integrated_calibration import (
    EDGE_SAMPLE_LADDER,
    GRID_LADDER,
    resolve_integrated_planning_calibration,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    load_integrated_task_bank,
)

INTEGRATED_EVALUATION_REL = Path("configs/v4/integrated_evaluation_v1.json")
INTEGRATED_EVALUATION_DEFAULTS_REL = Path(
    "configs/v4/integrated_evaluation_defaults_v1.json"
)
INTEGRATED_CALIBRATION_REL = Path(
    "configs/v4/integrated_planning_calibration_v1.jsonl.gz"
)
INTEGRATED_EVALUATION_SCHEMA = "v4.6.integrated_evaluation.v1"
INTEGRATED_CALIBRATION_STREAM_SCHEMA = "v4.6.integrated_planning_calibration_stream.v1"
_FLOW_ROOT = Path("results/v4_review/v4_5_potential_flow")
_PROGRESS_PATH = Path("docs/software/planning/codex/V4_8_COMPLETION/progress.json")
CALIBRATION_BYTE_LIMIT = 90_000_000
MAX_CALIBRATION_LINE_BYTES = 16_000_000
_MAX_CALIBRATION_RECORDS = 290
_OMPL_LOCK = Path(
    "results/v4_review/v4_2c_ompl_planner_portfolio/stage_b/calibration_selection.json"
)
_EVALUATION_FIELDS = {
    "schema_version",
    "source_revision",
    "task_bank_digest",
    "calibration_sha256",
    "defaults_sha256",
    "flow_package_digest",
    "grid_n",
    "edge_n_samples",
    "tracking_dt",
    "flow_dt",
    "planning_resolution_status",
    "ompl",
}


class IntegratedEvaluationConfigError(ValueError):
    """Resolved integrated numerics or evidence identity are missing or changed."""


def integrated_evaluation_digest(config: Mapping[str, Any]) -> str:
    """Canonical SHA-256 for the complete frozen resolved evaluation."""
    return hashlib.sha256(strict_json(config, indent=None).encode("utf-8")).hexdigest()


def _object(path: Path, *, max_bytes: int) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise IntegratedEvaluationConfigError(
            f"required regular input is absent: {path.name}"
        )
    with path.open("rb") as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise IntegratedEvaluationConfigError(f"{path.name} exceeds its byte ceiling")
    value = read_json_text(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise IntegratedEvaluationConfigError(f"{path.name} must contain one object")
    return value


def _digest(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _revision(value: Any) -> bool:
    return (
        isinstance(value, str)
        and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value) is not None
    )


def validate_integrated_evaluation(config: Mapping[str, Any]) -> None:
    """Validate the resolved scope and evidence lock without reading files."""
    if (
        set(config) != _EVALUATION_FIELDS
        or config["schema_version"] != INTEGRATED_EVALUATION_SCHEMA
    ):
        raise IntegratedEvaluationConfigError(
            "resolved evaluation schema or fields changed"
        )
    if not _revision(config["source_revision"]):
        raise IntegratedEvaluationConfigError(
            "calibration must record the exact source revision"
        )
    for field in (
        "task_bank_digest",
        "calibration_sha256",
        "defaults_sha256",
        "flow_package_digest",
    ):
        if not _digest(config[field]):
            raise IntegratedEvaluationConfigError(
                f"{field} must be a canonical SHA-256"
            )
    if type(config["grid_n"]) is not int or config["grid_n"] not in GRID_LADDER:
        raise IntegratedEvaluationConfigError(
            "grid resolution is outside the frozen ladder"
        )
    if (
        type(config["edge_n_samples"]) is not int
        or config["edge_n_samples"] not in EDGE_SAMPLE_LADDER
    ):
        raise IntegratedEvaluationConfigError(
            "edge quadrature is outside the frozen ladder"
        )
    if type(config["tracking_dt"]) is not float or config["tracking_dt"] != 0.01:
        raise IntegratedEvaluationConfigError(
            "tracking timestep differs from the V4.6 contract"
        )
    flow_dt = config["flow_dt"]
    if (
        type(flow_dt) is not float
        or not math.isfinite(flow_dt)
        or not 0.0 < flow_dt <= 0.01
        or not math.isclose(
            20.0 / flow_dt, round(20.0 / flow_dt), rel_tol=0.0, abs_tol=1e-10
        )
    ):
        raise IntegratedEvaluationConfigError(
            "flow timestep is outside the validated horizon"
        )
    if config["planning_resolution_status"] not in (
        "within_tolerance",
        "resolution_limited",
    ):
        raise IntegratedEvaluationConfigError(
            "planning calibration disposition is invalid"
        )
    ompl = config["ompl"]
    if not isinstance(ompl, dict) or set(ompl) != {
        "status",
        "version",
        "portfolio_selection_sha256",
    }:
        raise IntegratedEvaluationConfigError("OMPL capability decision is missing")
    if ompl["status"] == "demonstration_required":
        if (
            not isinstance(ompl["version"], str)
            or not ompl["version"]
            or not _digest(ompl["portfolio_selection_sha256"])
        ):
            raise IntegratedEvaluationConfigError(
                "available OMPL requires inherited portfolio identity"
            )
    elif ompl != {
        "status": "capability_not_available",
        "version": None,
        "portfolio_selection_sha256": None,
    }:
        raise IntegratedEvaluationConfigError(
            "unavailable OMPL must keep the exact capability status"
        )


def load_verified_flow_identity(
    repo_root: Path = CANONICAL_REPO_ROOT,
) -> tuple[str, float]:
    """Require the V4.5 gate and use its verified primary integration timestep."""
    progress = _object(repo_root / _PROGRESS_PATH, max_bytes=2_000_000)
    stage = progress["stages"]["V4.5"]
    if stage["state"] != "internally_complete":
        raise IntegratedEvaluationConfigError("the V4.5 flow evidence gate is open")
    matches = [
        item["files_digest"]
        for item in stage["evidence"]
        if item["root"] == _FLOW_ROOT.as_posix()
    ]
    if len(matches) != 1 or not _digest(matches[0]):
        raise IntegratedEvaluationConfigError("verified full flow identity is absent")
    manifest = _object(repo_root / _FLOW_ROOT / "manifest.json", max_bytes=2_000_000)
    if manifest["files_digest"] != matches[0]:
        raise IntegratedEvaluationConfigError(
            "verified full flow package identity changed"
        )
    from inequality_mechanisms.experiments.v4.potential_flow_contract import (
        load_potential_flow_contract,
    )

    flow = load_potential_flow_contract(repo_root=repo_root)
    return matches[0], float(flow["timing"]["base_dt"])


def load_integrated_evaluation(repo_root: Path = CANONICAL_REPO_ROOT) -> dict[str, Any]:
    """Resolve committed configuration and verify the exact bank/evidence hashes."""
    config = _object(repo_root / INTEGRATED_EVALUATION_REL, max_bytes=16_384)
    validate_integrated_evaluation(config)
    bank = load_integrated_task_bank(repo_root)
    if config["task_bank_digest"] != bank["sha256"]:
        raise IntegratedEvaluationConfigError(
            "resolved evaluation references another task bank"
        )
    calibration = sha256_file(
        repo_root / INTEGRATED_CALIBRATION_REL, max_bytes=CALIBRATION_BYTE_LIMIT
    )
    if config["calibration_sha256"] != calibration:
        raise IntegratedEvaluationConfigError("calibration raw stream digest changed")
    if config["defaults_sha256"] != sha256_file(
        repo_root / INTEGRATED_EVALUATION_DEFAULTS_REL, max_bytes=16_384
    ):
        raise IntegratedEvaluationConfigError(
            "prospective settings changed after calibration"
        )
    digest, dt = load_verified_flow_identity(repo_root)
    if config["flow_package_digest"] != digest or config["flow_dt"] != dt:
        raise IntegratedEvaluationConfigError(
            "validated flow evidence or numerics changed"
        )
    if config["ompl"]["status"] == "demonstration_required" and config["ompl"][
        "portfolio_selection_sha256"
    ] != sha256_file(repo_root / _OMPL_LOCK, max_bytes=1_000_000):
        raise IntegratedEvaluationConfigError(
            "inherited OMPL portfolio selection changed"
        )
    return config


def load_integrated_calibration_report(
    config: Mapping[str, Any],
    bank: Mapping[str, Any],
    *,
    repo_root: Path = CANONICAL_REPO_ROOT,
) -> dict[str, Any]:
    """Replay the exact retained calibration levels and resolution decision."""
    path = repo_root / INTEGRATED_CALIBRATION_REL
    if (
        sha256_file(path, max_bytes=CALIBRATION_BYTE_LIMIT)
        != config["calibration_sha256"]
    ):
        raise IntegratedEvaluationConfigError("calibration raw stream digest changed")
    levels: dict[tuple[int, int], list[dict[str, Any]]] = {}
    level_order: list[tuple[int, int]] = []
    decision: dict[str, Any] | None = None
    identity: dict[str, Any] | None = None
    with gzip.open(path, "rb") as compressed:
        for index in range(_MAX_CALIBRATION_RECORDS + 1):
            line = compressed.readline(MAX_CALIBRATION_LINE_BYTES + 1)
            if not line:
                break
            if (
                index == _MAX_CALIBRATION_RECORDS
                or len(line) > MAX_CALIBRATION_LINE_BYTES
            ):
                raise IntegratedEvaluationConfigError(
                    "calibration inventory or line ceiling exceeded"
                )
            row = read_json_text(line.decode("utf-8"))
            if (
                set(row) != {"schema_version", "record_kind", "payload"}
                or row["schema_version"] != INTEGRATED_CALIBRATION_STREAM_SCHEMA
            ):
                raise IntegratedEvaluationConfigError(
                    "unknown calibration record schema"
                )
            kind, payload = row["record_kind"], row["payload"]
            if index == 0 and kind == "identity":
                identity = payload
            elif decision is None and kind == "arm_task":
                level = payload["grid_n"], payload["edge_n_samples"]
                if not level_order or level_order[-1] != level:
                    if level in levels:
                        raise IntegratedEvaluationConfigError(
                            "calibration level order changed"
                        )
                    level_order.append(level)
                levels.setdefault(level, []).append(payload)
            elif decision is None and kind == "decision":
                decision = payload
            else:
                raise IntegratedEvaluationConfigError(
                    "unexpected or reordered calibration record"
                )
    same_fields = _EVALUATION_FIELDS - {
        "calibration_sha256",
        "grid_n",
        "edge_n_samples",
        "planning_resolution_status",
    }
    if identity is None or identity != {key: config[key] for key in same_fields}:
        raise IntegratedEvaluationConfigError(
            "calibration source/task/config identity changed"
        )
    expected = resolve_integrated_planning_calibration(levels, bank=bank)
    if decision != expected:
        raise IntegratedEvaluationConfigError(
            "retained calibration decision differs from its rows"
        )
    expected_order = [(33, 32), (65, 32)]
    if len(expected["grid_comparisons"]) == 2:
        expected_order.append((129, 32))
    expected_order.append((expected["grid_n"], 64))
    if level_order != expected_order:
        raise IntegratedEvaluationConfigError(
            "calibration levels appear in the wrong order"
        )
    for key in ("grid_n", "edge_n_samples", "planning_resolution_status"):
        if expected[key] != config[key]:
            raise IntegratedEvaluationConfigError(
                "evaluation resolution differs from verified calibration"
            )
    return expected
