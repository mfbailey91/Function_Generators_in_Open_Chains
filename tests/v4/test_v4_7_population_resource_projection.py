from dataclasses import replace
from types import SimpleNamespace

import pytest

from inequality_mechanisms.experiments.v4 import population_campaign as campaign
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    ARTIFACT_BUDGET_BYTES,
    CPU_BUDGET_SECONDS,
    PopulationLevel,
    PopulationMatrixError,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    PopulationPhase,
)
from inequality_mechanisms.experiments.v4.population_resource_projection import (
    ResourceCosts,
    ResourceObservation,
    ResourceProfile,
    project_population_work,
    resource_work,
)

MIDDLE = PopulationLevel(65, 32, 0.005, 0.005)
FINE = PopulationLevel(129, 32, 0.0025, 0.0025)
PHASE = PopulationPhase("middle", "calibration", "middle", MIDDLE, ("planning", "flow"))
FINE_PHASE = replace(PHASE, phase_id="fine", resolution_id="fine", level=FINE)


def _workload(phase):
    return project_population_work(
        (phase,),
        execution_digest="synthetic",
        profiles=(),
        spent_cpu_seconds=0,
        retained_bytes=0,
        spent_peak_rss_bytes=0,
        available_ram_bytes=1_000_000,
    )["workload"]


def _profiles(phase, costs):
    return tuple(
        ResourceProfile(
            resource_work(
                column=row["work"]["column"],
                policy=row["work"]["policy"],
                cohort=phase.cohort,
                level=phase.level,
                execution_digest="synthetic",
            ),
            (
                ResourceObservation(
                    f"{phase.phase_id}/{row['work']['policy']}",
                    "completed",
                    costs.cpu_seconds,
                    costs,
                ),
            ),
            bound=costs,
            bound_evidence="synthetic declared bound",
        )
        for row in _workload(phase)
    )


def _project(phases, profiles=(), **overrides):
    return project_population_work(
        phases,
        **{
            "execution_digest": "synthetic",
            "profiles": profiles,
            "spent_cpu_seconds": 100,
            "retained_bytes": 1000,
            "spent_peak_rss_bytes": 128,
            "available_ram_bytes": 1_000_000,
            **overrides,
        },
    )


def test_projection_keys_equal_counts_by_resolution_and_charges_components_once():
    middle = ResourceCosts(0.5, 0.1, 0.2, 0.3, 3, 4, 256)
    fine = ResourceCosts(1.5, 0.4, 0.3, 0.2, 8, 7, 512)
    profiles = (*_profiles(PHASE, middle), *_profiles(FINE_PHASE, fine))
    m = _project((PHASE,), profiles)
    f = _project((FINE_PHASE,), profiles)
    combined = _project((PHASE, FINE_PHASE), profiles)
    assert m["n_cells_remaining"] == f["n_cells_remaining"] == 15360
    assert combined["resource_projection_status"] == "within_envelope"
    assert combined["qualified_future_cpu_components"] == pytest.approx(
        {
            "generation_cpu_seconds": 15360 * 2,
            "scientific_validation_cpu_seconds": 15360 * 0.5,
            "independent_replay_cpu_seconds": 15360 * 0.5,
            "shared_overhead_cpu_seconds": 15360 * 0.5,
        }
    )
    assert combined["projected_total_cpu_seconds"] == pytest.approx(100 + 15360 * 3.5)
    assert combined["projected_total_artifact_bytes"] == 1000 + 15360 * 11
    assert {
        (row["work"]["column"], next(iter(row["work_indicators"].values())))
        for row in combined["workload"]
    } == {("planning", 4225), ("planning", 16641), ("flow", 4000), ("flow", 8000)}
    assert f["projected_total_cpu_seconds"] > m["projected_total_cpu_seconds"]
    two = _project((PHASE, FINE_PHASE), profiles, workers=2)
    for field in ("projected_total_cpu_seconds", "projected_total_artifact_bytes"):
        assert two[field] == combined[field]
    assert (
        two["projected_peak_artifact_bytes"]
        == combined["projected_peak_artifact_bytes"] + 7
    )
    assert two["projected_worker_rss_bytes"] == 1024


def test_missing_fine_or_environment_never_qualifies():
    profiles = _profiles(PHASE, ResourceCosts(1, 0, 0, 0, 10, 0, 10))
    for phases, kwargs in [
        ((PHASE, FINE_PHASE), {}),
        ((PHASE,), {"execution_digest": "different machine"}),
    ]:
        result = _project(phases, profiles, **kwargs)
        assert result["resource_projection_status"] == "insufficient_profile"
        assert result["projected_total_cpu_seconds"] is None
        assert any(
            row["profile_gap"] == "no_exact_profile" for row in result["workload"]
        )
        assert result["limits_satisfied"]["cpu_seconds"] is None
        with pytest.raises(
            campaign.IncompletePopulationCampaign, match="insufficient_profile"
        ):
            campaign._require_projection(result)


def test_zero_work_and_already_spent_resources_have_defined_disposition():
    result = _project(())
    assert result["resource_projection_status"] == "within_envelope"
    assert result["projected_total_cpu_seconds"] == 100
    assert result["projected_peak_artifact_bytes"] == 1000
    result = _project((), spent_cpu_seconds=CPU_BUDGET_SECONDS)
    assert result["resource_projection_status"] == "exceeds_envelope"
    assert result["limits_satisfied"]["cpu_seconds"] is False
    result = _project((PHASE,), retained_bytes=ARTIFACT_BUDGET_BYTES + 1)
    assert result["resource_projection_status"] == "exceeds_envelope"
    assert result["limits_satisfied"]["artifact_bytes"] is False


def test_force_depends_on_policy_and_environment_but_has_no_numerical_ladder():
    args = dict(
        column="force",
        policy="unit_task_direction",
        cohort="calibration",
        execution_digest="synthetic",
    )
    assert resource_work(level=MIDDLE, **args) == resource_work(level=FINE, **args)
    assert resource_work(level=MIDDLE, **args).numerical_inputs == ()


def test_expensive_censor_is_charged_and_cannot_be_replaced_by_cheap_mean():
    costs = ResourceCosts(1, 0, 0, 0, 10, 0, 10)
    profiles = _profiles(FINE_PHASE, costs)
    sample = profiles[0]
    censored = ResourceObservation("stopped-in-generation", "censored", 80)
    with pytest.raises(PopulationMatrixError, match="below an observed cost"):
        replace(sample, observations=(*sample.observations, censored))
    sample = replace(
        sample,
        observations=(*sample.observations, censored),
        bound=None,
        bound_evidence=None,
    )
    result = _project((FINE_PHASE,), (sample, *profiles[1:]))
    assert result["resource_projection_status"] == "insufficient_profile"
    assert result["spent_cpu_seconds"] == 100
    assert result["observation_cpu_already_in_spent_ledger"] == 85
    (profile,) = [
        row for row in result["measured_profiles"] if len(row["observations"]) == 2
    ]
    assert profile["observations"][-1]["charged_cpu_seconds"] == 80
    assert profile["observations"][-1]["costs"] is None
    assert (
        result["workload"][0]["profile_gap"]
        == "censored_work_has_no_independent_completion_bound"
    )
    with pytest.raises(PopulationMatrixError, match="missing from the spent ledger"):
        _project((FINE_PHASE,), (sample, *profiles[1:]), spent_cpu_seconds=84)


def test_peak_temporary_storage_gates_even_when_retained_fits():
    costs = ResourceCosts(0.1, 0, 0, 0, 1, 200, 100)
    result = _project(
        (PHASE,), _profiles(PHASE, costs), retained_bytes=ARTIFACT_BUDGET_BYTES - 15361
    )
    assert result["resource_projection_status"] == "exceeds_envelope"
    assert result["limits_satisfied"]["artifact_bytes"] is True
    assert result["limits_satisfied"]["peak_artifact_bytes"] is False


def test_campaign_projection_uses_its_environment_and_ledger():
    budgets = SimpleNamespace(cpu_seconds=20, artifact_bytes=100, peak_rss_bytes=200)
    fixture = SimpleNamespace(
        environment={"source": "test"},
        source_revision="abc",
        design_digest="def",
        design={"workers": 1},
        ram_capacity_bytes=10_000,
    )
    middle = campaign._design_projection(fixture, budgets, (PHASE,))
    fine = campaign._design_projection(fixture, budgets, (FINE_PHASE,))
    assert middle["spent_cpu_seconds"] == fine["spent_cpu_seconds"] == 20
    assert middle["n_cells_remaining"] == fine["n_cells_remaining"]
    assert middle["workload"] != fine["workload"]
    assert (
        middle["resource_projection_status"]
        == fine["resource_projection_status"]
        == "insufficient_profile"
    )


def test_profile_from_a_different_retention_representation_cannot_qualify():
    costs = ResourceCosts(1, 0.1, 0.1, 0.1, 10, 1, 128)
    diagnostics = tuple(
        replace(profile, work=replace(profile.work, representation="in_memory"))
        for profile in _profiles(FINE_PHASE, costs)
    )
    result = _project((FINE_PHASE,), diagnostics)
    assert result["resource_projection_status"] == "insufficient_profile"
    assert all(not row["matches_future_work"] for row in result["measured_profiles"])
    assert {row["profile_gap"] for row in result["workload"]} == {"no_exact_profile"}


def test_missing_profile_stops_new_fine_generation(monkeypatch, tmp_path):
    manifest_attempts = []
    fixture = SimpleNamespace(
        root=tmp_path,
        phase_directory=lambda phase: tmp_path / phase.phase_id,
        environment={"source": "test"},
        source_revision="source",
        design_digest="design",
        design={"workers": 1, "calibrated_edge_n_samples": 32},
        ram_capacity_bytes=10_000,
    )
    budget = SimpleNamespace(
        cpu_seconds=20,
        artifact_bytes=100,
        peak_rss_bytes=200,
        run_id="test",
        should_stop=lambda: False,
    )

    def execute(_campaign, phase, **_kwargs):
        manifest_attempts.append(phase.phase_id)

    monkeypatch.setattr(campaign, "_execute_phase", execute)
    monkeypatch.setattr(
        campaign, "phase_calibration_observations", lambda *_a, **_kw: ()
    )
    monkeypatch.setattr(
        campaign, "compare_calibration_observations", lambda *_a, **_kw: {}
    )
    monkeypatch.setattr(campaign, "fine_calibration_columns", lambda *_a: ("flow",))
    with pytest.raises(
        campaign.IncompletePopulationCampaign,
        match="resource_projection_insufficient_profile",
    ):
        campaign._calibrate(fixture, budget, lambda _data: None, ())
    assert manifest_attempts == ["calibration_0", "calibration_1"]
    assert (tmp_path / "fine_calibration_resource_projection_test.json").is_file()
