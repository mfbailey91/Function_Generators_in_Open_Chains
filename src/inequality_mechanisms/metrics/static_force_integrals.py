"""Quadrature and geometric checks for the planar unit-effort force area."""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import lru_cache
from itertools import pairwise

import numpy as np
from numpy.typing import ArrayLike, NDArray

Box = tuple[tuple[float, float], tuple[float, float]]
InverseSlope = Callable[[int, float], float]


@lru_cache
def _legendre_rule(order: int) -> tuple[tuple[float, float], ...]:
    nodes, weights = np.polynomial.legendre.leggauss(order)
    return tuple((float(x), float(w)) for x, w in zip(nodes, weights, strict=True))


def gauss_interval(lo: float, hi: float, order: int) -> tuple[tuple[float, float], ...]:
    """Map Gauss–Legendre nodes and weights onto one nonempty Q interval."""
    if not (math.isfinite(lo) and math.isfinite(hi) and lo < hi and order >= 1):
        raise ValueError(
            "quadrature requires a finite nonempty interval and positive order"
        )
    center = (lo + hi) / 2.0
    halfwidth = (hi - lo) / 2.0
    return tuple(
        (center + halfwidth * x, halfwidth * w) for x, w in _legendre_rule(order)
    )


def integrate_separable_inverse(
    box: Box, inverse_slope: InverseSlope, order: int, *, subdivide: bool = False
) -> float:
    """Integrate |det(du/dq)| using a tensor rule factored by independent axes.

    Each axis evaluates its certified branch inverse derivative. A midpoint
    split on both axes is equivalent to summing the four tensor subrectangles.
    """
    axis_integrals = []
    for axis, (lo, hi) in enumerate(zip(*box, strict=True)):
        cuts = (lo, (lo + hi) / 2.0, hi) if subdivide else (lo, hi)
        axis_integral = math.fsum(
            abs(inverse_slope(axis, q)) * weight
            for left, right in pairwise(cuts)
            for q, weight in gauss_interval(left, right, order)
        )
        if not math.isfinite(axis_integral) or axis_integral <= 0.0:
            raise ValueError(f"unusable inverse derivative integral on axis {axis}")
        axis_integrals.append(axis_integral)
    return math.prod(axis_integrals)


def inverse_diagonal(j_g: ArrayLike) -> NDArray[np.float64]:
    """Absolute reciprocal gains for a differentiably invertible separable 2R arm."""
    matrix = np.asarray(j_g, dtype=np.float64)
    if matrix.shape != (2, 2) or not np.all(np.isfinite(matrix)):
        raise ValueError("the area rule requires finite planar transmission gains")
    gains = matrix.diagonal()
    if matrix[0, 1] != 0.0 or matrix[1, 0] != 0.0 or np.any(gains == 0.0):
        raise ValueError("the area rule requires a separable nonsingular transmission")
    return np.abs(1.0 / gains)


def ordered_polygon_area(vertices: ArrayLike) -> float:
    """Shoelace area measured from the kernel's cyclic force-polygon vertices."""
    points = np.asarray(vertices, dtype=np.float64)
    if points.shape != (4, 2) or not np.all(np.isfinite(points)):
        raise ValueError("expected four finite planar force vertices")
    x, y = points.T
    next_x, next_y = np.roll(points, -1, axis=0).T
    return 0.5 * abs(math.fsum(x * next_y - y * next_x))


def relative_error(actual: float, expected: float) -> float:
    """Error for positive, finite area and quadrature operands."""
    if not (math.isfinite(actual) and math.isfinite(expected) and expected > 0.0):
        raise ValueError(
            "a relative area check requires finite operands and a positive target"
        )
    return abs(actual / expected - 1.0)
