"""Check outer campaign disposition and deliberate pilot interruption."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4 import population_campaign as campaign


def _resource_campaign(tmp_path: Path) -> Any:
    return SimpleNamespace(
        root=tmp_path,
        source_revision="1" * 40,
        design_digest="2" * 64,
        geometry_cpu_seconds=2.0,
        geometry={"sha256": "3" * 64},
        tasks={"sha256": "4" * 64},
        design={"max_cpu_seconds": 100.0, "max_artifact_bytes": 8 * 1024**3},
    )


def test_partially_started_pilot_replay_still_exercises_intentional_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    phase_id = "pilot_interrupted_replay"
    (tmp_path / "phases" / phase_id).mkdir(parents=True)
    campaign_stub = SimpleNamespace(root=tmp_path, design_digest="a" * 64)
    phase_stub = SimpleNamespace(phase_id=phase_id)
    checkpoint = {"reason": "controlled_shutdown", "n_remaining": 90}
    interruptions: list[int | None] = []

    def execute_phase(*_args: Any, **kwargs: Any) -> dict[str, Any]:
        stop_after = kwargs.get("interrupt_after_emissions")
        interruptions.append(stop_after)
        if stop_after is not None:
            return {"status": "incomplete_execution", "remaining_inventory": checkpoint}
        return {"remaining_checkpoints": [checkpoint]}

    monkeypatch.setattr(campaign, "_execute_phase", execute_phase)
    for _ in range(2):
        assert campaign._run_pilot_replay(
            campaign_stub,
            phase_stub,
            config_digest="b" * 64,
            budget=None,
            on_progress=lambda _progress: None,
        ) == {"remaining_checkpoints": [checkpoint]}
    assert interruptions == [64, None, None]
    receipt = campaign.read_population_json(tmp_path / "pilot_interruption.json")
    assert receipt["payload"]["checkpoint"] == checkpoint


@pytest.mark.parametrize(
    ("cpu_seconds", "artifact_bytes", "resources", "remaining"),
    [
        (100.0, 0, ["cpu"], (0.0, 100)),
        (101.0, 0, ["cpu"], (-1.0, 100)),
        (0.0, 100, ["artifact_storage"], (100.0, 0)),
        (0.0, 101, ["artifact_storage"], (100.0, -1)),
        (100.0, 100, ["cpu", "artifact_storage"], (0.0, 0)),
    ],
)
def test_phase_boundary_resource_exhaustion_is_typed_incomplete_execution(
    cpu_seconds: float,
    artifact_bytes: int,
    resources: list[str],
    remaining: tuple[float, int],
) -> None:
    class CampaignStub:
        design = {"max_cpu_seconds": 100.0, "max_artifact_bytes": 100}

        @staticmethod
        def run_phase(*_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("an exhausted phase must not enter its writer")

    budget = SimpleNamespace(
        cpu_seconds=cpu_seconds,
        artifact_bytes=artifact_bytes,
    )
    phase = SimpleNamespace(phase_id="fixture_phase")
    with pytest.raises(campaign.IncompletePopulationCampaign) as caught:
        campaign._execute_phase(
            CampaignStub(),
            phase,
            config_digest="a" * 64,
            budget=budget,
            on_progress=lambda _record: None,
        )
    assert caught.value.detail == {
        "reason": "resource_budget_exhausted_before_phase",
        "phase_id": "fixture_phase",
        "exhausted_resources": resources,
        "remaining_cpu_seconds": remaining[0],
        "remaining_artifact_bytes": remaining[1],
    }


@pytest.mark.parametrize("stop_poll", [1, 2, 3])
def test_finalization_honors_cooperative_stop_before_manifest_publication(
    tmp_path: Path,
    stop_poll: int,
) -> None:
    (tmp_path / "retained.json").write_text("{}\n")
    campaign_stub = SimpleNamespace(
        root=tmp_path,
        source_revision="1" * 40,
        design_digest="2" * 64,
        geometry={"sha256": "3" * 64},
        tasks={"sha256": "4" * 64},
        design={"max_cpu_seconds": 86_400.0, "max_artifact_bytes": 8 * 1024**3},
    )

    class BudgetStub:
        cpu_seconds = 1.0

        def __init__(self) -> None:
            self.polls = 0
            self.checkpoints: list[str] = []

        def should_stop(self) -> bool:
            self.polls += 1
            return self.polls == stop_poll

        def checkpoint(self, event: str) -> None:
            self.checkpoints.append(event)

    budget = BudgetStub()
    result = campaign._finalize_campaign(campaign_stub, budget)
    assert result == {
        "status": "incomplete_execution",
        "reason": "operator_or_resource_stop",
    }
    assert budget.checkpoints == ["campaign_interrupted"]
    assert not (tmp_path / "manifest.json").exists()


def test_finalization_preserves_manifest_inventory_when_execution_is_active(
    tmp_path: Path,
) -> None:
    retained = tmp_path / "retained.json"
    retained.write_text("{}\n")
    campaign_stub: Any = SimpleNamespace(
        root=tmp_path,
        source_revision="1" * 40,
        design_digest="2" * 64,
        geometry={"sha256": "3" * 64},
        tasks={"sha256": "4" * 64},
        design={"max_cpu_seconds": 86_400.0, "max_artifact_bytes": 8 * 1024**3},
    )

    class BudgetStub:
        cpu_seconds = 1.0

        @staticmethod
        def should_stop() -> bool:
            return False

        @staticmethod
        def checkpoint(_event: str) -> None:
            raise AssertionError(
                "active finalization must not checkpoint an interruption"
            )

    result = campaign._finalize_campaign(campaign_stub, BudgetStub())
    assert result["status"] == "complete"
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["n_files"] == 1
    assert manifest["files"] == [
        {
            "path": retained.name,
            "byte_count": retained.stat().st_size,
            "sha256": sha256_file(retained),
        }
    ]


def test_resource_run_interruption_settles_and_can_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_stub = _resource_campaign(tmp_path)

    def interrupted(*_args: Any, **_kwargs: Any) -> None:
        raise InterruptedError("fixture stop")

    monkeypatch.setattr(campaign, "_calibrate", interrupted)
    result = campaign.run_population_campaign(
        campaign_stub,
        on_progress=lambda _record: None,
        stop_requested=lambda: False,
    )
    assert result == {
        "status": "incomplete_execution",
        "reason": "operator_or_resource_stop",
    }
    records = [
        json.loads(line)
        for line in (tmp_path / "resources.jsonl").read_text().splitlines()
    ]
    assert [record["run_state"] for record in records] == [
        "started",
        "active",
        "settled",
    ]
    first_run = records[0]["run_id"]
    assert {record["run_id"] for record in records} == {first_run}
    assert records[0]["run_base_cpu_seconds"] == 2.0
    assert records[0]["run_authorized_cpu_seconds"] == 98.0

    resumed = campaign._Budget(campaign_stub, stop_requested=lambda: False)
    assert resumed.run_id != first_run
    resumed.settle("fixture_cleanup")


def test_resource_run_hard_orphan_fails_closed_without_append(tmp_path: Path) -> None:
    campaign_stub = _resource_campaign(tmp_path)
    active = campaign._Budget(campaign_stub, stop_requested=lambda: False)
    active.checkpoint("fixture_active")
    path = tmp_path / "resources.jsonl"
    before = path.read_bytes()
    last = json.loads(before.splitlines()[-1])
    active._release_resource_lock()

    with pytest.raises(campaign.UnknownPopulationCpuUsage) as caught:
        campaign._Budget(campaign_stub, stop_requested=lambda: False)
    assert caught.value.run_id == active.run_id
    assert caught.value.last_known_cpu_seconds == last["total_cpu_seconds"]
    assert caught.value.last_known_remaining_cpu_seconds == pytest.approx(
        100.0 - last["total_cpu_seconds"]
    )
    assert path.read_bytes() == before


def test_resource_run_exception_is_settled_before_reraise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_stub = _resource_campaign(tmp_path)

    def failed(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("fixture failure")

    monkeypatch.setattr(campaign, "_calibrate", failed)
    with pytest.raises(RuntimeError, match="fixture failure"):
        campaign.run_population_campaign(
            campaign_stub,
            on_progress=lambda _record: None,
            stop_requested=lambda: False,
        )
    records = [
        json.loads(line)
        for line in (tmp_path / "resources.jsonl").read_text().splitlines()
    ]
    assert records[-1]["run_state"] == "settled"
    assert records[-1]["event"] == "run_settled_exception"
    resumed = campaign._Budget(campaign_stub, stop_requested=lambda: False)
    resumed.settle("fixture_cleanup")


def test_completion_boundary_is_inventoried_without_post_manifest_write(
    tmp_path: Path,
) -> None:
    campaign_stub = _resource_campaign(tmp_path)
    (tmp_path / "retained.json").write_text("{}\n")
    budget = campaign._Budget(campaign_stub, stop_requested=lambda: False)
    budget.completion_boundary()
    result = campaign._finalize_campaign(campaign_stub, budget)
    assert result["status"] == "complete"

    resource_path = tmp_path / "resources.jsonl"
    before = resource_path.read_bytes()
    final_record = json.loads(before.splitlines()[-1])
    assert final_record["run_state"] == "completion_boundary"
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert "resources.jsonl" in {record["path"] for record in manifest["files"]}
    with pytest.raises(campaign.PopulationCampaignError, match="immutable"):
        budget.settle("must_not_append")
    assert resource_path.read_bytes() == before
    budget.finish_completed()


def test_finalization_exception_after_manifest_releases_resource_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign_stub = _resource_campaign(tmp_path)
    budget = campaign._Budget(campaign_stub, stop_requested=lambda: False)

    def failed_after_manifest(_campaign: Any, _budget: Any) -> None:
        (tmp_path / "manifest.json").write_text("{}\n")
        raise RuntimeError("fixture post-link failure")

    monkeypatch.setattr(campaign, "_finalize_campaign", failed_after_manifest)
    with pytest.raises(RuntimeError, match="post-link"):
        campaign._finish_population_campaign(campaign_stub, budget)
    descriptor = campaign._acquire_resource_lock(tmp_path / "resources.jsonl")
    os.close(descriptor)


def test_empty_resource_log_is_safe_before_any_durable_start(tmp_path: Path) -> None:
    campaign_stub = _resource_campaign(tmp_path)
    (tmp_path / "resources.jsonl").write_bytes(b"")
    budget = campaign._Budget(campaign_stub, stop_requested=lambda: False)
    budget.settle("fixture_cleanup")
    records = (tmp_path / "resources.jsonl").read_text().splitlines()
    assert [json.loads(line)["run_state"] for line in records] == [
        "started",
        "settled",
    ]


def test_torn_resource_log_reports_unknown_cpu_without_append(tmp_path: Path) -> None:
    campaign_stub = _resource_campaign(tmp_path)
    path = tmp_path / "resources.jsonl"
    path.write_bytes(b'{"partial":')
    before = path.read_bytes()
    with pytest.raises(campaign.UnknownPopulationCpuUsage) as caught:
        campaign._Budget(campaign_stub, stop_requested=lambda: False)
    assert caught.value.run_id == "torn_resource_log"
    assert caught.value.last_known_cpu_seconds == 2.0
    assert path.read_bytes() == before


def test_resource_run_lock_rejects_a_second_process_before_append(
    tmp_path: Path,
) -> None:
    campaign_stub = _resource_campaign(tmp_path)
    active = campaign._Budget(campaign_stub, stop_requested=lambda: False)
    path = tmp_path / "resources.jsonl"
    before = path.read_bytes()
    source_root = Path(campaign.__file__).resolve().parents[3]
    script = """
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, sys.argv[2])
from inequality_mechanisms.experiments.v4.population_campaign import (
    PopulationCampaignError,
    _Budget,
)

root = Path(sys.argv[1])
stub = SimpleNamespace(
    root=root,
    source_revision="1" * 40,
    geometry_cpu_seconds=2.0,
    design={"max_cpu_seconds": 100.0, "max_artifact_bytes": 8 * 1024**3},
)
try:
    _Budget(stub, stop_requested=lambda: False)
except PopulationCampaignError as exc:
    print(str(exc))
else:
    print("unexpected_second_writer")
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path), str(source_root)],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == "another population resource run is already active"
    assert path.read_bytes() == before
    active.settle("fixture_cleanup")


@pytest.mark.parametrize(
    ("stop_poll", "expected_views"),
    [(1, 0), (2, 0), (4, 1), (6, 3)],
)
def test_view_publication_honors_cooperative_stop_at_safe_boundaries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stop_poll: int,
    expected_views: int,
) -> None:
    campaign_stub: Any = SimpleNamespace(root=tmp_path, geometry={"pairs": []})

    class BudgetStub:
        def __init__(self) -> None:
            self.polls = 0

        def should_stop(self) -> bool:
            self.polls += 1
            return self.polls == stop_poll

    monkeypatch.setattr(campaign, "render_population_readout", lambda *_args: "html")
    monkeypatch.setattr(campaign, "plot_population_effects", lambda *_args: b"effects")
    monkeypatch.setattr(
        campaign, "plot_population_descriptors", lambda *_args: b"descriptors"
    )
    with pytest.raises(InterruptedError, match="population views"):
        campaign._publish_population_views(
            campaign_stub,
            BudgetStub(),
            {},
            {},
            {},
        )
    views = {
        "index.html",
        "population_effects.png",
        "population_descriptors.png",
    }
    assert len({path.name for path in tmp_path.iterdir()} & views) == expected_views
    assert not (tmp_path / "manifest.json").exists()
