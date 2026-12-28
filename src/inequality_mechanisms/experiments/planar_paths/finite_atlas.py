"""Offline finite 2R atlas from the exact public operands and verification receipts."""

from __future__ import annotations

import base64
import csv
import gzip
import hashlib
import io
import json
from collections import Counter
from pathlib import Path
from statistics import median

from inequality_mechanisms.audits.finite_admission import (
    FINITE_PARENT,
    INPUTS,
    PLAN,
    RUNS,
    Data,
    digest,
    file_for,
    git,
    read,
    require,
    scope,
    sha,
)

from .acceptance import Slot
from .finite_analysis import _archived, _times
from .finite_analysis_inputs import Plan, references
from .finite_analysis_pairs import Outcome
from .finite_driver import verify_archive
from .finite_evidence import batches, encode, inventory, save
from .p05a_protocol import load_p05a_protocol

HERE = Path(__file__).parent


def archive_only(repo: Path) -> Data:
    """An explicitly incomplete view. No fitted or synthetic observations."""
    scope(repo, "B")
    plan = Plan(repo, load_p05a_protocol(repo))
    items: dict[Slot, Outcome] = {}
    _archived(plan, references(plan), items)
    return dict(
        mode="references",
        timed=_times(plan, items),
        exports={"archived.csv": (repo / INPUTS / "timed_references.csv").read_text()},
        blocks={},
        contrasts=[],
        groups=[],
        decisions={},
        routes=[],
        selections={},
        audit={},
    )


def pack_control(capture: Data) -> str:
    return base64.b64encode(
        gzip.compress(encode(capture), compresslevel=5, mtime=0)
    ).decode()


def panel(root: Path) -> Data:
    folder = root / "report"
    return {p.stem: json.loads(p.read_bytes()) for p in folder.glob("*.json")}


def read_panels(b: Path, r: Path, *, software: bool = False) -> Data:
    rb, rr = panel(b), panel(r)
    files = {
        study + "-" + p.name: p.read_text()
        for study, root in (("B", b), ("R", r))
        for p in (root / "report").glob("*.csv")
    }
    contrasts = list(csv.DictReader(io.StringIO(files["R-contrasts.csv"])))
    require(len(contrasts) == 432 and len(rb["timed"]) == 48, "Incomplete atlas inputs")
    return dict(
        mode="fixture" if software else "settled",
        timed=rb["timed"],
        exports=files,
        blocks={},
        contrasts=contrasts,
        groups=rb["groups"] + rr["groups"],
        decisions={"B": rb["decision"], "R": rr["decision"]},
        routes=rb["routes"],
        selections=rr["selections"],
        audit={},
    )


def settled(repo: Path) -> Data:
    roots = {s: repo / FINITE_PARENT / RUNS[s] for s in ("B", "R")}
    data = read_panels(roots["B"], roots["R"])
    for study, root in roots.items():
        receipt = verify_archive(repo, study)
        doc = read(root / "manifest.json")
        data["audit"][study] = dict(
            receipt=receipt,
            admission=doc["config"]["admission"],
            source=doc["config"]["source_revision"],
            phases=doc["phases"],
            cpu_seconds=doc["cpu_seconds"],
            elapsed_seconds=doc["elapsed_seconds"],
        )
    cfg = read(roots["R"] / "manifest.json")["config"]
    for batch in batches(roots["R"], cfg, "generation"):
        for capture in batch["controls"]:
            row = capture["bundles"][0]
            key = row["case_id"] + "/" + row["task_id"]
            require(
                key not in data["blocks"] and len(capture["bundles"]) == 6,
                "Duplicate block",
            )
            data["blocks"][key] = pack_control(capture)
    require(
        len(data["blocks"]) == 24
        and len(data["groups"]) == 24
        and sum(g["comparison_count"] for g in data["groups"]) == 900,
        "Incomplete groups",
    )
    return data


def render(data: Data) -> str:
    template = (HERE / "finite_view.html").read_text()
    js = (HERE / "finite_motion.js").read_text()
    require("</script" not in js.lower(), "Invalid inline motion asset")
    return template.replace("/* MOTION */", js).replace(
        "/* DATA */", encode(data).decode().replace("<", "\\u003c")
    )


def atlas_admission(repo: Path, source: str) -> Data:
    anchors = {s: verify_archive(repo, s)["manifest_sha256"] for s in ("B", "R")}
    return dict(
        study="atlas",
        source_revision=source,
        archives=anchors,
        design_sha256=digest(scope(repo, "atlas")),
        renderer={
            k: sha(HERE / k)
            for k in ("finite_atlas.py", "finite_motion.js", "finite_view.html")
        },
    )


def summaries(data: Data) -> tuple[str, str]:
    claims = io.StringIO()
    writer = csv.writer(claims, lineterminator="\n")
    writer.writerow(
        (
            "objective",
            "domain",
            "scope",
            "fourbar",
            "gearbox",
            "tie",
            "unclassified",
            "median_raw_difference",
            "evidence",
        )
    )
    parts = [
        "# Finite planar 2R review",
        "",
        "Three symmetric cases share eight physical moves. "
        "The 24 case–task blocks are paired. "
        "Every optimum is separate. These measurements cannot establish "
        "population or hardware behavior.",
        "",
    ]
    for objective in ("travel", "load", "loss"):
        for domain in ("historical_b", "full_paired"):
            matched = [
                row
                for row in data["contrasts"]
                if (row["grid_n"], row["edge_samples"], row["objective"], row["domain"])
                == ("65", "32", objective, domain)
            ]
            counts = Counter(row["favored"] for row in matched)
            require(sum(counts.values()) == 24, "Missing contrast")
            values = [
                float(row["fourbar_minus_gearbox"])
                for row in matched
                if row["fourbar_minus_gearbox"]
            ]
            center = median(values) if values else None
            writer.writerow(
                [
                    objective,
                    domain,
                    "65/32",
                    *(counts[x] for x in ("fourbar", "gearbox", "tie", "unclassified")),
                    center,
                    "R-contrasts.csv",
                ]
            )
            parts.append(
                f"- {objective}, {domain}. Four-bar favored {counts['fourbar']}/24, "
                f"gearbox {counts['gearbox']}/24, "
                f"ties {counts['tie']}, unavailable {counts['unclassified']}. "
                f"Median four-bar minus gearbox {center}."
            )
    parts.extend(
        [
            "",
            "The timed task compares clocks separately from the grid. "
            "The 256-tick loss decision is "
            + data["decisions"]["B"]["task_256_tick_loss"]
            + ". See B-comparisons.csv for each of the 36 comparisons.",
            "",
            "Fixed-feed loss and exact-deadline loss answer different questions. "
            "See decision.json for all numerical limitations. "
            "The full studies receive no credit. Human review is pending.",
            "",
        ]
    )
    return "\n".join(parts), claims.getvalue()


def publish(repo: Path) -> Data:
    from inequality_mechanisms.audits.finite_admission import preflight

    result = preflight(repo, "atlas")
    require(
        git(repo, "rev-parse", "HEAD^")
        == read(repo / file_for("atlas"))["source_revision"],
        "Atlas source mismatch",
    )
    data = settled(repo)
    html = render(data).encode()
    check = read(repo / PLAN / "browser.json")
    require(
        check["page_sha256"] == hashlib.sha256(html).hexdigest()
        and check["passed"] is True
        and check["blocks"] == 24,
        "Require tested rendering",
    )
    verdict = (
        "reduced_verified_stable_on_tested_steps"
        if all(g["status"] == "pass" for g in data["groups"])
        else "reduced_verified_with_limitations"
    )
    decision = dict(
        disposition=verdict,
        integrity="verified",
        groups=data["groups"],
        studies=data["decisions"],
        physical_scope="three symmetric cases, eight tasks",
        owner_review="pending",
        full_campaign_credit=0,
    )
    summary, ledger = summaries(data)
    root = repo / result["root"] / "review"
    root.mkdir(parents=True)
    for name, text in data["exports"].items():
        save(root / name, text.encode())
    save(root / "index.html", html)
    save(root / "decision.json", encode(decision))
    save(root / "summary.md", summary.encode())
    save(root / "claims.csv", ledger.encode())
    save(root / "receipts.json", encode(data["audit"]))
    save(root / "reproduce.md", (repo / PLAN / "RUNBOOK.md").read_bytes())
    save(
        root / "SHA256SUMS",
        "".join(f"{x['sha256']}  {p}\n" for p, x in inventory(root).items()).encode(),
    )
    return dict(
        disposition=verdict,
        root=str(root.relative_to(repo)),
        index_sha256=sha(root / "index.html"),
    )
