"""Freeze and run a read-only, single-process diagnostic calibration prefix."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import resource
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLAN = HERE / "profile_workload.json"
PARENT_CPU_LIMIT = 120
WORKER_CPU_LIMIT = 1650
CPU_LIMIT = 1800
OUTPUT_LIMIT = 8 * 1024**2
ARTIFACT_ALLOWANCE = 256 * 1024**2
REPLAY_RESERVE_CPU = 6200
REVIEW_CLOSEOUT_CPU = 1000
ARCHIVE = Path("results/v4_review/v4_7_calibration_prefix_transport/custody.json")
PRIOR = Path(
    "docs/software/planning/codex/V4_8_COMPLETION/verification/v4_7_calibration_prefix"
)


def _json(path):
    return json.loads(path.read_bytes())


def _digest_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _selection(repo, raw):
    from inequality_mechanisms.experiments.v4.integrated_task_bank import (
        load_integrated_task_bank,
    )
    from inequality_mechanisms.experiments.v4.paired_population_matrix import (
        population_allocation,
    )
    from inequality_mechanisms.experiments.v4.population_bank_artifact import (
        load_population_geometry_bank,
    )
    from inequality_mechanisms.experiments.v4.population_campaign_design import (
        calibration_phases,
    )
    from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
        PopulationCampaign,
    )

    anchor = _json(raw / "campaign_identity.json")
    tasks = load_integrated_task_bank(repo)
    geometry = load_population_geometry_bank(repo)
    design = anchor["design"]
    if tasks["sha256"] != design["task_bank_digest"]:
        raise ValueError("diagnostic task bank changed")
    if geometry["sha256"] != design["geometry_bank_digest"]:
        raise ValueError("diagnostic geometry bank changed")
    allocation = population_allocation(geometry)
    calibration_ids = sorted(allocation.pairs_by_cohort["calibration"])
    if len(calibration_ids) != 8:
        raise ValueError("expected eight frozen calibration pairs")
    pairs = [calibration_ids[0], calibration_ids[-1]]
    task_ids = []
    for bank in tasks["banks"]:
        ids = sorted(row["task_id"] for row in bank["tasks"])
        task_ids.extend((ids[0], ids[-1]))
    cohort = PopulationCampaign(
        raw,
        anchor["source_revision"],
        design,
        anchor["environment"],
        geometry,
        tasks,
        allocation,
        anchor["geometry_cpu_seconds"],
        anchor["ram_capacity_bytes"],
        anchor["prior_attempt"]["total_cpu_seconds"],
    )
    phases = calibration_phases(design, finer_columns=("planning", "flow"))[1:]
    level_order = {phase.resolution_id: index for index, phase in enumerate(phases)}
    column_order = {"flow": 0, "planning": 1}
    cells = sorted(
        (
            cell
            for phase in phases
            for cell in cohort.cells(phase)
            if cell.pair_id in pairs
            and cell.task_id in task_ids
            and cell.column_id in column_order
        ),
        key=lambda cell: (
            column_order[cell.column_id],
            level_order[cell.resolution_id],
            cell.pair_id,
            cell.task_id,
            cell.arm_id,
            cell.policy_id,
        ),
    )
    if len(cells) != 240:
        raise ValueError(f"unexpected workload size {len(cells)}")
    plan = {
        "schema_version": "v4.8.review_fix_diagnostic_workload.v1",
        "calibration_pairs": pairs,
        "task_ids": task_ids,
        "design_digest": cohort.design_digest,
        "order": (
            "flow then planning, middle then fine, then pair/task/arm/policy lexical"
        ),
        "cells": [{"cell_id": cell.cell_id, **cell.to_dict()} for cell in cells],
    }
    return cohort, plan, cells


def _reconcile(repo, cohort):
    from inequality_mechanisms.experiments.v4.population_campaign import (
        _read_resource_history,
    )

    custody = _json(repo / ARCHIVE)
    expected = {row["path"]: row for row in custody["files"]}
    actual = {}
    for path in cohort.root.rglob("*"):
        if path.is_symlink():
            raise ValueError("calibration custody contains a symlink")
        if path.is_file():
            actual[path.relative_to(cohort.root).as_posix()] = path
    if set(expected) != set(actual):
        raise ValueError("calibration custody inventory changed")
    retained = 0
    for relative, path in actual.items():
        size = path.stat().st_size
        if size != expected[relative]["byte_count"]:
            raise ValueError(f"calibration custody size changed: {relative}")
        if _digest_file(path) != expected[relative]["sha256"]:
            raise ValueError(f"calibration custody hash changed: {relative}")
        retained += size
    journal = cohort.root / "resources.jsonl"
    settled = _read_resource_history(cohort, journal.read_bytes())
    replay = _json(repo / PRIOR / "adjacent_replay_resources.json")
    disposition = _json(repo / PRIOR / "calibration_disposition.json")
    spent = settled.total_cpu_seconds + replay["cpu_seconds"]
    remaining_cpu = cohort.design["max_cpu_seconds"] - spent
    remaining_bytes = cohort.design["max_artifact_bytes"] - retained
    if (
        replay["exit_code"] != 0
        or spent != disposition["total_cpu_seconds_after_replay"]
        or retained != disposition["verified_retained_artifact_bytes"]
    ):
        raise ValueError("reviewed calibration resource charges changed")
    if remaining_cpu < CPU_LIMIT + REPLAY_RESERVE_CPU + REVIEW_CLOSEOUT_CPU:
        raise ValueError("required validation and closeout reserve is unavailable")
    if remaining_bytes < ARTIFACT_ALLOWANCE + OUTPUT_LIMIT:
        raise ValueError("required diagnostic and closeout storage is unavailable")
    return {
        "settled_cpu_seconds": settled.total_cpu_seconds,
        "adjacent_readback_child_cpu_seconds": replay["cpu_seconds"],
        "previous_cpu_seconds": spent,
        "prior_peak_rss_bytes": max(settled.peak_rss_bytes, replay["peak_rss_bytes"]),
        "previous_retained_bytes": retained,
        "previous_remaining_cpu_seconds": remaining_cpu,
        "previous_remaining_artifact_bytes": remaining_bytes,
        "journal_events": settled.event_count,
        "journal_sha256": _digest_file(journal),
        "custody_inventory_files_checked": len(expected),
        "replay_cpu_reserve_seconds": REPLAY_RESERVE_CPU,
        "closeout_cpu_reserve_seconds": REVIEW_CLOSEOUT_CPU,
    }


def _deny_filesystem_writes(event, args):
    if event == "open":
        flags = args[2]
        if isinstance(flags, int) and flags & (
            os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
        ):
            raise PermissionError("diagnostic worker attempted to write a file")
    if event in {
        "os.mkdir",
        "os.remove",
        "os.rename",
        "os.rmdir",
        "os.link",
        "os.symlink",
        "os.truncate",
        "os.chmod",
        "os.chown",
        "os.utime",
    }:
        raise PermissionError("diagnostic worker attempted to mutate the filesystem")


def _worker(repo, raw, source, emit):
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (WORKER_CPU_LIMIT, WORKER_CPU_LIMIT))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    sys.addaudithook(_deny_filesystem_writes)

    from inequality_mechanisms.audits.v4_4_artifact import strict_json
    from inequality_mechanisms.experiments.v4.population_campaign_design import (
        population_digest,
    )
    from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
        _environment,
    )
    from inequality_mechanisms.experiments.v4.population_evaluation import (
        PopulationEvaluator,
    )
    from inequality_mechanisms.experiments.v4.population_phase_artifact import (
        _peak_rss_bytes,
    )

    cohort, plan, cells = _selection(repo, raw)
    if plan != _json(PLAN):
        raise ValueError("diagnostic candidate inventory changed")
    ledger = _reconcile(repo, cohort)
    environment = _environment()
    execution = population_digest(
        {
            "environment": environment,
            "source_revision": source,
            "design_digest": cohort.design_digest,
        }
    )
    emit(
        {
            "event": "ready",
            "environment": environment,
            "execution_digest": execution,
            "design_digest": cohort.design_digest,
            "ledger": ledger,
            "worker_cpu_seconds": time.process_time(),
        }
    )

    evaluator_group = None
    for index, cell in enumerate(cells):
        started = time.process_time()
        emit(
            {
                "event": "started",
                "index": index,
                "cell_id": cell.cell_id,
                "worker_cpu_seconds": started,
            }
        )
        if evaluator_group != cell.column_id:
            evaluator_group = cell.column_id
            evaluator, replay = (
                PopulationEvaluator(
                    cohort.geometry,
                    cohort.tasks,
                    config_digest=cohort.design_digest,
                    planning_enabled=cell.column_id == "planning",
                )
                for _ in range(2)
            )
        evaluator._prepare(cell)
        prepared = time.process_time()
        outcome, blobs = evaluator.evaluate(cell)
        generated = time.process_time()
        evaluator.validate(cell, outcome, blobs)
        validated = time.process_time()
        different, replay_blobs = replay.evaluate(cell)
        replay.validate(cell, different, replay_blobs)
        if different != outcome or replay_blobs != blobs:
            raise ValueError(
                f"independent diagnostic replay differs for {cell.cell_id}"
            )
        replayed = time.process_time()
        emit(
            {
                "event": "completed",
                "index": index,
                "cell_id": cell.cell_id,
                "worker_cpu_seconds": replayed,
                "science_status": outcome["status"],
                "shared_overhead_cpu_seconds": prepared - started,
                "generation_cpu_seconds": generated - prepared,
                "scientific_validation_cpu_seconds": validated - generated,
                "independent_replay_cpu_seconds": replayed - validated,
                "serialized_cell_bytes": len(strict_json(outcome, indent=None).encode())
                + sum(len(blob) for blob in blobs.values()),
                "peak_rss_bytes": _peak_rss_bytes(),
            }
        )


def _run(repo, raw):
    diagnostic = os.fstat(sys.stdout.fileno())
    if not stat.S_ISREG(diagnostic.st_mode) or diagnostic.st_size:
        raise ValueError("redirect stdout to one new regular diagnostic log")
    resource.setrlimit(resource.RLIMIT_FSIZE, (OUTPUT_LIMIT, OUTPUT_LIMIT))
    source = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo, text=True
    ).strip()
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=repo):
        raise ValueError("diagnostic profiling requires a clean source commit")
    plan_digest = _digest_file(PLAN)
    started = time.monotonic()

    def publish(event):
        print(json.dumps(event, separators=(",", ":"), allow_nan=False), flush=True)

    publish(
        {
            "event": "profile_started",
            "source_revision": source,
            "plan_sha256": plan_digest,
            "worker_cpu_limit_seconds": WORKER_CPU_LIMIT,
            "supervisor_cpu_limit_seconds": PARENT_CPU_LIMIT,
            "cpu_safety_margin_seconds": CPU_LIMIT
            - WORKER_CPU_LIMIT
            - PARENT_CPU_LIMIT,
            "artifact_allowance_bytes": ARTIFACT_ALLOWANCE,
            "diagnostic_file_limit_bytes": OUTPUT_LIMIT,
            "workers": 1,
        }
    )
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(read_fd)
        with os.fdopen(write_fd, "w") as stream:

            def emit(event):
                print(
                    json.dumps(event, separators=(",", ":"), allow_nan=False),
                    file=stream,
                    flush=True,
                )

            try:
                _worker(repo, raw, source, emit)
            except Exception as exc:
                emit(
                    {
                        "event": "worker_error",
                        "reason": f"{type(exc).__name__}: {exc}"[:1000],
                    }
                )
                os._exit(1)
            os._exit(0)

    os.close(write_fd)
    resource.setrlimit(resource.RLIMIT_CPU, (PARENT_CPU_LIMIT, PARENT_CPU_LIMIT))
    active = None
    interrupted = False

    def request_stop(_signum, _frame):
        nonlocal interrupted
        interrupted = True
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, request_stop)
    with os.fdopen(read_fd) as stream:
        for line in stream:
            event = json.loads(line)
            if event["event"] == "started":
                active = event
            elif event["event"] == "completed":
                active = None
            publish(event)
    _, status, usage = os.wait4(pid, 0)
    worker_cpu = usage.ru_utime + usage.ru_stime
    if active is not None:
        publish(
            {
                **active,
                "event": "censored",
                "completion_cpu_lower_bound": max(
                    0.0, worker_cpu - active["worker_cpu_seconds"]
                ),
                "reason": "worker stopped before validation and replay were complete",
            }
        )
    child_usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    exit_code = os.waitstatus_to_exitcode(status)
    publish(
        {
            "event": "profile_settled",
            "exit_code": exit_code,
            "worker_cpu_seconds": worker_cpu,
            "child_cpu_seconds": child_usage.ru_utime + child_usage.ru_stime,
            "supervisor_cpu_seconds": time.process_time(),
            "elapsed_wall_seconds": time.monotonic() - started,
            "interrupted": interrupted,
            "retained_scientific_artifact_bytes": 0,
            "worker_temporary_disk_bytes": 0,
        }
    )
    return 0 if exit_code == 0 or active is not None and exit_code < 0 else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("freeze", "profile"))
    parser.add_argument("repo", type=Path)
    parser.add_argument("raw_calibration", type=Path)
    args = parser.parse_args()
    repo = args.repo.resolve(strict=True)
    raw = args.raw_calibration.resolve(strict=True)
    if args.mode == "freeze":
        _, selection, _ = _selection(repo, raw)
        print(json.dumps(selection, indent=2, sort_keys=True, allow_nan=False))
    else:
        raise SystemExit(_run(repo, raw))
