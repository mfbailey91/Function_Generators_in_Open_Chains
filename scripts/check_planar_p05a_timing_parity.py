#!/usr/bin/env python3
"""Read-only P04 scientific-field parity for the P05A timing engine."""

from __future__ import annotations

import argparse
import json
import resource
import sys
import time
from pathlib import Path
from typing import Any

from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from inequality_mechanisms.audits.planar_study_package import (
    read_object,
    require,
    verify_study_package,
)
from inequality_mechanisms.experiments.planar_paths.load_study import (
    LOAD_RUN_ID,
    load_shards,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    LOSS_RUN_ID,
    StreamedTiming,
    loss_blocks,
    loss_shards,
)
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol


def check(repo: Path) -> dict[str, Any]:
    start = time.process_time()
    protocol = load_planar_protocol(repo)
    load_root, load_manifest, _ = verify_study_package(
        repo, LOAD_RUN_ID, load_shards(protocol)
    )
    roster = loss_shards(protocol)
    loss_root, loss_manifest, receipt = verify_study_package(repo, LOSS_RUN_ID, roster)
    require(
        load_manifest["status"] == loss_manifest["status"] == "completed",
        "P04 parity prerequisites must be completed",
    )
    fixed = timed = unknown_fixed = unknown_timed = 0
    blocks: list[dict[str, Any]] = []
    max_event_rss = 0

    def observe(event: dict[str, Any]) -> None:
        nonlocal max_event_rss
        max_event_rss = max(max_event_rss, event.get("worker_peak_rss_bytes", 0))

    for key, raw in loss_blocks(
        repo, protocol, load_root, emit=observe, timing_engine=StreamedTiming()
    ):
        old = read_object(loss_root / roster[key])
        fresh = json.loads(json.dumps(raw))
        old_work = new_work = 0
        for expected, actual in zip(old["rows"], fresh["rows"], strict=True):
            fixed += 1
            unknown_fixed += int(
                actual["scenario"] == "nominal"
                and actual["status"] == "unresolved_optimum"
            )
            for policy, got in actual.get("timed", {}).items():
                prev = expected["timed"][policy]
                fixed_schema = set(prev)
                require(
                    set(got) == fixed_schema | {"p05a_reachability"},
                    f"Unexpected timed schema in {key}",
                )
                timed += 1
                unknown_timed += int(got["status"] == "unresolved")
                old_work += prev.pop("attempted_relaxations")
                new_work += got.pop("attempted_relaxations")
                reachability = got.pop("p05a_reachability")
                require(
                    reachability["certified_exact_horizon"]
                    == (got["loss"] is not None),
                    f"P05A certified label disagrees with its witness in {key}",
                )
                require(
                    reachability["optimistic_exact_horizon"]
                    == (got["optimistic_loss"] is not None),
                    f"P05A optimistic label disagrees with its witness in {key}",
                )
        require(old == fresh, f"P05A timing scientific fields differ from P04 in {key}")
        blocks.append(
            {"key": key, "v1_relaxations": old_work, "p05a_relaxations": new_work}
        )

    require(
        (len(blocks), fixed, timed, unknown_fixed, unknown_timed)
        == (12, 432, 144, 3, 6),
        "P05A timing did not verify the complete P04 smoke roster",
    )
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    return receipt | {
        "status": "pass",
        "scope": "historical_P04_scientific_field_parity",
        "software_check_only": True,
        "fixed_feed_attempts": fixed,
        "timed_attempts": timed,
        "nominal_fixed_unresolved_optima": unknown_fixed,
        "timed_unresolved_optima": unknown_timed,
        "different_fields": ["attempted_relaxations", "p05a_reachability"],
        "verified_blocks": blocks,
        "cpu_seconds": time.process_time() - start + child.ru_stime + child.ru_utime,
        "process_peak_RSS_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * (1 if sys.platform == "darwin" else 1024),
        "observed_streamed_loss_event_RSS_peak_bytes": max_event_rss,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", type=Path, default=Path(__file__).resolve().parents[1]
    )
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CPU, (450, 450))
    with threadpool_limits(limits=1):
        payload = check(args.repo.resolve())
    require(
        payload["cpu_seconds"] <= 450,
        "P05A parity exceeded the historical P04 readback allowance",
    )
    print(json.dumps(payload, sort_keys=True))


if __name__ == "__main__":
    main()
