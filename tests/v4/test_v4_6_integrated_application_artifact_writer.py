"""Guarded V4.6 topology, lossless readers, and manifest-last writer rules."""

from __future__ import annotations

import gzip
import inspect
from pathlib import Path, PurePosixPath

import pytest

from inequality_mechanisms.audits.v4_6_integrated_application_artifact import (
    V4_6IntegratedApplicationArtifactError,
    _iter_bounded_gzip,
)
from inequality_mechanisms.experiments.v4.integrated_application import (
    ArmTaskEnvelope,
    IntegratedAttempt,
    TrialKey,
)
from inequality_mechanisms.experiments.v4.integrated_application_artifact import (
    MAX_INTEGRATED_JSONL_RECORD_BYTES,
    MAX_INTEGRATED_PACKAGE_ENTRIES,
    V4_6ArtifactError,
    _iter_gzip_records,
    _iter_trial_summaries,
    _write_gzip_records,
    expected_integrated_application_shards,
    generate_integrated_application_package,
    integrated_application_campaign_inputs,
    integrated_application_task_bank,
    iter_integrated_application_envelopes,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    build_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.integrated_transport import (
    COMPACT_FLOW_SCHEMA,
    RECORD_SCHEMA,
    IntegratedTransportError,
    integrated_task_shards,
    iter_integrated_envelope_records,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)


@pytest.fixture(scope="module")
def task_bank():
    return build_integrated_task_bank(authoring_revision="a" * 40)


def _config(*, ompl: bool = False) -> dict[str, object]:
    return {
        "schema_version": "fixture",
        "grid_n": 33,
        "edge_n_samples": 32,
        "tracking_dt": 0.01,
        "flow_dt": 0.01,
        "calibration_sha256": "c" * 64,
        "ompl": {
            "status": "demonstration_required" if ompl else "capability_not_available",
            "version": "2.0.1" if ompl else None,
            "portfolio_selection_sha256": "d" * 64 if ompl else None,
        },
    }


def test_frozen_smoke_study_and_supplemental_topologies(task_bank):
    smoke = expected_integrated_application_shards(
        task_bank, _config(ompl=True), scope="smoke"
    )
    study = expected_integrated_application_shards(
        task_bank, _config(ompl=True), scope="study"
    )
    assert len(smoke) == 59
    assert len(study) == 1191
    study_directories = {
        parent
        for relative in study.values()
        for parent in PurePosixPath(relative).parents
        if parent != PurePosixPath(".")
    }
    assert len(study) + len(study_directories) == 1723
    assert len(study) + len(study_directories) < MAX_INTEGRATED_PACKAGE_ENTRIES
    assert sum(key.startswith("case::") for key in smoke) == 6
    assert sum(key.startswith("case::") for key in study) == 374
    assert sum(key.startswith("joined::") for key in smoke) == 6
    assert sum(key.startswith("joined::") for key in study) == 34
    assert sum(key.startswith("ompl::") for key in smoke) == 18
    assert sum(key.startswith("ompl::") for key in study) == 18
    assert len(set(smoke.values())) == len(smoke)
    assert len(set(study.values())) == len(study)
    assert smoke["final::manifest"] == "manifest.json"
    assert study["metadata::calibration_raw"] == "calibration/raw.jsonl.gz"
    smoke_identity = integrated_application_task_bank(
        task_bank, _config(ompl=True), scope="smoke"
    )["supplementary_ompl"]
    study_identity = integrated_application_task_bank(
        task_bank, _config(ompl=True), scope="study"
    )["supplementary_ompl"]
    assert smoke_identity["expected_requests"] == 2_232
    assert study_identity["expected_requests"] == 8_928
    assert (
        smoke_identity["request_bank_digest"] != study_identity["request_bank_digest"]
    )


def test_task_identity_freezes_exact_population_and_changed_config(task_bank):
    smoke = integrated_application_task_bank(task_bank, _config(), scope="smoke")
    study = integrated_application_task_bank(task_bank, _config(), scope="study")
    assert (smoke["expected_case_tasks"], smoke["expected_envelopes"]) == (12, 36)
    assert (study["expected_case_tasks"], study["expected_envelopes"]) == (
        2176,
        6528,
    )
    assert smoke["expected_trials"] == 252
    assert study["expected_trials"] == 45_696
    first = integrated_application_campaign_inputs(task_bank, _config(), scope="smoke")
    changed = _config()
    changed["flow_dt"] = 0.005
    second = integrated_application_campaign_inputs(task_bank, changed, scope="smoke")
    assert first.config_digest != second.config_digest
    assert first.task_digest != second.task_digest


def _envelope(
    *,
    bank_digest: str,
    config_digest: str,
    case_id: str,
    task_id: str,
    arm_id: str,
) -> ArmTaskEnvelope:
    planning = {
        "status": "success",
        "trajectory": {
            "u": [[0.0, 0.0], [0.1, 0.1]],
            "q": [[0.0, 0.0], [0.1, 0.1]],
            "x": [[2.0, 0.0], [1.9, 0.2]],
            "path_length_u": 0.2,
        },
    }
    flow = {
        "attempted_steps": 0,
        "completed_steps": 0,
        "terminal_code": "success",
        "states": [{"step_index": 0, "q": [-0.0, 0.25]}],
        "steps": [],
    }
    policies = (
        ("planning", "dijkstra", "success", planning),
        ("planning", "astar", "success", planning),
        (
            "tracking",
            "dls_0_05_uniform_scale",
            "ok",
            {"tracking": {"attempted_steps": 0, "steps": []}},
        ),
        ("force", "unit_task_direction", "finite", {"status": "finite"}),
        ("flow", "u_euclidean", "success", flow),
        ("flow", "q_euclidean", "success", flow),
        ("flow", "u_covariant_q_control", "success", flow),
    )
    return ArmTaskEnvelope(
        task_id.split("_", 1)[0],
        1.0 / 64.0,
        tuple(
            IntegratedAttempt(
                TrialKey(
                    bank_digest,
                    task_id,
                    case_id,
                    arm_id,
                    column,
                    policy,
                    config_digest,
                ),
                status,
                result,
            )
            for column, policy, status, result in policies
        ),
        planning,
    )


def test_public_reader_hydrates_exact_six_envelope_smoke_shard(task_bank, tmp_path):
    config = _config()
    selection = integrated_application_task_bank(task_bank, config, scope="smoke")
    bank_digest = task_bank["sha256"]
    config_digest = selection["config_digest"]
    shard = integrated_task_shards(task_bank, scope="smoke")[0]
    records = (
        record
        for task_id in shard.task_ids
        for arm_id in FROZEN_MECHANISM_IDS
        for record in iter_integrated_envelope_records(
            _envelope(
                bank_digest=bank_digest,
                config_digest=config_digest,
                case_id=shard.case_id,
                task_id=task_id,
                arm_id=arm_id,
            )
        )
    )
    target = tmp_path / shard.relative_path
    _write_gzip_records(target, records)
    restored = list(
        iter_integrated_application_envelopes(
            tmp_path,
            scope="smoke",
            bank=task_bank,
            config=config,
            case_ids=(shard.case_id,),
            bank_ids=(shard.bank_id,),
        )
    )
    assert len(restored) == 6
    assert all(len(row.attempts) == 7 for row in restored)
    summaries = list(_iter_trial_summaries(target))
    assert len(summaries) == 42
    assert all("states" not in row["result"] for row in summaries)
    assert all("steps" not in row["result"] for row in summaries)
    with pytest.raises(V4_6ArtifactError, match="overwrite"):
        _write_gzip_records(target, ())


@pytest.mark.parametrize("mutation", ["missing", "reordered"])
def test_study_summary_requires_all_flow_chunk_headers(tmp_path, mutation):
    envelope = _envelope(
        bank_digest="a" * 64,
        config_digest="b" * 64,
        case_id="span_j1_095_j2_095",
        task_id="neutral_000",
        arm_id="fourbar",
    )
    rows = list(iter_integrated_envelope_records(envelope, compact_flow=True))
    valid = tmp_path / "validated.jsonl.gz"
    _write_gzip_records(valid, rows)
    assert len(list(_iter_trial_summaries(valid, compact_flow=True))) == 7
    chunks = [
        index
        for index, row in enumerate(rows)
        if row["stream_schema"] == COMPACT_FLOW_SCHEMA
    ]
    if mutation == "missing":
        rows.pop(chunks[0])
    else:
        rows[chunks[0]], rows[chunks[1]] = rows[chunks[1]], rows[chunks[0]]
    invalid = tmp_path / "invalid.jsonl.gz"
    _write_gzip_records(invalid, rows)
    observed = []
    with pytest.raises(IntegratedTransportError, match="compact flow chunk"):
        for row in _iter_trial_summaries(invalid, compact_flow=True):
            observed.append(row["column_id"])
    assert observed == ["planning", "planning", "tracking", "force"]


@pytest.mark.parametrize(
    "mutation",
    [
        "schema_name",
        "numeric_name",
        "trial",
        "sample_index",
        "shape",
        "count",
        "digest",
        "legacy",
    ],
)
def test_study_summary_authenticates_frame_without_expanding_samples(
    tmp_path, mutation
):
    envelope = _envelope(
        bank_digest="a" * 64,
        config_digest="b" * 64,
        case_id="span_j1_095_j2_095",
        task_id="neutral_000",
        arm_id="fourbar",
    )
    rows = list(iter_integrated_envelope_records(envelope, compact_flow=True))
    position = next(
        i for i, row in enumerate(rows) if row["stream_schema"] == COMPACT_FLOW_SCHEMA
    )
    state = rows[position]["inventory"]["chunks"][0]
    numeric = state["float64"]["inventory"]
    if mutation == "schema_name":
        state["schema"]["blob"] = "state-from-another-frame.schema"
    elif mutation == "numeric_name":
        state["float64"]["blob"] = "state-from-another-frame.float64"
    elif mutation == "trial":
        numeric["trial_id"] += "/different-offset"
    elif mutation == "sample_index":
        numeric["first_sample_index"] = 1
    elif mutation == "shape":
        numeric["shape"][0] = 2
    elif mutation == "count":
        numeric["compressed_bytes"] += 1
    elif mutation == "digest":
        numeric["compressed_sha256"] = "0" * 64
    else:
        rows.insert(
            0,
            {
                "stream_schema": RECORD_SCHEMA,
                "record_kind": "flow_state",
                "trial_id": rows[position]["trial_id"],
                "index": 0,
                "payload": {"step_index": 0, "q": [-0.0, 0.25]},
            },
        )
    path = tmp_path / "bad_frame.jsonl.gz"
    _write_gzip_records(path, rows)
    observed = []
    with pytest.raises((IntegratedTransportError, V4_6ArtifactError), match="flow"):
        for row in _iter_trial_summaries(path, compact_flow=True):
            observed.append(row["column_id"])
    assert "flow" not in observed


@pytest.mark.parametrize(
    ("read", "error"),
    [
        (_iter_gzip_records, V4_6ArtifactError),
        (_iter_bounded_gzip, V4_6IntegratedApplicationArtifactError),
    ],
)
def test_gzip_reader_checks_the_line_bound_before_decoding(tmp_path, read, error):
    path = tmp_path / "oversized_line.jsonl.gz"
    oversized_invalid_utf8 = b"\xff" + b"a" * MAX_INTEGRATED_JSONL_RECORD_BYTES
    path.write_bytes(gzip.compress(oversized_invalid_utf8, mtime=0))
    with pytest.raises(
        error, match="record exceeds its byte ceiling|row exceeds its byte ceiling"
    ):
        list(read(path))


def test_production_surface_has_no_arbitrary_root_or_dirty_bypass():
    parameters = inspect.signature(generate_integrated_application_package).parameters
    assert set(parameters) == {
        "scope",
        "resume",
        "repo_root",
        "on_shard_complete",
    }
    source = inspect.getsource(generate_integrated_application_package)
    assert "preflight_fresh_generation" in source
    assert "preflight_resume_generation" in source
    manifest_write = source.rfind('_write_json_shard(destination / "manifest.json"')
    assert manifest_write > source.find("final_plan = preflight_resume_generation")
    assert "overwrite" not in parameters
    assert "allow_dirty" not in parameters


def test_registered_roots_remain_distinct(task_bank):
    smoke = integrated_application_task_bank(task_bank, _config(), scope="smoke")
    study = integrated_application_task_bank(task_bank, _config(), scope="study")
    assert Path(smoke["registered_root"]) != Path(study["registered_root"])
