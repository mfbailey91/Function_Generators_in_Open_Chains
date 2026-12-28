"""Read-only cross-check for the reduced planar 2R handoff. No solver imports or run authority."""
import argparse
from collections import Counter
import csv
import hashlib
import io
from itertools import product
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SPEC = "6b92086bc9d8b7f9cd5a860718d52bcc0e0ddafb0656a736ce4479ef12634f24"
KEY = "study origin case_id bank_id task_id arm_id domain objective grid_n edge_samples timed_ticks".split()
BLOCK = "case_id bank_id task_id q1_start_rad q2_start_rad q1_goal_rad q2_goal_rad dx dy".split()
CTRL = "case_id bank_id task_id arm_id domain grid_n edge_samples".split()
REF = KEY + "run_id graph_sha256 status duration loss copper drag wait_ticks actuator_travel".split()
EDGE = "study axis role case_id bank_id task_id arm_id domain objective coarse_origin coarse_grid coarse_edge coarse_ticks fine_origin fine_grid fine_edge fine_ticks".split()


def require(value, message):
    if not value:
        raise ValueError(message)


def pin(path, digest):
    blob = path.read_bytes()
    require(hashlib.sha256(blob).hexdigest() == digest, f"SHA-256 mismatch {path}")
    return blob


def render(header, rows):
    s = io.StringIO()
    w = csv.writer(s, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return s.getvalue().encode("utf-8")


def public_rows(root, tag, ref, design, task):
    folder = root / ref["folder"]
    lines = pin(folder / "SHA256SUMS", ref["index_sha256"]).decode().splitlines()
    files = {}
    for line in lines:
        sha, name = line.split("  ", 1)
        path = folder / name
        require(name not in files and folder.resolve() in path.resolve().parents, "bad archive member")
        files[name] = pin(path, sha)
    require(len(files) == ref["member_count"], "wrong archive count")
    require(hashlib.sha256(files["archive/manifest.json"]).hexdigest() == ref["manifest_sha256"], "manifest changed")
    require(files["terminal-cli-required-check.exit"].strip() == b"0", "offline exit")
    summary, check = (json.loads(files[n]) for n in ("summary.json", "terminal-cli-required-check.json"))
    for rec in (summary, check):
        require(rec["state"] == "verified" and rec["verified_unique_rows"] == rec["expected_unique_rows"] == 30, "reference incomplete")
        require(all(rec[k] == ref[k] for k in ("run_id", "graph_sha256", "manifest_sha256")), "publication mismatch")
        require(rec["scientific_digests"] == dict.fromkeys(("generation", "independent_replay"), ref["science_sha256"]), "science digest")
    require(all(summary[k] == ref[k] for k in ("source_revision", "admission_revision")), "source mismatch")
    b, common = design["B"], design["common"]
    for family, count in (("primary", 18), ("timed", 12)):
        batch = [json.loads(files[f"archive/batches/{phase}/{family}.json"]) for phase in ("generation", "independent_replay")]
        require(batch[0]["rows"] == batch[1]["rows"] == check[family+"_rows"] and len(batch[0]["rows"]) == count, "public row disagreement")
        for source in batch:
            g = source["graph"]
            require(g["sha256"] == ref["graph_sha256"] and g["arm_ids"] == common["arm_ids"], "graph mismatch")
            require(all(g[k] == b[k] for k in ("case_id", "bank_id", "task_id", "direction")), "task mismatch")
            require(all(g[k] == ref[k] for k in ("grid_n", "edge_samples")), "setting mismatch")
            require(all(g[k] == source["task"][k] == task[k] for k in ("q_start", "q_goal", "direction")), "endpoints differ")
    rows = []
    needed = set(product(common["arm_ids"], common["domains"], b["policies"]))
    for r in check["timed_rows"]:
        key = (r["arm_id"], r["domain"], r["policy"])
        require(key in needed, "duplicate or extra archived row")
        needed.remove(key)
        require(r["ticks"] == ref["timed_ticks"] and r["evaluated_edge_samples"] == ref["edge_samples"]
                and r["duration"] == b["duration"] and r["status"] == "success"
                and r["reachability"]["certified_exact_horizon"] is True, "wrong archived timing semantics")
        rows.append(("B", tag, b["case_id"], b["bank_id"], b["task_id"], key[0], key[1], b["policies"][key[2]],
                     ref["grid_n"], ref["edge_samples"], r["ticks"], ref["run_id"], ref["graph_sha256"],
                     *(r[k] for k in REF[len(KEY)+2:])))
    require(not needed, "missing archived rows")
    return rows


def build(root, d, include_archives=True):
    for name, sha in d["inputs"].items():
        pin(root / name, sha)
    def config(path):
        return json.loads((root / path).read_bytes())
    p = config("configs/planar_paths/planar_2r_v1.json")
    candidate = config("configs/planar_paths_p05a/planar_2r_p05a_v1.json")
    bank = config("configs/v4/integrated_task_bank_v1.json")
    r, b, c = d["R"], d["B"], d["common"]
    m = p["matrix"]
    cal = m["scopes"]["calibration"]
    require(candidate["study_id"] == d["solver_study_id"] and candidate["timing"]["candidate_clock_ticks"] == [128,256,512], "wrong solver/clock")
    require(c["acceptance"] == p["numerics"]["acceptance"] and r["selection_per_bank"] == p["p05_review"]["selection_per_bank"], "threshold/selection mismatch")
    require((cal["case_ids"], cal["task_ids_by_bank"], m["bank_ids"], m["arm_ids"], m["domain_ids"], m["policy_ids"]) ==
            (r["cases"], r["task_ids_by_bank"], r["bank_order"], c["arm_ids"], c["domains"], r["objectives"]), "wrong physical roster")
    tasks = {}
    for group in bank["banks"]:
        for task in group["tasks"]:
            k = group["bank_id"], task["task_id"]
            require(k not in tasks, "duplicate bank key")
            tasks[k] = task
    blocks = []
    for case, name in product(r["cases"], r["bank_order"]):
        for task in r["task_ids_by_bank"][name]:
            t = tasks[name, task]
            blocks.append((case, name, task, *t["q_start"], *t["q_goal"], *t["direction"]))
    arms, doms = c["arm_ids"], c["domains"]
    physical = b["case_id"], b["bank_id"], b["task_id"]
    fresh, controls, links = [], [], []
    for tick, arm, dom, policy in product(b["new_ticks"], arms, doms, b["policies"].values()):
        fresh.append(("B", "fresh", *physical, arm, dom, policy, 65, 32, tick))
    for setting, case in product(r["settings_grid_edge"], r["cases"]):
        for block in blocks:
            if block[0] != case:
                continue
            for arm, dom in product(arms, doms):
                for obj in r["objectives"]:
                    fresh.append(("R", "fresh", *block[:3], arm, dom, obj, *setting, ""))
                if setting == r["report_at"]:
                    controls.append((*block[:3], arm, dom, *setting))
    for role, axis, coarse, fine in [
        ("coarse_clock", "timed_ticks", ("fresh",65,32,128), ("fresh",65,32,256)),
        ("clock_decision", "timed_ticks", ("fresh",65,32,256), ("v6",65,32,512)),
        ("spatial", "timed_grid", ("fresh",65,32,256), ("study_a",129,32,256))]:
        for arm, dom, obj in product(arms, doms, b["policies"].values()):
            links.append(("B",axis,role,*physical,arm,dom,obj,*coarse,*fine))
    for axis, (a,z) in zip(r["comparison_axes"],r["comparison_setting_indices"]):
        for block,arm,dom,obj in product(blocks, arms,doms,r["objectives"]):
            links.append(("R",axis,axis,*block[:3],arm,dom,obj,"fresh",*r["settings_grid_edge"][a],"","fresh",*r["settings_grid_edge"][z],""))
    for data, n in [(blocks,24),(fresh,1320),(controls,144),(links,900)]:
        require(len(data) == len(set(data)) == n, f"roster mismatch for {n}")
    require(Counter(k[0] for k in fresh) == {"B":24,"R":1296}, "unexpected fresh split")
    groups = Counter((k[0],k[2],k[7],k[8]) for k in links)
    require(len(groups)==24 and Counter(groups.values()) == {3:12,72:12}, "unexpected comparison groups")
    result = {"blocks.csv":(BLOCK,blocks),"fresh_keys.csv":(KEY,fresh),"control_keys.csv":(CTRL,controls),"comparisons.csv":(EDGE,links)}
    if include_archives:
        refs = []
        for tag, ref in d["published"].items():
            refs.extend(public_rows(root, tag, ref, d, tasks[physical[1:]]))
        result["timed_references.csv"] = (REF, refs)
        pool = set(fresh) | {k[:len(KEY)] for k in refs}
        seen = set()
        for k in links:
            for start in (9,13):
                target = (k[0], k[start], *k[3:9], *k[start+1:start+4])
                require(target in pool, "bad comparison operand")
                seen.add(target)
        require(len(pool) == 1344 and seen == pool, "unpaired result slot")
    return result


def coverage(path, columns, expected):
    with path.open("r", newline="", encoding="utf-8-sig") as fd:
        reader = csv.DictReader(fd, strict=True)
        h = reader.fieldnames
        require(h and len(set(h)) == len(h) and set(columns) <= set(h), "missing or duplicate columns")
        got = []
        for row in reader:
            require(None not in row and None not in row.values(), f"malformed row {reader.line_num}")
            got.append(tuple(row[k] for k in columns))
    needed, have = set(tuple(map(str, row)) for row in expected), set(got)
    require(have == needed and len(got)==len(have),
            f"missing={len(needed-have)}, extra={len(have-needed)}, duplicate={len(got)-len(have)}")
    print(f"Key coverage only for {path.name}: {len(needed)} unique rows")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--stage", choices=("B","R","all"), default="all")
    ap.add_argument("--fresh", type=Path, help="optional actual readback export for this stage")
    ap.add_argument("--controls", type=Path, help="optional actual R control export")
    args = ap.parse_args()
    design = json.loads(pin(HERE / "design.json", SPEC))
    manifests = build(args.repo, design, args.stage != "R")
    for name,(fields,data) in manifests.items():
        require((HERE / name).read_bytes() == render(fields,data), f"changed {name}")
    print("Design matched. New B=24, R=1296. R control bundles=144. Comparison pairs=900.")
    if args.stage != "R":
        print("172 public file hashes and two sets of 30 archived rows matched. Timed comparison references=24.")
    if args.fresh:
        expected = [k for k in manifests["fresh_keys.csv"][1] if args.stage in (k[0],"all")]
        coverage(args.fresh, KEY, expected)
    if args.controls:
        require(args.stage != "B", "B has no R control bundles")
        coverage(args.controls, CTRL, manifests["control_keys.csv"][1])
    print("No solver launched. No budget, Git ancestry, numerical result or closeout certified.")


if __name__ == "__main__":
    try:
        main()
    except (OSError,ValueError,TypeError,KeyError,IndexError,csv.Error) as e:
        sys.exit(f"CHECK FAILED: {e}")
