"""The disposable probe reports what the host can actually establish."""

import errno
import json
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
            "hard_fsize": profile._FILE_LIMIT_BYTES,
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


@pytest.mark.parametrize(
    ("case_name", "change", "accepted"),
    [
        ("fresh_replay_and_readback", "unchanged", True),
        ("forced_stop_and_retry", "unchanged", True),
        ("fresh_replay_and_readback", "shape", False),
        ("forced_stop_and_retry", "publisher", False),
        ("fresh_replay_and_readback", "manifest_sha256", False),
        ("fresh_replay_and_readback", "science_sha256", False),
        ("fresh_replay_and_readback", "verifier_revision", False),
        ("fresh_replay_and_readback", "negative_spending", False),
        ("fresh_replay_and_readback", "unobserved_worker", False),
        ("fresh_replay_and_readback", "shared_pid", False),
        ("fresh_replay_and_readback", "nonfinite_time", False),
    ],
)
def test_profile_reconciles_disposable_native_receipt(case_name, change, accepted):
    recorded = (
        Path(__file__).resolve().parents[2]
        / "docs/software/planning/codex/PLANAR_P05A/admitted_execution/verification"
        / "execution-49b26481.json"
    )
    case = json.loads(recorded.read_bytes())["cases"][case_name]
    (record,) = case["capture"]["stdout"]["fixture_receipts"]
    reader = record["readback"]
    attempt = record["attempts"][0]
    if change == "shape":
        record["shape"] = [65, 32, 512]
    elif change == "publisher":
        record["published_by"]["generation/primary"] = "attempt_0002"
    elif change in {"manifest_sha256", "science_sha256", "verifier_revision"}:
        reader[change] = "0" * len(reader[change])
    elif change == "negative_spending":
        attempt["meter"]["cpu_microseconds"] = -1
    elif change == "unobserved_worker":
        case["observed_pids"].remove(attempt["child"]["pid"])
    elif change == "shared_pid":
        reader["worker_pid"] = attempt["child"]["pid"]
    elif change == "nonfinite_time":
        reader["wall_seconds"] = float("inf")
    assert (
        profile._fixture_receipt(case, profile._CASES[case_name]) is record
    ) is accepted
