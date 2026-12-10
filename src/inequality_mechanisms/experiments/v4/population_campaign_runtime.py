"""Guarded campaign identity, resource limits, and population phase integration."""

from __future__ import annotations

import importlib.metadata
import math
import os
import platform
import re
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.audits.v4_production_guard import (
    CampaignInputs,
    ProductionIdentity,
    preflight_fresh_generation,
    preflight_incomplete_campaign,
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
)
from inequality_mechanisms.experiments.v4.population_evaluation import (
    PopulationEvaluator,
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

_PROGRESS = Path("docs/software/planning/codex/V4_8_COMPLETION/progress.json")
_CAMPAIGN = "campaign_identity.json"
_PHASE_MANIFEST = "phase_manifest.json"
_METADATA_LIMIT = 16 * 1024**2
_HEX_REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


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


def _environment() -> dict[str, Any]:
    return {
        "schema_version": "v4.7.population_environment.v1",
        "python": sys.version,
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "packages": {
            name: importlib.metadata.version(name) for name in ("numpy", "scipy")
        },
        "population_ompl": "outside_frozen_primary_matrix",
    }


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


def open_population_campaign(
    repo_root: Path,
    *,
    resume: bool,
    geometry_cpu_seconds: float | None = None,
    read_only: bool = False,
) -> PopulationCampaign:
    """Verify the accepted predecessors and the exact clean production source."""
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
    environment = _environment()
    ram_bytes = _capacity_bytes()
    schema = "v4.7.population_campaign_identity.v1"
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
            },
        )
    return campaign
