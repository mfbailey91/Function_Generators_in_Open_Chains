"""Guarded campaign identity, resource limits, and population phase integration."""

from __future__ import annotations

import math
import os
import re
import subprocess
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from inequality_mechanisms.analysis.v4.population_descriptor_confirmation import (
    PopulationDescriptorConfirmationError,
    evaluate_population_descriptor_confirmation,
    verify_population_descriptor_model_freeze,
)
from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.audits.v4_production_guard import (
    CampaignInputs,
    ProductionIdentity,
    preflight_fresh_generation,
    preflight_incomplete_campaign,
    sha256_file,
)
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    load_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationAllocation,
    PopulationCell,
    PopulationMatrixError,
    frozen_population_task_ids,
    iter_population_cells,
    population_allocation,
)
from inequality_mechanisms.experiments.v4.population_bank_artifact import (
    load_population_geometry_bank,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    ALL_COLUMNS,
    CAMPAIGN_ID,
    POPULATION_RESULT_ROOT,
    PopulationPhase,
    population_campaign_design,
    population_digest,
    post_calibration_phases,
)
from inequality_mechanisms.experiments.v4.population_evaluation import (
    PopulationEvaluator,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    PRODUCTION_CACHE_REGIME,
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PopulationCellEmission,
    PopulationPhaseIdentity,
    PopulationPhaseLimits,
    PopulationPhaseProgress,
    iter_population_phase_outcomes,
    run_population_phase,
    verify_population_phase_inventory,
)
from inequality_mechanisms.experiments.v4.population_resource_projection import (
    ResourceProfile,
)

_PROGRESS = Path("docs/software/planning/codex/V4_8_COMPLETION/progress.json")
_CAMPAIGN = "campaign_identity.json"
_ORIGINAL_ATTEMPT_ROOT = Path("results/v4_review/v4_7_paired_population")
_ORIGINAL_ATTEMPT_COMMIT = "7fd04012e1213ed7f36abc256e97c0b3f79c4d0c"
_PHASE_MANIFEST = "phase_manifest.json"
_METADATA_LIMIT = 16 * 1024**2
_HEX_REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_PREDECESSOR_GATE_SCHEMA = "v4.7.population_phase_predecessor_gate.v1"
_GATED_COHORTS = frozenset(("heldout", "heldout_refinement"))


class PopulationCampaignError(ValueError):
    """A campaign or phase cannot be authenticated for the requested operation."""


def read_population_json(path: Path) -> dict[str, Any]:
    if path.resolve() != path or path.is_symlink() or not path.is_file():
        raise PopulationCampaignError(f"missing or aliased campaign member {path.name}")
    with path.open("rb") as stream:
        data = stream.read(_METADATA_LIMIT + 1)
    if len(data) > _METADATA_LIMIT:
        raise PopulationCampaignError(f"campaign member exceeds byte limit {path.name}")
    result = read_json_text(data.decode())
    if not isinstance(result, dict):
        raise PopulationCampaignError(f"campaign member must be an object {path.name}")
    return result


def publish_population_json(path: Path, payload: Mapping[str, Any]) -> None:
    """Publish a newly complete member atomically without overwriting evidence."""
    publish_population_bytes(path, (strict_json(dict(payload)) + "\n").encode())


def publish_population_bytes(path: Path, data: bytes) -> None:
    if path.parent.resolve(strict=True) != path.parent:
        raise PopulationCampaignError("population metadata parent aliases another tree")
    if len(data) > _METADATA_LIMIT:
        raise PopulationCampaignError(f"campaign member exceeds byte limit {path.name}")
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=".publish-", delete=False
    ) as temporary:
        temp_path = Path(temporary.name)
        try:
            temporary.write(data)
            temporary.flush()
            os.fsync(temporary.fileno())
            os.link(temp_path, path, follow_symlinks=False)
        finally:
            temp_path.unlink()


def _environment(archive_root: Path | None = None) -> dict[str, Any]:
    return capture_population_environment(archive_root=archive_root)


def _capacity_bytes() -> int:
    if hasattr(os, "sysconf"):
        available = int(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"))
        if available > 0:
            return available
    raise PopulationCampaignError("operating system RAM capacity is unavailable")


@dataclass(frozen=True, slots=True)
class PopulationCampaign:
    root: Path
    source_revision: str
    design: Mapping[str, Any]
    environment: Mapping[str, Any]
    geometry: Mapping[str, Any]
    tasks: Mapping[str, Any]
    allocation: PopulationAllocation
    geometry_cpu_seconds: float
    ram_capacity_bytes: int
    prior_attempt_total_cpu_seconds: float | None = None

    @property
    def design_digest(self) -> str:
        return population_digest(self.design)

    def identity(
        self, phase: PopulationPhase, *, config_digest: str
    ) -> PopulationPhaseIdentity:
        return PopulationPhaseIdentity(
            self.source_revision,
            config_digest,
            str(self.tasks["sha256"]),
            str(self.geometry["sha256"]),
            population_digest(self.environment),
            CAMPAIGN_ID,
            phase.phase_id,
            phase.cohort,
            phase.resolution_id,
        )

    def cells(self, phase: PopulationPhase) -> Iterator[PopulationCell]:
        return iter_population_cells(
            self.allocation,
            campaign_id=CAMPAIGN_ID,
            task_ids=frozen_population_task_ids(self.tasks),
            cohort=phase.cohort,
            resolution_id=phase.resolution_id,
            level=phase.level,
            calibration_columns=(
                phase.columns
                if phase.cohort == "calibration" and phase.columns != ALL_COLUMNS
                else None
            ),
        )

    def _evaluator(
        self, phase: PopulationPhase, *, config_digest: str
    ) -> PopulationEvaluator:
        return PopulationEvaluator(
            self.geometry,
            self.tasks,
            config_digest=config_digest,
            planning_enabled="planning" in phase.columns,
        )

    def phase_directory(self, phase: PopulationPhase) -> Path:
        path = self.root / "phases" / phase.phase_id
        if path.resolve() != path:
            raise PopulationCampaignError("population phase aliases another directory")
        return path

    def _report_record(self, filename: str) -> tuple[dict[str, Any], dict[str, Any]]:
        record = read_population_json(self.root / filename)
        payload = record.get("payload")
        if (
            set(record) != {"design_digest", "payload", "sha256"}
            or record.get("design_digest") != self.design_digest
            or not isinstance(payload, Mapping)
        ):
            raise PopulationCampaignError(f"stored report identity changed: {filename}")
        result = dict(payload)
        if record.get("sha256") != population_digest(result):
            raise PopulationCampaignError(f"stored report digest changed: {filename}")
        return record, result

    def _post_calibration_gate(
        self,
    ) -> tuple[dict[str, Any], tuple[PopulationPhase, ...]]:
        _, choice = self._report_record("calibration.json")
        try:
            phases = post_calibration_phases(self.design, choice)
        except (KeyError, TypeError, PopulationMatrixError) as exc:
            raise PopulationCampaignError(
                "the authenticated post-calibration phase gate is incomplete"
            ) from exc
        return choice, phases

    def _verified_phase_manifest(
        self, phase: PopulationPhase, *, config_digest: str
    ) -> dict[str, Any]:
        return verify_population_phase_inventory(
            self.phase_directory(phase),
            identity=self.identity(phase, config_digest=config_digest),
            cells=self.cells(phase),
            limits=self.phase_limits(phase, config_digest=config_digest),
        )

    def _descriptor_source_identity(self, *, config_digest: str) -> dict[str, str]:
        return {
            "campaign_id": CAMPAIGN_ID,
            "source_git_revision": self.source_revision,
            "config_digest": config_digest,
            "population_bank_digest": str(self.geometry["sha256"]),
            "task_bank_digest": str(self.tasks["sha256"]),
        }

    def _production_freeze_gate(
        self, production: PopulationPhase, *, config_digest: str
    ) -> dict[str, Any]:
        manifest = self._verified_phase_manifest(
            production, config_digest=config_digest
        )
        analysis_record, analysis = self._report_record("production_analysis.json")
        freeze_record, freeze = self._report_record("descriptor_freeze.json")
        estimands = analysis.get("estimands")
        if not isinstance(estimands, Sequence) or isinstance(estimands, (str, bytes)):
            raise PopulationCampaignError("production estimands are missing")
        try:
            claim_identities = [
                [row["bank_id"], row["metric_id"], row["policy_id"]]
                for row in estimands
                if isinstance(row, Mapping)
            ]
            if len(claim_identities) != len(estimands):
                raise PopulationCampaignError("production estimands are malformed")
            verified = verify_population_descriptor_model_freeze(
                freeze,
                production_reports=estimands,
                population_bank=self.geometry,
                source_identity=self._descriptor_source_identity(
                    config_digest=config_digest
                ),
                claim_identities=claim_identities,
            )
        except (KeyError, TypeError, PopulationDescriptorConfirmationError) as exc:
            raise PopulationCampaignError(
                "the production descriptor and claim freeze is invalid"
            ) from exc
        body = {
            "schema_version": _PREDECESSOR_GATE_SCHEMA,
            "gate_id": "production_frozen_before_heldout.v1",
            "source_revision": self.source_revision,
            "design_digest": self.design_digest,
            "config_digest": config_digest,
            "production_phase_id": production.phase_id,
            "production_phase_manifest_sha256": population_digest(manifest),
            "production_analysis_sha256": analysis_record["sha256"],
            "descriptor_freeze_sha256": freeze_record["sha256"],
            "claim_list_sha256": freeze["claim_list_sha256"],
            "n_claims": verified["n_claims"],
        }
        return {**body, "sha256": population_digest(body)}

    def _confirmation_freeze_gate(
        self,
        production: PopulationPhase,
        heldout: PopulationPhase,
        *,
        config_digest: str,
    ) -> dict[str, Any]:
        production_gate = self._production_freeze_gate(
            production, config_digest=config_digest
        )
        manifest = self._verified_phase_manifest(heldout, config_digest=config_digest)
        freeze_record, freeze = self._report_record("descriptor_freeze.json")
        analysis_record, analysis = self._report_record("heldout_analysis.json")
        confirmation_record, confirmation = self._report_record("confirmation.json")
        estimands = analysis.get("estimands")
        if not isinstance(estimands, Sequence) or isinstance(estimands, (str, bytes)):
            raise PopulationCampaignError("heldout estimands are missing")
        try:
            expected = evaluate_population_descriptor_confirmation(
                freeze,
                estimands,
                population_bank=self.geometry,
                source_identity=self._descriptor_source_identity(
                    config_digest=config_digest
                ),
            )
        except (KeyError, TypeError, PopulationDescriptorConfirmationError) as exc:
            raise PopulationCampaignError(
                "the heldout descriptor confirmation is invalid"
            ) from exc
        if confirmation != expected:
            raise PopulationCampaignError(
                "stored descriptor confirmation differs from heldout analysis"
            )
        body = {
            "schema_version": _PREDECESSOR_GATE_SCHEMA,
            "gate_id": "heldout_confirmed_before_refinement.v1",
            "source_revision": self.source_revision,
            "design_digest": self.design_digest,
            "config_digest": config_digest,
            "production_gate_sha256": production_gate["sha256"],
            "heldout_phase_id": heldout.phase_id,
            "heldout_phase_manifest_sha256": population_digest(manifest),
            "descriptor_freeze_sha256": freeze_record["sha256"],
            "heldout_analysis_sha256": analysis_record["sha256"],
            "confirmation_sha256": confirmation_record["sha256"],
            "refinement_pair_ids_sha256": population_digest(
                {"pair_ids": list(self.allocation.heldout_refinement_pairs)}
            ),
        }
        return {**body, "sha256": population_digest(body)}

    def _phase_artifacts_exist(self, phase: PopulationPhase) -> bool:
        control = self.root / "phase_controls" / f"{phase.phase_id}.json"
        directory = self.root / "phases" / phase.phase_id
        return any(path.exists() or path.is_symlink() for path in (control, directory))

    def assert_confirmation_unopened(
        self, heldout: PopulationPhase, refinement: PopulationPhase
    ) -> None:
        """Prove the first model freeze precedes every confirmation artifact."""
        for phase in (heldout, refinement):
            if self._phase_artifacts_exist(phase):
                raise PopulationCampaignError(
                    "confirmation artifacts exist before the production model freeze"
                )

    def phase_predecessor_gate(
        self, phase: PopulationPhase, *, config_digest: str
    ) -> dict[str, Any] | None:
        """Authenticate the immutable predecessor boundary for confirmation work."""
        if phase.cohort not in _GATED_COHORTS:
            return None
        artifacts_exist = self._phase_artifacts_exist(phase)
        try:
            choice, phases = self._post_calibration_gate()
            _, production, heldout, refinement = phases
            if choice.get("sha256") != config_digest:
                raise PopulationCampaignError(
                    "phase configuration differs from the numerical freeze"
                )
            expected = heldout if phase.cohort == "heldout" else refinement
            if phase != expected:
                raise PopulationCampaignError(
                    "confirmation phase differs from the frozen phase identity"
                )
            gate = (
                self._production_freeze_gate(production, config_digest=config_digest)
                if phase.cohort == "heldout"
                else self._confirmation_freeze_gate(
                    production, heldout, config_digest=config_digest
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            if artifacts_exist:
                raise PopulationCampaignError(
                    "pre-existing confirmation artifacts lack an authenticated "
                    "predecessor gate"
                ) from exc
            raise PopulationCampaignError(
                f"{phase.cohort} predecessor gate is incomplete or invalid"
            ) from exc
        if artifacts_exist:
            control = self.root / "phase_controls" / f"{phase.phase_id}.json"
            if not control.is_file() or control.is_symlink():
                raise PopulationCampaignError(
                    "pre-existing confirmation artifacts lack an authenticated "
                    "phase control"
                )
            stored = read_population_json(control)
            if stored.get("predecessor_gate") != gate:
                raise PopulationCampaignError(
                    "confirmation phase predecessor gate changed"
                )
        return gate

    def _phase_control(
        self, phase: PopulationPhase, *, config_digest: str
    ) -> tuple[PopulationPhaseIdentity, Path, dict[str, Any]]:
        identity = self.identity(phase, config_digest=config_digest)
        path = self.root / "phase_controls" / f"{phase.phase_id}.json"
        settings = {
            "schema_version": "v4.7.population_phase_control.v1",
            "identity": identity.to_dict(),
            "level": phase.level.to_dict(),
            "columns": list(phase.columns),
            "expected_by_column": phase.counts(),
        }
        predecessor_gate = self.phase_predecessor_gate(
            phase, config_digest=config_digest
        )
        if predecessor_gate is not None:
            settings["predecessor_gate"] = predecessor_gate
        return identity, path, settings

    def phase_limits(
        self, phase: PopulationPhase, *, config_digest: str
    ) -> PopulationPhaseLimits:
        _, path, expected = self._phase_control(phase, config_digest=config_digest)
        payload = read_population_json(path)
        limits = payload.pop("limits", None)
        if payload != expected or not isinstance(limits, dict):
            raise PopulationCampaignError("the frozen phase control changed")
        return PopulationPhaseLimits(**limits)

    def run_phase(
        self,
        phase: PopulationPhase,
        *,
        config_digest: str,
        remaining_cpu_seconds: float,
        remaining_artifact_bytes: int,
        on_progress: Callable[[PopulationPhaseProgress], None],
        stop_requested: Callable[[], bool],
        interrupt_after_emissions: int | None = None,
    ) -> dict[str, Any]:
        """Append only missing work to this exact phase or create a clean phase."""
        identity, path, settings = self._phase_control(
            phase, config_digest=config_digest
        )
        directory = self.phase_directory(phase)
        if not path.exists() and not path.is_symlink():
            if directory.exists() or directory.is_symlink():
                raise PopulationCampaignError("occupied phase lacks a frozen control")
            if remaining_cpu_seconds <= 0.0 or remaining_artifact_bytes <= 0:
                raise PopulationCampaignError(
                    "the campaign resource budget is exhausted"
                )
            rss_limit = int(
                self.ram_capacity_bytes * float(self.design["max_ram_fraction"])
            )
            max_pair_bytes = min(remaining_artifact_bytes, rss_limit // 4)
            max_cell_bytes = min(24 * 1024**2, max_pair_bytes)
            limits = PopulationPhaseLimits(
                max_phase_bytes=remaining_artifact_bytes,
                max_pair_bytes=max_pair_bytes,
                max_blob_bytes=min(16 * 1024**2, max_cell_bytes),
                max_cell_blob_bytes=max_cell_bytes,
                max_cpu_seconds=remaining_cpu_seconds,
                max_rss_bytes=rss_limit,
            )
            publish_population_json(path, {**settings, "limits": asdict(limits)})
        limits = self.phase_limits(phase, config_digest=config_digest)
        if (directory / _PHASE_MANIFEST).exists():
            if stop_requested():
                raise InterruptedError("stopped before checking completed phase")
            return {
                "status": "complete",
                "manifest": verify_population_phase_inventory(
                    directory, identity=identity, cells=self.cells(phase), limits=limits
                ),
            }
        evaluator = self._evaluator(phase, config_digest=config_digest)
        emitted = 0

        def evaluate(cell: PopulationCell) -> PopulationCellEmission:
            nonlocal emitted
            outcome, blobs = evaluator.evaluate(cell)
            emitted += 1
            return PopulationCellEmission(outcome, blobs)

        def should_stop() -> bool:
            return stop_requested() or (
                interrupt_after_emissions is not None
                and emitted >= interrupt_after_emissions
            )

        return run_population_phase(
            directory,
            identity=identity,
            cells=self.cells(phase),
            evaluate=evaluate,
            validate=evaluator.validate,
            limits=limits,
            resume=directory.exists(),
            on_progress=on_progress,
            stop_requested=should_stop,
        )

    def iter_phase(
        self, phase: PopulationPhase, *, config_digest: str
    ) -> Iterator[tuple[PopulationCell, Mapping[str, Any], Mapping[str, bytes]]]:
        evaluator = self._evaluator(phase, config_digest=config_digest)
        return iter_population_phase_outcomes(
            self.phase_directory(phase),
            identity=self.identity(phase, config_digest=config_digest),
            cells=self.cells(phase),
            validate=evaluator.validate,
            limits=self.phase_limits(phase, config_digest=config_digest),
        )


def _retained_attempt_charge(
    repo: Path, campaign: PopulationCampaign
) -> dict[str, Any]:
    """Authenticate the retired attempt and carry its settled CPU forward."""
    from inequality_mechanisms.experiments.v4.population_campaign import (
        read_population_resource_history,
    )

    original_root = repo / _ORIGINAL_ATTEMPT_ROOT
    git = ["git", "-C", str(repo)]
    tree = subprocess.check_output(
        [*git, "rev-parse", f"{_ORIGINAL_ATTEMPT_COMMIT}:{_ORIGINAL_ATTEMPT_ROOT}"],
        text=True,
    ).strip()
    current_tree = subprocess.check_output(
        [*git, "rev-parse", f"HEAD:{_ORIGINAL_ATTEMPT_ROOT}"], text=True
    ).strip()
    status = subprocess.check_output(
        [
            *git,
            "status",
            "--porcelain",
            "--untracked-files=all",
            "--ignored=matching",
            "--",
            str(_ORIGINAL_ATTEMPT_ROOT),
        ]
    )
    if tree != current_tree or status or original_root.resolve() != original_root:
        raise PopulationCampaignError("retired population attempt has changed")
    original = read_population_json(original_root / _CAMPAIGN)
    source = original.get("source_revision")
    if (
        not isinstance(source, str)
        or _HEX_REVISION.fullmatch(source) is None
        or original.get("design") != campaign.design
        or original.get("design_digest") != campaign.design_digest
        or type(original.get("geometry_cpu_seconds")) not in (int, float)
        or original["geometry_cpu_seconds"] != campaign.geometry_cpu_seconds
        or (original_root / "manifest.json").exists()
    ):
        raise PopulationCampaignError("retired attempt's frozen inputs changed")
    previous = replace(campaign, root=original_root, source_revision=source)
    history = read_population_resource_history(
        previous, require_completion_boundary=False
    )
    if (
        history.active_run_id is not None
        or history.terminal_state != "settled"
        or history.terminal_event != "run_settled_exception"
        or history.total_cpu_seconds >= float(campaign.design["max_cpu_seconds"])
    ):
        raise PopulationCampaignError(
            "retired population attempt has no available settled budget"
        )
    return {
        "registered_root": _ORIGINAL_ATTEMPT_ROOT.as_posix(),
        "source_revision": source,
        "evidence_commit": _ORIGINAL_ATTEMPT_COMMIT,
        "git_tree": tree,
        "resource_journal_sha256": sha256_file(
            original_root / "resources.jsonl", max_bytes=4 * 1024**2
        ),
        "total_cpu_seconds": history.total_cpu_seconds,
    }


def open_population_campaign(
    repo_root: Path,
    *,
    resume: bool,
    geometry_cpu_seconds: float | None = None,
    read_only: bool = False,
    resource_profiles: Sequence[ResourceProfile] = (),
) -> PopulationCampaign:
    """Verify the accepted predecessors and the exact clean production source."""
    if read_only and resource_profiles:
        raise PopulationCampaignError("resource profiles are for campaign execution")
    repo = repo_root.resolve(strict=True)
    progress = read_population_json(repo / _PROGRESS)
    if progress["stages"]["V4.6"]["state"] != "internally_complete":
        raise PopulationCampaignError("V4.6 must pass its internal gate first")
    task_bank = load_integrated_task_bank(repo)
    geometry = load_population_geometry_bank(repo)
    inherited = load_integrated_evaluation(repo)
    design = population_campaign_design(
        task_bank_digest=task_bank["sha256"],
        geometry_bank_digest=geometry["sha256"],
        integrated_config=inherited,
    )
    inputs = CampaignInputs(
        population_digest(design), geometry["sha256"], task_bank["sha256"], CAMPAIGN_ID
    )
    root = repo / POPULATION_RESULT_ROOT
    # A read-only historical inspection uses its persisted environment verbatim.
    environment = {} if read_only else _environment(root)
    ram_bytes = 0 if read_only else _capacity_bytes()
    schema = "v4.7.population_campaign_identity.v1"
    record: dict[str, Any] | None = None
    if resume or read_only:
        path = root / _CAMPAIGN
        record = read_population_json(path)
        source_revision = record.get("source_revision")
        if (
            set(record)
            != {
                "schema_version",
                "source_revision",
                "design",
                "design_digest",
                "environment",
                "geometry_cpu_seconds",
                "ram_capacity_bytes",
                "prior_attempt",
            }
            or record["schema_version"] != schema
            or not isinstance(source_revision, str)
            or _HEX_REVISION.fullmatch(source_revision) is None
            or record["design"] != design
            or record["design_digest"] != inputs.config_digest
            or (not read_only and record["environment"] != environment)
            or (not read_only and record["ram_capacity_bytes"] != ram_bytes)
            or geometry_cpu_seconds is not None
        ):
            raise PopulationCampaignError(
                "campaign source, environment, or input lock changed"
            )
        if not read_only:
            preflight_incomplete_campaign(
                repo,
                registered_root=POPULATION_RESULT_ROOT,
                expected_identity=ProductionIdentity(
                    source_revision,
                    inputs.config_digest,
                    inputs.bank_digest,
                    inputs.task_digest,
                    inputs.campaign_id,
                ),
            )
        geometry_cpu_seconds = record["geometry_cpu_seconds"]
        environment = record["environment"]
        ram_bytes = int(record["ram_capacity_bytes"])
    else:
        plan = preflight_fresh_generation(
            repo, registered_root=POPULATION_RESULT_ROOT, inputs=inputs
        )
        source_revision = plan.identity.source_revision
    if (
        geometry_cpu_seconds is None
        or type(geometry_cpu_seconds) not in (float, int)
        or not math.isfinite(geometry_cpu_seconds)
        or not 0.0 <= geometry_cpu_seconds < float(design["max_cpu_seconds"])
    ):
        raise PopulationCampaignError("record the actual geometry proposal CPU charge")
    if resource_profiles:
        execution_identity = resource_execution_identity(
            environment,
            source_revision=source_revision,
            design_digest=inputs.config_digest,
            workers=int(design["workers"]),
            cache_regime=PRODUCTION_CACHE_REGIME,
        )
        issues = execution_identity_issues(
            execution_identity, workers=int(design["workers"]), require_storage=True
        )
        if issues:
            raise PopulationCampaignError(
                "resource profile execution identity is unverified: "
                + ", ".join(issues)
            )
        execution_digest = population_digest(execution_identity)
        if any(
            profile.execution_identity != execution_identity
            or profile.work.execution_digest != execution_digest
            for profile in resource_profiles
        ):
            raise PopulationCampaignError(
                "resource profile execution identity differs from the exact campaign"
            )
    campaign = PopulationCampaign(
        root,
        source_revision,
        design,
        environment,
        geometry,
        task_bank,
        population_allocation(geometry),
        geometry_cpu_seconds,
        ram_bytes,
    )
    prior_attempt = _retained_attempt_charge(repo, campaign)
    campaign = replace(
        campaign, prior_attempt_total_cpu_seconds=prior_attempt["total_cpu_seconds"]
    )
    if record is not None and record["prior_attempt"] != prior_attempt:
        raise PopulationCampaignError(
            "retired attempt's recorded resource charge differs"
        )
    if not resume and not read_only:
        root.mkdir()
        (root / "phases").mkdir()
        (root / "phase_controls").mkdir()
        publish_population_json(
            root / _CAMPAIGN,
            {
                "schema_version": schema,
                "source_revision": source_revision,
                "design": dict(design),
                "design_digest": inputs.config_digest,
                "environment": environment,
                "geometry_cpu_seconds": geometry_cpu_seconds,
                "ram_capacity_bytes": ram_bytes,
                "prior_attempt": prior_attempt,
            },
        )
    return campaign
