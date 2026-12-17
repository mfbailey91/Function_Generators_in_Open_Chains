"""Durable, append-only transactions for a positively admitted P05A package.

The source-owned meter reader must independently authenticate a settlement for
the exact attempt. A killed process with no verifiable settlement leaves the
package held. These transactions do not launch numerical work or grant budget.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from inequality_mechanisms.audits.planar_p05a import (
    inspect_p05a_run,
    preflight_p05a_fresh,
    preflight_p05a_resume,
    verify_p05a_admitted_inputs,
)
from inequality_mechanisms.audits.planar_paths import RunInput
from inequality_mechanisms.audits.v4_production_guard import (
    MAX_PRODUCTION_METADATA_BYTES,
    MAX_PRODUCTION_SHARD_BYTES,
    P05A_MISSION_REL,
    P05A_RESUME_SCHEMA,
    ProductionIdentity,
    ProductionResumeError,
    VerifiedShard,
    _assert_mission_branch,
    _assert_no_symlink_components,
    _bounded_tree_members,
    _duplicate_safe_json,
    _git,
    _parent_directories,
    _resolve_registered_destination,
    _validate_production_identity,
    load_mission_registry,
    sha256_file,
    verify_mission_locks,
)

_RECEIPT_SCHEMA = "planar.paths.package.p05a.v1"
_NEXT = Path(".v4_pending/resume.json.next")
_STAGED_SHARD = Path(".v4_pending/shard.partial")
_STAGED_MANIFEST = Path(".v4_pending/manifest.json.partial")
_MANIFEST = Path("manifest.json")
_LEDGER = Path("resume.json")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_PEAK_FIELDS = ("retained_bytes", "temporary_bytes", "combined_bytes", "rss_bytes")


@dataclass(frozen=True, slots=True)
class RecoveryLimits:
    """Registered aggregate and per-package limits for checkpointed execution."""

    cpu_microseconds: int
    retained_bytes: int
    temporary_bytes: int
    combined_bytes: int
    rss_bytes: int
    max_attempts: int

    def __post_init__(self) -> None:
        if (
            any(type(value) is not int or value <= 0 for value in asdict(self).values())
            or self.combined_bytes < self.retained_bytes
            or self.combined_bytes < self.temporary_bytes
            or self.rss_bytes > 2**31
        ):
            raise ProductionResumeError("invalid registered recovery limits")


@dataclass(frozen=True, slots=True)
class AttemptRequest:
    """Operands an independent meter receipt must authenticate."""

    attempt_id: str
    binding_sha256: str
    cpu_cap_microseconds: int


@dataclass(frozen=True, slots=True)
class MeterReceipt:
    """Verified external meter output, with CPU rounded upward to microseconds."""

    attempt_id: str
    binding_sha256: str
    status: Literal["completed", "interrupted", "censored", "failed"]
    cpu_microseconds: int
    retained_bytes: int
    temporary_bytes: int
    combined_bytes: int
    rss_bytes: int
    journal_sha256: str


ReadMeter = Callable[[AttemptRequest], MeterReceipt | None]


def _bytes(payload: object) -> bytes:
    return (
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode()


def _require(condition: object, message: str) -> None:
    if not condition:
        raise ProductionResumeError(message)


def _sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _ensure_dirs(root: Path, parent: Path) -> None:
    _assert_no_symlink_components(root, parent, label="P05A package directory")
    for part in parent.relative_to(root).parts:
        next_dir = root / part
        if not next_dir.exists():
            next_dir.mkdir(mode=0o700)
            _sync_dir(root)
        root = next_dir


@contextmanager
def _locked(root: Path) -> Iterator[int]:
    """Use the directory inode as the lock so a crash leaves no stale lock file."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ProductionResumeError("P05A requires an exclusive writer") from exc
        yield fd
    finally:
        os.close(fd)


def _inode(path: Path) -> list[int]:
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode), f"unsafe P05A file {path.name}")
    return [info.st_dev, info.st_ino]


def _create_file(path: Path) -> int:
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)


def _write_shard_payload(fd: int, data: bytes) -> None:
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _write_manifest_draft(path: Path, data: bytes) -> None:
    _write_shard_payload(_create_file(path), data)
    _sync_dir(path.parent)


def _publish_without_replace(source: Path, destination: Path) -> None:
    os.link(source, destination, follow_symlinks=False)
    _sync_dir(destination.parent)


def _binding(payload: Mapping[str, Any]) -> str:
    contract = {
        key: payload[key]
        for key in (
            "schema_version",
            "mission_id",
            "registered_root",
            "identity",
            "expected_shards",
        )
    }
    contract["limits"] = payload["p05a"]["limits"]
    return hashlib.sha256(_bytes(contract)).hexdigest()


def _verified_charge(
    entry: Mapping[str, Any], read_meter: ReadMeter, limits: RecoveryLimits
) -> MeterReceipt:
    request = AttemptRequest(**entry["request"])
    receipt = read_meter(request)
    _require(
        receipt is not None, f"P05A attempt {request.attempt_id} spending is unknown"
    )
    assert receipt is not None
    _require(
        receipt.attempt_id == request.attempt_id
        and receipt.binding_sha256 == request.binding_sha256
        and receipt.status in {"completed", "interrupted", "censored", "failed"}
        and isinstance(receipt.journal_sha256, str)
        and _SHA256.fullmatch(receipt.journal_sha256)
        and all(
            type(value) is int and 0 <= value <= cap
            for value, cap in (
                (receipt.cpu_microseconds, request.cpu_cap_microseconds),
                (receipt.retained_bytes, limits.retained_bytes),
                (receipt.temporary_bytes, limits.temporary_bytes),
                (receipt.combined_bytes, limits.combined_bytes),
                (receipt.rss_bytes, limits.rss_bytes),
            )
        )
        and 0 < receipt.cpu_microseconds
        and 0 < receipt.rss_bytes
        and receipt.combined_bytes
        >= max(receipt.retained_bytes, receipt.temporary_bytes),
        "P05A meter receipt is inconsistent with the exact attempt or resource caps",
    )
    if entry["receipt"] is not None:
        _require(
            entry["receipt"] == asdict(receipt), "P05A recorded meter receipt changed"
        )
    return receipt


def _finish_pending(payload: dict[str, Any]) -> None:
    pending, state = payload["pending_shard"], payload["p05a"]
    if state["pending_sha256"] is not None and state["pending_published"]:
        payload["completed_shards"].append(
            {
                "shard_id": pending["shard_id"],
                "path": pending["path"],
                "sha256": state["pending_sha256"],
            }
        )
        payload["completed_shards"].sort(key=lambda item: item["shard_id"])
    else:
        state["shard_attempts"].pop(pending["shard_id"])
    payload["pending_shard"] = None
    state.update(pending_sha256=None, pending_inode=None, pending_published=False)


class RecoveryWriter:
    """An exclusive writer with immutable result members and a mutable ledger."""

    def __init__(
        self,
        root: Path,
        fd: int,
        payload: dict[str, Any],
        limits: RecoveryLimits,
        read_meter: ReadMeter,
    ) -> None:
        self._root, self._fd, self._payload = root, fd, payload
        self._limits, self._read_meter = limits, read_meter

    @property
    def missing_shards(self) -> tuple[str, ...]:
        present = {row["shard_id"] for row in self._payload["completed_shards"]}
        return tuple(
            item["shard_id"]
            for item in self._payload["expected_shards"]
            if item["shard_id"] not in present
        )

    @property
    def spent_cpu_microseconds(self) -> int:
        result = self._state["spent_cpu_microseconds"]
        assert type(result) is int
        return result

    @property
    def _state(self) -> dict[str, Any]:
        value = self._payload["p05a"]
        assert isinstance(value, dict)
        return value

    def _assert_locked_root(self) -> None:
        live = self._root.lstat()
        held = os.fstat(self._fd)
        _require(
            live.st_dev == held.st_dev
            and live.st_ino == held.st_ino
            and stat.S_ISDIR(live.st_mode),
            "P05A writer root was replaced",
        )

    def _budget_growth(self, *, retained: int = 0, temporary: int = 0) -> None:
        self._assert_locked_root()
        files, _ = _bounded_tree_members(self._root)
        for path in files:
            size = (self._root / path).lstat().st_size
            if Path(path).parts[0] == ".v4_pending":
                temporary += size
            else:
                retained += size
        _require(
            retained <= self._limits.retained_bytes
            and temporary <= self._limits.temporary_bytes
            and retained + temporary <= self._limits.combined_bytes,
            "P05A archive storage budget exhausted",
        )

    def _checkpoint(self, *, fresh: bool = False) -> None:
        data = _bytes(self._payload)
        _require(len(data) <= MAX_PRODUCTION_METADATA_BYTES, "P05A ledger is too large")
        self._budget_growth(temporary=len(data))
        stage, ledger = self._root / _NEXT, self._root / _LEDGER
        _assert_no_symlink_components(self._root, stage, label="P05A checkpoint")
        _write_shard_payload(_create_file(stage), data)
        if fresh:
            self._budget_growth(retained=len(data))
            _publish_without_replace(stage, ledger)
            stage.unlink()
        else:
            _inode(ledger)
            files, _ = _bounded_tree_members(self._root)
            retained = sum(
                (self._root / path).lstat().st_size
                for path in files
                if Path(path).parts[0] != ".v4_pending"
            )
            _require(
                retained - ledger.stat().st_size + len(data)
                <= self._limits.retained_bytes,
                "P05A ledger cannot fit the retained budget",
            )
            os.replace(stage, ledger)
            _sync_dir(self._root)
        _sync_dir(stage.parent)

    def _active(self) -> dict[str, Any] | None:
        attempts = self._state["attempts"]
        if not attempts or attempts[-1]["receipt"] is not None:
            return None
        active = attempts[-1]
        assert isinstance(active, dict)
        return active

    def begin_attempt(self, cpu_cap_microseconds: int) -> AttemptRequest:
        """Persist an exact reservation before the source-owned worker can run."""
        _require(not self._state["terminal"], "P05A terminal attempt cannot run")
        _require(self.missing_shards, "P05A package has no missing work")
        _require(self._active() is None, "P05A attempt has unsettled spending")
        _require(
            type(cpu_cap_microseconds) is int
            and 0
            < cpu_cap_microseconds
            <= self._limits.cpu_microseconds - self.spent_cpu_microseconds
            and len(self._state["attempts"]) < self._limits.max_attempts,
            "P05A attempt budget exhausted",
        )
        ordinal = len(self._state["attempts"]) + 1
        request = AttemptRequest(
            f"attempt_{ordinal:04d}", _binding(self._payload), cpu_cap_microseconds
        )
        self._state["attempts"].append({"request": asdict(request), "receipt": None})
        self._checkpoint()
        return request

    def publish(self, shard_id: str, data: bytes) -> None:
        """Record an in-flight file, sync its exact bytes, and publish once."""
        active = self._active()
        _require(active is not None, "P05A shard needs an active metered attempt")
        assert active is not None
        _require(not self._state["terminal"], "P05A terminal package cannot append")
        _require(self._payload["pending_shard"] is None, "P05A has an in-flight shard")
        _require(shard_id in self.missing_shards, "P05A shard is unknown or completed")
        _require(
            isinstance(data, bytes) and len(data) <= MAX_PRODUCTION_SHARD_BYTES,
            "P05A scientific shard exceeds its format ceiling",
        )
        paths = {
            entry["shard_id"]: entry["path"]
            for entry in self._payload["expected_shards"]
        }
        path = self._root / paths[shard_id]
        temp = self._root / _STAGED_SHARD
        _assert_no_symlink_components(self._root, path, label="P05A shard")
        _assert_no_symlink_components(self._root, temp, label="P05A pending shard")
        _require(not path.exists() and not temp.exists(), "P05A shard path is occupied")
        self._budget_growth(retained=len(data), temporary=len(data))
        self._payload["pending_shard"] = {
            "shard_id": shard_id,
            "path": paths[shard_id],
            "temp_path": _STAGED_SHARD.as_posix(),
        }
        self._state["shard_attempts"][shard_id] = active["request"]["attempt_id"]
        self._checkpoint()
        # Commit the staged inode before making any partial scientific write.
        fd = _create_file(temp)
        try:
            _sync_dir(temp.parent)
            self._state["pending_inode"] = _inode(temp)
            self._checkpoint()
        except BaseException:
            os.close(fd)
            raise
        _write_shard_payload(fd, data)
        self._state["pending_sha256"] = sha256_file(
            temp, max_bytes=MAX_PRODUCTION_SHARD_BYTES
        )
        self._checkpoint()
        _ensure_dirs(self._root, path.parent)
        self._budget_growth(retained=len(data))
        _publish_without_replace(temp, path)
        self._state["pending_published"] = True
        temp.unlink()
        _sync_dir(temp.parent)
        _finish_pending(self._payload)
        self._checkpoint()

    def settle_attempt(self) -> MeterReceipt:
        """Persist the independently recovered charge for the active attempt."""
        active = self._active()
        _require(active is not None, "P05A has no active attempt to settle")
        assert active is not None
        receipt = _verified_charge(active, self._read_meter, self._limits)
        self._record_receipt(active, receipt)
        self._checkpoint()
        return receipt

    def _record_receipt(self, entry: dict[str, Any], receipt: MeterReceipt) -> None:
        _require(
            all(
                prior["receipt"] is None
                or prior["receipt"]["journal_sha256"] != receipt.journal_sha256
                for prior in self._state["attempts"]
            ),
            "P05A meter journal was reused",
        )
        self._state["spent_cpu_microseconds"] += receipt.cpu_microseconds
        for name in _PEAK_FIELDS:
            self._state["peak_metered"][name] = max(
                self._state["peak_metered"][name], getattr(receipt, name)
            )
        entry["receipt"] = asdict(receipt)
        if receipt.status == "censored":
            self._state["terminal"] = {"status": "censored", "reason": "metered censor"}

    def seal(self, status: Literal["completed", "censored"], reason: str) -> None:
        """Publish an immutable terminal marker; a seal can never be reopened."""
        _require(
            status in {"completed", "censored"} and bool(reason), "invalid P05A seal"
        )
        _require(self._active() is None, "P05A cannot seal without verified spending")
        _require(
            self._payload["pending_shard"] is None, "P05A cannot seal pending writes"
        )
        terminal = {"status": status, "reason": reason}
        prior = self._state["terminal"]
        if status == "censored":
            _require(
                prior is not None and prior.get("status") == "censored",
                "P05A censor requires an independently verified meter stop",
            )
        _require(
            prior in (None, terminal)
            or (
                prior == {"status": "censored", "reason": "metered censor"}
                and status == "censored"
            ),
            "P05A interrupted terminal disposition differs",
        )
        _require(
            status != "completed" or not self.missing_shards, "P05A seal is incomplete"
        )
        path, draft = self._root / _MANIFEST, self._root / _STAGED_MANIFEST
        _require(
            not path.exists() and not path.is_symlink(), "P05A package is finalized"
        )
        self._state["terminal"] = terminal
        self._checkpoint()
        manifest = _final_payload(
            self._payload,
            terminal,
            sha256_file(self._root / _LEDGER),
            self.missing_shards,
        )
        data = _bytes(manifest)
        _require(
            len(data) <= MAX_PRODUCTION_METADATA_BYTES, "P05A manifest is too large"
        )
        self._budget_growth(retained=len(data), temporary=len(data))
        _write_manifest_draft(draft, data)
        _publish_without_replace(draft, path)
        draft.unlink()
        _sync_dir(draft.parent)


def _final_payload(
    payload: Mapping[str, Any],
    terminal: Mapping[str, str],
    ledger_sha256: str,
    missing: tuple[str, ...],
) -> dict[str, Any]:
    return dict(payload) | {
        "schema_version": _RECEIPT_SCHEMA,
        "package_status": terminal["status"],
        "status": terminal["status"],
        "reason": terminal["reason"],
        "resume_sha256": ledger_sha256,
        "missing_shard_ids": list(missing),
    }


def _admitted_recovery_limits(repo: Path, config: RunInput) -> RecoveryLimits:
    config_path = repo / config.path
    _assert_no_symlink_components(repo, config_path, label="P05A recovery limits")
    with config_path.open("rb") as stream:
        raw_config = stream.read(MAX_PRODUCTION_METADATA_BYTES + 1)
    _require(
        len(raw_config) <= MAX_PRODUCTION_METADATA_BYTES
        and hashlib.sha256(raw_config).hexdigest() == config.sha256,
        "P05A recovery config differs from its admitted digest",
    )
    configuration = json.loads(raw_config)
    try:
        return RecoveryLimits(**configuration["recovery_limits"])
    except (TypeError, KeyError) as exc:
        raise ProductionResumeError("P05A recovery limits were not registered") from exc


def _new_payload(
    root: str,
    mission: str,
    identity: ProductionIdentity,
    expected: Mapping[str, str],
    limits: RecoveryLimits,
) -> dict[str, Any]:
    return {
        "schema_version": P05A_RESUME_SCHEMA,
        "mission_id": mission,
        "registered_root": root,
        "package_status": "incomplete",
        "identity": asdict(identity),
        "expected_shards": [
            {"shard_id": shard, "path": path}
            for shard, path in sorted(expected.items())
        ],
        "completed_shards": [],
        "pending_shard": None,
        "p05a": {
            "limits": asdict(limits),
            "attempts": [],
            "spent_cpu_microseconds": 0,
            "peak_metered": dict.fromkeys(_PEAK_FIELDS, 0),
            "shard_attempts": {},
            "pending_sha256": None,
            "pending_inode": None,
            "pending_published": False,
            "terminal": None,
        },
    }


def _check_accounting(
    payload: dict[str, Any], limits: RecoveryLimits, read_meter: ReadMeter
) -> tuple[dict[str, Any], MeterReceipt] | None:
    state = payload["p05a"]
    _require(
        isinstance(state, dict)
        and set(state)
        == {
            "limits",
            "attempts",
            "spent_cpu_microseconds",
            "peak_metered",
            "shard_attempts",
            "pending_sha256",
            "pending_inode",
            "pending_published",
            "terminal",
        }
        and state["limits"] == asdict(limits)
        and isinstance(state["attempts"], list)
        and len(state["attempts"]) <= limits.max_attempts
        and isinstance(state["shard_attempts"], dict)
        and state["pending_published"] is False,
        "P05A recovery accounting differs from the registered contract",
    )
    terminal = state["terminal"]
    _require(
        terminal is None
        or (
            isinstance(terminal, dict)
            and set(terminal) == {"reason", "status"}
            and terminal["status"] in {"completed", "censored"}
            and isinstance(terminal["reason"], str)
            and terminal["reason"]
        ),
        "P05A terminal intent is invalid",
    )
    nonce = _binding(payload)
    spending = 0
    peaks = dict.fromkeys(_PEAK_FIELDS, 0)
    active = None
    known_ids = set()
    journals = set()
    for i, entry in enumerate(state["attempts"], start=1):
        _require(
            isinstance(entry, dict)
            and set(entry) == {"receipt", "request"}
            and isinstance(entry["request"], dict)
            and set(entry["request"])
            == {
                "attempt_id",
                "binding_sha256",
                "cpu_cap_microseconds",
            },
            "P05A attempt ledger field mismatch",
        )
        request = AttemptRequest(**entry["request"])
        _require(
            request.attempt_id == f"attempt_{i:04d}"
            and request.binding_sha256 == nonce
            and type(request.cpu_cap_microseconds) is int
            and 0 < request.cpu_cap_microseconds <= limits.cpu_microseconds - spending,
            "P05A prior attempt identity or CPU reservation is invalid",
        )
        known_ids.add(request.attempt_id)
        verified = _verified_charge(entry, read_meter, limits)
        _require(
            verified.journal_sha256 not in journals, "P05A meter journal was reused"
        )
        journals.add(verified.journal_sha256)
        _require(
            verified.status != "censored"
            or (
                i == len(state["attempts"])
                and (
                    entry["receipt"] is None
                    or (terminal is not None and terminal["status"] == "censored")
                )
            ),
            "P05A accounting reopened a censored attempt",
        )
        if entry["receipt"] is None:
            _require(
                i == len(state["attempts"]) and terminal is None,
                "P05A ledger has an out-of-order unsettled attempt",
            )
            active = (entry, verified)
        else:
            spending += verified.cpu_microseconds
            for name in _PEAK_FIELDS:
                peaks[name] = max(peaks[name], getattr(verified, name))
    _require(
        type(state["spent_cpu_microseconds"]) is int
        and spending == state["spent_cpu_microseconds"] <= limits.cpu_microseconds
        and state["peak_metered"] == peaks,
        "P05A cumulative CPU charge does not reconcile",
    )
    if terminal is not None and terminal["status"] == "censored":
        _require(
            bool(state["attempts"])
            and state["attempts"][-1]["receipt"]["status"] == "censored",
            "P05A censor requires an independently verified meter stop",
        )
    expected = {entry["shard_id"] for entry in payload["completed_shards"]}
    pending = payload["pending_shard"]
    if pending:
        expected.add(pending["shard_id"])
        _require(
            state["shard_attempts"].get(pending["shard_id"]) in known_ids,
            "P05A in-flight shard has no authorized attempt",
        )
    _require(
        set(state["shard_attempts"]) == expected
        and set(state["shard_attempts"].values()) <= known_ids,
        "P05A shard attempt inventory does not reconcile",
    )
    return active


def _check_pending(
    root: Path, payload: Mapping[str, Any], expected: Mapping[str, str]
) -> tuple[dict[str, str], str | None]:
    state = payload.get("p05a")
    _require(isinstance(state, dict), "P05A accounting section is absent")
    assert isinstance(state, dict)
    pending = payload.get("pending_shard")
    temp = root / _STAGED_SHARD
    digest = state.get("pending_sha256")
    token = state.get("pending_inode")
    _assert_no_symlink_components(root, temp, label="P05A pending shard")
    if pending is None:
        _require(
            digest is None and token is None and not temp.exists(),
            "P05A orphaned staged shard",
        )
        return {}, None
    _require(
        isinstance(pending, dict)
        and set(pending) == {"shard_id", "path", "temp_path"}
        and isinstance(pending["shard_id"], str)
        and pending["temp_path"] == _STAGED_SHARD.as_posix()
        and (
            token is None
            or (
                isinstance(token, list)
                and len(token) == 2
                and all(type(item) is int and item > 0 for item in token)
            )
        )
        and (digest is None or (isinstance(digest, str) and _SHA256.fullmatch(digest))),
        "P05A pending record is invalid",
    )
    _require(
        pending["shard_id"] in expected
        and pending["path"] == expected[pending["shard_id"]],
        "P05A pending record differs from the expected shard bank",
    )
    target = root / expected[pending["shard_id"]]
    _assert_no_symlink_components(root, target, label="P05A pending target")
    temp_exists, published = temp.exists(), target.exists()
    actual = None
    if temp_exists:
        _require(_inode(temp) == token, "P05A pending temporary inode is unknown")
        actual = sha256_file(temp, max_bytes=MAX_PRODUCTION_SHARD_BYTES)
        _require(
            digest is None or actual == digest, "P05A pending temporary bytes changed"
        )
    recovery = {}
    if published:
        _require(
            isinstance(digest, str) and _inode(target) == token,
            "P05A unverified bytes occupy a pending target",
        )
        assert isinstance(digest, str)
        recovery[pending["shard_id"]] = digest
    _require(
        digest is None or temp_exists or published,
        "P05A verified pending bytes are missing",
    )
    return recovery, actual


def _restore(writer: RecoveryWriter, *, recovered: bool) -> None:
    root, payload = writer._root, writer._payload
    for member in (_NEXT, _STAGED_MANIFEST):
        path = root / member
        if path.exists():
            _inode(path)
            path.unlink()
            _sync_dir(path.parent)
    pending = payload["pending_shard"]
    if pending is None:
        return
    temp = root / _STAGED_SHARD
    digest = payload["p05a"]["pending_sha256"]
    if not recovered and digest is not None:
        target = root / pending["path"]
        _ensure_dirs(root, target.parent)
        writer._budget_growth(retained=temp.lstat().st_size)
        _publish_without_replace(temp, target)
    if temp.exists():
        temp.unlink()
        _sync_dir(temp.parent)
    payload["p05a"]["pending_published"] = digest is not None
    _finish_pending(payload)


@contextmanager
def open_p05a_writer(
    repo: Path,
    run_id: str,
    *,
    read_meter: ReadMeter,
    expected_identity: ProductionIdentity | None = None,
) -> Iterator[RecoveryWriter]:
    """Open a fresh package or explicitly resume its exact committed identity.

    A caller must use a meter reader fixed by the committed execution adapter.
    It must verify durable supervisor evidence and account for all attempted
    work, including startup, checkpoints, interruptions and finalization.
    """
    repo = repo.resolve(strict=True)
    admission = inspect_p05a_run(repo, run_id)
    if admission.status != "admitted" or admission.config is None:
        # The common preflight provides the exact reservation disposition.
        preflight_p05a_fresh(repo, run_id)
        raise ProductionResumeError("P05A run is reserved")
    limits = _admitted_recovery_limits(repo, admission.config)
    expected = dict(admission.expected_shards)
    root = repo / admission.registered_root
    _assert_no_symlink_components(repo, root, label="P05A writer root")
    if expected_identity is None:
        plan = preflight_p05a_fresh(repo, run_id)
        _require(plan.destination == root, "P05A preflight root differs")
        payload = _new_payload(
            plan.registered_root, plan.mission_id, plan.identity, expected, limits
        )
        _ensure_dirs(repo, root.parent)
        root.mkdir(mode=0o700)
        _sync_dir(root.parent)
        with _locked(root) as fd:
            (root / _NEXT.parent).mkdir(mode=0o700)
            _sync_dir(root)
            writer = RecoveryWriter(root, fd, payload, limits, read_meter)
            writer._checkpoint(fresh=True)
            yield writer
        return

    with _locked(root) as fd:
        if (root / _MANIFEST).exists() or (root / _MANIFEST).is_symlink():
            raise ProductionResumeError("a finalized P05A package may never be resumed")
        ledger = root / _LEDGER
        _assert_no_symlink_components(root, ledger, label="P05A ledger")
        _require(ledger.is_file(), "P05A resume requires the durable initial ledger")
        payload = _duplicate_safe_json(ledger)
        _require(
            isinstance(payload, dict)
            and payload.get("schema_version") == P05A_RESUME_SCHEMA,
            "P05A resume ledger schema mismatch",
        )
        recovery, temp_digest = _check_pending(root, payload, expected)
        plan_resume = preflight_p05a_resume(
            repo,
            run_id,
            expected_identity=expected_identity,
            recoverable_shards=recovery,
            pending_temp_sha256=temp_digest,
        )
        _require(plan_resume.destination == root, "P05A resume root differs")
        _require(
            not (root / _STAGED_MANIFEST).exists()
            or payload["p05a"].get("terminal") is not None,
            "P05A has an orphaned terminal draft",
        )
        pending_charge = _check_accounting(payload, limits, read_meter)
        writer = RecoveryWriter(root, fd, payload, limits, read_meter)
        _restore(writer, recovered=bool(plan_resume.recovered_shards))
        if pending_charge is not None:
            writer._record_receipt(*pending_charge)
        writer._checkpoint()
        yield writer


@dataclass(frozen=True, slots=True)
class SealedPackage:
    """Read-only custody receipt for one exact finalized P05A package."""

    root: Path
    identity: ProductionIdentity
    status: Literal["completed", "censored"]
    manifest_sha256: str
    ledger_sha256: str
    shards: tuple[VerifiedShard, ...]
    missing_shard_ids: tuple[str, ...]
    spent_cpu_microseconds: int
    protected_locks: int
    retained_bytes: int
    interrupted_final_link: bool
    published_by: tuple[tuple[str, str], ...]
    metered_attempts: tuple[MeterReceipt, ...]

    def read_shard(self, shard_id: str) -> bytes:
        """Return only a previously verified shard, rechecking bytes at use."""
        shard = next((row for row in self.shards if row.shard_id == shard_id), None)
        if shard is None:
            raise ProductionResumeError(f"P05A sealed shard is absent: {shard_id}")
        _require(not self.root.is_symlink(), "P05A sealed root was aliased")
        _assert_no_symlink_components(self.root, shard.path, label="P05A sealed shard")
        with shard.path.open("rb") as stream:
            body = stream.read(MAX_PRODUCTION_SHARD_BYTES + 1)
        _require(
            len(body) <= MAX_PRODUCTION_SHARD_BYTES
            and hashlib.sha256(body).hexdigest() == shard.sha256,
            f"P05A sealed shard bytes changed: {shard_id}",
        )
        return body


def _sealed_rows(
    root: Path, raw: object, expected: Mapping[str, str]
) -> tuple[VerifiedShard, ...]:
    _require(isinstance(raw, list), "P05A sealed completed inventory is invalid")
    assert isinstance(raw, list)
    found: dict[str, VerifiedShard] = {}
    for row in raw:
        _require(
            isinstance(row, dict)
            and set(row) == {"shard_id", "path", "sha256"}
            and isinstance(row["shard_id"], str)
            and row["shard_id"] in expected
            and row["shard_id"] not in found
            and expected[row["shard_id"]] == row["path"]
            and isinstance(row["sha256"], str)
            and _SHA256.fullmatch(row["sha256"]),
            "P05A sealed shard row differs from its frozen inventory",
        )
        path = root / row["path"]
        _assert_no_symlink_components(root, path, label="P05A sealed shard")
        _require(
            path.is_file()
            and sha256_file(path, max_bytes=MAX_PRODUCTION_SHARD_BYTES)
            == row["sha256"],
            f"P05A sealed shard bytes changed: {row['shard_id']}",
        )
        found[row["shard_id"]] = VerifiedShard(
            row["shard_id"], row["path"], path, row["sha256"]
        )
    _require(list(found) == sorted(found), "P05A sealed shard order differs")
    return tuple(found.values())


def verify_sealed_p05a(
    repo: Path,
    run_id: str,
    *,
    expected_identity: ProductionIdentity,
    read_meter: ReadMeter,
) -> SealedPackage:
    """Independently verify complete or censored custody before scientific readback."""
    repo = repo.resolve(strict=True)
    registry = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    _assert_mission_branch(repo, registry)
    admission = inspect_p05a_run(repo, run_id)
    inputs = verify_p05a_admitted_inputs(repo, admission, read_only=True)
    _validate_production_identity(expected_identity)
    _require(
        inputs.config_digest == expected_identity.config_digest
        and inputs.bank_digest == expected_identity.bank_digest
        and inputs.task_digest == expected_identity.task_digest
        and inputs.campaign_id == expected_identity.campaign_id,
        "P05A sealed identity differs from admission",
    )
    source = expected_identity.source_revision
    _require(
        _git(repo, "merge-base", source, "HEAD").strip() == source,
        "P05A sealed source is not an ancestor of the review source",
    )
    for item in (admission.config, admission.bank, admission.task):
        assert item is not None
        _require(
            _git(repo, "rev-parse", f"{source}:{item.path}").strip()
            == _git(repo, "rev-parse", f"HEAD:{item.path}").strip(),
            f"P05A reviewed input differs from generation source: {item.path}",
        )
    original_registry = json.loads(_git(repo, "show", f"{source}:{P05A_MISSION_REL}"))
    live_registry = _duplicate_safe_json(registry.mission_path)
    _require(
        original_registry["mission_id"] == registry.mission_id
        and original_registry["run_admissions"][run_id]
        == live_registry["run_admissions"][run_id],
        "P05A sealed source admission differs from the review registry",
    )
    locks = verify_mission_locks(repo, registry)
    for lock in locks:
        _require(
            _git(repo, "rev-parse", f"{source}:{lock.path}").strip() == lock.object_id,
            f"P05A sealed source does not preserve predecessor lock: {lock.path}",
        )
    root = _resolve_registered_destination(
        repo, registry, registered_root=admission.registered_root, destination=None
    )
    manifest, ledger = root / _MANIFEST, root / _LEDGER
    for member in (manifest, ledger):
        _assert_no_symlink_components(root, member, label="P05A sealed metadata")
        _require(member.is_file(), f"P05A sealed metadata is absent: {member.name}")
    current = _duplicate_safe_json(ledger)
    final = _duplicate_safe_json(manifest)
    assert admission.config is not None
    config = _admitted_recovery_limits(repo, admission.config)
    expected = dict(admission.expected_shards)
    genesis = _new_payload(
        admission.registered_root,
        registry.mission_id,
        expected_identity,
        expected,
        config,
    )
    _require(
        isinstance(current, dict)
        and set(current) == set(genesis)
        and all(
            current[key] == genesis[key]
            for key in genesis
            if key not in {"p05a", "completed_shards"}
        )
        and isinstance(current["p05a"], dict),
        "P05A sealed ledger differs from the exact admission",
    )
    rows = _sealed_rows(root, current["completed_shards"], expected)
    missing = tuple(sorted(set(expected) - {row.shard_id for row in rows}))
    terminal = current["p05a"].get("terminal")
    _require(
        isinstance(terminal, dict)
        and set(terminal) == {"status", "reason"}
        and terminal["status"] in {"completed", "censored"}
        and isinstance(terminal["reason"], str)
        and terminal["reason"]
        and (terminal["status"] != "completed" or not missing),
        "P05A sealed terminal status or denominator is invalid",
    )
    assert isinstance(terminal, dict)
    ledger_digest = sha256_file(ledger, max_bytes=MAX_PRODUCTION_METADATA_BYTES)
    _require(
        final == _final_payload(current, terminal, ledger_digest, missing),
        "P05A manifest differs from its verified ledger and shard roster",
    )
    _require(
        _check_accounting(current, config, read_meter) is None,
        "P05A sealed package carries unknown spending",
    )
    _require(
        current["p05a"]["pending_sha256"] is None
        and current["p05a"]["pending_inode"] is None,
        "P05A sealed ledger still has a pending shard transaction",
    )
    files, directories = _bounded_tree_members(root)
    required = {
        _LEDGER.as_posix(),
        _MANIFEST.as_posix(),
        *(row.relative_path for row in rows),
    }
    manifest_digest = sha256_file(manifest, max_bytes=MAX_PRODUCTION_METADATA_BYTES)
    interrupted_link = _STAGED_MANIFEST.as_posix() in files
    if interrupted_link:
        duplicate = root / _STAGED_MANIFEST
        _require(
            _inode(duplicate) == _inode(manifest)
            and sha256_file(duplicate, max_bytes=MAX_PRODUCTION_METADATA_BYTES)
            == manifest_digest,
            "P05A sealed package contains a foreign finalization draft",
        )
        required.add(_STAGED_MANIFEST.as_posix())
    _require(
        files == required
        and directories
        <= _parent_directories(set(expected.values()) | {_STAGED_MANIFEST.as_posix()}),
        "P05A sealed archive has unexpected or missing members",
    )
    retained = sum(
        (root / member).stat().st_size
        for member in required
        if member != _STAGED_MANIFEST.as_posix()
    )
    temporary = (root / _STAGED_MANIFEST).stat().st_size if interrupted_link else 0
    _require(
        retained <= config.retained_bytes
        and temporary <= config.temporary_bytes
        and retained + temporary <= config.combined_bytes,
        "P05A sealed archive exceeds the registered storage envelope",
    )
    return SealedPackage(
        root,
        expected_identity,
        terminal["status"],
        manifest_digest,
        ledger_digest,
        rows,
        missing,
        current["p05a"]["spent_cpu_microseconds"],
        len(locks),
        retained,
        interrupted_link,
        tuple(sorted(current["p05a"]["shard_attempts"].items())),
        tuple(MeterReceipt(**row["receipt"]) for row in current["p05a"]["attempts"]),
    )
