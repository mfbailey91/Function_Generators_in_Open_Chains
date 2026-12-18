import copy
from dataclasses import asdict
from itertools import product
from pathlib import Path

import pytest
from scripts.check_planar_p05a_timing_evidence import _check_proof_keys, _check_readback

from inequality_mechanisms.audits.p05a_qualification import PHASES
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import _check_roster
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    readback_measurement_valid,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import SealedPackage

REPO = Path(__file__).resolve().parents[2]


def _rows(protocol, field, choices):
    return [
        {"arm_id": arm, "domain": domain, field: choice}
        for arm, domain, choice in product(
            protocol.config["matrix"]["arm_ids"],
            protocol.config["matrix"]["domain_ids"],
            choices,
        )
    ]


def test_same_count_with_a_swapped_timing_key_is_not_a_complete_roster():
    protocol = load_p05a_protocol(REPO)
    observation = {
        "route_results": _rows(protocol, "objective", ("travel", "load", "loss")),
        "timed_results": _rows(protocol, "policy", ("with_waits", "no_waits")),
    }
    _check_roster(protocol, observation)
    observation["timed_results"][0]["arm_id"] = "unregistered_arm"
    with pytest.raises(ValueError, match="timed diagnostic roster"):
        _check_roster(protocol, observation)


def test_twelve_distinct_authenticated_timing_proof_keys_are_required():
    protocol = load_p05a_protocol(REPO)
    rows = _rows(protocol, "policy", ("with_waits", "no_waits"))
    proofs = [
        {
            "event": "p05a_timing_proof",
            "complete": True,
            "reused": False,
            "key": {
                "arm_id": row["arm_id"],
                "domain_id": row["domain"],
                "objective": "timed_loss"
                if row["policy"] == "with_waits"
                else "timed_loss_no_wait",
            },
        }
        for row in rows
    ]
    observation = {"timed_results": rows}
    _check_proof_keys(observation, proofs)
    with pytest.raises(ValueError, match="proof coverage"):
        _check_proof_keys(observation, proofs[:-1])
    with pytest.raises(ValueError, match="proof coverage"):
        _check_proof_keys(observation, [*proofs[:-1], proofs[0]])


def test_readback_receipt_rejects_truncation_fewer_proofs_and_wrong_seal(tmp_path):
    identity = ProductionIdentity(
        source_revision="a" * 40,
        config_digest="b" * 64,
        bank_digest="c" * 64,
        task_digest="d" * 64,
        campaign_id="planar_2r_p05a_v1/p05a_probe_timing_v1",
    )
    manifest = "e" * 64
    package = SealedPackage(
        tmp_path,
        identity,
        "completed",
        manifest,
        "f" * 64,
        (),
        (),
        0,
        36,
        0,
        False,
        (),
        (),
    )
    digests = dict.fromkeys(PHASES, "f" * 64)
    config = {
        "sealed_verification": {"cpu_seconds": 5, "wall_seconds": 6, "max_attempts": 1},
        "recovery_limits": {
            "rss_bytes": 30,
            "temporary_bytes": 20,
            "combined_bytes": 30,
        },
    }
    receipt = {
        "identity": asdict(identity),
        "science_sha256": "f" * 64,
        "manifest_sha256": manifest,
        "measurement": {
            "status": "completed",
            "manifest_sha256": manifest,
            "verifier_revision": identity.source_revision,
            "science_sha256": "f" * 64,
            "proof_events_by_phase": dict.fromkeys(PHASES, 12),
            "cpu_microseconds": 5_000_000,
            "wall_seconds": 6,
            "observed_rss_bytes": 30,
            "sampled_parent_and_worker_rss_bytes": 28,
            "worker_pid": 42,
            "input_bytes": 13,
            "capture_bytes": 7,
        },
    }
    _check_readback(receipt, package, digests, config)
    fewer = copy.deepcopy(receipt)
    fewer["measurement"]["proof_events_by_phase"]["generation"] = 11
    for invalid in ({}, fewer, receipt | {"manifest_sha256": "0" * 64}):
        with pytest.raises(ValueError, match="reader receipt differs"):
            _check_readback(invalid, package, digests, config)
    for field, value in (
        ("cpu_microseconds", -1),
        ("cpu_microseconds", 5_000_001),
        ("wall_seconds", float("inf")),
        ("wall_seconds", 7),
        ("observed_rss_bytes", 31),
        ("sampled_parent_and_worker_rss_bytes", 31),
        ("worker_pid", 0),
        ("capture_bytes", 8),
    ):
        invalid = copy.deepcopy(receipt)
        invalid["measurement"][field] = value
        with pytest.raises(ValueError, match="reader receipt differs"):
            _check_readback(invalid, package, digests, config)
    del receipt["measurement"]["wall_seconds"]
    with pytest.raises(ValueError, match="reader receipt differs"):
        _check_readback(receipt, package, digests, config)


def test_measured_censorship_keeps_actual_spending_above_limit():
    limits = {"cpu_seconds": 5, "wall_seconds": 6}
    measured = {
        "status": "censored",
        "manifest_sha256": "b" * 64,
        "verifier_revision": "a" * 40,
        "cpu_microseconds": 5_000_001,
        "wall_seconds": 7,
        "observed_rss_bytes": 30,
    }
    assert readback_measurement_valid(measured, limits)
    assert not readback_measurement_valid(measured | {"status": "completed"}, limits)
    assert not readback_measurement_valid(measured | {"cpu_microseconds": -1}, limits)
