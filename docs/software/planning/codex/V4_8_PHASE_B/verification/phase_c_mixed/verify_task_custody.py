"""Authenticate retained task-archive payloads in the censored mixed prefix."""

import gzip
import hashlib
import json
import time
from collections import Counter
from itertools import groupby, islice
from pathlib import Path
from zipfile import ZipFile

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    population_digest,
)

root = Path("results/v4_review/v4_7_fine_mixed_qualification")
readback = json.loads(Path(__file__).with_name("readback.json").read_bytes())
cursor = readback["native_archive"]["verified_cursor"]
assert readback["native_archive"]["archive_state"] == "unsealed_native_cursor_verified"
assert cursor == readback["observations"]["primary_verified_observations"]
assert cursor == 53 * 15
with gzip.open(root / "mixed/matrix.jsonl.gz", "rt") as matrix:
    prefix = list(enumerate(read_json_text(line) for line in islice(matrix, cursor)))
tasks = root / "mixed/.phase_runtime" / prefix[0][1]["cell"]["pair_id"] / "tasks"
checked_members = 0
checked_bytes = 0
checked_results = 0
statuses = Counter()
task_ids = []
for task, items in groupby(prefix, key=lambda item: item[1]["cell"]["task_id"]):
    task_ids.append(task)
    with (
        ZipFile(tasks / f"{task}.events.zip") as events,
        ZipFile(tasks / f"{task}.blobs.zip") as blobs,
    ):
        expected_events = set()
        expected_blobs = set()
        for index, row in items:
            cell_id = row["cell_id"]
            assert cell_id == population_digest(row["cell"])
            stem = f"events/{index:09d}.{cell_id}.0"
            for kind in ("start", "result"):
                name = f"{stem}.{kind}.json"
                expected_events.add(name)
                event = read_json_text(events.read(name).decode())
                event_id = event.pop("event_id")
                assert event_id == population_digest(event)
                assert event["schema_version"] == "v4.7.population_phase_event.v1"
                assert (event["event_kind"], event["attempt"]) == (
                    "attempt_started" if kind == "start" else "attempt_result",
                    0,
                )
                assert (
                    event["cell_index"],
                    event["cell_id"],
                    event["cell_sha256"],
                ) == (index, cell_id, cell_id)
            assert event["disposition"] == "verified_outcome"
            outcome = event["outcome"]
            assert outcome["cell_id"] == cell_id and outcome["cell"] == row["cell"]
            statuses[outcome["status"]] += 1
            checked_results += 1
            refs = event["blob_refs"]
            assert event["blob_byte_count"] == sum(ref["byte_count"] for ref in refs)
            for ref in refs:
                path = ref["path"]
                assert path == f"blobs/{cell_id}/attempt-0/{ref['name']}"
                assert path not in expected_blobs
                expected_blobs.add(path)
                assert blobs.getinfo(path).file_size == ref["byte_count"]
                with blobs.open(path) as stream:
                    assert (
                        hashlib.file_digest(stream, "sha256").hexdigest()
                        == ref["sha256"]
                    )
                checked_members += 1
                checked_bytes += ref["byte_count"]
        assert len(events.namelist()) == len(expected_events)
        assert set(events.namelist()) == expected_events
        assert len(blobs.namelist()) == len(expected_blobs)
        assert set(blobs.namelist()) == expected_blobs
assert set(tasks.glob("*.zip")) == {
    tasks / f"{task}.{kind}.zip" for task in task_ids for kind in ("events", "blobs")
}
assert checked_results == cursor
assert statuses == readback["observations"]["primary_scientific_outcomes"]
print(
    strict_json(
        {
            "source_revision": readback["source_revision"],
            "scope": (
                "Read-only identity and blob custody check of completed task archives."
            ),
            "tasks": task_ids,
            "verified_result_records": checked_results,
            "verified_blob_members": checked_members,
            "uncompressed_blob_bytes_checked": checked_bytes,
            "outcomes": dict(statuses),
            "process_cpu_seconds": time.process_time(),
        }
    )
)
