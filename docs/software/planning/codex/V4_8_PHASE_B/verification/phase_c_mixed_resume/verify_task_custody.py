"""Authenticate completed task archives at the stopped mixed-pair boundary."""

import argparse
import gzip
import hashlib
import json
from collections import Counter
from itertools import groupby
from pathlib import Path
from zipfile import ZipFile

from inequality_mechanisms.experiments.v4.population_campaign_design import (
    population_digest,
)

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("root", type=Path)
args = parser.parse_args()
root = args.root / "mixed"
ledger = json.loads((root / "phase_ledger.json").read_bytes())
cursor = ledger["next_cell_index"]
with gzip.open(root / "matrix.jsonl.gz", "rt") as matrix:
    rows = list(map(json.loads, matrix))
tasks = root / ".phase_runtime" / rows[0]["cell"]["pair_id"] / "tasks"
task_ids = []
statuses = Counter()
checked_results = checked_attempts = checked_members = checked_bytes = 0
for task, group in groupby(enumerate(rows), key=lambda v: v[1]["cell"]["task_id"]):
    indexed = list(group)
    if indexed[0][0] >= cursor:
        break
    if indexed[-1][0] >= cursor:
        raise ValueError("The archived stage stopped inside a task")
    task_ids.append(task)
    with (
        ZipFile(tasks / f"{task}.events.zip") as events,
        ZipFile(tasks / f"{task}.blobs.zip") as blobs,
    ):
        expected_events = set()
        expected_blobs = set()
        for index, row in indexed:
            cell_id = row["cell_id"]
            assert cell_id == population_digest(row["cell"])
            for attempt in range(2 if index == 795 else 1):
                stem = f"events/{index:09d}.{cell_id}.{attempt}"
                for kind in ("start", "result"):
                    name = f"{stem}.{kind}.json"
                    expected_events.add(name)
                    event = json.loads(events.read(name))
                    event_id = event.pop("event_id")
                    assert event_id == population_digest(event)
                    assert event["schema_version"] == "v4.7.population_phase_event.v1"
                    assert event["event_kind"] == (
                        "attempt_started" if kind == "start" else "attempt_result"
                    )
                    assert (
                        event["cell_index"],
                        event["cell_id"],
                        event["cell_sha256"],
                        event["attempt"],
                    ) == (index, cell_id, cell_id, attempt)
                checked_attempts += 1
                if index == 795 and attempt == 0:
                    assert event["disposition"] == "controlled_interruption"
                    assert (
                        event["outcome"] is None
                        and event["cpu_seconds"] == 0.0
                        and not event["blob_refs"]
                    )
                    continue
                assert event["disposition"] == "verified_outcome"
                outcome = event["outcome"]
                assert outcome["cell_id"] == cell_id and outcome["cell"] == row["cell"]
                statuses[outcome["status"]] += 1
                checked_results += 1
                refs = event["blob_refs"]
                assert event["blob_byte_count"] == sum(
                    ref["byte_count"] for ref in refs
                )
                for ref in refs:
                    name = f"blobs/{cell_id}/attempt-{attempt}/{ref['name']}"
                    assert ref["path"] == name and name not in expected_blobs
                    expected_blobs.add(name)
                    assert blobs.getinfo(name).file_size == ref["byte_count"]
                    with blobs.open(name) as stream:
                        assert (
                            hashlib.file_digest(stream, "sha256").hexdigest()
                            == ref["sha256"]
                        )
                    checked_members += 1
                    checked_bytes += ref["byte_count"]
        assert (
            len(events.namelist()) == len(expected_events)
            and set(events.namelist()) == expected_events
        )
        assert (
            len(blobs.namelist()) == len(expected_blobs)
            and set(blobs.namelist()) == expected_blobs
        )
assert set(tasks.glob("*.zip")) == {
    tasks / f"{task}.{kind}.zip" for task in task_ids for kind in ("events", "blobs")
}
assert checked_results == ledger["n_verified"] == cursor
assert checked_attempts == ledger["n_attempts"] == cursor + 1
remaining = "\n".join(row["cell_id"] for row in rows[cursor:]) + "\n"
print(
    json.dumps(
        {
            "scope": "Complete retained task archive records and blob hashes",
            "verified_result_records": checked_results,
            "verified_attempt_records": checked_attempts,
            "verified_blob_members": checked_members,
            "uncompressed_blob_bytes_checked": checked_bytes,
            "outcomes": dict(statuses),
            "tasks": task_ids,
            "first_remaining_cell_id": rows[cursor]["cell_id"],
            "first_remaining_task_id": rows[cursor]["cell"]["task_id"],
            "remaining_ids_sha256": hashlib.sha256(remaining.encode()).hexdigest(),
        },
        indent=2,
        sort_keys=True,
    )
)
