"""Rebuild frozen V4.7 cell rosters without executing or opening outcomes."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
from collections import Counter
from dataclasses import replace
from itertools import product
from pathlib import Path

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    load_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    frozen_population_task_ids,
    population_allocation,
)
from inequality_mechanisms.experiments.v4.population_bank_artifact import (
    load_population_geometry_bank,
)
from inequality_mechanisms.experiments.v4.population_campaign import (
    _INTERRUPT_AFTER_EMISSIONS,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    POPULATION_RESULT_ROOT,
    calibration_phases,
    fine_calibration_columns,
    freeze_numerical_choice,
    population_campaign_design,
    population_digest,
    post_calibration_phases,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    PopulationCampaign,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PHASE_MATRIX_SCHEMA,
)

PREFIX = Path(
    "docs/software/planning/codex/V4_8_COMPLETION/verification/v4_7_calibration_prefix"
)
PHASE_A = Path(
    "docs/software/planning/codex/V4_8_CERTIFICATION_FOLLOWUP/phase_b_manifest.json"
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_bytes())


def git_head(repo: Path) -> str:
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo, text=True
    ).strip()


def json_line(value: object) -> bytes:
    return (strict_json(value, indent=None) + "\n").encode()


def selected_level_scenarios(design: dict, adjacent: dict, finer_columns: tuple):
    """Exercise only gate predicates to find possible levels, without trial data."""
    for gates in product((False, True), repeat=len(finer_columns)):
        predicates = {
            column: {"column": column, "passes": passes, "counts": {}}
            for column, passes in zip(finer_columns, gates, strict=True)
        }
        decision = freeze_numerical_choice(
            design, coarse_to_middle=adjacent, middle_to_fine=predicates
        )
        if decision["status"] == "selected":
            # The hypothetical decision digest is used by the phase factory and
            # is never emitted. A real selected config digest must bind outcomes.
            yield decision


def reconstruct(repo: Path, gates: Path | None) -> dict:
    revision = git_head(repo)
    tasks = load_integrated_task_bank(repo)
    geometry = load_population_geometry_bank(repo)
    inherited = load_integrated_evaluation(repo)
    design = population_campaign_design(
        task_bank_digest=tasks["sha256"],
        geometry_bank_digest=geometry["sha256"],
        integrated_config=inherited,
    )
    allocation = population_allocation(geometry)
    manifest = read_json(repo / PHASE_A)
    disposition = read_json(repo / PREFIX / "calibration_disposition.json")
    design_sha = population_digest(design)
    require(
        design_sha
        == disposition["design_digest"]
        == manifest["scientific_design_digest"],
        "Frozen design identity changed",
    )
    for path, digest in manifest["frozen_configuration_sha256"].items():
        require(
            sha256((repo / path).read_bytes()) == digest,
            f"Configuration changed: {path}",
        )

    receipt_path = PREFIX / "adjacent_numerical_replay.json.gz"
    adjacent_raw = gzip.decompress((repo / receipt_path).read_bytes())
    adjacent = json.loads(adjacent_raw)["coarse_to_middle"]
    require(
        sha256(adjacent_raw) == disposition["receipt_sha256"]
        and population_digest(adjacent) == disposition["comparison_sha256"]
        and {
            column: {key: value for key, value in report.items() if key != "records"}
            for column, report in adjacent.items()
        }
        == disposition["adjacent_comparison"],
        "Frozen adjacent comparison identity changed",
    )
    finer_columns = fine_calibration_columns(design, adjacent)
    require(
        list(finer_columns) == disposition["required_fine_columns"],
        "Fine columns changed",
    )
    coarse, middle, fine = calibration_phases(design, finer_columns=finer_columns)
    choices = list(selected_level_scenarios(design, adjacent, finer_columns))
    require(
        len(choices) == 1, "Expected one conditional selected level using this prefix"
    )
    choice = choices[0]
    pilot, production, heldout, refinement = post_calibration_phases(design, choice)
    replay = replace(pilot, phase_id="pilot_interrupted_replay")

    # Borrow the CLI runtime's exact case enumeration without opening any campaign.
    campaign = PopulationCampaign(
        root=repo / POPULATION_RESULT_ROOT,
        source_revision=revision,
        design=design,
        environment={},
        geometry=geometry,
        tasks=tasks,
        allocation=allocation,
        geometry_cpu_seconds=0,
        ram_capacity_bytes=0,
    )
    fine_inventory_path = PREFIX / "unexecuted_fine_cell_ids.jsonl.gz"
    frozen_fine_gzip = (repo / fine_inventory_path).read_bytes()
    require(
        sha256(frozen_fine_gzip)
        == disposition["unexecuted_fine_cell_inventory_file_sha256"],
        "Frozen fine ID inventory file changed",
    )
    frozen_ids = [
        json.loads(line) for line in gzip.decompress(frozen_fine_gzip).splitlines()
    ]

    scientific_ids = set()
    pilot_ids = []
    total_attempt_ids = hashlib.sha256()
    total_science_ids = hashlib.sha256()
    phases = {}
    for phase in (fine, pilot, replay, production, heldout, refinement):
        is_fine = phase == fine
        is_scientific = phase != replay
        column_counts = Counter(dict.fromkeys(phase.counts(), 0))
        pairs = {}
        ids = []
        cell_id_hash = hashlib.sha256()
        cell_bank_hash = hashlib.sha256()
        base_roster_hash = hashlib.sha256()
        attempt_identity_hash = hashlib.sha256()
        for cell in campaign.cells(phase):
            cell_id = cell.cell_id
            ids.append(cell_id)
            id_line = (cell_id + "\n").encode()
            cell_id_hash.update(id_line)
            total_attempt_ids.update(id_line)
            attempt_identity_hash.update(json_line([phase.phase_id, cell_id]))
            if is_scientific:
                total_science_ids.update(id_line)
            column_counts[cell.column_id] += 1
            pairs.setdefault(cell.pair_id, hashlib.sha256()).update(id_line)
            payload = cell.to_dict()
            cell_bank_hash.update(
                json_line(
                    {
                        "schema_version": PHASE_MATRIX_SCHEMA,
                        "cell_id": cell_id,
                        "cell": payload,
                    }
                )
            )
            del payload["level"]
            base_roster_hash.update(json_line(payload))
        require(len(set(ids)) == len(ids), f"Duplicate cell IDs in {phase.phase_id}")
        require(
            dict(column_counts) == phase.counts(),
            f"Count mismatch for {phase.phase_id}",
        )
        if is_fine:
            require(
                ids == frozen_ids
                and len(ids) == disposition["n_unexecuted_fine_cells"]
                and cell_id_hash.hexdigest()
                == disposition["unexecuted_fine_cell_ids_sha256"],
                "Frozen ordered fine roster changed",
            )
        if phase == pilot:
            pilot_ids = ids
        if phase == replay:
            require(
                ids == pilot_ids,
                "Interrupted replay does not preserve pilot cells in order",
            )
        if is_scientific:
            require(
                scientific_ids.isdisjoint(ids), f"Phase overlap in {phase.phase_id}"
            )
            scientific_ids.update(ids)
        phases[phase.phase_id] = {
            "identity_scope": "frozen"
            if is_fine
            else "conditional_on_calibration_selection",
            "cohort": phase.cohort,
            "resolution_id": phase.resolution_id,
            "level": phase.level.to_dict(),
            "n_attempts": len(ids),
            "n_distinct_scientific_cells": len(ids) if is_scientific else 0,
            "attempts_by_column": dict(column_counts),
            "n_pairs": len(pairs),
            "cells_ordered_sha256": cell_id_hash.hexdigest(),
            "native_cell_bank_sha256": cell_bank_hash.hexdigest(),
            "ordered_roster_excluding_level_sha256": base_roster_hash.hexdigest(),
            "ordered_phase_and_cell_ids_sha256": attempt_identity_hash.hexdigest(),
            "first_cell_id": ids[0],
            "last_cell_id": ids[-1],
        }
        if is_fine:
            phases[phase.phase_id]["ordered_pair_inventory"] = [
                {"pair_id": pair, "cells_ordered_sha256": digest.hexdigest()}
                for pair, digest in pairs.items()
            ]
    attempts = sum(phase["n_attempts"] for phase in phases.values())
    if gates is not None:
        snapshot = read_json(gates)["last_recorded_scientific_remaining_cells"]
        phase_names = {
            "fine_calibration": fine.phase_id,
            "interrupted_pilot_replay": replay.phase_id,
        }
        observed = {
            key: phases[phase_names.get(key, key)]["n_attempts"]
            for key in snapshot
            if key != "total"
        }
        require(
            {**observed, "total": attempts} == snapshot,
            "Continuation gate attempt counts differ",
        )

    task_ids = frozen_population_task_ids(tasks)
    return {
        "source_revision": revision,
        "source_generator": "PopulationCampaign.cells / iter_population_cells",
        "scientific_execution": False,
        "heldout_outcomes_opened": False,
        "registered_corrective_root": POPULATION_RESULT_ROOT,
        "registered_corrective_root_exists": campaign.root.exists()
        or campaign.root.is_symlink(),
        "design": design,
        "design_sha256": design_sha,
        "coarse_to_middle_receipt": receipt_path.as_posix(),
        "coarse_to_middle_comparison_sha256": population_digest(adjacent),
        "fine_inventory_file": fine_inventory_path.as_posix(),
        "fine_inventory_file_sha256": sha256(frozen_fine_gzip),
        "coarse_and_middle_scheduled_cells": {
            phase.phase_id: phase.counts() for phase in (coarse, middle)
        },
        "allocation": {
            "frozen_accepted_pairs": len(geometry["pairs"]),
            "cohort_counts_including_unused": {
                cohort: len(ids) for cohort, ids in allocation.pairs_by_cohort.items()
            },
            "ordered_cohort_pair_ids_sha256": {
                cohort: sha256("".join(f"{pair}\n" for pair in ids).encode())
                for cohort, ids in allocation.pairs_by_cohort.items()
            },
            "heldout_refinement_pair_ids_sha256": sha256(
                "".join(
                    f"{pair}\n" for pair in allocation.heldout_refinement_pairs
                ).encode()
            ),
        },
        "task_ids_ordered_sha256": sha256(
            "".join(f"{task}\n" for task in task_ids).encode()
        ),
        "conditional_selected_indices": choice["selected_ladder_indices"],
        "selected_numerical_config_digest": None,
        "post_calibration_conditions": (
            "Planning and flow must pass the frozen middle-to-fine tests. "
            "This gives the only selection consistent with the retained comparison. "
            "Post-calibration cell IDs apply if those gates pass. "
            "The configuration digest awaits actual results."
        ),
        "pilot_replay": {
            "role": "interrupted/resumed reproducibility exercise",
            "interrupt_after_emissions": _INTERRUPT_AFTER_EMISSIONS,
            "same_ordered_cell_ids_as_primary_pilot": True,
        },
        "phase_order": list(phases),
        "phases": phases,
        "total_planned_remaining_attempts": attempts,
        "total_distinct_scientific_cells_across_planned_remaining_attempts": len(
            scientific_ids
        ),
        "aggregate_hash_scope": "Conditional on selecting the specified levels.",
        "ordered_attempt_cell_ids_sha256": total_attempt_ids.hexdigest(),
        "ordered_distinct_scientific_cell_ids_sha256": total_science_ids.hexdigest(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Review checkout")
    parser.add_argument(
        "--gates", type=Path, help="Optional continuation gates JSON to check"
    )
    args = parser.parse_args()
    print(strict_json(reconstruct(args.repo.resolve(strict=True), args.gates)))


if __name__ == "__main__":
    main()
