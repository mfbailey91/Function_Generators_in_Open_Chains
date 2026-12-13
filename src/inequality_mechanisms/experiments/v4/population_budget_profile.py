"""Authorize and settle a fixed series of metered population diagnostic slots."""

from __future__ import annotations

import hashlib
import math
import resource
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_production_guard import (
    CampaignInputs,
    preflight_fresh_generation,
    sha256_file,
)
from inequality_mechanisms.experiments.v4.population_budget_profile_roster import (
    PROFILE_CAMPAIGN_ID,
    PROFILE_MANIFEST,
    PROFILE_SLOT_NAMES,
    ProfileRoster,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    publish_population_json,
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    PRODUCTION_CACHE_REGIME,
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)
from inequality_mechanisms.experiments.v4.population_phase_b import (
    process_tree_cpu_seconds,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudget,
    validate_phase_b_supervision,
)

_PACKET = PROFILE_MANIFEST.parent
PROFILE_MISSION = _PACKET / "PROFILE_MISSION.json"
PROFILE_RECEIPTS = _PACKET / "verification/approved_profile"
_RUNTIME_RECEIPT = _PACKET / "verification/thread1.json"
_AUTHORIZED_CHECKOUT = "51cfedac"
_READBACK_CPU_SECONDS = 150
_READBACK_STORAGE_BYTES = 8 * 1024**2
_FINAL_REVIEW_STORAGE_RESERVE = 16 * 1024**2
_SETTLEMENT_RESERVE = 64 * 1024
_JOURNAL_BYTES = 64 * 1024**2
_SOURCE_PATHS = ("src", "scripts", "tests", "configs", "pyproject.toml")
_TERMINAL_STATES = {"completed", "censored", "failed", "limit_breach"}


class ProfileBudgetError(ValueError):
    """The fixed profiling authorization or independent evidence does not reconcile."""


@dataclass(frozen=True, slots=True)
class PriorProfileSlots:
    """Authenticated settled prefix before the next fixed invocation."""

    records: dict[str, dict[str, Any]]
    cpu_seconds: int = 0
    readback_cpu_seconds: int = 0
    retained_bytes: int = 0


@dataclass(frozen=True, slots=True)
class ProfileLaunch:
    """A clean, registered destination paired with a verified resource allocation."""

    destination: Path
    record: dict[str, Any]
    budget: PhaseBBudget
    prior: PriorProfileSlots


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ProfileBudgetError(message)


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).rstrip("\n")


def _same_source(repo: Path, source: str, checkout: str) -> bool:
    return subprocess.run(
        ["git", "merge-base", "--is-ancestor", source, checkout],
        cwd=repo,
        check=False,
        capture_output=True,
    ).returncode == 0 and not _git(
        repo,
        "diff",
        "--name-only",
        source,
        checkout,
        "--",
        *_SOURCE_PATHS,
        str(PROFILE_MANIFEST),
        str(PROFILE_MISSION),
    )


def _git_matches_file(repo: Path, path: Path) -> bool:
    return (
        path.is_file()
        and not path.is_symlink()
        and _git(repo, "hash-object", "--no-filters", str(path))
        == _git(repo, "rev-parse", f"HEAD:{path.relative_to(repo).as_posix()}")
    )


def file_inventory(root: Path) -> dict[str, dict[str, Any]]:
    """Hash every regular member after the worker has been reaped."""
    _require(root.is_dir() and root.resolve() == root, "unsafe profiling root")
    inventory = {}
    for path in sorted(root.rglob("*")):
        _require(
            not path.is_symlink() and (path.is_file() or path.is_dir()),
            f"unsafe profiling archive member: {path.name}",
        )
        if path.is_file():
            size = path.stat().st_size
            inventory[path.relative_to(root).as_posix()] = {
                "bytes": size,
                "sha256": sha256_file(path, max_bytes=max(1, size)),
            }
    return inventory


def _verify_committed_slot(
    repo: Path, root: Path, receipt: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    actual = file_inventory(root)
    _require(
        actual == receipt["files"],
        f"profiling data differ from independent readback: {root.name}",
    )
    path = root.relative_to(repo).as_posix()
    tree = set(
        _git(repo, "ls-tree", "-r", "--name-only", "HEAD", "--", path).splitlines()
    )
    _require(
        tree == {f"{path}/{name}" for name in actual},
        f"profiling data are not completely committed: {root.name}",
    )
    # The fresh-source guard also checks for tracked/untracked changes in all
    # settled predecessors. Their exact working bytes are checked above.
    launch = read_population_json(root / "launch.json")
    settlement = read_population_json(root / "settlement.json")
    _require(
        actual["settlement.json"]["sha256"] == receipt["settlement_sha256"]
        and sum(entry["bytes"] for entry in actual.values())
        == settlement["diagnostic_retained_bytes"],
        f"profiling settlement differs from independent readback: {root.name}",
    )
    return launch, settlement


def _integer_debit(value: Any, cap: int) -> bool:
    return type(value) is int and 0 < value <= cap


def read_prior_slots(repo: Path, roster: ProfileRoster, slot: str) -> PriorProfileSlots:
    prior = PriorProfileSlots({})
    manifest_hash = sha256_file(repo / PROFILE_MANIFEST)
    for name in PROFILE_SLOT_NAMES[: PROFILE_SLOT_NAMES.index(slot)]:
        spec = roster.manifest["slots"][name]
        root = repo / spec["registered_root"]
        receipt_path = repo / PROFILE_RECEIPTS / f"{name}.json"
        _require(
            _git_matches_file(repo, receipt_path),
            f"missing committed independent readback: {name}",
        )
        receipt = read_population_json(receipt_path)
        launch, result = _verify_committed_slot(repo, root, receipt)
        work_cpu = result["cpu_seconds_charged"]
        verify_cpu = receipt["readback_cpu_seconds_charged"]
        source = launch["source_revision"]
        reference = next(iter(prior.records.values()), None)
        _require(
            launch["schema_version"] == "v4.8.bounded_profile_launch.v1"
            and result["schema_version"] == "v4.8.bounded_profile_settlement.v1"
            and receipt["schema_version"] == "v4.8.bounded_profile_verified.v1"
            and all(record["slot"] == name for record in (launch, result, receipt))
            and all(
                record["source_revision"] == source
                and record["manifest_sha256"] == manifest_hash
                for record in (result, receipt)
            )
            and launch["manifest_sha256"] == manifest_hash
            and (reference is None or source == reference["launch"]["source_revision"])
            and (
                reference is None
                or launch["environment_digest"]
                == reference["launch"]["environment_digest"]
            )
            and launch["checkout_revision"] == result["checkout_revision"]
            and all(
                record["prior_retained_bytes"] == prior.retained_bytes
                and record["prior_cpu_seconds_charged"] == prior.cpu_seconds
                and record["prior_readback_cpu_seconds_charged"]
                == prior.readback_cpu_seconds
                for record in (launch, result)
            )
            and _integer_debit(work_cpu, spec["cpu_seconds"])
            and _integer_debit(verify_cpu, _READBACK_CPU_SECONDS)
            and result["diagnostic_state"] in _TERMINAL_STATES - {"limit_breach"}
            and result["new_scientific_cells"] == 0,
            f"settled profiling prefix does not reconcile: {name}",
        )
        prior = PriorProfileSlots(
            {
                **prior.records,
                name: {"launch": launch, "settlement": result, "readback": receipt},
            },
            prior.cpu_seconds + work_cpu,
            prior.readback_cpu_seconds + verify_cpu,
            prior.retained_bytes
            + result["diagnostic_retained_bytes"]
            + receipt_path.stat().st_size,
        )
    return prior


def _validate_host(repo: Path, environment: dict[str, Any]) -> None:
    expected = read_population_json(repo / _RUNTIME_RECEIPT)
    storage = environment["storage"]
    fingerprint = hashlib.sha256(
        f"{storage['host']}\n{storage['volume_uuid']}".encode()
    ).hexdigest()
    storage_fields = expected["storage"]
    _require(
        environment["schema_version"] == expected["environment_schema"]
        and environment["platform"] == expected["platform"]
        and environment["processor"] == expected["processor"]
        and environment["packages"] == expected["numerical_packages"]
        and environment["numerical_runtime"]["pools"] == expected["active_threadpools"]
        and environment["numerical_runtime"]["extension_sha256"]
        == expected["dispatcher_sha256"]
        and fingerprint == storage_fields["host_and_volume_sha256"]
        and all(
            storage[name] == storage_fields[name]
            for name in (
                "layout",
                "allocation_block_bytes",
                "io_block_bytes",
                "mount_flags",
            )
        )
        and all(
            pool["num_threads"] == 1
            for pool in environment["numerical_runtime"]["pools"]
        ),
        "live host, numerical runtime or archive storage differs from baseline",
    )


def _effective_budget(
    caps: dict[str, Any],
    *,
    slot: str,
    slot_cpu: int,
    settled_retained: int,
    host_ram: int,
    startup_child_cpu: float,
) -> PhaseBBudget:
    if slot == "e":
        slot_cpu -= len(PROFILE_SLOT_NAMES) * _READBACK_CPU_SECONDS
    # Anything in a live slot can remain on disk after a censor. Bound the
    # entire live slot by what can safely be retained at its terminal state.
    reserved = _FINAL_REVIEW_STORAGE_RESERVE
    live_cap = (
        min(
            caps["retained_bytes"] - settled_retained - reserved,
            caps["combined_bytes"] - settled_retained - reserved,
        )
        - _SETTLEMENT_RESERVE
    )
    supervisor = min(950, max(200, slot_cpu // 12))
    margin = 60
    return PhaseBBudget(
        aggregate_cpu_seconds=slot_cpu,
        supervisor_cpu_seconds=supervisor,
        worker_cpu_seconds=slot_cpu
        - supervisor
        - margin
        - math.ceil(startup_child_cpu),
        termination_margin_seconds=margin,
        retained_bytes=live_cap,
        temporary_bytes=live_cap - _JOURNAL_BYTES,
        combined_bytes=live_cap,
        peak_rss_bytes=min(
            caps["max_rss_bytes"], int(host_ram * caps["max_ram_fraction"])
        ),
        parent_retained_bytes=_JOURNAL_BYTES,
    )


def prepare_profile_launch(
    repo: Path, roster: ProfileRoster, slot: str
) -> ProfileLaunch:
    spec = roster.manifest["slots"][slot]
    caps = roster.manifest["caps"]
    manifest_hash = sha256_file(repo / PROFILE_MANIFEST)
    plan = preflight_fresh_generation(
        repo,
        registered_root=spec["registered_root"],
        inputs=CampaignInputs(
            config_digest=manifest_hash,
            bank_digest=roster.geometry["sha256"],
            task_digest=roster.tasks["sha256"],
            campaign_id=PROFILE_CAMPAIGN_ID,
        ),
        mission_path=PROFILE_MISSION,
    )
    checkout = plan.identity.source_revision
    _require(
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", _AUTHORIZED_CHECKOUT, checkout],
            cwd=repo,
            check=False,
            capture_output=True,
        ).returncode
        == 0,
        "profile source does not descend from the approved proposal",
    )
    slot_index = PROFILE_SLOT_NAMES.index(slot)
    for later in PROFILE_SLOT_NAMES[slot_index + 1 :]:
        candidate = repo / roster.manifest["slots"][later]["registered_root"]
        _require(
            not candidate.exists() and not candidate.is_symlink(),
            f"future profiling slot is occupied: {later}",
        )
    prior = read_prior_slots(repo, roster, slot)
    first = prior.records.get("a")
    source_revision = first["launch"]["source_revision"] if first else checkout
    _require(
        _same_source(repo, source_revision, checkout),
        "profile source drifted after the first slot",
    )
    environment = capture_population_environment(archive_root=plan.destination)
    identity = resource_execution_identity(
        environment,
        source_revision=source_revision,
        design_digest=roster.design_digest,
        workers=1,
        cache_regime=PRODUCTION_CACHE_REGIME,
    )
    issues = execution_identity_issues(identity, workers=1, require_storage=True)
    _require(not issues, f"profile execution identity is ineligible: {issues}")
    _validate_host(repo, environment)
    digest = population_digest(identity)
    _require(
        not first or digest == first["launch"]["environment_digest"],
        "numerical execution identity drifted after the first slot",
    )
    _require(
        shutil.disk_usage(plan.destination.parent).free
        >= caps["combined_bytes"] - prior.retained_bytes,
        "free disk cannot hold the remaining profiling envelope",
    )
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    budget = _effective_budget(
        caps,
        slot=slot,
        slot_cpu=spec["cpu_seconds"],
        settled_retained=prior.retained_bytes,
        host_ram=environment["processor"]["physical_memory_bytes"],
        startup_child_cpu=children.ru_utime + children.ru_stime,
    )
    _require(
        prior.cpu_seconds + prior.readback_cpu_seconds + budget.aggregate_cpu_seconds
        <= caps["aggregate_cpu_seconds"],
        "next slot exceeds the global CPU allocation",
    )
    validate_phase_b_supervision(budget)
    return ProfileLaunch(
        plan.destination,
        {
            "schema_version": "v4.8.bounded_profile_launch.v1",
            "slot": slot,
            "registered_root": plan.registered_root,
            "source_revision": source_revision,
            "checkout_revision": checkout,
            "execution_identity": identity,
            "environment_digest": digest,
            "manifest_sha256": manifest_hash,
            "prior_retained_bytes": prior.retained_bytes,
            "prior_cpu_seconds_charged": prior.cpu_seconds,
            "prior_readback_cpu_seconds_charged": prior.readback_cpu_seconds,
            "effective_limits": asdict(budget),
        },
        budget,
        prior,
    )


def settled_slot(
    launch: ProfileLaunch, terminal: dict[str, Any], caps: dict[str, Any]
) -> dict[str, Any]:
    """Publish the post-worker settlement with exact retained logical bytes."""
    record = launch.record
    root = launch.destination
    size = 0
    for path in root.rglob("*"):
        _require(not path.is_symlink(), "unexpected link in new profiling archive")
        if path.is_file():
            size += path.stat().st_size
        else:
            _require(path.is_dir(), "unexpected special file in new profiling archive")
    measured = process_tree_cpu_seconds()
    charge = math.ceil(measured + 0.25)
    result = {
        "schema_version": "v4.8.bounded_profile_settlement.v1",
        **{
            name: record[name]
            for name in (
                "slot",
                "source_revision",
                "checkout_revision",
                "manifest_sha256",
                "prior_retained_bytes",
                "prior_cpu_seconds_charged",
                "prior_readback_cpu_seconds_charged",
            )
        },
        "diagnostic_state": terminal["status"],
        "worker_supervisor_settlement": terminal,
        "observed_cpu_seconds": measured,
        "cpu_seconds_charged": charge,
        "diagnostic_retained_bytes": 0,
        "accounted_peak_combined_bytes": 0,
        "new_scientific_cells": 0,
    }
    while True:
        final_size = size + len((strict_json(result) + "\n").encode())
        peak = launch.prior.retained_bytes + max(
            final_size, terminal["peak_combined_bytes"]
        )
        if final_size == result["diagnostic_retained_bytes"]:
            break
        result.update(
            diagnostic_retained_bytes=final_size, accounted_peak_combined_bytes=peak
        )
    if (
        charge > launch.budget.aggregate_cpu_seconds
        or launch.prior.retained_bytes + final_size > caps["retained_bytes"]
        or peak > caps["combined_bytes"]
        or terminal["aggregate_rss_upper_bound_bytes"] > launch.budget.peak_rss_bytes
    ):
        result["diagnostic_state"] = "limit_breach"
        # Status text can change the final encoded length.
        while True:
            final_size = size + len((strict_json(result) + "\n").encode())
            if final_size == result["diagnostic_retained_bytes"]:
                break
            result.update(
                diagnostic_retained_bytes=final_size,
                accounted_peak_combined_bytes=launch.prior.retained_bytes
                + max(final_size, terminal["peak_combined_bytes"]),
            )
    publish_population_json(root / "settlement.json", result)
    return result
