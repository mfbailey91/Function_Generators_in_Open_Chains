#!/usr/bin/env python3
"""One local supervised P05A attempt. Never restart to query progress."""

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
    from inequality_mechanisms.experiments.planar_paths.p05a_bounded_timing import (
        job_path,
        launch,
        probe_monitor,
    )

    args = sys.argv[1:]
    if args == ["--probe-monitor"]:
        print(json.dumps(probe_monitor()))
    elif args == ["--status"]:
        print((job_path() / "status.json").read_text())
    elif not args:
        print(json.dumps(launch(repo), indent=2, allow_nan=False))
    else:
        raise SystemExit("Use no arguments to launch, --probe-monitor or --status")


if __name__ == "__main__":
    main()
