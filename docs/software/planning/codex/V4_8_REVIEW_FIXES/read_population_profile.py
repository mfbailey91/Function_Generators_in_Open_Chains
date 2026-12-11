"""Derive a resource disposition from the frozen workload and diagnostic journals."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from collections import Counter, defaultdict
from pathlib import Path

from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    ARTIFACT_BUDGET_BYTES,
    CPU_BUDGET_SECONDS,
    PopulationLevel,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    PopulationPhase,
)
from inequality_mechanisms.experiments.v4.population_resource_projection import (
    ResourceCosts,
    ResourceObservation,
    ResourceProfile,
    project_population_work,
    resource_work,
)

HERE = Path(__file__).resolve().parent
COMPONENTS = (
    "generation_cpu_seconds",
    "scientific_validation_cpu_seconds",
    "independent_replay_cpu_seconds",
    "shared_overhead_cpu_seconds",
)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def read_profile(journals, *, ram_capacity_bytes):
    plan_raw = (HERE / "profile_workload.json").read_bytes()
    plan = json.loads(plan_raw)
    attempts = []
    index = 0
    active = None
    ready = None
    observations = defaultdict(list)
    inventory = Counter(
        (cell["column_id"], cell["resolution_id"], cell["policy_id"])
        for cell in plan["cells"]
    )
    counts = defaultdict(Counter)
    for path in journals:
        raw = path.read_bytes()
        events = [json.loads(line) for line in raw.splitlines()]
        if (
            events[0]["event"] != "profile_started"
            or events[-1]["event"] != "profile_settled"
        ):
            raise ValueError("diagnostic attempt lacks a settled journal")
        if events[0]["plan_sha256"] != _sha(plan_raw):
            raise ValueError("diagnostic workload identity mismatch")
        settled = events[-1]
        charge = settled["supervisor_cpu_seconds"] + settled["child_cpu_seconds"]
        attempts.append(
            {
                "journal": path.name,
                "journal_sha256": _sha(raw),
                "log_bytes": len(raw),
                "source_revision": events[0]["source_revision"],
                "cpu_seconds": charge,
                "worker_exit_code": settled["exit_code"],
                "worker_error": next(
                    (row["reason"] for row in events if row["event"] == "worker_error"),
                    None,
                ),
                "wall_seconds": settled["elapsed_wall_seconds"],
            }
        )
        for row in events[1:-1]:
            event = row["event"]
            if event == "ready":
                if ready is not None:
                    raise ValueError("duplicate or resumed diagnostic execution")
                ready = row
            if event not in {"started", "completed", "censored"}:
                continue
            if ready is None or index >= len(plan["cells"]):
                raise ValueError("diagnostic evaluated an unscheduled cell")
            cell = plan["cells"][index]
            if row["index"] != index or row["cell_id"] != cell["cell_id"]:
                raise ValueError("diagnostic reordered or skipped a cell")
            if event == "started":
                if active is not None:
                    raise ValueError("diagnostic started another active cell")
                active = row
                continue
            if active is None:
                raise ValueError("diagnostic event has no preceding start")
            parameters = PopulationLevel(**cell["level"])
            work = resource_work(
                column=cell["column_id"],
                policy=cell["policy_id"],
                cohort=cell["cohort"],
                level=parameters,
                execution_digest=ready["execution_digest"],
                representation="diagnostic_in_memory_population_cell_encoding",
            )
            key = cell["column_id"], cell["resolution_id"], cell["policy_id"]
            if event == "completed":
                cost = ResourceCosts(
                    **{name: row[name] for name in COMPONENTS},
                    retained_bytes=row["serialized_cell_bytes"],
                    temporary_bytes=0,
                    peak_rss_bytes=row["peak_rss_bytes"],
                )
                observation = ResourceObservation(
                    cell["cell_id"], event, cost.cpu_seconds, cost
                )
                counts[key]["completed"] += 1
            else:
                observation = ResourceObservation(
                    cell["cell_id"], event, row["completion_cpu_lower_bound"]
                )
                counts[key]["censored"] += 1
            observations[work].append(observation)
            active = None
            index += 1
    if active is not None or ready is None:
        raise ValueError("diagnostic evidence is unsettled")
    measured_cpu = math.fsum(item["cpu_seconds"] for item in attempts)
    # Account for final journal flushing after the last supervisor CPU reading.
    charge = math.ceil(measured_cpu)
    log_bytes = sum(item["log_bytes"] for item in attempts)
    if charge > 1800 or log_bytes > 256 * 1024**2:
        raise ValueError("diagnostic exceeded its hard resource allocation")
    ledger = ready["ledger"]
    spent = ledger["previous_cpu_seconds"] + charge
    retained = ledger["previous_retained_bytes"] + log_bytes
    profiles = tuple(
        ResourceProfile(work, tuple(items)) for work, items in observations.items()
    )
    highest_rss = max(
        [ledger["prior_peak_rss_bytes"]]
        + [
            item.costs.peak_rss_bytes
            for group in observations.values()
            for item in group
            if item.costs is not None
        ]
    )
    fine = PopulationPhase(
        "calibration_2",
        "calibration",
        "calibration_level_2",
        PopulationLevel(
            **next(
                cell["level"]
                for cell in plan["cells"]
                if cell["resolution_id"] == "calibration_level_2"
            )
        ),
        ("planning", "flow"),
    )
    # These are observations from a narrow sample. No qualified bound is supplied.
    resource_projection = project_population_work(
        (fine,),
        execution_digest=ready["execution_digest"],
        profiles=profiles,
        spent_cpu_seconds=spent,
        retained_bytes=retained,
        spent_peak_rss_bytes=highest_rss,
        available_ram_bytes=ram_capacity_bytes,
    )
    totals = {
        "measured_diagnostic_cpu_seconds": measured_cpu,
        "charged_diagnostic_cpu_seconds_rounded_up": charge,
        "diagnostic_journal_bytes": log_bytes,
        "spent_campaign_cpu_seconds_including_diagnostic": spent,
        "retained_campaign_bytes_including_diagnostic_journals": retained,
        "remaining_cpu_seconds": CPU_BUDGET_SECONDS - spent,
        "remaining_artifact_bytes": ARTIFACT_BUDGET_BYTES - retained,
        "remaining_cpu_seconds_after_reserved_replay_and_closeout": (
            CPU_BUDGET_SECONDS
            - spent
            - ledger["replay_cpu_reserve_seconds"]
            - ledger["closeout_cpu_reserve_seconds"]
        ),
    }
    return {
        "ram_capacity_bytes_for_projection": ram_capacity_bytes,
        "schema_version": "v4.8.review_fix_resource_profile.v1",
        "frozen_candidate_workload_sha256": _sha(plan_raw),
        "frozen_candidate_cells": len(plan["cells"]),
        "diagnostic_execution_environment": ready["environment"],
        "diagnostic_execution_digest": ready["execution_digest"],
        "prior_campaign_ledger": ledger,
        "actual_budget_accounting": totals,
        "diagnostic_attempts": attempts,
        "sampling_scope": (
            "Frozen prefix, isolated from the campaign. The evaluator produced "
            "serialized cells in memory and independently repeated and validated "
            "the evaluation. The byte readings omit the production writer's "
            "archive framing, inventory, and filesystem overhead. Cell timings "
            "provide observed costs and censored lower bounds."
        ),
        "sample_coverage": [
            {
                "column": column,
                "resolution_id": level,
                "policy": policy,
                "intended_diagnostics": intended,
                "completed": counts[column, level, policy]["completed"],
                "censored": counts[column, level, policy]["censored"],
                "not_started": intended - sum(counts[column, level, policy].values()),
            }
            for (column, level, policy), intended in sorted(inventory.items())
        ],
        "remaining_fine_work_projection": resource_projection,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journals", nargs="+", type=Path)
    parser.add_argument(
        "--ram-capacity-bytes",
        type=int,
        default=os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"),
        help="Physical RAM on the profiling host, for repeatable readback.",
    )
    args = parser.parse_args()
    result = read_profile(args.journals, ram_capacity_bytes=args.ram_capacity_bytes)
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
