"""Authenticate the immutable coarse and middle calibration inventories in place."""

from __future__ import annotations

import argparse
import math
import resource
import subprocess
import time
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.population_campaign import (
    read_population_resource_history,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    calibration_phases,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    open_population_campaign,
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_phase_b import (
    CUSTODY,
    PRIOR_PREFIX,
)


def inspect_prefix(review_checkout: Path, retained_checkout: Path) -> dict[str, Any]:
    """Check the exact native matrix, ledger, manifests, and published ZIP bytes."""
    campaign = open_population_campaign(retained_checkout, resume=False, read_only=True)
    history = read_population_resource_history(
        campaign, require_completion_boundary=False
    )
    if history.active_run_id is not None or history.terminal_state != "settled":
        raise ValueError("retained calibration resource history is unsettled")

    custody = read_population_json(review_checkout / CUSTODY)
    expected = {row["path"]: row for row in custody["files"]}
    members = {}
    for path in campaign.root.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"invalid retained calibration member: {path}")
        if path.is_file():
            members[path.relative_to(campaign.root).as_posix()] = path
    if set(members) != set(expected):
        raise ValueError("retained calibration inventory membership changed")

    pair_digests = {}
    phases = []
    for phase, label in zip(
        calibration_phases(campaign.design)[:2], ("coarse", "middle"), strict=True
    ):
        manifest = campaign._verified_phase_manifest(
            phase, config_digest=campaign.design_digest
        )
        prior = read_population_json(
            review_checkout / PRIOR_PREFIX / f"{label}_inventory_readback.json"
        )
        pairs = [
            {field: pair[field] for field in prior["pairs"][0]}
            for pair in manifest["completed_pairs"]
        ]
        if (
            phase.phase_id != prior["phase"]
            or manifest["n_verified"] != prior["n_verified_pair_cells"]
            or manifest["scientific_digest"] != prior["scientific_digest"]
            or pairs != prior["pairs"]
        ):
            raise ValueError(
                f"retained native phase differs from its receipt: {phase.phase_id}"
            )
        pair_digests.update(
            {
                f"phases/{phase.phase_id}/{pair['path']}": pair["sha256"]
                for pair in manifest["completed_pairs"]
            }
        )
        phases.append(
            {
                "phase_id": phase.phase_id,
                "n_verified_cells": manifest["n_verified"],
                "n_pair_archives": manifest["n_pairs"],
                "scientific_digest": manifest["scientific_digest"],
                "matrix_sha256": manifest["matrix_sha256"],
                "pair_bytes": sum(
                    pair["byte_count"] for pair in manifest["completed_pairs"]
                ),
            }
        )

    retained_bytes = 0
    for name, path in members.items():
        # The native manifest check already hashed the pair ZIPs.
        digest = pair_digests[name] if name in pair_digests else sha256_file(path)
        size = path.stat().st_size
        if size != expected[name]["byte_count"] or digest != expected[name]["sha256"]:
            raise ValueError(f"retained calibration member changed: {name}")
        retained_bytes += size
    if history != read_population_resource_history(
        campaign, require_completion_boundary=False
    ):
        raise ValueError("retained calibration ledger changed during readback")

    return {
        "schema_version": "v4.8.phase_c_prefix_inventory.v1",
        "verification_source_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=review_checkout, text=True
        ).strip(),
        "retained_source_revision": campaign.source_revision,
        "design_digest": campaign.design_digest,
        "historical_environment_schema": campaign.environment["schema_version"],
        "retained_campaign_cpu_seconds": history.total_cpu_seconds,
        "retained_files": len(members),
        "retained_bytes": retained_bytes,
        "phases": phases,
        "scope": "Read-only native inventory and byte custody.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retained-checkout", type=Path, required=True)
    args = parser.parse_args()
    report = inspect_prefix(CANONICAL_REPO_ROOT, args.retained_checkout)
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu_seconds = time.process_time() + children.ru_utime + children.ru_stime
    report["inspection_aggregate_cpu_seconds"] = cpu_seconds
    report["closeout_cpu_seconds_charged"] = math.ceil(cpu_seconds + 0.25)
    print(strict_json(report))


if __name__ == "__main__":
    main()
