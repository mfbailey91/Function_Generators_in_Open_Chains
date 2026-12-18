"""The disposable probe reports what the host can actually establish."""

import errno
import os
import shutil
from pathlib import Path

import pytest
from scripts import profile_planar_p05a_execution as profile


def test_process_sample_accounts_for_children_and_known_reparented_workers():
    rows = profile._parse_process_table(
        "\n"
        "50 1 50 1 Mon Jan 1 00:00:00 2026\n"
        "51 50 51 2 Mon Jan 1 00:00:01 2026\n"
        "52 51 52 3 Mon Jan 1 00:00:02 2026\n"
        "53 1 53 4 Mon Jan 1 00:00:03 2026\n"
        "54 1 54 5 Mon Jan 1 00:00:04 2026\n"
        "55 1 50 6 Mon Jan 1 00:00:05 2026\n"
    )
    known = {rows[53].identity, (54, "Mon Jan 1 00:00:00 2026")}
    observed = profile._descendants(rows, 50, known)
    assert set(observed) == {50, 51, 52, 53, 55}
    assert sum(row.rss_bytes for row in observed.values()) == 16 * 1024


def test_fresh_wrapper_carries_kernel_limits_and_audits_capture(tmp_path, monkeypatch):
    monkeypatch.setattr(profile, "_process_table", lambda _: {})

    def observe_fixture(_table, pid, _seen, *, root_alive=True):
        return (
            {pid: profile.ProcessRow(pid, 0, pid, 1024, "known")} if root_alive else {}
        )

    monkeypatch.setattr(profile, "_descendants", observe_fixture)
    worker = """
import errno
import json
import os
import resource
import sys

limits = {
    "hard_fsize": resource.getrlimit(resource.RLIMIT_FSIZE)[1],
    "hard_cpu": resource.getrlimit(resource.RLIMIT_CPU)[1],
}
try:
    os.ftruncate(sys.stderr.fileno(), limits["hard_fsize"] + 1)
except OSError as error:
    limits["capture_limit_errno"] = error.errno
assert limits["capture_limit_errno"] == errno.EFBIG
print("P05A_EXECUTION " + json.dumps(limits))
"""
    result = profile._profile(
        ["-c", worker], tmp_path, os.environ, tmp_path, 5, "unused"
    )
    assert result["case_status"] == "passed"
    assert result["returncode"] == 0
    assert result["kernel_reaped_fixture"]["max_rss_bytes"] > 0
    assert result["capture"]["stderr"]["bytes"] == 0
    assert result["capture"]["stdout"]["fixture_receipts"] == [
        {
            "hard_fsize": profile._CAPTURE_FILE_BYTES,
            "hard_cpu": profile._PER_PROCESS_CPU_SECONDS,
            "capture_limit_errno": errno.EFBIG,
        }
    ]


@pytest.mark.parametrize(
    "payload",
    ["plain text", "P05A_EXECUTION invalid", 'P05A_EXECUTION {"invalid": NaN}'],
)
def test_clean_exit_without_a_valid_execution_receipt_is_held(
    tmp_path, monkeypatch, payload
):
    monkeypatch.setattr(profile, "_process_table", lambda _: {})
    result = profile._profile(
        ["-c", f"print({payload!r})"], tmp_path, os.environ, tmp_path, 5, "unused"
    )
    assert result["returncode"] == 0
    assert result["case_status"] == "held"
    assert "missing_fixture_receipt" in result["stop_reasons"]


def test_table_failure_prevents_workflow_launch(tmp_path, monkeypatch):
    monkeypatch.setattr(
        profile,
        "_git",
        lambda _repo, command, *_: "example" if command == "rev-parse" else "",
    )
    monkeypatch.setattr(shutil, "which", lambda _: "/bin/ps")
    monkeypatch.setattr(profile, "P05A_RESULT_PARENT", Path("results"))

    def unavailable(_):
        raise PermissionError()

    monkeypatch.setattr(profile, "_process_table", unavailable)
    monkeypatch.setattr(
        profile,
        "_profile",
        lambda *_: pytest.fail("work must not start without the process observer"),
    )
    with pytest.raises(ValueError, match="unavailable before profiling"):
        profile.profile_cases(tmp_path, ["fresh_replay_and_readback"])


def test_profile_rejects_successful_report_for_wrong_registered_lifecycle():
    record = {
        "schema": profile._FIXTURE_SCHEMA,
        "run_id": "p05a_software_qualification_v1",
        "shape": [5, 4, 16],
        "source_revision": "a" * 40,
        "manifest_sha256": "b" * 64,
        "science_sha256": "c" * 64,
        "verified_shards": 4,
        "published_by": dict.fromkeys(profile.P05A_SOFTWARE_QUALIFICATION_SHARDS, "x"),
        "protected_locks": 36,
        "interrupted": False,
        "readback": {"status": "completed", "worker_pid": 9},
        "attempts": [
            {
                "attempt": {"phase": phase, "kind": "initial"},
                "meter": {"status": "completed"},
            }
            for phase in profile.PHASES
        ],
    }
    case = {"capture": {"stdout": {"fixture_receipts": [record]}}}
    expected = profile._CASES["fresh_replay_and_readback"]
    assert profile._fixture_receipt(case, expected) == record
    assert (
        profile._fixture_receipt(case, profile._CASES["forced_stop_and_retry"]) is None
    )
    record["shape"] = [65, 32, 512]
    assert profile._fixture_receipt(case, expected) is None
