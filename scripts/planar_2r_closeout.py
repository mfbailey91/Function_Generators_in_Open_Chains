"""Separate, single-use finite 2R commands. No predecessor launch path."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.finite_admission import (
    HOST,
    PLAN,
    RUNS,
    file_for,
    git,
    limits,
    preflight,
    projection,
    qualification,
    registration,
    require,
    scope,
    source_check,
)
from inequality_mechanisms.experiments.planar_paths.finite_driver import (
    ROLES,
    launch,
    rehearse,
    status,
    verify_archive,
)
from inequality_mechanisms.experiments.planar_paths.finite_evidence import save


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "plan",
            "rehearse",
            "qualify",
            "register",
            "preflight",
            "run",
            "status",
            "offline",
            "report",
            "atlas-references",
            "atlas-register",
            "atlas",
        ),
    )
    parser.add_argument("study", choices=("B", "R", "atlas"))
    parser.add_argument("--fixture-stop", choices=ROLES)
    args = parser.parse_args()
    repo = Path.cwd()
    cmd = args.command
    study = args.study
    os.umask(0o077)
    require(
        __debug__ and sys.flags.dont_write_bytecode and sys.flags.isolated,
        "Use isolated -IB",
    )
    require(
        Path(__file__).resolve() == repo / "scripts/planar_2r_closeout.py",
        "Use exact checkout",
    )
    require(
        args.fixture_stop is None or cmd == "rehearse",
        "Fixture stops apply only to rehearsals",
    )
    require(cmd.startswith("atlas") == (study == "atlas"), "Incompatible study")
    result: dict[str, Any]
    if cmd == "atlas-references":
        from inequality_mechanisms.experiments.planar_paths.finite_atlas import (
            archive_only,
            render,
        )

        sys.stdout.buffer.write(render(archive_only(repo)).encode())
        return
    if cmd == "status":
        result = status(study)
    elif cmd == "plan":
        design = scope(repo, study)
        result = dict(
            study=study,
            plan=design[study],
            schedule=limits(design, study),
            projection=projection(repo, study),
            source=git(repo, "rev-parse", "HEAD"),
            approval_record=(repo / PLAN / "owner.json").is_file(),
            status=status(study)["state"],
        )
    elif cmd == "rehearse":
        result = rehearse(repo, study, break_at=args.fixture_stop)
    elif cmd == "qualify":
        result = qualification(repo, study, source_check(repo))
    elif cmd in ("register", "atlas-register"):
        source = source_check(repo)
        if study == "atlas":
            from inequality_mechanisms.experiments.planar_paths.finite_atlas import (
                atlas_admission,
            )

            result = atlas_admission(repo, source)
        else:
            require(not os.path.lexists(HOST / RUNS[study]), "Spent start")
            result = registration(repo, study, source)
        target = repo / file_for(study)
        require(
            target.resolve() == target and not os.path.lexists(target),
            "Admission file already occupied",
        )
        target.parent.mkdir(exist_ok=True)
        save(
            target,
            (
                json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
            ).encode(),
        )
    elif cmd == "preflight":
        result = preflight(repo, study)
    elif cmd == "run":
        result = launch(repo, study)
    elif cmd == "atlas":
        from inequality_mechanisms.experiments.planar_paths.finite_atlas import publish

        result = publish(repo)
    else:
        result = verify_archive(repo, study, host=cmd == "offline")
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False), flush=True)
    if result.get("state") == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
