#!/usr/bin/env python3
"""Run, resume, or independently verify the frozen V4.7 paired population."""

from __future__ import annotations

import argparse
import signal
from collections.abc import Mapping
from pathlib import Path
from types import FrameType
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_7_population_campaign import (
    verify_v4_7_calibration_prefix,
    verify_v4_7_population_campaign,
)
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4.population_campaign import (
    UnknownPopulationCpuUsage,
    run_population_campaign,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    PopulationCampaignError,
    open_population_campaign,
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_resource_projection import (
    ResourceProfile,
    parse_resource_profiles,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generate", action="store_true")
    mode.add_argument("--resume", action="store_true")
    mode.add_argument("--verify", action="store_true")
    mode.add_argument(
        "--verify-calibration",
        action="store_true",
        help="replay the sealed coarse-to-middle comparison from a settled campaign",
    )
    parser.add_argument(
        "--geometry-cpu-seconds",
        type=float,
        help="measured CPU charge for retained geometry authoring attempts",
    )
    parser.add_argument(
        "--resource-profiles",
        type=Path,
        help="read proposed machine-specific resource bounds for generation or resume",
    )
    args = parser.parse_args()
    if args.generate != (args.geometry_cpu_seconds is not None):
        parser.error("--generate requires --geometry-cpu-seconds")
    if args.resource_profiles is not None and not (args.generate or args.resume):
        parser.error("--resource-profiles requires --generate or --resume")
    profiles: tuple[ResourceProfile, ...] = ()
    if args.resource_profiles is not None:
        try:
            profiles = parse_resource_profiles(
                read_population_json(args.resource_profiles.resolve(strict=True))
            )
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    try:
        campaign = open_population_campaign(
            CANONICAL_REPO_ROOT,
            resume=args.resume,
            geometry_cpu_seconds=args.geometry_cpu_seconds,
            read_only=args.verify or args.verify_calibration,
            resource_profiles=profiles,
        )
    except PopulationCampaignError as exc:
        if args.resource_profiles is None:
            raise
        parser.error(str(exc))
    if args.verify_calibration:
        print(strict_json(verify_v4_7_calibration_prefix(campaign)), flush=True)
        return 0
    if args.verify:
        print(strict_json(verify_v4_7_population_campaign(campaign)), flush=True)
        return 0

    stopping = False

    def request_checkpoint(_signum: int, _frame: FrameType | None) -> None:
        nonlocal stopping
        stopping = True

    def progress(record: Mapping[str, Any]) -> None:
        print(strict_json(dict(record), indent=None), flush=True)

    signal.signal(signal.SIGINT, request_checkpoint)
    signal.signal(signal.SIGTERM, request_checkpoint)
    try:
        total = run_population_campaign(
            campaign,
            on_progress=progress,
            stop_requested=lambda: stopping,
            resource_profiles=profiles,
        )
    except UnknownPopulationCpuUsage as exc:
        print(
            strict_json(
                {
                    "status": "incomplete_execution",
                    "reason": "unknown_cpu_usage",
                    "detail": str(exc),
                    "run_id": exc.run_id,
                    "last_known_cpu_seconds": exc.last_known_cpu_seconds,
                    "last_known_remaining_cpu_seconds": (
                        exc.last_known_remaining_cpu_seconds
                    ),
                }
            ),
            flush=True,
        )
        return 2
    print(strict_json(total), flush=True)
    return 0 if total["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
