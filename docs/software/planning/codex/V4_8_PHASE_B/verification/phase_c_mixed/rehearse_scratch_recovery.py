"""Rehearse native checkpoint recovery in a disposable copy with no solver."""

import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    iter_remaining_population_cell_ids,
    run_population_phase,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.population_phase_c_worker import (
    load_mixed_inputs,
    mixed_phase_identity,
    mixed_phase_limits,
)

root = Path("results/v4_review/v4_7_fine_mixed_qualification")
source = root / "mixed"
audit = json.loads(Path(__file__).with_name("readback.json").read_bytes())
launch = json.loads((root / "launch.json").read_bytes())
inputs = load_mixed_inputs(CANONICAL_REPO_ROOT)
identity = mixed_phase_identity(
    inputs,
    source_revision=launch["source_revision"],
    environment_digest=launch["execution_digest"],
)
limits = mixed_phase_limits(PhaseBBudget(**launch["effective_limits"]))
cursor = audit["native_archive"]["verified_cursor"]
original_ledger = (source / "phase_ledger.json").read_bytes()
interrupted = inputs.cells[cursor]
assert interrupted.cell_id == audit["observations"]["active_cell_at_stop"]
would_evaluate = []


def interrupt(cell):
    would_evaluate.append(cell.cell_id)
    raise KeyboardInterrupt


def validate(*args):
    raise AssertionError("Scratch recovery unexpectedly tried to validate an outcome")


with tempfile.TemporaryDirectory(prefix="v48-mixed-resume-probe-") as temporary:
    scratch = Path(temporary) / "mixed"
    shutil.copytree(source, scratch)
    result = run_population_phase(
        scratch,
        identity=identity,
        cells=inputs.cells,
        evaluate=interrupt,
        validate=validate,
        limits=limits,
        resume=True,
    )
    provenance = json.loads((scratch / "phase_ledger.json").read_bytes())
    assert provenance["next_cell_index"] == cursor
    assert would_evaluate == [interrupted.cell_id]
    assert result["reason"] == "controlled_shutdown"
    remaining = list(iter_remaining_population_cell_ids(scratch))
    assert remaining == [cell.cell_id for cell in inputs.cells[cursor:]]
    digest = hashlib.sha256(
        "".join(cell + "\n" for cell in remaining).encode()
    ).hexdigest()
    assert digest == audit["native_archive"]["remaining_ids_sha256"]
    attempt_root = (
        scratch
        / ".phase_runtime"
        / interrupted.pair_id
        / "active"
        / interrupted.task_id
        / "events"
    )
    recovered = next(attempt_root.glob("*.0.result.json"))
    old = json.loads(recovered.read_bytes())
    assert old["disposition"] == "controlled_interruption"
    assert old["outcome"] is None
    assert (
        old["detail"]
        == "prior process ended after attempt start and before result commit"
    )

assert (source / "phase_ledger.json").read_bytes() == original_ledger
print(
    strict_json(
        {
            "source_revision": launch["source_revision"],
            "scope": "Native recovery in a scratch copy with solver callback withheld.",
            "durable_prefix_cells": cursor,
            "still_remaining_cells": len(remaining),
            "remaining_ids_sha256": digest,
            "first_remaining_cell_verified": interrupted.cell_id,
            "first_remaining_task": interrupted.task_id,
            "recovered_attempt_disposition": old["disposition"],
            "scratch_terminal_reason": result["reason"],
            "original_ledger_sha256": hashlib.sha256(original_ledger).hexdigest(),
        }
    )
)
