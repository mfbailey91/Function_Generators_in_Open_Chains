"""Fresh-root guard and independent algebra checks for the V4.4 smoke package.

The reader never calls the velocity or differential-IK implementation. It
checks finite transport, source identity, the forward box image, directional
quantities, and each explicitly selected inverse/rate policy independently.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.audits.v4_artifact_guard import (
    git_rev_parse_head,
    git_status_porcelain,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench import (
    assert_v4_2b_source_lock,
    iter_retained_atlas_rows,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
    SMOKE_GRID_INDICES,
    SMOKE_SPAN_PAIRS,
    SourceLock,
)

CANONICAL_REPO_ROOT = Path(__file__).resolve().parents[3]
REPO_ROOT = CANONICAL_REPO_ROOT
PACKAGE = "v4_4_velocity_ik_smoke"
OUTPUT_REL = Path("results/v4_review") / PACKAGE
DEFAULT_CONFIG_REL = Path("configs/v4/intrinsic_velocity_v1.json")
CONFIG_SCHEMA = "v4.4.intrinsic_velocity.config.v1"
ROW_SCHEMA = "v4.4.intrinsic_velocity.row.v1"
MANIFEST_SCHEMA = "v4.4.intrinsic_velocity.manifest.v1"
CASE_IDS = tuple(f"span_j1_{a:03d}_j2_{b:03d}" for a, b in SMOKE_SPAN_PAIRS)
DIRECTIONS = ("positive_x", "positive_y", "radial", "tangential")
POLICIES = ("exact", "minimum_norm", "damped_least_squares")
RATE_POLICIES = ("report_only", "uniform_scale")
RATE_TOLERANCE = 32.0 * np.finfo(float).eps
RANGE_TOLERANCE = 64.0 * np.finfo(float).eps
NEAR_SINGULAR_EPS = float(np.finfo(float).eps)
# A conservative binary64 allowance for two-term products, elimination and
# serialization. These bounds are on dimensionless utilization or backward
# error. Neither can be enlarged by a tiny Cartesian speed.
SOLVE_ROUNDOFF = Fraction(64 * NEAR_SINGULAR_EPS)
# Full-rank certificates use the inherited normalized rate feasibility budget
# above one, and the short-solve roundoff budget for saturation below one.
# Neither budget depends on the conditioning or the physical speed.
_MAX_BOX_DEMAND = 1 + Fraction(RATE_TOLERANCE)
_MIN_BOUNDARY_DEMAND = 1 - SOLVE_ROUNDOFF
_ExactMatrix = tuple[tuple[Fraction, Fraction], tuple[Fraction, Fraction]]
PACKAGE_FILES = frozenset(
    {
        "config.json",
        "source_lock.json",
        "selection.json",
        "velocity_samples.jsonl",
        "aggregate.json",
        "review.svg",
        "index.html",
    }
)


class V4_4ArtifactError(ValueError):
    """Invalid V4.4 configuration, output destination, or retained evidence."""

    failure_code = "v4_4_artifact_invalid"


class V4_4VerificationUnresolved(V4_4ArtifactError):
    """Available numerical evidence cannot certify a reported property."""

    failure_code = "v4_4_verification_unresolved"


class V4_4DirtySourceError(V4_4ArtifactError):
    """Production generation requires a committed, clean source tree."""

    failure_code = "v4_4_dirty_source"


def default_velocity_config() -> dict[str, Any]:
    """The bounded first V4.4 comparison contract, with no physical motor rating."""
    return {
        "schema_version": CONFIG_SCHEMA,
        "package": PACKAGE,
        "output_dir": OUTPUT_REL.as_posix(),
        "source": SourceLock().model_dump(mode="json"),
        "selection": {
            "case_ids": list(CASE_IDS),
            "grid_indices": [list(grid) for grid in SMOKE_GRID_INDICES],
            "mechanisms": list(FROZEN_MECHANISM_IDS),
        },
        "rate_limits": [1.0, 1.0],
        "rate_units": "normalized_actuator_coordinate_rate",
        "velocity_units": "length_per_normalized_time",
        "actuator_weight": [[1.0, 0.0], [0.0, 1.0]],
        "directions": list(DIRECTIONS),
        "target_speed": 1.0,
        "ik_policies": list(POLICIES),
        "rate_policies": list(RATE_POLICIES),
        "damping": 0.05,
        "no_inference_statement": (
            "Instantaneous intrinsic velocity and differential IK on frozen V4.2B "
            "snapshots. Unit actuator rates are a comparison convention, not motor "
            "ratings. No trajectory, tracking, dynamics, or application claims."
        ),
    }


def strict_json(payload: Any, *, indent: int | None = 2) -> str:
    """Serialize finite JSON without silently replacing invalid numeric fields."""
    try:
        return json.dumps(payload, sort_keys=True, indent=indent, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise V4_4ArtifactError(f"V4.4 requires finite JSON: {exc}") from exc


def _reject_constant(value: str) -> Any:
    raise V4_4ArtifactError(f"nonfinite JSON constant {value}")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise V4_4ArtifactError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def read_json_text(text: str) -> Any:
    """Reject duplicate keys, NaN/Infinity, and overflowed JSON numbers."""
    try:
        payload = json.loads(
            text, parse_constant=_reject_constant, object_pairs_hook=_unique_object
        )
        strict_json(payload, indent=None)
        return payload
    except (TypeError, ValueError) as exc:
        raise V4_4ArtifactError(f"invalid V4.4 JSON: {exc}") from exc


def load_velocity_config(path: Path | None = None) -> dict[str, Any]:
    """Validate all fields against the fixed smoke contract before any write."""
    source = CANONICAL_REPO_ROOT / DEFAULT_CONFIG_REL if path is None else Path(path)
    payload = read_json_text(source.read_text(encoding="utf-8"))
    expected = default_velocity_config()
    # Exact serialized comparison also distinguishes booleans from numbers.
    if strict_json(payload) != strict_json(expected):
        raise V4_4ArtifactError("V4.4 config must match the frozen smoke contract")
    return expected


def allowed_velocity_output_root() -> Path:
    """Only tests may inject an isolated repository root; no CLI output override."""
    return REPO_ROOT.resolve() / OUTPUT_REL


def preflight_velocity_smoke(path: Path | None = None) -> tuple[Path, str]:
    """Refuse aliases, existing evidence, dirty source, and nonexact destinations."""
    repo = REPO_ROOT.resolve()
    canonical = CANONICAL_REPO_ROOT.resolve()
    if repo != canonical and (canonical in repo.parents or repo in canonical.parents):
        raise V4_4ArtifactError(
            "V4.4 test roots must be isolated from the canonical tree"
        )
    allowed = repo / OUTPUT_REL
    candidate = allowed if path is None else Path(path).expanduser().absolute()
    if candidate != allowed or candidate.resolve() != allowed:
        raise V4_4ArtifactError(f"V4.4 may write only the exact fresh root {allowed}")
    for part in (candidate, *candidate.parents):
        if part == repo:
            break
        if part.is_symlink():
            raise V4_4ArtifactError("V4.4 output paths may not contain symlinks")
    if candidate.exists() and (not candidate.is_dir() or any(candidate.iterdir())):
        raise V4_4ArtifactError(f"Refusing nonempty V4.4 output root {candidate}")
    status = git_status_porcelain()
    if status.strip():
        raise V4_4DirtySourceError(
            "V4.4 generation requires a clean committed source tree before mkdir"
        )
    revision = git_rev_parse_head()
    if len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
        raise V4_4DirtySourceError(
            "V4.4 source HEAD must be a full hexadecimal revision"
        )
    return candidate, revision


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def inventory_digest(records: Sequence[Mapping[str, Any]]) -> str:
    payload = "".join(
        f"{item['path']}\0{item['sha256']}\n"
        for item in sorted(records, key=lambda item: str(item["path"]))
    )
    return sha256(payload.encode("utf-8"))


def selection_record(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    identities = [
        {
            key: row[key]
            for key in (
                "case_id",
                "q_sample_id",
                "mechanism_id",
                "grid_index",
                "source_relpath",
            )
        }
        for row in sorted(
            rows,
            key=lambda row: (row["case_id"], row["q_sample_id"], row["mechanism_id"]),
        )
    ]
    return {
        **default_velocity_config()["selection"],
        "n_rows": len(rows),
        "n_pairs": len({(row["case_id"], row["q_sample_id"]) for row in rows}),
        "identities": identities,
        "selection_digest": sha256(strict_json(identities, indent=None).encode()),
    }


class VelocityAggregateAccumulator:
    """Incrementally reproduce the frozen velocity aggregate exactly.

    Full atlas rows contain 24 nested inverse-kinematics results apiece.  The
    verifier must therefore reduce each row as it is checked instead of
    retaining the complete 55,539-row object graph merely to count it later.
    """

    def __init__(self) -> None:
        self.n_rows = 0
        self.n_source_failures = 0
        self.n_ik_requests = 0
        self.pair_identities: set[tuple[str, str]] = set()
        self.physical: Counter[str] = Counter()
        self.availability: Counter[str] = Counter()
        self.solver: Counter[str] = Counter()
        self.policy: dict[tuple[str, str], dict[str, int | float]] = {
            (policy, rate_policy): {
                "n_requests": 0,
                "n_available": 0,
                "requested_exceeding_budget": 0,
                "commanded_exceeding_budget": 0,
                "scaled_commands": 0,
                "max_residual_norm": 0.0,
            }
            for policy in POLICIES
            for rate_policy in RATE_POLICIES
        }

    def add(self, row: Mapping[str, Any]) -> None:
        """Reduce one already-validated scientific row."""
        self.n_rows += 1
        self.pair_identities.add((str(row["case_id"]), str(row["q_sample_id"])))
        self.n_source_failures += row["source_failure_code"] is not None
        self.physical[str(row["capability"]["status"])] += 1
        for request in row["ik_requests"]:
            self.n_ik_requests += 1
            self.availability[str(request["status"])] += 1
            key = (str(request["policy"]), str(request["rate_policy"]))
            stats = self.policy[key]
            stats["n_requests"] += 1
            result = request["result"]
            if result is None:
                continue
            stats["n_available"] += 1
            stats["requested_exceeding_budget"] += not result["requested_feasible"]
            stats["commanded_exceeding_budget"] += not result["commanded_feasible"]
            stats["scaled_commands"] += result["applied_scale"] < 1.0
            stats["max_residual_norm"] = max(
                float(stats["max_residual_norm"]),
                float(result["residual_norm"]),
            )
            self.solver[str(result["solver_status"])] += 1

    def result(self) -> dict[str, Any]:
        """Return the byte-for-byte compatible aggregate document."""
        policy_rows: list[dict[str, Any]] = []
        for policy in POLICIES:
            for rate_policy in RATE_POLICIES:
                stats = self.policy[(policy, rate_policy)]
                n_requests = int(stats["n_requests"])
                n_available = int(stats["n_available"])
                policy_rows.append(
                    {
                        "policy": policy,
                        "rate_policy": rate_policy,
                        "n_requests": n_requests,
                        "n_available": n_available,
                        "n_unavailable": n_requests - n_available,
                        "requested_exceeding_budget": int(
                            stats["requested_exceeding_budget"]
                        ),
                        "commanded_exceeding_budget": int(
                            stats["commanded_exceeding_budget"]
                        ),
                        "scaled_commands": int(stats["scaled_commands"]),
                        "max_residual_norm": float(stats["max_residual_norm"]),
                    }
                )
        return {
            "n_rows": self.n_rows,
            "n_pairs": len(self.pair_identities),
            "n_source_failures": self.n_source_failures,
            "n_silent_drops": 0,
            "n_ik_requests": self.n_ik_requests,
            "physical_status_counts": dict(sorted(self.physical.items())),
            "ik_availability_counts": dict(sorted(self.availability.items())),
            "solver_status_counts": dict(sorted(self.solver.items())),
            "policy_summary": policy_rows,
        }


def aggregate_velocity_rows(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Count availability separately from physical, solver, and budget status."""
    accumulator = VelocityAggregateAccumulator()
    for row in rows:
        accumulator.add(row)
    return accumulator.result()


def _equal(actual: Any, expected: Any, label: str) -> None:
    if isinstance(expected, (bool, np.bool_)):
        equal = type(actual) is bool and actual == bool(expected)
    elif isinstance(expected, int):
        equal = type(actual) is int and actual == expected
    elif isinstance(expected, (Mapping, list, tuple)):
        equal = strict_json(actual, indent=None) == strict_json(expected, indent=None)
    else:
        equal = actual == expected
    if not equal:
        raise V4_4ArtifactError(f"{label} mismatch")


def _close(
    actual: Any,
    expected: Any,
    label: str,
    *,
    rtol: float = 2e-9,
    atol: float = 2e-12,
) -> None:
    def has_boolean(value: Any) -> bool:
        if isinstance(value, (bool, np.bool_)):
            return True
        return isinstance(value, (tuple, list)) and any(has_boolean(v) for v in value)

    try:
        a = np.asarray(actual)
        b = np.asarray(expected, dtype=float)
    except (TypeError, ValueError) as exc:
        raise V4_4ArtifactError(f"{label} must be numeric") from exc
    if (
        has_boolean(actual)
        or a.dtype.kind not in "iuf"
        or a.shape != b.shape
        or not np.all(np.isfinite(a))
        or not np.allclose(a, b, rtol=rtol, atol=atol)
    ):
        raise V4_4ArtifactError(f"{label} disagrees with independent algebra")


def _finite_scalar(actual: Any, label: str) -> float:
    """Return one finite non-boolean scalar or reject the transport."""
    if isinstance(actual, (bool, np.bool_)):
        raise V4_4ArtifactError(f"{label} must be a finite numeric scalar")
    try:
        value = np.asarray(actual)
    except (TypeError, ValueError) as exc:
        raise V4_4ArtifactError(f"{label} must be a finite numeric scalar") from exc
    if value.shape != () or value.dtype.kind not in "iuf":
        raise V4_4ArtifactError(f"{label} must be a finite numeric scalar")
    number = float(value)
    if not np.isfinite(number):
        raise V4_4ArtifactError(f"{label} must be a finite numeric scalar")
    return number


def _nonnegative_scalar(actual: Any, label: str) -> float:
    """Reject negative physical magnitudes before any numerical comparison."""
    value = _finite_scalar(actual, label)
    if value < 0.0:
        raise V4_4ArtifactError(f"{label} must be nonnegative")
    return value


def _unit_interval_scalar(actual: Any, label: str) -> float:
    """Reject values outside the exact closed uniform-scale domain."""
    value = _finite_scalar(actual, label)
    if not 0.0 <= value <= 1.0:
        raise V4_4ArtifactError(f"{label} must lie in [0, 1]")
    return value


def _finite_vector(actual: Any, label: str) -> np.ndarray:
    """Return a finite numeric 2-vector without accepting booleans."""
    if isinstance(actual, (bool, np.bool_)) or (
        isinstance(actual, (tuple, list))
        and any(isinstance(value, (bool, np.bool_)) for value in actual)
    ):
        raise V4_4ArtifactError(f"{label} must be a finite numeric 2-vector")
    try:
        value = np.asarray(actual)
    except (TypeError, ValueError) as exc:
        raise V4_4ArtifactError(f"{label} must be a finite numeric 2-vector") from exc
    if (
        value.shape != (2,)
        or value.dtype.kind not in "iuf"
        or not np.all(np.isfinite(value))
    ):
        raise V4_4ArtifactError(f"{label} must be a finite numeric 2-vector")
    return value.astype(float, copy=False)


def _exact_vector(values: np.ndarray) -> tuple[Fraction, Fraction]:
    """Lift the two serialized binary64 values to exact rational arithmetic."""
    return Fraction(float(values[0])), Fraction(float(values[1]))


def _unit_box_corners(matrix: np.ndarray) -> np.ndarray:
    # Each coordinate uses one correctly rounded binary64 sum or difference.
    diagonal = matrix[:, 0] + matrix[:, 1]
    difference = matrix[:, 0] - matrix[:, 1]
    return np.stack((-diagonal, difference, diagonal, -difference))


def _verify_directional_projection(
    matrix: _ExactMatrix, direction: np.ndarray, speed: float, label: str
) -> None:
    """Certify the maximum projection from the two unit-box actuator terms."""
    (a, b), (c, d) = matrix
    x, y = _exact_vector(direction)
    first = a * x, c * y
    second = b * x, d * y
    maximum = abs(first[0] + first[1]) + abs(second[0] + second[1])
    stored = Fraction(speed)
    if _MIN_BOUNDARY_DEMAND * maximum <= stored <= _MAX_BOX_DEMAND * maximum:
        return

    # Older producers used floating-point matrix products. Cancellation may
    # explain a failed certificate, but never enlarge its acceptance bounds.
    product_scale = sum(map(abs, first + second))
    if product_scale and abs(stored - maximum) <= (
        SOLVE_ROUNDOFF * product_scale + Fraction(math.ulp(speed))
    ):
        raise V4_4VerificationUnresolved(
            f"{label} maximum projection exceeds certifiable transport precision"
        )
    if stored > maximum:
        raise V4_4ArtifactError(f"{label} exceeds the maximum projection")
    raise V4_4ArtifactError(f"{label} is below the maximum projection")


def _verify_truncated_ray_model(
    capability: Mapping[str, Any], reconstructed: np.ndarray
) -> _ExactMatrix:
    try:
        _close(
            capability["ray_jacobian"],
            reconstructed,
            "inherited ray model",
            rtol=RANGE_TOLERANCE,
            atol=0.0,
        )
    except V4_4ArtifactError:
        # An SVD backend may round a small entry differently at the scale of
        # the whole model. Require a new certificate in that case.
        scale = float(np.max(np.abs(reconstructed)))
        _close(
            capability["ray_jacobian"],
            reconstructed,
            "inherited ray model",
            rtol=0.0,
            atol=RANGE_TOLERANCE * scale,
        )
        raise V4_4VerificationUnresolved(
            "inherited ray model exceeds certifiable transport precision"
        ) from None
    stored = np.asarray(capability["ray_jacobian"], dtype=float)
    _close(
        capability["ray_velocity_corners"],
        _unit_box_corners(stored),
        "ray corners",
        rtol=0.0,
        atol=0.0,
    )
    return _exact_vector(reconstructed[0]), _exact_vector(reconstructed[1])


def _verify_full_rank_ray(
    matrix: _ExactMatrix,
    determinant: Fraction,
    direction: np.ndarray,
    speed: float,
    label: str,
) -> None:
    """Certify the unique rates for J u = speed * direction and their peak."""
    if speed <= 0.0:
        raise V4_4ArtifactError(f"{label} must be strictly positive at full rank")
    (a, b), (c, d) = matrix
    x, y = _exact_vector(direction)
    # Cramer's rule certifies the directional equation exactly on the stored
    # matrix. Because det(J) is nonzero, these are the only possible rates.
    first_terms = (d * x, b * y)
    second_terms = (a * y, c * x)
    peak_numerator = max(
        abs(first_terms[0] - first_terms[1]),
        abs(second_terms[0] - second_terms[1]),
    )
    exact_speed = Fraction(speed)
    # The peak rate and its difference from one share |det(J)| as denominator.
    # Compare by cross multiplication so even an extreme ratio stays finite.
    peak_times_det = exact_speed * peak_numerator
    det_magnitude = abs(determinant)
    exceeds_box = peak_times_det > _MAX_BOX_DEMAND * det_magnitude
    misses_boundary = peak_times_det < _MIN_BOUNDARY_DEMAND * det_magnitude
    if not exceeds_box and not misses_boundary:
        return

    # First-order absolute scales of the two-product differences provide
    # a conservative bound on their roundoff, including cancellation in
    # det(J). Speed rounding acts on the peak numerator separately.
    determinant_scale = abs(a * d) + abs(b * c)
    numerator_scale = max(sum(map(abs, first_terms)), sum(map(abs, second_terms)))
    roundoff = (
        SOLVE_ROUNDOFF * (determinant_scale + exact_speed * numerator_scale)
        + Fraction(math.ulp(speed)) * peak_numerator
    )
    # A legacy solve can be backward-stable while its capacity is inaccurate.
    # This wider estimate classifies a failed certificate; it never passes one.
    if abs(peak_times_det - det_magnitude) <= roundoff:
        raise V4_4VerificationUnresolved(
            f"{label} boundary utilization exceeds certifiable transport precision"
        )
    if exceeds_box:
        raise V4_4ArtifactError(f"{label} exceeds the normalized actuator rate box")
    raise V4_4ArtifactError(f"{label} is below the maximum (rate-box boundary)")


def _verify_full_rank_inradius(
    matrix: _ExactMatrix, determinant: Fraction, radius: float
) -> None:
    """Test both containment of the disk and contact with a rate-box face."""
    if radius <= 0.0:
        raise V4_4ArtifactError(
            "isotropic speed must be strictly positive at full rank"
        )
    (a, b), (c, d) = matrix
    # The maximum actuator demand over a disk is its radius times the
    # largest row norm of the inverse. Squaring removes the square root;
    # the two row norms certify both actuator constraints simultaneously.
    largest_row_squared = max(d * d + b * b, c * c + a * a)
    demand_squared = Fraction(radius) ** 2 * largest_row_squared
    det_magnitude = abs(determinant)
    exceeds_box = demand_squared > (_MAX_BOX_DEMAND * det_magnitude) ** 2
    misses_boundary = demand_squared < (_MIN_BOUNDARY_DEMAND * det_magnitude) ** 2
    if not exceeds_box and not misses_boundary:
        return

    # Diagnose loss in legacy floating-point determinant/row-length
    # calculations independently of the exact containment/maximality check.
    det_error = SOLVE_ROUNDOFF * (abs(a * d) + abs(b * c))
    lower_det = max(Fraction(0), det_magnitude - det_error)
    upper_det = det_magnitude + det_error
    if (
        (lower_det * (1 - SOLVE_ROUNDOFF)) ** 2
        <= demand_squared
        <= (upper_det * (1 + SOLVE_ROUNDOFF)) ** 2
    ):
        raise V4_4VerificationUnresolved(
            "isotropic speed boundary utilization exceeds transport precision"
        )
    if exceeds_box:
        raise V4_4ArtifactError(
            "isotropic speed exceeds the normalized actuator rate box"
        )
    raise V4_4ArtifactError("isotropic speed is below the maximum inscribed radius")


def _verify_requested_solve(
    matrix: _ExactMatrix,
    direction: np.ndarray,
    rates: np.ndarray,
) -> None:
    """Certify a componentwise backward error on the unscaled request.

    Each row uses |J_i u - target_i| / (|J_i| |u| + |target_i|). A
    zero denominator means the equation is exactly zero. Exact arithmetic
    prevents overflow, underflow and cancellation in the verification itself.
    The bound says nothing about forward rate error on ill-conditioned maps.
    """
    u, v = _exact_vector(rates)
    target = _exact_vector(direction)
    products = tuple((a * u, b * v) for a, b in matrix)
    residuals = tuple(
        abs(left + right - rhs)
        for (left, right), rhs in zip(products, target, strict=True)
    )
    scales = tuple(
        abs(left) + abs(right) + abs(rhs)
        for (left, right), rhs in zip(products, target, strict=True)
    )
    if all(
        error <= SOLVE_ROUNDOFF * scale
        for error, scale in zip(residuals, scales, strict=True)
    ):
        return

    # An observed componentwise failure can still be consistent with LU
    # roundoff. In the nonpivot row the |L||U| bound replaces |d| by
    # |m * b| + |d - m * b|. It only distinguishes uncertainty from a false
    # solve, and cannot make a request pass the componentwise certificate.
    pivot = 0 if abs(matrix[0][0]) >= abs(matrix[1][0]) else 1
    other = 1 - pivot
    a, b = matrix[pivot]
    c, d = matrix[other]
    elimination = c * b / a
    trailing_scale = (
        abs(c * u)
        + (abs(elimination) + abs(d - elimination)) * abs(v)
        + abs(target[other])
    )
    if (
        residuals[pivot] <= SOLVE_ROUNDOFF * scales[pivot]
        and residuals[other] <= SOLVE_ROUNDOFF * trailing_scale
    ):
        raise V4_4VerificationUnresolved(
            "requested IK rates exceed certifiable componentwise backward precision"
        )
    backward_error = max(
        error / scale if scale else Fraction(0)
        for error, scale in zip(residuals, scales, strict=True)
    )
    raise V4_4ArtifactError(
        "requested IK rates disagree with independent algebra "
        f"(componentwise backward error {float(backward_error):.6g})"
    )


def _raw_product_tolerance(jacobian: np.ndarray, rates: np.ndarray) -> float:
    """Forward-error bound for a serialized two-term raw-J product."""
    component_scale = np.abs(jacobian) @ np.abs(rates)
    forward_error = 16.0 * NEAR_SINGULAR_EPS * max(float(np.max(component_scale)), 1.0)
    return max(2e-12, forward_error)


def _close_raw_product(
    actual: Any,
    expected: Any,
    label: str,
    *,
    jacobian: np.ndarray,
    rates: np.ndarray,
) -> None:
    """Check a raw-J product with a forward-roundoff, not inverse, allowance."""
    _close(
        actual,
        expected,
        label,
        rtol=2e-9,
        atol=_raw_product_tolerance(jacobian, rates),
    )


def _physical_status(report: Mapping[str, Any]) -> str:
    rank = report["rank"]
    if rank == 0:
        return "bounded_zero_rank"
    if rank == 1:
        return "bounded_rank_deficient"
    condition = report["condition_number"]
    return "near_singular" if condition is not None and condition >= 1e6 else "regular"


def _directions(x: Any) -> dict[str, Any]:
    point = np.asarray(x, dtype=float)
    radius = float(np.linalg.norm(point))
    radial = None if radius <= 1e-12 else point / radius
    tangential = None if radial is None else np.array([-radial[1], radial[0]])

    # The named endpoint frame is first formed above. The capability
    # contract then applies max-component scaling and unit normalization
    # to each supplied direction, including the rotated tangent. Replay
    # that convention independently before accepting the stored target.
    def normalized(vector: np.ndarray | None) -> np.ndarray | None:
        if vector is None:
            return None
        scaled = vector / np.max(np.abs(vector))
        return np.asarray(scaled / np.linalg.norm(scaled), dtype=float)

    return {
        "positive_x": np.array([1.0, 0.0]),
        "positive_y": np.array([0.0, 1.0]),
        "radial": normalized(radial),
        "tangential": normalized(tangential),
    }


def _verify_source_fields(
    result: Mapping[str, Any], snapshot: Mapping[str, Any]
) -> None:
    for key in ("u", "q", "x", "rank_reports"):
        _equal(result[key], snapshot[key], f"stored {key}")
    for field, key in (("j_g", "j_u_to_q"), ("j_f", "j_q_to_x"), ("j_xu", "j_u_to_x")):
        _equal(result[field], snapshot["jacobians"][key], field)
    _equal(
        result["provenance"]["source_snapshot"], snapshot["provenance"], "provenance"
    )
    _equal(
        result["provenance"]["rank_policy"],
        "inherited_from_geometry_snapshot",
        "rank policy",
    )
    _equal(result["provenance"]["physical_motor_limits"], False, "physical motor claim")
    _equal(result["rate_limits"], [1.0, 1.0], "rate limits")


def verify_velocity_record(row: Mapping[str, Any]) -> None:
    """Recompute a stored row without importing the velocity/IK solver."""
    try:
        _verify_velocity_record(row)
    except (
        KeyError,
        TypeError,
        IndexError,
        OverflowError,
        np.linalg.LinAlgError,
    ) as exc:
        raise V4_4ArtifactError(f"malformed V4.4 scientific record: {exc}") from exc


def _verify_velocity_record(row: Mapping[str, Any]) -> None:
    strict_json(row)
    _equal(row["schema_version"], ROW_SCHEMA, "row schema")
    _equal(row["source_failure_code"], None, "frozen source failure")
    snapshot = row["source_snapshot"]
    cap = row["capability"]
    _verify_source_fields(cap, snapshot)
    _equal(cap["schema_version"], "v4.4.velocity_capability.v1", "capability schema")
    jacobian = np.asarray(snapshot["jacobians"]["j_u_to_x"], dtype=float)
    if jacobian.shape != (2, 2) or not np.all(np.isfinite(jacobian)):
        raise V4_4ArtifactError("J_xu must be a finite 2-by-2 matrix")
    _close(jacobian, np.asarray(cap["j_f"]) @ np.asarray(cap["j_g"]), "J_xu")
    report = snapshot["rank_reports"]["u_to_x"]
    rank = report["rank"]
    if type(rank) is not int or rank not in (0, 1, 2):
        raise V4_4ArtifactError("invalid inherited rank")
    left, singulars, right_t = np.linalg.svd(jacobian, full_matrices=False)
    _close(report["singular_values"], singulars, "inherited singular values")
    _equal(
        int(np.count_nonzero(singulars > report["tolerance"])),
        rank,
        "inherited rank cutoff",
    )
    _equal(report["full_rank"], rank == 2, "full-rank flag")
    _equal(cap["rank"], rank, "capability rank")
    physical_status = _physical_status(report)
    _equal(cap["status"], physical_status, "physical status")
    corners = np.array([[-1.0, -1.0], [1.0, -1.0], [1.0, 1.0], [-1.0, 1.0]])
    velocity_corners = _unit_box_corners(jacobian)
    raw_matrix = (_exact_vector(jacobian[0]), _exact_vector(jacobian[1]))
    _close(cap["actuator_corners"], corners, "actuator corners", rtol=0.0, atol=0.0)
    _close(
        cap["velocity_corners"],
        velocity_corners,
        "velocity corners",
        rtol=0.0,
        atol=0.0,
    )
    ray_model = (
        jacobian if rank == 2 else (left[:, :rank] * singulars[:rank]) @ right_t[:rank]
    )
    model_name = (
        "raw_stored_jacobian" if rank == 2 else "explicit_inherited_rank_svd_truncation"
    )
    _equal(cap["ray_model"], model_name, "ray model label")
    _equal(cap["isotropic_speed_model"], model_name, "isotropic model label")
    _equal(
        cap["support_model"],
        "raw_stored_jacobian_rate_box_image",
        "support model label",
    )
    stored_isotropic = _nonnegative_scalar(cap["isotropic_speed"], "isotropic speed")
    exact_jacobian = raw_matrix if rank == 2 else None
    exact_ray_model = None
    determinant = Fraction(0)
    if exact_jacobian is not None:
        # j_xu was checked as a copy of the source. At full rank the ray
        # map is this very matrix and its corners are the same raw images.
        _equal(cap["ray_jacobian"], cap["j_xu"], "full-rank raw ray Jacobian")
        _close(
            cap["ray_velocity_corners"],
            velocity_corners,
            "ray corners",
            rtol=0.0,
            atol=0.0,
        )
        (a, b), (c, d) = exact_jacobian
        determinant = a * d - b * c
        if not determinant:
            raise V4_4VerificationUnresolved(
                "inherited full-rank ray solve has zero stored determinant"
            )
        _verify_full_rank_inradius(exact_jacobian, determinant, stored_isotropic)
    else:
        exact_ray_model = _verify_truncated_ray_model(cap, ray_model)
        _equal(stored_isotropic, 0.0, "rank-deficient ambient isotropic speed")
    directions = _directions(snapshot["x"])
    for field in (
        "directions",
        "directional_support",
        "directional_ray_speed",
        "direction_status",
    ):
        _equal(set(cap[field]), set(DIRECTIONS), field + " keys")
    for name, direction in directions.items():
        if direction is None:
            for field in ("directions", "directional_support", "directional_ray_speed"):
                _equal(cap[field][name], None, f"undefined {name} {field}")
            _equal(
                cap["direction_status"][name], "undefined_direction", name + " status"
            )
            continue
        _close(
            cap["directions"][name],
            direction,
            name + " direction",
            rtol=0.0,
            atol=0.0,
        )
        # Each capacity and IK entry belongs to this verified named target.
        direction = np.asarray(cap["directions"][name], dtype=float)
        directions[name] = direction
        stored_support = _nonnegative_scalar(
            cap["directional_support"][name], name + " support"
        )
        _verify_directional_projection(
            raw_matrix, direction, stored_support, name + " support"
        )
        stored_speed = _nonnegative_scalar(
            cap["directional_ray_speed"][name], name + " ray speed"
        )
        if exact_jacobian is not None:
            _verify_full_rank_ray(
                exact_jacobian,
                determinant,
                direction,
                stored_speed,
                name + " ray speed",
            )
            status = "defined"
        elif rank == 1 and exact_ray_model is not None:
            off_axis = direction - (left[:, 0] @ direction) * left[:, 0]
            in_range = float(np.linalg.norm(off_axis)) <= RANGE_TOLERANCE
            status = (
                "defined_in_inherited_range" if in_range else "outside_inherited_range"
            )
            if in_range:
                _verify_directional_projection(
                    exact_ray_model, direction, stored_speed, name + " ray speed"
                )
            else:
                _equal(stored_speed, 0.0, name + " outside-inherited-range ray speed")
        else:
            status = "zero_inherited_range"
            _equal(stored_speed, 0.0, name + " zero-inherited-range ray speed")
        _equal(cap["direction_status"][name], status, name + " status")
    expected_keys = {
        (d, p, r) for d in DIRECTIONS for p in POLICIES for r in RATE_POLICIES
    }
    keys = [(r["direction"], r["policy"], r["rate_policy"]) for r in row["ik_requests"]]
    if len(keys) != 24 or set(keys) != expected_keys:
        raise V4_4ArtifactError(
            "IK requests must cover all 24 direction/policy/rate choices"
        )
    for request in row["ik_requests"]:
        _verify_ik_request(
            request,
            snapshot,
            directions[request["direction"]],
            ray_model,
            exact_jacobian,
        )


def _verify_ik_request(
    request: Mapping[str, Any],
    snapshot: Mapping[str, Any],
    direction: Any,
    rank_model: Any,
    exact_jacobian: _ExactMatrix | None,
) -> None:
    rank = snapshot["rank_reports"]["u_to_x"]["rank"]
    policy, rate_policy = request["policy"], request["rate_policy"]

    if direction is None or (policy == "exact" and rank < 2):
        _equal(request["status"], "unavailable", "IK availability")
        _equal(request["result"], None, "unavailable IK result")
        reason = (
            "undefined_direction"
            if direction is None
            else "transmission_rank_deficient"
        )
        _equal(request["failure_code"], reason, "IK unavailable reason")
        if direction is None:
            _equal(request["target_velocity"], None, "undefined target")
            _equal(request["failure_detail"], None, "undefined target detail")
        else:
            _equal(
                request["target_velocity"],
                direction.tolist(),
                "unavailable exact target",
            )
            report = snapshot["rank_reports"]["u_to_x"]
            _equal(
                request["failure_detail"],
                {
                    "operation": "differential_ik_exact",
                    "rank": rank,
                    "required_rank": 2,
                    "singular_values": report["singular_values"],
                    "tolerance": report["tolerance"],
                },
                "exact unavailable rank detail",
            )
        return
    _equal(request["status"], "available", "IK availability")
    _equal(request["failure_code"], None, "available IK failure")
    _equal(request["failure_detail"], None, "available IK failure detail")
    result = request["result"]
    _verify_source_fields(result, snapshot)
    _equal(result["schema_version"], "v4.4.differential_ik.v1", "IK schema")
    _equal(
        result["physical_status"],
        _physical_status(snapshot["rank_reports"]["u_to_x"]),
        "IK physical status",
    )
    _equal(result["policy"], policy, "IK policy")
    _equal(result["rate_policy"], rate_policy, "IK rate policy")
    _equal(result["actuator_weight"], [[1.0, 0.0], [0.0, 1.0]], "IK weight")
    _equal(request["target_velocity"], direction.tolist(), "request target")
    _equal(result["target_velocity"], direction.tolist(), "IK target")
    jacobian = np.asarray(result["j_xu"], dtype=float)
    requested = _finite_vector(result["requested_rates"], "requested IK rates")
    expected_rates = None
    if policy == "damped_least_squares":
        _equal(result["damping"], 0.05, "IK damping")
        expected_rates = np.linalg.solve(
            jacobian.T @ jacobian + 0.05**2 * np.eye(2), jacobian.T @ direction
        )
        model, solver_status, rank_policy = (
            jacobian,
            "regularized",
            "positive_damping_no_rank_truncation",
        )
    elif policy == "exact" or rank == 2:
        _equal(result["damping"], None, "undamped IK")
        assert exact_jacobian is not None
        _verify_requested_solve(exact_jacobian, direction, requested)
        model, solver_status = jacobian, "exact"
        rank_policy = (
            "raw_full_rank_exact_solve"
            if policy == "exact"
            else "explicit_inherited_rank_weighted_minimum_norm"
        )
    else:
        _equal(result["damping"], None, "undamped IK")
        left, singulars, right_t = np.linalg.svd(jacobian, full_matrices=False)
        expected_rates = right_t[:rank].T @ (
            (left[:, :rank].T @ direction) / singulars[:rank]
        )
        model, solver_status, rank_policy = (
            rank_model,
            "projected",
            "explicit_inherited_rank_weighted_minimum_norm",
        )
    _equal(result["solver_status"], solver_status, "IK solver status")
    _equal(result["solver_rank_policy"], rank_policy, "IK solver rank policy")
    _close(result["solver_jacobian"], model, "IK solver Jacobian")
    if expected_rates is not None:
        _close(requested, expected_rates, "requested IK rates")
    peak = float(np.max(np.abs(requested)))
    scale = (
        min(1.0, 1.0 / peak) if rate_policy == "uniform_scale" and peak > 0.0 else 1.0
    )
    stored_scale = _unit_interval_scalar(result["applied_scale"], "uniform scale")
    _close(
        stored_scale,
        scale,
        "uniform scale",
        rtol=64.0 * NEAR_SINGULAR_EPS,
        atol=64.0 * NEAR_SINGULAR_EPS,
    )
    expected_commanded = requested * stored_scale
    commanded = _finite_vector(result["commanded_rates"], "commanded IK rates")
    _close(
        commanded,
        expected_commanded,
        "commanded IK rates",
        rtol=64.0 * NEAR_SINGULAR_EPS,
        atol=64.0 * NEAR_SINGULAR_EPS,
    )
    if rate_policy == "uniform_scale" and np.any(
        np.abs(commanded) > 1.0 + RATE_TOLERANCE
    ):
        raise V4_4ArtifactError(
            "uniform-scale commanded IK rates exceed the normalized rate box"
        )
    _equal(
        result["residual_convention"],
        "target_minus_raw_stored_jacobian_command",
        "residual convention",
    )
    for prefix, rates, achieved_key, residual_key, norm_key, utilization_key in (
        (
            "requested",
            requested,
            "requested_achieved_velocity",
            "requested_residual",
            "requested_residual_norm",
            "utilization_requested",
        ),
        (
            "commanded",
            commanded,
            "achieved_velocity",
            "residual",
            "residual_norm",
            "utilization_commanded",
        ),
    ):
        achieved = jacobian @ rates
        residual = direction - achieved
        utilization = np.abs(rates)
        _close_raw_product(
            result[achieved_key],
            achieved,
            achieved_key,
            jacobian=jacobian,
            rates=rates,
        )
        _close_raw_product(
            result[residual_key],
            residual,
            residual_key,
            jacobian=jacobian,
            rates=rates,
        )
        _close(
            result[norm_key],
            np.linalg.norm(residual),
            norm_key,
            atol=_raw_product_tolerance(jacobian, rates),
        )
        _close(result[utilization_key], utilization, utilization_key)
        _close(
            result[prefix + "_weighted_rate_norm"],
            np.linalg.norm(rates),
            "weighted norm",
        )
        peak = float(np.max(utilization))
        _close(
            result[prefix + "_peak_utilization"],
            peak,
            "peak utilization",
        )
        _equal(
            result[prefix + "_feasible"],
            peak <= 1.0 + RATE_TOLERANCE,
            "rate feasibility",
        )
        saturated = np.flatnonzero(np.abs(utilization - 1.0) <= RATE_TOLERANCE).tolist()
        exceeding = np.flatnonzero(utilization > 1.0 + RATE_TOLERANCE).tolist()
        _equal(result[prefix + "_saturated_channels"], saturated, "saturated channels")
        _equal(result[prefix + "_exceeding_channels"], exceeding, "exceeding channels")
    command_status = (
        "uniformly_scaled_to_rate_box"
        if scale < 1.0
        else ("within_rate_box" if result["commanded_feasible"] else "outside_rate_box")
    )
    _equal(result["command_status"], command_status, "command status")


def verify_v4_4_artifact(root: Path) -> dict[str, Any]:
    """Verify exact inventory, source pairing, all 60 rows, and 1,440 requests."""
    try:
        return _verify_v4_4_artifact(Path(root))
    except (KeyError, TypeError, IndexError, OSError) as exc:
        raise V4_4ArtifactError(f"malformed V4.4 smoke package: {exc}") from exc


def _verify_v4_4_artifact(root: Path) -> dict[str, Any]:
    if root.is_symlink():
        raise V4_4ArtifactError("V4.4 package root cannot be a symlink")
    paths = list(root.rglob("*"))
    if any(path.is_symlink() for path in paths):
        raise V4_4ArtifactError("V4.4 packages cannot contain symlinks")
    actual = {path.relative_to(root).as_posix() for path in paths if path.is_file()}
    _equal(actual, PACKAGE_FILES | {"manifest.json"}, "package inventory")
    manifest = read_json_text((root / "manifest.json").read_text())
    _equal(manifest["schema_version"], MANIFEST_SCHEMA, "manifest schema")
    _equal(manifest["package"], PACKAGE, "manifest package")
    _equal(manifest["source_git_dirty"], False, "clean source")
    revision = manifest["source_git_revision"]
    if len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
        raise V4_4ArtifactError("invalid generation revision")
    files = [
        {"path": name, "sha256": sha256((root / name).read_bytes())}
        for name in sorted(PACKAGE_FILES)
    ]
    _equal(manifest["files"], files, "manifest file hashes")
    _equal(manifest["n_files"], len(files), "file count")
    _equal(manifest["files_digest"], inventory_digest(files), "file inventory digest")
    config = load_velocity_config(root / "config.json")
    _equal(
        manifest["config_digest"],
        sha256(strict_json(config, indent=None).encode()),
        "config digest",
    )
    source_lock = read_json_text((root / "source_lock.json").read_text())
    _equal(
        source_lock["schema_version"],
        "v4.4.intrinsic_velocity.source_lock.v1",
        "source lock schema",
    )
    _equal(source_lock["frozen_source"], config["source"], "source freeze lock")
    _equal(
        source_lock["generation_git_revision"], revision, "source generation revision"
    )
    live_source = {
        key: value for key, value in assert_v4_2b_source_lock().items() if key != "root"
    }
    _equal(
        strict_json(source_lock["verified_source"]),
        strict_json(live_source),
        "verified source identity",
    )
    rows = [
        read_json_text(line)
        for line in (root / "velocity_samples.jsonl").read_text().splitlines()
        if line.strip()
    ]
    _equal(len(rows), 60, "smoke row count")
    keys = [
        (row["case_id"], tuple(row["grid_index"]), row["mechanism_id"]) for row in rows
    ]
    expected_keys = {
        (case, grid, arm)
        for case in CASE_IDS
        for grid in SMOKE_GRID_INDICES
        for arm in FROZEN_MECHANISM_IDS
    }
    if len(set(keys)) != 60 or set(keys) != expected_keys:
        raise V4_4ArtifactError("smoke selection is incomplete or duplicated")
    source_rows = {}
    for case in CASE_IDS:
        for identity, atlas_row in iter_retained_atlas_rows(case):
            if identity.grid_index in SMOKE_GRID_INDICES:
                source_rows[(case, identity.grid_index, identity.mechanism_id)] = (
                    identity,
                    atlas_row,
                )
    paired: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for key, row in zip(keys, rows, strict=True):
        identity, source_row = source_rows[key]
        _equal(row["q_sample_id"], identity.q_sample_id, "source sample identity")
        _equal(row["source_relpath"], identity.source_relpath, "source relative path")
        _equal(
            row["source_config_digest"],
            identity.config_digest,
            "source config identity",
        )
        _equal(
            row["source_revision"], identity.source_revision, "source revision identity"
        )
        _equal(
            row["mechanism_pair_id"],
            identity.mechanism_pair_id,
            "mechanism pair identity",
        )
        _equal(
            row["source_snapshot"], source_row.to_dict()["snapshot"], "frozen snapshot"
        )
        verify_velocity_record(row)
        paired.setdefault((row["case_id"], row["q_sample_id"]), []).append(row)
    for pair in paired.values():
        pose_tolerance = max(
            float(row["source_snapshot"]["provenance"].get("state_tolerance", 1e-12))
            for row in pair
        )
        for row in pair[1:]:
            for field in ("q", "x"):
                delta = np.asarray(row["source_snapshot"][field]) - np.asarray(
                    pair[0]["source_snapshot"][field]
                )
                if np.any(np.abs(delta) > pose_tolerance):
                    raise V4_4ArtifactError(
                        f"paired {field} exceeds inherited source state tolerance"
                    )
    selection = selection_record(rows)
    _equal(
        read_json_text((root / "selection.json").read_text()),
        selection,
        "selection metadata",
    )
    _equal(
        manifest["selection_digest"], selection["selection_digest"], "selection digest"
    )
    aggregate = aggregate_velocity_rows(rows)
    _equal(
        read_json_text((root / "aggregate.json").read_text()),
        aggregate,
        "aggregate accounting",
    )
    for field in ("n_rows", "n_pairs", "n_ik_requests"):
        _equal(manifest[field], aggregate[field], field)
    return {"output": str(root), "files_digest": manifest["files_digest"], **aggregate}
