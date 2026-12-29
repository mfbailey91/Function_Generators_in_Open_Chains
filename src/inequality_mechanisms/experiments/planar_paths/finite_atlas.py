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
        review_inputs={
            name: sha(repo / PLAN / name)
            for name in (
                "RESEARCH.md.txt",
                "REPRODUCE.md",
                "check_readback.py.txt",
                "arithmetic.json",
                "browser.json",
                "browser_check.py.txt",
                "verification/study_b/REVIEW.md",
                "verification/study_r/REVIEW.md",
            )
        },
        design_sha256=digest(scope(repo, "atlas")),
        renderer={
            k: sha(HERE / k)
            for k in ("finite_atlas.py", "finite_motion.js", "finite_view.html")
        },
    )


def claims_csv(data: Data) -> str:
    """Keep the registered denominators and selected examples in the review."""
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(
        [
            "scope",
            "objective",
            "domain",
            "step",
            "denominator",
            "fourbar",
            "gearbox",
            "ties",
            "unresolved",
            "median_raw_difference",
            "median_percent",
            "decision",
            "evidence",
            "case_id",
            "task_id",
            "raw_difference",
        ]
    )
    for result in data["decisions"]["R"]["by_objective_domain"]:
        objective, domain = result["objective"], result["domain"]
        group = [
            x
            for x in data["contrasts"]
            if (x["grid_n"], x["edge_samples"], x["objective"], x["domain"])
            == ("65", "32", objective, domain)
        ]
        counts = Counter(x["favored"] for x in group)
        require(len(group) == 24, "Incorrect block denominator")

        def center(field: str) -> float | None:
            values = [float(x[field]) for x in group if x[field]]
            return median(values) if values else None

        writer.writerow(
            [
                "R",
                objective,
                domain,
                "65/32",
                len(group),
                *(counts[x] for x in ("fourbar", "gearbox", "tie", "unclassified")),
                center("fourbar_minus_gearbox"),
                center("percent"),
                result["status"],
                "R-contrasts.csv",
                "",
                "",
                "",
            ]
        )
    for bank, selections in data["selections"].items():
        for name, item in selections.items():
            detail = item or {}
            writer.writerow(
                [
                    bank,
                    "load",
                    "full_paired",
                    name,
                    1 if item else 0,
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "selected" if item else "absent",
                    "R-contrasts.csv",
                    detail.get("case_id"),
                    detail.get("task_id"),
                    detail.get("fourbar_minus_gearbox"),
                ]
            )
    for g in data["groups"]:
        study = "R" if g["role"] in ("grid", "edge_samples") else "B"
        writer.writerow(
            [
                study,
                g["objective"],
                g["domain"],
                g["role"],
                g["comparison_count"],
                "",
                "",
                "",
                g["classification_counts"].get("unavailable_objective", 0),
                "",
                "",
                g["status"],
                study + "-comparisons.csv",
                "",
                "",
                "",
            ]
        )
    return output.getvalue()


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
        and check["blocks"] == 24
        and check["endpoint_checks"] == 144
        and check["mode"] == "settled"
        and check["exports"] == len(data["exports"])
        and check["schedule_checks"] == 48,
        "Require tested rendering",
    )
    verdict = (
        "reduced_verified_stable_on_tested_steps"
        if all(g["status"] == "pass" for g in data["groups"])
        else "reduced_verified_with_limitations"
    )
    arithmetic = read(repo / PLAN / "arithmetic.json")
    require(
        all(
            arithmetic[s]["manifest_sha256"]
            == data["audit"][s]["receipt"]["manifest_sha256"]
            for s in ("B", "R")
        )
        and (
            arithmetic["verified_slots"],
            arithmetic["control_bundles"],
            arithmetic["comparisons"],
        )
        == (1320, 144, 900)
        and all(
            arithmetic[s]["groups_passed"]
            == sum(
                g["status"] == "pass"
                for g in panel(repo / FINITE_PARENT / RUNS[s])["groups"]
            )
            for s in ("B", "R")
        ),
        "Arithmetic review mismatch",
    )
    decision = dict(
        disposition=verdict,
        integrity="verified",
        groups=data["groups"],
        studies=data["decisions"],
        physical_scope="three symmetric cases, eight tasks",
        physical_interpretation=arithmetic["paired"],
        stability={s: data["decisions"][s]["numerical_stability"] for s in ("B", "R")},
        fresh_slots=1320,
        control_bundles=144,
        comparisons=900,
        archived_timed_references=24,
        limitations=[
            "Only three symmetric cases",
            "Timed schedule for one task",
            "Feasible incumbents excluded from optimum contrasts",
            "Sampled capacity and memory monitoring have finite resolution",
        ],
        owner_review="pending",
        full_campaign_credit=0,
    )
    ledger = claims_csv(data)
    root = repo / result["root"] / "review"
    root.mkdir(parents=True)
    for name, text in data["exports"].items():
        save(root / name, text.encode())
    save(root / "index.html", html)
    save(root / "decision.json", encode(decision))
    save(root / "summary.md", (repo / PLAN / "RESEARCH.md.txt").read_bytes())
    for s in ("b", "r"):
        review = (
            repo / PLAN / "verification" / ("study_" + s) / "REVIEW.md"
        ).read_text()
        for artifact in ("authenticated.json", "portable.json", "terminal.json"):
            review = review.replace(
                "](" + artifact + ")", "](study_" + s + "-" + artifact + ")"
            )
        save(
            root / ("study_" + s + ".md"),
            review.replace("](../../RUNBOOK.md)", "](reproduce.md)").encode(),
        )
        for artifact in ("authenticated.json", "portable.json", "terminal.json"):
            save(
                root / ("study_" + s + "-" + artifact),
                (repo / PLAN / "verification" / ("study_" + s) / artifact).read_bytes(),
            )
    for name in ("arithmetic.json", "browser.json"):
        save(root / name, (repo / PLAN / name).read_bytes())
    save(root / "claims.csv", ledger.encode())
    save(root / "receipts.json", encode(data["audit"]))
    save(root / "reproduce.md", (repo / PLAN / "REPRODUCE.md").read_bytes())
    save(
        root / "SHA256SUMS",
        "".join(f"{x['sha256']}  {p}\n" for p, x in inventory(root).items()).encode(),
    )
    return dict(
        disposition=verdict,
        root=str(root.relative_to(repo)),
        index_sha256=sha(root / "index.html"),
    )
