"""Read the historical joined contrasts and compare them with eight selected means."""

import argparse
import gzip
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path


def read(path):
    return json.loads(path.read_bytes())


def check(condition, message):
    if not condition:
        raise ValueError(message)


def trace(repo):
    base = repo / "results/v4_review"
    study = base / "v4_6_integrated_application_study"
    catalog = read(base / "v4_8_incomplete_review/claim_sources.json")["sources"]
    readout = read(base / "v4_8_review_corrections/effect_readout.json")["rows"]
    policies = {
        "planning": "dijkstra",
        "tracking": "dls_0_05_uniform_scale",
        "force": "unit_task_direction",
        "flow": "u_euclidean",
    }
    expected = {
        (b, c, p) for b in ("neutral", "application") for c, p in policies.items()
    }
    keys = [(r["bank_id"], r["column_id"], r["policy_id"]) for r in readout]
    check(len(keys) == 8 and set(keys) == expected, "selected policy matrix changed")
    data = defaultdict(dict)
    paths = sorted((study / "joined").glob("*/*.jsonl.gz"))
    for path in paths:
        with gzip.open(path, "rt", encoding="utf-8") as rows:
            for line in rows:
                row = json.loads(line)
                pair = row["case_or_pair_id"], row["task_id"]
                for policy in row["policies"]:
                    key = row["bank_id"], policy["column_id"], policy["policy_id"]
                    if key in expected:
                        check(pair not in data[key], f"duplicate pair {key} {pair}")
                        data[key][pair] = policy["paired_continuous_contrast"]

    output = []
    historical_case = "span_j1_095_j2_095"
    for key, row in zip(keys, readout):
        bank, column, policy = key
        sources = [s for s in catalog if s["source_id"] == row["source_id"]]
        check(len(sources) == 1, f"missing or duplicate source {key}")
        source = sources[0]
        identity = source["source_identity"]
        relative = Path(identity["relative_path"])
        check(relative == Path("summaries") / (bank + ".json"), f"wrong summary {key}")
        check(
            identity["registered_root"] == str(study.relative_to(repo)),
            f"wrong root {key}",
        )
        check(
            identity["source_record_sha256"] == row["source_record_sha256"],
            f"source hash {key}",
        )
        summary_path = study / relative
        summaries = [
            p
            for p in read(summary_path)["policies"]
            if (p["column_id"], p["policy_id"]) == (column, policy)
        ]
        check(len(summaries) == 1, f"missing or duplicate summary {key}")
        summary = summaries[0]
        contrasts = data[key]
        defined = {pair: v for pair, v in contrasts.items() if v is not None}
        mean = math.fsum(defined.values()) / len(defined)
        check(
            len(contrasts)
            == summary["n_attempted_pairs"]
            == row["coverage"]["attempted"],
            f"attempted count {key}",
        )
        check(
            len(defined) == summary["n_defined_pairs"] == row["coverage"]["defined"],
            f"defined count {key}",
        )
        check(
            mean
            == summary["conditional_mean_contrast"]
            == source["estimator"]["estimate"]
            == row["estimate"],
            f"mean mismatch {key}",
        )
        output.append(
            {
                "bank": bank,
                "column": column,
                "policy": policy,
                "estimate": mean,
                "attempted": len(contrasts),
                "defined": len(defined),
                "historical_case_defined": sum(
                    case == historical_case for case, _ in defined
                ),
                "summary_file_sha256": hashlib.sha256(
                    summary_path.read_bytes()
                ).hexdigest(),
                "source_id": row["source_id"],
                "source_record_sha256": row["source_record_sha256"],
            }
        )
    return {
        "joined_files_read": len(paths),
        "historical_case": historical_case,
        "source_comparison": "exact_match",
        "rows": output,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", nargs="?", type=Path, default=Path.cwd())
    print(
        json.dumps(trace(parser.parse_args().repo.resolve()), indent=2, allow_nan=False)
    )
