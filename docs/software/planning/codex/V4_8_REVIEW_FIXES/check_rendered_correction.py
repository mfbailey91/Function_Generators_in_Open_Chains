from __future__ import annotations

import hashlib
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path


class TableReader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        if tag in {"td", "th"} and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        if tag == "tr":
            self.rows.append(self.row)
            self.row = None


root = Path(sys.argv[1])
acceptance = json.loads(Path(sys.argv[2]).read_bytes())
manifest = json.loads((root / "manifest.json").read_bytes())
html = (root / "index.html").read_text()
reader = TableReader()
reader.feed(html)
header, *content = reader.rows
assert "Defined / attempted" in header and "Outcome meaning" in header, header
col = {name: i for i, name in enumerate(header)}
out = {}
by_column = dict(
    zip(
        ("planning", "tracking", "force", "flow"),
        acceptance["selected_metrics_to_preserve"],
        strict=True,
    )
)
assert len(content) == 8
for row in content:
    column, bank = row[col["Column"]], row[col["Bank"]]
    accepted = by_column[column]
    expected = accepted["banks"][bank]
    assert row[col["Policy"]] == accepted["policy"]
    assert row[col["Unit"]] == accepted["unit"]
    assert float(row[col["Selected mean"]]) == expected["estimate"]
    assert int(row[col["Intended"]]) == expected["attempted"] + expected["missing"]
    assert (
        row[col["Defined / attempted"]]
        == f"{expected['defined']}/{expected['attempted']}"
    )
    assert int(row[col["Missing"]]) == expected["missing"]
    names = ("Both", "Four-bar only", "Gearbox only", "Neither")
    outcomes = [int(row[col[name]]) for name in names]
    assert outcomes == [
        expected[key]
        for key in (
            "joint_success",
            "fourbar_only_success",
            "gearbox_only_success",
            "neither_success",
        )
    ]
    assert sum(outcomes) == expected["attempted"]
    out[f"{column}/{bank}"] = {
        "displayed_coverage": row[col["Defined / attempted"]],
        "selected_mean": float(row[col["Selected mean"]]),
        "paired_outcomes": outcomes,
        "outcome_meaning": row[col["Outcome meaning"]],
    }
assert len(out) == 8
force_text = out["force/neutral"]["outcome_meaning"].lower()
flow_text = re.sub(r"<[^>]+>", " ", html).lower()
assert "unit" in force_text and "feas" in force_text
assert "unscaled" in flow_text and "horizon" in flow_text and "both" in flow_text
assert "incomplete execution" in html.lower()
assert "1/1" not in {row["displayed_coverage"] for row in out.values()}
for file in manifest["files"]:
    data = (root / file["path"]).read_bytes()
    assert file["byte_count"] == len(data)
    assert file["sha256"] == hashlib.sha256(data).hexdigest()
assert manifest["scientific_status"] == "incomplete_execution"
print(
    json.dumps(
        {
            "status": "passed",
            "method": "independent HTML text and table parse against acceptance matrix",
            "source_revision": manifest["source_git_revision"],
            "verified_artifact_files": len(manifest["files"]),
            "verified_display_rows": out,
        },
        sort_keys=True,
        indent=2,
    )
)
