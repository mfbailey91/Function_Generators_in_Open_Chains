"""Live deployment checks for the monitored P05A diagnostics.

This record describes a sampled stop policy. No sampled peak, available
headroom or component estimate is a proof of whole-process containment.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import platform
import sys
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_memory import (
    PROCESS_TREE_CEILING,
    WATCHDOG_RESERVE,
    verified_historical_dimensions,
)
from inequality_mechanisms.audits.p05a_monitored_admission import (
    MONITORED_IDS,
    SPATIAL_ID,
    TIMING_ID,
    V5_ID,
    V6_ID,
    mode_for,
    v5_admission,
)
from inequality_mechanisms.audits.p05a_qualification import (
    DiagnosticDesign,
    component_reservations,
    digest,
)
from inequality_mechanisms.audits.planar_paths import RunInput, _verified_input_file
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_RESULT_PARENT,
    _duplicate_safe_json,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_CEILING_BYTES,
    SPATIAL_STOP_BYTES,
    v6_sampling_policy,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    P05A_PROTOCOL_SHA256,
    P05A_STUDY_ID,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import _rss_monitor

MONITORED_MEMORY_SCHEMA = "planar.paths.p05a.monitored_memory.v1"
_STOP = PROCESS_TREE_CEILING - WATCHDOG_RESERVE


def _darwin_capacity() -> dict[str, Any]:
    """Read the same five sysctls by name without the CLI's format query."""
    if sys.platform != "darwin":
        raise ValueError("P05A monitored deployment requires Darwin capacity probes")
    query = ctypes.CDLL(None, use_errno=True).sysctlbyname
    query.argtypes = [
        ctypes.c_char_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.c_void_p,
        ctypes.c_size_t,
    ]
    query.restype = ctypes.c_int

    def read(key: bytes, size: int) -> bytes:
        data = ctypes.create_string_buffer(size)
        count = ctypes.c_size_t(size)
        if query(key, data, ctypes.byref(count), None, 0) != 0:
            number = ctypes.get_errno()
            raise OSError(number, os.strerror(number), key)
        if not 0 < count.value <= size:
            raise ValueError("P05A invalid sysctl response length")
        return data.raw[: count.value]

    def number(key: bytes, size: int = 4) -> int:
        data = read(key, size)
        value = int.from_bytes(data, sys.byteorder, signed=True)
        if len(data) != size or value <= 0:
            raise ValueError("P05A invalid processor count or physical capacity")
        return value

    brand = read(b"machdep.cpu.brand_string", 256)
    if not brand.endswith(b"\0") or b"\0" in brand[:-1]:
        raise ValueError("P05A processor model is incomplete")
    logical = number(b"hw.logicalcpu")
    active = number(b"hw.activecpu")
    cores = number(b"hw.physicalcpu")
    if active > logical or cores > logical:
        raise ValueError("P05A conflicting processor capacities")
    return {
        "architecture": platform.machine(),
        "model": brand[:-1].decode("utf-8").strip(),
        "active_logical_cpus": active,
        "installed_logical_cpus": logical,
        "physical_cores": cores,
        "physical_memory_bytes": number(b"hw.memsize", 8),
        "capacity_source": "darwin_sysctl",
    }


def capture_monitored_environment(
    repo: Path, run_id: str = TIMING_ID
) -> dict[str, Any]:
    """Sample host, volume, numerical dispatch and a functioning live RSS gauge."""
    if not (sys.flags.isolated and sys.flags.dont_write_bytecode):
        raise ValueError("P05A monitored timing requires isolated Python -I -B")
    if run_id not in MONITORED_IDS:
        raise ValueError("P05A monitored environment requires an exact timing ID")
    root = repo.resolve(strict=True) / P05A_RESULT_PARENT / run_id
    try:
        cpu = _darwin_capacity()
        env = capture_population_environment(archive_root=root)
        if any(cpu.get(k) != v for k, v in env["processor"].items()):
            raise ValueError("P05A inconsistent Darwin processor observations")
        env["processor"] = cpu
        with Path(sys.executable).open("rb") as stream:
            env["python_executable_sha256"] = hashlib.file_digest(
                stream, "sha256"
            ).hexdigest()
        if _rss_monitor()(os.getpid()) <= 0:
            raise ValueError("P05A live RSS monitor returned no resident memory")
    except (AttributeError, OSError) as exc:
        raise ValueError(f"P05A deployment probe unavailable: {exc}") from exc
    return env


def _deployment(design: DiagnosticDesign, repo: Path) -> dict[str, Any]:
    """Recheck the execution pin and retain only anonymous storage fingerprints."""
    env = capture_monitored_environment(repo, design.run_id)
    identity = resource_execution_identity(
        env,
        source_revision=design.source_revision,
        design_digest=design.workload_sha256,
        workers=1,
        cache_regime="p05a_phase_local_solver_and_verifier",
    )
    issues = execution_identity_issues(identity, workers=1, require_storage=True)
    if issues:
        raise ValueError(f"P05A unverified monitored deployment: {issues}")
    if any(pool["num_threads"] != 1 for pool in env["numerical_runtime"]["pools"]):
        raise ValueError("P05A monitored runtime requires single-threaded pools")
    if digest(identity) != design.execution_sha256:
        raise ValueError("P05A monitored deployment differs from the timing work")
    observed = {
        "processor": env["processor"],
        "archive_storage_sha256": digest(env["storage"]),
        "python_executable_sha256": env["python_executable_sha256"],
        "numerical_runtime_sha256": digest(env["numerical_runtime"]),
        "packages": env["packages"],
        "rss_probe": "darwin_proc_pidinfo",
    }
    if design.run_id == SPATIAL_ID:
        # Preserve the measured deployment and independently check the proposed
        # interpreter and introspection tool versions. No live timing authority.
        from importlib.metadata import version

        lock = RunInput(
            "docs/software/planning/codex/PLANAR_P05A/admissions/p05a_probe_timing_v6_memory.json",
            "cd583f376d7b02e45890630642e3d5369a4fcb454a949ddacf8a12803efcfdc9",
        )
        reference = _duplicate_safe_json(_verified_input_file(repo, lock))
        if (
            digest(observed) != digest(reference["deployment"])
            or platform.python_version() != "3.11.15"
            or version("threadpoolctl") != "3.6.0"
        ):
            raise ValueError("P05A spatial requires the approved M4 Max deployment")
    if design.run_id == V6_ID:
        # Admission must reproduce the original host and qualified runtime,
        # including the interpreter, storage and single-threaded BLAS/LAPACK.
        previous = v5_admission(repo)["monitored_admissions"][V5_ID]
        lock = RunInput(**previous["memory_preflight"])
        prior = _duplicate_safe_json(_verified_input_file(repo, lock))
        if digest(observed) != digest(prior["deployment"]):
            raise ValueError("P05A v6 requires the original v5 deployment")
    return observed


def derive_monitored_record(
    design: DiagnosticDesign, config: Mapping[str, Any], repo: Path
) -> dict[str, Any]:
    """Bind the adopted workload to the deployment without supplying v3 bounds."""
    layout = (1024, 16 << 20, 2048, 4 << 20)
    spatial = design.run_id == SPATIAL_ID
    ceiling = SPATIAL_CEILING_BYTES if spatial else PROCESS_TREE_CEILING
    stop = SPATIAL_STOP_BYTES if spatial else _STOP
    if (
        config.get("resource_mode") != mode_for(design.run_id)
        or config.get("run_id") != design.run_id
        or design.run_id not in MONITORED_IDS
        or design.settings != ((129, 32, 256) if spatial else (65, 32, 512))
        or digest(config.get("settings")) != digest(design.settings)
        or design.graph != verified_historical_dimensions(repo, design.run_id)
        or (
            design.edge_block_size,
            design.cost_cache_bytes,
            design.proof_block_cells,
            design.proof_cache_bytes,
        )
        != layout
        or design.replay_blocks != layout
    ):
        raise ValueError("P05A monitored record requires the exact timing design")
    lifecycle = config["lifecycle"]
    required = {
        "memory_assurance": "observed_only",
        "observed_early_stop_bytes": stop,
        "observed_ceiling_bytes": ceiling,
        "reserve_bytes": ceiling - stop,
        **(
            v6_sampling_policy()
            if design.run_id == V6_ID or spatial
            else {
                "independent_monitor_poll_target_ms": 200,
                "independent_monitor_max_gap_ms": 2000,
            }
        ),
        "numerical_retries": 0,
    }
    if (
        not isinstance(lifecycle, Mapping)
        or digest({key: lifecycle.get(key) for key in required}) != digest(required)
        or digest(config["recovery_limits"]["rss_bytes"]) != digest(stop)
        or digest(config["limits"]["peak_rss_bytes"]) != digest(ceiling)
    ):
        raise ValueError("P05A monitored stop policy differs from the adopted limits")
    # The two layouts are identical. No retry is permitted in this admission.
    components = component_reservations(design)
    del components["retry"]
    known = {stage: sum(values.values()) for stage, values in components.items()}
    if max(known.values()) > stop:
        raise ValueError("P05A known components alone exceed the monitored stop")
    return {
        "schema_version": MONITORED_MEMORY_SCHEMA,
        "resource_mode": mode_for(design.run_id),
        "static_v3_qualified": False,
        "run_id": design.run_id,
        "study_id": P05A_STUDY_ID,
        "protocol_sha256": P05A_PROTOCOL_SHA256,
        "design": asdict(design),
        "deployment": _deployment(design, repo),
        "known_component_bytes_by_stage": known,
        "monitor": required,
        "limitations": (
            "Short-lived descendants and allocations between polls can escape "
            "observation. Growth through detection and teardown is unbounded."
        ),
    }


def verify_monitored_record(
    design: DiagnosticDesign,
    config: Mapping[str, Any],
    repo: Path,
    record: Mapping[str, Any],
) -> None:
    expected = derive_monitored_record(design, config, repo)
    if digest(record) != digest(expected):
        raise ValueError("P05A monitored record differs from live deployment or policy")
