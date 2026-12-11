"""Independent numerical and adversarial tracking-artifact verification."""

from __future__ import annotations

import copy
import gzip
import json
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from numpy.typing import ArrayLike

from inequality_mechanisms.audits import v4_4_tracking_artifact as audit
from inequality_mechanisms.audits.v4_4_artifact import (
    V4_4ArtifactError,
    V4_4VerificationUnresolved,
)
from inequality_mechanisms.audits.v4_production_guard import (
    RESUME_LEDGER_NAME,
    RESUME_SCHEMA,
    sha256_file,
)
from inequality_mechanisms.experiments.v4.velocity_tracking import (
    _resolved_arms,
    iter_tracking_run_specs,
    load_tracking_starts,
    run_tracking_scope,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_config import (
    load_velocity_tracking_experiment,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_tasks import (
    PRIMARY_MODE,
    load_effective_tracking_contract,
)
from inequality_mechanisms.tracking.cartesian import (
    OperatingBranchTrackingPlant,
    TrackingPolicy,
    TrackingRunSpec,
    run_cartesian_tracking,
)
from inequality_mechanisms.transmission_geometry.differential import rank_report
from inequality_mechanisms.transmission_geometry.snapshot import (
    METRIC_STATUS_AVAILABLE,
    KinematicGeometrySnapshot,
)


@pytest.fixture(scope="module")
def authentic_result() -> tuple[dict[str, Any], TrackingRunSpec, object, object]:
    config = load_velocity_tracking_experiment()
    case_id = str(config["smoke"]["case_ids"][0])
    grids = tuple(
        (int(item[0]), int(item[1])) for item in config["smoke"]["grid_indices"]
    )
    starts = load_tracking_starts((case_id,), grids)
    _start, spec = next(iter_tracking_run_specs(config, scope="smoke", starts=starts))
    result = next(run_tracking_scope(scope="smoke", case_ids=(case_id,), limit=1))
    arm = _resolved_arms((case_id,))[case_id][spec.mechanism_id]
    plant = OperatingBranchTrackingPlant(arm.robot)
    return (
        result.to_dict(include_steps=True),
        spec,
        plant,
        load_effective_tracking_contract(),
    )


def _verify(
    fixture: tuple[dict[str, Any], TrackingRunSpec, object, object],
    record: dict[str, Any],
    *,
    deep: bool = False,
) -> dict[str, Any]:
    _source, spec, plant, contract = fixture
    return audit._verify_result(
        record,
        spec=spec,
        effective_contract=contract,  # type: ignore[arg-type]
        plant=plant if deep else None,  # type: ignore[arg-type]
        deep_stride=1,
    )


def test_authentic_retained_result_passes_full_live_geometry(
    authentic_result: tuple[dict[str, Any], TrackingRunSpec, object, object],
) -> None:
    record = copy.deepcopy(authentic_result[0])
    summary = _verify(authentic_result, record, deep=True)
    assert summary["run_id"] == authentic_result[1].run_id
    assert summary["retained_step_records"] == len(record["steps"])
    assert summary["failure_code"] == "domain_boundary_exit"


@pytest.mark.parametrize(
    ("report_name", "mutator", "match"),
    [
        (
            "u_to_q",
            lambda report: report.update({"rank": 1, "full_rank": False}),
            "u_to_q rank decision",
        ),
        (
            "q_to_x",
            lambda report: report.__setitem__("required_full_rank", 1),
            "q_to_x rank decision",
        ),
        (
            "u_to_x",
            lambda report: report.__setitem__("tolerance", 2.0 * report["tolerance"]),
            "u_to_x rank tolerance",
        ),
    ],
)
def test_live_rank_replay_rejects_decision_and_tolerance_mutations(
    authentic_result: tuple[dict[str, Any], TrackingRunSpec, object, object],
    report_name: str,
    mutator: Any,
    match: str,
) -> None:
    record = copy.deepcopy(authentic_result[0])
    mutator(record["steps"][0]["rank_reports"][report_name])
    with pytest.raises(V4_4ArtifactError, match=match):
        _verify(authentic_result, record, deep=True)


@pytest.mark.parametrize("scale", [1e-12, 1.0, 1e12])
def test_tracking_rank_diagnostics_use_the_retained_jacobian(scale: float) -> None:
    matrix = scale * np.diag([1.0, 1e-12])
    original = rank_report(matrix).to_dict()
    report = copy.deepcopy(original)
    step = {"rank_reports": {"u_to_x": report}}
    assert audit._rank_from_step(step, "u_to_x", matrix) == 2
    assert audit._physical_status(2, report) == "near_singular"

    report["singular_values"][-1] *= 0.001
    report["condition_number"] *= 1000.0
    assert audit._physical_status(2, report) == "near_singular"
    audit._assert_live_rank_replay(report, rank_report(matrix), name="u_to_x")
    with pytest.raises(V4_4ArtifactError, match="singular values mismatch"):
        audit._rank_from_step(step, "u_to_x", matrix)

    report["singular_values"] = original["singular_values"].copy()
    with pytest.raises(V4_4ArtifactError, match="condition number mismatch"):
        audit._rank_from_step(step, "u_to_x", matrix)

    report["singular_values"][-1] += 2.0 * np.finfo(np.float64).eps * scale
    report["condition_number"] = (
        report["singular_values"][0] / report["singular_values"][-1]
    )
    assert audit._rank_from_step(step, "u_to_x", matrix) == 2


@pytest.mark.parametrize(
    ("diagonal", "rank", "status"),
    [
        ([0.0, 0.0], 0, "bounded_zero_rank"),
        ([1.0, 0.0], 1, "bounded_rank_deficient"),
        ([1.0, 2.0 * np.finfo(np.float64).eps], 1, "bounded_rank_deficient"),
        ([1.0, 1e-6], 2, "near_singular"),
        ([1.0, 2e-6], 2, "regular"),
    ],
)
def test_tracking_diagnostics_preserve_inherited_rank_and_status(
    diagonal: list[float], rank: int, status: str
) -> None:
    matrix = np.diag(diagonal)
    report = rank_report(matrix).to_dict()
    step = {"rank_reports": {"u_to_x": report}}
    assert audit._rank_from_step(step, "u_to_x", matrix) == rank
    assert audit._physical_status(rank, report) == status
    if rank < 2:
        report["condition_number"] = 1.0
        with pytest.raises(V4_4ArtifactError, match="condition availability mismatch"):
            audit._rank_from_step(step, "u_to_x", matrix)


def test_tracking_condition_is_unresolved_at_the_svd_roundoff_floor() -> None:
    matrix = np.diag([1.0, 2e-15])
    report = rank_report(matrix).to_dict()
    assert report["rank"] == 2
    assert audit._physical_status(2, report) == "near_singular"
    with pytest.raises(V4_4VerificationUnresolved, match="condition number unresolved"):
        audit._rank_from_step({"rank_reports": {"u_to_x": report}}, "u_to_x", matrix)


def test_live_rank_replay_tolerates_diagnostics_but_not_physical_class() -> None:
    retained = rank_report(np.eye(2)).to_dict()
    live = rank_report(np.eye(2))
    diagnostics_only = replace(
        live,
        singular_values=tuple(value * (1.0 + 1e-12) for value in live.singular_values),
        condition_number=(
            None
            if live.condition_number is None
            else live.condition_number * (1.0 + 1e-12)
        ),
    )
    audit._assert_live_rank_replay(retained, diagnostics_only, name="u_to_x")

    retained["condition_number"] = 1e12
    with pytest.raises(V4_4ArtifactError, match="physical rank status"):
        audit._assert_live_rank_replay(retained, live, name="u_to_x")


def test_stored_rank_condition_remains_independently_verified(
    authentic_result: tuple[dict[str, Any], TrackingRunSpec, object, object],
) -> None:
    record = copy.deepcopy(authentic_result[0])
    report = record["steps"][0]["rank_reports"]["u_to_x"]
    report["condition_number"] = 1.0 if report["condition_number"] is None else 1e12
    with pytest.raises(
        V4_4ArtifactError,
        match="condition (availability mismatch|number mismatch)",
    ):
        _verify(authentic_result, record)


@pytest.mark.parametrize("newline", [False, True])
def test_gzip_jsonl_reader_bounds_each_decompressed_record(
    tmp_path: Path, newline: bool
) -> None:
    path = tmp_path / "oversized.jsonl.gz"
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream:
            stream.write(b"{" + b'"x":1,' * 32 + (b"\n" if newline else b""))
    with pytest.raises(V4_4ArtifactError, match="exceeds 64 bytes"):
        list(audit._iter_gzip(path, max_record_bytes=64))


def test_gzip_jsonl_reader_rejects_unterminated_record(tmp_path: Path) -> None:
    path = tmp_path / "unterminated.jsonl.gz"
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream:
            stream.write(b'{"x":1}')
    with pytest.raises(V4_4ArtifactError, match="canonical newline"):
        list(audit._iter_gzip(path, max_record_bytes=64))


def test_gzip_jsonl_reader_rejects_whitespace_record_immediately(
    tmp_path: Path,
) -> None:
    path = tmp_path / "newline-bomb.jsonl.gz"
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream:
            stream.write(b" \t\n" * 10_000)
    with pytest.raises(V4_4ArtifactError, match="blank tracking JSONL record"):
        list(audit._iter_gzip(path, max_record_bytes=64))


def test_gzip_jsonl_reader_stops_at_record_count_ceiling(tmp_path: Path) -> None:
    path = tmp_path / "many-small-records.jsonl.gz"
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        for index in range(3):
            stream.write(json.dumps({"i": index}) + "\n")
    with pytest.raises(V4_4ArtifactError, match="2-record ceiling"):
        list(
            audit._iter_counted_gzip(
                path,
                max_records=2,
                require_exact=False,
                max_record_bytes=64,
            )
        )


@pytest.mark.parametrize(
    ("mutator", "match"),
    [
        (
            lambda row: row["terminal_event"].__setitem__("accepted_u", [999.0, 999.0]),
            "boundary accepted U",
        ),
        (
            lambda row: row["terminal_event"].__setitem__(
                "attempted_u", [123.0, -456.0]
            ),
            "boundary attempted U",
        ),
        (
            lambda row: row["terminal_event"].__setitem__("time_bracket", [0.0, 99.0]),
            "boundary time bracket",
        ),
        (
            lambda row: row["terminal_event"].__setitem__(
                "attempted_q", [999.0, 999.0]
            ),
            "attempted Q",
        ),
        (
            lambda row: row.__setitem__("failure_message", "forged boundary"),
            "boundary failure message",
        ),
    ],
)
def test_boundary_terminal_event_is_bound_to_live_rejected_euler_step(
    authentic_result: tuple[dict[str, Any], TrackingRunSpec, object, object],
    mutator: Any,
    match: str,
) -> None:
    record = copy.deepcopy(authentic_result[0])
    mutator(record)
    with pytest.raises(V4_4ArtifactError, match=match):
        _verify(authentic_result, record, deep=True)


@pytest.mark.parametrize(
    ("mutator", "match"),
    [
        (
            lambda row: row["steps"][0].__setitem__("index", False),
            "step index",
        ),
        (
            lambda row: row["steps"][0]["j_xu"][0].__setitem__(
                0, row["steps"][0]["j_xu"][0][0] + 0.02
            ),
            "composite Jacobian",
        ),
        (
            lambda row: row["steps"][0]["requested_rates"].__setitem__(
                0, row["steps"][0]["requested_rates"][0] + 0.05
            ),
            "requested rates",
        ),
        (
            lambda row: row["steps"][0]["u"].__setitem__(
                0, row["steps"][0]["u"][0] + 0.02
            ),
            "first-step start U",
        ),
        (
            lambda row: row["steps"][1]["u"].__setitem__(
                0, row["steps"][1]["u"][0] + 0.02
            ),
            "Euler transition",
        ),
        (
            lambda row: row.__setitem__("completed_steps", 51.9),
            "exact integers",
        ),
        (
            lambda row: row.__setitem__("attempted_steps", True),
            "exact integers",
        ),
        (
            lambda row: row["metrics"].__setitem__(
                "rms_cartesian_error",
                row["metrics"]["rms_cartesian_error"] + 0.1,
            ),
            "rms_cartesian_error",
        ),
        (
            lambda row: row["isotropic_speeds"].__setitem__(
                "identity_on_shared_q",
                row["isotropic_speeds"]["identity_on_shared_q"] + 0.1,
            ),
            "speed bank",
        ),
        (
            lambda row: row.__setitem__(
                "reference_speed", row["reference_speed"] + 0.1
            ),
            "reference_speed provenance",
        ),
        (lambda row: row.__setitem__("undeclared", True), "field set"),
    ],
)
def test_numerical_source_and_schema_mutations_fail(
    authentic_result: tuple[dict[str, Any], TrackingRunSpec, object, object],
    mutator: Any,
    match: str,
) -> None:
    record = copy.deepcopy(authentic_result[0])
    mutator(record)
    with pytest.raises(V4_4ArtifactError, match=match):
        _verify(authentic_result, record)


def _snapshot(u: ArrayLike, jacobian: ArrayLike) -> KinematicGeometrySnapshot:
    u_array = np.asarray(u, dtype=np.float64)
    jacobian_array = np.asarray(jacobian, dtype=np.float64)
    identity = np.eye(2, dtype=np.float64)
    x = jacobian_array @ u_array
    return KinematicGeometrySnapshot(
        u=tuple(float(value) for value in u_array),
        q=tuple(float(value) for value in u_array),
        x=tuple(float(value) for value in x),
        j_u_to_q=((1.0, 0.0), (0.0, 1.0)),
        j_q_to_x=tuple(tuple(float(value) for value in row) for row in jacobian_array),
        j_u_to_x=tuple(tuple(float(value) for value in row) for row in jacobian_array),
        rank_u_to_q=rank_report(identity),
        rank_q_to_x=rank_report(jacobian_array),
        rank_u_to_x=rank_report(jacobian_array),
        actuator_weight=((1.0, 0.0), (0.0, 1.0)),
        actuator_metric_on_q=((1.0, 0.0), (0.0, 1.0)),
        mobility_on_q=((1.0, 0.0), (0.0, 1.0)),
        mobility_on_x=tuple(
            tuple(float(value) for value in row)
            for row in jacobian_array @ jacobian_array.T
        ),
        metric_status=METRIC_STATUS_AVAILABLE,
        provenance={"fixture": "rank_loss"},
    )


def test_live_rank_replay_accounts_for_measured_jacobian_discrepancy() -> None:
    u = (0.0, 0.0)
    retained = _snapshot(u, np.diag([1.0, 1e-12]))
    live = _snapshot(u, np.diag([1.0, 1.1e-12]))
    step = {
        "u": u,
        "q": retained.q,
        "x": retained.x,
        "j_g": retained.j_u_to_q,
        "j_f": retained.j_q_to_x,
        "j_xu": retained.j_u_to_x,
        "rank_reports": {
            "u_to_q": retained.rank_u_to_q.to_dict(),
            "q_to_x": retained.rank_q_to_x.to_dict(),
            "u_to_x": retained.rank_u_to_x.to_dict(),
        },
    }
    audit._verify_live_snapshot(SimpleNamespace(snapshot_at=lambda _u: live), step)
    with pytest.raises(V4_4ArtifactError, match="live tracking q_to_x singular values"):
        audit._verify_live_snapshot(
            SimpleNamespace(
                snapshot_at=lambda _u: replace(
                    live,
                    j_q_to_x=retained.j_q_to_x,
                    j_u_to_x=retained.j_u_to_x,
                )
            ),
            step,
        )


@dataclass(frozen=True)
class RankLossPlant:
    def snapshot_at(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        return _snapshot(u, ((1.0, 0.0), (0.0, 0.0)))


@dataclass(frozen=True)
class IdentityPlant:
    def snapshot_at(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        return _snapshot(u, np.eye(2))


@dataclass(frozen=True)
class AdvanceFailurePlant:
    def snapshot_at(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        values = np.asarray(u, dtype=np.float64)
        if not np.allclose(values, np.zeros(2), atol=1e-15, rtol=0.0):
            raise ValueError("synthetic candidate realization failure")
        return _snapshot(values, np.eye(2))


@dataclass(frozen=True)
class TransmissionRankLossPlant:
    def snapshot_at(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        base = _snapshot(u, np.eye(2))
        rank_one = np.asarray(((1.0, 0.0), (0.0, 0.0)), dtype=np.float64)
        identity = np.eye(2, dtype=np.float64)
        return KinematicGeometrySnapshot(
            u=base.u,
            q=base.q,
            x=(float(base.u[0]), 0.0),
            j_u_to_q=((1.0, 0.0), (0.0, 0.0)),
            j_q_to_x=((1.0, 0.0), (0.0, 1.0)),
            j_u_to_x=((1.0, 0.0), (0.0, 0.0)),
            rank_u_to_q=rank_report(rank_one),
            rank_q_to_x=rank_report(identity),
            rank_u_to_x=rank_report(rank_one),
            actuator_weight=base.actuator_weight,
            actuator_metric_on_q=base.actuator_metric_on_q,
            mobility_on_q=base.mobility_on_q,
            mobility_on_x=((1.0, 0.0), (0.0, 0.0)),
            metric_status=base.metric_status,
            provenance={"fixture": "transmission_rank_loss"},
        )


def _failure_spec(
    *,
    run_id: str,
    start_x: tuple[float, float] | None = (0.0, 0.0),
    speed: float = 0.2,
) -> TrackingRunSpec:
    return TrackingRunSpec(
        run_id=run_id,
        mechanism_id="identity_on_shared_q",
        mode=PRIMARY_MODE,
        path_id="axis_x",
        start_identity={
            "case_id": "fixture_case",
            "q_sample_id": "fixture_q",
            "grid_index": [1, 2],
        },
        start_u=(0.0, 0.0),
        start_x=start_x,
        isotropic_speeds={"identity_on_shared_q": speed},
        policy=TrackingPolicy("exact", "report_only"),
        dt=0.01,
    )


@pytest.mark.parametrize(
    ("spec", "plant", "expected_code"),
    [
        (
            _failure_spec(run_id="start-missing", start_x=None),
            IdentityPlant(),
            "start_unavailable",
        ),
        (
            _failure_spec(run_id="path-zero", speed=0.0),
            IdentityPlant(),
            "path_undefined",
        ),
        (
            _failure_spec(run_id="snapshot-mismatch", start_x=(1.0, 0.0)),
            IdentityPlant(),
            "snapshot_invalid",
        ),
        (
            _failure_spec(run_id="advance-failure"),
            AdvanceFailurePlant(),
            "integration_nonfinite",
        ),
        (
            _failure_spec(run_id="transmission-rank"),
            TransmissionRankLossPlant(),
            "transmission_rank_deficient",
        ),
    ],
)
def test_every_emitted_terminal_classification_is_recomputed(
    spec: TrackingRunSpec,
    plant: object,
    expected_code: str,
) -> None:
    contract = load_effective_tracking_contract()
    result = run_cartesian_tracking(plant, spec, contract)  # type: ignore[arg-type]
    record = result.to_dict(include_steps=True)
    assert record["failure_code"] == expected_code
    summary = audit._verify_result(
        record,
        spec=spec,
        effective_contract=contract,
        plant=plant,  # type: ignore[arg-type]
        deep_stride=1,
    )
    assert summary["failure_code"] == expected_code


def test_unemitted_task_ineligible_terminal_code_is_rejected() -> None:
    spec = _failure_spec(run_id="path-zero-forged", speed=0.0)
    plant = IdentityPlant()
    contract = load_effective_tracking_contract()
    record = run_cartesian_tracking(plant, spec, contract).to_dict(include_steps=True)
    record["failure_code"] = "task_ineligible"
    with pytest.raises(V4_4ArtifactError, match="not emitted"):
        audit._verify_result(
            record,
            spec=spec,
            effective_contract=contract,
            plant=plant,  # type: ignore[arg-type]
            deep_stride=1,
        )


@pytest.mark.parametrize(
    ("spec", "plant", "mutator", "match"),
    [
        (
            _failure_spec(run_id="path-event-mutation", speed=0.0),
            IdentityPlant(),
            lambda row: row["terminal_event"]["reference"].__setitem__(
                "failure_code", "ok"
            ),
            "reference terminal event",
        ),
        (
            _failure_spec(run_id="snapshot-event-mutation", start_x=(1.0, 0.0)),
            IdentityPlant(),
            lambda row: row["terminal_event"].__setitem__("live_x", [999.0, 999.0]),
            "snapshot terminal X",
        ),
        (
            _failure_spec(run_id="integration-event-mutation"),
            AdvanceFailurePlant(),
            lambda row: row["terminal_event"].__setitem__(
                "attempted_u", [999.0, 999.0]
            ),
            "integration attempted U",
        ),
    ],
)
def test_nonboundary_terminal_event_mutations_are_rejected(
    spec: TrackingRunSpec,
    plant: object,
    mutator: Any,
    match: str,
) -> None:
    contract = load_effective_tracking_contract()
    record = run_cartesian_tracking(
        plant,
        spec,
        contract,  # type: ignore[arg-type]
    ).to_dict(include_steps=True)
    mutator(record)
    with pytest.raises(V4_4ArtifactError, match=match):
        audit._verify_result(
            record,
            spec=spec,
            effective_contract=contract,
            plant=plant,  # type: ignore[arg-type]
            deep_stride=1,
        )


def test_empty_exact_rank_failure_is_typed_and_unknown_code_is_rejected() -> None:
    spec = TrackingRunSpec(
        run_id="rank-loss",
        mechanism_id="identity_on_shared_q",
        mode=PRIMARY_MODE,
        path_id="axis_x",
        start_identity={
            "case_id": "fixture_case",
            "q_sample_id": "fixture_q",
            "grid_index": [1, 2],
        },
        start_u=(0.0, 0.0),
        start_x=(0.0, 0.0),
        isotropic_speeds={"identity_on_shared_q": 0.2},
        policy=TrackingPolicy("exact", "report_only"),
        dt=0.01,
    )
    contract = load_effective_tracking_contract()
    result = run_cartesian_tracking(RankLossPlant(), spec, contract)
    record = result.to_dict(include_steps=True)
    plant = RankLossPlant()
    summary = audit._verify_result(
        record,
        spec=spec,
        effective_contract=contract,
        plant=plant,  # type: ignore[arg-type]
        deep_stride=1,
    )
    assert summary["failure_code"] == "exact_unavailable"
    assert summary["retained_step_records"] == 0

    changed = copy.deepcopy(record)
    changed["terminal_event"]["rank"] = 2
    with pytest.raises(V4_4ArtifactError, match="terminal rank|inverse terminal event"):
        audit._verify_result(
            changed,
            spec=spec,
            effective_contract=contract,
            plant=plant,  # type: ignore[arg-type]
            deep_stride=1,
        )

    changed = copy.deepcopy(record)
    changed["failure_code"] = "transmission_rank_deficient"
    with pytest.raises(V4_4ArtifactError, match="classification"):
        audit._verify_result(
            changed,
            spec=spec,
            effective_contract=contract,
            plant=plant,  # type: ignore[arg-type]
            deep_stride=1,
        )

    record["failure_code"] = "invented_success"
    with pytest.raises(V4_4ArtifactError, match="outside the catalog"):
        audit._verify_result(
            record,
            spec=spec,
            effective_contract=contract,
            plant=None,
            deep_stride=1,
        )

    record["failure_code"] = "refinement_diverged"
    with pytest.raises(V4_4ArtifactError, match="diagnostic-only"):
        audit._verify_result(
            record,
            spec=spec,
            effective_contract=contract,
            plant=None,
            deep_stride=1,
        )


def _inventory_manifest(root: Path, members: list[str]) -> dict[str, Any]:
    records = [
        {
            "path": relative,
            "sha256": sha256_file(root / relative),
            "byte_count": (root / relative).stat().st_size,
        }
        for relative in sorted(members)
    ]
    return {
        "files": records,
        "n_files": len(records),
        "files_digest": audit.inventory_digest(records),
    }


def test_inventory_and_resume_reject_extra_members_and_changed_hashes(
    tmp_path: Path,
) -> None:
    shards = {
        "case::a": "cases/a.json",
        "metadata::a": "a.json",
        "final::manifest": "manifest.json",
    }
    (tmp_path / "cases").mkdir()
    (tmp_path / "cases/a.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "a.json").write_text("{}\n", encoding="utf-8")
    identity = {
        "source_revision": "a" * 40,
        "config_digest": "b" * 64,
        "bank_digest": "c" * 64,
        "task_digest": "d" * 64,
        "campaign_id": "campaign-a",
    }
    completed = [
        {
            "shard_id": shard_id,
            "path": relative,
            "sha256": sha256_file(tmp_path / relative),
        }
        for shard_id, relative in sorted(shards.items())
        if shard_id != "final::manifest"
    ]
    ledger = {
        "schema_version": RESUME_SCHEMA,
        "mission_id": "mission-a",
        "registered_root": "results/v4_review/package-a",
        "package_status": "incomplete",
        "identity": identity,
        "expected_shards": [
            {"shard_id": shard_id, "path": relative}
            for shard_id, relative in sorted(shards.items())
        ],
        "completed_shards": completed,
        "pending_shard": None,
    }
    (tmp_path / RESUME_LEDGER_NAME).write_text(
        audit.strict_json(ledger) + "\n", encoding="utf-8"
    )
    members = ["a.json", "cases/a.json", RESUME_LEDGER_NAME]
    manifest = {
        "mission_id": "mission-a",
        "registered_root": "results/v4_review/package-a",
        "production_identity": identity,
        **_inventory_manifest(tmp_path, members),
    }
    audit._inventory(tmp_path, manifest, shards)
    audit._verify_resume(tmp_path, manifest=manifest, shards=shards)

    extra = tmp_path / "cases/undeclared.json"
    extra.write_text("{}\n", encoding="utf-8")
    with pytest.raises(V4_4ArtifactError, match="extra"):
        audit._inventory(tmp_path, manifest, shards)
    extra.unlink()

    changed = copy.deepcopy(ledger)
    changed["completed_shards"][0]["sha256"] = "0" * 64
    (tmp_path / RESUME_LEDGER_NAME).write_text(
        audit.strict_json(changed) + "\n", encoding="utf-8"
    )
    with pytest.raises(V4_4ArtifactError, match="digest"):
        audit._verify_resume(tmp_path, manifest=manifest, shards=shards)


def test_verifier_rejects_oversized_manifest_before_json_parsing(
    tmp_path: Path,
) -> None:
    root = tmp_path / "package"
    root.mkdir()
    (root / "manifest.json").write_bytes(b" " * (audit.MAX_TRACKING_METADATA_BYTES + 1))
    with pytest.raises(V4_4ArtifactError, match="byte ceiling"):
        audit.verify_v4_4_tracking_artifact(root, deep=False)


def test_verifier_inventory_stops_at_entry_ceiling(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / RESUME_LEDGER_NAME).write_text("{}\n", encoding="utf-8")
    (tmp_path / "extra").mkdir()
    shards = {"metadata::a": "a.json", "final::manifest": "manifest.json"}
    with pytest.raises(V4_4ArtifactError, match="entry ceiling"):
        audit._inventory(tmp_path, {}, shards, max_entries=2)


@pytest.mark.parametrize(
    ("scope", "registered_root"),
    [
        ("partial", "results/v4_review/v4_4_velocity_tracking_smoke"),
        ("smoke", "results/v4_review/v4_4_velocity_tracking_study"),
    ],
)
def test_package_scope_is_inferred_and_fail_closed(
    tmp_path: Path, scope: str, registered_root: str
) -> None:
    manifest = {
        "schema_version": audit.TRACKING_MANIFEST_SCHEMA,
        "package_schema_version": audit.TRACKING_PACKAGE_SCHEMA,
        "package": f"v4_4_velocity_tracking_{scope}",
        "scope": scope,
        "mission_id": "mission",
        "registered_root": registered_root,
        "source_git_revision": "a" * 40,
        "source_git_dirty": False,
        "production_identity": {},
        "config_digest": "b" * 64,
        "source_bank_digest": "c" * 64,
        "task_bank_digest": "d" * 64,
        "case_ids": [],
        "n_cases": 0,
        "n_runs": 0,
        "n_typed_terminal_outcomes": 0,
        "retained_step_records": 0,
        "resume_ledger_status": "superseded_by_atomic_manifest",
        "n_files": 0,
        "files": [],
        "files_digest": "e" * 64,
    }
    root = tmp_path / scope
    root.mkdir()
    (root / "manifest.json").write_text(
        audit.strict_json(manifest) + "\n", encoding="utf-8"
    )
    with pytest.raises(V4_4ArtifactError, match="scope|registered root"):
        audit.verify_v4_4_tracking_artifact(root, deep=False)
