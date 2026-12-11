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
        prior_attempt_total_cpu_seconds=None,
        geometry={"sha256": "3" * 64},
        tasks={"sha256": "4" * 64},
        ram_capacity_bytes=8 * 1024**3,
        design={
            "max_cpu_seconds": 100.0,
            "max_artifact_bytes": 8 * 1024**3,
            "max_ram_fraction": 0.5,
        },
    )


def _resource_records(tmp_path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in (tmp_path / "resources.jsonl").read_text().splitlines()
    ]


def test_corrective_run_carries_the_settled_cpu_charge_once(tmp_path: Path) -> None:
    campaign_stub = _resource_campaign(tmp_path)
    campaign_stub.prior_attempt_total_cpu_seconds = 14.0
    budget = campaign._Budget(campaign_stub, stop_requested=lambda: False)
    budget.settle("fixture_settled")
    start, settled = _resource_records(tmp_path)
    assert start["run_base_cpu_seconds"] == 14.0
    assert start["run_authorized_cpu_seconds"] == 86.0
    assert settled["total_cpu_seconds"] >= 14.0


def _write_resource_records(tmp_path: Path, records: list[dict[str, Any]]) -> None:
    (tmp_path / "resources.jsonl").write_text(
        "".join(json.dumps(record, separators=(",", ":")) + "\n" for record in records)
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
        ram_capacity_bytes=8 * 1024**3,
        design={
            "max_cpu_seconds": 86_400.0,
            "max_artifact_bytes": 8 * 1024**3,
            "max_ram_fraction": 0.5,
        },
    )

    class BudgetStub:
        cpu_seconds = 1.0
        wall_seconds = 1.0
        peak_rss_bytes = 1
        completion_boundary_record = {
            "run_id": "a" * 32,
            "event": "run_completion_boundary",
            "total_cpu_seconds": 1.0,
            "total_wall_seconds": 1.0,
            "peak_rss_bytes": 1,
        }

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
        ram_capacity_bytes=8 * 1024**3,
        design={
            "max_cpu_seconds": 86_400.0,
            "max_artifact_bytes": 8 * 1024**3,
            "max_ram_fraction": 0.5,
        },
    )

    class BudgetStub:
        cpu_seconds = 1.0
        wall_seconds = 1.0
        peak_rss_bytes = 1
        completion_boundary_record = {
            "run_id": "a" * 32,
            "event": "run_completion_boundary",
            "total_cpu_seconds": 1.0,
            "total_wall_seconds": 1.0,
            "peak_rss_bytes": 1,
        }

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
    records = _resource_records(tmp_path)
    assert [record["run_state"] for record in records] == [
        "started",
        "active",
        "settled",
    ]
    first_run = records[0]["run_id"]
    assert {record["run_id"] for record in records} == {first_run}
    assert records[0]["run_base_cpu_seconds"] == 2.0
    assert records[0]["run_authorized_cpu_seconds"] == 98.0
    history = campaign.read_population_resource_history(
        campaign_stub, require_completion_boundary=False
    )
    assert history.active_run_id is None
    assert history.terminal_state == "settled"
    assert history.total_cpu_seconds == records[-1]["total_cpu_seconds"]
    assert history.total_wall_seconds == records[-1]["total_wall_seconds"]
    assert history.peak_rss_bytes == records[-1]["peak_rss_bytes"]

    resumed = campaign._Budget(campaign_stub, stop_requested=lambda: False)
    assert resumed.run_id != first_run
    resumed_start = _resource_records(tmp_path)[-1]
    assert resumed_start["run_base_cpu_seconds"] == history.total_cpu_seconds
    resumed.settle("fixture_cleanup")
    resumed_history = campaign.read_population_resource_history(
        campaign_stub, require_completion_boundary=False
    )
    assert resumed_history.total_cpu_seconds >= history.total_cpu_seconds
    assert resumed_history.total_wall_seconds >= history.total_wall_seconds
    assert resumed_history.peak_rss_bytes >= history.peak_rss_bytes


@pytest.mark.parametrize(
    "mutation",
    [
        "wrong_source",
        "wrong_campaign",
        "extra_field",
        "cpu_nan",
        "cpu_overflow",
        "wall_nan",
        "rss_bool",
        "cpu_regression",
        "wall_regression",
        "rss_regression",
        "wrong_run",
        "bad_state",
        "settled_phase",
        "wrong_start_base",
        "boolean_start_base",
        "boolean_start_authorized",
    ],
)
def test_resource_history_rejects_identity_schema_and_usage_mutations_without_write(
    tmp_path: Path, mutation: str
) -> None:
    campaign_stub = _resource_campaign(tmp_path)
    if mutation == "boolean_start_base":
        campaign_stub.geometry_cpu_seconds = 1.0
    elif mutation == "boolean_start_authorized":
        campaign_stub.design["max_cpu_seconds"] = 3.0
    budget = campaign._Budget(campaign_stub, stop_requested=lambda: False)
    budget.checkpoint("fixture_active")
    budget.settle("fixture_settled")
    records = _resource_records(tmp_path)
    if mutation == "wrong_source":
        records[1]["source_revision"] = "0" * 40
    elif mutation == "wrong_campaign":
        records[1]["campaign_id"] = "wrong_campaign"
    elif mutation == "extra_field":
        records[1]["unexpected"] = 0
    elif mutation == "cpu_nan":
        records[1]["total_cpu_seconds"] = float("nan")
    elif mutation == "cpu_overflow":
        records[1]["total_cpu_seconds"] = 10**400
    elif mutation == "wall_nan":
        records[1]["total_wall_seconds"] = float("nan")
    elif mutation == "rss_bool":
        records[1]["peak_rss_bytes"] = True
    elif mutation == "cpu_regression":
        records[0]["total_cpu_seconds"] = 3.0
        records[1]["total_cpu_seconds"] = 2.5
    elif mutation == "wall_regression":
        records[0]["total_wall_seconds"] = 1.0
        records[1]["total_wall_seconds"] = 0.5
    elif mutation == "rss_regression":
        records[0]["peak_rss_bytes"] = 10
        records[1]["peak_rss_bytes"] = 9
    elif mutation == "wrong_run":
        records[1]["run_id"] = "f" * 32
    elif mutation == "bad_state":
        records[1]["run_state"] = "unknown"
    elif mutation == "settled_phase":
        records[-1]["phase"] = {}
    elif mutation == "wrong_start_base":
        records[0]["run_base_cpu_seconds"] = 3.0
    elif mutation == "boolean_start_base":
        records[0]["run_base_cpu_seconds"] = True
    elif mutation == "boolean_start_authorized":
        records[0]["run_authorized_cpu_seconds"] = True
    else:  # pragma: no cover - parametrization is closed above
        raise AssertionError(mutation)
    _write_resource_records(tmp_path, records)
    path = tmp_path / "resources.jsonl"
    before = path.read_bytes()

    with pytest.raises(campaign.PopulationCampaignError):
        campaign.read_population_resource_history(
            campaign_stub, require_completion_boundary=False
        )
    assert path.read_bytes() == before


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
    with pytest.raises(campaign.UnknownPopulationCpuUsage):
        campaign.read_population_resource_history(
            campaign_stub, require_completion_boundary=False
        )
    result = campaign._finalize_campaign(campaign_stub, budget)
    assert result["status"] == "complete"

    resource_path = tmp_path / "resources.jsonl"
    before = resource_path.read_bytes()
    final_record = json.loads(before.splitlines()[-1])
    assert final_record["run_state"] == "completion_boundary"
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    history = campaign.verify_completed_population_resources(campaign_stub, manifest)
    assert history.terminal_state == "completion_boundary"
    assert history.terminal_event == "run_completion_boundary"
    assert history.active_run_id == final_record["run_id"]
    assert manifest["resource_completion_boundary"] == {
        "run_id": history.active_run_id,
        "event": history.terminal_event,
        "total_cpu_seconds": history.total_cpu_seconds,
        "total_wall_seconds": history.total_wall_seconds,
        "peak_rss_bytes": history.peak_rss_bytes,
    }
    assert manifest["total_cpu_seconds"] >= history.total_cpu_seconds
    assert manifest["total_wall_seconds"] >= history.total_wall_seconds
    assert manifest["peak_rss_bytes"] >= history.peak_rss_bytes
    assert "resources.jsonl" in {record["path"] for record in manifest["files"]}
    with pytest.raises(campaign.PopulationCampaignError, match="immutable"):
        budget.settle("must_not_append")
    assert resource_path.read_bytes() == before
    budget.finish_completed()


@pytest.mark.parametrize(
    "mutation",
    [
        "wrong_source",
        "boundary_extra",
        "boundary_run",
        "boundary_event",
        "boundary_cpu",
        "boundary_cpu_bool",
        "boundary_wall",
        "boundary_wall_nan",
        "boundary_rss",
        "boundary_rss_bool",
        "total_cpu_nan",
        "total_cpu_precedes_boundary",
        "total_wall_precedes_boundary",
        "peak_rss_bool",
        "peak_rss_precedes_boundary",
        "peak_rss_over_limit",
    ],
)
def test_completed_resource_manifest_reconciliation_rejects_mutations(
    tmp_path: Path, mutation: str
) -> None:
    campaign_stub = _resource_campaign(tmp_path)
    (tmp_path / "retained.json").write_text("{}\n")
    budget = campaign._Budget(campaign_stub, stop_requested=lambda: False)
    budget.completion_boundary()
    assert campaign._finalize_campaign(campaign_stub, budget)["status"] == "complete"
    budget.finish_completed()
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    if mutation == "wrong_source":
        manifest["source_revision"] = "0" * 40
    elif mutation == "boundary_extra":
        manifest["resource_completion_boundary"]["unexpected"] = 0
    elif mutation == "boundary_run":
        manifest["resource_completion_boundary"]["run_id"] = "f" * 32
    elif mutation == "boundary_event":
        manifest["resource_completion_boundary"]["event"] = "wrong"
    elif mutation == "boundary_cpu":
        manifest["resource_completion_boundary"]["total_cpu_seconds"] += 1.0
    elif mutation == "boundary_cpu_bool":
        manifest["resource_completion_boundary"]["total_cpu_seconds"] = True
    elif mutation == "boundary_wall":
        manifest["resource_completion_boundary"]["total_wall_seconds"] += 1.0
    elif mutation == "boundary_wall_nan":
        manifest["resource_completion_boundary"]["total_wall_seconds"] = float("nan")
    elif mutation == "boundary_rss":
        manifest["resource_completion_boundary"]["peak_rss_bytes"] += 1
    elif mutation == "boundary_rss_bool":
        manifest["resource_completion_boundary"]["peak_rss_bytes"] = True
    elif mutation == "total_cpu_nan":
        manifest["total_cpu_seconds"] = float("nan")
    elif mutation == "total_cpu_precedes_boundary":
        manifest["total_cpu_seconds"] = 0.0
    elif mutation == "total_wall_precedes_boundary":
        manifest["total_wall_seconds"] = 0.0
    elif mutation == "peak_rss_bool":
        manifest["peak_rss_bytes"] = True
    elif mutation == "peak_rss_precedes_boundary":
        manifest["peak_rss_bytes"] = 0
    elif mutation == "peak_rss_over_limit":
        manifest["peak_rss_bytes"] = 4 * 1024**3 + 1
    else:  # pragma: no cover - parametrization is closed above
        raise AssertionError(mutation)

    with pytest.raises(campaign.PopulationCampaignError):
        campaign.verify_completed_population_resources(campaign_stub, manifest)


def test_final_resource_reader_rejects_settled_torn_and_post_boundary_journals(
    tmp_path: Path,
) -> None:
    settled_root = tmp_path / "settled"
    settled_root.mkdir()
    settled_campaign = _resource_campaign(settled_root)
    settled = campaign._Budget(settled_campaign, stop_requested=lambda: False)
    settled.settle("fixture_settled")
    with pytest.raises(campaign.PopulationCampaignError, match="terminal"):
        campaign.read_population_resource_history(
            settled_campaign, require_completion_boundary=True
        )

    torn_root = tmp_path / "torn"
    torn_root.mkdir()
    torn_campaign = _resource_campaign(torn_root)
    torn = campaign._Budget(torn_campaign, stop_requested=lambda: False)
    torn.completion_boundary()
    torn._release_resource_lock()
    torn_path = torn_root / "resources.jsonl"
    torn_path.write_bytes(torn_path.read_bytes() + b'{"partial":')
    with pytest.raises(campaign.PopulationCampaignError, match="terminal"):
        campaign.read_population_resource_history(
            torn_campaign, require_completion_boundary=True
        )

    duplicate_root = tmp_path / "duplicate"
    duplicate_root.mkdir()
    duplicate_campaign = _resource_campaign(duplicate_root)
    duplicate = campaign._Budget(duplicate_campaign, stop_requested=lambda: False)
    duplicate.completion_boundary()
    duplicate._release_resource_lock()
    duplicate_records = _resource_records(duplicate_root)
    duplicate_records.append(dict(duplicate_records[-1]))
    _write_resource_records(duplicate_root, duplicate_records)
    with pytest.raises(campaign.PopulationCampaignError, match="boundary"):
        campaign.read_population_resource_history(
            duplicate_campaign, require_completion_boundary=True
        )

    resumed_root = tmp_path / "resumed"
    resumed_root.mkdir()
    resumed_campaign = _resource_campaign(resumed_root)
    resumed = campaign._Budget(resumed_campaign, stop_requested=lambda: False)
    resumed.completion_boundary()
    resumed.checkpoint("finalize_interrupted")
    with pytest.raises(campaign.PopulationCampaignError, match="terminal"):
        campaign.read_population_resource_history(
            resumed_campaign, require_completion_boundary=True
        )
    resumed.settle("run_settled_finalize_incomplete")
    next_run = campaign._Budget(resumed_campaign, stop_requested=lambda: False)
    next_run.settle("fixture_cleanup")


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
    prior_attempt_total_cpu_seconds=None,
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
