"""Reconstruct and authenticate the approved V4.8 diagnostic profiling matrix."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    load_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationAllocation,
    PopulationCell,
    PopulationLevel,
    frozen_population_task_ids,
    iter_population_cells,
    population_allocation,
)
from inequality_mechanisms.experiments.v4.population_bank_artifact import (
    load_population_geometry_bank,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    ALL_COLUMNS,
    NUMERICAL_COLUMNS,
    PopulationPhase,
    calibration_phases,
    population_campaign_design,
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PHASE_MANIFEST_SCHEMA,
)

_PACKET = Path("docs/software/planning/codex/V4_8_CONTINUATION")
_PRIOR_PACKET = _PACKET.with_name("V4_8_PHASE_B")
PROFILE_MANIFEST = _PACKET / "PROFILE_MANIFEST.json"
PROFILE_CAMPAIGN_ID = "v4.7_fine_budget_profile_v1"

_SLOT_CPU_SECONDS = {
    "a": 6_000,
    "b1": 18_000,
    "b2": 18_000,
    "c": 15_000,
    "d": 5_000,
    "e": 2_800,
}
PROFILE_SLOT_NAMES = tuple(_SLOT_CPU_SECONDS)
_GIB = 1024**3
_MIXED_COLUMNS = ("planning", "flow")
_PAIR_PREFIXES = {
    "b1": "pair_020e911d",
    "b2": "pair_a0034893",
    "c": "pair_a15ec319",
    "d1": "pair_727ba5f4",
    "d2": "pair_2276d867",
}
_OVERLAY_TASKS = ("neutral_003", "neutral_025", "application_006", "application_063")
_REFINEMENT_ONLY_TASKS = (
    "neutral_000",
    "neutral_063",
    "application_000",
    "application_025",
)
_CONFIGURATION_HASHES = {
    "configs/v4/integrated_evaluation_v1.json": (
        "f6da2e07c4e4e6ae2642aa9c1198bbf1921eead5e35b7f7b9047ab10945f8685"
    ),
    "configs/v4/integrated_task_bank_v1.json": (
        "fe52833119900220ac2ca45b2ff23149fe9f5307bf34659799cb11d2071de432"
    ),
    "configs/v4/paired_population_geometry_bank_v1.json.gz": (
        "7adeb8ff5d4aa0b0f4ef9a5709c676cc4cf7671f05dda74dfafab743099a095a"
    ),
}
_PROTOCOL_HASHES = {
    str(
        _PACKET / "RESOURCE_BUDGET_PROPOSAL.md"
    ): "3af5e5fbed2c7b698138fdd4d4b6f57d03107ac634bf2c1a8c8c7e5bbb2fb820",
    str(
        _PACKET / "verification/workload.json"
    ): "f1e3d388c42e7e338e733b95648ef42ab11bfbf052459f9bbc65a17283dbcfcd",
    str(
        _PACKET / "verification/costs.json"
    ): "bf50a625b72f29894f8258e400279c63e3af5939ac4ee1d2a4cfb9ffc894d685",
    str(
        _PRIOR_PACKET / "PHASE_C_MIXED_RETRY_RESULT.md"
    ): "15314b675a469a69c991bce7bc9197b1c929816e550d56000f4a28fcfa72e507",
}
_DESIGN_DIGEST = "406e8f439fe015a1d0def148805dcce12b9a09c08e0422af4310a62ebb93998a"


class ProfileRosterError(ValueError):
    """An approved profiling input or roster identity has changed."""


@dataclass(frozen=True, slots=True)
class ProfilePhase:
    """One pair and resolution in native task/arm/policy emission order."""

    phase_id: str
    cells: tuple[PopulationCell, ...]
    replay: bool = False
    interrupt_after: int | None = None

    def manifest_entry(self) -> dict[str, Any]:
        first = self.cells[0]
        attempts = ["primary"]
        if self.interrupt_after is not None:
            attempts.append("resume")
        if self.replay:
            attempts.append("fresh_replay")
        return {
            "phase_id": self.phase_id,
            "pair_id": first.pair_id,
            "stratum": first.stratum,
            "cohort": first.cohort,
            "level": first.level.to_dict(),
            "resolution_id": first.resolution_id,
            "solver_seed": first.seed,
            "n_cells": len(self.cells),
            "cells_by_column": dict(Counter(cell.column_id for cell in self.cells)),
            "ordered_task_ids": list(
                dict.fromkeys(cell.task_id for cell in self.cells)
            ),
            "ordered_cell_ids_sha256": ordered_cell_ids_sha256(self.cells),
            "interrupt_after": self.interrupt_after,
            "replay": self.replay,
            "attempt_order": attempts,
        }


@dataclass(frozen=True, slots=True)
class ProfileRoster:
    """Authenticated input banks and all six prospective profiling slots."""

    geometry: dict[str, Any]
    tasks: dict[str, Any]
    design_digest: str
    manifest: dict[str, Any]
    slots: dict[str, tuple[ProfilePhase, ...]]


def ordered_cell_ids_sha256(cells: Sequence[PopulationCell]) -> str:
    """Hash each lowercase hexadecimal cell ID followed by a single LF."""
    return hashlib.sha256(
        "".join(f"{cell.cell_id}\n" for cell in cells).encode()
    ).hexdigest()


def _resolve_pairs(
    geometry: dict[str, Any], allocation: PopulationAllocation
) -> dict[str, str]:
    calibration_ids = allocation.pairs_by_cohort["calibration"]
    selected: dict[str, str] = {}
    for tag, prefix in _PAIR_PREFIXES.items():
        matches = [pair for pair in calibration_ids if pair.startswith(prefix)]
        if len(matches) != 1:
            raise ProfileRosterError(f"expected one calibration pair for {prefix}")
        selected[tag] = matches[0]
    gains = {
        row["pair_id"]: row["descriptors"]["min_abs_gain"]
        for row in geometry["pairs"]
        if row["pair_id"] in calibration_ids
    }
    strata = allocation.stratum_of_pair
    if (
        len(set(selected.values())) != len(selected)
        or {tag: strata[selected[tag]] for tag in ("b2", "c", "d1", "d2")}
        != {"b2": 3, "c": 2, "d1": 0, "d2": 3}
        or strata[selected["b1"]] == strata[selected["b2"]]
        or any(
            gains[selected["b2"]] >= gains[pair]
            for pair in calibration_ids
            if pair != selected["b2"]
        )
    ):
        raise ProfileRosterError("calibration pair selection differs from approval")
    return selected


def _build_profile_roster(repo: Path) -> ProfileRoster:
    """Rebuild the proposal from the frozen, pre-outcome source and banks."""
    for name, digest in (_CONFIGURATION_HASHES | _PROTOCOL_HASHES).items():
        if sha256_file(repo / name) != digest:
            raise ProfileRosterError(f"frozen profiling input changed: {name}")

    geometry = load_population_geometry_bank(repo)
    tasks = load_integrated_task_bank(repo)
    integrated = load_integrated_evaluation(repo)
    design = population_campaign_design(
        task_bank_digest=tasks["sha256"],
        geometry_bank_digest=geometry["sha256"],
        integrated_config=integrated,
    )
    digest = population_digest(design)
    if digest != _DESIGN_DIGEST:
        raise ProfileRosterError("frozen population design changed")

    allocation = population_allocation(geometry)
    calibration_ids = allocation.pairs_by_cohort["calibration"]
    selected = _resolve_pairs(geometry, allocation)
    task_ids = frozen_population_task_ids(tasks)
    refinements = tuple(
        task for task in task_ids if task in (*_OVERLAY_TASKS, *_REFINEMENT_ONLY_TASKS)
    )
    _, middle, fine = calibration_phases(design, finer_columns=_MIXED_COLUMNS)
    middle = replace(middle, columns=_MIXED_COLUMNS)
    four_column = PopulationPhase(
        "c_four_column",
        "calibration",
        "profile_conditional_production",
        PopulationLevel(65, 32, 0.01, 0.005),
        ALL_COLUMNS,
    )
    refinement = PopulationPhase(
        "d_refinement",
        "calibration",
        "profile_conditional_refinement",
        PopulationLevel(129, 32, 0.005, 0.0025),
        NUMERICAL_COLUMNS,
    )

    def phase(
        phase_id: str,
        pair: str,
        layout: PopulationPhase,
        chosen_tasks: tuple[str, ...],
        *,
        replay: bool = False,
        interrupt_after: int | None = None,
    ) -> ProfilePhase:
        cells = tuple(
            cell
            for cell in iter_population_cells(
                replace(allocation, pairs_by_cohort={"calibration": (pair,)}),
                campaign_id=PROFILE_CAMPAIGN_ID,
                task_ids=task_ids,
                cohort=layout.cohort,
                resolution_id=layout.resolution_id,
                level=layout.level,
                calibration_columns=layout.columns,
            )
            if cell.task_id in chosen_tasks
        )
        return ProfilePhase(phase_id, cells, replay, interrupt_after)

    slots = {
        "a": (
            *(
                phase(f"a_middle_{pair[5:13]}", pair, middle, _OVERLAY_TASKS)
                for pair in calibration_ids
                if pair != selected["c"]
            ),
            *(
                phase(f"a_fine_{pair[5:13]}", pair, fine, _OVERLAY_TASKS)
                for pair in calibration_ids
                if pair not in (selected["b1"], selected["b2"])
            ),
        ),
        "b1": (phase("b1_fine", selected["b1"], fine, task_ids, replay=True),),
        "b2": (phase("b2_fine", selected["b2"], fine, task_ids, replay=True),),
        "c": (
            phase(
                four_column.phase_id, selected["c"], four_column, task_ids, replay=True
            ),
        ),
        "d": (
            phase(
                "d1_refinement",
                selected["d1"],
                refinement,
                refinements,
                replay=True,
                interrupt_after=64,
            ),
            phase(
                "d2_refinement", selected["d2"], refinement, refinements, replay=True
            ),
        ),
        "e": (),
    }

    manifest = {
        "schema_version": "v4.8.budget_profile_manifest.v1",
        "campaign_id": PROFILE_CAMPAIGN_ID,
        "authorization": {
            "scope": "resource_profiling_only",
            "fine_calibration_admitted": False,
            "c4_admitted": False,
            "scientific_campaign_cells_added": 0,
        },
        "caps": {
            "aggregate_cpu_seconds": sum(_SLOT_CPU_SECONDS.values()),
            "retained_bytes": 3 * _GIB,
            "combined_bytes": 6 * _GIB,
            "max_rss_bytes": 4 * _GIB,
            "max_ram_fraction": 0.5,
        },
        "runtime": {
            "workers": 1,
            "blas_threads": 1,
            "same_verified_host_and_volume": True,
            "native_archive_schema": PHASE_MANIFEST_SCHEMA,
            "edge_n_samples": 32,
            "flow_horizon": 20.0,
        },
        "design_digest": digest,
        "geometry_bank_digest": geometry["sha256"],
        "task_bank_digest": tasks["sha256"],
        "frozen_configuration_sha256": dict(_CONFIGURATION_HASHES),
        "frozen_protocol_sha256": dict(_PROTOCOL_HASHES),
        "ordered_calibration_pair_ids": list(calibration_ids),
        "ordered_slots": list(PROFILE_SLOT_NAMES),
        "prior_observations": {
            "completed_fine_pair_id": selected["b1"],
            "completed_fine_pair_charged_cpu_seconds": 18_674,
            "censored_fine_astar_cpu_seconds_lower_bound": 257.523927,
        },
        "slots": {
            tag: {
                "registered_root": f"results/v4_review/v4_7_fine_budget_profile_{tag}",
                "cpu_seconds": _SLOT_CPU_SECONDS[tag],
                "phases": [item.manifest_entry() for item in slot],
            }
            for tag, slot in slots.items()
        },
    }
    return ProfileRoster(geometry, tasks, digest, manifest, slots)


def load_profile_roster(repo: Path) -> ProfileRoster:
    """Fail before running work if the committed manifest or any input drifts."""
    retained = read_population_json(repo / PROFILE_MANIFEST)
    roster = _build_profile_roster(repo)
    if strict_json(retained, indent=None) != strict_json(roster.manifest, indent=None):
        raise ProfileRosterError("profiling manifest differs from the approved roster")
    return replace(roster, manifest=retained)
