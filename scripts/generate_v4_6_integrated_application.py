#!/usr/bin/env python3
"""Generate, append-only resume, or verify one exact V4.6 package."""

from __future__ import annotations

import argparse
import importlib
from typing import Any, cast

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.integrated_application_artifact import (
    MAX_NATIVE_WORKERS,
    REPO_ROOT,
    generate_integrated_application_package,
)
from inequality_mechanisms.experiments.v4.integrated_transport import (
    SMOKE_ROOT,
    STUDY_ROOT,
)


def _verify(scope: str, *, workers: int = 1) -> dict[str, Any]:
    try:
        module = importlib.import_module(
            "inequality_mechanisms.audits.v4_6_integrated_application_artifact"
        )
    except ModuleNotFoundError as exc:  # pragma: no cover - pre-integration only
        raise SystemExit(
            "independent V4.6 integrated-application verifier is not installed"
        ) from exc
    relative = SMOKE_ROOT if scope == "smoke" else STUDY_ROOT
    result = module.verify_v4_6_integrated_application_artifact(
        REPO_ROOT / relative, workers=workers
    )
    if not isinstance(result, dict):
        raise TypeError("independent V4.6 verifier returned a non-object")
    return cast(dict[str, Any], result)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scope",
        choices=("smoke", "study"),
        required=True,
        help="Exact prospectively frozen integrated matrix",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--resume",
        action="store_true",
        help="Append only guard-verified missing shards in an incomplete package",
    )
    mode.add_argument(
        "--verify",
        action="store_true",
        help="Read-only independent verification; never generates or resumes",
    )
    parser.add_argument(
        "--native-workers",
        type=int,
        choices=range(1, MAX_NATIVE_WORKERS + 1),
        help="Use independent native case workers for study generation or resume",
    )
    parser.add_argument(
        "--verify-workers",
        type=int,
        choices=range(1, 9),
        help="Use 1–8 independent replay workers with --scope study --verify",
    )
    args = parser.parse_args()
    if args.native_workers is not None and (args.verify or args.scope != "study"):
        parser.error("--native-workers requires study generation or resume")
    if args.verify_workers is not None and (not args.verify or args.scope != "study"):
        parser.error("--verify-workers requires --scope study --verify")
    result = (
        _verify(args.scope, workers=args.verify_workers or 1)
        if args.verify
        else generate_integrated_application_package(
            scope=args.scope,
            resume=args.resume,
            native_workers=args.native_workers or 1,
        )
    )
    print(strict_json(result))


if __name__ == "__main__":
    main()
