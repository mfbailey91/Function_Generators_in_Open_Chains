"""Runtime applicability of machine-specific population resource measurements."""

from __future__ import annotations

import ctypes
import hashlib
import importlib
import importlib.metadata
import os
import platform
import re
import stat
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ENVIRONMENT_SCHEMA = "v4.8.population_environment.v3"
PRODUCTION_ENVIRONMENT_SCHEMA = "v4.8.population_environment.v4"
_ARCHIVED_ENVIRONMENT_SCHEMA = "v4.8.population_environment.v2"
IDENTITY_SCHEMA = "v4.8.population_resource_execution.v1"
_STORAGE_LAYOUT = "campaign_local_archives_and_scratch"
PRODUCTION_CACHE_REGIME = (
    "one_evaluator_per_phase_attempt_or_replay_one_live_pair_level_and_task"
)
# These extensions dispatch matrix products and linear solves in the two packages.
_EXTENSIONS = {
    "numpy_matmul": ("numpy._core._multiarray_umath", "gemm"),
    "numpy_linalg": ("numpy.linalg._umath_linalg", "gesv"),
    "scipy_blas": ("scipy.linalg._fblas", "gemm"),
    "scipy_lapack": ("scipy.linalg._flapack", "gesv"),
}


class _DlInfo(ctypes.Structure):
    _fields_ = [
        ("filename", ctypes.c_char_p),
        ("base", ctypes.c_void_p),
        ("symbol", ctypes.c_char_p),
        ("address", ctypes.c_void_p),
    ]


class _DarwinAttributeList(ctypes.Structure):
    # struct attrlist in sys/attr.h. The bitmaps select one volume attribute.
    _fields_ = [
        ("bitmapcount", ctypes.c_uint16),
        ("reserved", ctypes.c_uint16),
        ("commonattr", ctypes.c_uint32),
        ("volattr", ctypes.c_uint32),
        ("dirattr", ctypes.c_uint32),
        ("fileattr", ctypes.c_uint32),
        ("forkattr", ctypes.c_uint32),
    ]


def _extension_file(module_name: str) -> str | None:
    try:
        return importlib.import_module(module_name).__file__
    except (ImportError, AttributeError):
        return None


def _linked_providers(path: str, operation: str) -> set[str]:
    """Resolve the extension's BLAS/LAPACK symbols to their loaded images."""
    try:
        library = ctypes.CDLL(path)
        dladdr = ctypes.CDLL(None).dladdr
        dladdr.argtypes = [ctypes.c_void_p, ctypes.POINTER(_DlInfo)]
    except (AttributeError, OSError):
        return set()
    paths = set()
    for prefix in ("", "scipy_", "cblas_", "scipy_cblas_"):
        for suffix in ("_", "_64_", "64_", "", "$NEWLAPACK", "$NEWLAPACK$ILP64"):
            symbol = getattr(library, f"{prefix}d{operation}{suffix}", None)
            info = _DlInfo()
            if (
                symbol is not None
                and dladdr(symbol, ctypes.byref(info))
                and info.filename
            ):
                paths.add(os.path.realpath(os.fsdecode(info.filename)))
    return paths


def _library_sha256(path: str) -> str | None:
    try:
        with open(path, "rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        return None


def _backend_state() -> dict[str, Any]:
    # Import and initialize both dispatch paths before querying active runtime limits.
    import numpy as np
    from scipy.linalg import blas, lapack  # type: ignore[import-untyped]

    eye = np.eye(2)
    np.linalg.solve(eye, eye)
    blas.dgemm(1.0, eye, eye)
    lapack.dgesv(eye, eye)
    try:
        from threadpoolctl import threadpool_info  # type: ignore[import-untyped]

        pools = threadpool_info()
    except (ImportError, OSError, RuntimeError):
        pools = []
    libraries = []
    by_path: dict[str, str | None] = {}
    for pool in pools:
        path = os.path.realpath(pool["filepath"])
        digest = _library_sha256(path)
        if pool["user_api"] == "blas":
            by_path[path] = digest
        libraries.append(
            {
                "library": Path(path).name,
                "sha256": digest,
                **{
                    field: pool.get(field)
                    for field in (
                        "user_api",
                        "internal_api",
                        "version",
                        "num_threads",
                        "threading_layer",
                        "architecture",
                    )
                },
            }
        )
    dispatch = {}
    extension_sha256 = {}
    for name, (module, operation) in _EXTENSIONS.items():
        extension = _extension_file(module)
        extension_sha256[name] = _library_sha256(extension) if extension else None
        providers = _linked_providers(extension, operation) if extension else set()
        dispatch[name] = [
            {"library": Path(path).name, "inspected_blas_sha256": by_path.get(path)}
            for path in sorted(providers)
        ]
    return {
        "pools": sorted(
            libraries, key=lambda row: (row["library"], row["sha256"] or "")
        ),
        "dispatch": dispatch,
        "extension_sha256": extension_sha256,
    }


def _processor() -> dict[str, Any]:
    # hw.activecpu reports the CPUs available for scheduling on macOS. A
    # machine-specific bound on another OS needs its own verified capacity probe
    # (including container quotas/affinity where applicable).
    data: dict[str, Any] = {"architecture": platform.machine()}
    if sys.platform == "darwin":
        try:
            keys = (
                "machdep.cpu.brand_string",
                "hw.activecpu",
                "hw.logicalcpu",
                "hw.physicalcpu",
                "hw.memsize",
            )
            output = subprocess.check_output(
                ["/usr/sbin/sysctl", "-n", *keys],
                text=True,
                stderr=subprocess.DEVNULL,
            ).splitlines()
            model, active, logical, physical, memory = output
            data.update(
                model=model.strip(),
                active_logical_cpus=int(active),
                installed_logical_cpus=int(logical),
                physical_cores=int(physical),
                physical_memory_bytes=int(memory),
                capacity_source="darwin_sysctl",
            )
        except (OSError, ValueError, subprocess.CalledProcessError):
            pass
    return data


def _volume_uuid(directory: Path) -> str | None:
    try:
        read_attributes = ctypes.CDLL(None).getattrlist
    except (AttributeError, OSError):
        return None
    read_attributes.argtypes = [
        ctypes.c_char_p,
        ctypes.POINTER(_DarwinAttributeList),
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_ulong,
    ]
    # ATTR_VOL_INFO | ATTR_VOL_UUID. The result is a length and 16 UUID bytes.
    attributes = _DarwinAttributeList(bitmapcount=5, volattr=0x80040000)
    buffer = ctypes.create_string_buffer(20)
    if read_attributes(os.fsencode(directory), ctypes.byref(attributes), buffer, 20, 0):
        return None
    length = int.from_bytes(buffer.raw[:4], sys.byteorder)
    identifier = buffer.raw[4:]
    return identifier.hex() if length == len(buffer.raw) and any(identifier) else None


def _raise_storage_error(error: OSError) -> None:
    raise error


def _production_storage(root: Path) -> dict[str, Any] | None:
    """Observe the volume that holds both native archives and temporary files."""
    if sys.platform != "darwin":
        return None
    try:
        # Fresh generation samples the nearest existing parent without writing.
        directory = root
        while True:
            try:
                metadata = directory.lstat()
                break
            except FileNotFoundError:
                directory = directory.parent
        if not stat.S_ISDIR(metadata.st_mode) or root.resolve() != root:
            return None
        volume = os.statvfs(directory)
        if volume.f_flag & os.ST_RDONLY:
            return None
        identifier = _volume_uuid(directory)
        host = platform.node()
        if not identifier or not host:
            return None
        if directory == root:
            # Native .phase_runtime and .phase_pending scratch and final pair
            # ZIPs live together. Fail closed if an existing subtree is mounted
            # on another device or routed through a directory symlink.
            for parent, children, _ in os.walk(root, onerror=_raise_storage_error):
                for child in children:
                    child_stat = (Path(parent) / child).lstat()
                    if child_stat.st_dev != metadata.st_dev or not stat.S_ISDIR(
                        child_stat.st_mode
                    ):
                        return None
    except (OSError, RuntimeError):
        return None
    return {
        "host": host,
        "layout": _STORAGE_LAYOUT,
        "volume_uuid": identifier,
        "allocation_block_bytes": volume.f_frsize,
        "io_block_bytes": volume.f_bsize,
        "mount_flags": volume.f_flag,
    }


def capture_population_environment(
    *, archive_root: Path | None = None
) -> dict[str, Any]:
    """Observe runtime, plus production archive storage when a root is supplied."""
    environment: dict[str, Any] = {
        "schema_version": ENVIRONMENT_SCHEMA,
        "python": sys.version,
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "processor": _processor(),
        "packages": {
            name: importlib.metadata.version(name) for name in ("numpy", "scipy")
        },
        "numerical_runtime": _backend_state(),
        "population_ompl": "outside_frozen_primary_matrix",
    }
    if archive_root is not None:
        environment["schema_version"] = PRODUCTION_ENVIRONMENT_SCHEMA
        environment["storage"] = _production_storage(archive_root.absolute())
    return environment


def resource_execution_identity(
    environment: Mapping[str, Any],
    *,
    source_revision: str,
    design_digest: str,
    workers: int,
    cache_regime: str,
) -> dict[str, Any]:
    """Bind recorded runtime observations to their source and workload contract."""
    return {
        "schema_version": IDENTITY_SCHEMA,
        "bound_scope": "machine_specific",
        "environment": dict(environment),
        "source_revision": source_revision,
        "design_digest": design_digest,
        "workers": workers,
        "cache_regime": cache_regime,
    }


def _text(value: object) -> bool:
    return isinstance(value, str) and value.strip().lower() not in ("", "unknown")


def _sha(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _positive(value: object) -> bool:
    return isinstance(value, int) and type(value) is int and value > 0


def execution_identity_issues(
    identity: Mapping[str, Any] | None,
    *,
    workers: int,
    allow_archived_v2: bool = False,
    require_storage: bool = False,
) -> list[str]:
    """Authenticate runtime and, for a prospective bound, archive storage."""
    if not identity:
        return ["missing_execution_identity"]
    issues = []
    if (
        identity.get("schema_version") != IDENTITY_SCHEMA
        or identity.get("bound_scope") != "machine_specific"
    ):
        issues.append("unsupported_identity_schema_or_scope")
    revision = identity.get("source_revision")
    if not isinstance(revision, str) or not re.fullmatch(
        r"[0-9a-f]{40}|[0-9a-f]{64}", revision
    ):
        issues.append("missing_source_revision")
    if not _sha(identity.get("design_digest")):
        issues.append("missing_design_digest")
    if type(identity.get("workers")) is not int or identity.get("workers") != workers:
        issues.append("worker_count_mismatch")
    if not _text(identity.get("cache_regime")):
        issues.append("missing_cache_regime")
    env = identity.get("environment")
    if not isinstance(env, dict):
        return [*issues, "unverified_environment_schema"]
    schema = env.get("schema_version")
    archived = allow_archived_v2 and schema == _ARCHIVED_ENVIRONMENT_SCHEMA
    if (
        schema not in (ENVIRONMENT_SCHEMA, PRODUCTION_ENVIRONMENT_SCHEMA)
        and not archived
    ):
        return [*issues, "unverified_environment_schema"]
    if require_storage or schema == PRODUCTION_ENVIRONMENT_SCHEMA:
        storage = env.get("storage")
        if (
            schema != PRODUCTION_ENVIRONMENT_SCHEMA
            or not isinstance(storage, dict)
            or not _text(storage.get("host"))
            or storage.get("layout") != _STORAGE_LAYOUT
            or not isinstance(storage.get("volume_uuid"), str)
            or not re.fullmatch(r"[0-9a-f]{32}", storage["volume_uuid"])
            or storage["volume_uuid"] == "0" * 32
            or not _positive(storage.get("allocation_block_bytes"))
            or not _positive(storage.get("io_block_bytes"))
            or type(storage.get("mount_flags")) is not int
            or storage["mount_flags"] < 0
            or storage["mount_flags"] & os.ST_RDONLY
        ):
            issues.append("unverified_archive_storage")
    if not all(
        _text(env.get(k)) for k in ("platform", "python", "python_implementation")
    ):
        issues.append("missing_platform_or_python")
    packages = env.get("packages")
    if not isinstance(packages, dict) or not all(
        _text(packages.get(k)) for k in ("numpy", "scipy")
    ):
        issues.append("missing_numerical_package_versions")
    cpu = env.get("processor")
    if (
        not isinstance(cpu, dict)
        or cpu.get("capacity_source") != "darwin_sysctl"
        or not all(_text(cpu.get(k)) for k in ("architecture", "model"))
        or not all(
            _positive(cpu.get(k))
            for k in (
                "active_logical_cpus",
                "installed_logical_cpus",
                "physical_cores",
                "physical_memory_bytes",
            )
        )
    ):
        issues.append("unverified_processor_or_capacity")
    runtime = env.get("numerical_runtime")
    if not isinstance(runtime, dict):
        return [*issues, "missing_runtime"]
    pools = runtime.get("pools")
    inspected_blas = set()
    if not isinstance(pools, list) or not pools:
        issues.append("missing_active_threadpools")
    else:
        for pool in pools:
            if (
                not isinstance(pool, dict)
                or not all(
                    _text(pool.get(k)) for k in ("user_api", "internal_api", "library")
                )
                or not _sha(pool.get("sha256"))
                or not _positive(pool.get("num_threads"))
            ):
                issues.append("incomplete_active_threadpool")
            elif pool["user_api"] == "blas":
                if not _text(pool.get("version")):
                    issues.append("missing_blas_version")
                inspected_blas.add((pool["library"], pool["sha256"]))
    dispatch = runtime.get("dispatch")
    extensions = runtime.get("extension_sha256")
    for name in _EXTENSIONS:
        if not archived and (
            not isinstance(extensions, dict) or not _sha(extensions.get(name))
        ):
            issues.append("unverified_dispatch_extension_" + name)
        providers = dispatch.get(name) if isinstance(dispatch, dict) else None
        if (
            not isinstance(providers, list)
            or not providers
            or any(
                not isinstance(p, dict)
                or not _text(p.get("library"))
                or not _sha(p.get("inspected_blas_sha256"))
                or (p["library"], p["inspected_blas_sha256"]) not in inspected_blas
                for p in providers
            )
        ):
            issues.append("unverified_backend_" + name)
    return list(dict.fromkeys(issues))
