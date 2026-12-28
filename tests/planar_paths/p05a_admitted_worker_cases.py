"""Real registered disposable worker, retry, and independently metered readback."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

import pytest
from p05a_software_qualification_fixture import create_p05a_software_qualification

from inequality_mechanisms.audits.planar_p05a import (
    P05A_SOFTWARE_QUALIFICATION_ID,
    inspect_p05a_run,
)
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_RESULT_PARENT,
    ProductionResumeError,
    ProductionSourceError,
)
from inequality_mechanisms.experiments.planar_paths import p05a_execution, p05a_recovery
from inequality_mechanisms.experiments.planar_paths.p05a_execution import (
    DiagnosticPublicationInterrupted,
    RecoveryWriter,
    execute_diagnostic_phase,
    readback_diagnostic_seal,
)
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    DurableSupervisor,
    MeterUnavailable,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import _bytes

REPO = Path(__file__).resolve().parents[2]
RUN = P05A_SOFTWARE_QUALIFICATION_ID
SCIENCE = "e4714cc597f974f5c420ed40654c46686d2cdc768cc1aab5cfa6623fb01bfe03"
RESERVED = (
    "p05a_probe_timing_v1",
    "p05a_probe_spatial_v1",
    "p05a_calibration_v1",
    "p05a_deterministic_v1",
    "p05a_review_v1",
)


@pytest.fixture
def disposable(tmp_path):
    repo = create_p05a_software_qualification(REPO, tmp_path / "admitted")
    authority = DurableSupervisor.provision(tmp_path / "custody.json", b"v" * 32)
    return repo, authority


def _verify(repo, authority, phases, interrupted):
    generation, replay = phases[-2:]
    assert replay.sealed
    assert generation.science_sha256 == replay.science_sha256 == SCIENCE
    assert generation.meter.cpu_microseconds > 0 and replay.meter.cpu_microseconds > 0
    executable = (
        repo / "src/inequality_mechanisms/experiments/planar_paths/p05a_worker.py"
    )
    original = executable.read_bytes()
    authority_before = authority.path.read_bytes()
    try:
        executable.write_bytes(original + b"\n# Disposable dirty-source test.\n")
        with pytest.raises(ProductionSourceError, match="executable input differs"):
            readback_diagnostic_seal(repo, RUN, authority, generation.identity)
        assert authority.path.read_bytes() == authority_before
    finally:
        executable.write_bytes(original)
    inspected = readback_diagnostic_seal(repo, RUN, authority, generation.identity)
    assert inspected.science_sha256 == SCIENCE
    assert (
        inspected.measurement["verifier_revision"]
        == generation.identity.source_revision
    )
    package = inspected.package
    assert package.status == "completed" and len(package.shards) == 4
    assert inspected.measurement == authority.readback_receipt(inspected.accounting_key)
    measurements = []
    pids = set()
    for receipt in phases:
        attempt = receipt.attempt
        (child,) = authority.measurements_for(attempt)["children"]
        events = authority.events_for(attempt)
        stamp = [e for e in events if e.get("event") == "p05a_diagnostic_phase_receipt"]
        if stamp:
            assert len(stamp) == 1
            assert stamp[0]["worker_pid"] == child["pid"]
            pids.add(child["pid"])
        measurements.append(
            {"attempt": asdict(attempt), "meter": asdict(receipt.meter), "child": child}
        )
    assert len(pids) == 2 and inspected.measurement["worker_pid"] not in pids
    assert package.spent_cpu_microseconds == sum(
        r.meter.cpu_microseconds for r in phases
    )
    assert all(inspect_p05a_run(repo, run).status == "reserved" for run in RESERVED)
    assert not any((repo / P05A_RESULT_PARENT / run).exists() for run in RESERVED)
    print(
        "P05A_EXECUTION "
        + _bytes(
            {
                "schema": "planar.paths.p05a.execution_observation.v1",
                "run_id": RUN,
                "shape": [5, 4, 16],
                "interrupted": interrupted,
                "science_sha256": SCIENCE,
                "source_revision": package.identity.source_revision,
                "attempts": measurements,
                "readback": inspected.measurement,
                "published_by": dict(package.published_by),
                "protected_locks": package.protected_locks,
                "manifest_sha256": package.manifest_sha256,
                "verified_shards": len(package.shards),
            }
        )
        .decode()
        .strip()
    )
    return package


def test_admitted_worker_replays_and_reads_seal(disposable):
    repo, authority = disposable
    with pytest.raises(ProductionResumeError, match="exact generated identity"):
        execute_diagnostic_phase(repo, RUN, authority, "independent_replay")
    generation = execute_diagnostic_phase(repo, RUN, authority, "generation")
    replay = execute_diagnostic_phase(
        repo,
        RUN,
        authority,
        "independent_replay",
        expected_identity=generation.identity,
    )
    package = _verify(repo, authority, [generation, replay], False)
    with pytest.raises(ProductionResumeError, match="finalized"):
        execute_diagnostic_phase(
            repo, RUN, authority, "generation", expected_identity=generation.identity
        )
    with pytest.raises(MeterUnavailable):
        readback_diagnostic_seal(repo, RUN, authority, generation.identity)
    assert package.root.joinpath("manifest.json").is_file()


def test_admitted_worker_resumes_interrupted_publication(disposable):
    repo, authority = disposable
    retained = None

    def interrupt(name):
        nonlocal retained
        retained = name
        raise DiagnosticPublicationInterrupted(name)

    interrupted = execute_diagnostic_phase(
        repo, RUN, authority, "generation", after_publication=interrupt
    )
    assert interrupted.meter.status == "interrupted"
    assert (
        interrupted.meter.custody_event_count == 1 and retained == "generation/primary"
    )
    output = repo / inspect_p05a_run(repo, RUN).registered_root
    first = output / dict(inspect_p05a_run(repo, RUN).expected_shards)[retained]
    identity = first.stat().st_ino, first.read_bytes()
    generation = execute_diagnostic_phase(
        repo, RUN, authority, "generation", expected_identity=interrupted.identity
    )
    assert generation.attempt.kind == "retry"
    assert (first.stat().st_ino, first.read_bytes()) == identity
    replay = execute_diagnostic_phase(
        repo,
        RUN,
        authority,
        "independent_replay",
        expected_identity=generation.identity,
    )
    package = _verify(repo, authority, [interrupted, generation, replay], True)
    assert dict(package.published_by)[retained] == interrupted.attempt.attempt_id
    proofs = package.retained_verifications
    assert (
        len(proofs) == 1 and proofs[0].retry_attempt_id == generation.attempt.attempt_id
    )


def test_paid_replay_recovery_and_cli_receipt(disposable, monkeypatch, capsys):
    from scripts import run_planar_p05a_diagnostic as cli
    from scripts.check_planar_p05a_timing_evidence import inspect_timing_evidence

    repo, authority = disposable
    root = repo / inspect_p05a_run(repo, RUN).registered_root
    generation = execute_diagnostic_phase(repo, RUN, authority, "generation")
    before = authority.path.read_bytes()
    head_before = authority.path.with_name(authority.path.name + ".head").read_bytes()
    with pytest.raises(ProductionResumeError, match="finalized package"):
        readback_diagnostic_seal(repo, RUN, authority, generation.identity)
    assert authority.path.read_bytes() == before
    assert (
        authority.path.with_name(authority.path.name + ".head").read_bytes()
        == head_before
    )

    class StopSeal(Exception):
        pass

    def stop_before_seal(*_):
        raise StopSeal

    def replay():
        return execute_diagnostic_phase(
            repo,
            RUN,
            authority,
            "independent_replay",
            expected_identity=generation.identity,
        )

    with monkeypatch.context() as patch:
        patch.setattr(RecoveryWriter, "seal", stop_before_seal)
        with pytest.raises(StopSeal):
            replay()

    def inventory():
        data = json.loads((root / "resume.json").read_bytes())
        attempts = data["p05a"]["attempts"]
        assert len(attempts) == 2 and all(
            row["receipt"]["status"] == "completed" for row in attempts
        )
        rows = {
            item["shard_id"]: (
                (root / item["path"]).stat().st_ino,
                (root / item["path"]).read_bytes(),
            )
            for item in data["completed_shards"]
        }
        assert len(rows) == 4
        return rows, attempts

    paid = inventory()
    assert not (root / "manifest.json").exists()
    publish = p05a_recovery._publish_without_replace

    def stop_after_link(staged, published):
        publish(staged, published)
        assert published == root / "manifest.json"
        raise StopSeal

    def no_worker(*_args, **_kwargs):
        pytest.fail("Recovering paid replay launched another metered worker")

    monkeypatch.setattr(p05a_execution, "_metered_phase", no_worker)
    with monkeypatch.context() as patch:
        patch.setattr(p05a_recovery, "_publish_without_replace", stop_after_link)
        with pytest.raises(StopSeal):
            replay()
    assert inventory() == paid
    assert (root / "manifest.json").exists()
    linked_authority = authority.path.read_bytes()
    with pytest.raises(ProductionResumeError, match="finalized package"):
        readback_diagnostic_seal(repo, RUN, authority, generation.identity)
    assert authority.path.read_bytes() == linked_authority
    result = replay()
    assert result.sealed and result.science_sha256 == generation.science_sha256
    assert inventory() == paid
    with pytest.raises(ProductionResumeError, match="unfinalized supervisor link"):
        replay()

    # A later review commit supports offline readback of a receipt. The one
    # paid reader must run on the exact original admission commit.
    subprocess.run(
        ["git", "commit", "--allow-empty", "-m", "Disposable later review"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    review = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo, text=True
    ).strip()
    try:
        before_review_attempt = authority.path.read_bytes()
        with pytest.raises(ProductionSourceError, match="executable revision changed"):
            readback_diagnostic_seal(repo, RUN, authority, generation.identity)
        assert authority.path.read_bytes() == before_review_attempt
    finally:
        subprocess.run(
            ["git", "update-ref", "HEAD", generation.identity.source_revision, review],
            cwd=repo,
            check=True,
            capture_output=True,
        )

    def readback():
        try:
            return readback_diagnostic_seal(repo, RUN, authority, generation.identity)
        except (MeterUnavailable, ProductionResumeError):
            return None

    with ThreadPoolExecutor(max_workers=2) as crew:
        readers = [crew.submit(readback) for _ in range(2)]
        (verification,) = [read for child in readers if (read := child.result())]
    assert verification.science_sha256 == SCIENCE

    key = repo.parent / "authority.key"
    key.write_bytes(b"v" * 32)
    key.chmod(0o600)
    monkeypatch.chdir(repo)
    before_retrieval = authority.path.read_bytes()
    evidence = inspect_timing_evidence(repo, authority, run_id=RUN)
    assert evidence["state"] == "verified"
    assert evidence["verified_unique_rows"] == 30
    for operation in ("identity", "generation", "independent_replay", "verify"):
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "p05a",
                "recover",
                RUN,
                "--authority",
                str(authority.path),
                "--key-file",
                str(key),
                "--receipt-for",
                operation,
            ],
        )
        cli.main()
        saved = json.loads(capsys.readouterr().out)
        assert saved["identity"] == asdict(generation.identity)
        if operation == "verify":
            assert saved["measurement"] == verification.measurement
        elif operation == "independent_replay":
            assert saved["sealed"] and saved["meter"]["status"] == "completed"
    assert authority.path.read_bytes() == before_retrieval
