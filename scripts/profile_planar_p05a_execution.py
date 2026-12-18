"""Observe only the disposable P05A qualification cases in fresh processes."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_memory import (
    PROCESS_TREE_CEILING,
    WATCHDOG_RESERVE,
)
from inequality_mechanisms.audits.p05a_qualification import (
    DIAGNOSTIC_SHAPES,
    PHASES,
    SUPPLEMENTS,
)
from inequality_mechanisms.audits.planar_p05a import (
    P05A_SOFTWARE_QUALIFICATION_ID,
    P05A_SOFTWARE_QUALIFICATION_SHAPE,
    P05A_SOFTWARE_QUALIFICATION_SHARDS,
)
from inequality_mechanisms.audits.v4_production_guard import P05A_RESULT_PARENT

_SCHEMA = "planar.paths.p05a.disposable_execution_measurements.v1"
# The admitted software fixture creates a Git index and can check out frozen
# blobs before the measured worker begins. Receipt parsing is tighter than the
# inherited per-file limit needed by this setup.
_FILE_LIMIT_BYTES = 128 * 1024**2
_RECEIPT_READ_BYTES = 8 * 1024**2
_PER_PROCESS_CPU_SECONDS = 120
_SETUP_WALL_SECONDS = 120
_PHASE_WALL_SECONDS = 180
_READBACK_WALL_SECONDS = 90
_POLL_SECONDS = 0.05
_EARLY_RSS_BYTES = PROCESS_TREE_CEILING - WATCHDOG_RESERVE
_NUMERICAL_THREADS = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "BLIS_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)
# Set both soft and hard limits in a single-threaded fresh interpreter before
# importing the fixture or its worker. No arbitrary command is a CLI input.
_LIMITED_PYTHON = (
    "import os,resource,sys; "
    "f=int(sys.argv[1]); c=int(sys.argv[2]); "
    "resource.setrlimit(resource.RLIMIT_FSIZE,(f,f)); "
    "resource.setrlimit(resource.RLIMIT_CPU,(c,c)); "
    "os.execv(sys.executable,[sys.executable,'-B',*sys.argv[3:]])"
)


@dataclass(frozen=True, slots=True)
class ProfileCase:
    node: str
    wall_seconds: int
    interrupted: bool


_WORKER_TESTS = "tests/planar_paths/test_p05a_admitted_worker.py"
_CASES = {
    "fresh_replay_and_readback": ProfileCase(
        f"{_WORKER_TESTS}::test_admitted_worker_replays_and_reads_seal",
        _SETUP_WALL_SECONDS + 2 * _PHASE_WALL_SECONDS + _READBACK_WALL_SECONDS,
        False,
    ),
    "forced_stop_and_retry": ProfileCase(
        f"{_WORKER_TESTS}::test_admitted_worker_resumes_interrupted_publication",
        _SETUP_WALL_SECONDS + 3 * _PHASE_WALL_SECONDS + _READBACK_WALL_SECONDS,
        True,
    ),
}
_PROTECTED_RUNS = {
    *DIAGNOSTIC_SHAPES,
    "p05a_calibration_v1",
    "p05a_deterministic_v1",
    "p05a_review_v1",
}
_FIXTURE_MARKER = b"P05A_EXECUTION "
_FIXTURE_SCHEMA = "planar.paths.p05a.execution_observation.v1"


@dataclass(frozen=True, slots=True)
class ProcessRow:
    pid: int
    parent: int
    group: int
    rss_bytes: int
    started: str

    @property
    def identity(self) -> tuple[int, str]:
        return self.pid, self.started


def _parse_process_table(output: str) -> dict[int, ProcessRow]:
    rows = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        pid, parent, group, rss, started = line.split(maxsplit=4)
        row = ProcessRow(int(pid), int(parent), int(group), 1024 * int(rss), started)
        if row.pid in rows or min(row.pid, row.parent, row.group, row.rss_bytes) < 0:
            raise ValueError("Invalid process table for disposable P05A observation")
        rows[row.pid] = row
    if not rows:
        raise ValueError("Empty process table for disposable P05A observation")
    return rows


def _process_table(ps: str) -> dict[int, ProcessRow]:
    completed = subprocess.run(
        [ps, "-A", "-o", "pid=,ppid=,pgid=,rss=,lstart="],
        text=True,
        capture_output=True,
        check=True,
        timeout=3,
    )
    return _parse_process_table(completed.stdout)


def _descendants(
    table: Mapping[int, ProcessRow],
    root_pid: int,
    seen: set[tuple[int, str]],
    *,
    root_alive: bool = True,
) -> dict[int, ProcessRow]:
    # Reparented rows remain observable only after an initial observation of
    # their original connection. The monitor cannot account for a missed fork.
    selected = {
        row.pid: row
        for row in table.values()
        if row.identity in seen
        or (root_alive and (row.pid == root_pid or row.group == root_pid))
    }
    while True:
        following = {
            row.pid: row
            for row in table.values()
            if row.pid not in selected and row.parent in selected
        }
        if not following:
            return selected
        selected.update(following)


def _signal_observed(
    rows: Mapping[int, ProcessRow], child: subprocess.Popen[bytes], ps: str
) -> None:
    # Each selected row is observed in the dedicated session or its ancestry.
    # A failed signal leaves cleanup unverified in the receipt.
    try:
        if child.returncode is None:
            os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if not rows:
        return
    try:
        current = _process_table(ps)
    except (ValueError, OSError, subprocess.SubprocessError):
        return
    for pid, row in rows.items():
        if pid == child.pid or (row.group == child.pid and child.returncode is None):
            continue
        if pid not in current or current[pid].identity != row.identity:
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            continue


def _profile(
    command: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    scratch: Path,
    wall_seconds: int,
    ps: str,
) -> dict[str, Any]:
    launch = [
        sys.executable,
        "-I",
        "-B",
        "-S",
        "-c",
        _LIMITED_PYTHON,
        str(_FILE_LIMIT_BYTES),
        str(_PER_PROCESS_CPU_SECONDS),
        *command,
    ]
    stdout, stderr = scratch / "stdout", scratch / "stderr"
    seen: set[tuple[int, str]] = set()
    peak_rss = observations = peak_processes = max_gap_ns = 0
    rows: dict[int, ProcessRow] = {}
    reasons: list[str] = []
    began = previous = time.monotonic_ns()
    utc = datetime.now(UTC).isoformat()
    hard_stop_ns: int | None = None
    with stdout.open("wb") as out, stderr.open("wb") as err:
        child = subprocess.Popen(
            launch,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
        try:
            while True:
                try:
                    rows = _descendants(_process_table(ps), child.pid, seen)
                except (ValueError, OSError, subprocess.SubprocessError):
                    if "process_table_unavailable" not in reasons:
                        reasons.append("process_table_unavailable")
                else:
                    sample = time.monotonic_ns()
                    max_gap_ns = max(max_gap_ns, sample - previous)
                    previous = sample
                    observations += 1
                    seen.update(row.identity for row in rows.values())
                    peak_processes = max(peak_processes, len(rows))
                    peak_rss = max(
                        peak_rss, sum(row.rss_bytes for row in rows.values())
                    )
                elapsed = time.monotonic_ns() - began
                if elapsed > wall_seconds * 10**9 and "wall" not in reasons:
                    reasons.append("wall")
                if peak_rss > _EARLY_RSS_BYTES and "sampled_rss" not in reasons:
                    reasons.append("sampled_rss")
                waited, wait_status, usage = os.wait4(child.pid, os.WNOHANG)
                if waited:
                    child.returncode = os.waitstatus_to_exitcode(wait_status)
                    break
                if reasons and hard_stop_ns is None:
                    hard_stop_ns = time.monotonic_ns()
                    try:
                        _signal_observed(rows, child, ps)
                    except PermissionError:
                        reasons.append("cleanup_signal_denied")
                if (
                    hard_stop_ns is not None
                    and time.monotonic_ns() - hard_stop_ns > 3 * 10**9
                ):
                    reasons.append("reap_unconfirmed")
                    break
                time.sleep(_POLL_SECONDS)
        except BaseException:
            try:
                _signal_observed(rows, child, ps)
                child.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
            raise

    ended = time.monotonic_ns()
    elapsed = ended - began
    max_gap_ns = max(max_gap_ns, ended - previous)
    after = None
    try:
        after = _descendants(
            _process_table(ps), child.pid, seen, root_alive=child.returncode is None
        )
    except (ValueError, OSError, subprocess.SubprocessError):
        reasons.append("final_process_table_unavailable")
    if after:
        reasons.append("observed_descendants_remain")
        try:
            _signal_observed(after, child, ps)
        except PermissionError:
            reasons.append("cleanup_signal_denied")
    if not peak_processes:
        reasons.append("empty_fixture_process_observation")
    captures = {"stdout": _capture(stdout), "stderr": _capture(stderr)}
    if any(record["receipt_errors"] for record in captures.values()):
        reasons.append("malformed_fixture_receipt")
    if not any(record["fixture_receipts"] for record in captures.values()):
        reasons.append("missing_fixture_receipt")
    return {
        "command": launch,
        "case_started_utc": utc,
        "usage_interpretation": "sampled RSS sum; kernel wait4 record for fixture",
        "returncode": child.returncode,
        "stop_reasons": reasons,
        "elapsed_ns": elapsed,
        "observations": observations,
        "distinct_process_identities_observed": len(seen),
        "observed_pids": sorted({pid for pid, _ in seen}),
        "peak_concurrent_processes_observed": peak_processes,
        "max_process_table_sample_gap_ns": max_gap_ns,
        "max_sampled_tree_rss_bytes": peak_rss,
        "observed_processes_remaining_after_reap": None
        if after is None
        else len(after),
        "kernel_reaped_fixture": (
            {
                "user_cpu_seconds": usage.ru_utime,
                "system_cpu_seconds": usage.ru_stime,
                "max_rss_bytes": int(usage.ru_maxrss)
                * (1 if sys.platform == "darwin" else 1024),
            }
            if child.returncode is not None
            else None
        ),
        "capture": captures,
        "case_status": "passed" if child.returncode == 0 and not reasons else "held",
    }


def _reject_nonfinite(value: str) -> None:
    raise ValueError(f"Nonfinite fixture receipt number {value}")


def _capture(path: Path) -> dict[str, Any]:
    size = path.stat().st_size
    with path.open("rb") as reader:
        data = reader.read(_RECEIPT_READ_BYTES + 1)
    receipts = []
    errors = []
    if size > _RECEIPT_READ_BYTES or len(data) > _RECEIPT_READ_BYTES:
        errors.append("capture exceeds the receipt parsing limit")
    elif len(data) != size:
        errors.append("capture size changed")
    for line in data.splitlines():
        record = line.lstrip(b".")
        if record.startswith(_FIXTURE_MARKER):
            try:
                payload = json.loads(
                    record[len(_FIXTURE_MARKER) :], parse_constant=_reject_nonfinite
                )
            except ValueError:
                errors.append("invalid fixture receipt JSON")
                continue
            if isinstance(payload, dict):
                receipts.append(payload)
            else:
                errors.append("invalid fixture receipt type")
    return {
        "bytes": size,
        "retained_prefix_bytes": len(data),
        "retained_prefix_sha256": hashlib.sha256(data).hexdigest(),
        "tail": data[-3000:].decode(errors="replace"),
        "fixture_receipts": receipts,
        "receipt_errors": errors,
    }


def _nonnegative_counts(record: Mapping[str, Any], fields: Sequence[str]) -> bool:
    return all(type(record.get(key)) is int and record[key] >= 0 for key in fields)


def _fixture_accounting_agrees(
    record: Mapping[str, Any], observed_pids: object, interrupted: bool
) -> bool:
    attempts = record["attempts"]
    reader = record["readback"]
    if (
        reader.get("manifest_sha256") != record["manifest_sha256"]
        or reader.get("science_sha256") != record["science_sha256"]
        or reader.get("verifier_revision") != record["source_revision"]
        or not _nonnegative_counts(
            reader,
            (
                "cpu_microseconds",
                "input_bytes",
                "capture_bytes",
                "observed_rss_bytes",
                "sampled_parent_and_worker_rss_bytes",
            ),
        )
    ):
        return False
    seconds = reader.get("wall_seconds")
    if (
        type(seconds) not in (int, float)
        or seconds < 0
        or (type(seconds) is float and not math.isfinite(seconds))
    ):
        return False

    ids = []
    pids = [reader["worker_pid"]]
    for row in attempts:
        attempt, meter, child = (row.get(key) for key in ("attempt", "meter", "child"))
        if not all(isinstance(part, dict) for part in (attempt, meter, child)):
            return False
        if (
            not isinstance(attempt.get("attempt_id"), str)
            or not attempt["attempt_id"]
            or meter.get("attempt_id") != attempt["attempt_id"]
            or not isinstance(attempt.get("binding_sha256"), str)
            or meter.get("binding_sha256") != attempt["binding_sha256"]
            or not _nonnegative_counts(attempt, ("cpu_cap_microseconds",))
            or not _nonnegative_counts(
                meter,
                (
                    "cpu_microseconds",
                    "retained_bytes",
                    "temporary_bytes",
                    "combined_bytes",
                    "rss_bytes",
                    "custody_event_count",
                ),
            )
            or not _nonnegative_counts(
                child, ("pid", "cpu_microseconds", "rss_bytes", "wall_ns")
            )
            or child["pid"] == 0
            or not (
                child["cpu_microseconds"]
                <= meter["cpu_microseconds"]
                <= attempt["cpu_cap_microseconds"]
            )
        ):
            return False
        ids.append(attempt["attempt_id"])
        pids.append(child["pid"])

    if (
        len(set(ids)) != len(ids)
        or len(set(pids)) != len(pids)
        or not isinstance(observed_pids, list)
        or not all(type(pid) is int and pid > 0 for pid in observed_pids)
        or not set(pids) <= set(observed_pids)
    ):
        return False
    publishers = record.get("published_by")
    return isinstance(publishers, dict) and publishers == {
        "generation/primary": ids[0],
        "generation/timed": ids[1] if interrupted else ids[0],
        "independent_replay/primary": ids[-1],
        "independent_replay/timed": ids[-1],
    }


def _fixture_receipt(
    case: Mapping[str, Any], expected: ProfileCase
) -> dict[str, Any] | None:
    records = [
        record
        for stream in case["capture"].values()
        for record in stream["fixture_receipts"]
    ]
    if len(records) != 1:
        return None
    (record,) = records
    if not isinstance(record, dict):
        return None
    attempts = record.get("attempts")
    readback = record.get("readback")
    published_by = record.get("published_by")
    if (
        record.get("schema") != _FIXTURE_SCHEMA
        or record.get("run_id") != P05A_SOFTWARE_QUALIFICATION_ID
        or record.get("shape") != list(P05A_SOFTWARE_QUALIFICATION_SHAPE)
        or record.get("interrupted") is not expected.interrupted
        or record.get("verified_shards") != len(P05A_SOFTWARE_QUALIFICATION_SHARDS)
        or not isinstance(published_by, dict)
        or published_by.keys() != P05A_SOFTWARE_QUALIFICATION_SHARDS.keys()
        or type(record.get("protected_locks")) is not int
        or record["protected_locks"] <= 0
        or not isinstance(attempts, list)
        or not isinstance(readback, dict)
        or readback.get("status") != "completed"
        or type(readback.get("worker_pid")) is not int
        or readback["worker_pid"] <= 0
        or any(
            not isinstance(record.get(key), str)
            or len(record[key]) != length
            or not re.fullmatch(r"[0-9a-f]+", record[key])
            for key, length in (
                ("manifest_sha256", 64),
                ("science_sha256", 64),
                ("source_revision", 40),
            )
        )
    ):
        return None
    successes = [
        ("generation", "retry" if expected.interrupted else "initial", "completed"),
        ("independent_replay", "initial", "completed"),
    ]
    expected_attempts = (
        [("generation", "initial", "interrupted"), *successes]
        if expected.interrupted
        else successes
    )
    try:
        actual_attempts = [
            (row["attempt"]["phase"], row["attempt"]["kind"], row["meter"]["status"])
            for row in attempts
        ]
    except (KeyError, TypeError):
        return None
    if actual_attempts != expected_attempts or not _fixture_accounting_agrees(
        record, case.get("observed_pids"), expected.interrupted
    ):
        return None
    return record


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def _environment(repo: Path, scratch: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTEST_ADDOPTS", None)
    env.pop("PYTEST_PLUGINS", None)
    env.update({name: "1" for name in _NUMERICAL_THREADS})
    env.update(
        PYTHONDONTWRITEBYTECODE="1",
        MPLBACKEND="Agg",
        MPLCONFIGDIR=str(scratch / "matplotlib"),
        PYTHONPATH=os.pathsep.join(
            filter(
                None,
                [
                    str(repo / "src"),
                    str(repo / "tests/planar_paths"),
                    env.get("PYTHONPATH"),
                ],
            )
        ),
    )
    return env


def profile_cases(repo: Path, names: Sequence[str]) -> dict[str, Any]:
    revision = _git(repo, "rev-parse", "HEAD")
    if _git(repo, "status", "--porcelain"):
        raise ValueError("P05A profiling requires a clean disposable-source candidate")
    if not names or len(names) != len(set(names)) or not set(names) <= _CASES.keys():
        raise ValueError("P05A profiling accepts unique fixed disposable cases")
    roots = [repo / P05A_RESULT_PARENT / run_id for run_id in _PROTECTED_RUNS]
    if any(path.exists() or path.is_symlink() for path in roots):
        raise ValueError("A reserved P05A diagnostic output root is already occupied")
    ps = shutil.which("ps")
    if ps is None:
        raise ValueError("No process-table reader is available")
    try:
        _process_table(ps)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise ValueError("The process table is unavailable before profiling") from exc
    scratch_parent = Path("/tmp").resolve(strict=True)
    if scratch_parent.is_relative_to(repo.resolve()):
        raise ValueError("P05A profiling scratch must be outside the checkout")
    cases = {}
    sciences = set()
    with tempfile.TemporaryDirectory(
        prefix="p05a-disposable-profile-", dir=scratch_parent
    ) as tmp:
        scratch = Path(tmp)
        env = _environment(repo, scratch)
        for name in names:
            selected = _CASES[name]
            target = scratch / name
            target.mkdir()
            cases[name] = _profile(
                [
                    "-m",
                    "pytest",
                    "-q",
                    "-s",
                    "-p",
                    "no:cacheprovider",
                    "--tb=short",
                    f"--basetemp={target / 'isolated'}",
                    selected.node,
                ],
                repo,
                env,
                target,
                selected.wall_seconds,
                ps,
            )
            case = cases[name]
            receipt = _fixture_receipt(case, selected)
            if receipt is None:
                case["case_status"] = "held"
                case["stop_reasons"].append("disposable_execution_receipt_mismatch")
            else:
                sciences.add(receipt["science_sha256"])
                case["readback_worker_observed"] = (
                    receipt["readback"]["worker_pid"] in case["observed_pids"]
                )
            if (
                _git(repo, "rev-parse", "HEAD") != revision
                or _git(repo, "status", "--porcelain")
                or any(path.exists() or path.is_symlink() for path in roots)
            ):
                raise ValueError(
                    "Source or reserved diagnostic roots changed during profiling"
                )
    if len(sciences) > 1:
        for case in cases.values():
            case["case_status"] = "held"
            case["stop_reasons"].append("disposable_science_digests_differ")
    return {
        "schema_version": _SCHEMA,
        "status": (
            "observed"
            if all(case["case_status"] == "passed" for case in cases.values())
            else "held"
        ),
        "purpose": "disposable_software_fixture_observations",
        "source_revision": revision,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": sys.version,
        "thread_environment": {name: env[name] for name in _NUMERICAL_THREADS},
        "cases": cases,
        "locally_enforced_limits": {
            "hard_per_file_bytes": _FILE_LIMIT_BYTES,
            "hard_wrapper_stdout_and_stderr_bytes": 2 * _FILE_LIMIT_BYTES,
            "hard_per_process_cpu_seconds": _PER_PROCESS_CPU_SECONDS,
        },
        "configured_observation_limits": {
            "receipt_read_bytes_per_capture": _RECEIPT_READ_BYTES,
            "setup_wall_allowance_seconds": _SETUP_WALL_SECONDS,
            "fixture_phase_wall_allowance_seconds": _PHASE_WALL_SECONDS,
            "fixture_readback_wall_allowance_seconds": _READBACK_WALL_SECONDS,
            "poll_seconds": _POLL_SECONDS,
            "early_stop_sampled_rss_bytes": _EARLY_RSS_BYTES,
            "process_tree_target_bytes": PROCESS_TREE_CEILING,
            "watchdog_reserve_bytes": WATCHDOG_RESERVE,
            "per_case_wall_seconds": {
                name: _CASES[name].wall_seconds for name in names
            },
        },
        "unqualified_registered_memory": {
            "registered_shapes": DIAGNOSTIC_SHAPES,
            "missing_phase_supplements": {phase: SUPPLEMENTS for phase in PHASES},
            "missing_poll_and_cleanup_growth_bounds": list(PHASES),
            "all_descendants_and_unsampled_peaks": "not_established",
            "sealed_readback_process_tree_bound": "not_established",
        },
        "production_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", choices=sorted(_CASES))
    args = parser.parse_args()
    names = tuple(dict.fromkeys(args.case or list(_CASES)))
    try:
        report = profile_cases(Path(__file__).resolve().parents[1], names)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(
            json.dumps(
                {
                    "schema_version": _SCHEMA,
                    "status": "held",
                    "error": str(exc),
                    "production_authorized": False,
                }
            )
        )
        return 1
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return int(
        any(case["case_status"] != "passed" for case in report["cases"].values())
    )


if __name__ == "__main__":
    raise SystemExit(main())
