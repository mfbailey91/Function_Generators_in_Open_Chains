from __future__ import annotations

import hashlib
import json
import tracemalloc
import zipfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.experiments.v4 import population_phase_artifact
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    PopulationLevel,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    CELL_OUTCOME_SCHEMA,
    PopulationCellEmission,
    PopulationPhaseError,
    PopulationPhaseIdentity,
    PopulationPhaseLimits,
    iter_population_phase_outcomes,
    iter_remaining_population_cell_ids,
    run_population_phase,
    verify_population_phase_inventory,
)


def _identity(**overrides: str) -> PopulationPhaseIdentity:
    values = {
        "source_revision": "1" * 40,
        "config_digest": "2" * 64,
        "task_bank_digest": "3" * 64,
        "population_bank_digest": "4" * 64,
        "environment_digest": "5" * 64,
        "campaign_id": "v4_7_test_campaign",
        "phase_id": "pilot_primary",
        "cohort": "pilot",
        "resolution_id": "production",
    }
    values.update(overrides)
    return PopulationPhaseIdentity(**values)


def _cells() -> tuple[PopulationCell, ...]:
    level = PopulationLevel(65, 32, 0.01, 0.01)
    return tuple(
        PopulationCell(
            campaign_id="v4_7_test_campaign",
            cohort="pilot",
            pair_id=pair_id,
            stratum=pair_index,
            task_id="neutral_000",
            arm_id="q_euclidean",
            column_id=column_id,
            policy_id=f"{column_id}_policy",
            seed=17,
            resolution_id="production",
            level=level,
        )
        for pair_index, pair_id in enumerate(("pair_000", "pair_001"))
        for column_id in ("planning", "flow")
    )


def _limits() -> PopulationPhaseLimits:
    return PopulationPhaseLimits(
        max_phase_bytes=64_000_000,
        max_pair_bytes=16_000_000,
        max_blob_bytes=1_000_000,
        max_cell_blob_bytes=2_000_000,
        max_cpu_seconds=3_600.0,
        max_rss_bytes=2**50,
        progress_interval_seconds=900.0,
    )


def _outcome(cell: PopulationCell) -> dict[str, Any]:
    return {
        "schema_version": CELL_OUTCOME_SCHEMA,
        "cell_id": cell.cell_id,
        "cell": cell.to_dict(),
        "status": "success" if cell.column_id == "planning" else "typed_no_path",
        "result": {"column": cell.column_id, "seed": cell.seed},
    }


def _emission(cell: PopulationCell) -> PopulationCellEmission:
    return PopulationCellEmission(
        _outcome(cell),
        {
            "flow_states-00000.float64": cell.cell_id[:16].encode(),
            "flow_states-00000.schema": b'{"dtype":"float64"}',
        },
    )


def _validate(
    cell: PopulationCell,
    outcome: Mapping[str, Any],
    blobs: Mapping[str, bytes],
) -> None:
    assert outcome == _outcome(cell)
    assert blobs == _emission(cell).blobs


def _manifest(root: Path) -> dict[str, Any]:
    value = json.loads((root / "phase_manifest.json").read_text())
    assert isinstance(value, dict)
    return value


def test_phase_completes_manifest_last_and_reader_replays_exact_order(
    tmp_path: Path,
) -> None:
    root = tmp_path / "phase"
    cells = _cells()
    result = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
    )
    assert result["status"] == "complete"
    manifest = _manifest(root)
    assert manifest["n_cells"] == 4
    assert manifest["n_verified"] == 4
    assert manifest["n_attempts"] == 4
    assert manifest["n_pairs"] == 2
    assert not list(root.rglob(".phase_pending"))
    assert set(manifest["resources_by_column"]) == {"planning", "flow"}
    verified_manifest = verify_population_phase_inventory(
        root,
        identity=_identity(),
        cells=cells,
        limits=_limits(),
    )
    assert verified_manifest["scientific_digest"] == manifest["scientific_digest"]
    assert verified_manifest["resource_totals"]["peak_rss_bytes"] > 0
    replayed = list(
        iter_population_phase_outcomes(
            root,
            identity=_identity(),
            cells=cells,
            validate=_validate,
            limits=_limits(),
        )
    )
    assert [cell for cell, _, _ in replayed] == list(cells)
    assert [outcome for _, outcome, _ in replayed] == [_outcome(cell) for cell in cells]
    assert list(iter_remaining_population_cell_ids(root)) == []
    with pytest.raises(PopulationPhaseError, match="occupied"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=cells,
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
        )
    with pytest.raises(PopulationPhaseError, match="completed phase"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=cells,
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
            resume=True,
        )


def test_streaming_writer_preserves_previous_deterministic_pair_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(population_phase_artifact.time, "process_time", lambda: 1.0)
    root = tmp_path / "phase"
    run_population_phase(
        root,
        identity=_identity(),
        cells=_cells(),
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
    )
    digests = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted((root / "pairs").glob("*.zip"))
    }
    assert digests == {
        "pair_000.zip": (
            "4bb745d2dc8f8482463b418a8449ea52c465ebbc68292a3efa31ecb930af4b10"
        ),
        "pair_001.zip": (
            "8bd1f5b11dfa0a8d29953058e062eeda0e19c6291360b74e7e2bb38d5a54db38"
        ),
    }


def test_pair_readback_streams_large_payloads_with_bounded_retention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    level = PopulationLevel(33, 32, 0.01, 0.01)
    cells = tuple(
        PopulationCell(
            campaign_id="v4_7_test_campaign",
            cohort="pilot",
            pair_id="pair_000",
            stratum=0,
            task_id="neutral_000",
            arm_id=f"arm_{index:03d}",
            column_id="flow",
            policy_id=f"flow_policy_{index:03d}",
            seed=17,
            resolution_id="production",
            level=level,
        )
        for index in range(128)
    )

    def payload(cell: PopulationCell) -> bytes:
        seed = cell.cell_id.encode()
        return (seed * (65_536 // len(seed) + 1))[:65_536]

    def emission(cell: PopulationCell) -> PopulationCellEmission:
        return PopulationCellEmission(_outcome(cell), {"payload.bin": payload(cell)})

    def validate(
        cell: PopulationCell,
        outcome: Mapping[str, Any],
        blobs: Mapping[str, bytes],
    ) -> None:
        assert outcome == _outcome(cell)
        assert blobs == {"payload.bin": payload(cell)}

    limits = PopulationPhaseLimits(
        max_phase_bytes=64_000_000,
        max_pair_bytes=32_000_000,
        max_blob_bytes=1_000_000,
        max_cell_blob_bytes=2_000_000,
        max_cpu_seconds=3_600.0,
        max_rss_bytes=2**50,
    )
    root = tmp_path / "phase"
    tracemalloc.start()
    run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=emission,
        validate=validate,
        limits=limits,
    )
    _, write_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    pair_path = root / "pairs" / "pair_000.zip"
    original_inventory = population_phase_artifact._safe_zip_inventory
    pair_inventory_calls = 0

    def counted_inventory(path: Path, *, limit: int):
        nonlocal pair_inventory_calls
        if path == pair_path:
            pair_inventory_calls += 1
        return original_inventory(path, limit=limit)

    monkeypatch.setattr(
        population_phase_artifact, "_safe_zip_inventory", counted_inventory
    )
    tracemalloc.start()
    count = 0
    retained_bytes = 0
    for _, _, blobs in iter_population_phase_outcomes(
        root,
        identity=_identity(),
        cells=cells,
        validate=validate,
        limits=limits,
    ):
        count += 1
        retained_bytes += sum(len(value) for value in blobs.values())
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert count == len(cells)
    assert retained_bytes == len(cells) * 65_536
    assert pair_inventory_calls == 1
    assert pair_path.stat().st_size > 8_000_000
    assert write_peak < 4_000_000
    assert peak < 6_500_000


def test_controlled_stop_resumes_only_remaining_cells_with_same_science(
    tmp_path: Path,
) -> None:
    cells = _cells()
    interrupted = tmp_path / "interrupted"
    stop_calls = 0

    def stop_after_first() -> bool:
        nonlocal stop_calls
        stop_calls += 1
        return stop_calls == 1

    stopped = run_population_phase(
        interrupted,
        identity=_identity(),
        cells=cells,
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
        stop_requested=stop_after_first,
    )
    assert stopped["status"] == "incomplete_execution"
    assert stopped["reason"] == "controlled_shutdown"
    assert list(iter_remaining_population_cell_ids(interrupted)) == [
        cell.cell_id for cell in cells[1:]
    ]
    calls: list[str] = []

    def resumed_evaluator(cell: PopulationCell) -> PopulationCellEmission:
        calls.append(cell.cell_id)
        return _emission(cell)

    resumed = run_population_phase(
        interrupted,
        identity=_identity(),
        cells=cells,
        evaluate=resumed_evaluator,
        validate=_validate,
        limits=_limits(),
        resume=True,
    )
    assert resumed["status"] == "complete"
    assert calls == [cell.cell_id for cell in cells[1:]]

    uninterrupted = tmp_path / "uninterrupted"
    run_population_phase(
        uninterrupted,
        identity=_identity(),
        cells=cells,
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
    )
    assert (
        _manifest(interrupted)["scientific_digest"]
        == _manifest(uninterrupted)["scientific_digest"]
    )


def test_infrastructure_failure_retries_once_and_retains_both_attempts(
    tmp_path: Path,
) -> None:
    root = tmp_path / "phase"
    cells = _cells()
    target = cells[0].cell_id
    counts: dict[str, int] = {}

    def flaky(cell: PopulationCell) -> PopulationCellEmission:
        counts[cell.cell_id] = counts.get(cell.cell_id, 0) + 1
        if cell.cell_id == target and counts[cell.cell_id] == 1:
            raise RuntimeError("transient worker exit")
        return _emission(cell)

    result = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=flaky,
        validate=_validate,
        limits=_limits(),
    )
    assert result["status"] == "complete"
    assert _manifest(root)["n_attempts"] == len(cells) + 1
    with zipfile.ZipFile(root / "pairs" / "pair_000.zip") as archive:
        results = [
            json.loads(archive.read(name))
            for name in archive.namelist()
            if name.endswith("result.json") and target in name
        ]
    assert [row["disposition"] for row in results] == [
        "infrastructure_failure",
        "verified_outcome",
    ]


def test_second_infrastructure_failure_stays_incomplete_without_third_retry(
    tmp_path: Path,
) -> None:
    root = tmp_path / "phase"
    cells = _cells()
    calls = 0

    def broken(_cell: PopulationCell) -> PopulationCellEmission:
        nonlocal calls
        calls += 1
        raise RuntimeError("worker unavailable")

    stopped = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=broken,
        validate=_validate,
        limits=_limits(),
    )
    assert stopped["reason"] == "infrastructure_retry_exhausted"
    assert calls == 2
    assert list(iter_remaining_population_cell_ids(root)) == [
        cell.cell_id for cell in cells
    ]
    resumed = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=broken,
        validate=_validate,
        limits=_limits(),
        resume=True,
    )
    assert resumed["reason"] == "infrastructure_retry_exhausted"
    assert calls == 2


def test_resume_rejects_changed_identity_and_completed_pair_bytes(
    tmp_path: Path,
) -> None:
    root = tmp_path / "phase"
    cells = _cells()
    progress_calls = 0
    stop = False

    def on_progress(_progress: object) -> None:
        nonlocal progress_calls, stop
        progress_calls += 1
        stop = True

    def stop_requested() -> bool:
        return stop

    stopped = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
        on_progress=on_progress,
        stop_requested=stop_requested,
    )
    assert stopped["status"] == "incomplete_execution"
    assert progress_calls == 1
    pair = root / "pairs" / "pair_000.zip"
    assert pair.is_file()
    with pytest.raises(PopulationPhaseError, match="provenance"):
        run_population_phase(
            root,
            identity=_identity(config_digest="9" * 64),
            cells=cells,
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
            resume=True,
        )
    changed_limits = PopulationPhaseLimits(
        max_phase_bytes=64_000_000,
        max_pair_bytes=16_000_000,
        max_blob_bytes=1_000_000,
        max_cell_blob_bytes=2_000_000,
        max_cpu_seconds=1_800.0,
        max_rss_bytes=2**50,
    )
    with pytest.raises(PopulationPhaseError, match="provenance"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=cells,
            evaluate=_emission,
            validate=_validate,
            limits=changed_limits,
            resume=True,
        )
    pair.write_bytes(pair.read_bytes() + b"tampered")
    with pytest.raises(PopulationPhaseError, match="digest"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=cells,
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
            resume=True,
        )


def test_invalid_ordering_fails_before_creating_phase_root(tmp_path: Path) -> None:
    original = _cells()
    noncontiguous = (original[0], original[2], original[1], original[3])
    root = tmp_path / "noncontiguous"
    with pytest.raises(PopulationPhaseError, match="not contiguous"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=noncontiguous,
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
        )
    assert not root.exists()
    duplicate = tmp_path / "duplicate"
    with pytest.raises(PopulationPhaseError, match="duplicate cell"):
        run_population_phase(
            duplicate,
            identity=_identity(),
            cells=(original[0], original[0]),
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
        )
    assert not duplicate.exists()


def test_cell_storage_limit_is_durable_and_never_retries(tmp_path: Path) -> None:
    root = tmp_path / "phase"
    cells = _cells()
    calls = 0
    limits = PopulationPhaseLimits(
        max_phase_bytes=64_000_000,
        max_pair_bytes=16_000_000,
        max_blob_bytes=8,
        max_cell_blob_bytes=2_000_000,
        max_cpu_seconds=3_600.0,
        max_rss_bytes=2**50,
    )

    def counted(cell: PopulationCell) -> PopulationCellEmission:
        nonlocal calls
        calls += 1
        return _emission(cell)

    stopped = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=counted,
        validate=_validate,
        limits=limits,
    )
    assert stopped["status"] == "incomplete_execution"
    assert stopped["reason"] == "cell_storage_limit"
    assert calls == 1
    assert list(iter_remaining_population_cell_ids(root)) == [
        cell.cell_id for cell in cells
    ]
    resumed = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=counted,
        validate=_validate,
        limits=limits,
        resume=True,
    )
    assert resumed["reason"] == "cell_storage_limit"
    assert calls == 1


def test_phase_readers_scan_matrix_monotonically_not_once_per_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "phase"
    cells = _cells()
    run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
    )
    original = population_phase_artifact._iter_matrix
    calls = 0

    def counted(path: Path) -> Iterator[PopulationCell]:
        nonlocal calls
        calls += 1
        yield from original(path)

    monkeypatch.setattr(population_phase_artifact, "_iter_matrix", counted)
    verify_population_phase_inventory(
        root,
        identity=_identity(),
        cells=cells,
        limits=_limits(),
    )
    assert calls == 1
    calls = 0
    list(
        iter_population_phase_outcomes(
            root,
            identity=_identity(),
            cells=cells,
            validate=_validate,
            limits=_limits(),
        )
    )
    assert calls == 2


def test_resume_adopts_checkpoint_published_before_ledger_update(
    tmp_path: Path,
) -> None:
    root = tmp_path / "phase"
    cells = _cells()
    stop_calls = 0

    def stop_once() -> bool:
        nonlocal stop_calls
        stop_calls += 1
        return stop_calls == 1

    stopped = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
        stop_requested=stop_once,
    )
    assert stopped["status"] == "incomplete_execution"
    ledger_path = root / "phase_ledger.json"
    ledger = json.loads(ledger_path.read_text())
    ledger["remaining_checkpoints"] = []
    ledger_path.write_text(json.dumps(ledger, sort_keys=True) + "\n")
    resumed = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
        resume=True,
    )
    assert resumed["status"] == "complete"
    assert len(_manifest(root)["remaining_checkpoints"]) == 1


def test_resume_adopts_valid_pending_ledger_transition(tmp_path: Path) -> None:
    root = tmp_path / "phase"
    cells = _cells()
    stop_calls = 0

    def stop_once() -> bool:
        nonlocal stop_calls
        stop_calls += 1
        return stop_calls == 1

    run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
        stop_requested=stop_once,
    )
    ledger_path = root / "phase_ledger.json"
    pending = json.loads(ledger_path.read_text())
    predecessor = {**pending, "remaining_checkpoints": []}
    ledger_path.write_text(json.dumps(predecessor, sort_keys=True) + "\n")
    pending_path = root / ".phase_pending" / "phase_ledger.json.next"
    pending_path.parent.mkdir(exist_ok=True)
    pending_path.write_text(json.dumps(pending, sort_keys=True) + "\n")
    resumed = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
        resume=True,
    )
    assert resumed["status"] == "complete"
    assert len(_manifest(root)["remaining_checkpoints"]) == 1
