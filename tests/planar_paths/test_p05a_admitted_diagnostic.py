"""Numerical phases over a committed disposable P05A admission."""

from __future__ import annotations

import json

import pytest
from p05a4_rehearsal_fixture import REPO
from p05a_software_qualification_fixture import reserved_test_repo

from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    load_admitted_diagnostic_scope,
    run_admitted_diagnostic,
    verify_admitted_diagnostic,
)


@pytest.mark.parametrize(
    "run_id",
    [
        "p05a_probe_spatial_v1",
        "p05a_probe_timing_v1",
        "p05a_probe_timing_v2",
        "p05a_probe_timing_v3",
    ],
)
def test_reserved_diagnostics_cannot_load_worker_or_reader_scope(
    run_id, tmp_path
) -> None:
    repo = reserved_test_repo(REPO, tmp_path, run_id)
    for read_only in (False, True):
        with pytest.raises(RunAdmissionError, match="reserved"):
            load_admitted_diagnostic_scope(repo, run_id, read_only=read_only)


def test_admitted_phases_prove_same_science_once_and_read_back(tmp_path):
    from p05a_software_qualification_fixture import create_p05a_software_qualification

    from inequality_mechanisms.audits.planar_p05a import P05A_SOFTWARE_QUALIFICATION_ID

    repo = create_p05a_software_qualification(REPO, tmp_path / "qualification")
    run_id = P05A_SOFTWARE_QUALIFICATION_ID
    scope = load_admitted_diagnostic_scope(repo, run_id)
    events = {"generation": [], "independent_replay": []}
    shards = {}
    identities = {}
    for phase, stream in events.items():
        shards[phase], identities[phase] = run_admitted_diagnostic(
            scope, phase, emit=stream.append
        )
        assert set(shards[phase]) == {f"{phase}/primary", f"{phase}/timed"}
        timed = json.loads(shards[phase][f"{phase}/timed"])
        assert len(timed["rows"]) == 12
        assert timed["contract_sha256"] == scope.contracts[phase].digest
        # The worker's verification happens once per timed slot. Readback has
        # its own fresh proof and is intentionally charged separately.
        proof_events = [e for e in stream if e["event"] == "p05a_timing_proof"]
        assert len(proof_events) == 12
        assert all(e["diagnostic_phase"] == phase for e in proof_events)

    assert identities["generation"] == identities["independent_replay"]
    assert identities["generation"] == (
        "e4714cc597f974f5c420ed40654c46686d2cdc768cc1aab5cfa6623fb01bfe03"
    )
    assert (
        scope.contracts["generation"].digest
        != scope.contracts["independent_replay"].digest
    )
    reader = load_admitted_diagnostic_scope(repo, run_id, read_only=True)
    with pytest.raises(ValueError, match="read-only scope"):
        run_admitted_diagnostic(reader, "generation", emit=lambda _: None)
    for phase, stream in events.items():
        assert (
            verify_admitted_diagnostic(
                reader, phase, shards[phase], events=stream, emit=lambda _: None
            )
            == identities[phase]
        )

    with pytest.raises(ValueError, match="phase roster"):
        verify_admitted_diagnostic(
            reader,
            "generation",
            shards["independent_replay"],
            events=events["independent_replay"],
            emit=lambda _: None,
        )
    assert not (repo / scope.admission.registered_root).exists()
