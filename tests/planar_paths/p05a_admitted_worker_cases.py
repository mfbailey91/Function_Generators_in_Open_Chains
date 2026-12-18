"""Real registered disposable worker, retry, and independently metered readback."""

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
from inequality_mechanisms.experiments.planar_paths.p05a_execution import (
    DiagnosticPublicationInterrupted,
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
