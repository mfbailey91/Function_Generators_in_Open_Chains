"""Exercise the hard-slot allocations without generating scientific results."""

from pathlib import Path

import pytest

from inequality_mechanisms.experiments.v4.population_budget_profile import (
    PriorProfileSlots,
    ProfileLaunch,
    _effective_budget,
    settled_slot,
)

_GIB = 1024**3
_CAPS = {
    "retained_bytes": 3 * _GIB,
    "combined_bytes": 6 * _GIB,
    "max_rss_bytes": 4 * _GIB,
    "max_ram_fraction": 0.5,
}


def test_censored_scratch_can_be_retained_under_shared_envelope() -> None:
    previous = 700 * 1024**2
    limits = _effective_budget(
        _CAPS,
        slot="b2",
        slot_cpu=18_000,
        settled_retained=previous,
        host_ram=36 * _GIB,
        startup_child_cpu=2.1,
    )
    assert previous + limits.combined_bytes < _CAPS["retained_bytes"]
    assert limits.peak_rss_bytes == 4 * _GIB
    assert (
        limits.worker_cpu_seconds
        + limits.supervisor_cpu_seconds
        + (limits.termination_margin_seconds + 3)
        == 18_000
    )


def test_e_reserves_all_six_independent_readbacks() -> None:
    limits = _effective_budget(
        _CAPS,
        slot="e",
        slot_cpu=2_800,
        settled_retained=_GIB,
        host_ram=6 * _GIB,
        startup_child_cpu=0,
    )
    assert limits.aggregate_cpu_seconds == 1_900
    assert limits.peak_rss_bytes == 3 * _GIB


def test_settlement_counts_retained_runtime_and_existing_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve()
    native = root / ".phase_runtime"
    native.mkdir()
    (native / "retained.bin").write_bytes(b"x" * 200)
    budget = _effective_budget(
        _CAPS,
        slot="a",
        slot_cpu=6000,
        settled_retained=500,
        host_ram=24 * _GIB,
        startup_child_cpu=0.0,
    )
    launch = ProfileLaunch(
        root,
        {
            "slot": "a",
            "source_revision": "a" * 40,
            "checkout_revision": "a" * 40,
            "manifest_sha256": "b" * 64,
            "prior_retained_bytes": 500,
            "prior_cpu_seconds_charged": 0,
            "prior_readback_cpu_seconds_charged": 0,
        },
        budget,
        PriorProfileSlots({}, retained_bytes=500),
    )
    monkeypatch.setattr(
        "inequality_mechanisms.experiments.v4.population_budget_profile.process_tree_cpu_seconds",
        lambda: 45.8,
    )
    result = settled_slot(
        launch,
        {
            "status": "censored",
            "peak_combined_bytes": 220,
            "aggregate_rss_upper_bound_bytes": _GIB,
        },
        _CAPS,
    )
    assert result["cpu_seconds_charged"] == 47
    assert result["diagnostic_state"] == "censored"
    assert result["new_scientific_cells"] == 0
    assert (
        result["diagnostic_retained_bytes"]
        == 200 + (root / "settlement.json").stat().st_size
    )
    assert (
        result["accounted_peak_combined_bytes"]
        == 500 + result["diagnostic_retained_bytes"]
    )
