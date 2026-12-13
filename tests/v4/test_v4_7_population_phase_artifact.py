from __future__ import annotations

import hashlib
import json
import math
import os
import tracemalloc
import zipfile
from collections.abc import Iterator, Mapping
from dataclasses import replace
from itertools import count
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


def test_streamed_zip_checks_bytes_after_a_metadata_only_change(tmp_path: Path) -> None:
    archive_path = tmp_path / "cell.zip"
    data = b"exact retained archive bytes"
    with zipfile.ZipFile(archive_path, "x") as archive:
        archive.writestr(population_phase_artifact._zip_info("sample.bin"), data)
    inventory = population_phase_artifact._safe_zip_inventory(archive_path, limit=4096)
    source = population_phase_artifact._ZipMemberSource(
        "sample.bin", inventory, inventory.members[0]
    )
    original = archive_path.stat()
    archive_path.chmod(0o600 if original.st_mode & 0o044 else 0o644)
    assert archive_path.stat().st_ctime_ns != original.st_ctime_ns
    assert list(population_phase_artifact._iter_zip_source_payloads([source])) == [
        ("sample.bin", data)
    ]

    raw = archive_path.read_bytes()
    with archive_path.open("r+b") as stream:
        stream.seek(raw.index(data))
        stream.write(b"E")
    os.utime(archive_path, ns=(original.st_atime_ns, original.st_mtime_ns))
    with pytest.raises(PopulationPhaseError, match="archive changed after inventory"):
        list(population_phase_artifact._iter_zip_source_payloads([source]))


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


def test_phase_replays_cpu_charges_in_attempt_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "phase"
    cells = _cells()
    ticks = iter((0.01, 0.3, 0.1, 0.2))
    clock = 0.0

    def evaluate(cell: PopulationCell) -> PopulationCellEmission:
        nonlocal clock
        clock += next(ticks)
        return _emission(cell)

    with monkeypatch.context() as patch:
        patch.setattr(population_phase_artifact.time, "process_time", lambda: clock)
        result = run_population_phase(
            root,
            identity=_identity(),
            cells=cells,
            evaluate=evaluate,
            validate=_validate,
            limits=_limits(),
        )
    assert result["status"] == "complete"
    manifest = verify_population_phase_inventory(
        root, identity=_identity(), cells=cells, limits=_limits()
    )
    totals = manifest["resource_totals"]
    assert totals["full_phase_ledger_cpu_seconds"] == clock
    assert totals["attempt_cpu_seconds"] != clock

    def replay() -> list[Any]:
        return list(
            iter_population_phase_outcomes(
                root,
                identity=_identity(),
                cells=cells,
                limits=_limits(),
                validate=_validate,
            )
        )

    assert [cell for cell, _, _ in replay()] == list(cells)

    ledger_path = root / "phase_ledger.json"
    ledger_data = ledger_path.read_text()
    forged = math.nextafter(clock, math.inf)
    assert len(repr(forged)) == len(repr(clock))
    ledger_path.write_text(ledger_data.replace(repr(clock), repr(forged)))
    totals["full_phase_ledger_cpu_seconds"] = forged
    totals["remaining_cpu_seconds"] = max(
        0.0,
        _limits().max_cpu_seconds
        - forged
        - totals["scientific_validation_cpu_seconds"],
    )
    (root / "phase_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    with pytest.raises(PopulationPhaseError, match="phase totals changed"):
        replay()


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
    monkeypatch.setattr(
        "inequality_mechanisms.experiments.v4.population_phase_artifact.time.process_time",
        lambda: 1.0,
    )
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

    def counted_inventory(path: Path, *, limit: int) -> Any:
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


def test_last_verified_cell_rss_overrun_stays_incomplete_and_durable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "phase"
    cells = (_cells()[0],)
    low_rss = 8_000_000
    max_rss = 16_000_000
    high_rss = max_rss + 1
    crossed = False
    calls = 0
    limits = PopulationPhaseLimits(
        max_phase_bytes=64_000_000,
        max_pair_bytes=4_000_000,
        max_blob_bytes=1_000_000,
        max_cell_blob_bytes=2_000_000,
        max_cpu_seconds=3_600.0,
        max_rss_bytes=max_rss,
    )

    def peak_rss() -> int:
        return high_rss if crossed else low_rss

    def emission(cell: PopulationCell) -> PopulationCellEmission:
        nonlocal calls, crossed
        calls += 1
        crossed = True
        return _emission(cell)

    monkeypatch.setattr(population_phase_artifact, "_peak_rss_bytes", peak_rss)
    stopped = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=emission,
        validate=_validate,
        limits=limits,
    )
    assert stopped["status"] == "incomplete_execution"
    assert stopped["reason"] == "rss_limit"
    assert calls == 1
    assert not (root / "phase_manifest.json").exists()
    assert list(iter_remaining_population_cell_ids(root)) == []
    ledger = json.loads((root / "phase_ledger.json").read_text())
    assert ledger["next_cell_index"] == 1
    assert ledger["n_verified"] == 1
    assert ledger["peak_rss_bytes"] == high_rss
    result_events = list(root.rglob("*.result.json"))
    assert len(result_events) == 1
    assert json.loads(result_events[0].read_text())["disposition"] == "verified_outcome"

    crossed = False
    resumed = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=emission,
        validate=_validate,
        limits=limits,
        resume=True,
    )
    assert resumed["status"] == "incomplete_execution"
    assert resumed["reason"] == "rss_limit"
    assert calls == 1
    assert list(iter_remaining_population_cell_ids(root)) == []
    assert len(list(root.rglob("*.result.json"))) == 1


def test_failed_attempt_rss_overrun_stops_before_retry_and_retains_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "phase"
    cells = (_cells()[0],)
    max_rss = 16_000_000
    crossed = False
    calls = 0
    limits = PopulationPhaseLimits(
        max_phase_bytes=64_000_000,
        max_pair_bytes=4_000_000,
        max_blob_bytes=1_000_000,
        max_cell_blob_bytes=2_000_000,
        max_cpu_seconds=3_600.0,
        max_rss_bytes=max_rss,
    )

    def peak_rss() -> int:
        return max_rss + 1 if crossed else 8_000_000

    def broken(_cell: PopulationCell) -> PopulationCellEmission:
        nonlocal calls, crossed
        calls += 1
        crossed = True
        raise RuntimeError("worker retained allocation")

    monkeypatch.setattr(population_phase_artifact, "_peak_rss_bytes", peak_rss)
    stopped = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=broken,
        validate=_validate,
        limits=limits,
    )
    assert stopped["reason"] == "rss_limit"
    assert calls == 1
    assert list(iter_remaining_population_cell_ids(root)) == [cells[0].cell_id]
    ledger = json.loads((root / "phase_ledger.json").read_text())
    assert ledger["next_cell_index"] == 0
    assert ledger["current_attempts"] == 1
    assert ledger["n_attempts"] == 1
    result_events = list(root.rglob("*.result.json"))
    assert len(result_events) == 1
    result = json.loads(result_events[0].read_text())
    assert result["disposition"] == "infrastructure_failure"
    assert "worker retained allocation" in result["detail"]

    crossed = False
    resumed = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=broken,
        validate=_validate,
        limits=limits,
        resume=True,
    )
    assert resumed["reason"] == "rss_limit"
    assert calls == 1
    assert len(list(root.rglob("*.result.json"))) == 1


def test_pair_finalization_rss_overrun_recovers_pending_peak_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "phase"
    cells = (_cells()[0],)
    max_rss = 16_000_000
    limits = PopulationPhaseLimits(
        max_phase_bytes=64_000_000,
        max_pair_bytes=4_000_000,
        max_blob_bytes=1_000_000,
        max_cell_blob_bytes=2_000_000,
        max_cpu_seconds=3_600.0,
        max_rss_bytes=max_rss,
    )
    pair = root / "pairs" / "pair_000.zip"
    original_replace = os.replace
    crashed = False

    monkeypatch.setattr(
        population_phase_artifact,
        "_peak_rss_bytes",
        lambda: max_rss + 1 if pair.exists() else 8_000_000,
    )

    def interrupted_replace(source: Path, destination: Path) -> None:
        nonlocal crashed
        if Path(destination) == root / "phase_ledger.json" and pair.exists():
            crashed = True
            raise RuntimeError("simulated death while persisting RSS peak")
        original_replace(source, destination)

    monkeypatch.setattr(os, "replace", interrupted_replace)
    with pytest.raises(RuntimeError, match="persisting RSS peak"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=cells,
            evaluate=_emission,
            validate=_validate,
            limits=limits,
        )
    assert crashed
    pending = root / ".phase_pending" / "phase_ledger.json.next"
    assert pending.is_file()
    assert pair.is_file()

    monkeypatch.setattr(os, "replace", original_replace)
    resumed = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=_emission,
        validate=_validate,
        limits=limits,
        resume=True,
    )
    assert resumed["status"] == "incomplete_execution"
    assert resumed["reason"] == "rss_limit"
    assert list(iter_remaining_population_cell_ids(root)) == []
    ledger = json.loads((root / "phase_ledger.json").read_text())
    assert ledger["peak_rss_bytes"] == max_rss + 1
    assert ledger["completed_pairs"] == []
    assert not pending.exists()


def test_resume_adopts_pair_completion_with_monotonic_peak_increase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "phase"
    cells = (_cells()[0],)
    pair = root / "pairs" / "pair_000.zip"
    original_replace = os.replace
    crashed = False
    calls = 0

    monkeypatch.setattr(
        population_phase_artifact,
        "_peak_rss_bytes",
        lambda: 12_000_000 if pair.exists() else 8_000_000,
    )

    def counted(cell: PopulationCell) -> PopulationCellEmission:
        nonlocal calls
        calls += 1
        return _emission(cell)

    def interrupted_replace(source: Path, destination: Path) -> None:
        nonlocal crashed
        payload = json.loads(Path(source).read_text())
        if (
            Path(destination) == root / "phase_ledger.json"
            and payload["completed_pairs"]
            and not crashed
        ):
            crashed = True
            raise RuntimeError("simulated death while registering pair")
        original_replace(source, destination)

    monkeypatch.setattr(os, "replace", interrupted_replace)
    with pytest.raises(RuntimeError, match="registering pair"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=cells,
            evaluate=counted,
            validate=_validate,
            limits=_limits(),
        )
    assert crashed
    pending = root / ".phase_pending" / "phase_ledger.json.next"
    pending_ledger = json.loads(pending.read_text())
    current_ledger = json.loads((root / "phase_ledger.json").read_text())
    assert pending_ledger["peak_rss_bytes"] > current_ledger["peak_rss_bytes"]
    assert len(pending_ledger["completed_pairs"]) == 1
    assert current_ledger["completed_pairs"] == []

    monkeypatch.setattr(os, "replace", original_replace)
    resumed = run_population_phase(
        root,
        identity=_identity(),
        cells=cells,
        evaluate=counted,
        validate=_validate,
        limits=_limits(),
        resume=True,
    )
    assert resumed["status"] == "complete"
    assert calls == 1
    assert _manifest(root)["resource_totals"]["peak_rss_bytes"] == 12_000_000
    assert not pending.exists()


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


@pytest.mark.parametrize(
    "crash_point", ["identity_partial", "matrix_link", "ledger_partial"]
)
def test_resume_recovers_authenticated_interrupted_phase_bootstrap(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    crash_point: str,
) -> None:
    root = tmp_path / f"interrupted-{crash_point}"
    cells = _cells()
    original_publish = population_phase_artifact._publish_bytes
    crash_member = (
        "phase_ledger.json"
        if crash_point == "ledger_partial"
        else "phase_identity.json"
    )

    def interrupted_publish(path: Path, payload: bytes, *, limit: int) -> None:
        if path.name == crash_member:
            if crash_point == "matrix_link":
                original_publish(path, payload, limit=limit)
                raise RuntimeError("simulated process death during phase bootstrap")
            pending = path.parent / ".phase_pending" / f"{path.name}.{'a' * 32}.partial"
            pending.parent.mkdir(parents=True, exist_ok=True)
            pending.write_bytes(payload)
            raise RuntimeError("simulated process death during phase bootstrap")
        original_publish(path, payload, limit=limit)

    monkeypatch.setattr(
        population_phase_artifact, "_publish_bytes", interrupted_publish
    )
    with pytest.raises(RuntimeError, match="simulated process death"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=cells,
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
        )
    partials = list(root.rglob("*.partial"))
    if crash_point == "matrix_link":
        assert partials == []
        assert {member.name for member in root.iterdir()} == {"phase_identity.json"}
    else:
        assert len(partials) == 1
        assert partials[0].name.startswith(crash_member)

    monkeypatch.setattr(population_phase_artifact, "_publish_bytes", original_publish)
    before = {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }
    with pytest.raises(PopulationPhaseError):
        run_population_phase(
            root,
            identity=_identity(config_digest="9" * 64),
            cells=cells,
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
            resume=True,
        )
    after = {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }
    assert after == before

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
    assert not list(root.rglob("*.partial"))

    uninterrupted = tmp_path / f"uninterrupted-{crash_point}"
    run_population_phase(
        uninterrupted,
        identity=_identity(),
        cells=cells,
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
    )
    assert (
        _manifest(root)["scientific_digest"]
        == _manifest(uninterrupted)["scientific_digest"]
    )


def test_bootstrap_recovery_reinterruption_retains_authentication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "phase"
    original_publish = population_phase_artifact._publish_bytes

    def interrupted_publish(path: Path, payload: bytes, *, limit: int) -> None:
        if path.name == "phase_identity.json":
            pending = (
                path.parent
                / ".phase_pending"
                / f"phase_identity.json.{'a' * 32}.partial"
            )
            pending.parent.mkdir(parents=True, exist_ok=True)
            pending.write_bytes(payload)
            raise RuntimeError("first bootstrap interruption")
        original_publish(path, payload, limit=limit)

    monkeypatch.setattr(
        population_phase_artifact, "_publish_bytes", interrupted_publish
    )
    with pytest.raises(RuntimeError, match="first bootstrap interruption"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=_cells(),
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
        )
    monkeypatch.setattr(population_phase_artifact, "_publish_bytes", original_publish)

    original_link = os.link

    def interrupted_link(source: Path, destination: Path) -> None:
        if Path(destination) == root / "matrix.jsonl.gz":
            raise RuntimeError("second bootstrap interruption")
        original_link(source, destination)

    monkeypatch.setattr(os, "link", interrupted_link)
    with pytest.raises(RuntimeError, match="second bootstrap interruption"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=_cells(),
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
            resume=True,
        )
    assert (root / "phase_identity.json").is_file()
    assert not (root / "matrix.jsonl.gz").exists()
    assert not (root / "phase_ledger.json").exists()
    assert len(list(root.rglob("*.partial"))) == 1

    monkeypatch.setattr(os, "link", original_link)
    resumed = run_population_phase(
        root,
        identity=_identity(),
        cells=_cells(),
        evaluate=_emission,
        validate=_validate,
        limits=_limits(),
        resume=True,
    )
    assert resumed["status"] == "complete"
    assert not list(root.rglob("*.partial"))


def test_resume_rejects_and_preserves_unauthenticated_bootstrap_transaction(
    tmp_path: Path,
) -> None:
    root = tmp_path / "phase"
    pending = root / ".phase_pending" / f"phase_identity.json.{'b' * 32}.partial"
    pending.parent.mkdir(parents=True)
    payload = b"{}\n"
    pending.write_bytes(payload)

    with pytest.raises(PopulationPhaseError, match="JSON transaction changed"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=_cells(),
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
            resume=True,
        )
    assert pending.read_bytes() == payload
    assert set(root.iterdir()) == {pending.parent}


def test_bootstrap_recovery_validates_all_transactions_before_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "phase"
    original_publish = population_phase_artifact._publish_bytes

    def interrupted_publish(path: Path, payload: bytes, *, limit: int) -> None:
        if path.name == "phase_identity.json":
            pending = (
                path.parent
                / ".phase_pending"
                / f"phase_identity.json.{'a' * 32}.partial"
            )
            pending.parent.mkdir(parents=True, exist_ok=True)
            pending.write_bytes(payload)
            raise RuntimeError("simulated bootstrap interruption")
        original_publish(path, payload, limit=limit)

    monkeypatch.setattr(
        population_phase_artifact, "_publish_bytes", interrupted_publish
    )
    with pytest.raises(RuntimeError, match="bootstrap interruption"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=_cells(),
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
        )
    monkeypatch.setattr(population_phase_artifact, "_publish_bytes", original_publish)
    corrupt = root / ".phase_pending" / f"phase_ledger.json.{'b' * 32}.partial"
    corrupt.write_text("{}\n")
    before = {path.name: path.read_bytes() for path in corrupt.parent.iterdir()}

    with pytest.raises(PopulationPhaseError, match="JSON transaction changed"):
        run_population_phase(
            root,
            identity=_identity(),
            cells=_cells(),
            evaluate=_emission,
            validate=_validate,
            limits=_limits(),
            resume=True,
        )
    after = {path.name: path.read_bytes() for path in corrupt.parent.iterdir()}
    assert after == before
    assert len(after) == 2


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


def test_phase_resource_scan_counts_each_directory_once_and_rechecks_mutations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "phase"
    pair = population_phase_artifact._runtime_pair(root, "pair_000")
    (pair / "active").mkdir(parents=True)
    (root / "pairs").mkdir()
    (root / "pairs" / "finished.zip").write_bytes(b"a" * 8)
    pending = pair / "active" / "pending"
    pending.write_bytes(b"p" * 7)
    total, entries = population_phase_artifact._tree_usage(root)
    pair_total, _ = population_phase_artifact._tree_usage(pair)

    scanned = []
    scandir = os.scandir

    def recording_scandir(path):
        scanned.append(Path(path))
        return scandir(path)

    with monkeypatch.context() as patch:
        patch.setattr(population_phase_artifact.os, "scandir", recording_scandir)
        assert population_phase_artifact._scan_tree_usage(root, pair_root=pair) == (
            total,
            entries,
            pair_total,
        )
    assert len(scanned) == len(set(scanned))
    assert scanned[-2:] == [pair, pair / "active"]

    monkeypatch.setattr(population_phase_artifact, "_peak_rss_bytes", lambda: 1)
    limits = replace(
        _limits(),
        max_phase_bytes=17,
        max_pair_bytes=8,
        max_blob_bytes=2,
        max_cell_blob_bytes=4,
        max_rss_bytes=32,
    )
    ledger = {"cpu_seconds": 0.0, "peak_rss_bytes": 1}

    def blocker():
        return population_phase_artifact._resource_blocker(
            root, ledger=ledger, limits=limits, pair_id="pair_000"
        )

    assert blocker() is None
    pending.write_bytes(b"p" * 8)
    assert blocker() == "pair_storage_limit"
    (root / "pairs" / "finished.zip").write_bytes(b"a" * 9)
    assert blocker() == "phase_storage_limit"
    ledger["peak_rss_bytes"] = 33
    assert blocker() == "rss_limit"
    ledger["cpu_seconds"] = limits.max_cpu_seconds
    assert blocker() == "cpu_limit"
    (pair / "alias").symlink_to(pending)
    with pytest.raises(PopulationPhaseError, match="symlink"):
        blocker()


def test_single_resource_scan_preserves_all_bytes_of_a_frozen_clock_phase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    phase = population_phase_artifact

    def previous_blocker(root, *, ledger, limits, pair_id):
        artifact_bytes, _ = phase._tree_usage(root)
        peak_rss_bytes = max(ledger["peak_rss_bytes"], phase._peak_rss_bytes())
        pair = phase._runtime_pair(root, pair_id)
        pair_bytes = phase._tree_usage(pair)[0] if pair.is_dir() else 0
        if ledger["cpu_seconds"] >= limits.max_cpu_seconds:
            return "cpu_limit"
        if peak_rss_bytes > limits.max_rss_bytes:
            return "rss_limit"
        if artifact_bytes >= limits.max_phase_bytes:
            return "phase_storage_limit"
        if pair_bytes >= limits.max_pair_bytes:
            return "pair_storage_limit"
        return None

    compact = phase._resource_blocker
    packages = []
    for index, blocker in enumerate((previous_blocker, compact)):
        root = tmp_path / f"phase_{index}"
        ticks = count()
        with monkeypatch.context() as patch:
            patch.setattr(phase, "_resource_blocker", blocker)
            patch.setattr(phase.time, "process_time", lambda: next(ticks) / 1024)
            patch.setattr(phase, "_peak_rss_bytes", lambda: 8_000_000)
            result = run_population_phase(
                root,
                identity=_identity(),
                cells=_cells(),
                evaluate=_emission,
                validate=_validate,
                limits=_limits(),
            )
        assert result["status"] == "complete"
        packages.append(
            {
                item.relative_to(root): item.read_bytes()
                for item in root.rglob("*")
                if item.is_file()
            }
        )
    assert packages[0] == packages[1]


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


def test_hard_diagnostic_budget_never_retries_an_expensive_attempt(tmp_path: Path):
    from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
        PhaseBBudgetError,
    )

    attempted = []

    def stopped(cell: PopulationCell) -> PopulationCellEmission:
        attempted.append(cell.cell_id)
        raise PhaseBBudgetError("temporary archive byte limit")

    phase = tmp_path / "phase"
    with pytest.raises(PhaseBBudgetError, match="temporary archive byte limit"):
        run_population_phase(
            phase,
            identity=_identity(),
            cells=_cells(),
            evaluate=stopped,
            validate=_validate,
            limits=_limits(),
        )
    assert attempted == [_cells()[0].cell_id]
    assert len(list(phase.rglob("*.start.json"))) == 1
    assert not list(phase.rglob("*.result.json"))
