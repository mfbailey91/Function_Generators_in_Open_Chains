#!/usr/bin/env python3
"""Check mission consistency and frozen Git paths; not scientific acceptance."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path("docs/software/planning/codex/V4_8_COMPLETION")
STAGE_STATES = {
    "not_started",
    "in_progress",
    "incomplete_execution",
    "blocked",
    "internally_complete",
}
MISSION_STATES = {
    "package_ready",
    "in_progress",
    "incomplete_execution",
    "blocked",
    "ready_for_review",
}


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=root, text=True, capture_output=True, check=True
    )
    return result.stdout.strip()


def repo_path(root: Path, value: str) -> Path:
    path = root / value
    if Path(value).is_absolute() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Not a contained repository path: {value}")
    return path


def check_frozen_paths(root: Path, mission: dict[str, Any]) -> None:
    """Reject committed, staged, unstaged, or untracked changes in frozen paths."""
    base = mission["base_commit"]
    entries = [
        *[(x, "baseline_git_tree") for x in mission["protected_roots"]],
        *[(x, "baseline_git_blob") for x in mission["frozen_contracts"]],
    ]
    for entry, identity_key in entries:
        name = entry["path"]
        repo_path(root, name)
        expected = entry[identity_key]
        if git(root, "rev-parse", f"{base}:{name}") != expected:
            raise ValueError(f"Baseline inventory mismatch: {name}")
        if git(root, "rev-parse", f"HEAD:{name}") != expected:
            raise ValueError(f"Committed frozen path changed: {name}")
        if git(root, "diff", "--name-only", "HEAD", "--", name):
            raise ValueError(f"Working/index frozen path changed: {name}")
        for extra in ([], ["--ignored"]):
            additions = git(
                root, "ls-files", "--others", "--exclude-standard", *extra, "--", name
            )
            if additions:
                raise ValueError(f"New files inside frozen path: {name}")


def check_progress(
    root: Path, mission: dict[str, Any], progress: dict[str, Any]
) -> None:
    if progress["mission_id"] != mission["mission_id"]:
        raise ValueError("Progress belongs to a different mission")
    if progress["mission_state"] not in MISSION_STATES:
        raise ValueError("Unknown mission state")
    if progress["owner_review"] != "pending":
        raise ValueError("This mission cannot claim owner acceptance")
    stages = {stage["id"]: stage for stage in mission["stages"]}
    if set(progress["stages"]) != set(stages):
        raise ValueError("Progress must cover every declared stage")
    if progress["current_stage"] not in stages:
        raise ValueError("Unknown current stage")
    for stage_id, stage in stages.items():
        record = progress["stages"][stage_id]
        if record["state"] not in STAGE_STATES:
            raise ValueError(f"Unknown state for {stage_id}")
        if record["state"] != "internally_complete":
            continue
        if record["blockers"]:
            raise ValueError(f"Completed stage still has blockers: {stage_id}")
        for dependency in stage["depends_on"]:
            if progress["stages"][dependency]["state"] != "internally_complete":
                raise ValueError(f"Incomplete prerequisite of {stage_id}")
        first = int(stage["work_packages"]["first"].split("-")[1])
        last = int(stage["work_packages"]["last"].split("-")[1])
        required = {f"V4-{n}" for n in range(first, last + 1)}
        if not required.issubset(record["completed_work_packages"]):
            raise ValueError(f"Missing work packages in completed {stage_id}")
        evidence = {item["root"]: item for item in record["evidence"]}
        for result_root in stage["result_roots"]:
            item = evidence.get(result_root)
            if item is None or not re.fullmatch(r"[0-9a-f]{64}", item["files_digest"]):
                raise ValueError(f"Missing evidence identity: {result_root}")
            if not (repo_path(root, result_root) / "manifest.json").is_file():
                raise ValueError(f"Missing evidence manifest: {result_root}")
        if not record["gate_records"]:
            raise ValueError(f"No gate records for {stage_id}")
        for gate in record["gate_records"]:
            if not gate["command"] or gate["exit_code"] != 0:
                raise ValueError(f"Unpassed gate in completed {stage_id}")
            if not repo_path(root, gate["log"]).is_file():
                raise ValueError(f"Missing gate log for {stage_id}")
    if progress["mission_state"] == "ready_for_review":
        if any(
            item["state"] != "internally_complete"
            for item in progress["stages"].values()
        ):
            raise ValueError("Review readiness requires every stage")
        if not repo_path(root, mission["review_entry"]).is_file():
            raise ValueError("Missing final review entry")


def check_package(root: Path) -> str:
    package = root / PACKAGE
    mission = json.loads((package / "mission.json").read_text())
    progress = json.loads((package / "progress.json").read_text())
    expected_ids = [f"V4.{i}" for i in range(4, 9)]
    if [stage["id"] for stage in mission["stages"]] != expected_ids:
        raise ValueError("The mission must cover V4.4 through V4.8 in order")
    if mission["authorization"]["merge_to_main"]:
        raise ValueError("The completion attempt must end before merge")
    check_frozen_paths(root, mission)
    check_progress(root, mission, progress)
    protected = [
        repo_path(root, x["path"]).resolve() for x in mission["protected_roots"]
    ]
    outputs: list[Path] = []
    documents = [*package.glob("*.md"), root / "AGENTS.md"]
    for stage in mission["stages"]:
        sprint = repo_path(root, stage["sprint"])
        if not sprint.is_file():
            raise ValueError(f"Missing sprint: {sprint}")
        documents.append(sprint)
        for value in stage["result_roots"]:
            path = repo_path(root, value).resolve()
            if any(path.is_relative_to(p) or p.is_relative_to(path) for p in protected):
                raise ValueError(f"Output overlaps frozen evidence: {value}")
            if any(path.is_relative_to(p) or p.is_relative_to(path) for p in outputs):
                raise ValueError(f"Output roots overlap each other: {value}")
            outputs.append(path)
    for document in documents:
        for link in re.findall(r"\]\(([^)]+)\)", document.read_text()):
            target = link.split("#", 1)[0]
            if not target or "://" in target or target.startswith("mailto:"):
                continue
            if not (document.parent / target).exists():
                raise ValueError(f"Broken local link in {document.name}: {target}")
    return str(progress["mission_state"])


def main() -> int:
    try:
        state = check_package(ROOT)
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Completion package check FAILED: {error}")
        return 1
    print(f"Completion package consistent; mission state: {state}.")
    print("Scientific acceptance is not evaluated by this package checker.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
