"""Read-only host review of the spatial proposal. Success requires a hold."""

import hashlib
import json
import sys
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]


def check():
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts"), str(HERE)]

    from check_planar_p05a_candidate import verify_candidate
    from worksheet import RUN, E, H, N, proposal

    from inequality_mechanisms.audits.p05a_launch_readiness import launch_readiness
    from inequality_mechanisms.audits.p05a_memory import verified_historical_dimensions
    from inequality_mechanisms.audits.p05a_qualification import digest
    from inequality_mechanisms.experiments.planar_paths.loss_study import (
        nominal_loss_model,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
        load_p05a_protocol,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import (
        TimingVerificationLimits,
        _working_components,
    )

    if not __debug__:
        raise RuntimeError("Assertions required")
    draft = proposal()
    draft_file = HERE / "admission.draft.json"
    if draft_file.exists():
        assert (
            draft_file.read_bytes()
            == (json.dumps(draft, indent=2, allow_nan=False) + "\n").encode()
        )
    for name, expected in draft["input_sha256_at_baseline"].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected, name
    assert draft["launch_authorized"] is False and draft["authorized_cpu_seconds"] == 0
    assert all(value is None for value in draft["required_before_activation"].values())
    caps = draft["proposed_lifecycle"]
    phases = list(caps["phase_budgets"].values())
    assert caps["numerical_retries"] == 0 and len(phases) == 3
    for p in phases:
        assert (
            p["worker_cpu_seconds"]
            + p["supervisor_cpu_seconds"]
            + p["termination_margin_seconds"]
            == p["aggregate_cpu_seconds"]
        )
    assert (
        sum(p["aggregate_cpu_seconds"] for p in phases) + caps["handoff_cpu_seconds"]
        == caps["max_cpu_seconds"]
        == 80 * 3600
    )
    assert (
        sum(p["wall_seconds"] for p in phases) + caps["handoff_wall_seconds"]
        == caps["max_wall_seconds"]
        == 100 * 3600
    )
    assert (
        caps["observed_early_stop_bytes"] + caps["reserve_bytes"]
        == caps["observed_ceiling_bytes"]
        == 4 * 2**30
    )

    candidate = verify_candidate(ROOT)
    ready = launch_readiness(ROOT, RUN)
    assert candidate["status"] == "pass" and candidate["runs"][RUN] == "reserved"
    assert ready["decision"] == "held" and ready["registry_status"] == "reserved"
    assert ready["registered_root"] == draft["destination"]
    assert (
        ready["shape"] == tuple(draft["run"]["settings"])
        and ready["processor"] == draft["target_host"]
    )
    assert ready["verified_predecessor_locks"] == 36
    assert {b["key"] for b in ready["blockers"]} == {
        "registered_admission",
        "clock_adoption",
        "phase_allowances",
        "whole_process_bounds",
    }
    graph = verified_historical_dimensions(ROOT, RUN)
    assert (graph.nodes, graph.directed_edges) == (N, E)
    model = nominal_loss_model(load_p05a_protocol(ROOT).config)
    assert digest(asdict(model)) == draft["nominal_model_sha256"]
    work = draft["per_phase_work_template"]
    proof = TimingVerificationLimits(**work["verifier"])
    proof_bytes = _working_components(N, E, N, H, 32, proof)
    solver_bytes = sum(
        candidate["conditional_solver_array_memory_bytes"][
            "fine_spatial_old_observed_dimensions"
        ].values()
    )
    assert (
        proof_bytes <= proof.max_working_bytes
        and solver_bytes <= work["producer"]["solver_ceiling_bytes"]
    )
    return {
        "purpose": "check_reservation_only",
        "candidate": candidate["status"],
        "matching_baseline_files": len(draft["input_sha256_at_baseline"]),
        "conditional_solver_bytes": solver_bytes,
        "conditional_verifier_bytes": proof_bytes,
        "whole_process_memory_bound": candidate["whole_process_memory_bound"],
        "readiness": ready,
    }


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
