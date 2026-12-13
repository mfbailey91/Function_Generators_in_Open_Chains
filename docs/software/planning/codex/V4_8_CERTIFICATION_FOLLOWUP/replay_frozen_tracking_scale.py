"""Replay sampled V4.4 trajectories against the independently frozen reference bank.

Run with the project Python and candidate src on PYTHONPATH, passing the repo path.
The default fresh-reference rejection remains a separately reported result.
"""
import argparse
from collections import Counter
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import subprocess
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("repo", type=Path)
repo = parser.parse_args().repo.resolve()
sys.path.insert(0, str(repo / "docs/software/planning/codex/V4_8_REVIEW_FIXES"))
sys.path.insert(0, str(repo / "src"))
from audit_retained_sample import _check, _read_records
from inequality_mechanisms.audits import v4_4_tracking_artifact as tracking

def require(ok, message):
    if not ok:
        raise ValueError(message)

def git(*args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

def key(start):
    return start["case_id"], start["q_sample_id"], tuple(start["grid_index"])

baseline = "b3d4496cb9d8cac6bbb7fa922ed5d4188ea9d8cf"
study = Path("results/v4_review/v4_4_velocity_tracking_study")
selection_path = study / "selection.json"
manifest_path = study / "manifest.json"
for path in (manifest_path, selection_path):
    require(git("rev-parse", f"{baseline}:{path}") == git("hash-object", str(path)),
            f"package file differs from historical Git object: {path}")
selection_bytes = (repo / selection_path).read_bytes()
manifest = json.loads((repo / manifest_path).read_bytes())
inventory = [f for f in manifest["files"] if f["path"] == "selection.json"]
require(len(inventory) == 1, "selection missing or duplicated in manifest")
require(inventory[0]["sha256"] == sha256(selection_bytes).hexdigest()
        and inventory[0]["byte_count"] == len(selection_bytes), "frozen selection differs")
selection = json.loads(selection_bytes)
by_start = {key(s): s for s in selection["starts"]}
require(len(by_start) == len(selection["starts"]), "duplicate archived start")
sample_path = Path("docs/software/planning/codex/V4_8_REVIEW_FIXES/retained_sample.json")
require(git("rev-parse", f"{baseline}:{sample_path}") == git("hash-object", str(sample_path)),
        "bounded sample definition changed")
sample = json.loads((repo / sample_path).read_bytes())
entries = sample["tracking"]
records = _read_records(repo, {"velocity": [], "tracking": entries})
wanted = {key(e["identity"]["start_identity"]) for e in entries}
cases = tuple(sorted({k[0] for k in wanted}))
grids = tuple(sorted({k[2] for k in wanted}))
config = tracking.load_velocity_tracking_experiment()
contract = tracking.load_effective_tracking_contract()
starts = [s for s in tracking.load_tracking_starts(cases, grids) if key(s.start_identity) in wanted]
require({key(s.start_identity) for s in starts} == wanted, "a sampled start is missing")
frozen_starts = []
scale_rows = []
for start in starts:
    fresh = start.to_dict()
    archived = by_start[key(fresh)]
    arms = {}
    for arm_id, arm in start.arms.items():
        value = archived["arms"][arm_id]["isotropic_speed"]
        old = float(value)
        current = arm.isotropic_speed
        scale_rows.append({"start": start.q_sample_id, "arm": arm_id, "archived": old,
                           "current": current, "current_minus_archived": current - old,
                           "difference_in_archived_ulp": (current-old)/math.ulp(old)})
        arms[arm_id] = replace(arm, isotropic_speed=old)
    frozen = replace(start, arms=arms)
    require(frozen.to_dict() == archived,
            f"start identity, geometry, rank or provenance differs: {start.q_sample_id}")
    frozen_starts.append(frozen)

def specs_for(inputs):
    return {s.run_id: s for _, s in tracking.iter_tracking_run_specs(config, scope="study", starts=inputs)}

current_specs = specs_for(starts)
frozen_specs = specs_for(frozen_starts)
plants = tracking._resolved_arms(cases)
rows = []
for (path, line), record in records.items():
    rid = record["run_id"]
    fresh, frozen = current_specs[rid], frozen_specs[rid]
    require(replace(fresh, isotropic_speeds=frozen.isotropic_speeds) == frozen,
            f"constructed run specs differ in a non-speed field: {rid}")
    def run(spec, plant=None):
        return _check(tracking._verify_result, record, spec=spec, effective_contract=contract,
                      plant=plant, deep_stride=1)
    prior = run(fresh)
    arithmetic = run(frozen)
    live = {"outcome": "not_checked"}
    if arithmetic["outcome"] == "passed":
        arm = plants[frozen.start_identity["case_id"]][frozen.mechanism_id]
        live = run(frozen, tracking.OperatingBranchTrackingPlant(arm.robot))
    rows.append({"path": path, "line_number": line, "run_id": rid, "steps": len(record["steps"]),
                 "fresh_reference": prior, "frozen_reference_arithmetic": arithmetic,
                 "frozen_reference_live": live})
counts = {field: dict(Counter(row[field]["outcome"] for row in rows))
          for field in ("fresh_reference", "frozen_reference_arithmetic", "frozen_reference_live")}
print(json.dumps({"candidate": git("rev-parse","HEAD"), "historical_package_git_base": baseline,
                  "package_generation_source": manifest["source_git_revision"],
                  "selection_git_blob": git("hash-object", str(selection_path)),
                  "selection_sha256": inventory[0]["sha256"],
                  "sample_sha256": sha256((repo / sample_path).read_bytes()).hexdigest(),
                  "selection_start_count": len(by_start), "sample_entries": len(entries),
                  "sample_unique_records": len(rows), "checked_start_count": len(starts),
                  "scale_comparison": scale_rows, "counts": counts, "trajectories": rows},
                 indent=2, allow_nan=False))
