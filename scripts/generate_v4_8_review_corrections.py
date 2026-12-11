#!/usr/bin/env python3
"""Generate or verify the guarded V4.8 derived review correction package."""

from __future__ import annotations

import argparse

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4.trade_space_review_corrections import (
    generate_v4_8_review_corrections,
    verify_v4_8_review_corrections,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generate", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.generate:
        result = generate_v4_8_review_corrections(CANONICAL_REPO_ROOT)
    else:
        result = verify_v4_8_review_corrections(CANONICAL_REPO_ROOT)
    print(strict_json(result))


if __name__ == "__main__":
    main()
