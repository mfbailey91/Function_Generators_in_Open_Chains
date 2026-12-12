from pathlib import Path

import pytest

from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_phase_b import (
    PHASE_A_MANIFEST,
    PhaseBDiagnosticError,
    _check_frozen_inputs,
    _effective_limits,
)

ROOT = Path(__file__).resolve().parents[2]


def test_phase_b_frozen_inputs_bind_previously_censored_work_first() -> None:
    manifest = read_population_json(ROOT / PHASE_A_MANIFEST)
    _check_frozen_inputs(ROOT, manifest)
    manifest["ordered_cells"][0], manifest["ordered_cells"][1] = (
        manifest["ordered_cells"][1],
        manifest["ordered_cells"][0],
    )
    with pytest.raises(PhaseBDiagnosticError, match="censored cell must be first"):
        _check_frozen_inputs(ROOT, manifest)


def test_phase_b_can_only_lower_measurement_envelope() -> None:
    caps = read_population_json(ROOT / PHASE_A_MANIFEST)["caps"]
    ledger = {"remaining_cpu_seconds": 8342.9, "remaining_artifact_bytes": 10**9}
    limits = _effective_limits(caps, ledger)
    assert limits["aggregate_cpu_seconds"] == 1142
    assert limits["worker_cpu_seconds"] == 992
    adjusted = _effective_limits(caps, ledger, startup_child_cpu_seconds=0.01)
    assert adjusted["worker_cpu_seconds"] == 991
    ledger["remaining_artifact_bytes"] = 512 * 1024**2 - 1
    with pytest.raises(PhaseBDiagnosticError, match="live allowance"):
        _effective_limits(caps, ledger)
