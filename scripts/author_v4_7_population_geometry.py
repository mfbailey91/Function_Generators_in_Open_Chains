#!/usr/bin/env python3
"""Freeze the geometry-only V4.7 pool from the committed V4.6 task bank."""

from __future__ import annotations

import argparse
import gzip
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.audits.v4_production_guard import (
    load_mission_registry,
    sha256_file,
    verify_mission_locks,
)
from inequality_mechanisms.experiments.v4.paired_population_bank import (
    UnfilledPopulationPool,
    build_population_bank,
)
from inequality_mechanisms.experiments.v4.population_bank_artifact import (
    MAX_POPULATION_BANK_COMPRESSED_BYTES,
    POPULATION_GEOMETRY_BANK_REL,
    load_population_geometry_bank,
)

ROOT = CANONICAL_REPO_ROOT
PROGRESS = Path("docs/software/planning/codex/V4_8_COMPLETION/progress.json")


def _git(*args: str) -> str:
    return subprocess.run(
        ("git", "-C", str(ROOT), *args), capture_output=True, text=True, check=True
    ).stdout.strip()


def _summary(bank: dict[str, Any]) -> dict[str, Any]:
    return {
        "geometry_bank": POPULATION_GEOMETRY_BANK_REL.as_posix(),
        "source_revision": bank["source_revision"],
        "geometry_bank_digest": bank["sha256"],
        "task_bank_digest": bank["task_bank_digest"],
        "n_accepted_pairs": len(bank["pairs"]),
        "n_outer_pair_proposals": len(bank["proposal_ledger"]),
        "cohort_counts": {
            cohort: sum(len(group["allocation"][cohort]) for group in bank["strata"])
            for cohort in ("calibration", "pilot", "production", "heldout", "unused")
        },
    }


def _retain_failed_attempt(
    revision: str, error: UnfilledPopulationPool, *, cpu_seconds: float
) -> Path:
    diagnostics = ROOT / "diagnostics/v4_8_failed_attempts"
    if diagnostics.resolve() != diagnostics:
        raise ValueError(
            "failed-attempt diagnostics path aliases another tree"
        ) from error
    diagnostics.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(
        prefix=f"v4_7_geometry_unfilled_{revision[:12]}_",
        suffix=".json.gz",
        dir=diagnostics,
    )
    path = Path(name)
    with (
        os.fdopen(fd, "wb") as raw,
        gzip.GzipFile(
            fileobj=raw,
            mode="wb",
            filename="",
            mtime=0,
        ) as stream,
    ):
        stream.write(
            (
                strict_json(
                    {
                        "source_revision": revision,
                        "disposition": "unfilled_population_pool",
                        "reason": error.reason,
                        "cpu_seconds": cpu_seconds,
                        "n_accepted_pairs": error.n_accepted,
                        "proposal_ledger": error.ledger,
                    },
                    indent=None,
                )
                + "\n"
            ).encode()
        )
    return path


def _freeze() -> dict[str, Any]:
    target = ROOT / POPULATION_GEOMETRY_BANK_REL
    if target.exists() or target.is_symlink():
        raise ValueError("population geometry bank already exists; use --verify")
    if target.parent.resolve(strict=True) != target.parent:
        raise ValueError(
            "the population bank parent must be the exact config directory"
        )
    mission = load_mission_registry(ROOT)
    if _git("branch", "--show-current") != mission.branch:
        raise ValueError("population source must be committed on the mission branch")
    verify_mission_locks(ROOT, mission)
    if _git("status", "--porcelain", "--untracked-files=all"):
        raise ValueError(
            "population authoring requires a clean committed source and task bank"
        )
    progress = read_json_text((ROOT / PROGRESS).read_text(encoding="utf-8"))
    if progress["stages"]["V4.6"]["state"] != "internally_complete":
        raise ValueError(
            "complete the V4.6 internal gate before authoring the V4.7 population"
        )
    revision = _git("rev-parse", "HEAD")
    start_cpu = time.process_time()
    try:
        bank = build_population_bank(source_revision=revision, repo_root=ROOT)
    except UnfilledPopulationPool as exc:
        path = _retain_failed_attempt(
            revision, exc, cpu_seconds=time.process_time() - start_cpu
        )
        raise SystemExit(f"{exc}. Failed proposal ledger retained at {path}") from exc
    if _git("rev-parse", "HEAD") != revision or _git(
        "status", "--porcelain", "--untracked-files=all"
    ):
        raise ValueError("source changed while authoring the population")
    with tempfile.NamedTemporaryFile(
        dir=target.parent, prefix=".v4-7-bank-", delete=False
    ) as raw:
        temporary = Path(raw.name)
        try:
            with gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as stream:
                stream.write((strict_json(bank, indent=None) + "\n").encode())
            raw.flush()
            os.fsync(raw.fileno())
            sha256_file(temporary, max_bytes=MAX_POPULATION_BANK_COMPRESSED_BYTES)
            os.link(temporary, target, follow_symlinks=False)
        finally:
            temporary.unlink()
    return {**_summary(bank), "cpu_seconds": time.process_time() - start_cpu}


def _verify(*, replay: bool) -> dict[str, Any]:
    bank = load_population_geometry_bank(ROOT)
    revision = bank["source_revision"]
    if _git("rev-parse", f"{revision}^{{commit}}") != revision:
        raise ValueError("the population bank does not identify a committed source")
    if (
        replay
        and build_population_bank(source_revision=revision, repo_root=ROOT) != bank
    ):
        raise ValueError(
            "complete proposal and certificate replay differs from the retained bank"
        )
    return {**_summary(bank), "complete_geometry_replay": replay}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group(required=True)
    flags.add_argument("--freeze", action="store_true")
    flags.add_argument("--verify", action="store_true")
    flags.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    print(strict_json(_freeze() if args.freeze else _verify(replay=args.replay)))


if __name__ == "__main__":
    main()
