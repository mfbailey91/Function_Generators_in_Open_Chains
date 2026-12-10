#!/usr/bin/env python3
"""Generate, append-only resume, or verify one exact V4.5 flow package."""

from __future__ import annotations

import argparse
import importlib
from pathlib import Path
from typing import Any, cast

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.potential_flow_artifact import (
    REPO_ROOT,
    generate_potential_flow_package,
)
from inequality_mechanisms.experiments.v4.potential_flow_contract import (
    POTENTIAL_FLOW_EXPERIMENT_REL,
    POTENTIAL_FLOW_SMOKE_ROOT,
    POTENTIAL_FLOW_STUDY_ROOT,
)


def _verify(scope: str, *, workers: int = 1) -> dict[str, Any]:
    try:
        module = importlib.import_module(
            "inequality_mechanisms.audits.v4_5_potential_flow_artifact"
        )
    except ModuleNotFoundError as exc:  # pragma: no cover - pre-integration only
        raise SystemExit(
            "independent V4.5 potential-flow verifier is not installed"
        ) from exc
    relative = (
        POTENTIAL_FLOW_SMOKE_ROOT if scope == "smoke" else POTENTIAL_FLOW_STUDY_ROOT
    )
    result = module.verify_v4_5_potential_flow_artifact(
        REPO_ROOT / relative, workers=workers
    )
    if not isinstance(result, dict):
        raise TypeError("independent potential-flow verifier returned a non-object")
    return cast(dict[str, Any], result)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scope",
        choices=("smoke", "study"),
        required=True,
        help="Exact prospectively frozen potential-flow matrix",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=POTENTIAL_FLOW_EXPERIMENT_REL,
        help="Exact canonical potential-flow experiment JSON",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Append only guard-verified missing shards in an incomplete package",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Read-only independent verification; never generates or resumes",
    )
    parser.add_argument(
        "--verify-workers",
        type=int,
        default=None,
        help="Use 1–8 independent trajectory replay workers with --verify",
    )
    args = parser.parse_args()
    if args.verify_workers is not None and not args.verify:
        parser.error("--verify-workers requires --verify")
    if args.verify_workers is not None and not 1 <= args.verify_workers <= 8:
        parser.error("--verify-workers must be between 1 and 8")
    if args.resume and args.verify:
        parser.error("--resume and --verify are mutually exclusive")
    result = (
        _verify(args.scope, workers=args.verify_workers or 1)
        if args.verify
        else generate_potential_flow_package(
            scope=args.scope,
            config_path=args.config,
            resume=args.resume,
        )
    )
    print(strict_json(result))


if __name__ == "__main__":
    main()
