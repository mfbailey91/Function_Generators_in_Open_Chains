"""A v3 predecessor must match both previously published receipts."""

import json
from pathlib import Path

import pytest

from inequality_mechanisms.audits.p05a_monitored_admission import (
    PLAN,
    PREDECESSOR,
    SUCCESSOR_ID,
    TIMING_ID,
    V3_ID,
)
from inequality_mechanisms.audits.v4_production_guard import ProductionResumeError
from inequality_mechanisms.experiments.planar_paths import (
    p05a_successor_custody as custody,
)

REPO = Path(__file__).resolve().parents[2]


def _published_failure() -> dict:
    archived = REPO / PLAN / "timing_successor" / "verification"
    status = json.loads((archived / "terminal-status.json").read_bytes())
    files = json.loads((archived / "terminal-archive-inventory.json").read_bytes())
    receipts = json.loads((archived / "terminal-authority-receipts.json").read_bytes())
    generation = receipts["generation"]
    meter = generation["meter"]
    (phase,) = status["phases"]
    return {
        "schema_version": "planar.paths.p05a.failed_predecessor.v1",
        "run_id": status["run_id"],
        "identity": generation["identity"],
        "attempt_id": generation["attempt"]["attempt_id"],
        "status": meter["status"],
        "cpu_microseconds": meter["cpu_microseconds"],
        "ledger_sha256": files["resume.json"]["sha256"],
        "attempt_journal_sha256": files["attempt_journal.jsonl"]["sha256"],
        "measurement_journal_sha256": meter["journal_sha256"],
        "custody_sha256": meter["custody_sha256"],
        "published_shards": 0,
        "replay_attempts": 0,
        "sealed_readbacks": 0,
        "verified_rows": 0,
        "outer_cpu_seconds": status["total_cpu_seconds"],
        "outer_wall_seconds": status["total_wall_seconds"],
        "observed_tree_rss_bytes": phase["peak_tree_rss_bytes"],
        "last_worker_progress": phase["worker_progress"],
    }


@pytest.mark.parametrize("run_id", [TIMING_ID, SUCCESSOR_ID])
@pytest.mark.parametrize(
    "field", ["cpu_microseconds", "ledger_sha256", "verified_rows"]
)
def test_both_predecessors_must_match_published_records(monkeypatch, run_id, field):
    records = {
        TIMING_ID: json.loads((REPO / PREDECESSOR).read_bytes()),
        SUCCESSOR_ID: _published_failure(),
    }
    calls = []

    def prior(repo, name):
        assert repo == REPO
        calls.append(name)
        return records[name]

    monkeypatch.setattr(custody, "_settled_predecessor", prior)
    assert custody.failed_predecessor(REPO) == records[SUCCESSOR_ID]
    assert calls == [TIMING_ID, SUCCESSOR_ID]
    records[run_id][field] = None
    with pytest.raises(ProductionResumeError, match="record changed"):
        custody.failed_predecessor(REPO)


def test_current_attempt_cannot_be_its_own_predecessor(tmp_path):
    with pytest.raises(ProductionResumeError, match="unknown timing predecessor"):
        custody._settled_predecessor(tmp_path, V3_ID)
