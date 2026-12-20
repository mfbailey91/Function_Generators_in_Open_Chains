#!/usr/bin/env python3
"""One local supervised P05A attempt. Never restart to query progress."""

import argparse
import json
import sys
from pathlib import Path


def main() -> None:
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run the qualified Python interpreter with -I -B")
    repo = Path(__file__).resolve().parents[1]
    if Path.cwd().resolve() != repo:
        raise SystemExit("Run in the registered repository root")
    sys.path[:0] = [str(repo / "src"), str(repo / "scripts")]
    from inequality_mechanisms.audits.p05a_monitored_admission import (
        TIMING_ID,
        TIMING_IDS,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_bounded_timing import (
        launch,
        probe_monitor,
        status,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import V5_ID

    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--probe-monitor", action="store_true")
    mode.add_argument("--status", action="store_true")
    parser.add_argument("--run-id", choices=sorted(TIMING_IDS))
    args = parser.parse_args()
    if args.probe_monitor:
        report = probe_monitor()
    elif args.status:
        report = status(args.run_id or TIMING_ID)
    else:
        if args.run_id != V5_ID:
            parser.error(
                f"Launch requires --run-id {V5_ID}. Use --status for earlier runs."
            )
        report = launch(repo, args.run_id)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
