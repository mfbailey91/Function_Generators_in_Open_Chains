"""Immutable batches, independent numerical readback and offline checks."""

from __future__ import annotations

import gc
import gzip
import hashlib
import hmac
import json
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.finite_admission import (
    PHASES,
    WRITERS,
    Data,
    digest,
    read,
    require,
    sha,
)

from .finite_roster import ARMS, DOMAINS, batch_plan
from .p05a_sampling import valid_cadence


def encode(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def save(path: Path, payload: bytes) -> None:
    require(path.absolute() == path.resolve(), "Aliased output")
    with path.open("xb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def sign(path: Path, item: Data, key: bytes) -> None:
    require(len(key) == 32, "Missing authority key")
    save(
        path,
        encode(dict(payload=item, mac=hmac.digest(key, encode(item), "sha256").hex())),
    )


def signed(path: Path, key: bytes) -> Data:
    obj = read(path)
    require(
        len(key) == 32
        and set(obj) == {"mac", "payload"}
        and hmac.compare_digest(
            obj["mac"], hmac.digest(key, encode(obj["payload"]), "sha256").hex()
        ),
        "Unauthenticated receipt",
    )
    return dict(obj["payload"])


def inventory(root: Path) -> Data:
    require(
        root.absolute() == root.resolve(strict=True) and root.is_dir(),
        "Wrong package root",
    )
    result = {}
    for p in sorted(root.rglob("*")):
        require(
            not p.is_symlink() and (p.is_file() or p.is_dir()), "Invalid package member"
        )
        if p.is_file():
            require(p.stat().st_nlink == 1, "Aliased package member")
            result[p.relative_to(root).as_posix()] = dict(
                bytes=p.stat().st_size, sha256=sha(p)
            )
    return result


def load_batch(path: Path, limits: Data) -> Data:
    require(
        path.stat().st_size <= limits["compressed_batch_bytes"]
        and path.resolve() == path.absolute(),
        "Batch storage or path",
    )
    with gzip.open(path, "rb") as stream:
        raw = stream.read(limits["expanded_batch_bytes"] + 1)
    require(len(raw) <= limits["expanded_batch_bytes"], "Oversize decoded batch")
    batch = json.loads(raw)
    require(
        type(batch) is dict and raw == encode(batch), "Noncanonical scientific batch"
    )
    return dict(batch)


def batch_count(data: Data, cfg: Data, index: int) -> int:
    study = cfg["study"]
    grid, edge, ticks, case = cfg["batches"][index]
    require(
        (
            data["study"],
            data["grid_n"],
            data["edge_samples"],
            data["timed_ticks"],
            data["case_id"],
        )
        == (study, grid, edge, ticks, case),
        "Batch scope differs",
    )
    obs = data["observations"]
    expected = 1 if study == "B" or cfg["fixture"] else 8
    require(
        len(obs) == expected
        and len({(o["bank_id"], o["task_id"]) for o in obs}) == expected,
        "Missing or duplicate tasks",
    )
    for o in obs:
        require(o["case_id"] == case, "Changed case")
        require(
            len(o["timed_results"]) == (12 if study == "B" else 0)
            and len(o["route_results"]) == (0 if study == "B" else 18),
            "Wrong objective family",
        )
    return expected * (12 if study == "B" else 18)


def proofs(events: list[Data], cfg: Data, phase: str) -> int:
    records = [x for x in events if x.get("event") == "p05a_timing_proof"]
    if cfg["study"] == "R":
        require(
            not records
            and not any(str(x.get("phase", "")).startswith("timing_") for x in events),
            "Unexpected R timing",
        )
        return 0
    roles = WRITERS if phase == "verify" else (phase,)
    expected = {
        (role, k, arm, domain, obj)
        for role in roles
        for _, _, k, _ in cfg["batches"]
        for arm in ARMS
        for domain in DOMAINS
        for obj in ("timed_loss", "timed_loss_no_wait")
    }
    seen = set()
    for e in records:
        key = e["key"]
        role = e["diagnostic_phase"]
        shape = role, e["horizon"], key["arm_id"], key["domain_id"], key["objective"]
        require(
            shape in expected
            and shape not in seen
            and e["passes_completed"] == e["passes_started"] == 2
            and e["denied_cells"] == e["denied_blocks"] == e["denied_relaxations"] == 0
            and e["complete"] is True
            and e["reused"] is False
            and e["sealed_readback"] is (phase == "verify"),
            "Incomplete or substituted proof",
        )
        require(
            e["timed_ticks"] == e["horizon"]
            and e["study"] == "B"
            and (key["case_id"], key["bank_id"], key["task_id"])
            == ("span_j1_175_j2_175", "application", "application_000"),
            "Wrong proof task or clock",
        )
        if not cfg["fixture"]:
            require(
                e["graph_sha256"] == cfg["reference_graph"]
                and e["contract_sha256"] == digest(cfg["work"][role][str(e["horizon"])])
                and e["grid_n"] == 65
                and e["edge_samples"] == 32,
                "Wrong proof graph",
            )
        seen.add(shape)
    require(seen == expected, "Missing proof keys")
    return len(seen)


def batches(root: Path, cfg: Data, role: str) -> Iterator[Data]:
    for i in range(len(cfg["batches"])):
        yield load_batch(root / role / f"{i:02}.json.gz", cfg["limits"])


def write_phase(repo: Path, root: Path, cfg: Data, phase: str) -> None:
    from .finite_solver import iter_batches, verify_batch

    folder = root / phase
    folder.mkdir()
    journal = folder / "events.jsonl"
    events = []
    budget = cfg["limits"]
    args: Data = (
        {"fixture": True}
        if cfg["fixture"]
        else dict(
            source_revision=cfg["source_revision"],
            execution_sha256=cfg["execution_sha256"],
        )
    )
    require(
        phase in PHASES
        and digest(cfg["batches"])
        == digest(batch_plan(cfg["study"], fixture=cfg["fixture"])),
        "Wrong batch plan",
    )
    counts = []
    hashes = []
    with journal.open("xb") as stream:

        def emit(item: Data) -> None:
            raw = encode(item) + b"\n"
            require(stream.tell() + len(raw) < 8 * 1024**2, "Oversized event journal")
            stream.write(raw)
            stream.flush()
            if item.get("event") == "p05a_timing_proof" or str(
                item.get("phase", "")
            ).startswith("timing_"):
                events.append(item)

        if phase in WRITERS:
            # Neither writer opens the other writer's batches.
            for index, batch in enumerate(
                iter_batches(repo, cfg["study"], phase, emit, **args)
            ):
                counts.append(batch_count(batch, cfg, index))
                raw = encode(batch)
                require(
                    len(raw) <= budget["expanded_batch_bytes"], "Expanded storage limit"
                )
                packed = gzip.compress(raw, compresslevel=2, mtime=0)
                require(
                    len(packed) <= budget["compressed_batch_bytes"], "Batch file limit"
                )
                save(folder / f"{index:02}.json.gz", packed)
                hashes.append(hashlib.sha256(raw).hexdigest())
                del batch, raw, packed
                gc.collect()
        else:
            for role in WRITERS:
                checked = []
                for index, batch in enumerate(batches(root, cfg, role)):
                    count = batch_count(batch, cfg, index)
                    require(
                        verify_batch(repo, cfg["study"], role, batch, emit, **args)
                        == count,
                        "Sealed row count differs",
                    )
                    checked.append(digest(batch))
                    if role == WRITERS[0]:
                        counts.append(count)
                    del batch
                    gc.collect()
                if not hashes:
                    hashes = checked
                require(hashes == checked, "Writer disagreement")
    require(len(hashes) == len(cfg["batches"]), "Incomplete phase")
    record = dict(
        role=phase,
        config=digest(cfg),
        counts=counts,
        hashes=hashes,
        events_sha256=sha(journal),
        proof_count=proofs(events, cfg, phase),
    )
    save(folder / "phase.json", encode(record))


def inspect_phase(root: Path, cfg: Data, phase: str) -> Data:
    folder = root / phase
    expected = {"phase.json", "events.jsonl"}
    if phase in WRITERS:
        expected.update(f"{i:02}.json.gz" for i in range(len(cfg["batches"])))
    require(set(inventory(folder)) == expected, "Unexpected or missing phase files")
    info = read(folder / "phase.json")
    journal = folder / "events.jsonl"
    require(
        info["role"] == phase
        and info["config"] == digest(cfg)
        and info["events_sha256"] == sha(journal)
        and journal.stat().st_size < 8 * 1024**2,
        "Wrong phase identity",
    )
    require(
        info["proof_count"]
        == proofs(
            [json.loads(line) for line in journal.read_bytes().splitlines()], cfg, phase
        ),
        "Proof journal differs",
    )
    if phase in WRITERS:
        checks = []
        for i, batch in enumerate(batches(root, cfg, phase)):
            checks.append((batch_count(batch, cfg, i), digest(batch)))
            del batch
        require(
            checks == list(zip(info["counts"], info["hashes"], strict=True)),
            "Batch witness digest differs",
        )
    return info


def check_seal(root: Path, cfg: Data) -> Data:
    seal = read(root / "seal.json")
    require(seal["config"] == digest(cfg), "Mismatched execution binding")
    for role in WRITERS:
        require(
            seal["writers"][role] == inventory(root / role), "Sealed writer changed"
        )
    return seal


def inspect(root: Path, cfg: Data) -> Data:
    check_seal(root, cfg)
    reports = [inspect_phase(root, cfg, p) for p in PHASES]
    first = reports[0]
    require(
        all(
            x["counts"] == first["counts"] and x["hashes"] == first["hashes"]
            for x in reports
        ),
        "Independent or sealed content differs",
    )
    count = sum(first["counts"])
    expected = 24 if cfg["study"] == "B" else 18 if cfg["fixture"] else 1296
    require(count == expected, "Wrong number of unique slots")
    return dict(
        study=cfg["study"],
        rows=count,
        scientific_sha256=digest(first["hashes"]),
        phase_proofs=[x["proof_count"] for x in reports],
        config_sha256=digest(cfg),
    )


def offline(repo: Path, root: Path, cfg: Data, *, publish: bool) -> Data:
    result = inspect(root, cfg)
    folder = root / "report"
    if cfg["fixture"]:
        files = {"fixture.json": encode(result).decode()}
    else:
        from .finite_analysis import report

        files = report(
            repo,
            cfg["study"],
            batches(root, cfg, WRITERS[0]),
            source_revision=cfg["admission"],
        )
        require(
            {"fresh.csv", "comparisons.csv", "groups.json", "decision.json"}
            <= set(files),
            "Missing readback exports",
        )
    require(
        sum(len(data.encode()) for data in files.values())
        <= cfg["limits"]["report_bytes"],
        "Report storage limit",
    )
    if publish:
        folder.mkdir()
    for name, data in files.items():
        require(
            re.fullmatch(r"[a-zA-Z0-9_-]+\.(json|csv)", name), "Bad export filename"
        )
        if publish:
            save(folder / name, data.encode())
        require(
            sha(folder / name) == hashlib.sha256(data.encode()).hexdigest(),
            "Changed readback export",
        )
    require(set(inventory(folder)) == set(files), "Incomplete report")
    return result


def verify_public(root: Path, cfg: Data) -> Data:
    doc = read(root / "manifest.json")
    require(
        digest(doc["config"]) == digest(cfg)
        and doc["state"] == "verified"
        and doc["numerical_retries"] == 0,
        "Unverified receipt",
    )
    require(doc["readback"] == read(root / "offline.json"), "Offline receipt changed")
    members = inventory(root)
    del members["manifest.json"]
    require(doc["members"] == members, "Package inventory differs")
    require(
        [row["phase"] for row in doc["phases"]] == [*PHASES, "offline"], "Phase order"
    )
    cap = cfg["limits"]
    for row in doc["phases"]:
        require(
            valid_cadence(row)
            and row["returncode"] == 0
            and 0 < row["peak_bytes"] < cap["sampled_tree_early_stop_MiB"] * 1024**2,
            "Invalid monitor settlement",
        )
        require(
            row["worker_seconds"] > 0
            and row["cpu_seconds"] >= row["worker_seconds"]
            and row["elapsed_seconds"] > 0,
            "Unsettled CPU",
        )
        if row["phase"] in PHASES:
            for field, metric in [("cpu", "cpu_seconds"), ("wall", "elapsed_seconds")]:
                require(
                    row[metric] <= cap[f"each_of_three_phases_{field}_h"] * 3600,
                    "Phase budget exceeded",
                )
    for field, metric in [("cpu", "cpu_seconds"), ("wall", "elapsed_seconds")]:
        total = doc[metric]
        other = total - sum(x[metric] for x in doc["phases"][:3])
        require(
            doc["phases"][-1][metric] <= other <= cap[f"other_{field}_h"] * 3600
            and total <= cap[f"total_{field}_h"] * 3600,
            "Unsettled total",
        )
    return doc
