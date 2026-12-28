"""Exact resource limits for the registered one-shot diagnostic attempts."""

from __future__ import annotations

from dataclasses import dataclass

V5_ID = "p05a_probe_timing_v5"
V6_ID = "p05a_probe_timing_v6"
SPATIAL_ID = "p05a_probe_spatial_v1"
SPATIAL_CEILING_BYTES = 4 * 1024**3
SPATIAL_STOP_BYTES = 3584 * 1024**2

V6_POLL_MS = 200
V6_WARNING_GAP_MS = 2_000
V6_MAX_GAP_MS = 5_000
V6_CUMULATIVE_GAP_MS = 10_000
V6_WALL_RESERVE_SECONDS = 12


def v6_sampling_policy() -> dict[str, int | str]:
    """Prospective per-phase limits. Equality at each threshold is allowed."""
    return {
        "independent_monitor_poll_target_ms": V6_POLL_MS,
        "independent_monitor_warning_gap_ms": V6_WARNING_GAP_MS,
        "independent_monitor_max_gap_ms": V6_MAX_GAP_MS,
        "independent_monitor_cumulative_gap_ms": V6_CUMULATIVE_GAP_MS,
        "gap_clock": "max_monotonic_and_civil_interval",
        "gap_charge": "entire_interval_once_per_warning_per_phase",
    }


@dataclass(frozen=True, slots=True)
class MonitoredPhaseCaps:
    aggregate_cpu_seconds: int
    worker_cpu_seconds: int
    wall_seconds: int
    supervisor_cpu_seconds: int = 3_000
    termination_margin_seconds: int = 600


@dataclass(frozen=True, slots=True)
class MonitoredTimingCaps:
    generation: MonitoredPhaseCaps
    independent_replay: MonitoredPhaseCaps
    verify: MonitoredPhaseCaps
    aggregate_cpu_seconds: int
    wall_seconds: int
    handoff_cpu_seconds: int
    handoff_wall_seconds: int

    def phase(self, role: str) -> MonitoredPhaseCaps:
        if role == "generation":
            return self.generation
        if role == "independent_replay":
            return self.independent_replay
        if role == "verify":
            return self.verify
        raise ValueError(f"Unknown monitored timing phase {role!r}")


_ORIGINAL_PHASE = MonitoredPhaseCaps(21_600, 18_000, 28_800)
_ORIGINAL = MonitoredTimingCaps(
    _ORIGINAL_PHASE,
    _ORIGINAL_PHASE,
    _ORIGINAL_PHASE,
    64_800,
    86_400,
    0,
    0,
)
_V5_WRITE_PHASE = MonitoredPhaseCaps(68_400, 64_800, 82_800)
_V5 = MonitoredTimingCaps(
    _V5_WRITE_PHASE,
    _V5_WRITE_PHASE,
    MonitoredPhaseCaps(86_400, 82_800, 108_000),
    230_400,
    288_000,
    7_200,
    14_400,
)


_SPATIAL_PHASE = MonitoredPhaseCaps(93_600, 90_000, 115_200)
_SPATIAL = MonitoredTimingCaps(
    _SPATIAL_PHASE,
    _SPATIAL_PHASE,
    _SPATIAL_PHASE,
    288_000,
    360_000,
    7_200,
    14_400,
)


def monitored_timing_caps(run_id: str) -> MonitoredTimingCaps:
    """Return the published caps without granting any authority to launch."""
    if run_id == SPATIAL_ID:
        return _SPATIAL
    return _V5 if run_id in (V5_ID, V6_ID) else _ORIGINAL
