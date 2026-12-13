"""Summarize verified diagnostic clocks by lane and policy."""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    read_population_json,
)

_PACKET = Path("docs/software/planning/codex/V4_8_PHASE_B")
_NATIVE = Path("results/v4_review/v4_7_fine_mixed_qualification_retry")


def summarize(repo: Path) -> dict[str, Any]:
    receipt = read_population_json(
        repo / _PACKET / "verification/phase_c_mixed_retry/readback.json"
    )
    raw = (repo / _NATIVE / "supervisor.jsonl").read_bytes()
    if (
        hashlib.sha256(raw).hexdigest() != receipt["supervisor_journal_sha256"]
        or not receipt["native_archive"]["full_replay_verified"]
    ):
        raise ValueError("The complete diagnostic journal differs from its readback")
    observations: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    for line in raw.splitlines():
        event = json.loads(line)
        if event["event"] != "stage_completed":
            continue
        lane, stage = event["lane"], event["stage"]
        if stage == "planning_search":
            key = (lane, stage, event["details"]["algorithm"])
        elif stage == "evaluate_policy":
            key = (lane, stage, event["details"]["policy_id"])
        else:
            continue
        observations[key].append(event["elapsed_cpu_seconds"])
    return {
        "scope": "Observed stage costs inclusive of their own nested work",
        "qualified_upper_bounds": False,
        "source_revision": receipt["source_revision"],
        "supervisor_journal_sha256": receipt["supervisor_journal_sha256"],
        "stage_distributions": [
            {
                "lane": lane,
                "stage": stage,
                "policy": policy,
                "observations": len(samples),
                "total_cpu_seconds": math.fsum(samples),
                "mean_cpu_seconds": math.fsum(samples) / len(samples),
                "median_cpu_seconds": median(samples),
                "maximum_cpu_seconds": max(samples),
            }
            for (lane, stage, policy), samples in sorted(observations.items())
        ],
        "stage_clocks": receipt["observations"]["stage_summary"],
        "cached_policy_accesses": receipt["observations"][
            "measured_warm_planning_accesses"
        ],
        "settled_measurements": receipt["settlement"]["worker_supervisor_settlement"],
    }


if __name__ == "__main__":
    print(strict_json(summarize(CANONICAL_REPO_ROOT)))
