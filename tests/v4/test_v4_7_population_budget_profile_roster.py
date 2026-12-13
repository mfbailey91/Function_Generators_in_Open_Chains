"""Check the prospectively frozen resource workloads without running evaluations."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4 import population_budget_profile_roster
from inequality_mechanisms.experiments.v4.paired_population_bank import SOLVER_SEED
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationLevel,
    frozen_population_task_ids,
    population_allocation,
)
from inequality_mechanisms.experiments.v4.population_budget_profile_roster import (
    PROFILE_MANIFEST,
    PROFILE_SLOT_NAMES,
    ProfileRoster,
    ProfileRosterError,
    load_profile_roster,
    ordered_cell_ids_sha256,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import CAMPAIGN_ID


@pytest.fixture(scope="module")
def roster() -> ProfileRoster:
    return load_profile_roster(CANONICAL_REPO_ROOT)


def test_approved_caps_and_diagnostic_only_identity(roster: ProfileRoster) -> None:
    manifest = roster.manifest
    slots = manifest["slots"]
    assert tuple(roster.slots) == PROFILE_SLOT_NAMES == ("a", "b1", "b2", "c", "d", "e")
    assert [slots[slot]["cpu_seconds"] for slot in PROFILE_SLOT_NAMES] == [
        6_000,
        18_000,
        18_000,
        15_000,
        5_000,
        2_800,
    ]
    assert manifest["caps"] == {
        "aggregate_cpu_seconds": 64_800,
        "retained_bytes": 3 * 1024**3,
        "combined_bytes": 6 * 1024**3,
        "max_rss_bytes": 4 * 1024**3,
        "max_ram_fraction": 0.5,
    }
    assert manifest["authorization"] == {
        "scope": "resource_profiling_only",
        "fine_calibration_admitted": False,
        "c4_admitted": False,
        "scientific_campaign_cells_added": 0,
    }
    assert roster.slots["e"] == ()
    assert (
        manifest["prior_observations"]["completed_fine_pair_charged_cpu_seconds"]
        == 18_674
    )
    assert (
        manifest["prior_observations"]["censored_fine_astar_cpu_seconds_lower_bound"]
        == 257.523927
    )

    calibration = population_allocation(roster.geometry).pairs_by_cohort["calibration"]
    for slot, phases in roster.slots.items():
        registered_root = f"results/v4_review/v4_7_fine_budget_profile_{slot}"
        assert slots[slot]["registered_root"] == registered_root
        records = slots[slot]["phases"]
        for phase, record in zip(phases, records, strict=True):
            assert record["ordered_cell_ids_sha256"] == ordered_cell_ids_sha256(
                phase.cells
            )
            assert all(cell.pair_id in calibration for cell in phase.cells)
            assert {cell.cohort for cell in phase.cells} == {"calibration"}
            assert {cell.seed for cell in phase.cells} == {SOLVER_SEED}
            assert {cell.campaign_id for cell in phase.cells} == {
                manifest["campaign_id"]
            }
            assert manifest["campaign_id"] != CAMPAIGN_ID
    all_ids = [
        cell.cell_id
        for phases in roster.slots.values()
        for phase in phases
        for cell in phase.cells
    ]
    assert len(all_ids) == len(set(all_ids)) == 7_596


def test_survey_fills_all_pair_grid_slots_in_frozen_order(
    roster: ProfileRoster,
) -> None:
    pairs = population_allocation(roster.geometry).pairs_by_cohort["calibration"]
    survey = roster.slots["a"]
    b_pairs = {roster.slots[tag][0].cells[0].pair_id for tag in ("b1", "b2")}
    c_pair = roster.slots["c"][0].cells[0].pair_id
    assert len(survey) == 13
    assert [(p.cells[0].level.planning_n, p.cells[0].pair_id) for p in survey] == [
        *((65, pair) for pair in pairs if pair != c_pair),
        *((129, pair) for pair in pairs if pair not in b_pairs),
    ]
    for phase in survey:
        assert not phase.replay
        assert phase.interrupt_after is None
        assert Counter(c.column_id for c in phase.cells) == {"planning": 24, "flow": 36}
        assert tuple(dict.fromkeys(c.task_id for c in phase.cells)) == (
            "neutral_003",
            "neutral_025",
            "application_006",
            "application_063",
        )


def test_archive_phases_and_exact_restart_boundary(roster: ProfileRoster) -> None:
    tasks = frozen_population_task_ids(roster.tasks)
    b1, b2, c = (roster.slots[tag][0] for tag in ("b1", "b2", "c"))
    for phase, prefix in zip((b1, b2), ("pair_020e911d", "pair_a0034893"), strict=True):
        assert phase.cells[0].pair_id.startswith(prefix)
        assert phase.cells[0].level == PopulationLevel(129, 32, 0.0025, 0.0025)
        assert tuple(dict.fromkeys(cell.task_id for cell in phase.cells)) == tasks
        assert Counter(cell.column_id for cell in phase.cells) == {
            "planning": 768,
            "flow": 1152,
        }
        assert phase.replay
    # Removing the diagnostic campaign name restores the prior sealed pair's roster.
    assert (
        ordered_cell_ids_sha256(
            tuple(replace(cell, campaign_id=CAMPAIGN_ID) for cell in b1.cells)
        )
        == "eb428f67c1f26c6a636b3d0fb526359add76f32f671b0a0a90afdc1cc6df8bcf"
    )

    assert c.cells[0].pair_id.startswith("pair_a15ec319")
    assert c.cells[0].level == PopulationLevel(65, 32, 0.01, 0.005)
    assert Counter(cell.column_id for cell in c.cells) == {
        "planning": 768,
        "tracking": 384,
        "force": 384,
        "flow": 1152,
    }
    assert tuple(dict.fromkeys(cell.task_id for cell in c.cells)) == tasks
    assert c.replay

    d1, d2 = roster.slots["d"]
    assert d1.interrupt_after == 64
    assert d2.interrupt_after is None
    assert [p["attempt_order"] for p in roster.manifest["slots"]["d"]["phases"]] == [
        ["primary", "resume", "fresh_replay"],
        ["primary", "fresh_replay"],
    ]
    for phase, prefix in zip((d1, d2), ("pair_727ba5f4", "pair_2276d867"), strict=True):
        assert phase.cells[0].pair_id.startswith(prefix)
        assert phase.cells[0].level == PopulationLevel(129, 32, 0.005, 0.0025)
        assert phase.replay
        assert Counter(cell.column_id for cell in phase.cells) == {
            "planning": 48,
            "tracking": 24,
            "flow": 72,
        }
        assert tuple(dict.fromkeys(cell.task_id for cell in phase.cells)) == (
            "neutral_000",
            "neutral_003",
            "neutral_025",
            "neutral_063",
            "application_000",
            "application_006",
            "application_025",
            "application_063",
        )


def test_manifest_rejects_changed_resume_schedule(
    roster: ProfileRoster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / PROFILE_MANIFEST.name
    monkeypatch.setattr(population_budget_profile_roster, "PROFILE_MANIFEST", path)
    monkeypatch.setattr(
        population_budget_profile_roster, "_build_profile_roster", lambda _: roster
    )
    changed = strict_json(roster.manifest).replace(
        '"interrupt_after": 64', '"interrupt_after": 65'
    )
    path.write_text(changed, encoding="utf-8")
    with pytest.raises(ProfileRosterError, match="manifest differs"):
        load_profile_roster(CANONICAL_REPO_ROOT)


def test_changed_frozen_evaluation_is_rejected_before_bank_loading(
    roster: ProfileRoster, tmp_path: Path
) -> None:
    original = tmp_path / PROFILE_MANIFEST
    original.parent.mkdir(parents=True)
    original.write_text(strict_json(roster.manifest), encoding="utf-8")
    evaluation = tmp_path / "configs/v4/integrated_evaluation_v1.json"
    evaluation.parent.mkdir(parents=True)
    evaluation.write_text("{}", encoding="utf-8")
    with pytest.raises(ProfileRosterError, match="frozen profiling input changed"):
        load_profile_roster(tmp_path)
