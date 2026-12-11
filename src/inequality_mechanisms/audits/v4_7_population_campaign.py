"""Read-only replay of the V4.7 population evidence and its scientific claims."""

from __future__ import annotations

import itertools
import time
from collections.abc import Iterator, Mapping, Sequence
from typing import Any, Literal

from inequality_mechanisms.analysis.v4.population_descriptor_confirmation import (
    evaluate_population_descriptor_confirmation,
    verify_population_descriptor_model_freeze,
)
from inequality_mechanisms.analysis.v4.population_outcomes import (
    analyze_population_outcomes,
    population_calibration_observation,
)
from inequality_mechanisms.audits.v4_4_artifact import inventory_digest
from inequality_mechanisms.audits.v4_6_integrated_application_artifact import (
    verify_integrated_policy_numerics,
)
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
)
from inequality_mechanisms.experiments.v4.paired_population_calibration import (
    PopulationCalibrationObservation,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import PopulationCell
from inequality_mechanisms.experiments.v4.population_bank_artifact import (
    restore_population_arms,
)
from inequality_mechanisms.experiments.v4.population_campaign import (
    _INTERRUPT_AFTER_EMISSIONS,
    _PILOT_INTERRUPTION_REPORT,
    _tree_inventory,
    read_population_resource_history,
    verify_completed_population_resources,
)
from inequality_mechanisms.experiments.v4.population_campaign_calibration import (
    compare_calibration_observations,
    heldout_claim_sensitivity,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    CAMPAIGN_ID,
    NUMERICAL_COLUMNS,
    PopulationPhase,
    calibration_phases,
    fine_calibration_columns,
    freeze_numerical_choice,
    population_digest,
    post_calibration_phases,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    PopulationCampaign,
    PopulationCampaignError,
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_evaluation import (
    load_population_result,
)
from inequality_mechanisms.visualization.v4.paired_population import (
    render_population_readout,
)


class PopulationCampaignAuditError(ValueError):
    """Retained population evidence does not match its frozen campaign."""


def _report(campaign: PopulationCampaign, name: str) -> dict[str, Any]:
    record = read_population_json(campaign.root / name)
    digest = record.get("sha256")
    if (
        set(record) != {"design_digest", "payload", "sha256"}
        or record["design_digest"] != campaign.design_digest
        or digest != population_digest(record["payload"])
    ):
        raise PopulationCampaignAuditError(f"report digest mismatch: {name}")
    return dict(record["payload"])


class _PhaseReadback:
    def __init__(self, campaign: PopulationCampaign):
        self.campaign = campaign
        self.tasks = {
            row["task_id"]: row
            for bank in campaign.tasks["banks"]
            for row in bank["tasks"]
        }
        self.task_context = {
            task_id: IntegratedMotionTask.from_bank_row(row)
            for task_id, row in self.tasks.items()
        }
        self.first_tasks = {
            bank["tasks"][0]["task_id"] for bank in campaign.tasks["banks"]
        }
        self.geometry = {row["pair_id"]: row for row in campaign.geometry["pairs"]}
        box = campaign.geometry["required_q_domain"]
        self.domain = CommonQDomain(tuple(box["lower"]), tuple(box["upper"]))
        self.deep_replayed = 0

    def _deep_pairs(self, phase: PopulationPhase) -> set[str]:
        allocation = self.campaign.allocation
        if phase.cohort == "heldout_refinement":
            ids = allocation.heldout_refinement_pairs
        else:
            ids = allocation.pairs_by_cohort[phase.cohort]
        selected: dict[int, str] = {}
        for pair in ids:
            selected.setdefault(allocation.stratum_of_pair[pair], pair)
        return set(selected.values())

    def read(
        self,
        phase: PopulationPhase,
        *,
        config_digest: str,
        collect_calibration: Sequence[str] = (),
    ) -> Iterator[
        tuple[
            PopulationCell, Mapping[str, Any], PopulationCalibrationObservation | None
        ]
    ]:
        selected = self._deep_pairs(phase)
        active_pair = None
        arms: dict[str, Any] = {}
        seen = 0
        for cell, outcome, blobs in self.campaign.iter_phase(
            phase, config_digest=config_digest
        ):
            seen += 1
            observation = None
            deep = cell.pair_id in selected and cell.task_id in self.first_tasks
            if deep or cell.column_id in collect_calibration:
                task = self.task_context[cell.task_id]
                result = load_population_result(
                    cell,
                    outcome,
                    blobs,
                    task_row=self.tasks[cell.task_id],
                )
                status = str(outcome["status"])
                if cell.column_id in collect_calibration:
                    observation = population_calibration_observation(
                        cell,
                        status=status,
                        result=result,
                        task=task,
                    )
                if deep:
                    if cell.pair_id != active_pair:
                        arms = restore_population_arms(
                            self.geometry[cell.pair_id], domain=self.domain
                        )
                        active_pair = cell.pair_id
                    verify_integrated_policy_numerics(
                        {
                            "column_id": cell.column_id,
                            "policy_id": cell.policy_id,
                            "trial_id": cell.cell_id,
                            "arm_id": cell.arm_id,
                            "case_or_pair_id": cell.pair_id,
                            "status": status,
                            "result": result,
                        },
                        task=task,
                        live_robot=arms[cell.arm_id].robot,
                        deep_stride=1,
                        expected_source_identity=cell.to_dict(),
                    )
                    self.deep_replayed += 1
            yield cell, outcome, observation
        if seen != sum(phase.counts().values()):
            raise PopulationCampaignAuditError("phase lost or added matrix cells")

    def observations(
        self, phase: PopulationPhase, *, config_digest: str, columns: Sequence[str]
    ) -> dict[str, list[PopulationCalibrationObservation]]:
        values: dict[str, list[PopulationCalibrationObservation]] = {
            column: [] for column in columns
        }
        for cell, _, observation in self.read(
            phase, config_digest=config_digest, collect_calibration=columns
        ):
            if observation is not None:
                values[cell.column_id].append(observation)
        return values

    def cohort(
        self,
        phase: PopulationPhase,
        *,
        config_digest: str,
        cohort: Literal["production", "heldout"],
    ) -> dict[str, Any]:
        return analyze_population_outcomes(
            (
                (cell, outcome)
                for cell, outcome, _ in self.read(phase, config_digest=config_digest)
            ),
            task_bank=self.campaign.tasks,
            allocation=self.campaign.allocation,
            cohort=cohort,
        )


def _replay_adjacent_calibration(
    campaign: PopulationCampaign, reader: _PhaseReadback
) -> tuple[dict[str, Any], dict[str, list[PopulationCalibrationObservation]]]:
    coarse, middle, _ = calibration_phases(campaign.design)
    identity = campaign.design_digest
    left = reader.observations(
        coarse, config_digest=identity, columns=NUMERICAL_COLUMNS
    )
    right = reader.observations(
        middle, config_digest=identity, columns=NUMERICAL_COLUMNS
    )
    adjacent = compare_calibration_observations(left, right, columns=NUMERICAL_COLUMNS)
    return adjacent, right


def verify_v4_7_calibration_prefix(campaign: PopulationCampaign) -> dict[str, Any]:
    """Replay the sealed coarse and middle rungs without writing campaign bytes."""
    started = time.process_time()
    history = read_population_resource_history(
        campaign, require_completion_boundary=False
    )
    if history.active_run_id is not None or history.terminal_state != "settled":
        raise PopulationCampaignAuditError("calibration prefix needs a settled run")
    phases = [
        campaign.phase_directory(phase)
        for phase in calibration_phases(campaign.design)[:2]
    ]
    manifests = {
        root.name: sha256_file(root / "phase_manifest.json") for root in phases
    }
    reader = _PhaseReadback(campaign)
    adjacent, _ = _replay_adjacent_calibration(campaign, reader)
    if manifests != {
        root.name: sha256_file(root / "phase_manifest.json") for root in phases
    } or history != read_population_resource_history(
        campaign, require_completion_boundary=False
    ):
        raise PopulationCampaignAuditError("calibration prefix changed during replay")
    return {
        "schema_version": "v4.7.population_calibration_prefix_verification.v1",
        "generation_source_revision": campaign.source_revision,
        "design_digest": campaign.design_digest,
        "phase_manifest_sha256": manifests,
        "comparison_sha256": population_digest(adjacent),
        "coarse_to_middle": adjacent,
        "required_fine_columns": list(
            fine_calibration_columns(campaign.design, adjacent)
        ),
        "n_deep_replayed": reader.deep_replayed,
        "settled_campaign_cpu_seconds": history.total_cpu_seconds,
        "prefix_verification_cpu_seconds": time.process_time() - started,
    }


def _audit_calibration(
    campaign: PopulationCampaign, reader: _PhaseReadback
) -> dict[str, Any]:
    identity = campaign.design_digest
    adjacent, right = _replay_adjacent_calibration(campaign, reader)
    if _report(campaign, "calibration_coarse_to_middle.json") != adjacent:
        raise PopulationCampaignAuditError(
            "coarse comparison differs from full phase replay"
        )
    columns = fine_calibration_columns(campaign.design, adjacent)
    finer_report: dict[str, Any] = {}
    if columns:
        fine = calibration_phases(campaign.design, finer_columns=columns)[2]
        finer = reader.observations(fine, config_digest=identity, columns=columns)
        finer_report = compare_calibration_observations(right, finer, columns=columns)
        if _report(campaign, "calibration_middle_to_fine.json") != finer_report:
            raise PopulationCampaignAuditError(
                "fine comparison differs from full phase replay"
            )
    choice = freeze_numerical_choice(
        campaign.design, coarse_to_middle=adjacent, middle_to_fine=finer_report
    )
    if (
        choice != _report(campaign, "calibration.json")
        or choice["status"] != "selected"
    ):
        raise PopulationCampaignAuditError("production numerics are unresolved")
    return choice


def _audit_pilot(
    campaign: PopulationCampaign,
    reader: _PhaseReadback,
    pilot: PopulationPhase,
    *,
    config_digest: str,
) -> None:
    replay = PopulationPhase(
        "pilot_interrupted_replay",
        pilot.cohort,
        pilot.resolution_id,
        pilot.level,
        pilot.columns,
    )
    expected = _report(campaign, "pilot_audit.json")
    interruption = _report(campaign, _PILOT_INTERRUPTION_REPORT)
    checkpoint = interruption.get("checkpoint")
    if (
        set(interruption)
        != {"phase_id", "config_digest", "interrupt_after_emissions", "checkpoint"}
        or interruption["phase_id"] != replay.phase_id
        or interruption["config_digest"] != config_digest
        or interruption["interrupt_after_emissions"] != _INTERRUPT_AFTER_EMISSIONS
        or not isinstance(checkpoint, Mapping)
        or checkpoint.get("reason") != "controlled_shutdown"
        or type(checkpoint.get("n_remaining")) is not int
        or checkpoint["n_remaining"] <= 0
    ):
        raise PopulationCampaignAuditError(
            "planned pilot interruption evidence changed"
        )
    for left, right in zip(
        reader.read(pilot, config_digest=config_digest),
        reader.read(replay, config_digest=config_digest),
        strict=True,
    ):
        if left != right:
            raise PopulationCampaignAuditError(
                "pilot outcome differs after verified resume"
            )
    complete = read_population_json(
        campaign.phase_directory(pilot) / "phase_manifest.json"
    )
    resumed = read_population_json(
        campaign.phase_directory(replay) / "phase_manifest.json"
    )
    if (
        expected["scientific_digest"] != complete["scientific_digest"]
        or expected["scientific_digest"] != resumed["scientific_digest"]
        or expected["verified_cells"] != complete["n_cells"]
        or not expected["retained_interruption_records"]
        or checkpoint not in resumed["remaining_checkpoints"]
        or expected["retained_interruption_records"] != resumed["remaining_checkpoints"]
    ):
        raise PopulationCampaignAuditError(
            "pilot interruption evidence differs from readback"
        )


def verify_v4_7_population_campaign(campaign: PopulationCampaign) -> dict[str, Any]:
    """Check every shard and rebuild analyses and fixed-stratum algebra controls."""
    started = time.process_time()
    manifest = read_population_json(campaign.root / "manifest.json")
    expected_files = _tree_inventory(campaign.root, hash_contents=True)
    try:
        verify_completed_population_resources(campaign, manifest)
    except PopulationCampaignError as exc:
        raise PopulationCampaignAuditError(str(exc)) from exc
    total_wall = float(manifest["total_wall_seconds"])
    peak_rss = int(manifest["peak_rss_bytes"])
    if (
        manifest["schema_version"] != "v4.7.population_campaign_manifest.v1"
        or manifest["package_status"] != "complete"
        or manifest["source_revision"] != campaign.source_revision
        or manifest["design_digest"] != campaign.design_digest
        or manifest["geometry_bank_digest"] != campaign.geometry["sha256"]
        or manifest["task_bank_digest"] != campaign.tasks["sha256"]
        or manifest["n_files"] != len(expected_files)
        or manifest["files"] != expected_files
        or manifest["files_digest"] != inventory_digest(expected_files)
        or manifest["artifact_bytes"]
        != sum(row["byte_count"] for row in expected_files)
    ):
        raise PopulationCampaignAuditError(
            "population package manifest or inventory changed"
        )
    reader = _PhaseReadback(campaign)
    choice = _audit_calibration(campaign, reader)
    config_digest = choice["sha256"]
    pilot, production, heldout, refinement = post_calibration_phases(
        campaign.design, choice
    )
    _audit_pilot(campaign, reader, pilot, config_digest=config_digest)
    estimates = reader.cohort(
        production, config_digest=config_digest, cohort="production"
    )
    if estimates != _report(campaign, "production_analysis.json"):
        raise PopulationCampaignAuditError(
            "production denominators or estimands changed"
        )
    source_identity = {
        "campaign_id": CAMPAIGN_ID,
        "source_git_revision": campaign.source_revision,
        "config_digest": config_digest,
        "population_bank_digest": campaign.geometry["sha256"],
        "task_bank_digest": campaign.tasks["sha256"],
    }
    models = _report(campaign, "descriptor_freeze.json")
    verify_population_descriptor_model_freeze(
        models,
        production_reports=estimates["estimands"],
        population_bank=campaign.geometry,
        source_identity=source_identity,
        claim_identities=[
            [row["bank_id"], row["metric_id"], row["policy_id"]]
            for row in estimates["estimands"]
        ],
    )
    heldout_gate = campaign.phase_predecessor_gate(heldout, config_digest=config_digest)
    if heldout_gate is None:
        raise PopulationCampaignAuditError("heldout predecessor gate is missing")
    confirmation = reader.cohort(heldout, config_digest=config_digest, cohort="heldout")
    if confirmation != _report(campaign, "heldout_analysis.json"):
        raise PopulationCampaignAuditError("heldout denominators or estimands changed")
    predictions = evaluate_population_descriptor_confirmation(
        models,
        confirmation["estimands"],
        population_bank=campaign.geometry,
        source_identity=source_identity,
    )
    if predictions != _report(campaign, "confirmation.json"):
        raise PopulationCampaignAuditError("heldout predictions or errors changed")
    refinement_gate = campaign.phase_predecessor_gate(
        refinement, config_digest=config_digest
    )
    if refinement_gate is None:
        raise PopulationCampaignAuditError("refinement predecessor gate is missing")
    readings = [
        reader.observations(
            phase, config_digest=config_digest, columns=NUMERICAL_COLUMNS
        )
        for phase in (heldout, refinement)
    ]
    fixed_subset = campaign.allocation.heldout_refinement_pairs
    numerical = compare_calibration_observations(
        *readings,
        columns=NUMERICAL_COLUMNS,
        pair_ids=fixed_subset,
    )
    stored_refinement = _report(campaign, "heldout_refinement.json")
    if (
        stored_refinement["columns"] != numerical
        or stored_refinement["pair_ids"] != list(fixed_subset)
        or stored_refinement["claim_sensitivity"]
        != heldout_claim_sensitivity(
            campaign,
            readings[0],
            readings[1],
            production_estimands=estimates["estimands"],
        )
    ):
        raise PopulationCampaignAuditError("fixed heldout refinement changed")
    expected_html = render_population_readout(
        estimates, confirmation, stored_refinement
    ).encode()
    if (campaign.root / "index.html").read_bytes() != expected_html:
        raise PopulationCampaignAuditError(
            "population view differs from verified reports"
        )
    for name in ("population_effects.png", "population_descriptors.png"):
        with (campaign.root / name).open("rb") as stream:
            if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                raise PopulationCampaignAuditError(
                    "population figure is missing or invalid"
                )
    audit_cpu_seconds = time.process_time() - started
    total_cpu_seconds = float(manifest["total_cpu_seconds"]) + audit_cpu_seconds
    if total_cpu_seconds > float(campaign.design["max_cpu_seconds"]) or manifest[
        "artifact_bytes"
    ] + (campaign.root / "manifest.json").stat().st_size > int(
        campaign.design["max_artifact_bytes"]
    ):
        raise PopulationCampaignAuditError(
            "campaign verification exceeded a frozen resource ceiling"
        )
    return {
        "status": "verified",
        "files_digest": manifest["files_digest"],
        "source_revision": campaign.source_revision,
        "generation_wall_seconds": total_wall,
        "generation_peak_rss_bytes": peak_rss,
        "predecessor_gate_sha256": {
            "heldout": heldout_gate["sha256"],
            "heldout_refinement": refinement_gate["sha256"],
        },
        "deep_replayed_cells": reader.deep_replayed,
        "production_and_confirmation_cells": sum(
            itertools.chain(
                production.counts().values(),
                heldout.counts().values(),
                refinement.counts().values(),
            )
        ),
        "audit_cpu_seconds": audit_cpu_seconds,
        "total_cpu_seconds": total_cpu_seconds,
    }
