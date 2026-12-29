"""Exact handoff identities and key crosswalk for the finite 2R readback."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .acceptance import AttemptKey, RefinementSetting
from .loss_study import nominal_loss_model
from .p05a_operands import digest_operands, frozen_task_operands
from .protocol import PlanarProtocol

Record = dict[str, Any]
INPUTS = Path("docs/software/planning/codex/PLANAR_2R_FINITE_CLOSEOUT/inputs")
_INDEX = "aa0edb15eb658588ab7c34694946e4df70e0f9ee8e116118c8efc8ae18700c92"
POLICIES = {"with_waits": "timed_loss", "no_waits": "timed_loss_no_wait"}
KEY = ("case_id", "bank_id", "task_id", "arm_id", "domain", "objective")
SETTINGS = ("grid_n", "edge_samples", "timed_ticks")
CONTROL = (*KEY[:-1], *SETTINGS[:2])
SLOT = ("study", "origin", *KEY, *SETTINGS)


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def fields(row: Record, names: tuple[str, ...]) -> tuple[str, ...]:
    return tuple("" if row[k] is None else str(row[k]) for k in names)


def pinned(root: Path, name: str, sha: str) -> bytes:
    target = root / name
    if (
        not target.is_relative_to(root)
        or target.resolve() != target
        or not target.is_file()
    ):
        raise ValueError(f"missing or aliased input {name}")
    raw = target.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == sha, f"changed input {name}")
    return raw


def _members(root: Path, digest: str) -> dict[str, bytes]:
    result = {}
    for line in pinned(root, "SHA256SUMS", digest).decode().splitlines():
        sha, name = line.split("  ", 1)
        require(name not in result, "duplicate file in publication manifest")
        result[name] = pinned(root, name, sha)
    return result


class Plan:
    """Read all proposal pins without importing or dispatching external scripts."""

    def __init__(self, repo: Path, protocol: PlanarProtocol):
        self.repo = repo.resolve()
        self.protocol = protocol
        raw = _members(self.repo / INPUTS, _INDEX)
        self.design = json.loads(raw["design.json"])
        self.tables = {
            name: list(csv.DictReader(io.StringIO(blob.decode()), strict=True))
            for name, blob in raw.items()
            if name.endswith(".csv")
        }
        for name, pin in self.design["inputs"].items():
            pinned(self.repo, name, pin)
        model = protocol.config["p04_losses"]
        require(
            self.design["common"]["acceptance"]
            == protocol.config["numerics"]["acceptance"]
            and self.design["solver_study_id"] == protocol.config["study_id"]
            and model["q_feed"] == self.design["common"]["q_feed"]
            and model["force_magnitude"]
            == self.design["common"]["force_magnitude_for_loss"]
            and model["winding_coefficients"] == [1.0, 1.0]
            and model["viscous_coefficients"] == [0.05, 0.05]
            and model["timed_sensitivity"]["terminal_clock"] == "exact_tick_horizon"
            and model["timed_sensitivity"]["charged_waits"] is True,
            "incompatible finite model or numerical contract",
        )

    def rows(self, name: str, study: str) -> list[Record]:
        return [r for r in self.tables[name] if r.get("study", study) == study]


def _publication(plan: Plan, ref: Record) -> Record:
    files = _members(plan.repo / ref["folder"], ref["index_sha256"])
    require(
        len(files) == ref["member_count"]
        and hashlib.sha256(files["archive/manifest.json"]).hexdigest()
        == ref["manifest_sha256"]
        and files["terminal-cli-required-check.exit"].strip() == b"0",
        "reference publication inventory or exit differs",
    )
    summary = json.loads(files["summary.json"])
    cli = json.loads(files["terminal-cli-required-check.json"])
    phases = ("generation", "independent_replay")
    for record in [summary, cli]:
        require(
            record["state"] == "verified"
            and record["verified_unique_rows"] == record["expected_unique_rows"] == 30
            and all(
                record[k] == ref[k]
                for k in ("run_id", "graph_sha256", "manifest_sha256")
            )
            and record["scientific_digests"]
            == dict.fromkeys(phases, ref["science_sha256"]),
            "unverified archived reference",
        )
    require(
        all(summary[k] == ref[k] for k in ("source_revision", "admission_revision"))
        and cli["readback"]["measurement"]["proof_events_by_phase"]
        == dict.fromkeys(phases, 12)
        and cli["identity"]["source_revision"] == ref["admission_revision"]
        and cli["identity"]["task_digest"]
        == plan.design["inputs"]["configs/v4/integrated_task_bank_v1.json"]
        and cli["identity"]["bank_digest"]
        == plan.design["inputs"]["results/v3_review/v3_6d_span_corpus/registry.json"],
        "reference identity or proof inventory differs",
    )
    config = json.loads(
        pinned(
            plan.repo,
            f"configs/planar_paths_p05a/{ref['run_id']}.json",
            cli["identity"]["config_digest"],
        )
    )
    model = digest_operands(asdict(nominal_loss_model(plan.protocol.config)))
    batches = []
    proofs: dict[str, dict[AttemptKey, str]] = {}
    for phase in phases:
        batch = json.loads(files[f"archive/batches/{phase}/timed.json"])
        graph = batch["graph"]
        contract = config["timing_work"][phase]
        require(
            config["protocol_sha256"] == plan.protocol.digest
            and config["study_id"] == plan.design["solver_study_id"]
            and contract["phase"] == phase
            and contract["model_sha256"] == model
            and contract["source_revision"] == ref["source_revision"]
            and contract["shape"] == [ref[k] for k in SETTINGS]
            and contract["graph_sha256"] == ref["graph_sha256"]
            and digest_operands(contract) == batch["contract_sha256"],
            "archived timing model or work identity differs",
        )
        require(
            batch["phase"] == phase
            and batch["family"] == "timed"
            and batch["rows"] == cli["timed_rows"]
            and batch["run_id"] == ref["run_id"]
            and graph["sha256"] == ref["graph_sha256"]
            and graph["grid_n"] == ref["grid_n"]
            and graph["edge_samples"] == ref["edge_samples"]
            and graph["arm_ids"] == plan.design["common"]["arm_ids"]
            and graph["task_bank_sha256"] == plan.protocol.task_bank["sha256"]
            and graph["geometry_sha256"] == plan.protocol.task_bank["geometry_digest"],
            "archived timing shard mismatch",
        )
        batches.append(batch)
        events = json.loads(files[f"{phase}-measurements.json"])["events"]
        proofs[phase] = {}
        for event in events:
            if event["event"] != "p05a_timing_proof":
                continue
            key = AttemptKey(**event["key"])
            require(
                key not in proofs[phase]
                and event["diagnostic_phase"] == phase
                and event["contract_sha256"] == batch["contract_sha256"]
                and event["graph_sha256"] == graph["sha256"]
                and event["horizon"] == ref["timed_ticks"]
                and event["complete"] is True
                and event["reused"] is False
                and event["passes_completed"] == 2,
                "archived proof key or completion mismatch",
            )
            proofs[phase][key] = digest_operands(event)
        require(len(proofs[phase]) == 12, "missing archived timed proof")
    require(
        all(batches[0][k] == batches[1][k] for k in ("graph", "task")),
        "inconsistent archived operands",
    )
    return {**batches[0], "proofs": proofs}


def references(plan: Plan) -> dict[str, Record]:
    """Authenticate graph, solver witnesses and both proof sets for each old clock."""
    result: dict[str, Record] = {}
    for origin, ref in plan.design["published"].items():
        bundle = _publication(plan, ref)
        graph = bundle["graph"]
        result[origin] = bundle
        crosswalk = {
            fields(r, SLOT): r
            for r in plan.rows("timed_references.csv", "B")
            if r["origin"] == origin
        }
        for row in bundle["rows"]:
            key = AttemptKey(
                graph["case_id"],
                graph["bank_id"],
                graph["task_id"],
                row["arm_id"],
                row["domain"],
                POLICIES[row["policy"]],
            )
            task = frozen_task_operands(plan.protocol, key)
            require(
                bundle["task"] == task
                and all(graph[k] == task[k] for k in task)
                and row["ticks"] == ref["timed_ticks"]
                and row["duration"] == plan.design["B"]["duration"]
                and row["evaluated_edge_samples"] == ref["edge_samples"]
                and row["status"] == "success"
                and row["reachability"]["certified_exact_horizon"] is True
                and all(key in proof for proof in bundle["proofs"].values()),
                "reference task, clock or coverage differs",
            )
            setting = RefinementSetting(
                graph["grid_n"], graph["edge_samples"], row["ticks"]
            )
            actual = {
                **slot("B", origin, key, setting),
                "graph_sha256": graph["sha256"],
                "run_id": bundle["run_id"],
                **{
                    k: row[k]
                    for k in (
                        "status",
                        "duration",
                        "loss",
                        "copper",
                        "drag",
                        "wait_ticks",
                        "actuator_travel",
                    )
                },
            }
            require(
                crosswalk.pop(fields(actual, SLOT), None)
                == {k: str(v) for k, v in actual.items()},
                "changed or duplicate reference crosswalk",
            )
        require(not crosswalk, "incomplete archived key crosswalk")
    grids = {"grid_n", "node_count", "edge_count", "start", "goal", "sha256"}
    a, b = result["v6"]["graph"], result["study_a"]["graph"]
    require(
        {k: v for k, v in a.items() if k not in grids}
        == {k: v for k, v in b.items() if k not in grids}
        and a["sha256"] != b["sha256"],
        "reference graphs changed physical model",
    )
    return result


def slot(
    study: str, origin: str, key: AttemptKey, setting: RefinementSetting
) -> Record:
    return dict(
        study=study,
        origin=origin,
        case_id=key.case_id,
        bank_id=key.bank_id,
        task_id=key.task_id,
        arm_id=key.arm_id,
        domain=key.domain_id,
        objective=key.objective,
        grid_n=setting.grid_n,
        edge_samples=setting.edge_samples,
        timed_ticks=setting.timed_ticks,
    )
