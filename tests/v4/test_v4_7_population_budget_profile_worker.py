from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.experiments.v4 import (
    population_budget_profile_worker as worker,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    PopulationLevel,
)
from inequality_mechanisms.experiments.v4.population_budget_profile_roster import (
    ProfilePhase,
    ProfileRoster,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    CELL_OUTCOME_SCHEMA,
    PopulationPhaseError,
    iter_remaining_population_cell_ids,
    verify_population_phase_inventory,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.population_phase_b_worker import (
    PhaseBWorkerError,
)

_SOURCE = "1" * 40
_ENVIRONMENT = "2" * 64
_LIMITS = PhaseBBudget(
    300, 180, 60, 64 * 1024**2, 64 * 1024**2, 96 * 1024**2, 2 * 1024**3
)


def _phase(
    phase_id: str,
    n_tasks: int,
    *,
    replay: bool = True,
    interrupt_after: int | None = None,
) -> ProfilePhase:
    return ProfilePhase(
        phase_id=phase_id,
        cells=tuple(
            PopulationCell(
                campaign_id="test_budget_profile",
                cohort="calibration",
                pair_id=f"pair_{phase_id}",
                stratum=0,
                task_id=f"neutral_{index:03}",
                arm_id="fourbar",
                column_id=column,
                policy_id=policy,
                seed=17,
                resolution_id="test_refinement",
                level=PopulationLevel(129, 32, 0.005, 0.0025),
            )
            for index in range(n_tasks)
            for column, policy in (
                ("planning", "astar"),
                ("tracking", "dls"),
                ("flow", "q_euclidean"),
            )
        ),
        replay=replay,
        interrupt_after=interrupt_after,
    )


def _run(
    root: Path,
    phases: tuple[ProfilePhase, ...],
    emit: Callable[[dict[str, Any]], None],
    stop_requested: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    return worker.run_profile_worker(
        _roster(phases),
        "test",
        root,
        source_revision=_SOURCE,
        environment_digest=_ENVIRONMENT,
        limits=_LIMITS,
        emit=emit,
        stop_requested=stop_requested,
    )


def _roster(phases: tuple[ProfilePhase, ...]) -> ProfileRoster:
    return ProfileRoster(
        geometry={"sha256": "3" * 64},
        tasks={"sha256": "4" * 64},
        design_digest="5" * 64,
        manifest={},
        slots={"test": phases},
    )


@pytest.fixture
def evaluations(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    evaluated: list[list[str]] = []

    class Evaluator:
        def __init__(
            self, geometry: Any, tasks: Any, *, planning_enabled: bool, **kwargs: Any
        ) -> None:
            assert planning_enabled
            self.ids: list[str] = []
            self.blob_suffix = b""
            evaluated.append(self.ids)

        def evaluate(
            self, cell: PopulationCell
        ) -> tuple[dict[str, Any], dict[str, bytes]]:
            self.ids.append(cell.cell_id)
            return {
                "schema_version": CELL_OUTCOME_SCHEMA,
                "cell_id": cell.cell_id,
                "cell": cell.to_dict(),
                "status": "typed_failure" if cell.column_id == "flow" else "success",
                "result": {
                    "spec": {"dt": cell.level.flow_dt, "horizon": 20},
                    "final_t": 0.0025,
                    "attempted_steps": 2,
                    "completed_steps": 1,
                },
            }, {"payload.bin": cell.cell_id.encode() + self.blob_suffix}

        def validate(
            self,
            cell: PopulationCell,
            outcome: Mapping[str, Any],
            blobs: Mapping[str, bytes],
        ) -> None:
            assert outcome["cell_id"] == cell.cell_id
            assert blobs["payload.bin"] == cell.cell_id.encode()

    monkeypatch.setattr(worker, "PopulationEvaluator", Evaluator)
    return evaluated


@pytest.mark.parametrize("external_stop", [False, True])
def test_planned_64_emission_resume_or_external_censor(
    tmp_path: Path, evaluations: list[list[str]], external_stop: bool
) -> None:
    first = _phase("refinement_one", 22, interrupt_after=64)
    second = _phase("refinement_two", 1)
    first_ids = [cell.cell_id for cell in first.cells]
    second_ids = [cell.cell_id for cell in second.cells]
    events: list[dict[str, Any]] = []
    stop = False
    completed = 0

    def emit(event: dict[str, Any]) -> None:
        nonlocal completed, stop
        events.append(event)
        if event["event"] == "cell_complete":
            completed += 1
            if external_stop and completed == 64:
                stop = True

    result = _run(tmp_path, (first, second), emit, lambda: stop)
    first_result = result["phases"][first.phase_id]
    native_root = tmp_path / first.phase_id
    if external_stop:
        assert result["status"] == "incomplete"
        assert result["replay_verified_phases"] == []
        assert result["interruptions"] == {}
        assert list(result["phases"]) == [first.phase_id]
        assert first_result["reason"] == "controlled_shutdown"
        assert list(iter_remaining_population_cell_ids(native_root)) == first_ids[64:]
        assert evaluations == [first_ids[:64]]
        return

    assert result["status"] == "complete"
    assert result["replay_verified_phases"] == [first.phase_id, second.phase_id]
    assert evaluations == [
        first_ids[:64],
        first_ids[64:],
        first_ids,
        second_ids,
        second_ids,
    ]
    assert first_result["progress"]["n_attempts"] == len(first_ids)
    remaining = result["interruptions"][first.phase_id]
    assert remaining["emission_count"] == 64
    assert remaining["progress"]["n_verified"] == 64
    assert (
        remaining["remaining_ids_sha256"]
        == hashlib.sha256(
            "".join(f"{value}\n" for value in first_ids[64:]).encode()
        ).hexdigest()
    )
    index = next(
        i
        for i, event in enumerate(events)
        if event["event"] == "phase_interrupted_for_resume"
    )
    assert [e["cell_id"] for e in events[:index] if e["event"] == "cell_complete"] == (
        first_ids[:64]
    )
    assert [e["cell_id"] for e in events[index:] if e["event"] == "cell_complete"] == (
        first_ids[64:] + second_ids
    )
    assert [
        (e["phase"], e["cell_id"])
        for e in events
        if e["event"] == "cell_replay_verified"
    ] == [(first.phase_id, cell_id) for cell_id in first_ids] + [
        (second.phase_id, cell_id) for cell_id in second_ids
    ]
    manifest = verify_population_phase_inventory(
        native_root,
        identity=worker.profile_phase_identity(
            _roster((first, second)),
            first,
            source_revision=_SOURCE,
            environment_digest=_ENVIRONMENT,
        ),
        cells=first.cells,
        limits=worker.profile_phase_limits(_LIMITS),
    )
    assert manifest["remaining_checkpoints"] == [remaining["remaining_inventory"]]
    assert list(iter_remaining_population_cell_ids(native_root)) == []


def test_small_archives_publish_without_fresh_replay(
    tmp_path: Path, evaluations: list[list[str]]
) -> None:
    phases = tuple(_phase(tag, 1, replay=False) for tag in ("cold_one", "cold_two"))
    events: list[dict[str, Any]] = []
    result = _run(tmp_path, phases, events.append)
    assert result["status"] == "complete"
    assert result["replay_verified_phases"] == []
    assert list(result["phases"]) == [phase.phase_id for phase in phases]
    assert evaluations == [[cell.cell_id for cell in phase.cells] for phase in phases]
    assert [
        e["phase"]
        for e in events
        if e["event"] == "stage_completed" and e["stage"] == "verify_archive_inventory"
    ] == [phase.phase_id for phase in phases]


def test_changed_checkpoint_fails_before_resume(
    tmp_path: Path, evaluations: list[list[str]]
) -> None:
    phase = _phase("corrupt_checkpoint", 2, interrupt_after=2)
    checkpoint = tmp_path / phase.phase_id / "remaining/checkpoint-0000.jsonl.gz"

    def corrupt_checkpoint(event: dict[str, Any]) -> None:
        if (
            event["event"] == "stage_started"
            and event["stage"] == "verify_interruption_checkpoint"
        ):
            with checkpoint.open("ab") as stream:
                stream.write(b"changed")

    with pytest.raises(PopulationPhaseError, match="checkpoint bytes changed"):
        _run(tmp_path, (phase,), corrupt_checkpoint)
    assert evaluations == [[cell.cell_id for cell in phase.cells[:2]]]


def test_replay_detects_different_exact_blob(
    tmp_path: Path,
    evaluations: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    phase = _phase("corrupt_replay", 1)
    evaluator_type = worker.PopulationEvaluator

    def changed_evaluator(*args: Any, **kwargs: Any) -> Any:
        instance = evaluator_type(*args, **kwargs)
        if len(evaluations) == 2:
            instance.blob_suffix = b"changed"
        return instance

    monkeypatch.setattr(worker, "PopulationEvaluator", changed_evaluator)
    events: list[dict[str, Any]] = []
    with pytest.raises(PhaseBWorkerError, match="independent replay differs"):
        _run(tmp_path, (phase,), events.append)
    assert len(evaluations[1]) == 1
    assert "phase_replay_verified" not in {event["event"] for event in events}
