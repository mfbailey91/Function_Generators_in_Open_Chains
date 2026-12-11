#!/usr/bin/env python3
"""Generate, verify, or independently re-render the V4.8 scientific review packet."""

from __future__ import annotations

import argparse
from pathlib import Path

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4.trade_space_closeout import (
    generate_incomplete_trade_space_review,
    generate_trade_space_closeout,
    regenerate_retained_trade_space,
    verify_incomplete_trade_space_review,
    verify_trade_space_closeout,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generate", action="store_true")
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--preview", action="store_true")
    mode.add_argument("--partial", action="store_true")
    mode.add_argument("--verify-partial", action="store_true")
    mode.add_argument("--render-retained", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    needs_output = (
        args.preview or args.partial or args.verify_partial or args.render_retained
    )
    if needs_output != (args.output is not None):
        parser.error(
            "--output is required only with --preview, --partial, "
            "--verify-partial, or --render-retained"
        )
    root = CANONICAL_REPO_ROOT
    if args.generate:
        raw = generate_trade_space_closeout(root)
    elif args.preview:
        raw = generate_trade_space_closeout(root, preview_output=args.output)
    elif args.partial:
        raw = generate_incomplete_trade_space_review(root, args.output)
    elif args.verify_partial:
        raw = verify_incomplete_trade_space_review(root, args.output)
    elif args.verify:
        raw = verify_trade_space_closeout(root)
    else:
        raw = regenerate_retained_trade_space(root, args.output)
    print(strict_json(raw))


if __name__ == "__main__":
    main()
