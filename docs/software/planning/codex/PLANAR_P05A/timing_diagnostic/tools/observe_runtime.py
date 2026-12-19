"""Read-only local runtime and archive volume attestation from the isolated worker interpreter."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

repo = Path(sys.argv[1]).resolve(strict=True)
authority_parent = Path(sys.argv[2]).resolve(strict=True)
sys.path.insert(0, str(repo / "src"))

from inequality_mechanisms.audits.v4_production_guard import P05A_RESULT_PARENT
from inequality_mechanisms.experiments.planar_paths.p05a_meter import numerical_worker_environment
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)

archive_root = repo / P05A_RESULT_PARENT / "p05a_probe_timing_v1"
if archive_root.exists() or archive_root.is_symlink():
    raise ValueError("Expected a reserved, absent scientific root")
expected_threads = numerical_worker_environment({})
environment = capture_population_environment(archive_root=archive_root)
observed_pools = environment["numerical_runtime"]["pools"]
revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
probe_label = b"p05a runtime attestation only, not the admitted design"
identity = resource_execution_identity(
    environment,
    source_revision=revision,
    design_digest=hashlib.sha256(probe_label).hexdigest(),
    workers=1,
    cache_regime="software_attestation_only",
)
issues = execution_identity_issues(identity, workers=1, require_storage=True)
archive_parent = next(path for path in archive_root.parents if path.is_dir())
archive_stat = archive_parent.stat()
authority_stat = authority_parent.stat()
executable = Path(sys.executable).resolve(strict=True)
with executable.open("rb") as stream:
    executable_sha = hashlib.file_digest(stream, "sha256").hexdigest()
pool_one_thread = bool(observed_pools) and all(pool["num_threads"] == 1 for pool in observed_pools)
env_one_thread = all(os.environ.get(name) == value for name, value in expected_threads.items())
print(json.dumps({
    "purpose": "read_only_software_attestation_not_admission",
    "source_revision": revision,
    "archive_root_absent": not archive_root.exists() and not archive_root.is_symlink(),
    "python_isolated": bool(sys.flags.isolated),
    "python_executable": sys.executable,
    "python_binary_sha256": executable_sha,
    "thread_variables_match_worker": env_one_thread,
    "all_dispatched_pools_one_thread": pool_one_thread,
    "archive_parent_device": archive_stat.st_dev,
    "fixture_authority_parent_device": authority_stat.st_dev,
    "attestation_issues": issues,
    "environment": environment,
    "hard_whole_tree_rss_bound": None,
}, indent=2, sort_keys=True, allow_nan=False))
raise SystemExit(0 if not issues and pool_one_thread and env_one_thread and sys.flags.isolated else 1)
