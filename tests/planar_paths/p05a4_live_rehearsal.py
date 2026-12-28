"""Real metered 5/4/16 rehearsal in a tiny unrelated, committed Git registry."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import signal
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

import pytest
from p05a4_rehearsal_fixture import REPO, reduced_protocol
from test_p05a_recovery import _git, _isolated_repo, _snapshot

from inequality_mechanisms.audits.v4_production_guard import ProductionResumeError
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery
from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    LifecycleMeter,
    rehearsal_contract,
    verify_diagnostic,
)
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    AttemptMeter,
    DurableSupervisor,
)

_RUN = "p05a_rehearsal_v1"
_PHASES = ("generation", "independent_replay")
_ROSTER = {
    f"{phase}/{part}": f"{phase}/{part}.json"
    for phase in _PHASES
    for part in ("primary", "timed")
}
_CPU = 45_000_000
_FIRST = "generation/primary"
_WORKER = Path(__file__).resolve().with_name("p05a4_rehearsal_fixture.py")


@pytest.fixture
def rehearsal(tmp_path, monkeypatch):
    clock = LifecycleMeter()
    revision = _git(REPO, "rev-parse", "HEAD")
    # The local registry only substitutes the branch admission. The writer,
    # path and source guards, supervisor, solver, meter and readers are real.
    repo, root, identity = _isolated_repo(
        tmp_path,
        monkeypatch,
        run_id=_RUN,
        shards=_ROSTER,
        configuration={
            "software_rehearsal": {"source": revision, "shape": [5, 4, 16]},
            "recovery_limits": {
                "cpu_microseconds": 3 * _CPU,
                "retained_bytes": 16 << 20,
                "temporary_bytes": 16 << 20,
                "combined_bytes": 32 << 20,
                "rss_bytes": 2 << 30,
                "max_attempts": 3,
            },
            "allowance": {
                field: _CPU // 1_000_000
                for field in (
                    "generation_cpu_seconds",
                    "replay_cpu_seconds",
                    "retry_cpu_seconds",
                )
            },
        },
    )
    path = repo.parent / "external-accounting.json"
    secret = secrets.token_bytes(32)
    DurableSupervisor.provision(path, secret)
    return (
        repo,
        root,
        identity,
        revision,
        clock,
        lambda: DurableSupervisor(path, secret),
    )


def _attempt(writer, store, root, revision, phase, mode):
    """Meter a separate interpreter and publish deterministic output only."""
    req = writer.begin_attempt(
        _CPU, phase=phase, kind="retry" if mode == "retry" else "initial"
    )
    meter = AttemptMeter(store, req, root)
    marker = store.path.with_name("first-published")
    command = [sys.executable, "-B", str(_WORKER), phase, revision, mode, str(marker)]
    env = dict(os.environ)
    env.update(
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        NUMEXPR_NUM_THREADS="1",
        VECLIB_MAXIMUM_THREADS="1",
        BLIS_NUM_THREADS="1",
    )
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(REPO / "src"), env.get("PYTHONPATH")])
    )
    with tempfile.TemporaryFile() as out, ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(meter.run, command, cwd=REPO, env=env, stdout=out)
        if mode == "interrupt":
            try:
                # pread keeps the child's output file position unchanged.
                while not running.done():
                    size = os.fstat(out.fileno()).st_size
                    if size and os.pread(out.fileno(), 1, size - 1) == b"\n":
                        break
                    time.sleep(0.01)
                if running.done():
                    pytest.fail(f"worker exited before checkpoint: {running.result()}")
                body = json.loads(os.pread(out.fileno(), size, 0))
                writer.publish(_FIRST, body["shards"][_FIRST].encode())
            finally:
                marker.touch(exist_ok=False)
        code = running.result()
        assert code == {"interrupt": -signal.SIGKILL, "exhaust": 7}.get(mode, 0)
        out.seek(0)
        body = json.load(out)
        for event in body["events"]:
            meter.observe(event)
        if mode == "exhaust":
            assert (
                "shards" not in body and "transition_cell_limit" in body["incomplete"]
            )
        else:
            assert set(body["shards"]) == {f"{phase}/primary", f"{phase}/timed"}
            if mode != "interrupt":
                for shard, content in body["shards"].items():
                    if mode == "retry" and shard == _FIRST:
                        writer.revalidate_retained(shard, content.encode())
                    else:
                        writer.publish(shard, content.encode())
        receipt = meter.finish()
    measured = store.measurements_for(req)
    (child,) = measured["children"]
    assert child["exit"] == code and child["stop"] is None
    assert 0 < child["cpu_microseconds"] <= measured["children_cpu_microseconds"]
    assert receipt.cpu_microseconds == (
        measured["parent_cpu_microseconds"] + measured["children_cpu_microseconds"]
    )
    assert store.events_for(req) == tuple(body["events"])
    assert body["events"] and all(
        e["diagnostic_phase"] == phase and e["contract_sha256"] == body["contract"]
        for e in body["events"]
    )
    if mode == "exhaust":
        last = body["events"][-1]
        assert last["event"] == "p05a_incomplete"
        assert last["reason"] == "transition_cell_limit"
        assert last["unverified_rows"] > 0
        print("EXHAUSTION", json.dumps({"stop": last, "receipt": asdict(receipt)}))
    assert receipt.status == {"interrupt": "interrupted", "exhaust": "failed"}.get(
        mode, "completed"
    )
    assert receipt.cpu_microseconds > 0 and receipt.rss_bytes > 0
    if mode != "interrupt":
        assert writer.settle_attempt() == receipt
    return receipt


def _proof_counts(records):
    proofs = [e for e in records if e["event"] == "p05a_timing_proof"]
    assert len(proofs) == 12
    for proof in proofs:
        assert proof["complete"] is True and proof["reused"] is False
        assert (
            proof["attempted_cells"]
            == proof["evaluated_cells"] + proof["cache_hit_cells"]
        )
        assert proof["attempted_relaxations"] == proof["performed_relaxations"]
    return {
        field: sum(p[field] for p in proofs)
        for field in ("attempted_cells", "evaluated_cells", "attempted_relaxations")
    }


def _work(records):
    producers = [e["details"] for e in records if e.get("phase") == "timing_terminal"]
    assert len(producers) == 12
    return {
        "producer": {
            field: sum(p[field + "_cumulative"] for p in producers)
            for field in (
                "duration_cells_requested",
                "duration_cells_evaluated",
                "attempted_relaxations",
            )
        },
        "proof": _proof_counts(records),
    }


@pytest.mark.parametrize("interrupt", [False, True], ids=["clean", "retry"])
def test_metered_rehearsal_survives_clone(rehearsal, interrupt):
    repo, root, identity, revision, clock, reopen = rehearsal
    store = reopen()
    charges = []
    with recovery.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        charges.append(
            _attempt(
                writer,
                store,
                root,
                revision,
                "generation",
                "interrupt" if interrupt else "clean",
            )
        )
        original = _snapshot(root)[_ROSTER[_FIRST]]
    store = reopen()
    with recovery.open_p05a_writer(
        repo,
        _RUN,
        supervisor=store,
        read_meter=store.read_meter,
        expected_identity=identity,
    ) as writer:
        assert writer.spent_cpu_microseconds == charges[0].cpu_microseconds
        if interrupt:
            assert set(writer.missing_shards) == set(_ROSTER) - {_FIRST}
            charges.append(
                _attempt(writer, store, root, revision, "generation", "retry")
            )
            assert _snapshot(root)[_ROSTER[_FIRST]] == original
        assert set(writer.missing_shards) == {
            "independent_replay/primary",
            "independent_replay/timed",
        }
        charges.append(
            _attempt(writer, store, root, revision, "independent_replay", "clean")
        )
        assert writer.missing_shards == ()
        writer.seal("completed", "isolated software rehearsal")
    expected = recovery.verify_sealed_p05a(
        repo,
        _RUN,
        expected_identity=identity,
        supervisor=store,
        read_meter=store.read_meter,
    )
    assert tuple(charges) == expected.metered_attempts
    assert expected.spent_cpu_microseconds == sum(c.cpu_microseconds for c in charges)
    assert [c.custody_event_count for c in charges] == (
        [1, 2, 2] if interrupt else [2, 2]
    )
    authors = dict(expected.published_by)
    assert authors[_FIRST] == "attempt_0001"
    assert authors["generation/timed"] == charges[-2].attempt_id
    assert all(
        authors[k] == charges[-1].attempt_id
        for k in authors
        if k.startswith("independent_replay/")
    )
    assert len(expected.retained_verifications) == int(interrupt)
    if interrupt:
        (proof,) = expected.retained_verifications
        assert proof.publisher_attempt_id == charges[0].attempt_id
        assert proof.retry_attempt_id == charges[1].attempt_id
        assert proof.sha256 == hashlib.sha256(original[1]).hexdigest()
    _git(repo, "add", root.relative_to(repo).as_posix())
    _git(repo, "commit", "-qm", "isolated rehearsal archive")
    clone = repo.parent / "audit"
    _git(repo, "clone", "--no-local", str(repo), str(clone))
    store = reopen()
    package = recovery.verify_sealed_p05a(
        clone,
        _RUN,
        expected_identity=identity,
        supervisor=store,
        read_meter=store.read_meter,
    )
    assert package.manifest_sha256 == expected.manifest_sha256
    assert package.metered_attempts == expected.metered_attempts
    assert package.published_by == expected.published_by
    assert package.retained_verifications == expected.retained_verifications
    assert (package.root / _ROSTER[_FIRST]).stat().st_ino != original[0]
    digests = []
    counts = {}
    for phase, request in zip(_PHASES, package.attempt_requests[-2:], strict=True):
        assert request.phase == phase
        protocol = reduced_protocol()
        contract = rehearsal_contract(REPO, protocol, phase, source_revision=revision)
        records = store.events_for(request)
        assert records and all(
            row["contract_sha256"] == contract.digest for row in records
        )
        shards = {
            k: package.read_shard(k) for k in _ROSTER if k.startswith(phase + "/")
        }
        for part, n in (("primary", 18), ("timed", 12)):
            assert len(json.loads(shards[f"{phase}/{part}"])["rows"]) == n
        events = []
        digest = verify_diagnostic(
            REPO, protocol, contract, shards, events=records, emit=events.append
        )
        digests.append(digest)
        counts[phase] = _work(records)
        assert _proof_counts(events) == counts[phase]["proof"]
    assert counts["generation"] == counts["independent_replay"]
    if interrupt:
        first = store.events_for(package.attempt_requests[0])
        counts["interrupted_generation"] = _work(first)
        assert counts["interrupted_generation"] == counts["generation"]
    assert digests[0] == digests[1] and len(digests[0]) == 64
    assert _git(clone, "status", "--porcelain") == ""
    lifecycle = clock.summary(charges)
    assert lifecycle["attempt_cpu_microseconds"] == package.spent_cpu_microseconds
    assert lifecycle["outer_cpu_microseconds"] > 0
    assert lifecycle["total_cpu_microseconds"] == (
        lifecycle["attempt_cpu_microseconds"] + lifecycle["outer_cpu_microseconds"]
    )
    print(
        "REHEARSAL",
        json.dumps(
            {
                "source": revision,
                "interruption": interrupt,
                "shape": [5, 4, 16],
                "paired_keys": 30,
                "science_sha256": digests[0],
                "manifest_sha256": package.manifest_sha256,
                "shards": {x.shard_id: x.sha256 for x in package.shards},
                "authors": authors,
                "counts": counts,
                "attempts": [asdict(c) for c in charges],
                "lifecycle": lifecycle,
                "workers": [
                    store.measurements_for(r)["children"][0]
                    for r in package.attempt_requests
                ],
            },
            sort_keys=True,
        ),
    )


def test_rehearsal_exhaustion_keeps_all_rows_unverified(rehearsal):
    repo, root, _, revision, _, reopen = rehearsal
    store = reopen()
    with recovery.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        receipt = _attempt(writer, store, root, revision, "generation", "exhaust")
        assert receipt.custody_event_count == 0
        assert set(writer.missing_shards) == set(_ROSTER)
        assert not (root / "manifest.json").exists()


def test_rehearsal_unauthenticated_spending_cannot_restart(rehearsal):
    repo, root, identity, _, _, reopen = rehearsal
    store = reopen()
    with recovery.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        req = writer.begin_attempt(_CPU)
        AttemptMeter(store, req, root)
    before = _snapshot(root)
    store = reopen()
    with pytest.raises(ProductionResumeError, match="spending is unknown"):
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            supervisor=store,
            read_meter=store.read_meter,
            expected_identity=identity,
        ):
            pytest.fail("unknown spending reopened a generation slot")
    assert before == _snapshot(root)
