from pathlib import Path

import numpy as np
import pytest

from inequality_mechanisms.audits.planar_static import _verify_plus_y


def test_readback_rejects_an_inferior_elbow_or_missing_choice(tmp_path: Path) -> None:
    path = tmp_path / "cartesian.npz"
    jacobians = np.array([[[[1.0, 0.0], [0.0, 2.0]]], [[[1.0, 0.0], [0.0, 1.0]]]])
    arrays = {
        "sample_index": np.array([10, 10]),
        "best_sample_index": np.array([10]),
        "status": np.zeros((2, 1), dtype=int),
        "j_xu": jacobians,
        "best_row": np.array([[[1]]]),
    }
    np.savez(path, **arrays)
    assert _verify_plus_y(path, 0) == (2, 1)
    np.savez(path, **(arrays | {"best_row": np.array([[[0]]])}))
    with pytest.raises(ValueError, match="independently minimized demand"):
        _verify_plus_y(path, 0)
    np.savez(path, **(arrays | {"best_row": np.array([[[-1]]])}))
    with pytest.raises(ValueError, match="missingness"):
        _verify_plus_y(path, 0)
