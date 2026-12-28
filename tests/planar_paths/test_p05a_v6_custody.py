"""The fifth stop has a paid replay and a retained, unsealed generation."""

import json
import shutil
from pathlib import Path

import pytest

from inequality_mechanisms.audits import p05a_monitored_admission as admission
from inequality_mechanisms.audits.p05a_qualification import digest
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import (
    ProductionResumeError,
)
from inequality_mechanisms.experiments.planar_paths import (
    p05a_recovery as recovery,
)
from inequality_mechanisms.experiments.planar_paths import (
    p05a_successor_custody as custody,
)

REPO = Path(__file__).resolve().parents[2]
REVIEW = REPO / admission.PLAN / "timing_v5/verification"


def _public_record():
    """Re-derive the public pin without obtaining or creating any authority."""
    status = json.loads((REVIEW / "terminal-status.json").read_bytes())
    receipts = json.loads((REVIEW / "terminal-authority-receipts.json").read_bytes())
    files = json.loads((REVIEW / "terminal-archive-inventory.json").read_bytes())
    generation = receipts["generation"]
    replay = receipts["independent_replay"]
    assert replay["identity"] == generation["identity"] == status["identity"]
    assert replay["science_sha256"] is None
    return {
        "schema_version": "planar.paths.p05a.replay_censored_predecessor.v1",
        "run_id": status["run_id"],
        "identity": generation["identity"],
        "signed_status_sha256": digest(status),
        "archive_root_inode": generation["attempt"]["archive_root_inode"],
        "status": replay["meter"]["status"],
        "cpu_microseconds": 51_498_733_212 + 49_030_127_577,
        "phase_settlements": {
            "generation": generation["meter"],
            "independent_replay": replay["meter"],
        },
        "ledger_sha256": files["resume.json"]["sha256"],
        "attempt_journal_sha256": files["attempt_journal.jsonl"]["sha256"],
        "published_shards": 2,
        "shard_sha256": {
            f"generation/{name}": files[f"batches/generation/{name}.json"]["sha256"]
            for name in ("primary", "timed")
        },
        "generation_science_sha256": generation["science_sha256"],
        "replay_attempts": 1,
        "sealed_readbacks": 0,
        "verified_rows": 0,
        "outer_cpu_seconds": status["total_cpu_seconds"],
        "outer_wall_seconds": status["total_wall_seconds"],
        "outer_status": status["state"],
        "outer_stop": status["phases"][1]["stop"],
        "max_gap_seconds": status["phases"][1]["max_gap_seconds"],
        "observed_tree_rss_bytes": status["phases"][1]["peak_tree_rss_bytes"],
        "last_worker_progress": status["phases"][1]["worker_progress"],
    }


def test_v6_requires_the_reviewed_v5_partial_archive_and_every_older_debit(monkeypatch):
    record = _public_record()
    pin = admission.pointer(admission.V6_PREDECESSOR, record)
    assert pin["sha256"] == admission.V6_PREDECESSOR_SHA256
    admission._verify_replay_censor(REPO, record, check_archive=False)
    calls = []

    def settled(repo, run_id):
        assert repo == REPO
        calls.append(run_id)
        if run_id == admission.V5_ID:
            return record
        successor = admission._TIMING_ORDER[admission._TIMING_ORDER.index(run_id) + 1]
        path = admission._PREDECESSOR_PINS[successor][0]
        return json.loads((REPO / path).read_bytes())

    monkeypatch.setattr(custody, "_settled_predecessor", settled)
    assert custody.v5_censored_predecessor(REPO) == record
    assert calls == list(admission._TIMING_ORDER[:-1])
    record["phase_settlements"]["independent_replay"]["cpu_microseconds"] += 1
    with pytest.raises(ProductionResumeError, match="fifth timing custody"):
        custody.v5_censored_predecessor(REPO)
    with pytest.raises(RunAdmissionError, match="replay censor record differs"):
        admission._verify_replay_censor(REPO, record, check_archive=False)


def _inode(path):
    info = path.stat()
    return [info.st_dev, info.st_ino]


def _local_copy(tmp_path):
    # This disposable fixture exercises only archive validation. The original
    # checkout, pin, and authenticated authority are never redirected or replaced.
    root = tmp_path / "disposable"
    shutil.copytree(REVIEW / "partial_archive", root)
    (root / ".v4_pending").mkdir()
    ledger = json.loads((root / "resume.json").read_bytes())
    status = json.loads((REVIEW / "terminal-status.json").read_bytes())
    for attempt in ledger["p05a"]["attempts"]:
        attempt["request"]["archive_root_inode"] = _inode(root)
    for event in ledger["p05a"]["shard_events"]:
        record = event["record"]
        record["inode"] = _inode(root / record["path"])
    _checkpoint(root, ledger)
    return root, ledger, recovery._binding(ledger), status


def _checkpoint(root, ledger):
    (root / "resume.json").write_bytes(recovery._bytes(ledger))
    (root / "attempt_journal.jsonl").write_bytes(
        b"".join(map(recovery._bytes, recovery._journal_records(ledger)))
    )


@pytest.mark.parametrize(
    "alteration,reason",
    [
        ("primary", "retained shard bytes"),
        ("timed", "retained shard bytes"),
        ("replace", "original inode"),
        ("journal", "durable attempt journal"),
        ("replay", "phase, charge or archive"),
        ("swapped", "phase, charge or archive"),
        ("root", "phase, charge or archive"),
        ("replay_publication", "inventory differs"),
        ("pending", "inventory differs"),
        ("manifest", "inventory differs"),
        ("wrong_charge_digest", "unsealed archive"),
    ],
)
def test_v5_partial_archive_rejects_changes(tmp_path, alteration, reason):
    root, ledger, binding, status = _local_copy(tmp_path)
    record = custody._replay_censor_record(root, ledger, binding, status)
    assert record["shard_sha256"] == _public_record()["shard_sha256"]
    assert record["published_shards"] == 2
    if alteration in ("primary", "timed"):
        path = root / f"batches/generation/{alteration}.json"
        path.write_bytes(b"!" + path.read_bytes()[1:])
    elif alteration == "replace":
        path = root / "batches/generation/primary.json"
        path.rename(tmp_path / "original")
        shutil.copyfile(tmp_path / "original", path)
    elif alteration == "journal":
        with (root / "attempt_journal.jsonl").open("ab") as stream:
            stream.write(b"{}\n")
    elif alteration == "replay_publication":
        (root / "batches/independent_replay").mkdir()
        (root / "batches/independent_replay/timed.json").write_bytes(b"{}")
    elif alteration == "pending":
        (root / ".v4_pending/file").touch()
    elif alteration == "manifest":
        (root / "manifest.json").touch()
    elif alteration == "wrong_charge_digest":
        status["phases"][0]["charge_sha256"] = "f" * 64
    else:
        generation, replay = ledger["p05a"]["attempts"]
        if alteration == "root":
            replay["request"]["archive_root_inode"][1] += 1
        elif alteration == "swapped":
            generation["receipt"]["cpu_microseconds"] -= 1
            replay["receipt"]["cpu_microseconds"] += 1
        else:
            replay["receipt"]["cpu_microseconds"] += 1
            ledger["p05a"]["spent_cpu_microseconds"] += 1
        _checkpoint(root, ledger)
    with pytest.raises(ProductionResumeError, match=reason):
        custody._replay_censor_record(root, ledger, binding, status)
