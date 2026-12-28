import copy
from dataclasses import asdict, replace
from itertools import product
from pathlib import Path

import pytest
from scripts.check_planar_p05a_timing_evidence import (
    _check_monitored_charges,
    _check_proof_keys,
    _check_readback,
    _summarize_by_arm_domain,
)

from inequality_mechanisms.audits.p05a_monitored_admission import (
    MODE,
    SUCCESSOR_ID,
    TIMING_ID,
    V3_ID,
    V4_ID,
    V5_ID,
    V6_ID,
)
from inequality_mechanisms.audits.p05a_qualification import PHASES
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.planar_paths.p05a_bounded_timing import _digest
from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    _check_roster,
    _worker_monitor,
)
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    readback_measurement_valid,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import (
    AttemptRequest,
    MeterReceipt,
    SealedPackage,
)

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


def _package(tmp_path, run_id):
    return SealedPackage(
        root=tmp_path,
        identity=ProductionIdentity(
            source_revision="a" * 40,
            config_digest="b" * 64,
            bank_digest="c" * 64,
            task_digest="d" * 64,
            campaign_id=f"planar_2r_p05a_v1/{run_id}",
        ),
        status="completed",
        manifest_sha256="e" * 64,
        ledger_sha256="f" * 64,
        shards=(),
        missing_shard_ids=(),
        spent_cpu_microseconds=0,
        protected_locks=36,
        retained_bytes=0,
        interrupted_final_link=False,
        published_by=(),
        metered_attempts=(),
    )


@pytest.mark.parametrize(
    "run_id", [TIMING_ID, SUCCESSOR_ID, V3_ID, V4_ID, V5_ID, V6_ID]
)
def test_readback_receipt_rejects_truncation_fewer_proofs_and_wrong_seal(
    tmp_path, run_id
):
    package = _package(tmp_path, run_id)
    identity, manifest = package.identity, package.manifest_sha256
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
    foreign_run = TIMING_ID if run_id == SUCCESSOR_ID else SUCCESSOR_ID
    foreign = asdict(_package(tmp_path, foreign_run).identity)
    for invalid in (
        {},
        fewer,
        receipt | {"manifest_sha256": "0" * 64},
        receipt | {"identity": foreign},
    ):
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


@pytest.mark.parametrize("run_id", [SUCCESSOR_ID, V3_ID, V4_ID, V5_ID, V6_ID])
def test_successor_offline_monitor_requires_both_exact_phase_charges(tmp_path, run_id):
    requests = tuple(
        AttemptRequest(f"attempt_{index:04d}", phase[0] * 64, 200, phase)
        for index, phase in enumerate(PHASES, start=1)
    )
    receipts = tuple(
        MeterReceipt(
            request.attempt_id,
            request.binding_sha256,
            "completed",
            100,
            30,
            20,
            50,
            100,
            "f" * 64,
        )
        for request in requests
    )
    package = replace(
        _package(tmp_path, run_id),
        attempt_requests=requests,
        metered_attempts=receipts,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_execution import (
        _readback_key,
    )

    reader = {
        "identity": asdict(package.identity),
        "accounting_key": _readback_key(run_id, package.identity),
        "manifest_sha256": package.manifest_sha256,
        "science_sha256": "f" * 64,
        "measurement": dict(
            status="completed",
            cpu_microseconds=200,
            science_sha256="f" * 64,
            manifest_sha256=package.manifest_sha256,
            verifier_revision=package.identity.source_revision,
        ),
    }
    report = {
        "science_sha256": "f" * 64,
        "phases": [
            {
                "role": phase,
                "cpu_seconds": 0.0002,
                "wall_seconds": 0.0003,
                "charged_microseconds": receipt.cpu_microseconds,
                "charge_sha256": _digest(asdict(receipt)),
            }
            for phase, receipt in zip(PHASES, receipts, strict=True)
        ]
        + [
            dict(
                role="verify",
                cpu_seconds=0.0004,
                wall_seconds=0.0005,
                charged_microseconds=200,
                charge_sha256=_digest(reader["measurement"]),
            )
        ],
    }
    _check_monitored_charges(package, report, 100, reader)
    for role in range(3):
        bad = copy.deepcopy(report)
        bad["phases"][role]["charged_microseconds"] += 1
        with pytest.raises(ValueError, match="phase charges differ"):
            _check_monitored_charges(package, bad, 100, reader)
    for bad_reader in ({}, reader | {"accounting_key": "wrong"}):
        with pytest.raises(ValueError, match="phase charges differ"):
            _check_monitored_charges(package, report, 100, bad_reader)
    modified = copy.deepcopy(report)
    modified["phases"][0]["charged_microseconds"] += 1
    with pytest.raises(ValueError, match="phase charges differ"):
        _check_monitored_charges(package, modified, 100, reader)
    modified = copy.deepcopy(report)
    modified["phases"][0]["charge_sha256"] = report["phases"][1]["charge_sha256"]
    with pytest.raises(ValueError, match="phase charges differ"):
        _check_monitored_charges(package, modified, 100, reader)


@pytest.mark.parametrize(
    "old_id,new_id",
    [
        (TIMING_ID, SUCCESSOR_ID),
        (TIMING_ID, V3_ID),
        (SUCCESSOR_ID, V3_ID),
        (TIMING_ID, V4_ID),
        (SUCCESSOR_ID, V4_ID),
        (V3_ID, V4_ID),
        (TIMING_ID, V5_ID),
        (SUCCESSOR_ID, V5_ID),
        (V3_ID, V5_ID),
        (V4_ID, V5_ID),
        (V5_ID, V6_ID),
    ],
)
def test_successor_scope_refuses_a_predecessor_worker_ticket(tmp_path, old_id, new_id):
    with pytest.raises(RunAdmissionError, match="live supervisor ticket"):
        _worker_monitor(
            tmp_path,
            new_id,
            {"resource_mode": MODE},
            {"resource_mode": MODE, "run_id": old_id},
            False,
        )


def test_review_summary_preserves_all_five_outcomes_and_unresolved_status():
    protocol = load_p05a_protocol(REPO)
    primary = _rows(protocol, "objective", ("travel", "load", "loss"))
    timed = _rows(protocol, "policy", ("with_waits", "no_waits"))
    for row in primary:
        row.update(status="completed", value=1.0)
    for row in timed:
        row.update(status="unresolved", loss=None, optimistic_loss=0.5)
    obs = {"route_results": primary, "timed_results": timed}
    _check_roster(protocol, obs)
    summary = _summarize_by_arm_domain(obs)
    assert len(summary) == 6
    assert len({(row["arm_id"], row["domain"]) for row in summary}) == 6
    for item in summary:
        assert set(item) == {
            "arm_id",
            "domain",
            "travel",
            "load",
            "loss",
            "timed_loss_with_waits",
            "timed_loss_no_waits",
        }
        assert item["timed_loss_no_waits"] == {
            "status": "unresolved",
            "value": None,
            "optimistic_loss": 0.5,
            "reachability": None,
        }
