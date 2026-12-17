"""P05 review custody, exact planned denominators and bounded readout."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.planar_study_package import (
    read_object,
    require,
    verify_study_package,
)
from inequality_mechanisms.audits.v4_4_artifact import read_json_text
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.planar_paths.load_study import (
    LOAD_RUN_ID,
    load_shards,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    LOSS_RUN_ID,
    loss_shards,
)
from inequality_mechanisms.experiments.planar_paths.protocol import (
    PlanarProtocol,
    load_planar_protocol,
)
from inequality_mechanisms.experiments.planar_paths.static_study import (
    PACKET,
    json_bytes,
)
from inequality_mechanisms.experiments.planar_paths.study_run import (
    JOURNAL,
    Emit,
    run_admitted_study,
)
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    AttemptKey,
    RefinementSetting,
    evaluate_refinement,
    frozen_input_digests,
    summarize_pairs,
)
from inequality_mechanisms.experiments.planar_paths.calibration_resources import (
    qualify_resources,
)
from inequality_mechanisms.experiments.planar_paths.probe_study import (
    PROBE_SHARDS,
    PROBES,
    probe_config,
)
from inequality_mechanisms.experiments.planar_paths.review_view import review_html

REVIEW_RUN_ID = "p05_review_v1"
REVIEW_FILES = {
    "status": "status.json",
    "paired": "paired_smoke.json",
    "refinement": "refinement_inventory.json",
    "index": "index.html",
}


def _paired_smoke(
    protocol: PlanarProtocol,
    p03: Path,
    p04: Path,
) -> tuple[dict[str, Any], dict[tuple[str, str, str], dict[str, Any]]]:
    setup = protocol.config["numerics"]["smoke_resolution"]
    setting = RefinementSetting(setup["grid_n"], setup["edge_samples"])
    bound = frozen_input_digests(protocol, scope="smoke", include_timed=False)
    attempts = []
    blocks = {}
    for key, rel in loss_shards(protocol).items():
        if not key.endswith("/results"):
            continue
        values = read_object(p04 / rel)
        static = read_object(p03 / load_shards(protocol)[key])
        case, bank, task = values["case_id"], values["bank_id"], values["task_id"]
        blocks[case, bank, task] = values
        for route in static["rows"]:
            if not route["primary"]:
                continue
            for objective in ("travel", "load"):
                k = AttemptKey(
                    case,
                    bank,
                    task,
                    route["evaluating_arm"],
                    route["domain"],
                    objective,
                )
                metric = route["sampled"][objective]
                status = metric["status"]
                success = status == "success"
                value = (
                    metric["travel"] if objective == "travel" else metric["capacity"]
                )
                capacity_status = (
                    metric["capacity_status"] if objective == "load" else None
                )
                attempts.append(
                    Attempt(
                        k,
                        setting,
                        bound[k],
                        status,
                        success
                        if success or status in {"unreachable", "infeasible"}
                        else None,
                        value if success else None,
                        reason=capacity_status if value is None else None,
                        endpoint_limited=route["endpoints"][
                            "sampled_force_route_ties_endpoint_floor"
                        ]
                        if success and objective == "load"
                        else None,
                        value_kind="ideal_unbounded"
                        if capacity_status == "unbounded_ideal_direction"
                        else None,
                    )
                )
        for row in values["rows"]:
            if row["scenario"] != "nominal":
                continue
            k = AttemptKey(case, bank, task, row["arm_id"], row["domain"], "loss")
            status = row["status"]
            incumbent = status == "unresolved_optimum" and row["loss_route"] is not None
            feasible = status == "success" or incumbent
            attempts.append(
                Attempt(
                    k,
                    setting,
                    bound[k],
                    "certified_incumbent" if incumbent else status,
                    feasible if feasible or status == "infeasible" else None,
                    row["loss_route"]["loss"] if status == "success" else None,
                    reason=status if incumbent else None,
                )
            )
    return summarize_pairs(
        attempts, bound, setting, protocol.config, scope="smoke"
    ), blocks


def _select_traces(
    paired: Mapping[str, Any],
    blocks: Mapping[tuple[str, str, str], dict[str, Any]],
) -> list[dict[str, Any]]:
    examples = []
    for bank, selected in paired["examples_by_bank"].items():
        for rule, item in selected.items():
            if item is None:
                examples.append({"bank": bank, "rule": rule, "status": "absent"})
                continue
            block = blocks[item["case_id"], bank, item["task_id"]]
            traces = []
            for row in block["rows"]:
                if row["scenario"] != "nominal" or row["domain"] != "full_paired":
                    continue
                model = row["normalized_model"]
                series = []
                for sample in row.get("torque_speed", {}).get("samples", []):
                    motor, rate = sample["motor_effort"], sample["shaft_velocity"]
                    effort = [
                        m - b * u
                        for m, b, u in zip(motor, model["drag"], rate, strict=True)
                    ]
                    force = model["force_magnitude"]
                    unit_peak = (
                        max(
                            abs(value / limit) / force
                            for value, limit in zip(
                                effort, model["effort_limits"], strict=True
                            )
                        )
                        if force > 0
                        else None
                    )
                    series.append(
                        {
                            **{key: sample[key] for key in ("t", "u", "q", "x")},
                            "load_capacity": (
                                1 / unit_peak
                                if unit_peak is not None and unit_peak > DIRECTION_EPS
                                else None
                            ),
                            "motor_effort_peak": max(map(abs, motor)),
                            "tip_speed": sample["tip_speed"],
                            "rate_box_speed": sample["available_task_direction_speed"],
                            "loss_power": sum(
                                a * m * m + b * u * u
                                for a, m, b, u in zip(
                                    model["winding"],
                                    motor,
                                    model["drag"],
                                    rate,
                                    strict=True,
                                )
                            ),
                        }
                    )
                traces.append(
                    {
                        "arm": row["arm_id"],
                        "status": (
                            "certified incumbent · optimum unresolved"
                            if row["status"] == "unresolved_optimum"
                            and row["loss_route"] is not None
                            else row["status"]
                        ),
                        "samples": series,
                        "loss": row["loss_route"]["loss"]
                        if row["loss_route"] is not None
                        else None,
                    }
                )
            examples.append({"bank": bank, "rule": rule, **item, "traces": traces})
    return examples


def _pinned_readback(repo: Path, path: Path, digest: str) -> dict[str, Any]:
    base = repo / PACKET / "verification"
    require(
        path.is_relative_to(base)
        and path.resolve() == path
        and path.is_file()
        and sha256_file(path) == digest,
        "P05 pinned readback receipt changed",
    )
    return read_object(path)


def _require_stage_readback(
    repo: Path,
    config: Mapping[str, Any],
    progress: Mapping[str, Any],
    stage: str,
    custody: Mapping[str, Any],
) -> None:
    record = progress["stages"][stage]
    path = repo / PACKET / record["verification"]
    digest = config["completed_stage_receipts"][stage]["verification"]
    proof = _pinned_readback(repo, path, digest)
    require(
        custody["package_status"] == "completed"
        and proof["status"] == "pass"
        and custody["manifest_sha256"]
        == proof["manifest_sha256"]
        == record["manifest_sha256"]
        and custody["source_revision"]
        == proof["source_revision"]
        == record["source_revision"],
        f"P05 {stage} independent readback describes a different package or state",
    )


def _probe_phase_journal(root: Path) -> list[dict[str, Any]]:
    events = {
        "stage_started",
        "stage_completed",
        "stage_interrupted",
        "loss_coefficients_prepared",
        "censored",
        "worker_interrupted",
        "worker_error",
    }
    recorded = []
    # The package auditor already authenticated the exact journal bytes.
    with (root / JOURNAL).open(encoding="utf-8") as log:
        for line in log:
            row = read_json_text(line)
            if row["event"] in events:
                recorded.append(row)
    return recorded


def _require_witness_measurements(
    witness: Mapping[str, Any],
    journal: Iterable[Mapping[str, Any]],
    settlement: Mapping[str, Any],
) -> None:
    recorded = [
        {
            key: value
            for key, value in event.items()
            if key not in {"event", "stage_id", "worker_cpu_seconds"}
        }
        for event in journal
        if event["event"] == "stage_completed" and "phase" in event
    ]
    require(
        recorded == witness["phase_measurements"]
        and bool(recorded)
        and all(
            math.isfinite(item["elapsed_cpu_seconds"])
            and item["elapsed_cpu_seconds"] >= 0
            and math.isfinite(item["elapsed_wall_seconds"])
            and item["elapsed_wall_seconds"] >= 0
            for item in recorded
        )
        and math.fsum(item["elapsed_cpu_seconds"] for item in recorded)
        <= settlement["worker_cpu_seconds"],
        "P05 witness timing differs from its authenticated journal",
    )


def review_outputs(
    repo: Path, protocol: PlanarProtocol, config: Mapping[str, Any]
) -> dict[str, bytes]:
    repo = repo.resolve(strict=True)
    progress = read_object(repo / PACKET / "progress.json")
    p03, _, p03_receipt = verify_study_package(repo, LOAD_RUN_ID, load_shards(protocol))
    p04, _, p04_receipt = verify_study_package(repo, LOSS_RUN_ID, loss_shards(protocol))
    _require_stage_readback(repo, config, progress, "P03", p03_receipt)
    _require_stage_readback(repo, config, progress, "P04", p04_receipt)
    p04_summary = read_object(p04 / "summary.json")
    require(set(config["probe_readbacks"]) == set(PROBES), "P05 probe roster differs")
    probes = []
    matrix = protocol.config["matrix"]
    arm_domains = len(matrix["arm_ids"]) * len(matrix["domain_ids"])
    expected_route_rows = arm_domains * len(matrix["policy_ids"])
    expected_timed_rows = arm_domains * 2
    for run_id in PROBES:
        root, package, custody = verify_study_package(repo, run_id, PROBE_SHARDS)
        pointer = config["probe_readbacks"][run_id]
        readback = _pinned_readback(repo, repo / pointer["path"], pointer["sha256"])
        completed = package["status"] == "completed"
        expected_verified = (
            expected_route_rows + expected_timed_rows if completed else 0
        )
        require(
            readback["manifest_sha256"] == custody["manifest_sha256"]
            and readback["source_revision"] == custody["source_revision"]
            and readback["package_status"] == custody["package_status"]
            and readback["status"] == ("pass" if completed else package["status"])
            and readback["verified_probe_rows"] == expected_verified,
            "P05 probe receipt names a different package, state or row count",
        )
        witness = read_object(root / "witness.json") if completed else None
        phases = _probe_phase_journal(root)
        if witness is not None:
            probe = probe_config(repo, run_id)
            grid, edge, ticks = PROBES[run_id]
            require(
                witness["scope"] == "physical_qualification_probe"
                and witness["status"] == "completed"
                and all(
                    witness[key] == probe[key]
                    for key in ("case_id", "bank_id", "task_id")
                )
                and witness["resolution"]
                == {
                    "grid_n": grid,
                    "edge_n_samples": edge,
                    "timed_ticks": ticks,
                }
                and len(witness["route_results"]) == expected_route_rows
                and len(witness["timed_results"]) == expected_timed_rows,
                "P05 authenticated witness differs from its frozen scope",
            )
            _require_witness_measurements(witness, phases, package["settlement"])
        probes.append(
            {
                "id": run_id,
                "manifest_sha256": custody["manifest_sha256"],
                "status": package["status"],
                "settlement": package["settlement"],
                "readback": readback,
                "witness": witness,
                "expected_rows": expected_route_rows + expected_timed_rows,
                "phase_journal": phases,
                "observed_execution": read_object(root / "launch.json")["execution"],
            }
        )
    inputs = frozen_input_digests(protocol)
    # Qualification probes use their own run IDs. They provide evidence about
    # expensive components without filling any slot in the complete matrix.
    numerical = evaluate_refinement((), inputs, protocol.config)
    calibration = qualify_resources(
        protocol.config,
        scope="calibration",
        contract_sha256=protocol.digest,
    )
    deterministic = qualify_resources(
        protocol.config,
        scope="deterministic",
        contract_sha256=protocol.digest,
        calibration_report=numerical,
    )
    paired, blocks = _paired_smoke(protocol, p03, p04)
    examples = _select_traces(paired, blocks)
    status = {
        "schema_version": "planar.paths.p05.bounded_review.v1",
        "scientific_status": "incomplete_execution",
        "owner_review": "pending",
        "p03_manifest_sha256": p03_receipt["manifest_sha256"],
        "p04_manifest_sha256": p04_receipt["manifest_sha256"],
        "p04_summary": p04_summary,
        "observed_p04_execution": read_object(p04 / "launch.json")["execution"],
        "probes": probes,
        "calibration": calibration,
        "deterministic": deterministic,
        "numerical_acceptance": numerical["status"],
        "campaign_attempts_in_packet": {
            "calibration": numerical["inventory"]["valid_unique_attempts"],
            "deterministic": 0,
        },
    }
    return {
        "status": json_bytes(status),
        "paired": json_bytes(paired),
        "refinement": json_bytes(numerical),
        "index": review_html(status, examples, paired["pairs"]).encode(),
    }


def run_review(repo: Path) -> Path:
    protocol = load_planar_protocol(repo)
    config = read_object(repo / f"configs/planar_paths/{REVIEW_RUN_ID}.json")

    def validate(admitted: Mapping[str, Any]) -> None:
        require(admitted == config, "P05 review admission changed")
        progress = read_object(repo / PACKET / "progress.json")
        require(
            progress["current_stage"] == "P05"
            and all(
                progress["stages"][f"P0{i}"]["state"] == "internally_complete"
                for i in range(5)
            ),
            "P05 review requires verified P00-P04",
        )
        for stage, pointers in config["completed_stage_receipts"].items():
            for label, digest in pointers.items():
                path = repo / PACKET / progress["stages"][stage][label]
                require(
                    sha256_file(path) == digest, "P05 prerequisite verification changed"
                )

    # Git and file custody checks run in the supervisor before a root is created.
    data: dict[str, bytes] = {}

    def prepare(admitted: Mapping[str, Any]) -> None:
        validate(admitted)
        data.update(review_outputs(repo, protocol, config))

    def generate(_emit: Emit) -> Iterable[tuple[str, bytes]]:
        yield from data.items()

    return run_admitted_study(
        repo,
        REVIEW_RUN_ID,
        expected=REVIEW_FILES,
        validate=prepare,
        produce=generate,
    )
