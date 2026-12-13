import json
import sys
from copy import deepcopy
from dataclasses import asdict, replace
from hashlib import file_digest
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import pytest

from inequality_mechanisms.experiments.v4 import population_campaign as campaign
from inequality_mechanisms.experiments.v4 import population_campaign_runtime as runtime
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    ARTIFACT_BUDGET_BYTES,
    CPU_BUDGET_SECONDS,
    PopulationLevel,
    PopulationMatrixError,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    PopulationPhase,
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    ENVIRONMENT_SCHEMA,
    PRODUCTION_CACHE_REGIME,
    PRODUCTION_ENVIRONMENT_SCHEMA,
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)
from inequality_mechanisms.experiments.v4.population_resource_projection import (
    PROFILE_INPUT_SCHEMA,
    ResourceCosts,
    ResourceObservation,
    ResourceProfile,
    parse_resource_profiles,
    project_population_work,
    resource_work,
)

MIDDLE = PopulationLevel(65, 32, 0.005, 0.005)
FINE = PopulationLevel(129, 32, 0.0025, 0.0025)
PHASE = PopulationPhase("middle", "calibration", "middle", MIDDLE, ("planning", "flow"))
FINE_PHASE = replace(PHASE, phase_id="fine", resolution_id="fine", level=FINE)
DISPATCH_EXTENSIONS = {
    "numpy_matmul": "numpy._core._multiarray_umath",
    "numpy_linalg": "numpy.linalg._umath_linalg",
    "scipy_blas": "scipy.linalg._fblas",
    "scipy_lapack": "scipy.linalg._flapack",
}


def _identity(*, workers=1):
    library = {
        "library": "synthetic_blas",
        "sha256": "c" * 64,
        "user_api": "blas",
        "internal_api": "openblas",
        "version": "1.2",
        "num_threads": 1,
    }
    env = {
        "schema_version": PRODUCTION_ENVIRONMENT_SCHEMA,
        "python": "synthetic-python",
        "python_implementation": "CPython",
        "platform": "synthetic-darwin",
        "packages": {"numpy": "1", "scipy": "1"},
        "storage": {
            "host": "synthetic-host",
            "layout": "campaign_local_archives_and_scratch",
            "volume_uuid": "f" * 32,
            "allocation_block_bytes": 4096,
            "io_block_bytes": 1048576,
            "mount_flags": 0,
        },
        "processor": {
            "architecture": "arm64",
            "model": "synthetic-processor",
            "active_logical_cpus": 4,
            "installed_logical_cpus": 4,
            "physical_cores": 4,
            "physical_memory_bytes": 8192,
            "capacity_source": "darwin_sysctl",
        },
        "numerical_runtime": {
            "pools": [library],
            "dispatch": {
                key: [
                    {
                        "library": library["library"],
                        "inspected_blas_sha256": library["sha256"],
                    }
                ]
                for key in DISPATCH_EXTENSIONS
            },
            "extension_sha256": dict.fromkeys(DISPATCH_EXTENSIONS, "d" * 64),
        },
    }
    return resource_execution_identity(
        env,
        source_revision="a" * 40,
        design_digest="b" * 64,
        workers=workers,
        cache_regime=PRODUCTION_CACHE_REGIME,
    )


def _workload(phase):
    return project_population_work(
        (phase,),
        execution_digest=population_digest(_identity()),
        execution_identity=_identity(),
        profiles=(),
        spent_cpu_seconds=0,
        retained_bytes=0,
        spent_peak_rss_bytes=0,
        available_ram_bytes=1_000_000,
    )["workload"]


def _profiles(phase, costs, *, workers=1):
    identity = _identity(workers=workers)
    return tuple(
        ResourceProfile(
            resource_work(
                column=row["work"]["column"],
                policy=row["work"]["policy"],
                cohort=phase.cohort,
                level=phase.level,
                execution_digest=population_digest(identity),
                phase_columns=phase.columns,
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
            execution_identity=identity,
        )
        for row in _workload(phase)
    )


def _project(phases, profiles=(), **overrides):
    return project_population_work(
        phases,
        **{
            "execution_digest": population_digest(_identity()),
            "execution_identity": _identity(),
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
    two_identity = _identity(workers=2)
    two_profiles = (
        *_profiles(PHASE, middle, workers=2),
        *_profiles(FINE_PHASE, fine, workers=2),
    )
    two = _project(
        (PHASE, FINE_PHASE),
        two_profiles,
        workers=2,
        execution_digest=population_digest(two_identity),
        execution_identity=two_identity,
    )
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
            row["profile_gap"]
            in {"no_exact_profile", "unverified_future_execution_identity"}
            for row in result["workload"]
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


def test_campaign_projection_uses_its_environment_and_ledger(tmp_path):
    budgets = SimpleNamespace(cpu_seconds=20, artifact_bytes=100, peak_rss_bytes=200)
    fixture = SimpleNamespace(
        root=tmp_path,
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


@pytest.mark.parametrize(
    "change",
    [
        "threads",
        "processor",
        "capacity",
        "workers",
        "cache",
        "source",
        "design",
        "backend",
        "dispatcher_build",
    ],
)
def test_machine_specific_bounds_require_same_verified_execution(change):
    profiles = _profiles(PHASE, ResourceCosts(1, 0, 0, 0, 1, 1, 1))
    target = _identity()
    env = target["environment"]
    if change == "threads":
        env["numerical_runtime"]["pools"][0]["num_threads"] = 2
    elif change == "processor":
        env["processor"]["model"] = "another processor"
    elif change == "capacity":
        env["processor"]["active_logical_cpus"] = 2
    elif change == "workers":
        target["workers"] = 2
    elif change == "cache":
        target["cache_regime"] = "new_evaluator_per_cell"
    elif change == "source":
        target["source_revision"] = "0" * 40
    elif change == "design":
        target["design_digest"] = "d" * 64
    elif change == "backend":
        env["numerical_runtime"]["pools"][0]["version"] = "another backend version"
    else:
        # A different extension build can retain the same version and BLAS.
        env["numerical_runtime"]["extension_sha256"]["scipy_lapack"] = "e" * 64
    result = _project(
        (PHASE,),
        profiles,
        workers=target["workers"],
        execution_digest=population_digest(target),
        execution_identity=target,
    )
    assert result["resource_projection_status"] == "insufficient_profile"
    assert result["execution_identity_issues"] == []
    assert not any(p["matches_future_work"] for p in result["measured_profiles"])


def test_legacy_unknown_and_partial_records_do_not_qualify_even_when_digests_match():
    costs = ResourceCosts(1, 0, 0, 0, 1, 1, 1)
    profiles = _profiles(PHASE, costs)
    matching = _project((PHASE,), profiles)
    assert matching["resource_projection_status"] == "within_envelope"
    unrecorded = [replace(p, execution_identity=None) for p in profiles]
    mismatched = [replace(p, execution_identity=_identity(workers=2)) for p in profiles]
    for records in (unrecorded, mismatched):
        result = _project((PHASE,), records)
        assert {row["profile_gap"] for row in result["workload"]} == {
            "unverified_profile_execution_identity"
        }
        assert result["projected_total_cpu_seconds"] is None
    # A partially observed dispatcher (e.g. SciPy Accelerate alongside NumPy OpenBLAS)
    # cannot inherit the visible pool's limits.
    partial = _identity()
    partial["environment"]["numerical_runtime"]["dispatch"]["scipy_lapack"] = [
        {"library": "uncounted", "inspected_blas_sha256": None}
    ]
    missing_extension = _identity()
    del missing_extension["environment"]["numerical_runtime"]["extension_sha256"][
        "scipy_blas"
    ]
    archived = _identity()
    archived["environment"]["schema_version"] = "v4.8.population_environment.v2"
    del archived["environment"]["numerical_runtime"]["extension_sha256"]
    assert execution_identity_issues(archived, workers=1, allow_archived_v2=True) == []
    old = _identity()
    old["environment"] = {"schema_version": "v4.7.population_environment.v1"}
    for target in (partial, missing_extension, archived, old):
        digest = population_digest(target)
        records = [
            replace(
                p,
                execution_identity=deepcopy(target),
                work=replace(p.work, execution_digest=digest),
            )
            for p in profiles
        ]
        result = _project(
            (PHASE,), records, execution_digest=digest, execution_identity=target
        )
        assert {row["profile_gap"] for row in result["workload"]} == {
            "unverified_future_execution_identity"
        }
        assert result["resource_projection_status"] == "insufficient_profile"
    # Different phase setup can require building a planning lattice for a flow cell.
    other_shared_grid = replace(PHASE, level=replace(PHASE.level, planning_n=129))
    changed_grid = _project((other_shared_grid,), profiles)
    assert all(
        row["profile_gap"] == "no_exact_profile" for row in changed_grid["workload"]
    )
    only_flow = replace(PHASE, columns=("flow",))
    assert (
        _project((only_flow,), profiles)["resource_projection_status"]
        == "insufficient_profile"
    )


def test_captures_actual_runtime_thread_limits_and_uninspectable_dispatchers():
    from threadpoolctl import threadpool_info, threadpool_limits

    # The limit is changed in-process, without editing any environment variables.
    # On a runtime with no observable BLAS, incomplete inspection must fail closed.
    before = capture_population_environment()
    dispatch = before["numerical_runtime"]["extension_sha256"]
    assert set(dispatch) == set(DISPATCH_EXTENSIONS)
    for key, name in DISPATCH_EXTENSIONS.items():
        with open(import_module(name).__file__, "rb") as extension:
            assert dispatch[key] == file_digest(extension, "sha256").hexdigest()
    if not any(pool["user_api"] == "blas" for pool in threadpool_info()):
        identity = {**_identity(), "environment": before}
        assert execution_identity_issues(identity, workers=1)
        return
    snapshots = []
    for limit in (1, 2):
        with threadpool_limits(limits=limit, user_api="blas"):
            env = capture_population_environment()
            actual = sorted(
                p["num_threads"] for p in threadpool_info() if p["user_api"] == "blas"
            )
            recorded = sorted(
                p["num_threads"]
                for p in env["numerical_runtime"]["pools"]
                if p["user_api"] == "blas"
            )
            assert actual == recorded
            assert limit in recorded
            snapshots.append(population_digest(env))
    assert snapshots[0] != snapshots[1]


def test_campaign_rechecks_live_runtime_even_with_a_matching_locked_profile(
    monkeypatch,
    tmp_path,
):
    identity = _identity()
    locked = identity["environment"]
    fixture = SimpleNamespace(
        root=tmp_path,
        environment=locked,
        source_revision=identity["source_revision"],
        design_digest=identity["design_digest"],
        design={"workers": 1},
        ram_capacity_bytes=1_000_000,
    )
    profiles = _profiles(PHASE, ResourceCosts(1, 0, 0, 0, 1, 1, 1))
    budget = SimpleNamespace(cpu_seconds=100, artifact_bytes=1000, peak_rss_bytes=128)

    def same_storage(root):
        assert root == fixture.root
        return deepcopy(locked)

    monkeypatch.setattr(campaign, "_environment", same_storage)
    assert (
        campaign._design_projection(
            fixture, budget, (PHASE,), resource_profiles=profiles
        )["resource_projection_status"]
        == "within_envelope"
    )
    changed = deepcopy(locked)
    changed["numerical_runtime"]["pools"][0]["num_threads"] = 2
    relocated = deepcopy(locked)
    relocated["storage"]["volume_uuid"] = "1" * 32
    for environment in (changed, relocated):
        monkeypatch.setattr(campaign, "_environment", lambda _root: environment)
        rejected = campaign._design_projection(
            fixture, budget, (PHASE,), resource_profiles=profiles
        )
        assert rejected["resource_projection_status"] == "insufficient_profile"
        assert "execution_digest_mismatch" in rejected["execution_identity_issues"]
        assert rejected["projected_total_cpu_seconds"] is None


def test_native_storage_probe_reads_fresh_parent_without_creating_directories(tmp_path):
    fresh = tmp_path / "fresh" / "campaign"
    environment = capture_population_environment(archive_root=fresh)
    assert not fresh.parent.exists()
    assert environment["schema_version"] == PRODUCTION_ENVIRONMENT_SCHEMA
    if sys.platform != "darwin" or not environment["storage"]:
        assert "unverified_archive_storage" in execution_identity_issues(
            {**_identity(), "environment": environment}, workers=1
        )
        return
    scratch = fresh / "phases" / "trial" / ".phase_runtime"
    scratch.mkdir(parents=True)
    (scratch / "written").write_bytes(b"readback")
    assert (
        capture_population_environment(archive_root=fresh)["storage"]
        == (environment["storage"])
    )
    scratch_alias = fresh / "phases" / "trial" / "pairs"
    scratch_alias.symlink_to(tmp_path, target_is_directory=True)
    assert capture_population_environment(archive_root=fresh)["storage"] is None


def _profile_document(profiles):
    payload = {
        "schema_version": PROFILE_INPUT_SCHEMA,
        "profiles": [
            {**asdict(profile), "work": profile.work.to_dict()} for profile in profiles
        ],
    }
    # Sorted JSON exercises reconstruction of canonical numerical input ordering.
    return json.loads(json.dumps(payload, sort_keys=True))


def test_profile_document_round_trips_into_the_exact_work_admission_gate():
    profiles = _profiles(FINE_PHASE, ResourceCosts(1, 0, 0, 0, 10, 0, 10))
    parsed = parse_resource_profiles(_profile_document(profiles))
    assert parsed == profiles
    assert (
        _project((FINE_PHASE,), parsed)["resource_projection_status"]
        == "within_envelope"
    )
    assert (
        _project((PHASE,), parsed)["resource_projection_status"]
        == "insufficient_profile"
    )


def test_archived_runtime_shape_cannot_supply_a_prospective_storage_bound():
    profiles = _profiles(FINE_PHASE, ResourceCosts(1, 0, 0, 0, 10, 0, 10))
    historical = _identity()
    historical["environment"]["schema_version"] = ENVIRONMENT_SCHEMA
    historical["environment"].pop("storage")
    assert execution_identity_issues(historical, workers=1) == []
    assert execution_identity_issues(historical, workers=1, require_storage=True) == [
        "unverified_archive_storage"
    ]
    digest = population_digest(historical)
    stale = tuple(
        replace(
            profile,
            work=replace(profile.work, execution_digest=digest),
            execution_identity=historical,
        )
        for profile in profiles
    )
    with pytest.raises(
        PopulationMatrixError, match="resource profile execution identity"
    ):
        parse_resource_profiles(_profile_document(stale))
    rejected = _project(
        (FINE_PHASE,), stale, execution_digest=digest, execution_identity=historical
    )
    assert rejected["execution_identity_issues"] == ["unverified_archive_storage"]
    assert rejected["resource_projection_status"] == "insufficient_profile"
    historical_readback = _project(
        (FINE_PHASE,), execution_digest=digest, execution_identity=historical
    )
    assert historical_readback["execution_identity_issues"] == []
    assert historical_readback["resource_projection_status"] == "insufficient_profile"


@pytest.mark.parametrize(
    "change,reason",
    [
        ("schema", "nonempty resource profile list"),
        ("legacy_identity", "execution identity"),
        ("digest", "execution identity"),
        ("phase_columns", "phase columns"),
        ("escaped_number", "numerical input"),
        ("bound_type", "finite and nonnegative"),
        ("extra_field", "entry fields"),
        ("duplicate_work", "duplicate resource profiles"),
    ],
)
def test_profile_input_rejects_malformed_or_unverified_measurements(change, reason):
    profiles = _profiles(FINE_PHASE, ResourceCosts(1, 0, 0, 0, 10, 0, 10))
    payload = _profile_document(profiles)
    row = payload["profiles"][0]
    if change == "schema":
        payload["schema_version"] = "v4.7.population_resource_projection.v2"
    elif change == "legacy_identity":
        row["execution_identity"]["environment"]["schema_version"] = (
            "v4.8.population_environment.v2"
        )
        row["work"]["execution_digest"] = population_digest(row["execution_identity"])
    elif change == "digest":
        row["work"]["execution_digest"] = "9" * 64
    elif change == "phase_columns":
        row["work"]["phase_columns"].reverse()
    elif change == "escaped_number":
        row["work"]["numerical_inputs"]["grid_n"] = True
    elif change == "bound_type":
        row["bound"]["generation_cpu_seconds"] = "1"
    elif change == "extra_field":
        row["certified"] = True
    elif change == "duplicate_work":
        payload["profiles"].append(deepcopy(row))
    with pytest.raises(PopulationMatrixError, match=reason):
        parse_resource_profiles(payload)


def test_cli_wires_resource_profiles_only_to_execution(tmp_path, monkeypatch, capsys):
    from scripts import generate_v4_7_paired_population as cli

    profiles = _profiles(FINE_PHASE, ResourceCosts(1, 0, 0, 0, 10, 0, 10))
    profile_path = tmp_path / "resource_profiles.json"
    profile_path.write_text(json.dumps(_profile_document(profiles)))
    opened = []
    campaign_handle = object()
    monkeypatch.setattr(
        cli,
        "open_population_campaign",
        lambda _root, **kwargs: opened.append(kwargs) or campaign_handle,
    )
    monkeypatch.setattr(cli.signal, "signal", lambda *_args: None)

    def run_campaign(handle, **kwargs):
        assert handle is campaign_handle
        assert kwargs["resource_profiles"] == profiles
        return {"status": "incomplete_execution"}

    monkeypatch.setattr(cli, "run_population_campaign", run_campaign)
    for mode in ("--verify", "--verify-calibration"):
        monkeypatch.setattr(
            "sys.argv", ["campaign", mode, "--resource-profiles", str(profile_path)]
        )
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 2
        assert (
            "--resource-profiles requires --generate or --resume"
            in capsys.readouterr().err
        )
    assert opened == []
    monkeypatch.setattr(
        "sys.argv", ["campaign", "--resume", "--resource-profiles", str(profile_path)]
    )
    assert cli.main() == 2
    assert opened == [
        {
            "resume": True,
            "geometry_cpu_seconds": None,
            "read_only": False,
            "resource_profiles": profiles,
        }
    ]


def test_cli_rejects_duplicate_json_before_opening_campaign(
    tmp_path, monkeypatch, capsys
):
    from scripts import generate_v4_7_paired_population as cli

    profile_path = tmp_path / "resource_profiles.json"
    profile_path.write_text('{"profiles": [], "profiles": []}')
    monkeypatch.setattr(
        "sys.argv", ["campaign", "--resume", "--resource-profiles", str(profile_path)]
    )
    monkeypatch.setattr(
        cli,
        "open_population_campaign",
        lambda *_a, **_kw: pytest.fail("opened a campaign"),
    )
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    assert "duplicate JSON key" in capsys.readouterr().err


def test_stale_profile_rejected_before_creating_a_fresh_campaign(
    tmp_path: Path, monkeypatch
):
    profiles = _profiles(FINE_PHASE, ResourceCosts(1, 0, 0, 0, 10, 0, 10))
    design = {"workers": 1, "max_cpu_seconds": CPU_BUDGET_SECONDS}
    monkeypatch.setattr(
        runtime,
        "read_population_json",
        lambda _path: {"stages": {"V4.6": {"state": "internally_complete"}}},
    )
    monkeypatch.setattr(
        runtime, "load_integrated_task_bank", lambda _repo: {"sha256": "tasks"}
    )
    monkeypatch.setattr(
        runtime, "load_population_geometry_bank", lambda _repo: {"sha256": "geometry"}
    )
    monkeypatch.setattr(runtime, "load_integrated_evaluation", lambda _repo: {})
    monkeypatch.setattr(runtime, "population_campaign_design", lambda **_kwargs: design)
    monkeypatch.setattr(
        runtime, "_environment", lambda _root: _identity()["environment"]
    )
    monkeypatch.setattr(runtime, "_capacity_bytes", lambda: 8192)
    monkeypatch.setattr(
        runtime,
        "preflight_fresh_generation",
        lambda _repo, **_kwargs: SimpleNamespace(
            identity=SimpleNamespace(source_revision="f" * 40)
        ),
    )
    monkeypatch.setattr(
        runtime,
        "_retained_attempt_charge",
        lambda *_args: pytest.fail("created campaign before rejecting stale input"),
    )
    with pytest.raises(
        runtime.PopulationCampaignError, match="execution identity differs"
    ):
        runtime.open_population_campaign(
            tmp_path, resume=False, geometry_cpu_seconds=0.0, resource_profiles=profiles
        )
    assert not (tmp_path / runtime.POPULATION_RESULT_ROOT).exists()
