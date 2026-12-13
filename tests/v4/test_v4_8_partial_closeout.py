"""Forward preparation for an explicitly incomplete, disjoint V4.8 review."""

from __future__ import annotations

import copy
import gzip
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.analysis.v4.evidence_claim_contract import (
    PREREQUISITE_PROFILES,
)
from inequality_mechanisms.audits.v4_4_artifact import inventory_digest
from inequality_mechanisms.audits.v4_production_guard import (
    CampaignInputs,
    ProductionIdentity,
)
from inequality_mechanisms.experiments.v4 import trade_space_closeout as closeout
from inequality_mechanisms.experiments.v4 import trade_space_sources as sources


def _mission() -> dict[str, Any]:
    roots: dict[str, list[str]] = {}
    for profile in PREREQUISITE_PROFILES:
        roots.setdefault(profile.stage_id, []).append(profile.registered_root)
    roots["V4.8"] = [closeout.REGISTERED_CLOSEOUT_ROOT]
    return {
        "stages": [
            {"id": stage_id, "result_roots": stage_roots}
            for stage_id, stage_roots in roots.items()
        ]
    }


def _partial_dependencies() -> tuple[
    dict[str, Any], dict[str, Any], list[dict[str, str]], dict[str, Any]
]:
    mission = _mission()
    progress = {
        "stages": {
            stage: {
                "state": (
                    "incomplete_execution" if stage == "V4.7" else "internally_complete"
                )
            }
            for stage in ("V4.4", "V4.5", "V4.6", "V4.7")
        }
    }
    records = [
        {"evidence_id": profile.evidence_id}
        for profile in PREREQUISITE_PROFILES
        if profile.stage_id != "V4.7"
    ]
    evidence = []
    for profile in PREREQUISITE_PROFILES:
        complete = profile.stage_id != "V4.7"
        evidence.append(
            {
                "evidence_id": profile.evidence_id,
                "stage_id": profile.stage_id,
                "evidence_class": (
                    profile.evidence_class if complete else "proposed_unavailable"
                ),
                "completion_status": (
                    "verified_complete" if complete else "incomplete_execution"
                ),
                "claim_eligibility": (
                    profile.complete_claim_eligibility if complete else "none"
                ),
            }
        )
    return mission, progress, records, {"evidence": evidence}


def test_partial_gate_requires_terminal_incomplete_v47_and_complete_predecessors() -> (
    None
):
    mission, progress, records, inventory = _partial_dependencies()
    closeout._require_partial_predecessors(mission, progress, records, inventory)
    with pytest.raises(closeout.TradeSpaceCloseoutArtifactError, match="V4.4–V4.7"):
        closeout._required_predecessors(mission, progress)

    for state in ("not_started", "in_progress", "internally_complete", "blocked"):
        changed = copy.deepcopy(progress)
        changed["stages"]["V4.7"]["state"] = state
        with pytest.raises(
            closeout.TradeSpaceCloseoutArtifactError, match="terminal-incomplete"
        ):
            closeout._require_partial_predecessors(mission, changed, records, inventory)

    unverified = copy.deepcopy(inventory)
    row = next(item for item in unverified["evidence"] if item["stage_id"] == "V4.6")
    row["completion_status"] = "incomplete_execution"
    with pytest.raises(
        closeout.TradeSpaceCloseoutArtifactError, match="unverified deterministic"
    ):
        closeout._require_partial_predecessors(mission, progress, records, unverified)

    promoted = copy.deepcopy(inventory)
    population = next(
        item for item in promoted["evidence"] if item["stage_id"] == "V4.7"
    )
    population.update(
        evidence_class="population_confirmation",
        completion_status="verified_complete",
        claim_eligibility="population_confirmation",
    )
    with pytest.raises(
        closeout.TradeSpaceCloseoutArtifactError, match="may not promote"
    ):
        closeout._require_partial_predecessors(mission, progress, records, promoted)


def test_deterministic_declarations_do_not_read_v47(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integrated = {
        "stage_id": "V4.6",
        "completion_status": "verified_complete",
        "claim_eligibility": "deterministic_context",
        "evidence_role": "integrated_study",
        "evidence_id": "integrated",
        "registered_root": "results/v4_review/integrated",
    }
    population = {
        "stage_id": "V4.7",
        "completion_status": "incomplete_execution",
        "claim_eligibility": "none",
        "evidence_role": "paired_population_and_confirmation",
        "evidence_id": "population",
        "registered_root": "results/v4_review/population",
    }

    def retained(_repo: Path, evidence: dict[str, Any], path: str) -> dict[str, Any]:
        assert evidence["stage_id"] == "V4.6"
        assert path in {"summaries/neutral.json", "summaries/application.json"}
        return {
            "policies": [
                {
                    "column_id": "planning",
                    "policy_id": "dijkstra",
                }
            ]
        }

    monkeypatch.setattr(sources, "_at", retained)
    declarations = sources.trade_space_source_declarations(
        Path("/unused"),
        {"evidence": [integrated, population]},
        include_population=False,
    )
    assert len(declarations) == 2
    assert {row["source_kind"] for row in declarations} == {
        "v4_6_integrated_bank_summary"
    }
    assert {row["evidence_id"] for row in declarations} == {"integrated"}


def test_partial_source_assembly_retains_v46_and_exact_absence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    declarations = [{"source_kind": "v4_6_integrated_bank_summary"}]
    catalog = {"sources": [], "sha256": "b" * 64}
    claims = {"claims": [], "sha256": "c" * 64}
    comparisons = [{"joined": "v4.6"}]
    denominators = [{"n_attempted_tasks": 1}]
    observed: dict[str, Any] = {}

    def declare(
        _repo: Path, _inventory: dict[str, Any], *, include_population: bool
    ) -> list[dict[str, Any]]:
        observed["include_population"] = include_population
        return declarations

    def claim_builder(
        _inventory: dict[str, Any],
        _catalog: dict[str, Any],
        *,
        refinement_rows: Any,
        source_declarations: Any,
    ) -> dict[str, Any]:
        observed["refinement_rows"] = tuple(refinement_rows)
        observed["declarations"] = source_declarations
        return claims

    def readout(
        rows: Any,
        *,
        representative_examples: Any,
        source_identity: Any,
        execution_status: str,
    ) -> dict[str, Any]:
        observed["rows"] = rows
        observed["examples"] = representative_examples
        observed["status"] = execution_status
        return {"execution_status": execution_status, "sha256": "d" * 64}

    monkeypatch.setattr(closeout, "trade_space_source_declarations", declare)
    monkeypatch.setattr(
        closeout, "build_v4_8_claim_source_catalog", lambda *_args, **_kwargs: catalog
    )
    monkeypatch.setattr(
        closeout, "verify_v4_8_claim_source_catalog", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(closeout, "build_trade_space_claim_ledger", claim_builder)
    monkeypatch.setattr(
        closeout, "verify_v4_8_claim_ledger", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        closeout, "load_integrated_trade_space", lambda *_args: comparisons
    )
    monkeypatch.setattr(
        closeout, "trade_space_report_rows", lambda *_args, **_kwargs: ["row"]
    )
    monkeypatch.setattr(
        closeout,
        "trade_space_examples",
        lambda *_args, **_kwargs: pytest.fail("partial review read V4.7 examples"),
    )
    monkeypatch.setattr(closeout, "build_trade_space_closeout_readout", readout)
    monkeypatch.setattr(
        closeout, "trade_space_denominators", lambda _rows: denominators
    )

    result = closeout._report_sources(
        Path("/unused"),
        inventory={"sha256": "a" * 64},
        revision="1" * 40,
        execution_status="incomplete_execution",
        include_population=False,
    )
    assert observed == {
        "include_population": False,
        "refinement_rows": (),
        "declarations": declarations,
        "rows": ["row"],
        "examples": [],
        "status": "incomplete_execution",
    }
    assert result["comparisons"] is comparisons
    assert result["joint_denominators"] is denominators
    assert result["confirmation"] is None
    assert result["refinement"] is None


def test_deterministic_report_rows_do_not_require_population_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sources, "_context_rows", lambda *_args: [])
    monkeypatch.setattr(
        sources,
        "_population_report_index",
        lambda *_args: pytest.fail("deterministic-only rows read V4.7"),
    )
    source_id = "source::deterministic"
    claim = {
        "claim_id": "v4_8_planning_effect_fixture",
        "claim_sha256": "f" * 64,
        "claim_family": "planning_effect",
        "evidence": [source_id],
        "disposition": "qualified",
        "limitations": ["finite deterministic fixture"],
    }
    catalog = {
        "sources": [
            {
                "source_id": source_id,
                "source_kind": "v4_6_integrated_bank_summary",
                "source_identity": {
                    "stage_id": "V4.6",
                    "evidence_id": "integrated",
                    "registered_root": "results/v4_review/integrated",
                    "files_digest": "a" * 64,
                    "generation_source_revision": "1" * 40,
                    "verification_source_revision": "2" * 40,
                    "evidence_commit_revision": "3" * 40,
                    "relative_path": "summaries/neutral.json",
                    "source_record_id": "record::fixture",
                    "source_record_sha256": "b" * 64,
                },
                "scope": {
                    "evidence_id": "integrated",
                    "cohort": "deterministic",
                    "bank_id": "neutral",
                    "column_id": "planning",
                    "policy_id": "dijkstra",
                    "metric_id": "planning_actuator_travel",
                    "unit": "normalized_actuator_travel",
                },
                "estimator": {
                    "status": "deterministic_summary",
                    "estimate": 0.1,
                    "denominators": {
                        "n_attempted_pairs": 17,
                        "n_defined_pairs": 16,
                        "n_joint_success": 16,
                        "n_fourbar_only_success": 0,
                        "n_gearbox_only_success": 0,
                        "n_joint_failure": 1,
                    },
                    "uncertainty": {
                        "kind": "none",
                        "bounds": None,
                        "status": "deterministic_no_interval",
                    },
                },
            }
        ]
    }
    rows = sources.trade_space_report_rows(
        Path("/unused"),
        inventory={
            "evidence": [
                {
                    "evidence_id": "integrated",
                    "evidence_class": "corrected_deterministic",
                    "completion_status": "verified_complete",
                    "claim_eligibility": "deterministic_context",
                }
            ]
        },
        catalog=catalog,
        claims={"claims": [claim]},
    )
    assert len(rows) == 1
    identity = rows[0]["source_identity"]
    assert identity["verifier_source_revision"] == "2" * 40
    assert "verification_source_revision" not in identity


def test_partial_generator_uses_distinct_incomplete_packet_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "partial"
    progress = {"stages": {}}
    inventory = {"sha256": "a" * 64}
    sources_payload = {"readout": {"execution_status": "incomplete_execution"}}
    inputs = CampaignInputs("b" * 64, "c" * 64, "d" * 64, "partial")
    observed: dict[str, Any] = {}
    monkeypatch.setattr(closeout, "_fresh_disjoint_output", lambda *_args: destination)
    monkeypatch.setattr(
        closeout,
        "read_trade_space_mission",
        lambda _repo: ({"mission_id": "m"}, progress),
    )
    monkeypatch.setattr(closeout, "_clean_revision", lambda _repo: "1" * 40)
    monkeypatch.setattr(
        closeout,
        "_partial_inventory",
        lambda *_args, **_kwargs: ([{"record": 1}], inventory),
    )
    monkeypatch.setattr(closeout, "_partial_campaign_inputs", lambda *_args: inputs)
    monkeypatch.setattr(
        closeout, "_report_sources", lambda *_args, **_kwargs: sources_payload
    )

    def publish(path: Path, **kwargs: Any) -> dict[str, Any]:
        observed.update(destination=path, **kwargs)
        return {"package_status": kwargs["package_status"]}

    monkeypatch.setattr(closeout, "_publish_packet", publish)
    assert closeout.generate_incomplete_trade_space_review(
        Path("/repo"), destination
    ) == {"package_status": "incomplete_execution"}
    assert observed["destination"] == destination
    assert observed["scope"] == "incomplete_review"
    assert observed["package"] == "v4_8_trade_space_incomplete_review_v1"
    assert observed["package_status"] == "incomplete_execution"
    assert observed["sources"] is sources_payload
    assert observed["identity"] == ProductionIdentity(
        "1" * 40,
        inputs.config_digest,
        inputs.bank_digest,
        inputs.task_digest,
        inputs.campaign_id,
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("package", "v4_8_trade_space_closeout_v1"),
        ("package_status", "complete"),
        ("scope", "canonical_review"),
        ("registered_root", closeout.REGISTERED_CLOSEOUT_ROOT),
    ],
)
def test_partial_verifier_rejects_canonical_promotion(
    tmp_path: Path, field: str, value: Any
) -> None:
    root = tmp_path / "partial"
    root.mkdir()
    manifest = {
        "schema_version": "v4.8.trade_space_closeout.manifest.v1",
        "package": "v4_8_trade_space_incomplete_review_v1",
        "package_status": "incomplete_execution",
        "registered_root": None,
        "scope": "incomplete_review",
        "owner_review": "pending",
        "source_git_revision": "1" * 40,
    }
    manifest[field] = value
    closeout.publish_population_json(root / "manifest.json", manifest)
    with pytest.raises(
        closeout.TradeSpaceCloseoutArtifactError, match="manifest identity"
    ):
        closeout.verify_incomplete_trade_space_review(
            Path(__file__).resolve().parents[2], root
        )


def test_partial_verifier_replays_an_incomplete_packet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "partial"
    root.mkdir()
    with gzip.open(root / "trade_space.jsonl.gz", "wt"):
        pass

    revision = "1" * 40
    mission = {"mission_id": "mission"}
    progress = {"stages": {"V4.7": {"state": "incomplete_execution"}}}
    records: list[dict[str, Any]] = []
    inventory = {"inventory_digest": "5" * 64}
    inputs = CampaignInputs("2" * 64, "3" * 64, "4" * 64, "partial")
    identity = ProductionIdentity(source_revision=revision, **asdict(inputs))
    source_payload = {
        "declarations": [],
        "catalog": {},
        "claims": {"claims": []},
        "readout": {"execution_status": "incomplete_execution"},
        "joint_denominators": [],
        "comparisons": [],
    }
    manifest = {
        "schema_version": "v4.8.trade_space_closeout.manifest.v1",
        "package_status": "incomplete_execution",
        "package": "v4_8_trade_space_incomplete_review_v1",
        "mission_id": "mission",
        "registered_root": None,
        "scope": "incomplete_review",
        "source_git_revision": revision,
        "production_identity": asdict(identity),
        "environment_digest": "6" * 64,
        "evidence_inventory_digest": inventory["inventory_digest"],
        "n_files": 0,
        "files": [],
        "files_digest": inventory_digest([]),
        "owner_review": "pending",
    }
    retained = {
        "manifest.json": manifest,
        "mission_at_freeze.json": mission,
        "progress_at_freeze.json": progress,
        "verification_records.json": {"records": records},
        "evidence_inventory.json": inventory,
        "production_identity.json": asdict(identity),
        "claim_source_declarations.json": {"declarations": []},
        "claim_sources.json": {},
        "claims.json": {"claims": []},
        "readout.json": source_payload["readout"],
        "joint_denominators.json": {"records": []},
    }

    monkeypatch.setattr(
        closeout, "read_population_json", lambda path: retained[path.name]
    )
    monkeypatch.setattr(closeout, "_clean_revision", lambda _repo: revision)
    monkeypatch.setattr(
        closeout, "read_trade_space_mission", lambda _repo: (mission, progress)
    )
    monkeypatch.setattr(
        closeout,
        "_partial_inventory",
        lambda *_args, **_kwargs: (records, inventory),
    )
    monkeypatch.setattr(closeout, "_partial_campaign_inputs", lambda *_args: inputs)
    monkeypatch.setattr(closeout, "_verify_environment", lambda *_args: None)
    monkeypatch.setattr(
        closeout, "_report_sources", lambda *_args, **_kwargs: source_payload
    )
    monkeypatch.setattr(closeout, "_file_inventory", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(closeout, "_render", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(closeout, "trade_space_inspector_paths", lambda _rows: set())

    result = closeout.verify_incomplete_trade_space_review(
        Path(__file__).resolve().parents[2], root
    )
    assert result == {
        "status": "verified_incomplete_review",
        "files_digest": inventory_digest([]),
        "source_git_revision": revision,
        "n_claims": 0,
        "n_cross_column_rows": 0,
        "ready_for_owner_review": False,
    }


def test_partial_packet_writer_records_incomplete_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "packet"
    identity = ProductionIdentity("1" * 40, "2" * 64, "3" * 64, "4" * 64, "partial")
    sources_payload = {
        "declarations": [],
        "catalog": {},
        "claims": {},
        "readout": {},
        "joint_denominators": [],
        "comparisons": [],
        "confirmation": None,
        "refinement": None,
    }
    monkeypatch.setattr(closeout, "_render", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(closeout, "_file_inventory", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(closeout, "trade_space_inspector_paths", lambda _rows: set())
    closeout._write_packet(
        destination,
        mission={"mission_id": "mission"},
        progress={},
        identity=identity,
        records=[],
        inventory={"inventory_digest": "5" * 64},
        sources=sources_payload,
        scope="incomplete_review",
        package="v4_8_trade_space_incomplete_review_v1",
        package_status="incomplete_execution",
    )
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["package_status"] == "incomplete_execution"
    assert manifest["scope"] == "incomplete_review"
    assert manifest["registered_root"] is None
    assert manifest["package"] == "v4_8_trade_space_incomplete_review_v1"
    assert manifest["files_digest"] == inventory_digest([])
