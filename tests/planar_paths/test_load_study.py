from fractions import Fraction

import numpy as np

from inequality_mechanisms.experiments.planar_paths.load_study import (
    _probe_parameters,
    _reciprocal_bounds,
)


def test_probes_keep_original_points_and_look_on_both_sides_of_switch() -> None:
    force = np.array([[0.2, 0.7], [0.9, 0.5], [0.7, 0.4], [0.3, 0.2]])
    times, stationary, switches = _probe_parameters(force, len(force))
    assert stationary == switches == 1
    assert min(times) == 0.0 and max(times) == 1.0
    switch = (0.5 / 0.9) / 3
    assert sum(0.0 < t < switch for t in times) == 1
    assert any(switch < t < 1 / 3 for t in times)


def test_requested_load_threshold_brackets_exact_binary_operands() -> None:
    lower, upper = _reciprocal_bounds(0.75)
    assert Fraction(lower) < Fraction(4, 3) < Fraction(upper)
    assert _reciprocal_bounds(0.25) == (4.0, 4.0)
