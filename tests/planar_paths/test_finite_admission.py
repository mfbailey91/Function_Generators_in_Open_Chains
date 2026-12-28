"""Finite 2R adversarial software checks, with no numerical dispatch or grants."""

from __future__ import annotations

import gzip
import os
import subprocess
from copy import deepcopy
from itertools import product
from pathlib import Path

import pytest

from inequality_mechanisms.audits import finite_admission as admission
from inequality_mechanisms.audits import v4_production_guard as guard
from inequality_mechanisms.experiments.planar_paths import finite_driver as driver
from inequality_mechanisms.experiments.planar_paths import finite_evidence as evidence
from inequality_mechanisms.experiments.planar_paths import p05a_sampling
from inequality_mechanisms.experiments.planar_paths.finite_roster import (
    ARMS,
    B_TASK,
    DESIGN_SHA256,
    DOMAINS,
    batch_plan,
)
from inequality_mechanisms.experiments.planar_paths.finite_solver import (
    timing_contracts,
)

ROOT = Path(__file__).resolve().parents[2]
MISSION = guard.FINITE_MISSION_REL
PARENT = guard.FINITE_PARENT
SOURCE = "a" * 40
DENIED = guard.ProductionSourceError


@pytest.fixture
def repo(tmp_path):
    checkout = tmp_path.resolve() / "test-checkout"
    (checkout / MISSION).parent.mkdir(parents=True)
    (checkout / MISSION).write_bytes((ROOT / MISSION).read_bytes())
    subprocess.run(
        ["git", "init", "-q", "-b", "codex/planar-2r-finite-closeout", str(checkout)],
        check=True,
    )
    return checkout


def _preflight(repo, registered, destination=None):
    return guard.preflight_fresh_generation(
        repo,
        registered_root=str(registered),
        destination=destination,
        mission_path=MISSION,
        inputs=guard.CampaignInputs("a" * 64, "b" * 64, "c" * 64, "software_test"),
    )


def test_frozen_scope_and_unmodified_sibling_roots(repo):
    approved = guard.load_mission_registry(repo, mission_path=MISSION)
    assert approved.result_roots == tuple(
        str(PARENT / x) for x in ("p05b_timed_01", "p05r_primary_01", "atlas")
    )
    assert {
        str(guard.PLANAR_RESULT_PARENT),
        str(guard.P05A_MISSION_REL.parent),
        "results/v3_review",
        "results/v4_review",
    } <= {lock.path for lock in approved.locks}
    assert admission.sha(ROOT / admission.INPUTS / "design.json") == DESIGN_SHA256
    assert admission.scope(ROOT, "B")["standing"] == "prospective_no_launch_authority"
    with pytest.raises(DENIED, match="Unknown finite scope"):
        admission.scope(ROOT, "p05a_probe_timing_v6")
    mission = admission.read(repo / MISSION)
    mission["stages"][0]["result_roots"][0] = str(PARENT / "p05b_timed_02")
    (repo / MISSION).write_bytes(evidence.encode(mission))
    with pytest.raises(guard.MissionRegistryError, match="pinned registration"):
        guard.load_mission_registry(repo, mission_path=MISSION)
    assert not (repo / "results").exists()


@pytest.mark.parametrize(
    "target",
    [
        Path("results"),
        PARENT.parent,
        PARENT,
        guard.PLANAR_RESULT_PARENT,
        guard.P05A_RESULT_PARENT / "p05a_probe_spatial_v1",
        PARENT / "p05b_timed_01" / "nested",
        PARENT / "p05b_timed_02",
        PARENT / "p05r_primary_01" / ".." / "p05b_timed_01",
    ],
)
def test_fresh_preflight_rejects_ancestor_protected_or_inexact_roots(repo, target):
    with pytest.raises(guard.ProductionPathError):
        _preflight(repo, PARENT / admission.RUNS["B"], repo / target)
    with pytest.raises(guard.ProductionPathError):
        _preflight(repo, target)
    assert not (repo / "results").exists()


@pytest.mark.parametrize("study", ("B", "R", "atlas"))
def test_occupied_and_resume_never_reopen_a_finite_root(repo, study):
    root = PARENT / admission.RUNS[study]
    (repo / root).mkdir(parents=True)
    with pytest.raises(guard.ProductionPathError, match="occupied"):
        _preflight(repo, root)
    ledger = repo / root / "resume.json"
    ledger.write_bytes(b'{"state":"incomplete"}')
    with pytest.raises(guard.ProductionResumeError, match="does not permit retries"):
        guard.preflight_resume_generation(
            repo,
            registered_root=str(root),
            mission_path=MISSION,
            expected_identity=guard.ProductionIdentity(
                SOURCE, "1" * 64, "2" * 64, "3" * 64, "test"
            ),
            expected_shards={"phase": "phase.json"},
        )
    assert ledger.read_bytes() == b'{"state":"incomplete"}'
    assert list((repo / root).iterdir()) == [ledger]


@pytest.mark.parametrize("component", [PARENT, PARENT / "p05b_timed_01"])
def test_alias_to_protected_evidence_rejected_before_write(repo, component):
    frozen = repo / guard.P05A_RESULT_PARENT
    frozen.mkdir(parents=True)
    link = repo / component
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(frozen, target_is_directory=True)
    with pytest.raises(guard.ProductionPathError, match="symlink"):
        _preflight(repo, PARENT / "p05b_timed_01")
    assert list(frozen.iterdir()) == []


def test_registration_cannot_turn_package_or_another_study_into_approval(
    repo, monkeypatch
):
    # Isolate the owner boundary from host qualification. No call to launch.
    design = admission.read(ROOT / admission.INPUTS / "design.json")
    b = admission.limits(design, "B")
    monkeypatch.setattr(
        admission,
        "qualification",
        lambda *_: {"design_sha256": admission.digest(design), "limits": b},
    )
    monkeypatch.setattr(admission, "HOST", repo)
    decision = repo / admission.PLAN / "owner.json"
    for authorized, risk in [
        ({}, True),
        ({"R": b}, True),
        ({"B": b}, False),
        ({"B": dict(b, numerical_retries=1)}, True),
        ({"B": dict(b, total_cpu_h=33)}, True),
    ]:
        decision.write_bytes(
            evidence.encode(
                dict(
                    scope=admission.digest(design),
                    authorized=authorized,
                    sampled_memory_risk_accepted=risk,
                )
            )
        )
        with pytest.raises(DENIED, match="owner grant"):
            admission.registration(repo, "B", SOURCE)
    assert not (repo / PARENT).exists()


def test_spent_start_and_foreign_locations_rejected(repo, monkeypatch):
    host = repo / "isolated"
    host.mkdir(mode=0o700)
    monkeypatch.setattr(admission, "HOST", host)
    monkeypatch.setattr(driver, "HOST", host)
    assert driver.status("B")["state"] == "not_started"
    with pytest.raises(DENIED, match="checkout"):
        admission.preflight(repo, "B")
    claim = host / admission.RUNS["B"]
    claim.mkdir(mode=0o700)
    assert driver.status("B") == dict(
        study="B", state="claimed", starts=1, verified_rows=0
    )
    with pytest.raises(DENIED, match="spent"):
        admission.preflight(host / "B", "B")
    assert list(claim.iterdir()) == []


def test_only_the_exact_admission_delta_is_permitted(repo):
    def commit():
        subprocess.run(["git", "add", "--", "."], cwd=repo, check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "--quiet",
                "-m",
                "fixture",
            ],
            cwd=repo,
            check=True,
        )

    commit()
    doc = repo / admission.file_for("B")
    doc.parent.mkdir()
    doc.write_bytes(b"{}")
    (repo / "unrelated").write_text("changed alongside admission")
    commit()
    with pytest.raises(DENIED, match="only change"):
        admission.admitted_inputs(repo, admission.RUNS["B"])


def _cfg(study="B"):
    limits = admission.limits(
        admission.read(ROOT / admission.INPUTS / "design.json"), study
    )
    work = (
        timing_contracts(ROOT, source_revision=SOURCE, execution_sha256="f" * 64)
        if study == "B"
        else {}
    )
    return driver.live_config(
        dict(study=study, batches=batch_plan(study), work=work, limits=limits), "b" * 40
    )


def _proof_events(cfg, phase):
    roles = admission.WRITERS if phase == "verify" else (phase,)
    return [
        dict(
            event="p05a_timing_proof",
            diagnostic_phase=role,
            study="B",
            horizon=k,
            timed_ticks=k,
            grid_n=grid,
            edge_samples=edge,
            graph_sha256=cfg["reference_graph"],
            contract_sha256=admission.digest(cfg["work"][role][str(k)]),
            key=dict(
                case_id=case,
                bank_id=B_TASK[1],
                task_id=B_TASK[2],
                arm_id=arm,
                domain_id=domain,
                objective=obj,
            ),
            passes_completed=2,
            passes_started=2,
            denied_cells=0,
            denied_blocks=0,
            denied_relaxations=0,
            complete=True,
            reused=False,
            sealed_readback=phase == "verify",
        )
        for role, (grid, edge, k, case), arm, domain, obj in product(
            roles, cfg["batches"], ARMS, DOMAINS, ("timed_loss", "timed_loss_no_wait")
        )
    ]


@pytest.mark.parametrize("phase", admission.PHASES)
def test_no_missing_duplicate_misjoined_reused_or_denied_proofs(phase):
    cfg = _cfg()
    events = _proof_events(cfg, phase)
    assert evidence.proofs(events, cfg, phase) == (48 if phase == "verify" else 24)
    for changed in [events[:-1], events + [events[0]]]:
        with pytest.raises(DENIED):
            evidence.proofs(changed, cfg, phase)
    for k, bad in {
        "graph_sha256": "0" * 64,
        "contract_sha256": events[12]["contract_sha256"],
        "timed_ticks": 128,
        "horizon": 128,
        "sealed_readback": phase != "verify",
        "diagnostic_phase": "independent_replay"
        if phase != "independent_replay"
        else "generation",
        "denied_cells": 1,
        "denied_blocks": 1,
        "denied_relaxations": 1,
        "passes_started": 3,
        "complete": False,
        "reused": True,
        "grid_n": 129,
        "edge_samples": 16,
    }.items():
        with pytest.raises(DENIED):
            evidence.proofs([{**events[0], k: bad}, *events[1:]], cfg, phase)
    for k, bad in {
        "task_id": "application_001",
        "arm_id": "other",
        "domain_id": "full_paired",
        "objective": "timed_loss_no_wait",
    }.items():
        altered = dict(events[0], key=dict(events[0]["key"], **{k: bad}))
        with pytest.raises(DENIED):
            evidence.proofs([altered, *events[1:]], cfg, phase)
    drift = deepcopy(cfg)
    drift["work"][events[0]["diagnostic_phase"]]["256"]["max_attempts"] = 2
    with pytest.raises(DENIED):
        evidence.proofs(events, drift, phase)


def test_r_excludes_timing_even_without_completed_proofs():
    cfg = _cfg("R")
    assert evidence.proofs([], cfg, "verify") == 0
    for event in [{"phase": "timing_pass_completed"}, {"event": "p05a_timing_proof"}]:
        with pytest.raises(DENIED, match="Unexpected R timing"):
            evidence.proofs([event], cfg, "verify")


def test_corrupt_seal_phase_and_linked_inventory(tmp_path):
    root = tmp_path.resolve()
    cfg = _cfg()
    for phase in admission.WRITERS:
        (root / phase).mkdir()
        evidence.save(root / phase / "raw", b"original")
    seal = dict(
        config=admission.digest(cfg),
        writers={p: evidence.inventory(root / p) for p in admission.WRITERS},
    )
    evidence.save(root / "seal.json", evidence.encode(seal))
    assert evidence.check_seal(root, cfg) == seal
    with pytest.raises(DENIED, match="execution binding"):
        evidence.check_seal(root, dict(cfg, admission="f" * 40))
    raw = root / "generation/raw"
    raw.write_bytes(b"altered!")
    with pytest.raises(DENIED, match="writer changed"):
        evidence.check_seal(root, cfg)
    (root / "shared").hardlink_to(raw)
    with pytest.raises(DENIED, match="Aliased"):
        evidence.inventory(root / "generation")


def test_bounded_decode_duplicate_fields_and_private_receipt(tmp_path):
    root = tmp_path.resolve()
    limits = dict(compressed_batch_bytes=1024, expanded_batch_bytes=128)
    for name, record in [("repeated", b'{"a":0,"a":1}'), ("oversize", b"x" * 129)]:
        target = root / name
        evidence.save(target, gzip.compress(record, mtime=0))
        with pytest.raises(DENIED):
            evidence.load_batch(target, limits)
    path = root / "test-receipt"
    key = os.urandom(32)
    evidence.sign(path, {"state": "failed", "verified_rows": 0}, key)
    with pytest.raises(FileExistsError):
        evidence.sign(path, {"state": "verified"}, key)
    with pytest.raises(DENIED):
        evidence.signed(path, os.urandom(32))
    path.write_bytes(path.read_bytes().replace(b"failed", b"verified"))
    with pytest.raises(DENIED):
        evidence.signed(path, key)


def _phase(name, gaps):
    phase = dict(
        p05a_sampling.cadence(),
        phase=name,
        returncode=0,
        peak_bytes=1000,
        worker_seconds=1.0,
        cpu_seconds=2.0,
        elapsed_seconds=15.0,
        reports=1,
        samples=len(gaps),
        max_gap_seconds=0.0,
        max_reporting_seconds=0.0,
    )
    for gap in gaps:
        p05a_sampling.record_interval(phase, min(gap, 0.2), gap, 0.0, 0.0)
    return phase


def test_public_receipts_reject_gaps_debits_limits_and_offline_substitution(tmp_path):
    # Only the non-numerical settlement checker is exercised here.
    root = tmp_path.resolve()
    cfg = _cfg()
    result = {"fixture": True, "scientific_credit": 0}
    evidence.save(root / "offline.json", evidence.encode(result))
    phases = [_phase(r, [0.2, 5.0, 5.0]) for r in driver.ROLES]
    manifest = dict(
        config=cfg,
        phases=phases,
        state="verified",
        numerical_retries=0,
        readback=result,
        members=evidence.inventory(root),
        elapsed_seconds=64.0,
        cpu_seconds=9.0,
    )
    path = root / "manifest.json"
    path.write_bytes(evidence.encode(manifest))
    assert evidence.verify_public(root, cfg)["readback"] == result
    for gaps in ([5.00001], [4, 4, 2.01]):
        bad = deepcopy(manifest)
        bad["phases"][0] = _phase("generation", gaps)
        path.write_bytes(evidence.encode(bad))
        with pytest.raises(DENIED, match="monitor"):
            evidence.verify_public(root, cfg)
    for k, v in {
        "peak_bytes": 3584 * 2**20,
        "worker_seconds": 3.0,
        "returncode": 1,
        "cpu_seconds": 36001.0,
        "flagged_seconds": 0.0,
    }.items():
        bad = deepcopy(manifest)
        bad["phases"][0][k] = v
        path.write_bytes(evidence.encode(bad))
        with pytest.raises(DENIED):
            evidence.verify_public(root, cfg)
    for k, v in {
        "state": "failed",
        "numerical_retries": 1,
        "elapsed_seconds": 49 * 3600,
        "cpu_seconds": 1.0,
        "readback": {"changed": True},
    }.items():
        path.write_bytes(evidence.encode({**manifest, k: v}))
        with pytest.raises(DENIED):
            evidence.verify_public(root, cfg)


@pytest.mark.parametrize("study", ("B", "R", "atlas"))
def test_checkout_and_spent_start_have_distinct_paths(tmp_path, monkeypatch, study):
    private = tmp_path.resolve() / "custody"
    private.mkdir(mode=0o700)
    monkeypatch.setattr(admission, "HOST", private)
    checkout = private / ("atlas-source" if study == "atlas" else study)
    checkout.mkdir()
    with pytest.raises(FileNotFoundError, match="docs"):
        admission.preflight(checkout, study)
    (private / admission.RUNS[study]).mkdir()
    with pytest.raises(DENIED, match="already spent"):
        admission.preflight(checkout, study)


def test_read_only_continuation_does_not_authorize_historical_generation(repo):
    from scripts.check_planar_paths_protocol import _verify_review_branch

    current = guard.load_mission_registry(ROOT, mission_path=MISSION)
    original = guard.load_mission_registry(ROOT, mission_path=guard.PLANAR_MISSION_REL)
    with pytest.raises(ValueError, match="Unexpected original branch"):
        _verify_review_branch(repo, current.branch)
    with pytest.raises(DENIED, match="generation requires mission branch"):
        guard._assert_mission_branch(repo, original)
    subprocess.run(
        ["git", "switch", "-q", "--orphan", "unregistered"], cwd=repo, check=True
    )
    with pytest.raises(ValueError, match="Unknown review branch"):
        _verify_review_branch(repo, original.branch)
