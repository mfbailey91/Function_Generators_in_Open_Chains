"""Frozen finite 2R inputs, execution profile and single-parent registration."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_memory_monitored import _darwin_capacity
from inequality_mechanisms.audits.p05a_qualification import digest as digest
from inequality_mechanisms.audits.v4_production_guard import (
    FINITE_MISSION_REL,
    P05A_MISSION_REL,
    CampaignInputs,
    ProductionSourceError,
    _assert_source_clean,
    _duplicate_safe_json,
    load_mission_registry,
    preflight_fresh_generation,
    verify_mission_locks,
)
from inequality_mechanisms.audits.v4_production_guard import (
    FINITE_PARENT as FINITE_PARENT,
)
from inequality_mechanisms.experiments.planar_paths.p05a_tree import tree_sample
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)

Data = dict[str, Any]
PLAN = FINITE_MISSION_REL.parent
INPUTS = PLAN / "inputs"
HOST = (
    Path.home()
    / "Library/Application Support/Function Generators in Open Chains/P05A/Finite 2R"
)
RUNS = {"B": "p05b_timed_01", "R": "p05r_primary_01", "atlas": "atlas"}
WRITERS = ("generation", "independent_replay")
PHASES = (*WRITERS, "verify")
MIB = 2**20


def require(ok: object, reason: str) -> None:
    if not ok:
        raise ProductionSourceError(reason)


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def sha(path: Path) -> str:
    require(
        path.resolve(strict=True) == path.absolute() and path.is_file(),
        f"Nonregular input {path.name}",
    )
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def read(path: Path) -> Data:
    require(
        path.resolve(strict=True) == path.absolute() and path.is_file(),
        f"Aliased input {path.name}",
    )
    obj = _duplicate_safe_json(path)
    if not isinstance(obj, dict):
        raise ProductionSourceError("Expected a JSON object")
    return obj


def scope(repo: Path, study: str) -> Data:
    registry = load_mission_registry(repo, mission_path=FINITE_MISSION_REL)
    manifest = read(repo / FINITE_MISSION_REL)
    inputs = repo / INPUTS
    require(
        study in RUNS and str(FINITE_PARENT / RUNS[study]) in registry.result_roots,
        "Unknown finite scope",
    )
    require(
        sha(inputs / "SHA256SUMS") == manifest["package_sha256"], "Handoff index drift"
    )
    for row in (inputs / "SHA256SUMS").read_text().splitlines():
        expected, name = row.split("  ")
        require(sha(inputs / name) == expected, f"Handoff drift in {name}")
    design = read(inputs / "design.json")
    for name, expected in design["inputs"].items():
        require(sha(repo / name) == expected, f"Frozen input drift in {name}")
    if study != "R":
        for ref in design["published"].values():
            folder = repo / ref["folder"]
            require(
                sha(folder / "SHA256SUMS") == ref["index_sha256"],
                "Reference index drift",
            )
            entries = (folder / "SHA256SUMS").read_text().splitlines()
            require(len(entries) == ref["member_count"], "Missing reference files")
            for row in entries:
                expected, name = row.split("  ", 1)
                require(sha(folder / name) == expected, f"Reference drift in {name}")
    return design


def limits(design: Data, study: str) -> Data:
    proposed = design["proposed_limits"]
    split = proposed[study]
    return {
        **{k: v for k, v in proposed.items() if k not in ("authority", "B", "R")},
        **split,
        "retained_bytes": (64 if study == "B" else 768) * MIB,
        "temporary_bytes": (64 if study == "B" else 256) * MIB,
        "expanded_batch_bytes": (32 if study == "B" else 160) * MIB,
        "compressed_batch_bytes": (16 if study == "B" else 88) * MIB,
        "report_bytes": 128 * MIB,
        "shutdown_seconds": 12,
    }


def projection(repo: Path, study: str) -> Data:
    """Conditional planning scenarios for matching phase totals."""
    if study == "B":
        # Use v6's entire live phase CPU (including proof and supervision).
        folder = repo / P05A_MISSION_REL.parent / "timing_v6/verification"
        costs = read(folder / "terminal-status.json")["phases"]
        factor = sum(k * (k + 1) for k in (128, 256)) / (512 * 513)
        typical = [round(row["cpu_seconds"] * factor + 1200) for row in costs]
        stressed = [round(row["cpu_seconds"] * factor * 1.7 + 1800) for row in costs]
        basis = (
            "v6 phase CPU times triangular horizon ratio plus setup. "
            "Stress multiplies dynamic cost by 1.7."
        )
    else:
        # v6 cold setup 106s, bounds 20s, attach 1s, route 3s, loss residual 54s.
        # A full rebuild for the validation of each writer is included.
        rebuild = 9 * (110 + 8 * (21 + 1 + 3 + 55))
        typical = [2 * rebuild + 1500] * 3
        stressed = [round(2 * rebuild * 1.4) + 4000] * 3
        basis = (
            "Two traversals of nine batches at 110 s cold and 80 s per task. "
            "Stress adds 40% and 4000 s controls."
        )
    cap = limits(scope(repo, study), study)
    limit = cap["each_of_three_phases_cpu_h"] * 3600
    return dict(
        phase_order=PHASES,
        conditional_cpu_s=typical,
        stress_cpu_s=stressed,
        stress_elapsed_s=[round(x * 1.25) for x in stressed],
        phase_fit=max(stressed) < limit - 120
        and max(stressed) * 1.25 < cap["each_of_three_phases_wall_h"] * 3600 - 120,
        basis=basis,
        uncertainty=(
            "Pruning, proof padding, controls, allocation, I/O, contention. "
            "Sampling may miss brief peaks."
        ),
    )


def environment(repo: Path, study: str, source: str, design_sha: str) -> Data:
    require(
        sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__,
        "Require isolated Python -IB",
    )
    require(
        platform.python_version() == "3.11.15" and version("threadpoolctl") == "3.6.0",
        "Qualified runtime required",
    )
    require(
        all(
            os.environ.get(k) == "1"
            for k in (
                "VECLIB_MAXIMUM_THREADS",
                "MKL_NUM_THREADS",
                "NUMEXPR_NUM_THREADS",
                "BLIS_NUM_THREADS",
                "OPENBLAS_NUM_THREADS",
                "OMP_NUM_THREADS",
            )
        ),
        "Single thread settings required",
    )
    env = capture_population_environment(
        archive_root=repo / FINITE_PARENT / RUNS[study]
    )
    env["processor"] = _darwin_capacity()
    with Path(sys.executable).open("rb") as handle:
        env["python_executable_sha256"] = hashlib.file_digest(
            handle, "sha256"
        ).hexdigest()
    fp = resource_execution_identity(
        env,
        source_revision=source,
        design_digest=design_sha,
        workers=1,
        cache_regime="finite_phase_local",
    )
    require(
        not execution_identity_issues(fp, workers=1, require_storage=True),
        "Incomplete execution identity",
    )
    require(
        all(p["num_threads"] == 1 for p in env["numerical_runtime"]["pools"]),
        "Numerical thread mismatch",
    )
    measured = dict(
        processor=env["processor"],
        archive_storage_sha256=digest(env["storage"]),
        python_executable_sha256=env["python_executable_sha256"],
        numerical_runtime_sha256=digest(env["numerical_runtime"]),
        packages=env["packages"],
        rss_probe="darwin_proc_pidinfo",
    )
    baseline = read(
        repo / P05A_MISSION_REL.parent / "admissions/p05a_probe_spatial_v1_memory.json"
    )["deployment"]
    require(measured == baseline, "Deployment differs from Study A")
    require(
        tree_sample()[os.getpid()][0] > 0
        and shutil.disk_usage(repo).free > 8 * 1024 * MIB,
        "Need live monitoring and 8 GiB free",
    )
    return dict(
        deployment=measured,
        execution_sha256=digest(fp),
        python=platform.python_version(),
        threadpoolctl=version("threadpoolctl"),
    )


def qualification(repo: Path, study: str, source: str) -> Data:
    from inequality_mechanisms.experiments.planar_paths.finite_solver import (
        batch_plan,
        timing_contracts,
    )

    design = scope(repo, study)
    profile = environment(repo, study, source, digest(design))
    estimate = projection(repo, study)
    require(estimate["phase_fit"], "Projected resource shortage")
    batches = batch_plan(study)
    require(len(batches) == (2 if study == "B" else 9), "Batch roster mismatch")
    if study == "B":
        from inequality_mechanisms.experiments.planar_paths.finite_analysis import (
            verify_references,
        )

        verify_references(repo)
    return dict(
        run_id=RUNS[study],
        study=study,
        source_revision=source,
        mission_sha256=sha(repo / FINITE_MISSION_REL),
        package_sha256=sha(repo / INPUTS / "SHA256SUMS"),
        protocol_sha256=sha(repo / "configs/planar_paths_p05a/planar_2r_p05a_v1.json"),
        design_sha256=digest(design),
        limits=limits(design, study),
        projection=estimate,
        batches=batches,
        work=timing_contracts(
            repo, source_revision=source, execution_sha256=profile["execution_sha256"]
        )
        if study == "B"
        else {},
        **profile,
    )


def registration(repo: Path, study: str, source: str) -> Data:
    require(study in ("B", "R"), "Unknown numerical study")
    document = qualification(repo, study, source)
    approval = read(repo / PLAN / "owner.json")
    require(
        approval.get("scope") == document["design_sha256"]
        and approval.get("authorized", {}).get(study) == document["limits"]
        and approval.get("sampled_memory_risk_accepted") is True,
        "No matching owner grant",
    )
    checks = read(HOST / f"qualification-{study}-{source}.json")
    require(
        checks.get("source") == source
        and checks["study"] == study
        and checks["passed"] > 0
        and checks["failed"] == checks["skipped"] == 0
        and checks["rehearsal"] == "verified"
        and checks["failure_credit"] == 0
        and checks["full_regression"] == "pass"
        and checks["focused"] == "pass"
        and checks["quality"] == "pass",
        "Qualification incomplete",
    )
    return dict(**document, approval_sha256=digest(approval), software=checks)


def file_for(study: str) -> Path:
    return PLAN / "admissions" / (RUNS[study] + ".json")


def admitted_inputs(repo: Path, run_id: str) -> CampaignInputs:
    (study,) = (k for k, r in RUNS.items() if r == run_id)
    path = file_for(study)
    document = read(repo / path)
    source = git(repo, "rev-parse", "HEAD^")
    require(
        git(repo, "show", "-s", "--format=%P", "HEAD") == source
        and git(repo, "diff", "--name-only", source, "HEAD") == str(path),
        "Admission must be the only change on source",
    )
    if study == "atlas":
        from inequality_mechanisms.experiments.planar_paths.finite_atlas import (
            atlas_admission,
        )

        expected = atlas_admission(repo, source)
    else:
        expected = registration(repo, study, source)
    require(digest(document) == digest(expected), "Admission drift")
    return CampaignInputs(
        digest(document),
        sha(repo / "results/v3_review/v3_6d_span_corpus/registry.json"),
        sha(repo / "configs/v4/integrated_task_bank_v1.json"),
        f"{FINITE_PARENT.name}/{run_id}",
    )


def preflight(repo: Path, study: str) -> Data:
    from dataclasses import asdict

    checkout = HOST / ("atlas-source" if study == "atlas" else study)
    require(repo == checkout and repo.resolve() == repo, "Wrong durable checkout")
    require(not os.path.lexists(HOST / RUNS[study]), "Start already spent")
    require(
        HOST.resolve() == HOST and HOST.stat().st_mode & 0o077 == 0,
        "Private storage required",
    )
    inputs = admitted_inputs(repo, RUNS[study])
    plan = preflight_fresh_generation(
        repo,
        registered_root=str(FINITE_PARENT / RUNS[study]),
        inputs=inputs,
        mission_path=FINITE_MISSION_REL,
    )
    return dict(
        status="ready",
        study=study,
        identity=asdict(plan.identity),
        locks=len(plan.verified_locks),
        root=plan.registered_root,
    )


def source_check(repo: Path) -> str:
    registry = load_mission_registry(repo, mission_path=FINITE_MISSION_REL)
    require(
        git(repo, "branch", "--show-current") == registry.branch,
        "Wrong continuation branch",
    )
    verify_mission_locks(repo, registry)
    return _assert_source_clean(repo)
