#!/usr/bin/env python3
"""Read back P05A's retrospective static and smoke-view controls."""

import argparse
import json
from pathlib import Path

from inequality_mechanisms.audits.planar_p05a_science import audit_p05a_static
from inequality_mechanisms.experiments.planar_paths.p05a_force_controls import (
    matched_affine_loss_control,
)
from inequality_mechanisms.experiments.planar_paths.review_p05a import (
    p05a_smoke_view_data,
)
from inequality_mechanisms.experiments.planar_paths.review_view_p05a import (
    render_p05a_smoke_view,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument("--html", action="store_true", help="print the isolated viewer")
    args = parser.parse_args()
    smoke = p05a_smoke_view_data(args.repo)
    if args.html:
        print(render_p05a_smoke_view(smoke))
        return 0
    audit = audit_p05a_static(args.repo)
    affine = matched_affine_loss_control()
    if affine["status"] != "pass" or not audit["integrals"]["passed"]:
        raise ValueError("P05A scientific control did not pass")
    view = {
        key: value
        for key, value in smoke.items()
        if key not in {"direct_fixed_feed", "examples"}
    }
    print(
        json.dumps(
            {"status": "pass", "static": audit, "matched_affine": affine, "view": view},
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
