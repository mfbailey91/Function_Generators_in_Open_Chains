"""Read-only numerical-verifier probes for the 2026-12-11 code review.

Usage: PYTHONPATH=<repo>/src python v44_numeric_verifier_probes.py <repo>

Synthetic fixtures are explicitly identified. The producer establishes a valid
positive control; each negative control changes stored fields in memory. No
repository source or retained scientific package is written.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import numpy as np

REPO = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(REPO / "src"))

from inequality_mechanisms.audits.v4_4_artifact import (  # noqa: E402
    load_velocity_config,
    verify_velocity_record,
)
from inequality_mechanisms.audits.v4_4_tracking_artifact import (  # noqa: E402
    _assert_live_rank_replay,
    _rank_from_step,
)
from inequality_mechanisms.experiments.v4.intrinsic_velocity import (  # noqa: E402
    velocity_smoke_record,
)
from inequality_mechanisms.transmission_geometry.differential import (  # noqa: E402
    rank_report,
)
from inequality_mechanisms.transmission_geometry.snapshot import (  # noqa: E402
    KinematicGeometrySnapshot,
    METRIC_STATUS_AVAILABLE,
)


def snapshot(jacobian: np.ndarray) -> KinematicGeometrySnapshot:
    identity = np.eye(2)
    rows = lambda a: tuple(tuple(float(v) for v in r) for r in a)
    inverse = np.linalg.inv(jacobian)
    return KinematicGeometrySnapshot(
        u=(0.0, 0.0), q=(0.0, 0.0), x=(1.0, 1.0),
        j_u_to_q=rows(jacobian), j_q_to_x=rows(identity),
        j_u_to_x=rows(jacobian), rank_u_to_q=rank_report(jacobian),
        rank_q_to_x=rank_report(identity), rank_u_to_x=rank_report(jacobian),
        actuator_weight=rows(identity),
        actuator_metric_on_q=rows(inverse.T @ inverse),
        mobility_on_q=rows(jacobian @ jacobian.T),
        mobility_on_x=rows(jacobian @ jacobian.T),
        metric_status=METRIC_STATUS_AVAILABLE,
        provenance={"fixture": "synthetic independent numerical-verifier review"},
    )


def row_for(jacobian: np.ndarray) -> dict:
    item = SimpleNamespace(
        row=SimpleNamespace(snapshot=snapshot(jacobian)), source_failure_code=None,
        identity=SimpleNamespace(
            case_id="review_synthetic", q_sample_id="review_synthetic",
            mechanism_id="fourbar", mechanism_pair_id="review_synthetic",
            grid_index=(0, 0), source_relpath="synthetic", config_digest="0" * 64,
            source_revision="0" * 40,
        ),
    )
    record = velocity_smoke_record(item, load_velocity_config())
    verify_velocity_record(record)
    return record


def acceptance(call) -> dict:
    try:
        call()
    except Exception as error:
        return {"accepted": False, "exception": type(error).__name__, "message": str(error)}
    return {"accepted": True}


def probe_ray() -> dict:
    matrix = np.diag([1.0, 1e-12])
    record = row_for(matrix)
    original = record["capability"]["directional_ray_speed"]["positive_y"]
    record["capability"]["directional_ray_speed"]["positive_y"] = 1.73 * original
    target = np.asarray(record["capability"]["directions"]["positive_y"]) * (1.73 * original)
    return {
        "probe": "ray_exceeds_unit_rate_box", "positive_control_accepted": True,
        "jacobian": matrix.tolist(), "original_ray_speed": original,
        "mutated_ray_speed": 1.73 * original,
        "actual_rate_utilization": float(np.max(np.abs(np.linalg.solve(matrix, target)))),
        "negative_control": acceptance(lambda: verify_velocity_record(record)),
        "source": "src/inequality_mechanisms/audits/v4_4_artifact.py:622-644",
    }


def probe_exact_zero() -> dict:
    matrix = np.diag([1.0, 1e-14])
    record = row_for(matrix)
    result = next(
        request["result"] for request in record["ik_requests"]
        if request["direction"] == "positive_x" and request["policy"] == "exact"
        and request["rate_policy"] == "report_only"
    )
    for prefix in ("requested", "commanded"):
        result[prefix + "_rates"] = [0.0, 0.0]
        result["utilization_" + prefix] = [0.0, 0.0]
        result[prefix + "_weighted_rate_norm"] = 0.0
        result[prefix + "_peak_utilization"] = 0.0
        result[prefix + "_feasible"] = True
        result[prefix + "_saturated_channels"] = []
        result[prefix + "_exceeding_channels"] = []
    result.update(
        requested_achieved_velocity=[0.0, 0.0], achieved_velocity=[0.0, 0.0],
        requested_residual=[1.0, 0.0], residual=[1.0, 0.0],
        requested_residual_norm=1.0, residual_norm=1.0,
        command_status="within_rate_box",
    )
    return {
        "probe": "exact_policy_zero_command", "positive_control_accepted": True,
        "jacobian": matrix.tolist(), "condition": 1e14,
        "expected_rates": [1.0, 0.0], "mutated_rates": [0.0, 0.0],
        "target_velocity": [1.0, 0.0], "achieved_velocity": [0.0, 0.0],
        "negative_control": acceptance(lambda: verify_velocity_record(record)),
        "source": "src/inequality_mechanisms/audits/v4_4_artifact.py:388-392,765-774",
    }


def probe_tracking_diagnostic() -> dict:
    matrix = np.diag([1.0, 1e-12])
    live_report = rank_report(matrix)
    original = live_report.to_dict()
    retained = copy.deepcopy(original)
    retained["singular_values"][-1] *= 0.001
    retained["condition_number"] = retained["singular_values"][0] / retained["singular_values"][-1]
    step = {"rank_reports": {"u_to_x": retained}}
    def verify():
        _rank_from_step(step, "u_to_x", matrix)
        _assert_live_rank_replay(retained, live_report, name="u_to_x")
    return {
        "probe": "tracking_condition_diagnostic_1000x", "jacobian": matrix.tolist(),
        "original_condition": original["condition_number"],
        "mutated_condition": retained["condition_number"],
        "rank_unchanged": retained["rank"] == original["rank"],
        "status_unchanged": "near_singular",
        "negative_control": acceptance(verify),
        "scope": "rank-report algebra plus live rank/status replay helpers; not whole package verification",
        "source": "src/inequality_mechanisms/audits/v4_4_tracking_artifact.py:598-607,681-717",
    }


print(json.dumps({
    "review_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
    "numpy_version": np.__version__,
    "synthetic_controls_only": True,
    "repository_mutated": False,
    "probes": [probe_ray(), probe_exact_zero(), probe_tracking_diagnostic()],
}, indent=2, allow_nan=False))
