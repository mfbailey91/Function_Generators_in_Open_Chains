"""Exact resource limits for the registered one-shot timing attempts."""

from __future__ import annotations

from dataclasses import dataclass

V5_ID = "p05a_probe_timing_v5"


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


def monitored_timing_caps(run_id: str) -> MonitoredTimingCaps:
    """Return the published caps without granting any authority to launch."""
    return _V5 if run_id == V5_ID else _ORIGINAL
