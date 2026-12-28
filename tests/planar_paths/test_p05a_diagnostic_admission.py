from dataclasses import replace

import pytest

from inequality_mechanisms.audits.p05a_qualification import PHASES
from inequality_mechanisms.audits.planar_p05a import (
    P05A_DIAGNOSTIC_SHARDS,
    _verify_diagnostic_capacity,
    diagnostic_workload_digest,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget


def _inputs(retry):
    seconds = 180
    mib = 1024**2
    limits = PhaseBBudget(seconds, 120, 30, 16 * mib, 16 * mib, 32 * mib, 2**30)
    config = {
        "worker_wall_seconds": dict.fromkeys(PHASES, seconds),
        "sealed_verification": {
            "cpu_seconds": 60,
            "wall_seconds": 90,
            "max_attempts": 1,
        },
        "timing_work": {phase: {"max_attempts": 1 + retry} for phase in PHASES},
    }
    allowance = {
        "generation_cpu_seconds": seconds,
        "replay_cpu_seconds": seconds,
        "retry_cpu_seconds": retry * seconds,
    }
    recovery = {
        "cpu_microseconds": (2 + retry) * seconds * 1_000_000,
        "retained_bytes": limits.retained_bytes,
        "temporary_bytes": limits.temporary_bytes,
        "combined_bytes": limits.combined_bytes,
        "rss_bytes": limits.peak_rss_bytes,
        "max_attempts": 2 + retry,
    }
    return config, allowance, limits, recovery


@pytest.mark.parametrize("retry", [0, 1])
def test_both_mandatory_attempts_and_optional_shared_retry_are_funded(retry):
    _verify_diagnostic_capacity(*_inputs(retry))


@pytest.mark.parametrize(
    "field,value", [("cpu_microseconds", 1), ("max_attempts", 1), ("max_attempts", 4)]
)
def test_aggregate_must_cover_every_exact_reservation(field, value):
    config, allowance, limits, recovery = _inputs(1)
    recovery[field] = value
    with pytest.raises(RunAdmissionError, match="cannot fund both phase reservations"):
        _verify_diagnostic_capacity(config, allowance, limits, recovery)


@pytest.mark.parametrize("field", ["replay_cpu_seconds", "retry_cpu_seconds"])
def test_each_funded_attempt_covers_the_runtime_partitions(field):
    config, allowance, limits, recovery = _inputs(1)
    allowance[field] -= 1
    recovery["cpu_microseconds"] -= 1_000_000
    with pytest.raises(RunAdmissionError, match="cannot fund both phase reservations"):
        _verify_diagnostic_capacity(config, allowance, limits, recovery)


def test_staging_cannot_exceed_recovery_combined_or_runtime_peak():
    config, allowance, limits, recovery = _inputs(1)
    with pytest.raises(RunAdmissionError, match="runtime storage or RSS"):
        _verify_diagnostic_capacity(
            config, allowance, replace(limits, temporary_bytes=1), recovery
        )
    recovery["combined_bytes"] = recovery["temporary_bytes"] - 1
    with pytest.raises(RunAdmissionError, match="runtime storage or RSS"):
        _verify_diagnostic_capacity(config, allowance, limits, recovery)


def test_funded_reservation_cannot_exceed_declared_aggregate_ceiling():
    config, allowance, limits, recovery = _inputs(1)
    allowance["replay_cpu_seconds"] += 1
    recovery["cpu_microseconds"] += 1_000_000
    with pytest.raises(RunAdmissionError, match="cannot fund both phase reservations"):
        _verify_diagnostic_capacity(config, allowance, limits, recovery)


@pytest.mark.parametrize("phase", PHASES)
def test_each_phase_can_use_the_single_shared_retry(phase):
    config, allowance, limits, recovery = _inputs(1)
    config["timing_work"][phase]["max_attempts"] = 1
    with pytest.raises(RunAdmissionError, match="declared attempt policy"):
        _verify_diagnostic_capacity(config, allowance, limits, recovery)


def test_wall_and_reader_limits_apply_to_the_common_admission():
    config, allowance, limits, recovery = _inputs(1)
    config["worker_wall_seconds"]["independent_replay"] = True
    with pytest.raises(
        RunAdmissionError, match="finite launch and independent readback"
    ):
        _verify_diagnostic_capacity(config, allowance, limits, recovery)
    config["worker_wall_seconds"]["independent_replay"] = 180
    config["sealed_verification"]["max_attempts"] = 2
    with pytest.raises(
        RunAdmissionError, match="finite launch and independent readback"
    ):
        _verify_diagnostic_capacity(config, allowance, limits, recovery)


def test_workload_digest_omits_future_proof_and_machine_key_but_binds_ordered_work():
    config, _, _, _ = _inputs(1)
    shards = tuple(sorted(P05A_DIAGNOSTIC_SHARDS.items()))
    before = diagnostic_workload_digest(config, shards)
    config["memory_preflight"] = {"sha256": "future"}
    config["timing_work"]["generation"]["execution_sha256"] = "derived"
    assert before == diagnostic_workload_digest(config, shards)
    assert before != diagnostic_workload_digest(config, tuple(reversed(shards)))
    config["timing_work"]["generation"]["max_attempts"] = 3
    assert before != diagnostic_workload_digest(config, shards)
