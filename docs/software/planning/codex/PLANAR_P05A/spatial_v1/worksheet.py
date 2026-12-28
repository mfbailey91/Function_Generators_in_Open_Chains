"""Reconstruct the held spatial proposal from public Git objects. No run API."""

import argparse
import hashlib
import json
import math
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]
D = HERE.parent.relative_to(ROOT)
V6 = D / "timing_v6/verification"
OLD = Path("results/planar_paths/planar_2r_v1/p05_probe_spatial_fine_v1")
BASE = "4ff8fae28c539b5ba0a630d5be7b58974a899501"
RUN = "p05a_probe_spatial_v1"
WRITERS = ("generation", "independent_replay")
ROLES = (*WRITERS, "verify")
MIB = 2**20
N, E, H = 88_211, 636_592, 256
T = H * (H + 1) // 2
SETUP = ("cold_lattice", "direction_bounds", "exact_attachments", "sampled_travel_load")


def inputs():
    """Use the proposal baseline even when a later admission changes the registry."""
    pins = {}

    def blob(path):
        raw = subprocess.check_output(
            ["git", "cat-file", "blob", f"{BASE}:{path}"], cwd=ROOT
        )
        pins[str(path)] = hashlib.sha256(raw).hexdigest()
        return raw

    def read(path):
        return json.loads(blob(path))

    return pins, blob, read


def padded_requests(edges, horizon):
    # Count each padded proof request cold, including the short final tile.
    tail = edges % 64
    padded = 0
    for count, width in ((edges - tail, 64), (tail, tail)):
        if count:
            stride = 2048 // width
            padded += count * sum(
                min(horizon, stride * math.ceil(a / stride))
                for a in range(1, horizon + 1)
            )
    return padded


def work_limits():
    # Full graph for either domain, no assumed pruning or cache hits.
    padded = padded_requests(E, H)
    producer = (2 * E + min(N - 1, E)) * T
    verifier = 2 * padded + N
    relax = 2 * (E * T + N * H)
    return {
        "per_phase_work_template": {
            "max_attempts": 1,
            "producer": dict(
                edge_block_size=1024,
                cache_bytes=16 * MIB,
                solver_ceiling_bytes=768 * MIB,
                max_duration_cells=producer,
                max_relaxations=relax,
            ),
            "verifier": dict(
                block_cells=2048,
                cache_bytes=4 * MIB,
                max_working_bytes=768 * MIB,
                max_transition_cells=verifier,
                max_relaxations=relax,
            ),
            "max_attempt_cells": 12 * (producer + verifier),
            "max_total_cells": 12 * (producer + verifier),
            "max_attempt_relaxations": 24 * relax,
            "max_total_relaxations": 24 * relax,
        },
        "reader_proof_work_across_both_phases": {
            "max_transition_cells": 24 * verifier,
            "max_relaxations": 24 * relax,
        },
    }


def stages(events):
    return {e["phase"]: e for e in events if e["event"] == "stage_completed"}


def writer(events, worker, domain_edges, cold):
    # Only terminal events have a single cumulative producer CPU per key.
    # Proof setup is already inside proof CPU. Subtract it before scaling.
    stage = stages(events)
    static = math.fsum(stage[k]["elapsed_cpu_seconds"] for k in SETUP)
    e6 = stage["exact_attachments"]["directed_edges"]
    edge_ratio = E / e6
    proof = [p for p in events if p["event"] == "p05a_timing_proof"]
    stream = [p for p in events if p["event"] == "streaming_loss_phase"]
    keys = [
        (p["arm_id"], p["domain"], p["policy"])
        for p in stream
        if p["phase"] == "timing_pass_completed"
    ]
    terminals = {
        (p["arm_id"], p["domain"], p["policy"]): p["details"]["cpu_seconds"]
        for p in stream
        if p["phase"] == "timing_terminal"
    }
    ratios, proof_ratios = {}, {}
    for p in proof:
        domain = p["key"]["domain_id"]
        if p["passes_completed"] != 2 or p["reused"] or not p["complete"]:
            raise ValueError("v6 proof coverage changed")
        h6 = p["horizon"]
        count = p["prepared_move_edges"]
        ratios[domain] = domain_edges[domain] * T / (count * h6 * (h6 + 1) // 2)
        proof_ratios[domain] = padded_requests(
            domain_edges[domain], H
        ) / padded_requests(count, h6)
    if (
        len(proof) != 12
        or len(terminals) != 12
        or sorted(keys.count(k) for k in terminals) != [1] * 8 + [2] * 4
    ):
        raise ValueError("v6 producer or proof counts changed")
    terminal = math.fsum(terminals.values())
    proof_cpu = math.fsum(p["cpu_seconds"] for p in proof)
    proof_setup = math.fsum(p["setup_cpu_seconds"] for p in proof)
    residual = worker - static - terminal - proof_cpu
    measured = {
        "static_setup": static,
        "producer_terminals": terminal,
        "proof_including_setup": proof_cpu,
        "proof_setup_subset": proof_setup,
        "other_worker": residual,
    }
    terms = {
        "writer_fixed": cold + (residual + proof_setup) * edge_ratio,
        "producer": math.fsum(t * ratios[k[1]] for k, t in terminals.items()),
        "extra_passes": math.fsum(
            t * ratios[k[1]] for k, t in terminals.items() if keys.count(k) == 1
        ),
        "proof_setup": proof_setup * edge_ratio,
        "proof_dynamic": math.fsum(
            (p["cpu_seconds"] - p["setup_cpu_seconds"])
            * proof_ratios[p["key"]["domain_id"]]
            for p in proof
        ),
    }
    return measured, terms


def forecast(phases, handoff, journals, cold, edges):
    measured, model = {}, {}
    for role in WRITERS:
        measured[role], model[role] = writer(
            journals[role]["events"], phases[role]["worker_seconds"], edges, cold
        )
    reader_other = phases["verify"]["worker_seconds"] - sum(
        x["proof_including_setup"] for x in measured.values()
    )
    measured["verify"] = {"residual_after_two_proof_sets": reader_other}
    scenarios = []
    for extra, multiplier in [
        (False, 1),
        (True, 1),
        (True, 1.25),
        (True, 1.5),
        (True, 2),
    ]:
        workers = {}
        for role, x in model.items():
            workers[role] = x["writer_fixed"] + multiplier * (
                x["producer"] + extra * x["extra_passes"] + x["proof_dynamic"]
            )
        workers["verify"] = reader_other * E / 159456 + sum(
            x["proof_setup"] + multiplier * x["proof_dynamic"] for x in model.values()
        )
        # Transfer each phase's observed overhead and elapsed/worker ratios.
        totals = {
            kind: (
                sum(
                    workers[r] * phases[r][kind] / phases[r]["worker_seconds"]
                    for r in ROLES
                )
                + handoff[kind]
            )
            / 3600
            for kind in ("cpu_seconds", "wall_seconds")
        }
        scenarios.append(
            {
                "producer_passes": 24 if extra else 16,
                "dynamic_factor": multiplier,
                "worker_hours": {r: round(x / 3600, 4) for r, x in workers.items()},
                "aggregate_cpu_hours": round(totals["cpu_seconds"], 4),
                "elapsed_hours": round(totals["wall_seconds"], 4),
            }
        )
    return {
        "v6_worker_cpu_seconds": {
            r: {k: round(v, 6) for k, v in x.items()} for r, x in measured.items()
        },
        "scenarios": scenarios,
    }


def proposal():
    pins, blob, read = inputs()
    mission = read(D / "mission.json")
    plan = read(D / "resource_plan.json")
    config = read(Path("configs/planar_paths_p05a") / f"{RUN}.json")
    protocol = read(mission["protocol"]["path"])
    template = read(D / "bounded_attempt.json")
    prior = read(D / "admissions/p05a_probe_timing_v6_memory.json")
    old = read(OLD / "manifest.json")
    events = [json.loads(line) for line in blob(OLD / "resource.jsonl").splitlines()]
    stages129 = stages(events)
    graph = stages129["exact_attachments"]
    settlement = events[-1]
    if (
        old["status"] != "censored"
        or settlement["status"] != "censored"
        or old["files"]["resources"]["sha256"] != pins[str(OLD / "resource.jsonl")]
        or (graph["nodes"], graph["directed_edges"]) != (N, E)
    ):
        raise ValueError("Historical censor or dimensions differ")
    cold = math.fsum(stages129[k]["elapsed_cpu_seconds"] for k in SETUP)
    edges = {
        "full_paired": E,
        "historical_b": stages129["cold_lattice"]["b_directed_edges"]
        + graph["added_directed_edges"],
    }
    study = read(D / "qualification_04/verification/conditional_bounds.json")[RUN]
    if study["graph"]["source_sha256"] != pins[str(OLD / "manifest.json")]:
        raise ValueError("Historical dimensions lack the pinned manifest")

    blob(V6 / "SHA256SUMS")
    summary = read(V6 / "summary.json")
    offline = read(V6 / "offline-accounting.json")
    check = read(V6 / "terminal-cli-required-check.json")
    status = read(V6 / "terminal-status.json")
    phases = {p["role"]: p for p in status["phases"]}
    journals = {r: read(V6 / f"{r}-measurements.json") for r in WRITERS}
    if (
        check["state"] != "verified"
        or check["verified_unique_rows"] != 30
        or offline["required_offline_check_exit"]
        or set(phases) != set(ROLES)
        or len(set(check["scientific_digests"].values())) != 1
    ):
        raise ValueError("Verified v6 comparison required")
    handoff = {
        k: round(offline["aggregate_" + k] - status["total_" + k], 6)
        for k in ("cpu_seconds", "wall_seconds")
    }
    phase_costs = {
        r: {
            k: round(p[k], 6)
            for k in (
                "worker_seconds",
                "supervision_seconds",
                "cpu_seconds",
                "wall_seconds",
                "peak_tree_rss_bytes",
            )
        }
        for r, p in phases.items()
    }
    phase_costs["handoff_and_offline"] = handoff
    monitor = dict(
        status["sampling_policy"],
        memory_assurance="observed_only",
        observed_ceiling_bytes=4096 * MIB,
        observed_early_stop_bytes=3584 * MIB,
        reserve_bytes=512 * MIB,
    )
    phase = dict(
        worker_cpu_seconds=90000,
        supervisor_cpu_seconds=3000,
        termination_margin_seconds=600,
        aggregate_cpu_seconds=93600,
        wall_seconds=115200,
    )
    limits = dict(
        retained_bytes=128 * MIB, temporary_bytes=128 * MIB, combined_bytes=256 * MIB
    )
    phase_cpu = phase["aggregate_cpu_seconds"]
    phase_wall = phase["wall_seconds"]
    peak = max(study["stage_bytes"].values())
    existing = plan["process_tree_rss_max_bytes"]
    if (
        config["settings"] != [129, 32, H]
        or config["status"] != "proposed"
        or config["limits"] is not None
        or mission["run_admissions"][RUN]["status"] != "reserved"
        or config["protocol_sha256"] != pins[mission["protocol"]["path"]]
    ):
        raise ValueError("Unexpected spatial reservation")
    run = {k: config[k] for k in template["run"]}
    timing = protocol["timing"]
    return {
        "schema_version": "planar.paths.p05a.spatial_budget_draft.v1",
        "decision": "held_pending_owner_budget_and_spatial_qualification",
        "authorized_cpu_seconds": 0,
        "launch_authorized": False,
        "verified_spatial_rows": 0,
        "baseline": BASE,
        "branch": mission["branch"],
        "run": run,
        "destination": f"results/planar_paths/{run['study_id']}/{RUN}",
        "input_sha256_at_baseline": pins,
        "required_before_activation": dict(
            owner_approval=None,
            spatial_resource_mode=None,
            source_revision=None,
            graph_sha256=None,
            historical_b_directed_edges=None,
            workload_sha256=None,
            execution_sha256=None,
            memory_preflight=None,
            qualification_receipts=None,
            admission_revision=None,
        ),
        "other_run_ids_must_stay_reserved": [
            k
            for k, val in mission["run_admissions"].items()
            if val["status"] == "reserved" and k != RUN
        ],
        "proposed_clock": dict(
            status="proposed",
            run_id=RUN,
            protocol_sha256=config["protocol_sha256"],
            ticks_ladder=timing["candidate_clock_ticks"],
            selected_ticks=H,
            reference_ticks=timing["reference_ticks"],
            straight_joint_speed=timing["fixed_feed"],
            deadline_factor=timing["duration_factor"],
            physical_deadline_seconds=check["timed_rows"][0]["duration"],
        ),
        "expected_graph_counts": dict(nodes=N, directed_edges=E),
        "nominal_model_sha256": template["nominal_model_sha256"],
        "arms": sorted({row["arm_id"] for row in summary["arm_domain_rows"]}),
        "domains": sorted({row["domain"] for row in summary["arm_domain_rows"]}),
        "primary_objectives": ["travel", "load", "loss"],
        "timed_objectives": ["timed_loss", "timed_loss_no_wait"],
        "expected_shards": template["expected_shards"],
        "required_credit": template["credit"],
        "target_host": prior["deployment"]["processor"],
        "target_packages": dict(
            prior["deployment"]["packages"], python="3.11.15", threadpoolctl="3.6.0"
        ),
        "proposed_lifecycle": {
            "generation_invocations": 1,
            "replay_invocations": 1,
            "sealed_readbacks": 1,
            "required_offline_checks": 1,
            "numerical_retries": 0,
            "max_cpu_seconds": 288000,
            "max_wall_seconds": 360000,
            "max_total_seconds_including_handoffs": 360000,
            "phase_budgets": {r: phase for r in ROLES},
            "phase_wall_termination_reserve_seconds": 12,
            "handoff_cpu_seconds": 7200,
            "handoff_wall_seconds": 14400,
            "progress_target_seconds": 60,
            **monitor,
        },
        "proposed_allowance": dict(
            generation_cpu_seconds=phase_cpu,
            replay_cpu_seconds=phase_cpu,
            retry_cpu_seconds=0,
            workers=1,
            numeric_threads=1,
            retained_bytes=limits["retained_bytes"],
            peak_combined_bytes=limits["combined_bytes"],
            peak_rss_bytes=monitor["observed_ceiling_bytes"],
        ),
        "proposed_storage": dict(limits, parent_retained_bytes=4 * MIB),
        "proposed_recovery_limits": dict(
            limits,
            max_attempts=2,
            cpu_microseconds=2 * phase_cpu * 1_000_000,
            rss_bytes=monitor["observed_early_stop_bytes"],
        ),
        "proposed_sealed_verification": dict(
            max_attempts=1, cpu_seconds=phase_cpu, wall_seconds=phase_wall
        ),
        "proposed_transport": template["transport"],
        **work_limits(),
        "measurement_basis": {
            "v6_source_revision": summary["source_revision"],
            "v6_admission_revision": summary["admission_revision"],
            "v6_phase_seconds_and_bytes": phase_costs,
            "v6_aggregate_cpu_seconds": offline["aggregate_cpu_seconds"],
            "v6_aggregate_elapsed_seconds": round(offline["aggregate_wall_seconds"], 6),
            "v6_sampled_peak_bytes": summary["peak_sampled_tree_rss_bytes"],
            "v6_writer_high_water_sum_bytes": max(
                j["rss_bytes"] for j in journals.values()
            ),
            "censored_129_32_64": {
                "status": settlement["status"],
                "reason": settlement["reason"],
                "cpu_seconds_to_settlement": round(settlement["total_cpu_seconds"], 6),
                "wall_seconds": round(settlement["elapsed_wall_seconds"], 6),
                "aggregate_rss_upper_bound_bytes": settlement[
                    "aggregate_rss_upper_bound_bytes"
                ],
                "completed_setup_cpu_seconds": round(cold, 6),
                "loss_cpu_lower_bound_seconds": round(
                    events[-2]["completion_cpu_lower_bound"], 6
                ),
            },
            "domain_edges_for_scenarios_only": edges,
            "conditional_component_bytes": {
                k: v for k, v in study["stage_bytes"].items() if k != "retry"
            },
            "current_tree_limit_bytes": existing,
            "current_preflight_room_bytes": study["preflight_ceiling_bytes"] - peak,
            "sample_plus_component_delta_bytes": summary["peak_sampled_tree_rss_bytes"]
            + peak
            - max(prior["known_component_bytes_by_stage"].values()),
            **forecast(phases, handoff, journals, cold, edges),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", action="store_true", help="emit the draft on stdout")
    args = parser.parse_args()
    content = json.dumps(proposal(), indent=2, allow_nan=False) + "\n"
    if args.print:
        print(content, end="")
    elif (HERE / "admission.draft.json").read_bytes() != content.encode():
        raise SystemExit("Spatial draft differs from the worksheet")
    else:
        print("Spatial proposal reproduced. No launch authority.")
