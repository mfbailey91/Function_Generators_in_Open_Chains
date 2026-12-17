"""Exercise measured calibration rows through real isolated publication and recovery."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest
from p05a1_operands_fixture import synthetic_execution
from test_p05a_calibration import inventory as inventory
from test_p05a_recovery import _RUN, _meter, _snapshot, _verified_recovery_fixture
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.audits.p05a_calibration import (
    CalibrationPhaseProof,
    verify_phase_proofs,
)
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    CalibrationBatch,
    bind_batch_attempts,
    execution_for_row,
)
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    bound_raw_attempt,
    canonical_bytes,
    reconcile_calibration,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    P05A_OBSERVATION_SCHEMA,
    digest_operands,
)


def test_verified_interrupted_batch_reconciles_after_independent_replay(
    inventory, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    protocol, binding, attempts = inventory
    requested = next(
        a for a in attempts if a.key.timed and a.setting.timed_ticks == 256
    )
    key, setting = requested.key, requested.setting
    batch = CalibrationBatch(
        key.case_id, setting.grid_n, setting.edge_samples, 256, False, True
    )
    measured = synthetic_execution(protocol, requested)
    observation = {
        "schema_version": P05A_OBSERVATION_SCHEMA,
        "case_id": key.case_id,
        "bank_id": key.bank_id,
        "task_id": key.task_id,
        "status": "completed",
        "task": measured["task"],
        "measured_graph": measured["graph"],
        "resolution": {
            "grid_n": setting.grid_n,
            "edge_n_samples": setting.edge_samples,
            "timed_ticks": 256,
        },
        "route_results": [],
        "timed_results": [measured["witness"]],
    }
    (scored,) = bind_batch_attempts(
        batch,
        [observation],
        {key: requested.input_sha256},
        protocol=protocol,
    )
    assert scored == requested
    execution = execution_for_row(observation, measured["witness"], key)
    bound = digest_operands(binding)
    science = {
        phase: canonical_bytes(
            [
                bound_raw_attempt(
                    scored,
                    execution=execution,
                    binding_sha256=bound,
                    phase=phase,
                )
            ]
        )
        for phase in ("generation", "independent_replay")
    }
    # Use a tiny unrelated Git repository. Its fixture selects a synthetic
    # admission boundary, while real publication and shared resume guards run.
    repo, root, identity = _verified_recovery_fixture(request, monkeypatch)
    assert root.is_relative_to(repo) and not root.exists()
    original_id = "generation/first"
    original_digest = hashlib.sha256(science["generation"]).hexdigest()

    def meter(attempt: recovery.AttemptRequest) -> recovery.MeterReceipt:
        charge = _meter(attempt)
        if attempt.attempt_id == "attempt_0001":
            return charge
        return replace(
            charge,
            status="completed",
            revalidated_shards=(
                ((original_id, original_digest),) if attempt.kind == "retry" else ()
            ),
        )

    with recovery.open_p05a_writer(repo, _RUN, read_meter=meter) as writer:
        writer.begin_attempt(2_000)
        writer.publish(original_id, science["generation"])

    original = _snapshot(root)["cells/a.json"]
    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=meter, expected_identity=identity
    ) as writer:
        writer.begin_attempt(2_000, kind="retry")
        writer.revalidate_retained(original_id, science["generation"])
        writer.publish("generation/second", b"[]")
        writer.settle_attempt()
        writer.begin_attempt(2_000, phase="independent_replay")
        writer.publish("independent_replay/first", science["independent_replay"])
        writer.settle_attempt()
        writer.seal("completed", "sealed isolated correction")
    sealed = recovery.verify_sealed_p05a(
        repo,
        _RUN,
        expected_identity=identity,
        read_meter=meter,
    )
    assert _snapshot(root)["cells/a.json"] == original
    published = {shard.shard_id: shard.sha256 for shard in sealed.shards}
    requests = {item.attempt_id: item for item in sealed.attempt_requests}
    proofs = {}
    for receipt in sealed.metered_attempts:
        item = requests[receipt.attempt_id]
        proofs[item.attempt_id] = CalibrationPhaseProof(
            item.attempt_id,
            item.phase,
            item.kind,
            receipt.journal_sha256,
            binding["execution_sha256"],
            binding["workload_sha256"],
            tuple(
                sorted(
                    (shard, published[shard])
                    for shard, owner in sealed.published_by
                    if owner == item.attempt_id
                )
            ),
        )
    verify_phase_proofs(
        sealed,
        read_phase_proof=proofs.get,
        execution_sha256=binding["execution_sha256"],
        workload_sha256=binding["workload_sha256"],
        allowance={
            "generation_cpu_seconds": 10,
            "replay_cpu_seconds": 10,
            "retry_cpu_seconds": 1,
        },
    )
    report = reconcile_calibration(
        protocol,
        binding,
        json.loads(sealed.read_shard(original_id)),
        json.loads(sealed.read_shard("independent_replay/first")),
    )
    assert report["inventory"]["valid_unique_attempts"] == 1
    assert report["status"] == "incomplete_execution"
    assert report["selected_setting"] is None
    assert not (
        Path(__file__).resolve().parents[2] / "results/planar_paths/planar_2r_p05a_v1"
    ).exists()
