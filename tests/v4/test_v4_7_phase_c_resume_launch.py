from pathlib import Path

from inequality_mechanisms.audits.v4_production_guard import (
    FreshGenerationPlan,
    ProductionIdentity,
    load_mission_registry,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_phase_b import _effective_limits
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.population_phase_c_resume import (
    RETRY_MANIFEST,
    RETRY_REGISTRY,
    RETRY_ROOT,
    MixedResumeLaunch,
    _resume_ledger,
    settle_mixed_resume,
)

ROOT = Path(__file__).resolve().parents[2]
PACKET = Path("docs/software/planning/codex/V4_8_PHASE_B")


def test_resume_freezes_new_destination_and_preserves_parent_custody() -> None:
    manifest = read_population_json(
        ROOT / PACKET / "phase_c_mixed_resume_manifest.json"
    )
    registry = load_mission_registry(
        ROOT, mission_path=PACKET / "phase_c_mixed_resume_mission.json"
    )
    predecessor = manifest["predecessor"]
    assert {lock.path for lock in registry.locks}.issuperset(
        {
            predecessor["registered_root"],
            f"{PACKET}/verification/phase_c_mixed",
        }
    )
    assert registry.result_roots == (
        "results/v4_review/v4_7_fine_mixed_qualification_resume",
    )
    assert predecessor["cursor"] + predecessor["remaining_cells"] == 1920
    assert predecessor["files"] == 113


def test_resume_ceiling_preserves_both_campaign_reserves() -> None:
    manifest = read_population_json(
        ROOT / PACKET / "phase_c_mixed_resume_manifest.json"
    )
    prior = read_population_json(
        ROOT / PACKET / "verification/phase_c_mixed/ledger.json"
    )
    caps = manifest["caps"]
    budget = PhaseBBudget(
        **_effective_limits(
            caps,
            {
                "remaining_cpu_seconds": prior["remaining_campaign_cpu_seconds"],
                "remaining_artifact_bytes": prior["remaining_campaign_artifact_bytes"],
            },
            startup_child_cpu_seconds=5.25,
        ),
        termination_margin_seconds=caps["cpu_termination_margin_seconds"],
        parent_retained_bytes=caps["parent_retained_bytes"],
    )
    assert budget.aggregate_cpu_seconds == 16000
    assert budget.worker_cpu_seconds + 6 + budget.supervisor_cpu_seconds == 15940
    assert budget.aggregate_cpu_seconds < prior["remaining_cpu_seconds_after_reserves"]
    assert budget.combined_bytes <= prior["remaining_campaign_artifact_bytes"]


def test_resume_settlement_debits_only_incremental_cpu(tmp_path: Path) -> None:
    destination = tmp_path / "derived_checkpoint"
    destination.mkdir()
    child = destination / "historical_prefix_receipt.json"
    child.write_bytes(b"{}\n")
    launch = MixedResumeLaunch(
        FreshGenerationPlan(
            "test",
            "results/v4_review/v4_7_fine_mixed_qualification_resume",
            destination,
            ProductionIdentity("b" * 40, "c" * 64, "d" * 64, "e" * 64, "diagnostic"),
            (),
        ),
        {"predecessor": {"cursor": 795}},
        tmp_path / "original_checkpoint",
        {"source_revision": "a" * 40, "execution_digest": "f" * 64},
        {},
        {},
        {"remaining_cpu_seconds": 23644.314392, "remaining_artifact_bytes": 3952286970},
        PhaseBBudget(16000, 15140, 800, 2**27, 2**28, 2**29, 2**30, 60),
    )
    receipt = settle_mixed_resume(launch, {"status": "censored"}, charged_cpu=430)
    retained = child.stat().st_size + (destination / "settlement.json").stat().st_size
    assert receipt["historical_source_revision"] == "a" * 40
    assert receipt["remaining_campaign_cpu_seconds"] == 23214.314392
    assert receipt["remaining_campaign_artifact_bytes"] == 3952286970 - retained
    assert receipt["mixed_pair_qualification"] == "incomplete"


def test_retry_locks_censored_generation_and_reconciles_incremental_cost() -> None:
    manifest = read_population_json(ROOT / RETRY_MANIFEST)
    registry = load_mission_registry(ROOT, mission_path=RETRY_REGISTRY)
    predecessor = manifest["predecessor"]
    assert registry.result_roots == (RETRY_ROOT,)
    assert {lock.path for lock in registry.locks} >= {
        predecessor["registered_root"],
        f"{PACKET}/verification/phase_c_mixed_resume",
    }
    assert predecessor["cursor"] + predecessor["remaining_cells"] == 1920
    assert predecessor["remaining_cells"] == 765
    parent = ROOT / predecessor["registered_root"]
    launch = read_population_json(parent / "launch.json")
    settlement = read_population_json(parent / "settlement.json")
    ledger = read_population_json(
        ROOT / PACKET / "verification/phase_c_mixed_resume/ledger.json"
    )
    prior = launch["reconciled_prior_ledger"]
    reconciled = _resume_ledger(prior, launch, settlement, ledger, manifest)
    assert (
        reconciled["total_charged_cpu_seconds"] - prior["total_charged_cpu_seconds"]
        == 2199
    )
    assert reconciled["remaining_cpu_seconds"] == 21445.314392
    assert reconciled["remaining_artifact_bytes"] == 3616839995
    assert reconciled["reserved_independent_replay_cpu_seconds"] == 6200
    assert reconciled["reserved_closeout_cpu_seconds"] == 925
    limits = _effective_limits(
        manifest["caps"], reconciled, startup_child_cpu_seconds=7.25
    )
    assert limits["aggregate_cpu_seconds"] == 14000
    assert limits["worker_cpu_seconds"] == 13132
    assert limits["combined_bytes"] <= reconciled["remaining_artifact_bytes"]
