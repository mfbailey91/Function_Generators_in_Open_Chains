"""Read-only, synthetic F1 follow-up probes for the December 11 fix review.

Usage: python ray_isotropic_acceptance.py /path/to/reviewed/checkout
The script mutates only in-memory records. It does not edit repository files.
"""
from __future__ import annotations

import copy
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import numpy as np

REPO = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(REPO / "src"))

from inequality_mechanisms.audits import v4_4_artifact as audit
from inequality_mechanisms.experiments.v4.intrinsic_velocity import velocity_smoke_record
from inequality_mechanisms.transmission_geometry.differential import rank_report
from inequality_mechanisms.transmission_geometry.snapshot import (
    KinematicGeometrySnapshot,
    METRIC_STATUS_AVAILABLE,
)


def record_for(jacobian):
    identity = np.eye(2)
    rows = lambda m: tuple(tuple(float(x) for x in r) for r in m)
    inverse = np.linalg.inv(jacobian)
    snapshot = KinematicGeometrySnapshot(
        u=(0.0, 0.0), q=(0.0, 0.0), x=(1.0, 1.0),
        j_u_to_q=rows(jacobian), j_q_to_x=rows(identity),
        j_u_to_x=rows(jacobian), rank_u_to_q=rank_report(jacobian),
        rank_q_to_x=rank_report(identity), rank_u_to_x=rank_report(jacobian),
        actuator_weight=rows(identity), actuator_metric_on_q=rows(inverse.T @ inverse),
        mobility_on_q=rows(jacobian @ jacobian.T),
        mobility_on_x=rows(jacobian @ jacobian.T),
        metric_status=METRIC_STATUS_AVAILABLE,
        provenance={"fixture": "synthetic December 11 review follow-up"},
    )
    item = SimpleNamespace(
        row=SimpleNamespace(snapshot=snapshot), source_failure_code=None,
        identity=SimpleNamespace(
            case_id="review_synthetic", q_sample_id="review_synthetic",
            mechanism_id="fourbar", mechanism_pair_id="review_synthetic",
            grid_index=(0, 0), source_relpath="synthetic", config_digest="0" * 64,
            source_revision="0" * 40,
        ),
    )
    record = velocity_smoke_record(item, audit.load_velocity_config())
    audit.verify_velocity_record(record)
    return record


def disposition(record):
    try:
        audit.verify_velocity_record(record)
    except Exception as error:
        return {"accepted": False, "exception": type(error).__name__, "message": str(error)}
    return {"accepted": True}


def exact_peak(jacobian, speed, direction):
    a, b, c, d = (Fraction(float(x)) for x in jacobian.flat)
    x, y = (Fraction(float(x)) for x in direction)
    return float(Fraction(speed) * max(abs(d * x - b * y), abs(a * y - c * x)) / abs(a * d - b * c))


output = {
    "source_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
    "numpy": np.__version__,
    "synthetic_controls_only": True,
    "repository_mutated": False,
    "probes": [],
}
jacobian = np.array([[0.75, 0.5], [0.75, 0.5 + 2.0**-40]])
original = record_for(jacobian)
for factor in (1.00001, 1.00003, 1.0001):
    record = copy.deepcopy(original)
    speed = record["capability"]["directional_ray_speed"]["positive_y"] * factor
    record["capability"]["directional_ray_speed"]["positive_y"] = speed
    output["probes"].append({
        "name": "ray_transport_allowance", "jacobian": jacobian.tolist(),
        "positive_control_accepted": True, "altered_factor": factor,
        "altered_speed": speed,
        "exact_peak_utilization": exact_peak(jacobian, speed, (0, 1)),
        "rate_feasibility_tolerance": audit.RATE_TOLERANCE,
        "negative_control": disposition(record),
    })
jacobian = np.diag([1.0, 1e-12])
record = record_for(jacobian)
original_speed = record["capability"]["isotropic_speed"]
record["capability"]["isotropic_speed"] = original_speed * 1.73
output["probes"].append({
    "name": "isotropic_speed_exceeds_unit_box", "jacobian": jacobian.tolist(),
    "positive_control_accepted": True, "original_speed": original_speed,
    "altered_speed": record["capability"]["isotropic_speed"],
    "exact_positive_y_peak_utilization": exact_peak(jacobian, record["capability"]["isotropic_speed"], (0, 1)),
    "negative_control": disposition(record),
})
print(json.dumps(output, indent=2, allow_nan=False))
