"""Test derived native mixed resume without rerunning the historical solver."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest

from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4 import (
    population_phase_c_resume_worker as resume,
)
from inequality_mechanisms.experiments.v4 import population_phase_c_worker as mixed
from inequality_mechanisms.experiments.v4.paired_population_matrix import PopulationCell
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    CELL_OUTCOME_SCHEMA,
    PopulationPhaseLimits,
    _attempt_start,
    iter_remaining_population_cell_ids,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    _STORAGE,
    PhaseBBudget,
    PhaseBBudgetError,
    _HighWater,
    _StorageBudget,
)
from inequality_mechanisms.experiments.v4.population_phase_b_worker import PhaseBInputs

_OLD_BUDGET = PhaseBBudget(
    100, 60, 10, 64 * 1024**2, 64 * 1024**2, 96 * 1024**2, 1024**3
)
_NEW_BUDGET = replace(_OLD_BUDGET, aggregate_cpu_seconds=130, worker_cpu_seconds=90)
_LAUNCH = {
    "source_revision": "1" * 40,
    "execution_digest": "2" * 64,
    "effective_limits": asdict(_OLD_BUDGET),
}


@pytest.fixture(scope="module")
def tiny_inputs() -> PhaseBInputs:
    inputs = mixed.load_mixed_inputs(CANONICAL_REPO_ROOT)
    first = inputs.cells[0]
    flow = next(cell for cell in inputs.cells if cell.column_id == "flow")
    assert first.task_id == flow.task_id
    return replace(inputs, cells=(first, flow))


@pytest.fixture
def seeded_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tiny_inputs: PhaseBInputs
) -> tuple[Path, dict[str, Any], list[list[str]]]:
    path = tmp_path.resolve() / "predecessor"
    path.mkdir()
    monkeypatch.setattr(mixed, "load_mixed_inputs", lambda _: tiny_inputs)
    monkeypatch.setattr(resume, "load_mixed_inputs", lambda _: tiny_inputs)
    evaluations: list[list[str]] = []

    class Evaluator:
        def __init__(
            self, geometry: Any, tasks: Any, *, planning_enabled: bool, **kwargs: Any
        ) -> None:
            assert planning_enabled
            self.ids: list[str] = []
            evaluations.append(self.ids)

        def evaluate(
            self, cell: PopulationCell
        ) -> tuple[dict[str, Any], dict[str, bytes]]:
            self.ids.append(cell.cell_id)
            return {
                "schema_version": CELL_OUTCOME_SCHEMA,
                "cell_id": cell.cell_id,
                "cell": cell.to_dict(),
                "status": "success",
                "result": {
                    "spec": {"dt": 0.0025, "horizon": 20},
                    "final_t": 20,
                    "attempted_steps": 8000,
                    "completed_steps": 8000,
                },
            }, {"payload.bin": cell.cell_id.encode()}

        def validate(
            self,
            cell: PopulationCell,
            outcome: Mapping[str, Any],
            blobs: Mapping[str, bytes],
        ) -> None:
            assert outcome["cell_id"] == cell.cell_id
            assert blobs["payload.bin"] == cell.cell_id.encode()

    monkeypatch.setattr(mixed, "PopulationEvaluator", Evaluator)
    monkeypatch.setattr(resume, "PopulationEvaluator", Evaluator)
    stopped = False

    def emit(event: dict[str, Any]) -> None:
        nonlocal stopped
        if event["event"] == "cell_complete":
            stopped = True

    first, second = tiny_inputs.cells
    result = mixed.run_mixed_worker(
        CANONICAL_REPO_ROOT,
        path,
        source_revision=_LAUNCH["source_revision"],
        environment_digest=_LAUNCH["execution_digest"],
        limits=_OLD_BUDGET,
        emit=emit,
        stop_requested=lambda: stopped,
    )
    assert result["status"] == "incomplete"
    assert evaluations == [[first.cell_id]]
    _attempt_start(path / "mixed", second, cell_index=1, attempt=0)

    members = {
        source.relative_to(path).as_posix(): {
            "bytes": source.stat().st_size,
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        }
        for source in path.rglob("*")
        if source.is_file()
    }
    return path, {"members": members}, evaluations


@pytest.mark.parametrize("derived", [False, True])
def test_mixed_resume_keeps_original_attempt_and_replays_complete_copy(
    tmp_path: Path,
    seeded_prefix: tuple[Path, dict[str, Any], list[list[str]]],
    tiny_inputs: PhaseBInputs,
    derived: bool,
) -> None:
    previous, custody, evaluations = seeded_prefix
    target = tmp_path.resolve() / "successor"
    previous_limits_digest = None
    if derived:
        name = "mixed/phase_identity.json"
        path = previous / name
        control = json.loads(path.read_bytes())
        limits = replace(PopulationPhaseLimits(**control["limits"]), max_cpu_seconds=92)
        control.update(limits=limits.to_dict(), limits_digest=limits.digest)
        payload = json.dumps(control).encode()
        path.write_bytes(payload)
        custody["members"][name] = {
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }
        previous_limits_digest = limits.digest
    target.mkdir()
    (_, second) = tiny_inputs.cells
    suffix = hashlib.sha256(f"{second.cell_id}\n".encode()).hexdigest()
    events: list[dict[str, Any]] = []
    guard = _StorageBudget(target, target / "journal", _NEW_BUDGET, _HighWater())
    token = _STORAGE.set(guard)
    try:
        result = resume.run_mixed_resume_worker(
            CANONICAL_REPO_ROOT,
            target,
            prior_root=previous,
            prior_launch=_LAUNCH,
            prior_custody=custody,
            prior_cursor=1,
            prior_remaining_ids_sha256=suffix,
            limits=_NEW_BUDGET,
            emit=events.append,
            stop_requested=lambda: False,
            prior_native_limits_digest=previous_limits_digest,
        )
    finally:
        _STORAGE.reset(token)

    assert result["status"] == "complete"
    assert result["replay_verified_phases"] == ["mixed"]
    assert evaluations == [
        [tiny_inputs.cells[0].cell_id],
        [second.cell_id],
        [cell.cell_id for cell in tiny_inputs.cells],
    ]
    assert [
        (e["cell_id"], e["lane"]) for e in events if e["event"] == "cell_complete"
    ] == [(second.cell_id, "primary")]
    imported = next(e for e in events if e["event"] == "mixed_prefix_imported")
    assert (imported["imported_cursor"], imported["remaining_ids_sha256"]) == (
        1,
        suffix,
    )
    assert guard.peak.temporary > 0
    native = target / "mixed"
    prior_control = json.loads((previous / "mixed/phase_identity.json").read_bytes())
    new_control = json.loads((native / "phase_identity.json").read_bytes())
    assert new_control["identity"] == prior_control["identity"]
    assert new_control["identity_digest"] == prior_control["identity_digest"]
    assert new_control["limits"]["max_cpu_seconds"] == (
        imported["inherited_native_cpu_seconds"] + _NEW_BUDGET.worker_cpu_seconds
    )
    pair = native / "pairs" / f"{second.pair_id}.zip"
    with ZipFile(pair) as archive:
        name = next(
            n
            for n in archive.namelist()
            if n.endswith(f"{second.cell_id}.0.result.json")
        )
        outcome = json.loads(archive.read(name))
        assert outcome["disposition"] == "controlled_interruption"
    for name, record in custody["members"].items():
        assert (
            hashlib.sha256((previous / name).read_bytes()).hexdigest()
            == record["sha256"]
        )
    assert list(iter_remaining_population_cell_ids(previous / "mixed")) == [
        second.cell_id
    ]


def test_resume_rejects_unmetered_capacity_before_copy_write(tmp_path: Path) -> None:
    root = tmp_path.resolve() / "successor"
    root.mkdir()
    source = tmp_path / "raw"
    data = b"x" * (64 * 1024)
    source.write_bytes(data)
    budget = PhaseBBudget(
        18, 8, 5, 128 * 1024, 32 * 1024, 128 * 1024, 2**28, 5, 32 * 1024
    )
    guard = _StorageBudget(root, root / "journal", budget, _HighWater())
    token = _STORAGE.set(guard)
    target = root / "mixed/.phase_runtime/payload"
    try:
        with pytest.raises(PhaseBBudgetError, match="temporary archive byte limit"):
            resume._copy_member(
                source,
                target,
                {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()},
            )
    finally:
        _STORAGE.reset(token)
    assert target.stat().st_size == 0
    assert source.read_bytes() == data
