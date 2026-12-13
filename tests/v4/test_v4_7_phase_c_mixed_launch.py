from pathlib import Path

import pytest

from inequality_mechanisms.audits.v4_production_guard import (
    FreshGenerationPlan,
    ProductionIdentity,
    load_mission_registry,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_phase_b import (
    REGISTERED_ROOT as PHASE_B_ROOT,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.population_phase_c import (
    CAMPAIGN_ID,
    MANIFEST,
    REGISTERED_ROOT,
    REGISTRY,
    MixedDiagnosticError,
    MixedLaunch,
    _check_mixed_roster,
    settle_mixed_diagnostic,
)

ROOT = Path(__file__).resolve().parents[2]


def test_mixed_roster_and_destination_bind_the_separate_diagnostic() -> None:
    manifest = read_population_json(ROOT / MANIFEST)
    _check_mixed_roster(ROOT, manifest)
    registry = load_mission_registry(ROOT, mission_path=REGISTRY)
    assert registry.result_roots == (REGISTERED_ROOT,)
    assert PHASE_B_ROOT in {lock.path for lock in registry.locks}
    assert manifest["caps"]["aggregate_diagnostic_cpu_seconds"] == 3600
    manifest["ordered_cell_ids_sha256"] = "0" * 64
    with pytest.raises(MixedDiagnosticError, match="native mixed roster"):
        _check_mixed_roster(ROOT, manifest)


def test_mixed_censor_charges_cpu_and_counts_final_settlement(tmp_path: Path) -> None:
    root = tmp_path / "mixed_attempt"
    root.mkdir()
    evidence = root / "supervisor.jsonl"
    evidence.write_bytes(b'{"event":"retained_prefix"}\n')
    launch = MixedLaunch(
        FreshGenerationPlan(
            "diagnostic",
            REGISTERED_ROOT,
            root,
            ProductionIdentity("1" * 40, "2" * 64, "3" * 64, "4" * 64, CAMPAIGN_ID),
            (),
        ),
        {},
        {},
        {"remaining_cpu_seconds": 4000.5, "remaining_artifact_bytes": 2**30},
        PhaseBBudget(3600, 3440, 120, 2**25, 2**25, 2**26, 2**29),
    )
    report = settle_mixed_diagnostic(
        launch,
        {"status": "censored", "reason": "worker kernel CPU limit"},
        charged_cpu=62,
    )
    retained = evidence.stat().st_size + (root / "settlement.json").stat().st_size
    assert read_population_json(root / "settlement.json") == report
    assert report["diagnostic_retained_bytes"] == retained
    assert report["remaining_campaign_artifact_bytes"] == 2**30 - retained
    assert report["remaining_campaign_cpu_seconds"] == 3938.5
    assert report["mixed_pair_qualification"] == "incomplete"
    assert report["continuation_projection_status"] == "insufficient_profile"
