"""A successor must match the original authority and settled public receipts."""

import json
from pathlib import Path

import pytest

from inequality_mechanisms.audits.p05a_monitored_admission import (
    PLAN,
    PREDECESSOR,
    SUCCESSOR_ID,
    TIMING_ID,
    V3_ADMISSION,
    V3_ID,
    V4_ADMISSION,
    V4_ID,
)
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_RESULT_PARENT,
    ProductionResumeError,
)
from inequality_mechanisms.experiments.planar_paths import (
    p05a_bounded_timing as timing,
)
from inequality_mechanisms.experiments.planar_paths import (
    p05a_successor_custody as custody,
)
from inequality_mechanisms.experiments.planar_paths.p05a_meter import DurableSupervisor
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import V6_ID

REPO = Path(__file__).resolve().parents[2]


def _published_terminal(review="timing_successor") -> dict:
    archived = REPO / PLAN / review / "verification"
    status = json.loads((archived / "terminal-status.json").read_bytes())
    files = json.loads((archived / "terminal-archive-inventory.json").read_bytes())
    receipts = json.loads((archived / "terminal-authority-receipts.json").read_bytes())
    generation = receipts["generation"]
    meter = generation["meter"]
    (phase,) = status["phases"]
    result = {
        "schema_version": f"planar.paths.p05a.{status['state']}_predecessor.v1",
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
    if status["state"] == "censored":
        result.update(outer_status=status["state"], outer_stop=phase["stop"])
    return result


@pytest.mark.parametrize("run_id", [TIMING_ID, SUCCESSOR_ID])
@pytest.mark.parametrize(
    "field", ["cpu_microseconds", "ledger_sha256", "verified_rows"]
)
def test_both_predecessors_must_match_published_records(monkeypatch, run_id, field):
    records = {
        TIMING_ID: json.loads((REPO / PREDECESSOR).read_bytes()),
        SUCCESSOR_ID: _published_terminal(),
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
        custody._settled_predecessor(tmp_path, V6_ID)


def test_third_predecessor_must_match_all_three_records(monkeypatch):
    records = {
        TIMING_ID: json.loads((REPO / PREDECESSOR).read_bytes()),
        SUCCESSOR_ID: _published_terminal(),
        V3_ID: _published_terminal("timing_v3"),
    }
    calls = []

    def prior(repo, name):
        assert repo == REPO
        calls.append(name)
        return records[name]

    monkeypatch.setattr(custody, "_settled_predecessor", prior)
    assert custody.v3_failed_predecessor(REPO) == records[V3_ID]
    assert calls == [TIMING_ID, SUCCESSOR_ID, V3_ID]
    records[V3_ID]["last_worker_progress"] = {}
    with pytest.raises(
        ProductionResumeError, match="third timing custody record changed"
    ):
        custody.v3_failed_predecessor(REPO)


@pytest.mark.parametrize("field", ["status", "outer_stop", "cpu_microseconds"])
def test_fourth_predecessor_must_match_outer_censor_and_inner_debit(monkeypatch, field):
    records = {
        TIMING_ID: json.loads((REPO / PREDECESSOR).read_bytes()),
        SUCCESSOR_ID: _published_terminal(),
        V3_ID: _published_terminal("timing_v3"),
        V4_ID: _published_terminal("timing_v4"),
    }
    calls = []

    def prior(repo, name):
        assert repo == REPO
        calls.append(name)
        return records[name]

    monkeypatch.setattr(custody, "_settled_predecessor", prior)
    result = custody.v4_censored_predecessor(REPO)
    assert result["status"] == "interrupted"
    assert result["outer_status"] == "censored"
    assert result["outer_stop"] == "worker_cpu"
    assert calls == [TIMING_ID, SUCCESSOR_ID, V3_ID, V4_ID]
    records[V4_ID][field] = None
    with pytest.raises(
        ProductionResumeError, match="fourth timing custody record changed"
    ):
        custody.v4_censored_predecessor(REPO)


@pytest.mark.parametrize(
    "run_id,revision", [(V3_ID, V3_ADMISSION), (V4_ID, V4_ADMISSION)]
)
def test_historical_path_comes_from_authenticated_status(
    monkeypatch, tmp_path, run_id, revision
):
    historical = (tmp_path / "historical").resolve()
    historical.mkdir()
    folder = tmp_path / "authority"
    folder.mkdir()
    secret = b"disposable custody test key only"
    key = folder / "key"
    key.touch(mode=0o600)
    key.write_bytes(secret)
    authority = DurableSupervisor.provision(folder / "authority.json", secret)
    record = {
        "run_id": run_id,
        "source_revision": revision,
        "repo": str(historical),
        "root": str(P05A_RESULT_PARENT / run_id),
        "role": "generation",
        "state": "failed",
        "phases": [{}],
    }
    if run_id == V4_ID:
        record.update(
            state="censored",
            reason="TimeoutError: worker_cpu",
            total_cpu_seconds=18_156.8,
            phases=[
                {
                    "role": "generation",
                    "stop": "worker_cpu",
                    "returncode": 1,
                    "archive_bytes": 0,
                    "worker_seconds": 18_000.2,
                }
            ],
        )
    status = folder / "status.json"
    with authority._transaction(write=True) as state:
        state["bounded_timing_v1"] = record
    status.write_text(json.dumps(record))
    monkeypatch.setattr(timing, "job_path", lambda run: folder)
    assert custody.historical_timing_repo(run_id) == historical

    public_only = dict(record, repo=str(tmp_path.resolve()))
    status.write_text(json.dumps(public_only))
    with pytest.raises(ProductionResumeError, match="monitor record differs"):
        custody.historical_timing_repo(run_id)

    if run_id == V4_ID:
        wrong_censor = dict(record, reason="TimeoutError: wall_limit")
        with authority._transaction(write=True) as state:
            state["bounded_timing_v1"] = wrong_censor
        status.write_text(json.dumps(wrong_censor))
        with pytest.raises(ProductionResumeError, match="CPU censor differs"):
            custody.historical_timing_repo(run_id)

    alias = historical.with_name("alias")
    alias.symlink_to(historical, target_is_directory=True)
    aliased = dict(record, repo=str(alias))
    with authority._transaction(write=True) as state:
        state["bounded_timing_v1"] = aliased
    status.write_text(json.dumps(aliased))
    with pytest.raises(ProductionResumeError, match="checkout is not physical"):
        custody.historical_timing_repo(run_id)

    authority.path.write_bytes(b"{}")
    with pytest.raises(ProductionResumeError, match="monitor could not authenticate"):
        custody.historical_timing_repo(run_id)
