"""Full-inventory software fixtures. These rows never authorize execution."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from p05a1_operands_fixture import SyntheticGraphs, synthetic_record

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    _compare,
    frozen_input_digests,
)
from inequality_mechanisms.experiments.planar_paths.calibration_resources import (
    build_resource_workload,
)
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    bound_raw_attempt,
    calibration_workload_sha256,
    canonical_bytes,
)
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    reconcile_calibration as _reconcile_calibration,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def inventory() -> tuple[PlanarProtocol, dict[str, Any], tuple[Attempt, ...]]:
    protocol = load_p05a_protocol(REPO)
    workload = calibration_workload_sha256(protocol)
    upstream = protocol.config["upstream"]
    binding = {
        "study_id": protocol.config["study_id"],
        "protocol_sha256": protocol.digest,
        "run_config_sha256": "7" * 64,
        "execution_sha256": "8" * 64,
        "source_revision": "a" * 40,
        "archive_id": "planar_2r_p05a_v1/p05a_calibration_v1",
        "cache_regime": "test_only",
        "workload_sha256": workload,
        "geometry_sha256": upstream["geometry_digest"],
        "case_bank_sha256": upstream["file_sha256"][
            "results/v3_review/v3_6d_span_corpus/registry.json"
        ],
        "task_bank_sha256": upstream["file_sha256"][
            "configs/v4/integrated_task_bank_v1.json"
        ],
    }
    digests = frozen_input_digests(protocol, contract_sha256=workload)
    attempts = tuple(
        Attempt(
            key,
            work.key.setting,
            digests[key],
            "success",
            True,
            1.0,
            reason="certified_optimum" if key.timed else None,
        )
        for work in build_resource_workload(protocol.config, scope="calibration")
        for key in work.attempts
    )
    return protocol, binding, attempts


def _rows(protocol, rows, binding, phase):
    digest = hashlib.sha256(canonical_bytes(binding)).hexdigest()
    source = SyntheticGraphs(protocol)
    return [
        bound_raw_attempt(
            scored, execution=execution, binding_sha256=digest, phase=phase
        )
        for row in rows
        for scored, execution in (synthetic_record(protocol, row, source),)
    ]


def reconcile_calibration(protocol, binding, raw, replay):
    return _reconcile_calibration(
        protocol,
        binding,
        raw,
        replay,
        generation_graph=SyntheticGraphs(protocol),
        replay_graph=SyntheticGraphs(protocol),
    )


def test_complete_test_only_inventory_passes_both_families(inventory) -> None:
    protocol, binding, attempts = inventory
    report = reconcile_calibration(
        protocol,
        binding,
        _rows(protocol, attempts, binding, "generation"),
        _rows(protocol, attempts, binding, "independent_replay"),
    )
    assert report["status"] == "pass"
    assert report["inventory"]["valid_unique_attempts"] == 2880
    assert report["selected_setting"] == {
        "grid_n": 65,
        "edge_samples": 32,
        "timed_ticks": None,
    }
    assert sum(group["comparison_count"] for group in report["comparisons"]) == 2304


@pytest.mark.parametrize("variant", ["primary_only", "missing", "missing_fixed"])
def test_incomplete_or_uncertain_calibration_cannot_select_setting(
    inventory, variant
) -> None:
    protocol, binding, attempts = inventory
    if variant == "primary_only":
        attempts = tuple(a for a in attempts if not a.key.timed)
    elif variant == "missing_fixed":
        index = next(
            i for i, attempt in enumerate(attempts) if attempt.key.objective == "loss"
        )
        attempts = (*attempts[:index], *attempts[index + 1 :])
    else:
        attempts = attempts[1:]
    report = reconcile_calibration(
        protocol,
        binding,
        _rows(protocol, attempts, binding, "generation"),
        _rows(protocol, attempts, binding, "independent_replay"),
    )
    assert report["status"] != "pass"
    assert report["selected_setting"] is None


def test_duplicate_changed_inputs_and_unverified_replay_are_rejected(inventory) -> None:
    protocol, binding, attempts = inventory
    raw = _rows(protocol, attempts, binding, "generation")
    replay = _rows(protocol, attempts, binding, "independent_replay")
    with pytest.raises(ValueError, match="duplicate"):
        reconcile_calibration(protocol, binding, raw + raw[:1], replay)
    with pytest.raises(ValueError, match="omitted"):
        reconcile_calibration(protocol, binding, raw, replay[:-1])
    with pytest.raises(ValueError, match="provenance"):
        reconcile_calibration(
            protocol, binding | {"protocol_sha256": "5" * 64}, raw, replay
        )
    with pytest.raises(ValueError, match="identity"):
        reconcile_calibration(
            protocol, binding | {"source_revision": "5" * 40}, raw, replay
        )
    with pytest.raises(ValueError, match="operands"):
        reconcile_calibration(
            protocol,
            binding,
            _rows(
                protocol,
                (replace(attempts[0], input_sha256="2" * 64), *attempts[1:]),
                binding,
                "generation",
            ),
            replay,
        )
    with pytest.raises(ValueError, match="identity"):
        reconcile_calibration(protocol, binding, raw, raw)


def test_exact_relative_and_absolute_gate_boundaries(inventory) -> None:
    a = inventory[2][0]
    coarse = replace(a, value=50.0)
    assert _compare(coarse, replace(a, value=51.0), 0.02, 1e-8)[0] == "nonzero_pass"
    assert (
        _compare(coarse, replace(a, value=math.nextafter(51.0, math.inf)), 0.02, 1e-8)[
            0
        ]
        == "nonzero_tail"
    )
    zero = replace(a, value=0.0)
    assert _compare(zero, replace(a, value=1e-8), 0.02, 1e-8)[0] == "zero_pass"
    assert (
        _compare(zero, replace(a, value=math.nextafter(1e-8, math.inf)), 0.02, 1e-8)[0]
        == "zero_fail"
    )


def test_batch_flags_apply_before_task_preparation(monkeypatch, inventory) -> None:
    from collections import Counter

    from inequality_mechanisms.experiments.planar_paths import (
        calibration_probe as engine,
    )
    from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
        calibration_batches,
    )

    protocol, _, _ = inventory
    counters = Counter()

    def cold(*_args, **_kwargs):
        counters["cold"] += 1
        return SimpleNamespace(arms={"identity": object()}), object()

    def direction(*_args, **_kwargs):
        counters["direction"] += 1
        return {}

    def attach(_lattice, _arms, bounds, _direction, _task, **_kwargs):
        counters["attach"] += 1
        counters["without_force"] += bounds is None
        return {}

    def evaluate(*_args, ticks, primary, **_kwargs):
        counters["primary"] += int(primary)
        counters["timed"] += ticks is not None
        return [], [], []

    monkeypatch.setattr(engine, "_measured_graph", lambda *args, **context: {})
    monkeypatch.setattr(engine, "_cold_lattice", cold)
    monkeypatch.setattr(engine, "_direction_bounds", direction)
    monkeypatch.setattr(engine, "_attached_arrays", attach)
    monkeypatch.setattr(engine, "_evaluate_arrays", evaluate)
    batches = calibration_batches(protocol.config, scope="calibration")
    assert len(batches) == 21
    observed = []
    for batch in batches:
        observed.extend(
            engine.iter_calibration_case(
                REPO,
                protocol,
                batch.case_id,
                grid_n=batch.grid_n,
                edge_n=batch.edge_samples,
                ticks=batch.ticks,
                emit=lambda _: None,
                include_primary=batch.primary,
                include_timed=batch.timed,
            )
        )
    assert len(observed) == 144
    assert counters["cold"] == 21
    assert counters["attach"] == 144
    assert counters["primary"] == 120
    assert counters["timed"] == 60
    assert counters["without_force"] == 24
    assert counters["direction"] > 0
    assert all(o["primary_applicable"] or o["timing_applicable"] for o in observed)


@pytest.mark.parametrize("sampled", [True, False, None])
def test_successful_load_reads_the_exact_nested_endpoint_observation(
    inventory, sampled
) -> None:
    from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
        CalibrationBatch,
        bind_batch_attempts,
    )

    protocol, _, attempts = inventory
    measured = next(a for a in attempts if a.key.objective == "load")
    key, setting = measured.key, measured.setting
    batch = CalibrationBatch(
        key.case_id, setting.grid_n, setting.edge_samples, 256, True, False
    )
    observed = {
        "case_id": key.case_id,
        "bank_id": key.bank_id,
        "task_id": key.task_id,
        "resolution": {
            "grid_n": batch.grid_n,
            "edge_n_samples": batch.edge_samples,
            "timed_ticks": 256,
        },
        "status": "completed",
        "route_results": [
            {
                "arm_id": key.arm_id,
                "domain": key.domain_id,
                "objective": "load",
                "status": "success",
                "value": 1.0,
                "endpoint_limit": {"sampled_endpoint_limited": sampled}
                if sampled is not None
                else None,
            }
        ],
        "timed_results": [],
    }
    (result,) = bind_batch_attempts(batch, [observed], {key: measured.input_sha256})
    assert result.endpoint_limited is sampled
    (failed,) = bind_batch_attempts(
        batch,
        [
            observed
            | {
                "route_results": [
                    observed["route_results"][0]
                    | {"status": "unreachable", "value": None},
                ]
            }
        ],
        {key: measured.input_sha256},
    )
    assert failed.endpoint_limited is None
    assert protocol.config["study_id"] == "planar_2r_p05a_v1"


def test_candidate_readback_rejects_a_reserved_production_calibration() -> None:
    from inequality_mechanisms.audits.p05a_calibration import verify_p05a_calibration
    from inequality_mechanisms.audits.planar_paths import RunAdmissionError

    def unreachable(_request):
        pytest.fail("a reserved candidate must never read a production meter")

    with pytest.raises(RunAdmissionError, match="reserved"):
        verify_p05a_calibration(REPO, read_meter=unreachable)


def test_replayed_batches_have_distinct_completed_metered_attempts() -> None:
    from pathlib import Path

    from inequality_mechanisms.audits.p05a_calibration import require_independent_phases
    from inequality_mechanisms.audits.v4_production_guard import (
        ProductionIdentity,
        VerifiedShard,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_recovery import (
        AttemptRequest,
        MeterReceipt,
        SealedPackage,
    )

    def receipt(number):
        return MeterReceipt(number, "b" * 64, "completed", 1, 1, 1, 1, 1, "c" * 64)

    package = SealedPackage(
        Path("/private/tmp"),
        ProductionIdentity("0" * 40, "1" * 64, "2" * 64, "3" * 64, "test"),
        "completed",
        "4" * 64,
        "5" * 64,
        (
            VerifiedShard("generation/one", "a", Path("/private/tmp/a"), "a" * 64),
            VerifiedShard(
                "independent_replay/one", "b", Path("/private/tmp/b"), "b" * 64
            ),
        ),
        (),
        2,
        36,
        1,
        False,
        (
            ("generation/one", "attempt_0001"),
            ("independent_replay/one", "attempt_0002"),
        ),
        (receipt("attempt_0001"), receipt("attempt_0002")),
        attempt_requests=(
            AttemptRequest("attempt_0001", "b" * 64, 2, "generation"),
            AttemptRequest("attempt_0002", "b" * 64, 2, "independent_replay"),
        ),
    )
    require_independent_phases(package)
    with pytest.raises(ValueError, match="does not belong"):
        require_independent_phases(
            replace(
                package,
                published_by=(
                    ("generation/one", "attempt_0001"),
                    ("independent_replay/one", "attempt_0001"),
                ),
            )
        )
    with pytest.raises(ValueError, match="journal reservations"):
        require_independent_phases(
            replace(package, metered_attempts=package.metered_attempts[:1])
        )


def test_phase_proofs_bind_replay_shard_bytes_and_separate_cpu_partitions() -> None:
    from inequality_mechanisms.audits.p05a_calibration import (
        CalibrationPhaseProof,
        verify_phase_proofs,
    )
    from inequality_mechanisms.audits.v4_production_guard import (
        ProductionIdentity,
        VerifiedShard,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_recovery import (
        AttemptRequest,
        MeterReceipt,
        SealedPackage,
    )

    path = Path("/private/tmp")
    shards = (
        VerifiedShard("generation/one", "a", path / "a", "a" * 64),
        VerifiedShard("independent_replay/one", "b", path / "b", "b" * 64),
    )
    phase_names = ("generation", "independent_replay")
    owners = (
        ("generation/one", "attempt_0001"),
        ("independent_replay/one", "attempt_0002"),
    )
    meters = tuple(
        MeterReceipt(owner, "4" * 64, "completed", 500_000, 1, 1, 1, 1, str(num) * 64)
        for num, (_, owner) in enumerate(owners, start=1)
    )
    package = SealedPackage(
        path,
        ProductionIdentity("0" * 40, "1" * 64, "2" * 64, "3" * 64, "test"),
        "completed",
        "4" * 64,
        "5" * 64,
        shards,
        (),
        1_000_000,
        36,
        1,
        False,
        owners,
        meters,
        attempt_requests=(
            AttemptRequest("attempt_0001", "4" * 64, 600_000, "generation"),
            AttemptRequest("attempt_0002", "4" * 64, 600_000, "independent_replay"),
        ),
    )
    proofs = {
        owner: CalibrationPhaseProof(
            owner,
            phase,
            "initial",
            meter.journal_sha256,
            "c" * 64,
            "d" * 64,
            ((shard.shard_id, shard.sha256),),
        )
        for (_, owner), phase, meter, shard in zip(
            owners, phase_names, meters, shards, strict=True
        )
    }
    allowances = {
        "generation_cpu_seconds": 1,
        "replay_cpu_seconds": 1,
        "retry_cpu_seconds": 1,
    }
    kwargs = {
        "read_phase_proof": proofs.get,
        "execution_sha256": "c" * 64,
        "workload_sha256": "d" * 64,
    }
    verify_phase_proofs(package, allowance=allowances, **kwargs)
    with pytest.raises(ValueError, match="replay CPU exceeds"):
        verify_phase_proofs(
            package, allowance=allowances | {"replay_cpu_seconds": 0}, **kwargs
        )
    proofs["attempt_0002"] = replace(
        proofs["attempt_0002"], shard_sha256s=(("independent_replay/one", "e" * 64),)
    )
    with pytest.raises(ValueError, match="published bytes"):
        verify_phase_proofs(package, allowance=allowances, **kwargs)
    proofs.pop("attempt_0002")
    with pytest.raises(ValueError, match="lacks independent phase"):
        verify_phase_proofs(package, allowance=allowances, **kwargs)


def test_identical_malformed_phase_records_cannot_score_an_incumbent(inventory):
    protocol, binding, attempts = inventory
    index = next(i for i, a in enumerate(attempts) if a.key.timed)
    raw = _rows(protocol, attempts, binding, "generation")
    replay = _rows(protocol, attempts, binding, "independent_replay")
    for phase in (raw, replay):
        phase[index]["attempt"]["reason"] = "certified_incumbent"
    with pytest.raises(
        ValueError, match="contradicts measured solver status or reason"
    ):
        reconcile_calibration(protocol, binding, raw, replay)


def test_identical_phase_rows_reject_legacy_clock_even_with_rehashed_witness(inventory):
    protocol, binding, attempts = inventory
    index = next(i for i, a in enumerate(attempts) if a.key.timed)
    raw = _rows(protocol, attempts, binding, "generation")
    replay = _rows(protocol, attempts, binding, "independent_replay")
    for phase in (raw, replay):
        operand = phase[index]["execution"]
        operand["witness"]["ticks"] = 32
        operand["witness_sha256"] = hashlib.sha256(
            canonical_bytes(operand["witness"])
        ).hexdigest()
    with pytest.raises(ValueError, match="measured horizon"):
        reconcile_calibration(protocol, binding, raw, replay)
    for phase in (raw, replay):
        phase[index]["schema_version"] = "planar.paths.p05a.raw_attempt.v1"
    with pytest.raises(ValueError, match="legacy schema"):
        reconcile_calibration(protocol, binding, raw, replay)


def test_real_p04_incumbents_are_retained_but_never_scored(inventory):
    """Send actual P04 outputs through the same converter, without a new search."""
    from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
        CalibrationBatch,
        bind_batch_attempts,
    )
    from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
        _loss_observations,
    )

    tree = REPO / "results/planar_paths/planar_2r_v1/p04_loss_fixtures_v1/cells"
    archives = sorted(tree.glob("*/*/*/loss.json"))
    assert len(archives) == 12
    # Digests identify the keys for the binding test only. No calibration is executed.
    inputs = {a.key: a.input_sha256 for a in inventory[2]}
    counts = Counter()
    for path in archives:
        raw = json.loads(path.read_bytes())
        primary = [r for r in raw["rows"] if r["scenario"] == "nominal"]
        fixed, timed = _loss_observations(primary, tuple(raw["arm_ids"]))
        batch = CalibrationBatch(
            raw["case_id"], raw["grid_n"], raw["edge_n"], raw["timed_ticks"], True, True
        )
        observation = {
            "case_id": raw["case_id"],
            "bank_id": raw["bank_id"],
            "task_id": raw["task_id"],
            "status": "completed",
            "resolution": {
                "grid_n": batch.grid_n,
                "edge_n_samples": batch.edge_samples,
                "timed_ticks": batch.ticks,
            },
            "route_results": fixed,
            "timed_results": timed,
        }
        for row in bind_batch_attempts(batch, [observation], inputs):
            if row.status == "certified_incumbent":
                assert row.feasible and row.value is None
                assert _compare(row, row, 0.02, 1e-8)[0] == "unavailable_objective"
                counts[row.key.objective] += 1
            else:
                assert row.value is not None
                counts["finite"] += 1
    assert counts == {
        "finite": 207,
        "loss": 3,
        "timed_loss": 3,
        "timed_loss_no_wait": 3,
    }


@pytest.mark.parametrize(
    "mutation", ["contradictory_load", "repeated_load_score", "zero_moving_clock"]
)
@pytest.mark.parametrize("changed_phase", ["generation", "independent_replay", "both"])
def test_matching_corrupt_inventories_cannot_select_grid(
    inventory, mutation, changed_phase
):
    protocol, binding, attempts = inventory
    raw = _rows(protocol, attempts, binding, "generation")
    replay = _rows(protocol, attempts, binding, "independent_replay")
    for phase, rows in (("generation", raw), ("independent_replay", replay)):
        if changed_phase not in {phase, "both"}:
            continue
        changed = 0
        for record in rows:
            operand = record["execution"]
            row = operand["witness"]
            if mutation == "zero_moving_clock" and "policy" in row:
                row.update(ticks=0, stationary_point=None)
            elif mutation == "contradictory_load" and row.get("objective") == "load":
                row.update(demand=2.0, capacity=0.5, value=1.0)
            elif mutation == "repeated_load_score" and row.get("objective") == "load":
                row.update(value=1.5, capacity=1.5)
                record["attempt"]["value"] = 1.5
            else:
                continue
            operand["witness_sha256"] = hashlib.sha256(canonical_bytes(row)).hexdigest()
            changed += 1
        assert changed == 720
    reason = "measured horizon" if mutation == "zero_moving_clock" else "sampled"
    with pytest.raises(ValueError, match=reason):
        reconcile_calibration(protocol, binding, raw, replay)
