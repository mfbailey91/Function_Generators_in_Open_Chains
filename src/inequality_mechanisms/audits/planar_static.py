"""Independent readback of the P01 package and stored spatial selections."""

from __future__ import annotations

import json
import math
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.audits.planar_paths import inspect_planar_run
from inequality_mechanisms.audits.v4_production_guard import (
    PLANAR_MISSION_REL,
    _assert_no_symlink_components,
    load_mission_registry,
    sha256_file,
    verify_mission_locks,
)
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol
from inequality_mechanisms.experiments.planar_paths.static_study import (
    JOURNAL,
    PACKAGE_SCHEMA,
    STATIC_RUN_ID,
    static_shards,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    execution_identity_issues,
)
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS


def _require(ok: Any, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _verify_plus_y(path: Path, direction_index: int) -> tuple[int, int]:
    """Check each saved +Y elbow choice using the stored second Jacobian row."""
    with np.load(path, allow_pickle=False) as data:
        samples = data["sample_index"]
        centers = data["best_sample_index"]
        selected = data["best_row"][:, :, direction_index]
        status = data["status"]
        jac = data["j_xu"]
    _require(
        samples.ndim == centers.ndim == 1
        and jac.shape == (*status.shape, 2, 2)
        and selected.shape == (len(centers), jac.shape[1])
        and np.array_equal(np.unique(samples), centers),
        f"Invalid Cartesian posture, sample or arm inventory in {path.name}",
    )
    demand = np.max(np.abs(jac[:, :, 1, :]), axis=-1)
    eligible = (status == 0) & np.isfinite(demand)
    demand = np.where(demand > DIRECTION_EPS, demand, 0.0)
    indices = np.searchsorted(centers, samples)
    best = np.full(selected.shape, np.inf)
    np.minimum.at(best, indices, np.where(eligible, demand, np.inf))
    valid = selected >= 0
    _require(
        np.array_equal(valid, np.isfinite(best))
        and np.all(selected[valid] < len(samples)),
        f"Incorrect missingness or invalid best-row index in {path.name}",
    )
    cells, arms = np.nonzero(valid)
    rows = selected[valid]
    _require(
        np.array_equal(samples[rows], centers[cells])
        and np.all(eligible[rows, arms])
        and np.allclose(
            demand[rows, arms], best[valid], rtol=2 * np.finfo(float).eps, atol=0.0
        ),
        f"P01 +Y choice differs from independently minimized demand: {path.name}",
    )
    return len(samples), len(rows)


def _audit_spatial_inventory(
    path: Path,
    summary: dict[str, Any],
    *,
    expected_q: np.ndarray[Any, Any],
    expected_indices: np.ndarray[Any, Any],
    arm_ids: list[str],
    expected_sheet: np.ndarray[Any, Any] | None = None,
    expected_tasks: list[dict[str, Any]] | None = None,
    n: int = 0,
) -> None:
    with np.load(path, allow_pickle=False) as data:
        statuses = data["status"]
        _require(
            data["grid_n"].item() == n
            and np.array_equal(data["sample_index"], expected_indices)
            and data["q"].shape == expected_q.shape
            and np.allclose(data["q"], expected_q, atol=1e-12, rtol=0.0)
            and statuses.shape == (len(expected_q), len(arm_ids))
            and data["j_xu"].shape == (*statuses.shape, 2, 2)
            and np.all(statuses <= 3)
            and summary["postures"] == len(expected_q)
            and summary["cells"] == (n * n if n else len(expected_q)),
            f"Omitted or extra P01 spatial observations: {path.name}",
        )
        for arm_index, arm_id in enumerate(arm_ids):
            counts = np.bincount(statuses[:, arm_index], minlength=4).tolist()
            _require(
                counts
                == [
                    summary["status_counts"][arm_id][label]
                    for label in (
                        "regular",
                        "near_singular",
                        "rank_deficient_ideal",
                        "source_failure",
                    )
                ],
                f"Invalid P01 spatial status counts for {arm_id}",
            )
        if expected_sheet is not None:
            counts = np.bincount(expected_indices, minlength=n * n)
            _require(
                np.array_equal(data["sheet"], expected_sheet)
                and np.array_equal(data["postures_per_cell"], counts)
                and summary["postures_per_cell"]
                == np.bincount(counts, minlength=3).tolist(),
                f"P01 Cartesian IK sheets or multiplicities changed: {path.name}",
            )
        if expected_tasks is not None:
            _require(
                data["task_id"].tolist() == [row["task_id"] for row in expected_tasks]
                and np.array_equal(
                    data["x"], [row["x_goal"] for row in expected_tasks]
                ),
                f"P01 goal bank identity changed: {path.name}",
            )


def _midpoint_grid(lower: Any, upper: Any, n: int) -> np.ndarray[Any, Any]:
    delta = (np.asarray(upper) - lower) / n
    indices = np.indices((n, n)).reshape(2, -1).T
    return np.asarray(np.asarray(lower) + (indices + 0.5) * delta)


def _verify_spatial(repo: Path, root: Path) -> tuple[int, int, int]:
    protocol = load_planar_protocol(repo)
    config = protocol.config
    p01 = config["p01_force_atlas"]
    spatial = json.loads((root / "spatial.json").read_bytes())
    cases = config["matrix"]["case_ids"]
    arm_ids = config["matrix"]["arm_ids"]
    metrics = [item["id"] for item in (*p01["directions"], p01["additional_direction"])]
    _require(
        set(spatial["cases"]) == set(cases)
        and spatial["arm_order"] == arm_ids
        and spatial["metric_order"] == [*metrics, "isotropic_radius"],
        "P01 spatial report lost a case, arm or metric",
    )
    box = p01["unique_x_grid"]["bounds"]
    l1, l2 = config["robot"]["links"]
    _require(l1 == l2, "P01 readback uses the independent equal-link IK identity")
    grids = {}
    for n in p01["unique_x_grid"]["bins_per_axis_ladder"]:
        xy = _midpoint_grid(box["lower"], box["upper"], n)
        radius = np.hypot(xy[:, 0], xy[:, 1])
        theta = np.arctan2(xy[:, 1], xy[:, 0])
        half = np.arccos(np.clip(radius / (2 * l1), 0.0, 1.0))
        q2 = 2 * np.column_stack((half, -half))
        q1 = (theta[:, None] - q2 / 2 + np.pi) % (2 * np.pi) - np.pi
        grids[n] = np.stack((q1, q2), axis=-1), (radius < 2 * l1) & (radius > 0)
        _require(not np.any(radius == 2 * l1), "Unexpected coalesced P01 grid bin")
    qn = config["numerics"]["grid_ladder"][-1]
    shard_count = postures = selections = 0
    for case in cases:
        case_data = spatial["cases"][case]
        for domain_id in ("historical_b", "full_paired"):
            domain = protocol.domain(case, domain_id)
            directory = root / "spatial" / case / domain_id
            overview = case_data["domains"][domain_id]
            _audit_spatial_inventory(
                directory / "uniform_q.npz",
                overview["uniform_q"],
                expected_q=_midpoint_grid(domain.lower, domain.upper, qn),
                expected_indices=np.arange(qn * qn),
                arm_ids=arm_ids,
                n=qn,
            )
            for n, (q, reachable) in grids.items():
                valid = reachable[:, None] & np.all(
                    (q >= domain.lower) & (q <= domain.upper), axis=-1
                )
                cells, branches = np.nonzero(valid)
                path = directory / f"cartesian_{n}.npz"
                _audit_spatial_inventory(
                    path,
                    overview["cartesian"][str(n)],
                    expected_q=q[valid],
                    expected_indices=cells,
                    arm_ids=arm_ids,
                    expected_sheet=1 - 2 * branches,
                    n=n,
                )
                rows, chosen = _verify_plus_y(path, len(metrics) - 1)
                postures += rows
                selections += chosen
                shard_count += 1
        for bank in protocol.task_bank["banks"]:
            tag, tasks = bank["bank_id"], bank["tasks"]
            _audit_spatial_inventory(
                root / "spatial" / case / "historical_b" / f"{tag}_goals.npz",
                case_data["goals"][tag],
                expected_q=np.asarray([row["q_goal"] for row in tasks]),
                expected_indices=np.arange(len(tasks)),
                arm_ids=arm_ids,
                expected_tasks=tasks,
            )
    return shard_count, postures, selections


def verify_planar_static(repo: Path) -> dict[str, Any]:
    """Reconcile expected members, static controls, and +Y selections read-only."""
    repo = repo.resolve(strict=True)
    mission = load_mission_registry(repo, mission_path=PLANAR_MISSION_REL)
    locks = verify_mission_locks(repo, mission)
    admission = inspect_planar_run(repo, STATIC_RUN_ID)
    _require(admission.status == "admitted", "P01 has no admitted package")
    assert admission.config and admission.bank and admission.task
    protocol = load_planar_protocol(repo)
    config = json.loads((repo / admission.config.path).read_bytes())
    limit = config["limits"]["retained_bytes"]
    root = repo / admission.registered_root
    _assert_no_symlink_components(repo, root, label="P01 package")
    manifest_path = root / "manifest.json"
    _require(
        manifest_path.is_file()
        and not manifest_path.is_symlink()
        and manifest_path.stat().st_size <= 1024 * 1024,
        "P01 manifest is missing or not a regular bounded file",
    )
    manifest = json.loads(manifest_path.read_bytes())
    _require(
        manifest["schema_version"] == PACKAGE_SCHEMA
        and manifest["registered_root"] == admission.registered_root
        and manifest["mission_id"] == mission.mission_id
        and manifest["status"] == manifest["settlement"]["status"] == "completed",
        "P01 package was not completed under the admitted identity",
    )
    identity = manifest["identity"]
    revision = identity["source_revision"]
    _require(
        len(revision) == 40
        and all(char in "0123456789abcdef" for char in revision)
        and subprocess.run(
            ["git", "merge-base", "--is-ancestor", revision, "HEAD"],
            cwd=repo,
            check=False,
            capture_output=True,
        ).returncode
        == 0,
        "P01 source revision is not an ancestor of this checkout",
    )
    for name, item in (
        ("config", admission.config),
        ("bank", admission.bank),
        ("task", admission.task),
    ):
        source = subprocess.check_output(
            ["git", "show", f"{revision}:{item.path}"], cwd=repo
        )

        _require(
            identity[f"{name}_digest"] == sha256(source).hexdigest() == item.sha256,
            f"P01 source {name} digest mismatch",
        )
    _require(
        identity["campaign_id"] == f"{config['study_id']}/{STATIC_RUN_ID}",
        "P01 campaign ID mismatch",
    )
    scientific = static_shards(protocol.config)
    expected = scientific | {"launch": "launch.json", "resources": JOURNAL}
    files = manifest["files"]
    _require(
        scientific == dict(admission.expected_shards)
        and manifest["expected_scientific_shards"] == len(scientific)
        and set(files) == set(expected),
        "P01 package roster differs from the protocol",
    )
    actual: set[str] = set()
    for path in root.rglob("*"):
        _require(not path.is_symlink(), "P01 package contains a symlink")
        if not path.is_dir():
            _require(path.is_file(), "P01 package contains a non-regular member")
            actual.add(path.relative_to(root).as_posix())
    _require(
        actual == {*expected.values(), "manifest.json"}, "P01 extra or missing files"
    )
    total = manifest_path.stat().st_size
    for key, relative in expected.items():
        record = files[key]
        path = root / relative
        size = path.stat().st_size
        total += size
        _require(
            total <= limit
            and record["path"] == relative
            and record["bytes"] == size
            and sha256_file(path, max_bytes=limit) == record["sha256"],
            f"P01 shard size, identity or digest mismatch: {key}",
        )

    launch = json.loads((root / "launch.json").read_bytes())
    _require(
        launch["identity"] == identity
        and launch["execution"]["source_revision"] == revision
        and launch["execution"]["design_digest"] == admission.config.sha256,
        "P01 launch identity changed",
    )
    identity_issues = execution_identity_issues(
        launch["execution"], workers=1, require_storage=True
    )
    with (root / JOURNAL).open() as stream:
        journal = [json.loads(line) for line in stream]
    settlement = manifest["settlement"]
    limits = config["limits"]
    cpu = tuple(
        settlement[field]
        for field in (
            "worker_cpu_seconds",
            "supervisor_cpu_seconds",
            "prelaunch_cpu_seconds",
            "startup_child_cpu_seconds",
        )
    )
    _require(
        journal[0]["limits"] == limits
        and journal[-1] == settlement
        and all(math.isfinite(value) and value >= 0 for value in cpu)
        and cpu[0] <= limits["worker_cpu_seconds"]
        and cpu[1] <= limits["supervisor_cpu_seconds"]
        and math.isclose(sum(cpu), settlement["total_cpu_seconds"], abs_tol=1e-9)
        and settlement["total_cpu_seconds"]
        <= settlement["terminal_cpu_upper_bound_seconds"]
        <= limits["aggregate_cpu_seconds"]
        and 0 <= settlement["peak_temporary_bytes"] <= limits["temporary_bytes"]
        and settlement["aggregate_rss_upper_bound_bytes"] <= limits["peak_rss_bytes"]
        and settlement["peak_combined_bytes"] <= limits["combined_bytes"]
        and settlement["peak_retained_bytes"] <= limits["retained_bytes"],
        "P01 resource use did not reconcile with its frozen ceiling",
    )
    atlas = json.loads((root / "atlas.json").read_bytes())
    integrals = json.loads((root / "integrals.json").read_bytes())
    _require(
        atlas.get("gate") == "pass" and integrals.get("passed") is True,
        "P01 archived atlas or quadrature did not pass",
    )
    expected_atlas = protocol.config["p01_force_atlas"]["historical_readback"]
    coverage = atlas["coverage"]
    _require(
        coverage["paired_cells"] == expected_atlas["paired_cells"]
        and coverage["regular_pairs"] == expected_atlas["regular"]
        and coverage["excluded_pairs"] == expected_atlas["outside_regular_comparison"]
        and set(integrals["cases"]) == set(protocol.config["matrix"]["case_ids"])
        and all(
            set(domains) == {"historical_b", "full_paired"}
            and all(row["passed"] for row in domains.values())
            for domains in integrals["cases"].values()
        ),
        "P01 atlas or integral coverage differs from the protocol",
    )
    cartesian_shards, posture_count, selections = _verify_spatial(repo, root)

    return {
        "status": "pass",
        "source_revision": revision,
        "manifest_sha256": sha256_file(manifest_path),
        "historical_locks": len(locks),
        "resource_projection_identity_issues": identity_issues,
        "scientific_shards": len(scientific),
        "retained_bytes": total,
        "cartesian_shards_replayed": cartesian_shards,
        "cartesian_postures_checked": posture_count,
        "cartesian_plus_y_selections_checked": selections,
    }
