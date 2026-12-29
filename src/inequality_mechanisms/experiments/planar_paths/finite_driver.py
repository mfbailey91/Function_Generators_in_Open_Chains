"""One local start per study with read-only observation."""

from __future__ import annotations

import json
import math
import os
import resource
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from inequality_mechanisms.audits.finite_admission import (
    FINITE_PARENT,
    HOST,
    INPUTS,
    MIB,
    PHASES,
    RUNS,
    WRITERS,
    Data,
    digest,
    file_for,
    git,
    limits,
    preflight,
    read,
    require,
    scope,
    sha,
)

from .finite_evidence import (
    check_seal,
    encode,
    inventory,
    offline,
    save,
    sign,
    signed,
    verify_public,
    write_phase,
)
from .finite_roster import batch_plan
from .p05a_sampling import (
    CUMULATIVE,
    HARD,
    POLL,
    Reporter,
    cadence,
    record_interval,
    valid_cadence,
)
from .p05a_tree import tree_sample

ROLES = (*PHASES, "offline")
BOOTSTRAP = (
    "import sys;sys.path[:0]=['src','scripts'];"
    "from inequality_mechanisms.experiments.planar_paths.finite_driver "
    "import worker;worker()"
)


def now() -> str:
    return datetime.now(UTC).isoformat()


def cpu() -> float:
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time() + children.ru_utime + children.ru_stime


def clocks() -> tuple[float, float]:
    return time.monotonic(), time.time()


def age(start: tuple[float, float]) -> float:
    return max(time.monotonic() - start[0], time.time() - start[1])


def private(path: Path) -> None:
    require(
        path.absolute() == path.resolve(strict=True)
        and path.is_dir()
        and path.stat().st_uid == os.getuid()
        and not path.stat().st_mode & 0o077,
        "Private study folder required",
    )


def announce(folder: Path, data: Data) -> None:
    temp = folder / "status.partial"
    save(temp, encode(data))
    os.replace(temp, folder / "status.json")


def status(study: str) -> Data:
    folder = HOST / RUNS[study]
    if not os.path.lexists(folder):
        return dict(study=study, state="not_started", verified_rows=0)
    private(folder)
    if (folder / "terminal.json").exists():
        return signed(folder / "terminal.json", (folder / "key").read_bytes())
    if not (folder / "status.json").exists():
        return dict(study=study, state="claimed", verified_rows=0, starts=1)
    row = read(folder / "status.json")
    require(row["study"] == study, "Wrong claimed study")
    row["age_seconds"] = max(0, time.time() - (folder / "status.json").stat().st_mtime)
    return row


def _check_worker(repo: Path, root: Path, folder: Path, cfg: Data, role: str) -> None:
    private(folder)
    require(
        role in ROLES and root.absolute() == root.resolve(strict=True),
        "Bad phase or root",
    )
    if cfg["fixture"] is True:
        require(
            root == folder / "archive"
            and folder.name.startswith("finite-software-")
            and folder.parent == Path(tempfile.gettempdir()).resolve()
            and str(cfg["run_id"]).startswith("fixture_"),
            "Fixture outside isolated storage",
        )
        return
    study = cfg["study"]
    require(
        cfg["fixture"] is False
        and repo == HOST / study
        and folder == HOST / RUNS[study]
        and root == repo / FINITE_PARENT / RUNS[study],
        "Foreign worker location",
    )
    doc = read(repo / file_for(study))
    require(
        git(repo, "rev-parse", "HEAD") == cfg["admission"]
        and cfg == live_config(doc, cfg["admission"]),
        "Admission changed",
    )
    require(
        not git(
            repo,
            "status",
            "--porcelain",
            "--untracked-files=all",
            "--",
            ".",
            f":(exclude){root.relative_to(repo)}",
        ),
        "Execution checkout changed",
    )


def live_config(document: Data, admission: str) -> Data:
    return dict(
        **document,
        fixture=False,
        admission=admission,
        reference_graph="30ff646d0c932f4652d18704bcc7a1e9b3f5b473ccc46de60096c7ca724f7d4c",
    )


def worker() -> None:
    """Invoked with a single signed, parent-bound grant on a private pipe."""
    os.umask(0o077)
    request = json.load(sys.stdin)
    folder = Path(request["folder"])
    key = (folder / "key").read_bytes()
    role = request["role"]
    require(role in ROLES, "Invalid phase")
    claim = signed(folder / (role + ".grant"), key)
    require(
        request == claim and claim["parent"] == os.getppid(), "Worker grant mismatch"
    )
    cfg = read(folder / "config.json")
    require(digest(cfg) == request["config"], "Worker config changed")
    repo = Path.cwd()
    root = Path(claim["root"])
    import threading

    def guard_parent() -> None:
        # Observer and solver have distinct sessions. A lost observer
        # spends this claim, even between two ordinary samples.
        while True:
            time.sleep(0.25)
            if os.getppid() != claim["parent"]:
                os._exit(75)

    threading.Thread(target=guard_parent, daemon=True).start()
    _check_worker(repo, root, folder, cfg, role)
    save(folder / (role + ".spent"), encode(dict(pid=os.getpid(), start=now())))
    cap = cfg["limits"]
    resource.setrlimit(
        resource.RLIMIT_FSIZE, (cap["temporary_bytes"], cap["temporary_bytes"])
    )
    hard = math.ceil(request["max_cpu"])
    resource.setrlimit(resource.RLIMIT_CPU, (hard - 1, hard))
    if role in ("verify", "offline"):
        check_seal(root, cfg)
    if role in PHASES:
        write_phase(repo, root, cfg, role)
    else:
        result = offline(repo, root, cfg, publish=True)
        if not cfg["fixture"]:
            cmd = [
                sys.executable,
                "-IB",
                str(repo / INPUTS / "check_scope.py"),
                "--repo",
                str(repo),
                "--stage",
                cfg["study"],
                "--fresh",
                str(root / "report/fresh.csv"),
            ]
            if cfg["study"] == "R":
                cmd += ["--controls", str(root / "report/controls.csv")]
            result["roster_check"] = subprocess.check_output(cmd, text=True)
        save(root / "offline.json", encode(result))


def _size(root: Path, cap: Data) -> int:
    sizes = []
    for path in root.rglob("*"):
        require(not path.is_symlink(), "Aliased archive")
        if path.is_file():
            size = path.stat().st_size
            require(size <= cap["temporary_bytes"], "Temporary file cap")
            sizes.append(size)
    total = sum(sizes)
    require(total <= cap["retained_bytes"], "Archive cap")
    return total


def monitor(
    repo: Path,
    root: Path,
    folder: Path,
    cfg: Data,
    role: str,
    allowed: tuple[float, float],
) -> Data:
    start = clocks()
    started_cpu = cpu()
    cap = cfg["limits"]
    cpu_cap, wall_cap = allowed
    reserve = cap["shutdown_seconds"]
    require(cpu_cap > reserve + 3 and wall_cap > reserve + 3, "No shutdown reserve")
    req = dict(
        folder=str(folder),
        root=str(root),
        role=role,
        parent=os.getpid(),
        config=digest(cfg),
        nonce=secrets.token_hex(24),
        max_cpu=cpu_cap - reserve,
    )
    sign(folder / (role + ".grant"), req, (folder / "key").read_bytes())
    row = dict(
        cadence(),
        phase=role,
        started=now(),
        max_gap_seconds=0.0,
        peak_bytes=0,
        peak_archive_bytes=0,
    )

    def publish(snapshot: Data) -> None:
        announce(
            folder,
            dict(
                state="running",
                study=cfg["study"],
                run_id=cfg["run_id"],
                starts=1,
                verified_rows=0,
                pid=os.getpid(),
                **snapshot,
            ),
        )

    reporter = Reporter(publish)
    previous = start
    proc: subprocess.Popen[bytes] | None = None
    error = None
    usage_before = resource.getrusage(resource.RUSAGE_CHILDREN)
    stop_bytes = cap["sampled_tree_early_stop_MiB"] * MIB

    def sample() -> None:
        nonlocal previous
        stamp = clocks()
        snap = tree_sample()
        mem = sum(v[0] for v in snap.values())
        live = sum(v[1] for v in snap.values()) - started_cpu
        row["peak_bytes"] = max(row["peak_bytes"], mem)
        if not row["sequence"] or row["sequence"] % 5 == 0:
            row["peak_archive_bytes"] = max(row["peak_archive_bytes"], _size(root, cap))
        gap = stamp[0] - previous[0]
        record_interval(
            row,
            gap,
            stamp[1] - previous[1],
            time.monotonic() - stamp[0],
            max(gap - POLL, 0),
        )
        previous = stamp
        row.update(
            samples=row["sequence"], live_cpu_seconds=live, elapsed_seconds=age(start)
        )
        reporter.require_healthy()
        require(mem < stop_bytes, "Sampled memory stop")
        require(
            row["max_gap_seconds"] <= HARD and row["flagged_seconds"] <= CUMULATIVE,
            "Monitor gap stop",
        )
        require(
            live < cpu_cap - reserve and age(start) < wall_cap - reserve,
            "Phase budget stop",
        )

    try:
        with (folder / (role + ".log")).open("xb") as log:
            proc = subprocess.Popen(
                [sys.executable, "-IB", "-c", BOOTSTRAP],
                cwd=repo,
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
            row["worker_pid"] = proc.pid
            if proc.stdin is None:
                raise RuntimeError("No phase pipe")
            proc.stdin.write(encode(req))
            proc.stdin.close()
            while proc.poll() is None:
                sample()
                if row["sequence"] == 1 or row["sequence"] % 10 == 0:
                    reporter.submit(row)
                time.sleep(max(0, previous[0] + POLL - time.monotonic()))
            sample()
            reporter.submit(row)
            require(set(tree_sample()) == {os.getpid()}, "Unreaped descendants")
            require(proc.returncode == 0, f"{role} exited {proc.returncode}")
    except BaseException as exc:
        error = f"{type(exc).__name__}: {exc}"[:450]
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except PermissionError:
                if proc.poll() is None:
                    proc.kill()
            proc.wait(timeout=5)
    finally:
        try:
            reporter.close(row)
        except BaseException as exc:
            error = error or str(exc)
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    worker_cpu = (
        usage.ru_utime + usage.ru_stime - usage_before.ru_utime - usage_before.ru_stime
    )
    row.update(
        worker_seconds=worker_cpu,
        cpu_seconds=cpu() - started_cpu,
        elapsed_seconds=age(start),
        ended=now(),
        returncode=proc.returncode if proc else None,
        error=error,
    )
    row["supervisor_seconds"] = row["cpu_seconds"] - worker_cpu
    sign(folder / (role + ".settlement"), row, (folder / "key").read_bytes())
    require(
        error is None and row["returncode"] == 0 and valid_cadence(row),
        error or "Invalid sampling receipt",
    )
    require(
        0 < worker_cpu <= row["cpu_seconds"] <= cpu_cap
        and row["elapsed_seconds"] <= wall_cap,
        "Bad phase charge",
    )
    return row


def _allowance(
    cap: Data,
    phase: str,
    start: tuple[float, float],
    cpu_base: float,
    phases: list[Data],
) -> tuple[float, float]:
    other_cpu = cpu() - cpu_base - sum(row["cpu_seconds"] for row in phases)
    other_wall = age(start) - sum(row["elapsed_seconds"] for row in phases)
    remain = (
        cap["other_cpu_h"] * 3600 - other_cpu,
        cap["other_wall_h"] * 3600 - other_wall,
    )
    require(min(remain) > 30, "Handoff reserve exhausted")
    if phase == "offline":
        return (remain[0] - 15, remain[1] - 15)
    return cap["each_of_three_phases_cpu_h"] * 3600, cap[
        "each_of_three_phases_wall_h"
    ] * 3600


def execute(
    repo: Path,
    cfg: Data,
    folder: Path,
    start: tuple[float, float],
    cpu_base: float,
    *,
    break_at: str | None = None,
) -> Data:
    """Claim an empty durable identity once. Even a failed launch consumes it."""
    if cfg["fixture"]:
        private(folder)
        require(
            folder.name.startswith("finite-software-")
            and folder.parent == Path(tempfile.gettempdir()).resolve(),
            "Wrong disposable registry",
        )
        root = folder / "archive"
    else:
        require(
            break_at is None
            and repo == HOST / cfg["study"]
            and folder == HOST / RUNS[cfg["study"]],
            "Wrong custody",
        )
        root = repo / FINITE_PARENT / cfg["run_id"]
        require(
            cfg
            == live_config(
                read(repo / file_for(cfg["study"])), git(repo, "rev-parse", "HEAD")
            ),
            "Wrong execution identity",
        )
        require(preflight(repo, cfg["study"])["status"] == "ready", "Not admitted")
        folder.mkdir(mode=0o700)
    private(folder)
    key = secrets.token_bytes(32)
    save(folder / "key", key)
    save(folder / "config.json", encode(cfg))
    sign(
        folder / "start.json",
        dict(config=digest(cfg), start=start, parent=os.getpid(), utc=now()),
        key,
    )
    phases: list[Data] = []
    state: Data = dict(
        study=cfg["study"],
        run_id=cfg["run_id"],
        pid=os.getpid(),
        starts=1,
        fixture=cfg["fixture"],
        verified_rows=0,
        config=digest(cfg),
        phases=phases,
    )
    current = "preparation"
    try:
        root.mkdir(mode=0o700, parents=True)
        announce(folder, dict(**state, state="claimed"))
        for current in ROLES:
            if current == "verify":
                writers = {role: inventory(root / role) for role in WRITERS}
                for role in WRITERS:
                    for item in (root / role).iterdir():
                        item.chmod(0o400)
                    (root / role).chmod(0o500)
                save(
                    root / "seal.json",
                    encode(dict(config=digest(cfg), writers=writers)),
                )
                (root / "seal.json").chmod(0o400)
            if current == "offline":
                check_seal(root, cfg)
            if current == break_at:
                save(folder / (current + ".spent"), b"deliberate disposable failure")
            row = monitor(
                repo,
                root,
                folder,
                cfg,
                current,
                _allowance(cfg["limits"], current, start, cpu_base, phases),
            )
            phases.append(row)
            outputs = inventory(root / ("report" if current == "offline" else current))
            if current in PHASES:
                result = read(root / current / "phase.json")
                require(result["config"] == digest(cfg), "Wrong phase config")
                if current != "generation":
                    require(
                        result["hashes"]
                        == read(root / "generation/phase.json")["hashes"],
                        "Scientific disagreement",
                    )
            sign(
                folder / (current + ".checkpoint"),
                dict(config=digest(cfg), phase=row, outputs=outputs),
                key,
            )
        check_seal(root, cfg)
        for role in ROLES:
            source = root / ("report" if role == "offline" else role)
            require(
                signed(folder / (role + ".checkpoint"), key)["outputs"]
                == inventory(source),
                "Phase changed after settlement",
            )
        current = "settlement"
        readback = read(root / "offline.json")
        members = inventory(root)
        cap = cfg["limits"]
        require(_size(root, cap) < cap["retained_bytes"] - MIB, "No receipt reserve")
        total = dict(elapsed_seconds=age(start), cpu_seconds=cpu() - cpu_base)
        for kind, metric in (("cpu", "cpu_seconds"), ("wall", "elapsed_seconds")):
            require(
                total[metric] < cap["total_" + kind + "_h"] * 3600 - 5
                and total[metric] - sum(p[metric] for p in phases[:3])
                < cap["other_" + kind + "_h"] * 3600 - 5,
                "Unsettled total",
            )
        manifest = dict(
            config=cfg,
            phases=phases,
            state="verified",
            numerical_retries=0,
            readback=readback,
            members=members,
            settled_utc=now(),
            **total,
        )
        save(root / "manifest.json", encode(manifest))
        verify_public(root, cfg)
        state.update(
            state="verified",
            verified_rows=0 if cfg["fixture"] else readback["rows"],
            readback=readback,
            manifest_sha256=sha(root / "manifest.json"),
        )
    except BaseException as exc:
        state.update(
            state="failed", phase=current, reason=f"{type(exc).__name__}: {exc}"[:600]
        )
        if (folder / (current + ".settlement")).exists():
            state["stop_receipt"] = signed(folder / (current + ".settlement"), key)
        state["retained"] = (
            inventory(root) if root.is_dir() and not root.is_symlink() else {}
        )
    state.update(cpu_seconds=cpu() - cpu_base, elapsed_seconds=age(start), ended=now())
    sign(folder / "terminal.json", state, key)
    announce(folder, state)
    return state


def rehearse(repo: Path, study: str, *, break_at: str | None = None) -> Data:
    """Reduced real kernels in unique temporary custody, never registered output."""
    start = clocks()
    base = cpu()
    cfg = dict(
        study=study,
        fixture=True,
        run_id="fixture_" + study.lower() + "_01",
        batches=batch_plan(study, fixture=True),
        limits=limits(scope(repo, study), study),
    )
    with tempfile.TemporaryDirectory(prefix="finite-software-") as name:
        folder = Path(name).resolve()
        try:
            result = execute(repo, cfg, folder, start, base, break_at=break_at)
            require(
                signed(folder / "terminal.json", (folder / "key").read_bytes())
                == result,
                "Bad fixture custody",
            )
            if result["state"] == "verified":
                check = offline(repo, folder / "archive", cfg, publish=False)
                require(
                    check["scientific_sha256"]
                    == result["readback"]["scientific_sha256"],
                    "Fixture readback drift",
                )
            else:
                log = folder / (result["phase"] + ".log")
                result["log_tail"] = log.read_text()[-1800:] if log.exists() else ""
            return result
        finally:
            for name in WRITERS:
                writer = folder / "archive" / name
                if writer.is_dir():
                    writer.chmod(0o700)


def launch(repo: Path, study: str) -> Data:
    """Run in a separate session on the bound host, with exclusive host custody."""
    import fcntl

    start = clocks()
    private(HOST)
    require(repo == HOST / study, "Use the admitted checkout")
    power = subprocess.check_output(["pmset", "-g", "batt"], text=True)
    require("AC Power" in power and "discharging" not in power, "AC power required")
    with (HOST / "serial.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if study == "R":
            prev = status("B")
            require(
                prev["state"] in {"verified", "failed", "not_started"}, "B not settled"
            )
            if prev["state"] == "verified":
                require(
                    (repo / FINITE_PARENT / RUNS["B"] / "manifest.json").is_file()
                    and sha(repo / FINITE_PARENT / RUNS["B"] / "manifest.json")
                    == prev["manifest_sha256"],
                    "Publish the settled B archive before R",
                )
            if prev["state"] == "failed":
                require(
                    read(repo / file_for("R").parent.parent / "B-stop.json")[
                        "independent_R_inputs_intact"
                    ]
                    is True,
                    "Review shared dependencies",
                )
        cfg = live_config(read(repo / file_for(study)), git(repo, "rev-parse", "HEAD"))
        return execute(repo, cfg, HOST / RUNS[study], start, 0.0)


def verify_archive(repo: Path, study: str, *, host: bool = False) -> Data:
    """Recompute portable reports and optionally check custody."""
    from inequality_mechanisms.audits.finite_admission import PLAN

    doc = read(repo / file_for(study))
    root = repo / FINITE_PARENT / RUNS[study]
    receipt = read(root / "manifest.json")
    admission = receipt["config"]["admission"]
    require(
        isinstance(admission, str)
        and len(admission) == 40
        and all(c in "0123456789abcdef" for c in admission),
        "Bad revision",
    )
    require(
        git(repo, "rev-parse", admission + "^") == doc["source_revision"]
        and git(repo, "diff", "--name-only", admission + "^", admission)
        == str(file_for(study))
        and git(repo, "rev-parse", admission + ":" + str(file_for(study)))
        == git(repo, "hash-object", str(file_for(study))),
        "Not the admitted source",
    )
    git(repo, "merge-base", "--is-ancestor", admission, "HEAD")
    require(
        doc["design_sha256"] == digest(scope(repo, study))
        and doc["approval_sha256"] == digest(read(repo / PLAN / "owner.json")),
        "Reproduction identity drift",
    )
    cfg = live_config(doc, admission)
    manifest = verify_public(root, cfg)
    if host:
        terminal = status(study)
        require(
            terminal["state"] == "verified"
            and terminal["manifest_sha256"] == sha(root / "manifest.json")
            and terminal["phases"] == manifest["phases"],
            "No matching authenticated terminal receipt",
        )
    result = offline(repo, root, cfg, publish=False)
    require(
        all(manifest["readback"][k] == v for k, v in result.items()),
        "Readback disagreement",
    )
    return dict(
        state="verified",
        **result,
        manifest_sha256=sha(root / "manifest.json"),
        host_authenticated=host,
    )
