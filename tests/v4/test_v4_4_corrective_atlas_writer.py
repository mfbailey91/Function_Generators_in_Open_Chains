"""Source-only acceptance for the fresh V4.4 corrective atlas writer."""

from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.audits import v4_4_atlas_artifact as atlas_audit
from inequality_mechanisms.audits import v4_production_guard as guard
from inequality_mechanisms.audits.v4_4_artifact import V4_4ArtifactError
from inequality_mechanisms.audits.v4_4_atlas_artifact import (
    CORRECTIVE_ATLAS_CONFIG_SCHEMA,
    CORRECTIVE_ATLAS_OUTPUT_REL,
    CORRECTIVE_ATLAS_PACKAGE,
)
from inequality_mechanisms.experiments.v4 import (
    intrinsic_velocity_atlas_corrective as corrective,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)

ROOT = "results/v4_review/v4_4_velocity_atlas_corrective"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n")


@pytest.fixture
def corrective_mission_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "mission")
    _git(repo, "config", "user.name", "Corrective Guard Test")
    _git(repo, "config", "user.email", "corrective@example.invalid")
    protected = repo / "results/v4_review/frozen_predecessor"
    protected.mkdir(parents=True)
    (protected / "manifest.json").write_text('{"frozen": true}\n')
    contract = repo / "configs/v4/frozen_contract.json"
    contract.parent.mkdir(parents=True)
    contract.write_text('{"contract": 1}\n')
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "baseline")
    base = _git(repo, "rev-parse", "HEAD")
    mission = {
        "schema_version": 1,
        "mission_id": "corrective_writer_test",
        "branch": "mission",
        "base_commit": base,
        "protected_roots": [
            {
                "path": "results/v4_review/frozen_predecessor",
                "baseline_git_tree": _git(
                    repo,
                    "rev-parse",
                    f"{base}:results/v4_review/frozen_predecessor",
                ),
            }
        ],
        "frozen_contracts": [
            {
                "path": "configs/v4/frozen_contract.json",
                "baseline_git_blob": _git(
                    repo, "rev-parse", f"{base}:configs/v4/frozen_contract.json"
                ),
            }
        ],
        "stages": [{"id": "V4.4", "result_roots": [ROOT]}],
    }
    _write_json(repo / guard.MISSION_REL, mission)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "mission")
    assert not _git(repo, "status", "--porcelain")
    return repo


def _guard_inputs() -> guard.CampaignInputs:
    return guard.CampaignInputs(
        config_digest="a" * 64,
        bank_digest="b" * 64,
        task_digest="c" * 64,
        campaign_id=corrective.CORRECTIVE_CAMPAIGN_ID,
    )


def _plan(tmp_path: Path) -> guard.FreshGenerationPlan:
    return guard.FreshGenerationPlan(
        mission_id="corrective_writer_test",
        registered_root=ROOT,
        destination=tmp_path / ROOT,
        identity=guard.ProductionIdentity(
            source_revision="d" * 40,
            config_digest="a" * 64,
            bank_digest="b" * 64,
            task_digest="c" * 64,
            campaign_id=corrective.CORRECTIVE_CAMPAIGN_ID,
        ),
        verified_locks=(),
    )


def test_corrective_config_and_task_bank_are_exact_and_complete() -> None:
    config = corrective.load_corrective_velocity_atlas_config()
    assert config == corrective.default_corrective_velocity_atlas_config()
    assert config["schema_version"] == CORRECTIVE_ATLAS_CONFIG_SCHEMA
    assert config["package"] == CORRECTIVE_ATLAS_PACKAGE
    assert config["output_dir"] == CORRECTIVE_ATLAS_OUTPUT_REL.as_posix() == ROOT
    assert config["selection"] == {
        "mode": "full_corpus_no_reselection",
        "grid": [33, 33],
        "mechanisms": [
            "fourbar",
            "span_matched_gearbox",
            "identity_on_shared_q",
        ],
    }
    task_bank = corrective.corrective_task_bank()
    assert task_bank["n_source_rows"] == 55_539
    assert task_bank["n_physical_triplets"] == 18_513
    assert len(task_bank["case_ids"]) == 17
    assert task_bank["selection_mode"] == "full_corpus_no_reselection"
    inputs = corrective.corrective_campaign_inputs(config)
    assert inputs.bank_digest == config["source"]["files_digest"]
    assert len(inputs.config_digest) == len(inputs.task_digest) == 64
    assert inputs.campaign_id == corrective.CORRECTIVE_CAMPAIGN_ID


def test_corrective_writer_enforces_jsonl_record_ceiling(tmp_path: Path) -> None:
    oversized = {"payload": "x" * atlas_audit.ATLAS_MAX_JSONL_RECORD_BYTES}
    with pytest.raises(V4_4ArtifactError, match="decompressed byte ceiling"):
        corrective._write_rows(tmp_path / "rows.jsonl.gz", [oversized])


def test_shared_guard_accepts_only_exact_fresh_corrective_root(
    corrective_mission_repo: Path,
) -> None:
    exact = corrective_mission_repo / ROOT
    plan = guard.preflight_fresh_generation(
        corrective_mission_repo,
        registered_root=ROOT,
        inputs=_guard_inputs(),
        destination=exact,
    )
    assert plan.destination == exact
    assert not exact.exists()
    for forbidden in (exact / "child", exact.parent, Path(ROOT) / "../alias"):
        with pytest.raises(guard.ProductionPathError):
            guard.preflight_fresh_generation(
                corrective_mission_repo,
                registered_root=ROOT,
                inputs=_guard_inputs(),
                destination=forbidden,
            )
    assert not exact.exists()
    exact.mkdir(parents=True)
    with pytest.raises(guard.ProductionPathError, match="occupied"):
        guard.preflight_fresh_generation(
            corrective_mission_repo,
            registered_root=ROOT,
            inputs=_guard_inputs(),
        )


def test_shared_guard_rejects_protected_mutation_before_output(
    corrective_mission_repo: Path,
) -> None:
    target = corrective_mission_repo / ROOT
    protected = corrective_mission_repo / "results/v4_review/frozen_predecessor"
    (protected / "new.json").write_text("{}\n")
    with pytest.raises(guard.MissionRegistryError, match="frozen path"):
        guard.preflight_fresh_generation(
            corrective_mission_repo,
            registered_root=ROOT,
            inputs=_guard_inputs(),
        )
    assert not target.exists()


def test_writer_stops_at_first_preflight_without_consuming_or_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / ROOT
    config = corrective.default_corrective_velocity_atlas_config()
    monkeypatch.setattr(
        corrective, "load_corrective_velocity_atlas_config", lambda path=None: config
    )

    def forbidden_consume() -> list[Any]:
        raise AssertionError("corpus consumption must follow the first preflight")

    monkeypatch.setattr(
        corrective, "consume_corrective_velocity_atlas", forbidden_consume
    )
    monkeypatch.setattr(
        corrective,
        "_fresh_plan",
        lambda unused: (_ for _ in ()).throw(guard.ProductionSourceError("dirty")),
    )
    with pytest.raises(guard.ProductionSourceError, match="dirty"):
        corrective.generate_corrective_velocity_atlas()
    assert not target.exists()


def test_writer_rechecks_identical_plan_before_first_mkdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / ROOT
    first = _plan(tmp_path)
    second = replace(first, identity=replace(first.identity, task_digest="e" * 64))
    plans = iter((first, second))
    config = corrective.default_corrective_velocity_atlas_config()
    monkeypatch.setattr(
        corrective, "load_corrective_velocity_atlas_config", lambda path=None: config
    )
    monkeypatch.setattr(corrective, "_fresh_plan", lambda unused: next(plans))
    monkeypatch.setattr(
        corrective,
        "assert_v4_2b_source_lock",
        lambda unused: {"root": "ignored"},
    )
    monkeypatch.setattr(corrective, "ATLAS_CASE_IDS", ("case",))
    monkeypatch.setattr(
        corrective,
        "_reduce_corrective_corpus",
        lambda unused: (
            {"n_rows": 1, "n_pairs": 1, "n_ik_requests": 0},
            {"fourbar": 1},
            {"regular": 1},
        ),
    )
    with pytest.raises(V4_4ArtifactError, match="changed mid-run"):
        corrective.generate_corrective_velocity_atlas()
    assert not target.exists()


def test_corrective_reduction_is_case_bounded_and_exact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case_ids = ("case_a", "case_b")
    mechanisms = tuple(FROZEN_MECHANISM_IDS)
    rows_per_case = 33 * 33 * len(mechanisms)
    state = {"active": 0, "maximum": 0}

    def corpus() -> Any:
        for case_id in case_ids:
            assert state["active"] == 0
            state["active"] = 1
            state["maximum"] = max(state["maximum"], state["active"])
            yield case_id, [(case_id, index) for index in range(rows_per_case)]
            assert state["active"] == 0

    def records(consumed: Any, _config: Any) -> Any:
        for case_id, index in consumed:
            yield {
                "case_id": case_id,
                "q_sample_id": f"sample-{index // len(mechanisms):04d}",
                "mechanism_id": mechanisms[index % len(mechanisms)],
                "source_failure_code": None,
                "capability": {"status": "regular"},
                "ik_requests": [],
            }
        state["active"] = 0

    monkeypatch.setattr(corrective, "ATLAS_CASE_IDS", case_ids)
    monkeypatch.setattr(
        corrective,
        "FROZEN_V4_2B_N_GEOMETRY_ROWS",
        rows_per_case * len(case_ids),
    )
    monkeypatch.setattr(corrective, "consume_corrective_velocity_atlas", corpus)
    monkeypatch.setattr(corrective, "_iter_corrective_case_rows", records)
    aggregate, per_arm, statuses = corrective._reduce_corrective_corpus({})
    assert state == {"active": 0, "maximum": 1}
    assert aggregate["n_rows"] == rows_per_case * len(case_ids)
    assert aggregate["n_pairs"] == 33 * 33 * len(case_ids)
    assert per_arm == {mechanism: 33 * 33 * len(case_ids) for mechanism in mechanisms}
    assert statuses == {"regular": rows_per_case * len(case_ids)}


def test_corrective_cli_has_read_only_verify_without_escape_switches() -> None:
    script = corrective.REPO_ROOT / "scripts/generate_v4_4_velocity_atlas_corrective.py"
    completed = subprocess.run(
        [sys.executable, str(script), "--help"],
        check=True,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PYTHONPATH": str(corrective.REPO_ROOT / "src"),
        },
    )
    assert "--verify" in completed.stdout
    assert "--config" in completed.stdout
    assert "--output" not in completed.stdout
    assert "--overwrite" not in completed.stdout
    assert "--allow-dirty" not in completed.stdout


def test_one_case_corrective_package_generates_and_independently_verifies(
    tmp_path: Path,
) -> None:
    case_ids = ("span_j1_095_j2_095",)
    n_rows = 33 * 33 * 3
    n_rows_per_arm = 33 * 33
    destination = tmp_path / ROOT
    config_path = corrective.REPO_ROOT / corrective.DEFAULT_CORRECTIVE_CONFIG_REL
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(corrective, "ATLAS_CASE_IDS", case_ids)
        patch.setattr(corrective, "FROZEN_V4_2B_N_GEOMETRY_ROWS", n_rows)
        patch.setattr(atlas_audit, "ATLAS_CASE_IDS", case_ids)
        patch.setattr(atlas_audit, "FROZEN_V4_2B_N_GEOMETRY_ROWS", n_rows)
        patch.setattr(atlas_audit, "FROZEN_V4_2B_N_ROWS_PER_ARM", n_rows_per_arm)
        patch.setattr(
            atlas_audit, "_verify_corrective_source_revision", lambda *_: None
        )
        registry = guard.load_mission_registry(corrective.REPO_ROOT)
        locks = guard.verify_mission_locks(corrective.REPO_ROOT, registry)
        config = corrective.load_corrective_velocity_atlas_config(config_path)
        inputs = corrective.corrective_campaign_inputs(config)
        plan = guard.FreshGenerationPlan(
            mission_id=registry.mission_id,
            registered_root=ROOT,
            destination=destination,
            identity=guard.ProductionIdentity(
                source_revision="d" * 40,
                config_digest=inputs.config_digest,
                bank_digest=inputs.bank_digest,
                task_digest=inputs.task_digest,
                campaign_id=inputs.campaign_id,
            ),
            verified_locks=locks,
        )
        patch.setattr(corrective, "_fresh_plan", lambda unused: plan)

        def forbid_wrench(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("corrective atlas must not evaluate static wrench")

        from inequality_mechanisms.experiments.v4 import intrinsic_static_wrench

        patch.setattr(
            intrinsic_static_wrench, "static_wrench_from_snapshot", forbid_wrench
        )
        generated = corrective.generate_corrective_velocity_atlas(
            config_path=config_path
        )
        verified = atlas_audit.verify_v4_4_corrective_atlas_artifact(destination)

    assert generated["files_digest"] == verified["files_digest"]
    assert verified["verification_profile"] == "atlas_corrective_v2"
    assert verified["n_rows"] == n_rows
    assert verified["n_pairs"] == n_rows_per_arm
    assert verified["n_ik_requests"] == n_rows * 24
    case_dir = destination / "cases" / case_ids[0]
    catalog = json.loads(
        (case_dir / "inspector/catalog.json").read_text(encoding="utf-8")
    )
    assert catalog["schema_version"] == "v4.4.velocity_atlas.inspector_index.v1"
    assert catalog["n_rows"] == n_rows
    assert catalog["n_physical_samples"] == n_rows_per_arm
    assert len(catalog["shards"]) == 11
    observed_rows = 0
    observed_samples: set[str] = set()
    for shard in catalog["shards"]:
        data_path = case_dir / shard["data_path"]
        html_path = case_dir / shard["html_path"]
        assert data_path.stat().st_size <= 20_000_000
        assert html_path.stat().st_size <= 20_000_000
        with gzip.open(data_path, "rt", encoding="utf-8") as gzip_stream:
            payload = json.load(gzip_stream)
        assert payload["schema_version"] == ("v4.4.velocity_atlas.inspector_shard.v1")
        assert payload["projection_profile"] == (
            "full_three_arm_directional_ik_sharded.v1"
        )
        assert len(payload["rows"]) == 297
        assert all("ik_positive_x" not in row for row in payload["rows"])
        assert sum(len(row["ik_requests"]) for row in payload["rows"]) == 7_128
        inline = atlas_audit._inline_inspector_payload(html_path)
        assert inline == payload
        observed_rows += len(payload["rows"])
        observed_samples.update(row["q_sample_id"] for row in payload["rows"])
    assert observed_rows == n_rows
    assert len(observed_samples) == n_rows_per_arm
    case_page = (case_dir / "index.html").read_text(encoding="utf-8")
    assert 'id="atlas-data"' not in case_page
    assert "inspector.json" not in case_page
    assert all(shard["html_path"] in case_page for shard in catalog["shards"])
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    assert (
        manifest["inspector_transport"]
        == (config["correction_profile"]["inspector_transport"])
    )
    assert max(item["byte_count"] for item in manifest["files"]) <= 90_000_000
    with destination.joinpath("cases", case_ids[0], "velocity_samples.jsonl.gz").open(
        "rb"
    ) as raw_stream:
        header = raw_stream.read(8)
    assert header[:3] == b"\x1f\x8b\x08"
    assert header[4:8] == b"\x00\x00\x00\x00"
