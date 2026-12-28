"""P05A stays isolated from the historical study and generic writer."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from scripts.check_planar_p05a_candidate import _timing_roots_present, verify_candidate

from inequality_mechanisms.audits.p05a_monitored_admission import (
    MODE,
    MONITORED_IDS,
    SPATIAL_MODE,
    SUCCESSOR_ID,
    TIMING_ID,
    TIMING_IDS,
    V3_ID,
    V4_ID,
    V5_ID,
    V6_ID,
)
from inequality_mechanisms.audits.planar_p05a import (
    _candidate_shards,
    inspect_p05a_run,
    preflight_p05a_fresh,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_MISSION_REL,
    P05A_RESULT_PARENT,
    PLANAR_RESULT_PARENT,
    CampaignInputs,
    MissionRegistryError,
    ProductionPathError,
    load_mission_registry,
    preflight_fresh_generation,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol

REPO = Path(__file__).resolve().parents[2]
PROBE = "p05a_probe_spatial_v1"


def test_amendment_preserves_contract_and_historical_smoke() -> None:
    old, candidate = load_planar_protocol(REPO), load_p05a_protocol(REPO)
    assert old.config["numerics"]["timed_ticks_ladder"] == [32, 64, 128]
    assert candidate.config["numerics"]["timed_ticks_ladder"] == [128, 256, 512]
    assert candidate.config["numerics"]["calibration_reference"] == {
        "grid_n": 65,
        "edge_samples": 32,
        "timed_ticks": 256,
    }
    assert (
        candidate.config["numerics"]["acceptance"]
        == old.config["numerics"]["acceptance"]
    )
    for field in ("matrix", "upstream", "robot", "domains"):
        assert candidate.config[field] == old.config[field]
    assert (
        candidate.config["numerics"]["smoke_resolution"]
        == old.config["numerics"]["smoke_resolution"]
    )


def test_live_candidate_preserves_all_holds_except_explicit_monitored_probes() -> None:
    registry = load_mission_registry(REPO, mission_path=P05A_MISSION_REL)
    assert any(lock.path == str(PLANAR_RESULT_PARENT) for lock in registry.locks)
    report = verify_candidate(REPO)
    assert report["verified_predecessor_locks"] == 36
    expected = dict.fromkeys(
        (Path(root).name for root in registry.result_roots), "reserved"
    )
    parent = REPO / P05A_RESULT_PARENT
    if report["timing_resource_mode"] is None:
        assert not parent.exists()
    else:
        assert report["timing_resource_mode"] == MODE
        registrations = json.loads((REPO / P05A_MISSION_REL).read_bytes())
        for run_id in registrations["monitored_admissions"]:
            expected[run_id] = "admitted"
    assert report["runs"] == expected
    assert report["scientific_status"] == "incomplete_execution"
    assert report["verified_probe_rows"] == (
        None if any((parent / run_id).exists() for run_id in MONITORED_IDS) else 0
    )
    for run_id, state in expected.items():
        if state == "reserved":
            with pytest.raises(RunAdmissionError, match="reserved"):
                preflight_p05a_fresh(REPO, run_id)
            assert not (parent / run_id).exists()
    if expected[PROBE] == "admitted":
        assert report["spatial_resource_mode"] == SPATIAL_MODE
        assert report["spatial_root_present"] == (parent / PROBE).exists()
    else:
        assert report["spatial_resource_mode"] is None
    with pytest.raises(RunAdmissionError, match="historical"):
        from inequality_mechanisms.audits.planar_p05a import verify_p05a_admitted_inputs

        verify_p05a_admitted_inputs(REPO, inspect_p05a_run(REPO, V6_ID))
    with pytest.raises(ProductionPathError, match="unregistered"):
        inspect_p05a_run(REPO, "p05_probe_spatial_fine_v1")


def test_timing_output_presence_requires_each_exact_admission(tmp_path):
    parent = tmp_path / P05A_RESULT_PARENT
    timing = parent / TIMING_ID
    original = frozenset({TIMING_ID})
    both = original | {SUCCESSOR_ID}
    through_v3 = both | {V3_ID}
    through_v4 = through_v3 | {V4_ID}
    through_v5 = through_v4 | {V5_ID}
    assert _timing_roots_present(tmp_path, original) == {TIMING_ID: False}
    assert not parent.exists()
    timing.mkdir(parents=True)
    with pytest.raises(ValueError, match="unexpected"):
        _timing_roots_present(tmp_path, frozenset())
    assert _timing_roots_present(tmp_path, original) == {TIMING_ID: True}
    (timing / "manifest.json").write_text("{}")
    assert _timing_roots_present(tmp_path, both) == {
        TIMING_ID: True,
        SUCCESSOR_ID: False,
    }
    (parent / SUCCESSOR_ID).mkdir()
    with pytest.raises(ValueError, match="unexpected"):
        _timing_roots_present(tmp_path, original)
    assert _timing_roots_present(tmp_path, both) == {
        TIMING_ID: True,
        SUCCESSOR_ID: True,
    }
    assert _timing_roots_present(tmp_path, TIMING_IDS) == {
        TIMING_ID: True,
        SUCCESSOR_ID: True,
        V3_ID: False,
        V4_ID: False,
        V5_ID: False,
        V6_ID: False,
    }
    (parent / V3_ID).mkdir()
    with pytest.raises(ValueError, match="unexpected"):
        _timing_roots_present(tmp_path, both)
    assert _timing_roots_present(tmp_path, through_v3) == dict.fromkeys(
        through_v3, True
    )
    (parent / V4_ID).mkdir()
    with pytest.raises(ValueError, match="unexpected"):
        _timing_roots_present(tmp_path, through_v3)
    assert _timing_roots_present(tmp_path, through_v4) == dict.fromkeys(
        through_v4, True
    )
    (parent / V5_ID).mkdir()
    with pytest.raises(ValueError, match="unexpected"):
        _timing_roots_present(tmp_path, through_v4)
    assert _timing_roots_present(tmp_path, through_v5) == dict.fromkeys(
        through_v5, True
    )
    (parent / V6_ID).mkdir()
    with pytest.raises(ValueError, match="unexpected"):
        _timing_roots_present(tmp_path, through_v5)
    assert _timing_roots_present(tmp_path, TIMING_IDS) == dict.fromkeys(
        TIMING_IDS, True
    )
    (parent / PROBE).mkdir()
    assert _timing_roots_present(tmp_path, MONITORED_IDS) == dict.fromkeys(
        MONITORED_IDS, True
    )
    with pytest.raises(ValueError, match="unexpected"):
        _timing_roots_present(tmp_path, TIMING_IDS)


@pytest.mark.parametrize(
    "run_id", [TIMING_ID, SUCCESSOR_ID, V3_ID, V4_ID, V5_ID, V6_ID, PROBE]
)
def test_timing_output_alias_is_rejected_even_if_admitted(tmp_path, run_id):
    parent = tmp_path / P05A_RESULT_PARENT
    parent.mkdir(parents=True)
    (parent / run_id).symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ProductionPathError, match="symlink"):
        _timing_roots_present(tmp_path, MONITORED_IDS)


@pytest.mark.parametrize("version", ["planar.paths.mission.v1", "unknown"])
def test_unknown_version_and_misplaced_candidate_do_not_fall_through(
    tmp_path: Path, version: str
) -> None:
    actual = json.loads((REPO / P05A_MISSION_REL).read_bytes())
    destination = tmp_path / P05A_MISSION_REL
    destination.parent.mkdir(parents=True)
    destination.write_text(json.dumps(actual | {"schema_version": version}))
    before = destination.read_bytes()
    with pytest.raises(MissionRegistryError, match="schema, study and registry"):
        load_mission_registry(tmp_path, mission_path=P05A_MISSION_REL)
    assert destination.read_bytes() == before
    fallback = tmp_path / "registry.json"
    fallback.write_text(json.dumps(actual))
    with pytest.raises(MissionRegistryError, match="schema, study and registry"):
        load_mission_registry(tmp_path, mission_path=fallback)


def test_v1_guard_cannot_open_a_p05a_destination(tmp_path: Path) -> None:
    # Exercise the path rejection on the actual v1 branch. A continuation
    # must fail the earlier branch check and cannot reach this assertion.
    mission = Path("docs/software/planning/codex/PLANAR_PATHS/mission.json")
    fixture = tmp_path.resolve() / "v1"
    subprocess.run(
        ["git", "init", "-q", "-b", "codex/planar-load-paths", str(fixture)],
        check=True,
    )
    (fixture / mission).parent.mkdir(parents=True)
    (fixture / mission).write_bytes((REPO / mission).read_bytes())
    expected = (P05A_RESULT_PARENT / PROBE).as_posix()
    with pytest.raises(ProductionPathError, match="unregistered"):
        preflight_fresh_generation(
            fixture,
            registered_root=expected,
            inputs=CampaignInputs("0" * 64, "1" * 64, "2" * 64, "test"),
            mission_path=mission,
        )
    assert not (fixture / expected).exists()
    assert not (REPO / expected).exists()


@pytest.mark.parametrize(
    "roster",
    [
        {"Launch": "science.json"},
        {"science": "Launch.json"},
        {"one": "cells/A.json", "two": "cells/a.json"},
        {"one": "Cells", "two": "cells/result.json"},
        {"ONE": "a.json", "one": "b.json"},
    ],
)
def test_p05a_metadata_and_case_aliases_are_rejected(roster) -> None:
    with pytest.raises(RunAdmissionError, match="reserved metadata|physically alias"):
        _candidate_shards(roster)
