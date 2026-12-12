from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4 import population_phase_c_worker as worker
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    CELL_OUTCOME_SCHEMA,
    iter_remaining_population_cell_ids,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.population_phase_b_worker import PhaseBInputs


@pytest.fixture(scope="module")
def inputs() -> PhaseBInputs:
    return worker.load_mixed_inputs(CANONICAL_REPO_ROOT)


def test_load_exact_mixed_pair_roster(inputs: PhaseBInputs) -> None:
    cells = inputs.cells
    assert len(cells) == 1920
    assert len({cell.pair_id for cell in cells}) == 1
    assert len({cell.task_id for cell in cells}) == 128
    assert Counter(cell.column_id for cell in cells) == {"planning": 768, "flow": 1152}
    assert worker._ordered_id_hash(cells) == (
        "eb428f67c1f26c6a636b3d0fb526359add76f32f671b0a0a90afdc1cc6df8bcf"
    )


@pytest.mark.parametrize("interrupt", [False, True])
def test_native_mixed_archive_and_controlled_prefix(
    inputs: PhaseBInputs,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    interrupt: bool,
) -> None:
    # Keep the native archive path and measurements; replace only science.
    first = inputs.cells[0]
    flow = next(cell for cell in inputs.cells if cell.column_id == "flow")
    tiny = replace(inputs, cells=(first, flow))
    monkeypatch.setattr(worker, "load_mixed_inputs", lambda repo: tiny)
    evaluators: list[list[str]] = []

    class FakeEvaluator:
        def __init__(
            self, geometry: Any, tasks: Any, *, planning_enabled: bool, **kwargs: Any
        ) -> None:
            assert planning_enabled
            self.columns: list[str] = []
            evaluators.append(self.columns)

        def evaluate(
            self, cell: PopulationCell
        ) -> tuple[dict[str, Any], dict[str, bytes]]:
            self.columns.append(cell.column_id)
            result = {
                "spec": {"dt": 0.0025, "horizon": 20},
                "final_t": 20,
                "attempted_steps": 8000,
                "completed_steps": 8000,
            }
            return {
                "schema_version": CELL_OUTCOME_SCHEMA,
                "cell_id": cell.cell_id,
                "cell": cell.to_dict(),
                "status": "success",
                "result": result,
            }, {"payload.bin": cell.cell_id.encode()}

        def validate(
            self,
            cell: PopulationCell,
            outcome: Mapping[str, Any],
            blobs: Mapping[str, bytes],
        ) -> None:
            assert outcome["cell_id"] == cell.cell_id
            assert blobs["payload.bin"] == cell.cell_id.encode()

    monkeypatch.setattr(worker, "PopulationEvaluator", FakeEvaluator)
    events: list[dict[str, Any]] = []
    stop = False

    def emit(event: dict[str, Any]) -> None:
        nonlocal stop
        events.append(event)
        if interrupt and event["event"] == "cell_complete":
            stop = True

    result = worker.run_mixed_worker(
        CANONICAL_REPO_ROOT,
        tmp_path,
        source_revision="1" * 40,
        environment_digest="2" * 64,
        emit=emit,
        stop_requested=lambda: stop,
        limits=PhaseBBudget(
            aggregate_cpu_seconds=300,
            worker_cpu_seconds=180,
            supervisor_cpu_seconds=60,
            retained_bytes=64 * 1024**2,
            temporary_bytes=64 * 1024**2,
            combined_bytes=96 * 1024**2,
            peak_rss_bytes=4 * 1024**3,
        ),
    )
    phase = result["phases"]["mixed"]
    if interrupt:
        assert result["status"] == "incomplete"
        assert result["replay_verified_phases"] == []
        assert phase["status"] == "incomplete_execution"
        assert phase["reason"] == "controlled_shutdown"
        assert phase["progress"]["n_verified"] == 1
        assert phase["progress"]["n_remaining"] == 1
        remaining = tmp_path / "mixed" / phase["remaining_inventory"]["path"]
        assert remaining.is_file()
        assert list(iter_remaining_population_cell_ids(tmp_path / "mixed")) == [
            flow.cell_id
        ]
        assert evaluators == [["planning"]]
        return

    assert result["status"] == "complete"
    assert result["replay_verified_phases"] == ["mixed"]
    assert phase["progress"]["n_completed_pairs"] == 1
    assert phase["progress"]["n_verified"] == 2
    assert evaluators == [["planning", "flow"], ["planning", "flow"]]
    assert [
        event["cell_id"] for event in events if event["event"] == "cell_replay_verified"
    ] == [first.cell_id, flow.cell_id]
