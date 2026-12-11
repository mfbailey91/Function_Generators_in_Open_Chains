"""Heldout evidence cannot precede its authenticated production freezes."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from inequality_mechanisms.experiments.v4 import population_campaign_runtime as runtime
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationAllocation,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    NUMERICAL_COLUMNS,
    PopulationPhase,
    freeze_numerical_choice,
    population_campaign_design,
    population_digest,
    post_calibration_phases,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PopulationPhaseLimits,
)


def _comparison(column: str) -> dict[str, Any]:
    return {"column": column, "passes": True, "counts": {}}


def _store_report(
    campaign: runtime.PopulationCampaign, filename: str, payload: dict[str, Any]
) -> None:
    runtime.publish_population_json(
        campaign.root / filename,
        {
            "design_digest": campaign.design_digest,
            "payload": payload,
            "sha256": population_digest(payload),
        },
    )


def _fixture_campaign(
    tmp_path: Path,
) -> tuple[
    runtime.PopulationCampaign,
    dict[str, Any],
    tuple[PopulationPhase, PopulationPhase, PopulationPhase, PopulationPhase],
]:
    root = tmp_path.resolve()
    (root / "phases").mkdir()
    (root / "phase_controls").mkdir()
    design = population_campaign_design(
        task_bank_digest="1" * 64,
        geometry_bank_digest="2" * 64,
        integrated_config={
            "edge_n_samples": 32,
            "tracking_dt": 0.01,
            "flow_dt": 0.01,
        },
    )
    coarse = {name: _comparison(name) for name in NUMERICAL_COLUMNS}
    choice = freeze_numerical_choice(design, coarse_to_middle=coarse, middle_to_fine={})
    allocation = PopulationAllocation(
        {
            "calibration": (),
            "pilot": (),
            "production": (),
            "heldout": (),
            "unused": (),
        },
        {},
        ("heldout_fixture_0",),
    )
    campaign = runtime.PopulationCampaign(
        root=root,
        source_revision="a" * 40,
        design=design,
        environment={"fixture": True},
        geometry={"sha256": "2" * 64},
        tasks={"sha256": "1" * 64},
        allocation=allocation,
        geometry_cpu_seconds=1.0,
        ram_capacity_bytes=8 * 1024**3,
    )
    phases = post_calibration_phases(design, choice)
    return campaign, choice, phases


def _limits() -> PopulationPhaseLimits:
    return PopulationPhaseLimits(
        max_phase_bytes=1_000_000,
        max_pair_bytes=100_000,
        max_blob_bytes=10_000,
        max_cell_blob_bytes=20_000,
        max_cpu_seconds=100.0,
        max_rss_bytes=1_000_000,
    )


def _publish_phase_control(
    campaign: runtime.PopulationCampaign,
    phase: PopulationPhase,
    *,
    config_digest: str,
) -> None:
    _, path, settings = campaign._phase_control(phase, config_digest=config_digest)
    runtime.publish_population_json(path, {**settings, "limits": asdict(_limits())})
    campaign.phase_directory(phase).mkdir()


def _install_phase_fakes(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[tuple[str, bool]], dict[str, dict[str, Any]]]:
    phase_runs: list[tuple[str, bool]] = []
    manifests: dict[str, dict[str, Any]] = {}

    monkeypatch.setattr(
        runtime.PopulationCampaign,
        "cells",
        lambda _campaign, _phase: iter(()),
    )
    monkeypatch.setattr(
        runtime.PopulationCampaign,
        "_evaluator",
        lambda _campaign, _phase, *, config_digest: SimpleNamespace(
            evaluate=lambda _cell: None,
            validate=lambda _cell, _outcome, _blobs: None,
            config_digest=config_digest,
        ),
    )

    def verify_inventory(
        _root: Path, *, identity: Any, cells: Any, limits: Any
    ) -> dict[str, Any]:
        del cells, limits
        return manifests.setdefault(
            identity.phase_id,
            {
                "schema_version": "fixture.phase_manifest.v1",
                "phase_id": identity.phase_id,
                "scientific_digest": identity.digest,
            },
        )

    def run_phase(root: Path, **kwargs: Any) -> dict[str, Any]:
        root.mkdir(exist_ok=kwargs["resume"])
        phase_runs.append((root.name, bool(kwargs["resume"])))
        return {
            "status": "incomplete_execution",
            "reason": "controlled_shutdown",
            "progress": None,
        }

    monkeypatch.setattr(runtime, "verify_population_phase_inventory", verify_inventory)
    monkeypatch.setattr(runtime, "run_population_phase", run_phase)
    return phase_runs, manifests


def _freeze_production(
    campaign: runtime.PopulationCampaign,
    choice: dict[str, Any],
    production: PopulationPhase,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[dict[str, Any], dict[str, Any]]:
    _store_report(campaign, "calibration.json", choice)
    _publish_phase_control(campaign, production, config_digest=str(choice["sha256"]))
    claim = {
        "bank_id": "neutral",
        "metric_id": "planning_actuator_travel",
        "policy_id": "dijkstra",
    }
    production_analysis = {"estimands": [claim]}
    descriptor_freeze = {
        "heldout_access_status": "not_opened_during_model_freeze",
        "claim_list_sha256": "3" * 64,
    }
    _store_report(campaign, "production_analysis.json", production_analysis)
    _store_report(campaign, "descriptor_freeze.json", descriptor_freeze)

    def verify_freeze(
        freeze: Any,
        *,
        production_reports: Any,
        population_bank: Any,
        source_identity: Any,
        claim_identities: Any,
    ) -> dict[str, int]:
        assert freeze == descriptor_freeze
        assert production_reports == production_analysis["estimands"]
        assert population_bank is campaign.geometry
        assert source_identity["config_digest"] == choice["sha256"]
        assert claim_identities == [["neutral", "planning_actuator_travel", "dijkstra"]]
        return {"n_claims": 1, "n_production_pairs": 128, "n_available_models": 1}

    monkeypatch.setattr(
        runtime, "verify_population_descriptor_model_freeze", verify_freeze
    )
    return production_analysis, descriptor_freeze


def _run_phase(
    campaign: runtime.PopulationCampaign,
    phase: PopulationPhase,
    *,
    config_digest: str,
) -> dict[str, Any]:
    return campaign.run_phase(
        phase,
        config_digest=config_digest,
        remaining_cpu_seconds=100.0,
        remaining_artifact_bytes=1_000_000,
        on_progress=lambda _progress: None,
        stop_requested=lambda: False,
    )


def test_heldout_rejects_missing_freeze_before_any_phase_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign, choice, (_, _production, heldout, _refinement) = _fixture_campaign(
        tmp_path
    )
    _store_report(campaign, "calibration.json", choice)
    phase_runs, _ = _install_phase_fakes(monkeypatch)

    with pytest.raises(runtime.PopulationCampaignError, match="predecessor gate"):
        _run_phase(campaign, heldout, config_digest=str(choice["sha256"]))

    assert phase_runs == []
    assert not (campaign.root / "phase_controls/heldout.json").exists()
    assert not campaign.phase_directory(heldout).exists()


def test_preexisting_unauthenticated_heldout_artifact_is_preserved_and_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign, choice, (_, _production, heldout, _refinement) = _fixture_campaign(
        tmp_path
    )
    _store_report(campaign, "calibration.json", choice)
    phase_runs, _ = _install_phase_fakes(monkeypatch)
    directory = campaign.phase_directory(heldout)
    directory.mkdir()
    witness = directory / "early-outcome.json"
    witness.write_text("early\n", encoding="utf-8")

    with pytest.raises(
        runtime.PopulationCampaignError,
        match="pre-existing confirmation artifacts",
    ):
        _run_phase(campaign, heldout, config_digest=str(choice["sha256"]))

    assert phase_runs == []
    assert witness.read_text(encoding="utf-8") == "early\n"
    assert not (campaign.root / "phase_controls/heldout.json").exists()


def test_heldout_control_binds_production_freeze_and_allows_exact_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign, choice, (_, production, heldout, _refinement) = _fixture_campaign(
        tmp_path
    )
    phase_runs, manifests = _install_phase_fakes(monkeypatch)
    _, descriptor_freeze = _freeze_production(campaign, choice, production, monkeypatch)

    for _ in range(2):
        result = _run_phase(campaign, heldout, config_digest=str(choice["sha256"]))
        assert result["status"] == "incomplete_execution"

    assert phase_runs == [("heldout", False), ("heldout", True)]
    control = runtime.read_population_json(
        campaign.root / "phase_controls/heldout.json"
    )
    gate = control["predecessor_gate"]
    assert gate["gate_id"] == "production_frozen_before_heldout.v1"
    assert gate["descriptor_freeze_sha256"] == population_digest(descriptor_freeze)
    assert gate["claim_list_sha256"] == descriptor_freeze["claim_list_sha256"]
    manifests["production"]["scientific_digest"] = "changed-after-freeze"
    with pytest.raises(runtime.PopulationCampaignError, match="predecessor gate"):
        _run_phase(campaign, heldout, config_digest=str(choice["sha256"]))
    assert phase_runs == [("heldout", False), ("heldout", True)]


def test_refinement_requires_confirmation_then_allows_exact_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign, choice, (_, production, heldout, refinement) = _fixture_campaign(tmp_path)
    phase_runs, manifests = _install_phase_fakes(monkeypatch)
    _freeze_production(campaign, choice, production, monkeypatch)
    _run_phase(campaign, heldout, config_digest=str(choice["sha256"]))

    with pytest.raises(runtime.PopulationCampaignError, match="predecessor gate"):
        _run_phase(campaign, refinement, config_digest=str(choice["sha256"]))
    assert not (campaign.root / "phase_controls/heldout_refinement.json").exists()
    assert not campaign.phase_directory(refinement).exists()

    heldout_analysis = {
        "estimands": [
            {
                "bank_id": "neutral",
                "metric_id": "planning_actuator_travel",
                "policy_id": "dijkstra",
            }
        ]
    }
    confirmation = {"schema_version": "fixture.confirmation.v1", "n_claims": 1}
    _store_report(campaign, "heldout_analysis.json", heldout_analysis)
    _store_report(campaign, "confirmation.json", confirmation)

    def evaluate_confirmation(
        _freeze: Any,
        reports: Any,
        *,
        population_bank: Any,
        source_identity: Any,
    ) -> dict[str, Any]:
        assert reports == heldout_analysis["estimands"]
        assert population_bank is campaign.geometry
        assert source_identity["config_digest"] == choice["sha256"]
        return confirmation

    monkeypatch.setattr(
        runtime,
        "evaluate_population_descriptor_confirmation",
        evaluate_confirmation,
    )
    for _ in range(2):
        result = _run_phase(campaign, refinement, config_digest=str(choice["sha256"]))
        assert result["status"] == "incomplete_execution"

    assert phase_runs == [
        ("heldout", False),
        ("heldout_refinement", False),
        ("heldout_refinement", True),
    ]
    control = runtime.read_population_json(
        campaign.root / "phase_controls/heldout_refinement.json"
    )
    gate = control["predecessor_gate"]
    assert gate["gate_id"] == "heldout_confirmed_before_refinement.v1"
    assert gate["confirmation_sha256"] == population_digest(confirmation)
    manifests["heldout"]["scientific_digest"] = "changed-after-confirmation"
    with pytest.raises(runtime.PopulationCampaignError, match="predecessor gate"):
        _run_phase(campaign, refinement, config_digest=str(choice["sha256"]))
    assert phase_runs == [
        ("heldout", False),
        ("heldout_refinement", False),
        ("heldout_refinement", True),
    ]


def test_first_descriptor_freeze_rejects_prior_confirmation_artifacts(
    tmp_path: Path,
) -> None:
    campaign, _choice, (_, _production, heldout, refinement) = _fixture_campaign(
        tmp_path
    )
    campaign.phase_directory(refinement).mkdir()
    with pytest.raises(
        runtime.PopulationCampaignError,
        match="before the production model freeze",
    ):
        campaign.assert_confirmation_unopened(heldout, refinement)
