#!/usr/bin/env python3
"""Generate, resume, or read-only verify one V4.4 tracking package."""

from __future__ import annotations

import argparse
import importlib
from pathlib import Path
from typing import Any, cast

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.velocity_tracking_artifact import (
    REPO_ROOT,
    generate_velocity_tracking_package,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_config import (
    TRACKING_EXPERIMENT_REL,
    TRACKING_SMOKE_ROOT,
    TRACKING_STUDY_ROOT,
)


def _verify(scope: str) -> dict[str, Any]:
    try:
        module = importlib.import_module(
            "inequality_mechanisms.audits.v4_4_tracking_artifact"
        )
    except ModuleNotFoundError as exc:  # pragma: no cover - pre-integration only
        raise SystemExit("independent V4.4 tracking verifier is not installed") from exc
    relative = TRACKING_SMOKE_ROOT if scope == "smoke" else TRACKING_STUDY_ROOT
    result = module.verify_v4_4_tracking_artifact(REPO_ROOT / relative)
    if not isinstance(result, dict):
        raise TypeError("independent tracking verifier returned a non-object")
    return cast(dict[str, Any], result)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scope",
        choices=("smoke", "study"),
        required=True,
        help="Exact prospectively frozen tracking matrix",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=TRACKING_EXPERIMENT_REL,
        help="Exact prospective tracking experiment JSON",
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
    args = parser.parse_args()
    if args.resume and args.verify:
        parser.error("--resume and --verify are mutually exclusive")
    result = (
        _verify(args.scope)
        if args.verify
        else generate_velocity_tracking_package(
            scope=args.scope,
            config_path=args.config,
            resume=args.resume,
        )
    )
    print(strict_json(result))


if __name__ == "__main__":
    main()
