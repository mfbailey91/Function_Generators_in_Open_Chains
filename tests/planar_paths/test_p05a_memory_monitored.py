"""Monitored timing admission binds observed-only limits to the live fingerprint."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from test_calibration_resources import _identity as synthetic_identity

from inequality_mechanisms.audits import p05a_memory_monitored as memory
from inequality_mechanisms.audits.p05a_memory import (
    DIAGNOSTIC_MEMORY_SCHEMA,
    verified_historical_dimensions,
)
from inequality_mechanisms.audits.p05a_monitored_admission import (
    BUDGET,
    TIMING_ID,
    config_body,
)
from inequality_mechanisms.audits.p05a_qualification import DiagnosticDesign, digest
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    resource_execution_identity,
)

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def timing(monkeypatch):
    # Existing synthetic resource fixture. This never accesses the registry,
    # opens a writer or satisfies deployment admission outside this unit test.
    env = synthetic_identity()["environment"]
    env["python_executable_sha256"] = "c" * 64
    source = "1" * 40
    work = "b" * 64
    config = config_body(json.loads((REPO / BUDGET.path).read_bytes()), source)
    fingerprint = resource_execution_identity(
        env,
        source_revision=source,
        design_digest=work,
        workers=1,
        cache_regime="p05a_phase_local_solver_and_verifier",
    )
    design = DiagnosticDesign(
        TIMING_ID,
        verified_historical_dimensions(REPO, TIMING_ID),
        (65, 32, 512),
        source,
        work,
        digest(fingerprint),
        replay_blocks=(1024, 16 << 20, 2048, 4 << 20),
    )
    monkeypatch.setattr(memory, "capture_monitored_environment", lambda *_: env)
    return design, config, env


def test_monitored_record_is_distinct_from_v3(timing):
    design, config, env = timing
    record = memory.derive_monitored_record(design, config, REPO)
    stored = json.loads(json.dumps(record))
    memory.verify_monitored_record(design, config, REPO, stored)
    assert record["schema_version"] != DIAGNOSTIC_MEMORY_SCHEMA
    assert record["static_v3_qualified"] is False
    assert record["monitor"]["memory_assurance"] == "observed_only"
    assert "phase_live_bytes" not in record
    assert "retry" not in record["known_component_bytes_by_stage"]
    assert record["known_component_bytes_by_stage"]["sealed_readback"] == 534046300
    assert env["storage"]["volume_uuid"] not in json.dumps(record)
    for key, value in (
        ("schema_version", DIAGNOSTIC_MEMORY_SCHEMA),
        ("static_v3_qualified", 0),
        ("reviewed_sha256", "0" * 64),
    ):
        with pytest.raises(ValueError, match="record differs"):
            memory.verify_monitored_record(design, config, REPO, stored | {key: value})


@pytest.mark.parametrize(
    "item", ["host", "volume", "dispatch", "threads", "executable"]
)
def test_live_deployment_drift_rejected(timing, item):
    design, config, env = timing
    record = memory.derive_monitored_record(design, config, REPO)
    if item == "host":
        env["processor"]["active_logical_cpus"] += 1
    elif item == "volume":
        env["storage"]["volume_uuid"] = "e" * 32
    elif item == "dispatch":
        env["numerical_runtime"]["dispatch"]["scipy_blas"] = []
    elif item == "threads":
        env["numerical_runtime"]["pools"][0]["num_threads"] = 2
    else:
        env["python_executable_sha256"] = "f" * 64
    with pytest.raises(ValueError):
        memory.verify_monitored_record(design, config, REPO, record)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("observed_early_stop_bytes", 1_879_048_193),
        ("observed_ceiling_bytes", 2_147_483_649),
        ("independent_monitor_max_gap_ms", 2001),
        ("independent_monitor_poll_target_ms", 201),
        ("memory_assurance", "guaranteed"),
        ("numerical_retries", False),
    ],
)
def test_unapproved_memory_policy_rejected(timing, key, value):
    design, config, _ = timing
    config["lifecycle"][key] = value
    with pytest.raises(ValueError, match="stop policy"):
        memory.derive_monitored_record(design, config, REPO)


def test_monitored_is_only_the_identical_diagnostic_layout(timing):
    design, config, _ = timing
    with pytest.raises(ValueError, match="exact timing design"):
        memory.derive_monitored_record(
            replace(design, replay_blocks=None), config, REPO
        )
    config["run_id"] = "p05a_probe_spatial_v1"
    with pytest.raises(ValueError, match="exact timing design"):
        memory.derive_monitored_record(design, config, REPO)


def test_v6_memory_record_binds_the_complete_gap_policy(timing, monkeypatch):
    design, config, _ = timing
    design = replace(design, run_id=memory.V6_ID)
    config["run_id"] = memory.V6_ID
    policy = memory.v6_sampling_policy()
    config["lifecycle"].update(policy)
    monkeypatch.setattr(memory, "_deployment", lambda *_: {"fixture": True})
    record = memory.derive_monitored_record(design, config, REPO)
    assert record["monitor"]["independent_monitor_max_gap_ms"] == 5_000
    assert record["monitor"]["independent_monitor_warning_gap_ms"] == 2_000
    assert record["monitor"]["independent_monitor_cumulative_gap_ms"] == 10_000
    for field in policy:
        altered = config | {"lifecycle": config["lifecycle"] | {field: None}}
        with pytest.raises(ValueError, match="stop policy"):
            memory.derive_monitored_record(design, altered, REPO)


def test_v6_rejects_a_self_consistent_deployment_different_from_v5(timing):
    design, config, _ = timing
    design = replace(design, run_id=memory.V6_ID)
    config["run_id"] = memory.V6_ID
    config["lifecycle"].update(memory.v6_sampling_policy())
    with pytest.raises(ValueError, match="original v5 deployment"):
        memory.derive_monitored_record(design, config, REPO)


def test_only_spatial_contract_can_change_observed_ceiling(timing, monkeypatch):
    from inequality_mechanisms.audits.p05a_monitored_admission import SPATIAL_MODE

    timing_design, timing_config, _ = timing
    run = memory.SPATIAL_ID
    spatial = replace(
        timing_design,
        run_id=run,
        settings=(129, 32, 256),
        graph=verified_historical_dimensions(REPO, run),
    )
    ceiling, stop = 4 << 30, 3584 << 20
    config = timing_config | {
        "resource_mode": SPATIAL_MODE,
        "run_id": run,
        "settings": list(spatial.settings),
        "limits": timing_config["limits"] | {"peak_rss_bytes": ceiling},
        "recovery_limits": timing_config["recovery_limits"] | {"rss_bytes": stop},
        "lifecycle": timing_config["lifecycle"]
        | memory.v6_sampling_policy()
        | {
            "observed_ceiling_bytes": ceiling,
            "observed_early_stop_bytes": stop,
            "reserve_bytes": ceiling - stop,
        },
    }
    with pytest.raises(ValueError, match="approved M4 Max deployment"):
        memory.derive_monitored_record(spatial, config, REPO)
    monkeypatch.setattr(memory, "_deployment", lambda *_: {"fixture": True})
    record = memory.derive_monitored_record(spatial, config, REPO)
    assert record["resource_mode"] == SPATIAL_MODE
    assert record["known_component_bytes_by_stage"]["sealed_readback"] == 1_674_998_855
    assert record["monitor"]["reserve_bytes"] == 512 << 20
    assert record["static_v3_qualified"] is False
    for field in record["monitor"]:
        changed = config | {"lifecycle": config["lifecycle"] | {field: None}}
        with pytest.raises(ValueError, match="stop policy"):
            memory.derive_monitored_record(spatial, changed, REPO)
    for field, key in (("limits", "peak_rss_bytes"), ("recovery_limits", "rss_bytes")):
        with pytest.raises(ValueError, match="stop policy"):
            memory.derive_monitored_record(
                spatial,
                config | {field: config[field] | {key: config[field][key] + 1}},
                REPO,
            )
    with pytest.raises(ValueError, match="exact timing design"):
        memory.derive_monitored_record(
            spatial, config | {"resource_mode": timing_config["resource_mode"]}, REPO
        )
    with pytest.raises(ValueError, match="stop policy"):
        memory.derive_monitored_record(
            timing_design, timing_config | {"limits": config["limits"]}, REPO
        )
