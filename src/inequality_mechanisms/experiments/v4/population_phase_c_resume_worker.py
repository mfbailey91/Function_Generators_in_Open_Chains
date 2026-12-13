"""Resume a mixed-pair checkpoint from a metered, verified native copy."""

from __future__ import annotations

import hashlib
import math
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.paired_population_matrix import PopulationCell
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_evaluation import (
    PopulationEvaluator,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PopulationCellEmission,
    PopulationPhaseIdentity,
    PopulationPhaseLimits,
    PopulationPhaseProgress,
    _publish_json,
    iter_remaining_population_cell_ids,
    run_population_phase,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudget,
    open_phase_archive_file,
)
from inequality_mechanisms.experiments.v4.population_phase_b_worker import (
    _archive_replay,
    _evaluate,
    _Measurements,
)
from inequality_mechanisms.experiments.v4.population_phase_c_worker import (
    load_mixed_inputs,
    mixed_phase_identity,
    mixed_phase_limits,
)

_MIXED = "mixed"
_IDENTITY = Path("phase_identity.json")
_LEDGER = Path("phase_ledger.json")


class MixedResumeError(ValueError):
    """The mixed prefix no longer agrees with its authorized continuation."""


def resumed_native_limits(
    budget: PhaseBBudget, inherited_cpu_seconds: float
) -> PopulationPhaseLimits:
    """Set the cumulative native ceiling without charging inherited CPU twice."""
    if not math.isfinite(inherited_cpu_seconds) or inherited_cpu_seconds < 0:
        raise MixedResumeError("invalid inherited native CPU")
    return replace(
        mixed_phase_limits(budget),
        max_cpu_seconds=inherited_cpu_seconds + budget.worker_cpu_seconds,
    )


def _phase_custody(
    source: Path, members: Mapping[str, Any]
) -> dict[Path, dict[str, Any]]:
    expected = {}
    prefix = f"{_MIXED}/"
    for name, record in members.items():
        if not name.startswith(prefix):
            continue
        suffix = name.removeprefix(prefix)
        relative = Path(suffix)
        if (
            relative.is_absolute()
            or relative.as_posix() != suffix
            or relative == Path(".")
            or ".." in relative.parts
            or not isinstance(record, dict)
            or type(record.get("bytes")) is not int
            or record["bytes"] < 0
        ):
            raise MixedResumeError("invalid frozen mixed archive custody")
        expected[relative] = record
    actual = set()
    for path in source.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise MixedResumeError("unsafe predecessor archive member")
        if path.is_file():
            actual.add(path.relative_to(source))
    if set(expected) != actual or not {_IDENTITY, _LEDGER} <= actual:
        raise MixedResumeError("frozen mixed archive inventory changed")
    return expected


def _checked_control(path: Path, record: Mapping[str, Any]) -> dict[str, Any]:
    if sha256_file(path, max_bytes=record["bytes"]) != record["sha256"]:
        raise MixedResumeError(f"frozen mixed control changed: {path.name}")
    return read_population_json(path)


def _copy_member(source: Path, target: Path, record: Mapping[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    wanted = record["bytes"]
    with source.open("rb") as reader, open_phase_archive_file(target) as writer:
        while block := reader.read(1024**2):
            wanted -= len(block)
            if wanted < 0:
                raise MixedResumeError(f"frozen prefix member grew: {source.name}")
            digest.update(block)
            writer.write(block)
        if wanted != 0 or digest.hexdigest() != record["sha256"]:
            raise MixedResumeError(f"frozen prefix member changed: {source.name}")
        writer.flush()
        os.fsync(writer.fileno())


def _import_prefix(
    prior_root: Path,
    target: Path,
    *,
    prior_custody: Mapping[str, Any],
    prior_cursor: int,
    prior_remaining_ids_sha256: str,
    identity: PopulationPhaseIdentity,
    old_limits: PopulationPhaseLimits,
    budget: PhaseBBudget,
    cells: Sequence[PopulationCell],
    stop_requested: Callable[[], bool],
) -> tuple[PopulationPhaseLimits, float]:
    source = prior_root / _MIXED
    if (
        source.resolve(strict=True) != source
        or target.resolve() != target
        or source in target.parents
        or target in source.parents
        or target.exists()
        or target.is_symlink()
        or (source / "phase_manifest.json").exists()
        or not 0 < prior_cursor < len(cells)
    ):
        raise MixedResumeError("mixed continuation requires unaliased fresh copy")
    members = _phase_custody(source, prior_custody["members"])
    controls = _checked_control(source / _IDENTITY, members[_IDENTITY])
    ledger = _checked_control(source / _LEDGER, members[_LEDGER])
    if (
        controls["identity"] != identity.to_dict()
        or controls["identity_digest"] != identity.digest
        or controls["limits"] != old_limits.to_dict()
        or controls["limits_digest"] != old_limits.digest
        or ledger["next_cell_index"] != prior_cursor
        or ledger["completed_pairs"]
    ):
        raise MixedResumeError("historical mixed checkpoint identity changed")
    remaining = list(iter_remaining_population_cell_ids(source))
    suffix_digest = hashlib.sha256(
        "".join(f"{cell_id}\n" for cell_id in remaining).encode()
    ).hexdigest()
    if (
        remaining != [cell.cell_id for cell in cells[prior_cursor:]]
        or suffix_digest != prior_remaining_ids_sha256
    ):
        raise MixedResumeError("historical mixed checkpoint suffix changed")

    inherited_cpu = float(ledger["cpu_seconds"])
    new_limits = resumed_native_limits(budget, inherited_cpu)
    target.mkdir()
    # Publish the derived control last. Every other native member retains its
    # exact bytes, including the prior attempt_start and the cumulative ledger.
    for path, record in sorted(members.items()):
        if stop_requested():
            raise KeyboardInterrupt
        if path != _IDENTITY:
            _copy_member(source / path, target / path, record)
    payload = {
        **controls,
        "limits": new_limits.to_dict(),
        "limits_digest": new_limits.digest,
    }
    _publish_json(target / _IDENTITY, payload)
    return new_limits, inherited_cpu


def run_mixed_resume_worker(
    repo: Path,
    root: Path,
    *,
    prior_root: Path,
    prior_launch: Mapping[str, Any],
    prior_custody: Mapping[str, Any],
    prior_cursor: int,
    prior_remaining_ids_sha256: str,
    limits: PhaseBBudget,
    emit: Callable[[dict[str, Any]], None],
    stop_requested: Callable[[], bool],
    prior_native_limits_digest: str | None = None,
) -> dict[str, Any]:
    """Import the guarded native prefix, finish its suffix and replay it."""
    measurements = _Measurements(emit)
    phases: dict[str, Any] = {}
    replayed: list[str] = []
    try:
        with measurements.stage("load_verified_inputs", {}):
            inputs = load_mixed_inputs(repo)
        if stop_requested():
            raise KeyboardInterrupt
        measurements.phase = _MIXED
        phase = root / _MIXED
        identity = mixed_phase_identity(
            inputs,
            source_revision=prior_launch["source_revision"],
            environment_digest=prior_launch["execution_digest"],
        )
        if prior_native_limits_digest is None:
            old_limits = mixed_phase_limits(
                PhaseBBudget(**prior_launch["effective_limits"])
            )
        else:
            record = prior_custody["members"][f"{_MIXED}/{_IDENTITY}"]
            control = _checked_control(prior_root / _MIXED / _IDENTITY, record)
            old_limits = PopulationPhaseLimits(**control["limits"])
            if (
                control["limits_digest"] != old_limits.digest
                or old_limits.digest != prior_native_limits_digest
            ):
                raise MixedResumeError("retry predecessor native limits changed")
        with measurements.stage("import_verified_mixed_prefix", {}):
            native_limits, inherited_cpu = _import_prefix(
                prior_root,
                phase,
                prior_custody=prior_custody,
                prior_cursor=prior_cursor,
                prior_remaining_ids_sha256=prior_remaining_ids_sha256,
                identity=identity,
                old_limits=old_limits,
                budget=limits,
                cells=inputs.cells,
                stop_requested=stop_requested,
            )
        measurements.event(
            "mixed_prefix_imported",
            imported_cursor=prior_cursor,
            remaining_ids_sha256=prior_remaining_ids_sha256,
            inherited_native_cpu_seconds=inherited_cpu,
            inherited_native_limits_digest=old_limits.digest,
            resumed_native_limits_digest=native_limits.digest,
        )

        def evaluator() -> PopulationEvaluator:
            return PopulationEvaluator(
                inputs.geometry,
                inputs.tasks,
                config_digest=inputs.design_digest,
                planning_enabled=True,
                observer=measurements.stage,
            )

        primary = evaluator()

        def evaluate(cell: PopulationCell) -> PopulationCellEmission:
            if stop_requested():
                raise KeyboardInterrupt
            return _evaluate(primary, cell, measurements)

        def validate(
            cell: PopulationCell, outcome: Mapping[str, Any], blobs: Mapping[str, bytes]
        ) -> None:
            with measurements.stage("scientific_validation", {"cell_id": cell.cell_id}):
                primary.validate(cell, outcome, blobs)

        def progress(value: PopulationPhaseProgress) -> None:
            measurements.event("phase_progress", progress=value.to_dict())

        with measurements.stage("native_phase_generation", {}):
            result = run_population_phase(
                phase,
                identity=identity,
                cells=inputs.cells,
                evaluate=evaluate,
                validate=validate,
                limits=native_limits,
                resume=True,
                on_progress=progress,
                stop_requested=stop_requested,
                observer=measurements.stage,
            )
        summary = {key: value for key, value in result.items() if key != "phase_root"}
        phases[_MIXED] = summary
        measurements.event("phase_result", **summary)
        if result["status"] == "complete" and not stop_requested():
            del primary
            measurements.lane = "replay"
            if _archive_replay(
                phase,
                identity=identity,
                cells=inputs.cells,
                limits=native_limits,
                fresh=evaluator(),
                measures=measurements,
                stop_requested=stop_requested,
            ):
                replayed.append(_MIXED)
                measurements.event("phase_replay_verified")
    except KeyboardInterrupt:
        measurements.event("worker_interrupted")

    return {
        "status": "complete" if replayed else "incomplete",
        "phases": phases,
        "replay_verified_phases": replayed,
    }
