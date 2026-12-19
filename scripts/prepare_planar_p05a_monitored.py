#!/usr/bin/env python3
"""Prepare the six registration files in a new external directory on clean S."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    if Path.cwd().resolve() != repo or not (
        sys.flags.isolated and sys.dont_write_bytecode
    ):
        parser.error("Run qualified Python -I -B in the registered repository root")
    sys.path[:0] = [str(repo / "src"), str(repo / "scripts")]
    from inequality_mechanisms.audits.p05a_monitored_admission import (
        SUCCESSOR_ID,
        encoded,
        pointer,
    )
    from inequality_mechanisms.audits.p05a_monitored_registration import (
        successor_registration_files,
    )

    if args.run_id != SUCCESSOR_ID:
        parser.error(f"Prepare only the separately authorized {SUCCESSOR_ID}")
    output = args.output_dir.expanduser().absolute()
    if output.is_symlink() or output.exists() or output.resolve().is_relative_to(repo):
        parser.error("A fresh staging directory outside the repository is required")
    files = successor_registration_files(repo)
    output.mkdir(mode=0o700)
    for path, document in files.items():
        target = output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(encoded(document))
    print(json.dumps([pointer(path, value) for path, value in files.items()], indent=2))


if __name__ == "__main__":
    main()
