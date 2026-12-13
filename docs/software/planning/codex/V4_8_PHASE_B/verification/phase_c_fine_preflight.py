"""Read-only rehearsal of the exact Phase C workload and admission gate."""

from __future__ import annotations

import gzip
import hashlib
import json
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from itertools import groupby
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    load_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    frozen_population_task_ids,
    iter_population_cells,
    population_allocation,
)
from inequality_mechanisms.experiments.v4.population_bank_artifact import (
    load_population_geometry_bank,
)
from inequality_mechanisms.experiments.v4.population_campaign import (
    IncompletePopulationCampaign,
    _require_projection,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    calibration_phases,
    fine_calibration_columns,
    population_campaign_design,
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    _capacity_bytes,
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    PRODUCTION_CACHE_REGIME,
    capture_population_environment,
    resource_execution_identity,
)
from inequality_mechanisms.experiments.v4.population_phase_b import (
    PHASE_A_MANIFEST,
    PRIOR_PREFIX,
    REGISTERED_ROOT,
)
from inequality_mechanisms.experiments.v4.population_resource_projection import (
    project_population_work,
    resource_work,
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _ordered_id_hash(ids: Sequence[str]) -> str:
    return hashlib.sha256(
        "".join(f"{identity}\n" for identity in ids).encode()
    ).hexdigest()


def _phase_b_readback(repo: Path) -> dict[str, Any]:
    packet = repo / "docs/software/planning/codex/V4_8_PHASE_B"
    receipt = packet / "verification/readback.json"
    output = subprocess.check_output(
        [
            sys.executable,
            str(packet / "verify_diagnostic.py"),
            str(repo / REGISTERED_ROOT),
        ],
        cwd=repo,
    )
    _require(
        output == receipt.read_bytes(),
        "Phase B readback differs from its committed receipt",
    )
    return read_population_json(receipt)


def _pair_inventory(cells: Sequence[PopulationCell]) -> list[dict[str, Any]]:
    pairs = []
    for (pair_id, level), grouped in groupby(cells, key=lambda c: (c.pair_id, c.level)):
        rows = list(grouped)
        pairs.append(
            {
                "pair_id": pair_id,
                "level": level.to_dict(),
                "distinct_tasks": len({row.task_id for row in rows}),
                "cells_by_column": dict(Counter(row.column_id for row in rows)),
                "cells": len(rows),
                "ordered_cell_ids_sha256": _ordered_id_hash(
                    [row.cell_id for row in rows]
                ),
            }
        )
    return pairs


def rehearse(repo: Path) -> dict[str, Any]:
    manifest = read_population_json(repo / PHASE_A_MANIFEST)
    for path, digest in manifest["frozen_configuration_sha256"].items():
        _require(
            sha256_file(repo / path) == digest, f"Frozen configuration changed: {path}"
        )

    geometry = load_population_geometry_bank(repo)
    tasks = load_integrated_task_bank(repo)
    design = population_campaign_design(
        task_bank_digest=tasks["sha256"],
        geometry_bank_digest=geometry["sha256"],
        integrated_config=load_integrated_evaluation(repo),
    )
    disposition = read_population_json(
        repo / PRIOR_PREFIX / "calibration_disposition.json"
    )
    design_digest = population_digest(design)
    _require(
        design_digest
        == disposition["design_digest"]
        == manifest["scientific_design_digest"],
        "Rebuilt campaign design differs from the settled design",
    )
    adjacent_raw = gzip.decompress(
        (repo / PRIOR_PREFIX / "adjacent_numerical_replay.json.gz").read_bytes()
    )
    _require(
        hashlib.sha256(adjacent_raw).hexdigest() == disposition["receipt_sha256"],
        "Settled adjacent replay receipt digest changed",
    )
    adjacent = json.loads(adjacent_raw)["coarse_to_middle"]
    _require(
        population_digest(adjacent) == disposition["comparison_sha256"],
        "Settled adjacent comparison digest changed",
    )
    columns = fine_calibration_columns(design, adjacent)
    _require(
        list(columns) == disposition["required_fine_columns"] == ["planning", "flow"],
        "Required fine columns differ from the settled decision",
    )
    phase = calibration_phases(design, finer_columns=columns)[2]

    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo, text=True
    ).strip()
    clean = not subprocess.check_output(
        ["git", "status", "--porcelain"], cwd=repo, text=True
    ).strip()
    environment = capture_population_environment()
    cells = list(
        iter_population_cells(
            population_allocation(geometry),
            campaign_id=design["campaign_id"],
            task_ids=frozen_population_task_ids(tasks),
            cohort=phase.cohort,
            resolution_id=phase.resolution_id,
            level=phase.level,
            calibration_columns=phase.columns,
        )
    )
    ids = [cell.cell_id for cell in cells]
    inventory = repo / PRIOR_PREFIX / "unexecuted_fine_cell_ids.jsonl.gz"
    _require(
        sha256_file(inventory)
        == disposition["unexecuted_fine_cell_inventory_file_sha256"],
        "Fine inventory file digest changed",
    )
    with gzip.open(inventory, "rt", encoding="utf-8") as stream:
        frozen_ids = [json.loads(line) for line in stream]
    count = len(ids)
    id_digest = _ordered_id_hash(ids)
    _require(
        ids == frozen_ids
        and count == len(set(ids)) == disposition["n_unexecuted_fine_cells"]
        and id_digest == disposition["unexecuted_fine_cell_ids_sha256"],
        "Rebuilt ordered fine roster differs from the frozen inventory",
    )
    pairs = _pair_inventory(cells)
    task_keys = {(cell.pair_id, cell.level, cell.task_id) for cell in cells}

    diagnostic = _phase_b_readback(repo)
    diagnostic_cells = diagnostic["ordered_cells"]
    full_ordinals = {cell_id: ordinal for ordinal, cell_id in enumerate(ids)}
    _require(
        all(row["cell_id"] in full_ordinals for row in diagnostic_cells),
        "Phase B observations are not anchored to their frozen fine cells",
    )
    diagnostic_pair = diagnostic_cells[0]["pair_id"]
    rehearsal_pair = next(pair for pair in pairs if pair["pair_id"] == diagnostic_pair)
    settlement = diagnostic["resource_settlement"]
    remaining_cpu = settlement["remaining_campaign_cpu_seconds"]
    remaining_bytes = settlement["remaining_campaign_artifact_bytes"]
    reserves = {
        key: manifest["caps"][key]
        for key in (
            "reserved_independent_replay_cpu_seconds",
            "reserved_closeout_cpu_seconds",
        )
    }

    identity = resource_execution_identity(
        environment,
        source_revision=revision,
        design_digest=design_digest,
        workers=design["workers"],
        cache_regime=PRODUCTION_CACHE_REGIME,
    )
    digest = population_digest(identity)
    projection = project_population_work(
        (phase,),
        execution_digest=digest,
        execution_identity=identity,
        profiles=(),
        spent_cpu_seconds=design["max_cpu_seconds"] - remaining_cpu,
        retained_bytes=design["max_artifact_bytes"] - remaining_bytes,
        spent_peak_rss_bytes=settlement["worker_supervisor_settlement"][
            "aggregate_rss_upper_bound_bytes"
        ],
        available_ram_bytes=_capacity_bytes(),
        workers=design["workers"],
    )
    try:
        _require_projection(projection)
    except IncompletePopulationCampaign as exc:
        blocker = exc.detail["reason"]
    else:
        raise ValueError("Fine resource gate admitted work without profiles")

    comparisons = []
    for row in projection["workload"]:
        mixed = row["work"]
        split = resource_work(
            column=mixed["column"],
            policy=mixed["policy"],
            cohort=phase.cohort,
            level=phase.level,
            execution_digest=digest,
            phase_columns=(mixed["column"],),
        ).to_dict()
        comparisons.append(
            {
                "policy": mixed["policy"],
                "same_runtime_work_keys_match": mixed == split,
                "split_phase_columns": list(split["phase_columns"]),
                "split_numerical_inputs": split["numerical_inputs"],
            }
        )

    return {
        "schema_version": "v4.8.phase_c_fine_workload_rehearsal.v1",
        "scope": "Read-only roster verification and resource gate rehearsal.",
        "scientific_execution": False,
        "source_revision": revision,
        "source_worktree_clean": clean,
        "phase_id": phase.phase_id,
        "phase_columns": list(columns),
        "design_digest": design_digest,
        "ordered_cell_ids_sha256": id_digest,
        "cold_pair_level_setups_one_uninterrupted_pass": len(pairs),
        "pair_level_task_preparations_one_uninterrupted_pass": len(task_keys),
        "pairs": pairs,
        "future_mixed_rehearsal_candidate": {
            **rehearsal_pair,
            "basis": "Phase B's frozen pair, extended to every frozen task.",
            "approved_cpu_cap_seconds": None,
        },
        "phase_b_comparison": {
            "archived_execution_digest": read_population_json(
                repo / REGISTERED_ROOT / "launch.json"
            )["execution_digest"],
            "observations": len(diagnostic_cells),
            "full_fine_ordinals_zero_based_in_diagnostic_order": [
                full_ordinals[row["cell_id"]] for row in diagnostic_cells
            ],
            "pair_archives_by_separate_phase": {
                key: len(row["pair_archives"])
                for key, row in diagnostic["published_archives"].items()
            },
            "work_key_comparison_holding_runtime_equal": comparisons,
        },
        "settled_allowance": {
            "remaining_cpu_seconds": remaining_cpu,
            "remaining_artifact_bytes": remaining_bytes,
            "reserves": reserves,
            "remaining_cpu_seconds_after_reserves": remaining_cpu
            - sum(reserves.values()),
            "rss_basis": "Observed Phase B peak only.",
        },
        "admission_blocker": blocker,
        "projection": projection,
    }


if __name__ == "__main__":
    print(strict_json(rehearse(CANONICAL_REPO_ROOT)), end="")
