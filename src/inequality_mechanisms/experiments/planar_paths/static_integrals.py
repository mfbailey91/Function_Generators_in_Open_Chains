"""P01 mounted force-area conservation and independent polygon controls."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.experiments.planar_paths.protocol import (
    FULL_DOMAIN_ID,
    HISTORICAL_DOMAIN_ID,
)
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import snapshot_at_shared_q
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.mechanisms.operating_branch import OperatingBranch
from inequality_mechanisms.metrics.static_force_integrals import (
    Box,
    InverseSlope,
    gauss_interval,
    integrate_separable_inverse,
    inverse_diagonal,
    ordered_polygon_area,
    relative_error,
)
from inequality_mechanisms.metrics.static_wrench import (
    WrenchStateStatus,
    static_wrench_from_maps,
    static_wrench_from_snapshot,
)

_ARM_NAMES = ("fourbar", "span_matched_gearbox")
_DIRECTION = (0.6, -0.8)
_REVERSE_DIRECTION = (-0.6, 0.8)
_DIRECTIONS = {"forward": _DIRECTION, "reverse": _REVERSE_DIRECTION}


def _bounds(record: Mapping[str, Sequence[float]]) -> Box:
    lo, hi = record["lower"], record["upper"]
    return (float(lo[0]), float(lo[1])), (float(hi[0]), float(hi[1]))


def _area(box: Box) -> float:
    return math.prod(hi - lo for lo, hi in zip(*box, strict=True))


def _integral_checks(
    box: Box,
    slopes: Mapping[str, InverseSlope],
    volumes: Mapping[str, float],
    orders: Sequence[int],
    tolerance: float,
) -> dict[str, Any]:
    """Compare two highest Gauss levels to the endpoint targets and each other."""
    expected = {
        **{arm_id: 4.0 * volume for arm_id, volume in volumes.items()},
        "uniform_q_fourbar_to_gearbox_area_ratio": volumes[_ARM_NAMES[0]]
        / volumes[_ARM_NAMES[1]],
    }
    attempts = []
    for subdivide in (False, True):
        estimates: dict[str, dict[str, float]] = {}
        for order in orders:
            integrals = {
                arm_id: 4.0
                * integrate_separable_inverse(box, slope, order, subdivide=subdivide)
                for arm_id, slope in slopes.items()
            }
            # The gearbox Jacobian is constant. Its integrated inverse
            # determinant is its pointwise inverse determinant times |Q|.
            integrals["uniform_q_fourbar_to_gearbox_area_ratio"] = (
                integrals[_ARM_NAMES[0]] / integrals[_ARM_NAMES[1]]
            )
            estimates[str(order)] = integrals
        previous, latest = (estimates[str(order)] for order in orders[-2:])
        residuals = {
            key: {
                "penultimate_to_target": relative_error(previous[key], target),
                "highest_to_target": relative_error(latest[key], target),
                "highest_to_penultimate": relative_error(latest[key], previous[key]),
            }
            for key, target in expected.items()
        }
        passed = all(
            error <= tolerance
            for residual in residuals.values()
            for error in residual.values()
        )
        attempts.append(
            {
                "rectangles": 4 if subdivide else 1,
                "estimates_by_order": estimates,
                "relative_errors": residuals,
                "passed": passed,
            }
        )
        if passed:
            break
    return {
        "passed": passed,
        "target": expected,
        "uniform_q_target_equals_one_at_tolerance": relative_error(
            expected["uniform_q_fourbar_to_gearbox_area_ratio"], 1.0
        )
        <= tolerance,
        "attempts": attempts,
    }


def _preimage(
    branch: OperatingBranch, box: Box, tolerance: float
) -> tuple[dict[str, Any], InverseSlope]:
    """Independently invert the two Q corners and check the endpoint round trips."""
    cert = branch.certificate
    endpoints = [np.asarray(branch.inverse(point), dtype=np.float64) for point in box]
    endpoint_residual = max(
        float(np.max(np.abs(branch.forward(value) - q)))
        for value, q in zip(endpoints, box, strict=True)
    )
    lower = np.minimum(*endpoints)
    upper = np.maximum(*endpoints)
    volume = float(np.prod(upper - lower))
    midpoint = (np.asarray(box[0]) + box[1]) / 2.0
    inverse = branch.cached_inverse()

    def slope(axis: int, value: float) -> float:
        q = midpoint.copy()
        q[axis] = value
        return float(inverse_diagonal(branch.jacobian(inverse(q)))[axis])

    return (
        {
            "passed": bool(endpoint_residual <= tolerance and volume > 0.0),
            "certified_q_bounds": {
                "lower": list(cert.output_lower),
                "upper": list(cert.output_upper),
            },
            "certified_u_bounds": {
                "lower": list(cert.input_lower),
                "upper": list(cert.input_upper),
            },
            "preimage_u_bounds": {"lower": lower.tolist(), "upper": upper.tolist()},
            "input_area": volume,
            "endpoint_round_trip_max_rad": endpoint_residual,
        },
        slope,
    )


def _polygon_checks(
    arm: AtlasArm, model: Planar2R, box: Box, order: int, tolerance: float
) -> dict[str, Any]:
    """Integrate measured polygon areas over the regular part of a tensor rule."""
    robot = arm.robot.with_cached_inverse()
    rules = [gauss_interval(lo, hi, order) for lo, hi in zip(*box, strict=True)]
    statuses: Counter[str] = Counter()
    omitted = []
    area_on_regular = []
    transformed_on_regular = []
    omitted_change_of_variables = []
    max_polygon_error = 0.0
    max_integrand_error = 0.0
    max_sign_error = 0.0
    max_regular_condition = 0.0
    for q1, w1 in rules[0]:
        for q2, w2 in rules[1]:
            q = (q1, q2)
            weight = w1 * w2
            x0, x1 = model.forward(q)
            snapshot = snapshot_at_shared_q(robot, q=q, x=(float(x0), float(x1)))
            wrench = static_wrench_from_snapshot(snapshot, named_directions=_DIRECTIONS)
            exact_transform = 4.0 * float(np.prod(inverse_diagonal(wrench.j_g)))
            statuses[wrench.status.value] += 1
            if wrench.status != WrenchStateStatus.REGULAR or wrench.vertices is None:
                omitted_change_of_variables.append(weight * exact_transform)
                omitted.append(
                    {"q": list(q), "status": wrench.status.value, "q_weight": weight}
                )
                continue
            polygon_area = ordered_polygon_area(wrench.vertices)
            determinant_area = 4.0 / abs(float(np.linalg.det(wrench.j_xu)))
            area_times_det_j = polygon_area * abs(float(np.linalg.det(wrench.j_f)))
            condition = snapshot.rank_u_to_x.condition_number
            if condition is None:
                raise ValueError(
                    "regular wrench has no finite composite condition number"
                )
            max_regular_condition = max(max_regular_condition, condition)
            max_polygon_error = max(
                max_polygon_error, relative_error(polygon_area, determinant_area)
            )
            max_integrand_error = max(
                max_integrand_error, relative_error(area_times_det_j, exact_transform)
            )
            max_sign_error = max(
                max_sign_error,
                relative_error(
                    wrench.directional_capacity["forward"],
                    wrench.directional_capacity["reverse"],
                ),
            )
            area_on_regular.append(weight * area_times_det_j)
            transformed_on_regular.append(weight * exact_transform)

    polygon_integral = math.fsum(area_on_regular)
    reference_integral = math.fsum(transformed_on_regular)
    integral_residual = (
        relative_error(polygon_integral, reference_integral)
        if reference_integral
        else None
    )
    return {
        "passed": integral_residual is not None
        and max(
            integral_residual, max_polygon_error, max_integrand_error, max_sign_error
        )
        <= tolerance
        and WrenchStateStatus.INVALID_MECHANISM_STATE.value not in statuses,
        "tensor_order": order,
        "sample_statuses": dict(statuses),
        "polygon_times_det_j_integral_on_regular_nodes": polygon_integral,
        "change_of_variables_integral_on_regular_nodes": reference_integral,
        "change_of_variables_integral_on_omitted_nodes": math.fsum(
            omitted_change_of_variables
        ),
        "compared_integral_relative_error": integral_residual,
        "max_polygon_to_determinant_relative_error": max_polygon_error,
        "max_polygon_transform_relative_error": max_integrand_error,
        "max_force_sign_relative_error": max_sign_error,
        "max_regular_condition": max_regular_condition,
        "omitted_polygon_samples": omitted,
    }


def _fixture_checks(orders: Sequence[int], tolerance: float) -> dict[str, Any]:
    full: Box = ((-1.0, -1.0), (1.0, 1.0))
    cropped: Box = ((-0.8, -0.3), (0.2, 0.6))
    slopes = (0.25, 0.125)
    fixtures = {}
    for name, box, reflection, affine in (
        ("non_affine_separable", full, 1.0, False),
        ("reflected_branch", full, -1.0, False),
        ("cropped_unequal_input_volumes", cropped, 1.0, False),
        ("duplicate_affine_arms", cropped, 1.0, True),
    ):
        branch = ((reflection, 1.0), (0.0, 0.0) if affine else slopes)

        def inverse_slope(axis: int, q: float, params: Box = branch) -> float:
            signs, coefficients = params
            return signs[axis] * (1.0 + 2.0 * coefficients[axis] * q)

        def preimage_endpoint(axis: int, q: float, params: Box = branch) -> float:
            signs, coefficients = params
            return signs[axis] * (q + coefficients[axis] * (q * q - 1.0))

        volume = math.prod(
            abs(preimage_endpoint(axis, hi) - preimage_endpoint(axis, lo))
            for axis, (lo, hi) in enumerate(zip(*box, strict=True))
        )
        check = _integral_checks(
            box,
            {_ARM_NAMES[0]: inverse_slope, _ARM_NAMES[1]: lambda _axis, _q: 1.0},
            {_ARM_NAMES[0]: volume, _ARM_NAMES[1]: _area(box)},
            orders,
            tolerance,
        )
        expects_equality = name != "cropped_unequal_input_volumes"
        check["passed"] = (
            check["passed"]
            and check["uniform_q_target_equals_one_at_tolerance"] == expects_equality
        )
        fixtures[name] = check

    q = (0.25, 0.5)
    model = Planar2R()
    jg = np.diag([-1.0, 0.5])
    jf = model.jacobian(q)
    wrench = static_wrench_from_maps(
        q=q,
        u=(-0.25, 1.0),
        x=model.forward(q),
        j_g=jg,
        j_f=jf,
        j_xu=jf @ jg,
        named_directions=_DIRECTIONS,
    )
    sign_error = relative_error(
        wrench.directional_capacity["forward"], wrench.directional_capacity["reverse"]
    )
    fixtures["force_sign_symmetry"] = {
        "passed": sign_error <= tolerance,
        "q": list(q),
        "status": wrench.status.value,
        "capacities": dict(wrench.directional_capacity),
        "relative_error": sign_error,
    }
    singularity = {}
    for kind, q2 in (("exact", 0.0), ("near", 1e-9)):
        joint = (0.0, q2)
        jac = model.jacobian(joint)
        result = static_wrench_from_maps(
            q=joint,
            u=joint,
            x=model.forward(joint),
            j_g=np.eye(2),
            j_f=jac,
            j_xu=jac,
            named_directions=_DIRECTIONS,
        )
        expected = (
            WrenchStateStatus.UNBOUNDED_IDEAL_DIRECTION
            if kind == "exact"
            else WrenchStateStatus.NEAR_SINGULAR
        )
        singularity[kind] = {
            "passed": result.status == expected,
            "q": list(joint),
            "typed_status": result.status.value,
            "polygon_area_used": False,
            "change_of_variables_integrand": 4.0
            * float(np.prod(inverse_diagonal(result.j_g))),
        }
    fixtures["singular_geometry_diagnostics"] = {
        "passed": all(row["passed"] for row in singularity.values()),
        "samples": singularity,
    }
    return fixtures


def run_static_integrals(root: Path, config: Mapping[str, Any]) -> dict[str, Any]:
    """Produce P01 diagnostics without writing to either historical or new evidence."""
    settings = config["p01_force_atlas"]["area_integration"]
    orders = tuple(int(order) for order in settings["tensor_gauss_orders"])
    tolerance = float(settings["relative_acceptance"])
    state_tolerance = float(config["numerics"]["state_tolerance_rad"])
    l1, l2 = config["robot"]["links"]
    model = Planar2R(l1, l2)
    registry = load_frozen_v3_6d_registry(repo_root=root)
    cases = {}
    for mounted in realize_mounted_cases(registry):
        case_id = mounted.case.case_id
        arms = arms_for_realized(mounted, L1=l1, L2=l2)
        domains = {}
        for domain_id, record in (
            (FULL_DOMAIN_ID, config["domains"][FULL_DOMAIN_ID]["cases"][case_id]),
            (HISTORICAL_DOMAIN_ID, config["domains"][HISTORICAL_DOMAIN_ID]),
        ):
            box = _bounds(record)
            volumes = {}
            slopes = {}
            controls = {}
            for arm_id, arm in arms.items():
                preimage, slope = _preimage(arm.branch, box, state_tolerance)
                volumes[arm_id] = preimage["input_area"]
                slopes[arm_id] = slope
                polygon = _polygon_checks(arm, model, box, orders[0], tolerance)
                controls[arm_id] = {
                    "passed": preimage["passed"] and polygon["passed"],
                    "preimage": preimage,
                    "polygon": polygon,
                }
            quadrature = _integral_checks(box, slopes, volumes, orders, tolerance)
            domains[domain_id] = {
                "passed": quadrature["passed"]
                and all(row["passed"] for row in controls.values()),
                "q_bounds": {"lower": list(box[0]), "upper": list(box[1])},
                "q_area": _area(box),
                "certificate_clipping": record.get("clipping", []),
                "quadrature": quadrature,
                "arms": controls,
            }
        cases[case_id] = domains
    fixtures = _fixture_checks(orders, tolerance)
    passed = all(row["passed"] for row in fixtures.values()) and all(
        row["passed"] for domains in cases.values() for row in domains.values()
    )
    return {
        "schema_version": "planar.paths.force_integrals.v1",
        "passed": passed,
        "relative_tolerance": tolerance,
        "state_round_trip_tolerance_rad": state_tolerance,
        "orders": list(orders),
        "interpretation": "Cartesian integration with IK multiplicity over each Q box",
        "cases": cases,
        "fixtures": fixtures,
    }
