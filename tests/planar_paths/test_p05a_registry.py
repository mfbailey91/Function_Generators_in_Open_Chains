"""P05A stays isolated from the historical study and generic writer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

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


def test_live_candidate_is_reserved_and_predecessor_tree_locked() -> None:
    registry = load_mission_registry(REPO, mission_path=P05A_MISSION_REL)
    assert any(lock.path == str(PLANAR_RESULT_PARENT) for lock in registry.locks)
    assert all(
        inspect_p05a_run(REPO, Path(root).name).status == "reserved"
        for root in registry.result_roots
    )
    with pytest.raises(RunAdmissionError, match="reserved"):
        preflight_p05a_fresh(REPO, PROBE)
    assert not (REPO / P05A_RESULT_PARENT).exists()
    with pytest.raises(ProductionPathError, match="unregistered"):
        inspect_p05a_run(REPO, "p05_probe_spatial_fine_v1")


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


def test_v1_guard_cannot_open_a_p05a_destination() -> None:
    expected = (P05A_RESULT_PARENT / PROBE).as_posix()
    with pytest.raises(ProductionPathError, match="unregistered"):
        preflight_fresh_generation(
            REPO,
            registered_root=expected,
            inputs=CampaignInputs("0" * 64, "1" * 64, "2" * 64, "test"),
            mission_path=Path("docs/software/planning/codex/PLANAR_PATHS/mission.json"),
        )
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
