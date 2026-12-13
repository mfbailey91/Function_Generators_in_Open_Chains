#!/usr/bin/env python3
"""Run bounded V4.8 replay, or dispatch one exact registered operation."""

from __future__ import annotations

import argparse
from pathlib import Path

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_8_reproducibility import (
    dispatch_registered_render,
    dispatch_registered_resume,
    dispatch_registered_verification,
    generate_small_uqx_validation_package,
    inspect_registered_resume,
    registered_campaign_ids,
    verify_small_uqx_validation_package,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    validate = commands.add_parser(
        "validate",
        help="write and replay-audit one small real U-to-Q-to-X package",
    )
    validate.add_argument("--output", type=Path, required=True)

    verify_validation = commands.add_parser(
        "verify-validation",
        help="read-only verify and rebuild a small validation package",
    )
    verify_validation.add_argument("--root", type=Path, required=True)

    inspect = commands.add_parser(
        "inspect-resume",
        help="read-only authenticate one explicitly selected incomplete campaign",
    )
    inspect.add_argument(
        "--campaign",
        choices=registered_campaign_ids(resumable_only=True),
        required=True,
    )

    resume = commands.add_parser(
        "resume",
        help="invoke the selected campaign's existing guarded resume CLI",
    )
    resume.add_argument(
        "--campaign",
        choices=registered_campaign_ids(resumable_only=True),
        required=True,
    )

    verify = commands.add_parser(
        "verify-evidence",
        help="invoke one selected campaign's read-only independent verifier",
    )
    verify.add_argument("--campaign", choices=registered_campaign_ids(), required=True)

    render = commands.add_parser(
        "render",
        help="regenerate the closeout view from retained rows in a fresh root",
    )
    render.add_argument("--output", type=Path, required=True)
    return parser


def main() -> int:
    args = _parser().parse_args()
    if args.command == "validate":
        print(
            strict_json(generate_small_uqx_validation_package(REPO_ROOT, args.output))
        )
        return 0
    if args.command == "verify-validation":
        print(strict_json(verify_small_uqx_validation_package(REPO_ROOT, args.root)))
        return 0
    if args.command == "inspect-resume":
        print(strict_json(inspect_registered_resume(REPO_ROOT, args.campaign)))
        return 0
    if args.command == "resume":
        return dispatch_registered_resume(REPO_ROOT, args.campaign)
    if args.command == "verify-evidence":
        return dispatch_registered_verification(REPO_ROOT, args.campaign)
    if args.command == "render":
        return dispatch_registered_render(REPO_ROOT, args.output)
    raise AssertionError(f"unhandled command {args.command!r}")


if __name__ == "__main__":
    raise SystemExit(main())
