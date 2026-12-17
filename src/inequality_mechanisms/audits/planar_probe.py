"""Authenticate one fine witness and repeat the complete bounded pass."""

from __future__ import annotations

import json
from itertools import product
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.planar_study_package import (
    read_object,
    require,
    verify_study_package,
)
from inequality_mechanisms.experiments.planar_paths.probe_study import (
    PROBE_SHARDS,
    compute_probe,
    probe_config,
)
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol
from inequality_mechanisms.experiments.planar_paths.static_study import json_bytes


def verify_planar_probe(repo: Path, run_id: str) -> dict[str, Any]:
    root, manifest, receipt = verify_study_package(repo, run_id, PROBE_SHARDS)
    if manifest["status"] != "completed":
        return receipt | {"status": manifest["status"], "verified_probe_rows": 0}
    require(
        not receipt["resource_projection_identity_issues"],
        "Fine probe runtime is unqualified",
    )
    old = read_object(root / "witness.json")
    config = probe_config(repo, run_id)
    arms = load_planar_protocol(repo).config["matrix"]["arm_ids"]
    domains = ("historical_b", "full_paired")
    route = old["route_results"]
    timed = old["timed_results"]
    require(
        len(route) == 18
        and {(r["arm_id"], r["domain"], r["objective"]) for r in route}
        == set(product(arms, domains, ("travel", "load", "loss")))
        and len(timed) == 12
        and {(r["arm_id"], r["domain"], r["policy"]) for r in timed}
        == set(product(arms, domains, ("with_waits", "no_waits"))),
        "Probe lost an arm, domain or objective",
    )
    fresh = json.loads(json_bytes(compute_probe(repo, config, lambda _: None)))
    direct = {k: v for k, v in old.items() if k != "phase_measurements"}
    newer = {k: v for k, v in fresh.items() if k != "phase_measurements"}
    require(direct == newer, "Fresh fine witness differs from the archive")
    return receipt | {
        "status": "pass",
        "verified_probe_rows": len(route) + len(timed),
        "fresh_phase_measurements": fresh["phase_measurements"],
    }
