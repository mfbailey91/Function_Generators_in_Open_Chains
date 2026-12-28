#!/usr/bin/env python3
"""Inspect diagnostic admission and evidence without a numerical debit."""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_launch_readiness import launch_readiness
from inequality_mechanisms.audits.p05a_monitored_admission import (
    MONITORED_IDS,
    TIMING_ID,
    is_monitored,
)
from inequality_mechanisms.audits.p05a_qualification import PHASES
from inequality_mechanisms.audits.planar_p05a import (
    P05A_SOFTWARE_QUALIFICATION_ID,
    _work_contract,
    inspect_p05a_run,
    load_p05a_diagnostic_admission,
)
from inequality_mechanisms.audits.v4_production_guard import ProductionResumeError
from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    _check_roster,
    _decode_science,
    _reduced_protocol,
)
from inequality_mechanisms.experiments.planar_paths.p05a_execution import (
    _readback_key,
    _sealed_phase_records,
    recover_diagnostic_receipt,
    saved_diagnostic_identity,
)
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    DurableSupervisor,
    effective_rss_stop,
    readback_measurement_valid,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import digest_operands
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import (
    SealedPackage,
    verify_sealed_p05a,
)
from inequality_mechanisms.experiments.planar_paths.p05a_worker import (
    HEADER,
    MAX_CONTROL_BYTES,
    MAX_FRAME_BYTES,
)

TIMING_RUN = TIMING_ID


def _check_proof_keys(
    observation: Mapping[str, Any], events: list[Mapping[str, Any]]
) -> None:
    expected = {
        (
            row["arm_id"],
            row["domain"],
            "timed_loss" if row["policy"] == "with_waits" else "timed_loss_no_wait",
        )
        for row in observation["timed_results"]
    }
    proofs = [event for event in events if event.get("event") == "p05a_timing_proof"]
    actual = {
        (event["key"]["arm_id"], event["key"]["domain_id"], event["key"]["objective"])
        for event in proofs
        if event.get("complete") is True and event.get("reused") is False
    }
    if len(proofs) != 12 or actual != expected:
        raise ValueError(
            "P05A timing proof coverage differs from the twelve timed keys"
        )


def _check_readback(
    receipt: Mapping[str, Any],
    package: SealedPackage,
    digests: Mapping[str, str],
    config: Mapping[str, Any],
) -> None:
    measurement = receipt.get("measurement")
    recovery = config["recovery_limits"]
    staging = min(
        recovery["temporary_bytes"], recovery["combined_bytes"] - package.retained_bytes
    )
    if (
        not isinstance(measurement, Mapping)
        or not readback_measurement_valid(
            measurement, config["sealed_verification"], run_id=config.get("run_id")
        )
        or set(digests) != set(PHASES)
        or set(digests.values()) != {receipt.get("science_sha256")}
        or receipt.get("identity") != asdict(package.identity)
        or receipt.get("manifest_sha256") != package.manifest_sha256
        or measurement.get("manifest_sha256") != package.manifest_sha256
        or measurement.get("science_sha256") != receipt.get("science_sha256")
        or measurement.get("status") != "completed"
        or measurement.get("verifier_revision") != package.identity.source_revision
        or measurement.get("proof_events_by_phase") != dict.fromkeys(PHASES, 12)
        or max(
            measurement["observed_rss_bytes"],
            measurement["sampled_parent_and_worker_rss_bytes"],
        )
        > effective_rss_stop(recovery["rss_bytes"], run_id=config.get("run_id"))
        or measurement["input_bytes"]
        > MAX_CONTROL_BYTES + HEADER.size + MAX_FRAME_BYTES
        or measurement["capture_bytes"] > MAX_FRAME_BYTES
        or measurement["input_bytes"] + measurement["capture_bytes"] > staging
    ):
        raise ValueError("P05A reader receipt differs from the sealed timing evidence")


def _check_monitored_charges(
    package: SealedPackage,
    monitor: Mapping[str, Any],
    rss_limit: int,
    reader: Mapping[str, Any],
) -> None:
    from inequality_mechanisms.experiments.planar_paths.p05a_bounded_timing import (
        valid_charge,
    )

    samples = monitor["phases"]
    science = monitor["science_sha256"]
    if (
        len(samples) != len(PHASES) + 1
        or len(package.attempt_requests) != len(PHASES)
        or len(package.metered_attempts) != len(PHASES)
        or reader.get("manifest_sha256") != package.manifest_sha256
        or not valid_charge(samples[-1], "verify", reader, package.identity, science)
        or any(
            receipt.rss_bytes > rss_limit
            or not valid_charge(
                sample,
                phase,
                {
                    "identity": asdict(package.identity),
                    "attempt": asdict(request),
                    "meter": asdict(receipt),
                    "science_sha256": science,
                },
                package.identity,
                science,
            )
            for phase, request, receipt, sample in zip(
                PHASES,
                package.attempt_requests,
                package.metered_attempts,
                samples[:-1],
                strict=True,
            )
        )
    ):
        raise ValueError("P05A monitored timing phase charges differ")


def _summarize_by_arm_domain(observation: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Retain all five verified objective statuses for each arm and domain."""
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in observation["route_results"]:
        key = row["arm_id"], row["domain"]
        objective = row["objective"]
        outcome = {"status": row["status"], "value": row["value"]}
        for field in ("reason", "capacity_status", "demand", "optimistic_loss"):
            if field in row:
                outcome[field] = row[field]
        grouped.setdefault(key, {})[objective] = outcome
    for row in observation["timed_results"]:
        key = row["arm_id"], row["domain"]
        grouped[key][f"timed_loss_{row['policy']}"] = {
            "status": row["status"],
            "value": row["loss"],
            "optimistic_loss": row["optimistic_loss"],
            "reachability": row.get("reachability"),
        }
    return [
        {"arm_id": arm, "domain": domain, **values}
        for (arm, domain), values in sorted(grouped.items())
    ]


def _has_monitor(authority: DurableSupervisor) -> bool:
    with authority._transaction() as state:
        return "bounded_timing_v1" in state


def inspect_timing_evidence(
    repo: Path, authority: DurableSupervisor | None = None, *, run_id: str = TIMING_RUN
) -> dict[str, Any]:
    """Count unique rows only after custody and the settled reader both agree."""
    if run_id not in MONITORED_IDS and run_id != P05A_SOFTWARE_QUALIFICATION_ID:
        raise ValueError("The timing evidence check has no adapter for this run")
    repo = repo.resolve(strict=True)
    run = inspect_p05a_run(repo, run_id)
    root = repo / run.registered_root
    occupied = os.path.lexists(root)
    report: dict[str, Any] = {
        "run_id": run_id,
        "registry_status": run.status,
        "root_present": occupied,
        "expected_unique_rows": 30,
        "verified_unique_rows": 0,
    }
    if run.status == "admitted":
        _, config = load_p05a_diagnostic_admission(repo, run_id, read_only=True)
        if is_monitored(config):
            report.update(
                resource_mode=config["resource_mode"],
                memory_assurance="observed_only",
                static_v3_qualified=False,
                memory_limitations="Sampled process-tree RSS can miss transient peaks.",
            )
    if not occupied:
        return report | {
            "state": run.status,
            "readiness": launch_readiness(repo, run_id),
        }
    if (
        run.status != "admitted"
        or authority is None
        or not os.path.lexists(root / "manifest.json")
    ):
        return report | {
            "state": "incomplete",
            "detail": "No authenticated final seal has been established.",
        }
    identity = saved_diagnostic_identity(repo, run_id, authority)
    if identity is None:
        return report | {
            "state": "incomplete",
            "detail": "The authority has no matching original identity.",
        }
    try:
        package = verify_sealed_p05a(
            repo,
            run_id,
            expected_identity=identity,
            read_meter=authority.read_meter,
            supervisor=authority,
        )
    except ProductionResumeError as exc:
        return report | {"state": "incomplete", "detail": str(exc)}
    report.update(
        manifest_sha256=package.manifest_sha256, package_status=package.status
    )
    if package.status != "completed" or package.interrupted_final_link:
        return report | {
            "state": "incomplete",
            "detail": "Custody records censorship or unfinished sealing.",
        }
    readback = authority.readback_reservation(_readback_key(run_id, identity))
    if readback is None:
        return report | {
            "state": "sealed",
            "detail": "The numerical reader has no reservation.",
        }
    if readback["receipt"] is None or readback["receipt"].get("status") != "completed":
        return report | {
            "state": "incomplete",
            "detail": "The charged numerical readback did not establish completion.",
        }

    if (
        readback.get("limits") != config["sealed_verification"]
        or readback.get("manifest_sha256") != package.manifest_sha256
    ):
        raise ValueError(
            "P05A reader reservation differs from the registered seal or limits"
        )
    protocol = (
        _reduced_protocol(repo)
        if run_id == P05A_SOFTWARE_QUALIFICATION_ID
        else load_p05a_protocol(repo)
    )
    receipts = recover_diagnostic_receipt(repo, run_id, authority, "verify")
    digests: dict[str, str] = {}
    observations = {}
    for phase, (events, science) in _sealed_phase_records(
        package, authority, config
    ).items():
        work = _work_contract(config["timing_work"][phase])
        shards = {
            shard_id: package.read_shard(shard_id)
            for shard_id, _ in run.expected_shards
            if shard_id.startswith(f"{phase}/")
        }
        observation = _decode_science(protocol, work, shards)
        _check_roster(protocol, observation)
        _check_proof_keys(observation, events)
        if digest_operands(observation) != science:
            raise ValueError("P05A timing shard science differs from its phase receipt")
        observations[phase] = observation
        digests[phase] = science
    _check_readback(receipts, package, digests, config)
    if is_monitored(config) or (
        run_id == P05A_SOFTWARE_QUALIFICATION_ID and _has_monitor(authority)
    ):
        from inequality_mechanisms.experiments.planar_paths.p05a_bounded_timing import (
            verified_monitor_report,
        )

        monitor = verified_monitor_report(authority, identity)
        _check_monitored_charges(
            package,
            monitor,
            effective_rss_stop(config["recovery_limits"]["rss_bytes"], run_id=run_id),
            receipts,
        )
        report["monitor"] = monitor
    generation = observations["generation"]
    return report | {
        "state": "verified",
        "verified_unique_rows": 30,
        "identity": asdict(identity),
        "ledger_sha256": package.ledger_sha256,
        "scientific_digests": digests,
        "graph_sha256": generation["measured_graph"]["sha256"],
        "shards": {shard.shard_id: shard.sha256 for shard in package.shards},
        "published_by": dict(package.published_by),
        "metered_attempts": [asdict(attempt) for attempt in package.metered_attempts],
        "readback": receipts,
        "arm_domain_rows": _summarize_by_arm_domain(generation),
        "primary_rows": generation["route_results"],
        "timed_rows": generation["timed_results"],
    }


def main() -> None:
    from run_planar_p05a_diagnostic import _secret

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", choices=sorted(MONITORED_IDS), default=TIMING_RUN)
    parser.add_argument("--authority", type=Path)
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--require-verified", action="store_true")
    args = parser.parse_args()
    repo = Path.cwd().resolve()
    if (args.authority is None) != (args.key_file is None):
        parser.error("Provide both paths to authenticate existing evidence")
    authority = None
    if args.key_file is not None:
        if args.key_file.resolve().is_relative_to(repo):
            parser.error("The key file must be outside the checkout")
        authority = DurableSupervisor(args.authority, _secret(args.key_file))
    report = inspect_timing_evidence(repo, authority, run_id=args.run_id)
    print(json.dumps(report, indent=2, allow_nan=False))
    if args.require_verified and report["state"] != "verified":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
