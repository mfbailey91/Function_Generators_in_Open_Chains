"""Exercise measured calibration rows through real isolated publication and recovery."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest
from p05a2_supervisor_fixture import FixtureSupervisor
from test_p05a2_graph import REPO
from test_p05a2_graph import graphs as graphs
from test_p05a_calibration import inventory as inventory
from test_p05a_recovery import (
    _RUN,
    _git,
    _meter,
    _snapshot,
    _verified_recovery_fixture,
)
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.audits.p05a_calibration import (
    CalibrationPhaseProof,
    verify_phase_proofs,
)
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    execution_for_row,
)
from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    run_calibration_probe,
)
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    _read_attempt,
    bound_raw_attempt,
    canonical_bytes,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_operands import digest_operands


def test_verified_interrupted_batch_reconciles_after_independent_replay(
    inventory,
    graphs,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _, binding, _ = inventory
    protocol = graphs.protocol
    observation = graphs.reference
    rows = graphs.bind(observation)
    policy = {"timed_loss": "with_waits", "timed_loss_no_wait": "no_waits"}
    bound = digest_operands(binding)

    def encode(observed, bound_rows, phase):
        witnesses = {
            (row["arm_id"], row["domain"], row.get("objective", row.get("policy"))): row
            for row in (*observed["route_results"], *observed["timed_results"])
        }
        return canonical_bytes(
            [
                bound_raw_attempt(
                    scored,
                    execution=execution_for_row(
                        observed,
                        witnesses[
                            (
                                scored.key.arm_id,
                                scored.key.domain_id,
                                policy.get(scored.key.objective, scored.key.objective),
                            )
                        ],
                        scored.key,
                    ),
                    binding_sha256=bound,
                    phase=phase,
                )
                for scored in bound_rows
            ]
        )

    def run_phase(phase):
        observed = run_calibration_probe(
            REPO,
            protocol,
            observation["case_id"],
            observation["bank_id"],
            observation["task_id"],
            grid_n=5,
            edge_n=4,
            ticks=16,
            emit=lambda _: None,
        )
        return encode(observed, graphs.bind(observed), phase)

    science = {"generation": encode(observation, rows, "generation")}
    # Use a tiny unrelated Git repository. Its fixture selects a synthetic
    # admission boundary, while real publication and shared resume guards run.
    repo, root, identity = _verified_recovery_fixture(request, monkeypatch)
    assert root.is_relative_to(repo) and not root.exists()
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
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

    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=meter, supervisor=supervisor
    ) as writer:
        writer.begin_attempt(2_000)
        writer.publish(original_id, science["generation"])

    original = _snapshot(root)["cells/a.json"]
    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=meter, supervisor=supervisor, expected_identity=identity
    ) as writer:
        writer.begin_attempt(2_000, kind="retry")
        writer.revalidate_retained(original_id, run_phase("generation"))
        writer.publish("generation/second", b"[]")
        writer.settle_attempt()
        writer.begin_attempt(2_000, phase="independent_replay")
        science["independent_replay"] = run_phase("independent_replay")
        writer.publish("independent_replay/first", science["independent_replay"])
        writer.settle_attempt()
        writer.seal("completed", "sealed isolated correction")
    sealed = recovery.verify_sealed_p05a(
        repo,
        _RUN,
        expected_identity=identity,
        read_meter=meter,
        supervisor=supervisor,
    )
    _git(repo, "add", str(root.relative_to(repo)))
    _git(repo, "commit", "-qm", "seal verified native test-only rows")
    clone = tmp_path / "fresh-checkout"
    _git(repo, "clone", "--no-local", str(repo), str(clone))
    archived = recovery.verify_sealed_p05a(
        clone,
        _RUN,
        expected_identity=identity,
        read_meter=meter,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
    )
    assert archived.published_by == sealed.published_by
    assert archived.metered_attempts == sealed.metered_attempts
    assert archived.retained_verifications == sealed.retained_verifications
    assert archived.manifest_sha256 == sealed.manifest_sha256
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
    for phase, shard_id in (
        ("generation", original_id),
        ("independent_replay", "independent_replay/first"),
    ):
        archived_bytes = archived.read_shard(shard_id)
        assert archived_bytes == science[phase]
        resolver = ExpectedGraphCache(REPO, protocol)
        attempts = [
            _read_attempt(
                row,
                protocol=protocol,
                bound_sha256=bound,
                phase=phase,
                resolve_graph=resolver,
            )
            for row in json.loads(archived_bytes)
        ]
        assert set(attempts) == set(rows)
        assert len(attempts) == 30 < 2880
        assert all(item.setting.grid_n == 5 for item in attempts)
    assert not (
        Path(__file__).resolve().parents[2] / "results/planar_paths/planar_2r_p05a_v1"
    ).exists()
