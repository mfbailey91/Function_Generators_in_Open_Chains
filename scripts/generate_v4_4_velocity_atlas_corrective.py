#!/usr/bin/env python3
"""Generate or read-only verify the fresh V4.4 corrective velocity atlas."""

from __future__ import annotations

import argparse
from pathlib import Path

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_4_atlas_artifact import (
    CORRECTIVE_ATLAS_OUTPUT_REL,
    verify_v4_4_corrective_atlas_artifact,
)
from inequality_mechanisms.experiments.v4.intrinsic_velocity_atlas_corrective import (
    DEFAULT_CORRECTIVE_CONFIG_REL,
    REPO_ROOT,
    generate_corrective_velocity_atlas,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CORRECTIVE_CONFIG_REL,
        help="Exact prospective corrective atlas config JSON",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Read-only independent verification of the corrective package",
    )
    args = parser.parse_args()
    result = (
        verify_v4_4_corrective_atlas_artifact(REPO_ROOT / CORRECTIVE_ATLAS_OUTPUT_REL)
        if args.verify
        else generate_corrective_velocity_atlas(config_path=args.config)
    )
    print(strict_json(result))


if __name__ == "__main__":
    main()
