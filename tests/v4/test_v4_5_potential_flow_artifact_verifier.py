"""Independent replay and adversarial controls for V4.5 flow evidence."""

from __future__ import annotations

import copy
import gzip
import hashlib
import json
import tracemalloc
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from tests.flows._fixtures import (
    IDENTITY_PLANT,
    LinearFlowPlant,
    linear_snapshot,
    make_spec,
)

from inequality_mechanisms.analysis.v4.potential_flow import (
    assess_stored_flow_refinement_summaries,
    classify_retained_success_stopping_events,
)
from inequality_mechanisms.audits import v4_5_potential_flow_artifact as audit
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.potential_flow import (
    PotentialFlowFieldResult,
    PotentialFlowFieldSpec,
)
from inequality_mechanisms.experiments.v4.potential_flow_artifact import (
    _paired_readout_records as write_paired_readout_records,
)
from inequality_mechanisms.experiments.v4.potential_flow_artifact import (
    _readme_text,
    trajectory_records,
)
from inequality_mechanisms.experiments.v4.potential_flow_contract import (
    load_potential_flow_contract,
    load_potential_flow_experiment,
)
from inequality_mechanisms.flows import run_potential_flow
from inequality_mechanisms.flows.policies import evaluate_flow_policy
from inequality_mechanisms.flows.potentials import evaluate_potential
from inequality_mechanisms.transmission_geometry import KinematicGeometrySnapshot
from inequality_mechanisms.visualization.v4.potential_flow import (
    build_case_view_payload,
    build_potential_flow_view_shards,
)


def _field_snapshot() -> KinematicGeometrySnapshot:
    return linear_snapshot(
        (0.4, -0.2),
        ((1.2, 0.1), (0.0, 0.8)),
        ((1.0, 0.2), (-0.1, 1.1)),
    )


def _field_record(
    mechanism_id: str = "fourbar",
    policy_id: str = "q_euclidean",
) -> dict[str, Any]:
    snapshot = _field_snapshot()
    q_goal = (0.0, 0.0)
    x_goal = (0.0, 0.0)
    potential = evaluate_potential(
        snapshot,
        "phi_q",
        q_goal,
        x_goal,
        2.0,
        success_tolerance=1e-6,
    )
    policy = evaluate_flow_policy(
        snapshot,
        potential,
        policy_id,
        gain=1.0,
        actuator_weight=((1.0, 0.0), (0.0, 1.0)),
        rate_limits=(1.0, 1.0),
    )
    field_id = f"field-{mechanism_id}-{policy_id}"
    spec = PotentialFlowFieldSpec(
        field_id=field_id,
        case_id="synthetic_case",
        mechanism_id=mechanism_id,
        arm_id=mechanism_id,
        sample_id="sample-8-24",
        goal_id="sample-16-24",
        grid_index=(8, 24),
        target_grid_index=(16, 24),
        potential_id="phi_q",
        policy_id=policy_id,
        u=snapshot.u,
        q=snapshot.q,
        x=snapshot.x,
        q_goal=q_goal,
        x_goal=x_goal,
        length_scale=2.0,
        gain=1.0,
        actuator_weight=((1.0, 0.0), (0.0, 1.0)),
        rate_limits=(1.0, 1.0),
        success_tolerance=1e-6,
        config_digest="d" * 64,
        source_identity={
            "sample_grid_index": [8, 24],
            "target_grid_index": [16, 24],
        },
    )
    return PotentialFlowFieldResult(
        spec=spec,
        status=policy.status,
        potential=potential,
        policy=policy,
        snapshot=snapshot,
    ).to_dict()


def _result_records(
    *,
    mechanism_id: str = "fourbar",
    policy_id: str = "q_euclidean",
    plant: LinearFlowPlant = IDENTITY_PLANT,
) -> tuple[Any, list[dict[str, Any]]]:
    base = make_spec(
        plant,
        policy_id=policy_id,
        start_u=(0.5, -0.25),
        q_goal=(0.0, 0.0),
        dt=0.1,
        horizon=0.2,
        success_tolerance=1e-30,
        run_id=f"run-{mechanism_id}-{policy_id}",
    )
    spec = replace(
        base,
        mechanism_id=mechanism_id,
        arm_id=mechanism_id,
        case_id="synthetic_case",
        source_identity={
            "sample_grid_index": [8, 24],
            "target_grid_index": [16, 24],
            "run_kind": "primary",
        },
    )
    result = run_potential_flow(plant, spec)
    return spec, list(trajectory_records(result))


class _ResidualQPlant:
    """Unique Q inverse with a small, explicitly retained realization residual."""

    def __init__(self, residual: float) -> None:
        self.residual = residual

    def snapshot_at_u(self, u: Any) -> KinematicGeometrySnapshot:
        return linear_snapshot(
            u,
            ((1.0, 0.0), (0.0, 1.0)),
            ((1.0, 0.0), (0.0, 1.0)),
        )

    def snapshot_at_q(self, q: Any) -> KinematicGeometrySnapshot:
        realized = np.asarray(q, dtype=np.float64) + np.asarray(
            (self.residual, 0.0), dtype=np.float64
        )
        return linear_snapshot(
            realized,
            ((1.0, 0.0), (0.0, 1.0)),
            ((1.0, 0.0), (0.0, 1.0)),
        )


def _inverse_residual_records() -> tuple[Any, list[dict[str, Any]]]:
    base = make_spec(
        IDENTITY_PLANT,
        policy_id="q_euclidean",
        start_u=(0.5, -0.25),
        q_goal=(0.0, 0.0),
        dt=0.1,
        horizon=0.2,
        success_tolerance=1e-30,
        run_id="q-inverse-residual",
    )
    spec = replace(
        base,
        state_match_tolerance=1e-9,
        source_identity={"run_kind": "primary"},
    )
    result = run_potential_flow(_ResidualQPlant(5e-10), spec)
    return spec, list(trajectory_records(result))


@pytest.fixture(scope="module")
def canonical_matrix() -> tuple[
    list[dict[str, Any]],
    dict[str, list[dict[str, Any]]],
    list[dict[str, Any]],
]:
    fields: list[dict[str, Any]] = []
    runs: dict[str, list[dict[str, Any]]] = {}
    summaries: list[dict[str, Any]] = []
    for policy_id in (
        "q_euclidean",
        "u_euclidean",
        "u_covariant_q_control",
    ):
        for mechanism_id in FROZEN_MECHANISM_IDS:
            fields.append(_field_record(mechanism_id, policy_id))
            spec, records = _result_records(
                mechanism_id=mechanism_id,
                policy_id=policy_id,
            )
            summary = audit.verify_potential_flow_trajectory_records(
                records,
                expected_spec=spec,
            )
            runs[str(summary["run_id"])] = records
            summaries.append(summary)
    return fields, runs, summaries


def test_field_replay_rejects_target_gradient_and_swapped_grid_ids() -> None:
    record = _field_record()
    expected_spec = copy.deepcopy(record["spec"])
    assert (
        audit.verify_potential_flow_field_record(record, expected_spec=expected_spec)[
            "status"
        ]
        == "available"
    )

    changed_target = copy.deepcopy(record)
    changed_target["spec"]["q_goal"][0] += 0.2
    with pytest.raises(audit.V4_5PotentialFlowArtifactError):
        audit.verify_potential_flow_field_record(
            changed_target, expected_spec=expected_spec
        )

    changed_gradient = copy.deepcopy(record)
    changed_gradient["potential"]["gradient_q"] = [
        -value for value in changed_gradient["potential"]["gradient_q"]
    ]
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="gradient"):
        audit.verify_potential_flow_field_record(changed_gradient)

    swapped_grid = copy.deepcopy(record)
    swapped_grid["spec"]["grid_index"] = [24, 8]
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="identity"):
        audit.verify_potential_flow_field_record(
            swapped_grid, expected_spec=expected_spec
        )

    changed_rank = copy.deepcopy(record)
    changed_rank["geometry"]["rank_reports"]["u_to_q"]["rank"] = 1
    changed_rank["geometry"]["rank_reports"]["u_to_q"]["full_rank"] = False
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="rank"):
        audit.verify_potential_flow_field_record(changed_rank)

    changed_tolerance = copy.deepcopy(record)
    changed_tolerance["geometry"]["rank_reports"]["u_to_q"]["tolerance"] *= 2.0
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="tolerance"):
        audit.verify_potential_flow_field_record(
            changed_tolerance,
            expected_snapshot=_field_snapshot(),
        )


def test_near_singular_field_condition_is_bound_to_retained_singulars() -> None:
    # This Q-to-X matrix and report occur in the first registered smoke case.
    matrix = np.array(
        [
            [1.4498121584365076, 0.7249060792166635],
            [1.3776954326881086, 0.6888477163457278],
        ]
    )
    retained = {
        "shape": [2, 2],
        "rank": 2,
        "required_full_rank": 2,
        "full_rank": True,
        "tolerance": 9.930136612989092e-16,
        "singular_values": [2.23606797749979, 2.065059322098435e-12],
        "condition_number": 1082810529252.7782,
    }
    assert audit._rank_report(retained, matrix, "Q-to-X rank") == retained
    altered = {**retained, "condition_number": 1082816527032.4183}
    with pytest.raises(
        audit.V4_5PotentialFlowArtifactError, match="condition mismatch"
    ):
        audit._rank_report(altered, matrix, "Q-to-X rank")
    reduced = {**retained, "singular_values": [2.23606797749979, 0.0]}
    with pytest.raises(
        audit.V4_5PotentialFlowArtifactError, match="singular values mismatch"
    ):
        audit._rank_report(reduced, matrix, "Q-to-X rank")


def test_trajectory_replay_rejects_edited_target_and_endpoint() -> None:
    spec, records = _result_records()
    verified = audit.verify_potential_flow_trajectory_records(
        records,
        expected_spec=spec,
    )
    assert verified["terminal_code"] == "timeout"

    changed_target = copy.deepcopy(records)
    changed_target[0]["payload"]["spec"]["q_goal"][0] += 0.1
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="identity"):
        audit.verify_potential_flow_trajectory_records(
            changed_target,
            expected_spec=spec,
        )

    changed_endpoint = copy.deepcopy(records)
    states = [row for row in changed_endpoint if row["record_kind"] == "state"]
    states[-1]["payload"]["q"][0] += 0.1
    changed_endpoint[0]["payload"]["final_q"][0] += 0.1
    with pytest.raises(audit.V4_5PotentialFlowArtifactError):
        audit.verify_potential_flow_trajectory_records(changed_endpoint)


def test_q_inverse_realization_uses_only_the_declared_state_tolerance() -> None:
    spec, records = _inverse_residual_records()
    states = [row for row in records if row["record_kind"] == "state"]
    assert 0.0 < states[1]["payload"]["coordinate_realization_residual"] < 1e-9
    audit.verify_potential_flow_trajectory_records(records, expected_spec=spec)

    inaccurate_residual = copy.deepcopy(records)
    changed_states = [
        row for row in inaccurate_residual if row["record_kind"] == "state"
    ]
    changed_states[1]["payload"]["coordinate_realization_residual"] += 1e-10
    with pytest.raises(
        audit.V4_5PotentialFlowArtifactError, match="realization residual"
    ):
        audit.verify_potential_flow_trajectory_records(inaccurate_residual)

    above_tolerance = copy.deepcopy(records)
    changed_states = [row for row in above_tolerance if row["record_kind"] == "state"]
    changed_states[1]["payload"]["q"][0] += 2e-9
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="Euler transition"):
        audit.verify_potential_flow_trajectory_records(above_tolerance)

    _u_spec, strict_u = _result_records(policy_id="u_euclidean")
    u_states = [row for row in strict_u if row["record_kind"] == "state"]
    u_states[1]["payload"]["u"][0] += 5e-10
    u_states[1]["payload"]["coordinate_realization_residual"] = 5e-10
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="Euler transition"):
        audit.verify_potential_flow_trajectory_records(strict_u)


def test_fake_covariant_success_at_rank_loss_is_rejected() -> None:
    rank_loss = LinearFlowPlant(
        a=((1.0, 0.0), (0.0, 0.0)),
        c=((1.0, 0.0), (0.0, 1.0)),
    )
    spec, records = _result_records(
        mechanism_id="fourbar",
        policy_id="u_covariant_q_control",
        plant=rank_loss,
    )
    authentic = audit.verify_potential_flow_trajectory_records(
        records,
        expected_spec=spec,
    )
    assert authentic["terminal_code"] == "inverse_unavailable"
    forged = copy.deepcopy(records)
    forged[0]["payload"]["terminal_code"] = "success"
    forged[-1]["payload"]["code"] = "success"
    with pytest.raises(audit.V4_5PotentialFlowArtifactError):
        audit.verify_potential_flow_trajectory_records(forged)


def test_missing_failed_row_is_not_accepted_as_a_smaller_denominator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(audit, "expected_field_rows", lambda *_args: 0)
    monkeypatch.setattr(audit, "expected_primary_trajectory_attempts", lambda *_args: 2)
    monkeypatch.setattr(
        audit, "expected_retained_refinement_attempts", lambda *_args: 0
    )
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="denominator"):
        audit._verify_matrix_counts(
            config={},
            scope="smoke",
            field_rows=[],
            summaries=[{"run_kind": "primary", "terminal_code": "success"}],
        )


def test_paired_readout_and_aggregate_reject_fabrication(
    canonical_matrix: tuple[
        list[dict[str, Any]],
        dict[str, list[dict[str, Any]]],
        list[dict[str, Any]],
    ],
) -> None:
    fields, _runs, summaries = canonical_matrix
    paired = audit._paired_readout_records(summaries)
    assert len([row for row in paired if row["record_kind"] == "mechanism_pair"]) == 3
    forged_pair = copy.deepcopy(paired)
    forged_pair[0]["pair_status"] = "common_success"
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="paired"):
        audit.verify_potential_flow_paired_readout(
            forged_pair,
            summaries=summaries,
        )

    field_summaries = [
        {
            "field_id": row["field_id"],
            "case_id": row["case_id"],
            "status": row["status"],
        }
        for row in fields
    ]
    aggregate = audit._aggregate(
        scope="smoke",
        field_rows=field_summaries,
        summaries=summaries,
    )
    aggregate["n_non_success_terminal_outcomes"] += 1
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="aggregate"):
        audit.verify_potential_flow_aggregate(
            aggregate,
            scope="smoke",
            field_rows=field_summaries,
            summaries=summaries,
        )


def test_paired_readout_replays_retained_endpoint_arithmetic(
    canonical_matrix: tuple[
        list[dict[str, Any]],
        dict[str, list[dict[str, Any]]],
        list[dict[str, Any]],
    ],
) -> None:
    _fields, _runs, original_summaries = canonical_matrix
    summaries = copy.deepcopy(original_summaries)
    # Fourbar phi_x endpoints from the smoke start span_j1_095_j2_175__q_0024_0008.
    endpoints = {
        "q_euclidean": (
            [0.7025127537255726, -0.6594880672121299],
            [1.7622955949588706, 0.6891489252383417],
        ),
        "u_covariant_q_control": (
            [0.7024930163448468, -0.6594493735524731],
            [1.7623075323564135, 0.6891527998574553],
        ),
    }
    for summary in summaries:
        policy = summary["policy_id"]
        if summary["mechanism_id"] == "fourbar" and policy in endpoints:
            summary["final_q"], summary["final_x"] = endpoints[policy]
    stored = write_paired_readout_records(summaries)
    assert audit.verify_potential_flow_paired_readout(stored, summaries=summaries)
    pair = next(
        row
        for row in stored
        if row["record_kind"] == "coordinate_control_pair"
        and row["mechanism_id"] == "fourbar"
    )
    distance = pair["endpoint_q_discrepancy"]
    assert distance == 4.343689095172677e-05
    pair["endpoint_q_discrepancy"] = float(np.nextafter(distance, np.inf))
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="paired"):
        audit.verify_potential_flow_paired_readout(stored, summaries=summaries)


@pytest.mark.parametrize("scope,adaptive_attempts", [("smoke", 0), ("study", 2)])
def test_readme_replays_exact_retained_labels(
    scope: str, adaptive_attempts: int
) -> None:
    aggregate = {
        "n_field_rows": 1,
        "n_primary_trajectory_attempts": 2,
        "n_retained_refinement_attempts": 0,
        "n_adaptive_refinement_attempts": adaptive_attempts,
    }
    identity = ProductionIdentity("e" * 40, "a" * 64, "b" * 64, "c" * 64, "test")
    rebuilt = audit._expected_readme(
        scope=scope, aggregate=aggregate, revision=identity.source_revision
    )
    assert rebuilt == _readme_text(scope=scope, aggregate=aggregate, identity=identity)


def test_success_event_requires_agreement_on_common_preterminal_grid() -> None:
    flattened: list[dict[str, Any]] = []
    summaries = []
    for index, dt in enumerate((0.01, 0.005, 0.0025)):
        base = make_spec(
            IDENTITY_PLANT,
            policy_id="q_euclidean",
            start_u=(0.6, 0.0),
            dt=dt,
            horizon=8.0,
            success_tolerance=1e-3,
            run_id=f"halving-{index}",
        )
        spec = replace(
            base,
            source_identity={
                "run_kind": "retained_refinement" if index else "primary",
                "sample_grid_index": [8, 24],
            },
        )
        result = run_potential_flow(IDENTITY_PLANT, spec)
        records = list(trajectory_records(result))
        flattened.extend(records)
        summaries.append(records[0]["payload"])
    assessment = {
        "case_id": "synthetic_case",
        "mechanism_id": "synthetic_linear",
        "start_id": "synthetic_start",
        "potential_id": "phi_q",
        "policy_id": "q_euclidean",
        **assess_stored_flow_refinement_summaries(*summaries),
    }
    assert assessment["classification"] == "refinement_diverged"
    assert assessment["terminal_codes"] == ["success"] * 3
    repaired = dict(assessment)
    classify_retained_success_stopping_events(
        [repaired],
        calibration_records=lambda _case, _arm: flattened,
        roundoff_floor=1e-12,
        q_tolerance=1e-3,
        x_normalized_tolerance=1e-3,
    )
    witness = repaired["stopping_event_audit"]
    assert witness["status"] == "success_stop_time_sensitive"
    assert witness["last_aligned_time"] < min(witness["terminal_times"])
    assert repaired["classification"] == "event_sensitive"
    assert repaired["retained_convergence_pass"] is None
    assert not repaired["successive_q_discrepancy_decreased"]

    config = load_potential_flow_experiment()
    config["study"]["case_ids"] = ["synthetic_case"]
    config["common"].update(
        mechanisms=["synthetic_linear"], potentials=["phi_q"], policies=["q_euclidean"]
    )
    audit_inputs: dict[str, Any] = {
        "config": config,
        "contract": load_potential_flow_contract(),
        "summaries": summaries,
        "calibration_inventory": [],
        "calibration_records": lambda _case, _arm: flattened,
    }
    retained_report = audit._refinement_report(**audit_inputs)
    assert retained_report["records"] == [repaired]
    assert audit.verify_potential_flow_refinement(retained_report, **audit_inputs)

    bad_state = next(
        record
        for record in flattened
        if record["run_id"] == "halving-2"
        and record["record_kind"] == "state"
        and record["payload"]["index"] == 8
    )
    bad_state["payload"]["q"][0] += 0.005
    classify_retained_success_stopping_events(
        [assessment],
        calibration_records=lambda _case, _arm: flattened,
        roundoff_floor=1e-12,
        q_tolerance=1e-3,
        x_normalized_tolerance=1e-3,
    )
    assert assessment["classification"] == "refinement_diverged"
    assert assessment["stopping_event_audit"]["status"] == "unresolved"
    with pytest.raises(
        audit.V4_5PotentialFlowArtifactError, match="refinement mismatch"
    ):
        audit.verify_potential_flow_refinement(retained_report, **audit_inputs)


def test_fabricated_inspector_is_rejected_from_canonical_records(
    canonical_matrix: tuple[
        list[dict[str, Any]],
        dict[str, list[dict[str, Any]]],
        list[dict[str, Any]],
    ],
) -> None:
    fields, runs, _summaries = canonical_matrix
    fields_by_id = {str(row["field_id"]): row for row in fields}
    payload = build_case_view_payload(
        "synthetic_case",
        fields,
        (record for run_id in sorted(runs) for record in runs[run_id]),
    )
    verified = audit.verify_potential_flow_view_payload(
        payload,
        canonical_fields_by_id=fields_by_id,
        canonical_runs_by_id=runs,
    )
    assert verified["n_fields"] == len(fields)

    forged = copy.deepcopy(payload)
    inspector = forged["chunks"]["inspector"]["inspector"]
    selection = next(iter(inspector["selections"].values()))
    selection["field_ids_by_mechanism"]["fourbar"] = "fabricated-field"
    forged["catalog"]["chunk_sha256"]["inspector"] = audit._sha256_json(
        forged["chunks"]["inspector"]
    )
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="canonical"):
        audit.verify_potential_flow_view_payload(
            forged,
            canonical_fields_by_id=fields_by_id,
            canonical_runs_by_id=runs,
        )


def test_adaptive_view_cannot_fabricate_a_sampled_path(
    canonical_matrix: tuple[
        list[dict[str, Any]],
        dict[str, list[dict[str, Any]]],
        list[dict[str, Any]],
    ],
) -> None:
    fields, runs, _summaries = canonical_matrix
    adaptive_runs: dict[str, list[dict[str, Any]]] = {}
    for run_id, records in runs.items():
        if records[0]["policy_id"] != "u_euclidean":
            continue
        retained = copy.deepcopy(records)
        for record in retained:
            record["run_kind"] = "adaptive_refinement"
        retained[0]["payload"]["spec"]["source_identity"]["run_kind"] = (
            "adaptive_refinement"
        )
        adaptive_runs[run_id] = retained
    payload = build_case_view_payload(
        "synthetic_case",
        fields,
        (
            record
            for run_id in sorted(adaptive_runs)
            for record in adaptive_runs[run_id]
        ),
    )
    audit.verify_potential_flow_view_payload(
        payload,
        canonical_fields_by_id={str(row["field_id"]): row for row in fields},
        canonical_runs_by_id=adaptive_runs,
    )

    forged = copy.deepcopy(payload)
    table = forged["chunks"]["trajectories"]["records"]
    projection_index = table["columns"].index("display_projection")
    first_run_id = next(iter(table["rows"]))
    table["rows"][first_run_id][projection_index] = "sampled_path"
    forged["catalog"]["chunk_sha256"]["trajectories"] = audit._sha256_json(
        forged["chunks"]["trajectories"]
    )
    with pytest.raises(
        audit.V4_5PotentialFlowArtifactError,
        match="adaptive trajectory view",
    ):
        audit.verify_potential_flow_view_payload(
            forged,
            canonical_fields_by_id={str(row["field_id"]): row for row in fields},
            canonical_runs_by_id=adaptive_runs,
        )


def test_streamed_view_binding_matches_canonical_one_pass_projection(
    canonical_matrix: tuple[
        list[dict[str, Any]],
        dict[str, list[dict[str, Any]]],
        list[dict[str, Any]],
    ],
) -> None:
    fields, runs, _summaries = canonical_matrix
    iterated = False

    def one_pass_records() -> Any:
        nonlocal iterated
        if iterated:
            raise AssertionError("canonical trajectory stream was reused")
        iterated = True
        for run_id in sorted(runs):
            yield from runs[run_id]

    collector = audit._ViewBindingCollector()
    payload = build_case_view_payload(
        "synthetic_case",
        iter(fields),
        collector.capture(one_pass_records()),
    )
    bindings = collector.bindings()
    assert set(bindings) == set(runs)
    audit._verify_view_trajectory_projection_bindings(
        payload["chunks"]["trajectories"],
        payload["chunks"]["inspector"],
        canonical_bindings_by_id=bindings,
    )
    for run_id, records in runs.items():
        assert bindings[run_id]["canonical_flattened_records_sha256"] == (
            audit._flattened_digest(records)
        )


def test_view_binding_memory_is_independent_of_raw_state_count() -> None:
    n_states = 25_000

    def records() -> Any:
        yield {
            "schema_version": audit.POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA,
            "record_kind": "attempt_summary",
            "run_id": "large-run",
            "run_kind": "primary",
            "payload": {
                "spec": {"source_identity": {"run_kind": "primary"}},
                "retained_state_records": n_states,
                "retained_step_records": 0,
                "metrics": {"path_length_q": 1.0},
            },
        }
        for index in range(n_states):
            yield {
                "schema_version": audit.POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA,
                "record_kind": "state",
                "run_id": "large-run",
                "payload": {"index": index},
            }
        yield {
            "schema_version": audit.POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA,
            "record_kind": "terminal_event",
            "run_id": "large-run",
            "payload": {"code": "timeout"},
        }

    collector = audit._ViewBindingCollector()
    tracemalloc.start()
    for _record in collector.capture(records()):
        pass
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    binding = collector.bindings()["large-run"]
    assert binding["retained_state_records"] == n_states
    assert peak < 4_000_000


def test_byte_exact_views_rebuild_plot_order_from_raw_shards(
    tmp_path: Path,
    canonical_matrix: tuple[
        list[dict[str, Any]],
        dict[str, list[dict[str, Any]]],
        list[dict[str, Any]],
    ],
) -> None:
    fields, runs, _summaries = canonical_matrix
    case_id = "synthetic_case"
    config = load_potential_flow_experiment()
    config["smoke"]["case_ids"] = [case_id]
    shards = audit._expected_shards(config, scope="smoke")
    source = {f"field::{case_id}": fields}
    for run in runs.values():
        mechanism_id = run[0]["mechanism_id"]
        source.setdefault(f"primary::{case_id}::{mechanism_id}", []).extend(run)
    for shard_id, records in source.items():
        path = tmp_path / shards[shard_id]
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, "wt", encoding="utf-8") as stream:
            for record in records:
                stream.write(audit.strict_json(record, indent=None) + "\n")
    projection = build_case_view_payload(
        case_id, fields, (record for run in runs.values() for record in run)
    )
    view_shards = build_potential_flow_view_shards(
        config, scope="smoke", case_payloads={case_id: projection}
    )
    for shard_id, (kind, payload) in view_shards.items():
        path = tmp_path / shards[shard_id]
        path.parent.mkdir(parents=True, exist_ok=True)
        data = (
            audit.strict_json(payload, indent=None) + "\n"
            if kind == "json"
            else payload
        )
        path.write_text(data, encoding="utf-8")
    counts = audit._verify_views(
        tmp_path,
        config=config,
        scope="smoke",
        shards=shards,
        field_counts={case_id: len(fields)},
        adaptive_specs_by_shard={},
        refinements=(),
    )
    assert counts[case_id]["n_fields"] == len(fields)
    assert counts[case_id]["n_runs"] == len(runs)


def test_spawned_replay_preserves_order_and_rejects_missing_attempt(
    tmp_path: Path,
) -> None:
    tasks = []
    for policy in ("q_euclidean", "u_covariant_q_control"):
        spec, records = _result_records(policy_id=policy)
        path = tmp_path / f"{policy}.jsonl.gz"
        with gzip.open(path, "wt", encoding="utf-8") as stream:
            for record in records:
                print(json.dumps(record), file=stream)
        tasks.append(
            audit._TrajectoryShardReplay(path, (spec,), len(records), policy, False, 1)
        )
    serial = list(audit._replay_trajectory_shards(tasks, None, {}))
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as pool:
        assert list(audit._replay_trajectory_shards(tasks, pool, {})) == serial
        with gzip.open(tasks[1].path, "wb"):
            pass
        with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="count changed"):
            list(audit._replay_trajectory_shards(tasks, pool, {}))


def test_study_resume_uses_sorted_shard_inventory(tmp_path: Path) -> None:
    shards = {
        "calibration::case::fourbar": "calibration.jsonl.gz",
        "metadata::refinement": "refinement.json",
        "primary::case::fourbar": "primary.jsonl.gz",
        "metadata::adaptive_selection": "adaptive_selection.json",
        "adaptive::case::fourbar": "adaptive.jsonl.gz",
        "metadata::adaptive_refinement": "adaptive_refinement.jsonl.gz",
        "final::manifest": "manifest.json",
    }
    declared = [{"shard_id": key, "path": name} for key, name in sorted(shards.items())]
    completed = []
    for row in declared:
        if row["shard_id"] == "final::manifest":
            continue
        data = row["shard_id"].encode()
        (tmp_path / row["path"]).write_bytes(data)
        completed.append({**row, "sha256": hashlib.sha256(data).hexdigest()})
    manifest = {
        "mission_id": "fixture",
        "registered_root": "fixture/study",
        "production_identity": {"source_revision": "a" * 40},
    }
    ledger = {
        "schema_version": audit.RESUME_SCHEMA,
        "mission_id": manifest["mission_id"],
        "registered_root": manifest["registered_root"],
        "package_status": "incomplete",
        "identity": manifest["production_identity"],
        "expected_shards": declared,
        "completed_shards": completed,
        "pending_shard": None,
    }
    path = tmp_path / audit.RESUME_LEDGER_NAME
    path.write_text(json.dumps(ledger))
    audit._verify_resume(tmp_path, manifest=manifest, shards=shards)

    completed[0], completed[1] = completed[1], completed[0]
    path.write_text(json.dumps(ledger))
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="inventory order"):
        audit._verify_resume(tmp_path, manifest=manifest, shards=shards)


def test_package_entry_point_fails_closed_on_partial_manifest(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text(
        json.dumps({"schema_version": audit.POTENTIAL_FLOW_MANIFEST_SCHEMA}),
        encoding="utf-8",
    )
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="field set"):
        audit.verify_v4_5_potential_flow_artifact(tmp_path, deep=False)


def test_adaptive_selection_and_successor_plan_are_replayed_independently(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = load_potential_flow_experiment()
    contract = load_potential_flow_contract()
    summaries: list[dict[str, Any]] = []
    specs: dict[str, Any] = {}
    for policy_id in ("q_euclidean", "u_covariant_q_control"):
        spec, records = _result_records(policy_id=policy_id)
        summary = audit.verify_potential_flow_trajectory_records(
            records,
            expected_spec=spec,
        )
        primary = replace(spec, dt=0.01)
        summary["spec"] = primary.to_dict()
        summary["dt"] = primary.dt
        summaries.append(summary)
        specs[primary.run_id] = primary
    summaries[1]["final_q"][0] += 0.01
    summaries[1]["final_x"][0] += 0.01
    monkeypatch.setattr(
        audit,
        "expected_primary_trajectory_attempts",
        lambda *_args: len(summaries),
    )
    plans = audit._independent_adaptive_plans(
        summaries,
        primary_specs_by_run_id=specs,
        config=config,
        contract=contract,
    )
    assert len(plans) == 2
    assert all(
        selection["reason_codes"]
        == [
            "q_covariant_endpoint_q_above_tolerance",
            "q_covariant_endpoint_x_over_l_above_tolerance",
        ]
        for selection, _successors in plans
    )
    assert all(len(successors) == 2 for _selection, successors in plans)
    shards = {
        audit._adaptive_shard_id(spec): "unused.jsonl.gz"
        for _selection, successors in plans
        for spec in successors
    }
    expected = audit._adaptive_selection_payload(
        plans,
        config=config,
        contract=contract,
        shards=shards,
        primary_inventory=[],
        production_identity={"source_revision": "a" * 40},
        mission_id="v4_8_completion",
    )
    audit.verify_potential_flow_adaptive_selection(
        expected,
        primary_summaries=summaries,
        primary_specs_by_run_id=specs,
        config=config,
        contract=contract,
        shards=shards,
        primary_inventory=[],
        production_identity={"source_revision": "a" * 40},
        mission_id="v4_8_completion",
    )

    forged_reason = copy.deepcopy(expected)
    forged_reason["plans"][0]["reason_codes"] = ["primary_numerical_failure"]
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="selection"):
        audit.verify_potential_flow_adaptive_selection(
            forged_reason,
            primary_summaries=summaries,
            primary_specs_by_run_id=specs,
            config=config,
            contract=contract,
            shards=shards,
            primary_inventory=[],
            production_identity={"source_revision": "a" * 40},
            mission_id="v4_8_completion",
        )

    forged_successor = copy.deepcopy(expected)
    forged_successor["plans"][0]["successor_run_ids"][0] = "fabricated"
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="selection"):
        audit.verify_potential_flow_adaptive_selection(
            forged_successor,
            primary_summaries=summaries,
            primary_specs_by_run_id=specs,
            config=config,
            contract=contract,
            shards=shards,
            primary_inventory=[],
            production_identity={"source_revision": "a" * 40},
            mission_id="v4_8_completion",
        )


def test_adaptive_topology_predeclares_every_bounded_partition() -> None:
    config = load_potential_flow_experiment()
    shards = audit._expected_shards(config, scope="study")
    adaptive = {
        shard_id: path
        for shard_id, path in shards.items()
        if shard_id.startswith("adaptive::")
    }
    assert len(adaptive) == 17 * 3 * 2 * 3
    assert (
        adaptive["adaptive::span_j1_095_j2_095::fourbar::phi_q::q_euclidean"]
        == "cases/span_j1_095_j2_095/mechanisms/fourbar/adaptive/"
        "phi_q/q_euclidean.jsonl.gz"
    )
    assert shards["metadata::adaptive_refinement"] == ("adaptive_refinement.jsonl.gz")


def test_adaptive_refinement_report_replays_summaries_and_inventory() -> None:
    contract = load_potential_flow_contract()
    primary = make_spec(
        IDENTITY_PLANT,
        policy_id="q_euclidean",
        start_u=(0.5, -0.25),
        q_goal=(0.0, 0.0),
        dt=0.01,
        horizon=0.02,
        success_tolerance=1e-30,
        run_id="adaptive-predecessor",
    )
    primary = replace(
        primary,
        mechanism_id="fourbar",
        arm_id="fourbar",
        case_id="synthetic_case",
        source_identity={
            "run_kind": "primary",
            "sample_grid_index": [8, 24],
        },
    )
    selection = {
        "schema_version": audit.POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA,
        "predecessor_run_id": primary.run_id,
        "case_id": primary.case_id,
        "start_id": primary.start_id,
        "goal_id": primary.goal_id,
        "mechanism_id": primary.mechanism_id,
        "potential_id": primary.potential_id,
        "policy_id": primary.policy_id,
        "primary_dt": primary.dt,
        "terminal_code": "timeout",
        "reason_codes": ["primary_numerical_failure"],
        "coordinate_pair_run_ids": [],
        "trigger_diagnostics": {
            "numerical_failure_terminal_code": "inverse_unavailable"
        },
    }
    successors = tuple(
        replace(
            primary,
            run_id=f"adaptive-successor-{index}",
            dt=dt,
            source_identity={
                **primary.source_identity,
                "run_kind": "adaptive_refinement",
                "predecessor_run_id": primary.run_id,
                "adaptive_reason_codes": selection["reason_codes"],
                "adaptive_coordinate_pair_run_ids": [],
                "adaptive_selection_schema": (
                    audit.POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA
                ),
            },
        )
        for index, dt in enumerate((0.005, 0.0025), start=1)
    )

    def summary(spec: Any) -> dict[str, Any]:
        records = list(trajectory_records(run_potential_flow(IDENTITY_PLANT, spec)))
        return audit.verify_potential_flow_trajectory_records(
            records,
            expected_spec=spec,
        )

    primary_summary = summary(primary)
    adaptive_summaries = [summary(spec) for spec in successors]
    shard_id = audit._adaptive_shard_id(successors[0])
    shards = {
        shard_id: "adaptive.jsonl.gz",
        "metadata::adaptive_selection": "adaptive_selection.json",
    }
    inventory = {
        "adaptive.jsonl.gz": {"sha256": "a" * 64},
        "adaptive_selection.json": {"sha256": "b" * 64},
    }
    report = audit._adaptive_refinement_records(
        [(selection, successors)],
        primary_summaries=[primary_summary],
        adaptive_summaries=adaptive_summaries,
        contract=contract,
        shards=shards,
        inventory_by_path=inventory,
    )
    assert report[0]["expected_adaptive_attempts"] == 2
    assert report[1]["predecessor_run_id"] == primary.run_id
    audit.verify_potential_flow_adaptive_refinement(
        report,
        plans=[(selection, successors)],
        primary_summaries=[primary_summary],
        adaptive_summaries=adaptive_summaries,
        contract=contract,
        shards=shards,
        inventory_by_path=inventory,
    )

    forged = copy.deepcopy(report)
    forged[1]["endpoint_q_half_quarter"] += 0.1
    with pytest.raises(audit.V4_5PotentialFlowArtifactError, match="refinement"):
        audit.verify_potential_flow_adaptive_refinement(
            forged,
            plans=[(selection, successors)],
            primary_summaries=[primary_summary],
            adaptive_summaries=adaptive_summaries,
            contract=contract,
            shards=shards,
            inventory_by_path=inventory,
        )
