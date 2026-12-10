"""Check outer campaign disposition and deliberate pilot interruption."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4 import population_campaign as campaign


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
