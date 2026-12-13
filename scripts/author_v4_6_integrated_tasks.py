#!/usr/bin/env python3
"""Freeze the exact V4.6 task bank, or replay and verify the committed bank."""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    AUTHORING_REL,
    BANK_REL,
    build_integrated_task_bank,
    integrated_geometry_preflight,
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench import (
    assert_v4_2b_source_lock,
)

_PROGRESS_REL = Path("docs/software/planning/codex/V4_8_COMPLETION/progress.json")


def _git(*args: str) -> bytes:
    return subprocess.run(
        ("git", "-C", str(CANONICAL_REPO_ROOT), *args),
        check=True,
        capture_output=True,
    ).stdout


def _summary(bank: dict[str, Any]) -> dict[str, Any]:
    return {
        "relative_path": str(BANK_REL),
        "source_revision": bank["authoring_revision"],
        "bank_digest": bank["sha256"],
        "tasks": {row["bank_id"]: len(row["tasks"]) for row in bank["banks"]},
        "proposals": {row["bank_id"]: row["proposal_count"] for row in bank["banks"]},
        "required_q_domain": bank["geometry"]["required_q_domain"],
    }


def _freeze() -> dict[str, Any]:
    root = CANONICAL_REPO_ROOT
    target = root / BANK_REL
    if target.exists() or target.is_symlink():
        raise ValueError(f"task bank already exists at {BANK_REL}; use --verify")
    if target.parent.resolve(strict=True) != target.parent:
        raise ValueError("the task-bank parent must be the canonical config directory")
    if _git("status", "--porcelain", "--untracked-files=all").strip():
        raise ValueError("task-bank authoring requires a clean committed source")
    revision = _git("rev-parse", "HEAD").decode("ascii").strip()
    progress = read_json_text((root / _PROGRESS_REL).read_text(encoding="utf-8"))
    if progress["stages"]["V4.5"]["state"] != "internally_complete":
        raise ValueError(
            "complete the V4.5 internal gate before freezing the V4.6 bank"
        )
    assert_v4_2b_source_lock()
    preflight = integrated_geometry_preflight(root)
    if len(preflight) != 51 or any(
        row["geometry_status"] != "eligible" for row in preflight
    ):
        raise ValueError("every canonical arm must contain the full declared B")
    bank = build_integrated_task_bank(authoring_revision=revision, repo_root=root)
    if (
        _git("rev-parse", "HEAD").decode("ascii").strip() != revision
        or _git("status", "--porcelain", "--untracked-files=all").strip()
    ):
        raise ValueError("source changed while authoring the task bank")
    with tempfile.NamedTemporaryFile(
        dir=target.parent, prefix=".integrated-bank-", delete=False
    ) as out:
        temporary = Path(out.name)
        try:
            out.write((strict_json(bank) + "\n").encode("utf-8"))
            out.flush()
            os.fsync(out.fileno())
            os.link(temporary, target, follow_symlinks=False)
        finally:
            temporary.unlink()
    return _summary(bank)


def _verify() -> dict[str, Any]:
    bank = load_integrated_task_bank()
    revision = bank["authoring_revision"]
    if _git("rev-parse", f"{revision}^{{commit}}").decode("ascii").strip() != revision:
        raise ValueError("task authoring source is not the recorded commit")
    committed = _git("show", f"{revision}:{AUTHORING_REL.as_posix()}")
    if committed != (CANONICAL_REPO_ROOT / AUTHORING_REL).read_bytes():
        raise ValueError("committed authoring config differs from the verified source")
    return _summary(bank)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--freeze", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    print(strict_json(_verify() if args.verify else _freeze()))


if __name__ == "__main__":
    main()
