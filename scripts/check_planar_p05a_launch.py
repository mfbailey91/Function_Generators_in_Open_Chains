#!/usr/bin/env python3
"""List P05A launch blockers without opening an archive."""

import argparse
import json
from pathlib import Path

from inequality_mechanisms.audits.p05a_launch_readiness import launch_readiness


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args = parser.parse_args()
    print(json.dumps(launch_readiness(Path.cwd(), args.run_id), indent=2))


if __name__ == "__main__":
    main()
