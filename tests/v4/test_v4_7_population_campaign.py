"""Check outer campaign disposition and deliberate pilot interruption."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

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
