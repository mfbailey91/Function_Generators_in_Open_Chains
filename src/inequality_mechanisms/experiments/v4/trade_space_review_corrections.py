"""Guarded derived V4.8 review correction over frozen deterministic evidence."""

from __future__ import annotations

import html
import os
import re
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.analysis.v4.evidence_claim_contract import canonical_digest
from inequality_mechanisms.analysis.v4.trade_space_report import (
    render_trade_space_research_report,
)
from inequality_mechanisms.audits.v4_4_artifact import inventory_digest
from inequality_mechanisms.audits.v4_8_evidence_claim_audit import (
    verify_v4_8_claim_source_catalog,
)
from inequality_mechanisms.audits.v4_production_guard import (
    CampaignInputs,
    ProductionIdentity,
    load_mission_registry,
    preflight_fresh_generation,
    sha256_file,
    verify_mission_locks,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    publish_population_bytes,
    publish_population_json,
    read_population_json,
)
from inequality_mechanisms.experiments.v4.trade_space_sources import (
    REVIEW_CORRECTION_READOUT_SCHEMA,
    apply_review_coverage_correction,
    build_review_correction_effect_readout,
)

REGISTERED_REVIEW_CORRECTION_ROOT = "results/v4_review/v4_8_review_corrections"
REVIEW_FIX_MISSION_PATH = Path(
    "docs/software/planning/codex/V4_8_REVIEW_FIXES/mission.json"
)
PREDECESSOR_ROOT = "results/v4_review/v4_8_incomplete_review"

REVIEW_CORRECTION_MANIFEST_SCHEMA = "v4.8.review_correction.manifest.v1"
REVIEW_CORRECTION_PREDECESSOR_SCHEMA = "v4.8.review_correction.predecessor.v1"
REVIEW_CORRECTION_PACKAGE = "v4_8_review_corrections_v1"
REVIEW_CORRECTION_CAMPAIGN_ID = "v4_8_review_corrections_v1"

_PREDECESSOR_PATHS = {
    "manifest": "manifest.json",
    "inventory": "evidence_inventory.json",
    "declarations": "claim_source_declarations.json",
    "catalog": "claim_sources.json",
    "claims": "claims.json",
    "readout": "readout.json",
    "denominators": "joint_denominators.json",
}
_PACKAGE_PATHS = {
    "README.md",
    "RESEARCH_REPORT.md",
    "effect_readout.json",
    "index.html",
    "predecessor.json",
    "production_identity.json",
}
_MANIFEST_FIELDS = {
    "schema_version",
    "package",
    "package_status",
    "scientific_status",
    "mission_id",
    "registered_root",
    "source_git_revision",
    "production_identity",
    "predecessor_sha256",
    "effect_readout_sha256",
    "n_files",
    "files",
    "files_digest",
    "owner_review",
}
_CONTRACT = {
    "schema_version": "v4.8.review_correction.contract.v1",
    "predecessor_root": PREDECESSOR_ROOT,
    "registered_root": REGISTERED_REVIEW_CORRECTION_ROOT,
    "effect_readout_schema": REVIEW_CORRECTION_READOUT_SCHEMA,
    "selected_policies": {
        "planning_actuator_travel": "dijkstra",
        "tracking_rms_error": "dls_0_05_uniform_scale",
        "directional_force_log_ratio": "unit_task_direction",
        "flow_convergence_time": "u_euclidean",
    },
    "compatibility_eligible_semantics": "defined_contrast_count",
    "display_denominator": "defined_over_attempted",
    "scientific_status": "incomplete_execution",
    "population_confirmation_status": "absent_terminal_incomplete_v4_7",
}
_SOURCE_REVISION_PATHS = (
    "src/inequality_mechanisms/experiments/v4/trade_space_sources.py",
    "src/inequality_mechanisms/analysis/v4/trade_space_report.py",
    "src/inequality_mechanisms/experiments/v4/trade_space_review_corrections.py",
    "scripts/generate_v4_8_review_corrections.py",
)
_FULL_REVISION = re.compile(r"[0-9a-f]{40}")


class ReviewCorrectionArtifactError(ValueError):
    """The derived correction package is malformed or changes frozen science."""


def _canonical_repo(repo: Path) -> Path:
    root = Path(repo).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ReviewCorrectionArtifactError("repository root is not a directory")
    return root


def _regular_file(path: Path) -> Path:
    if path.is_symlink() or path.resolve(strict=True) != path or not path.is_file():
        raise ReviewCorrectionArtifactError(f"noncanonical correction input: {path}")
    return path


def _verify_source_revision(repo: Path, revision: Any) -> str:
    if not isinstance(revision, str) or _FULL_REVISION.fullmatch(revision) is None:
        raise ReviewCorrectionArtifactError("correction source revision is invalid")
    exists = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "-e", f"{revision}^{{commit}}"],
        check=False,
        capture_output=True,
    )
    ancestor = subprocess.run(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor", revision, "HEAD"],
        check=False,
        capture_output=True,
    )
    source_diff = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "diff",
            "--quiet",
            revision,
            "HEAD",
            "--",
            *_SOURCE_REVISION_PATHS,
        ],
        check=False,
        capture_output=True,
    )
    working_status = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "status",
            "--porcelain=v1",
            "--untracked-files=all",
            "--",
            *_SOURCE_REVISION_PATHS,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if exists.returncode != 0 or ancestor.returncode != 0:
        raise ReviewCorrectionArtifactError(
            "correction source revision is not an ancestor commit"
        )
    if source_diff.returncode != 0:
        raise ReviewCorrectionArtifactError(
            "correction renderer differs from its generation source"
        )
    if working_status.returncode != 0 or working_status.stdout:
        raise ReviewCorrectionArtifactError("correction renderer source is dirty")
    return revision


def _predecessor_inputs(repo: Path) -> dict[str, dict[str, Any]]:
    root = repo / PREDECESSOR_ROOT
    if root.is_symlink() or root.resolve(strict=True) != root or not root.is_dir():
        raise ReviewCorrectionArtifactError("frozen review predecessor is unavailable")
    values = {
        name: read_population_json(_regular_file(root / relative))
        for name, relative in _PREDECESSOR_PATHS.items()
    }
    manifest = values["manifest"]
    if (
        manifest.get("schema_version") != "v4.8.trade_space_closeout.manifest.v1"
        or manifest.get("package") != "v4_8_trade_space_incomplete_review_v1"
        or manifest.get("registered_root") is not None
        or manifest.get("scope") != "incomplete_review"
        or manifest.get("package_status") != "incomplete_execution"
        or manifest.get("owner_review") != "pending"
    ):
        raise ReviewCorrectionArtifactError(
            "frozen review predecessor identity changed"
        )
    retained = {
        row.get("path"): row
        for row in manifest.get("files", [])
        if isinstance(row, Mapping)
    }
    for relative in _PREDECESSOR_PATHS.values():
        if relative == "manifest.json":
            continue
        record = retained.get(relative)
        path = root / relative
        if (
            not isinstance(record, Mapping)
            or record.get("byte_count") != path.stat().st_size
            or record.get("sha256") != sha256_file(path)
        ):
            raise ReviewCorrectionArtifactError(
                f"frozen review predecessor file changed: {relative}"
            )
    declarations = values["declarations"].get("declarations")
    if not isinstance(declarations, Sequence) or isinstance(declarations, (str, bytes)):
        raise ReviewCorrectionArtifactError("claim source declarations changed")
    verify_v4_8_claim_source_catalog(
        values["catalog"],
        inventory=values["inventory"],
        declarations=declarations,
        repo_root=repo,
    )
    return values


def _predecessor_record(
    repo: Path, values: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    manifest = values["manifest"]
    body = {
        "schema_version": REVIEW_CORRECTION_PREDECESSOR_SCHEMA,
        "registered_root": PREDECESSOR_ROOT,
        "manifest_schema": manifest["schema_version"],
        "package": manifest["package"],
        "package_status": manifest["package_status"],
        "scientific_status": "incomplete_execution",
        "source_git_revision": manifest["source_git_revision"],
        "files_digest": manifest["files_digest"],
        "manifest_sha256": sha256_file(repo / PREDECESSOR_ROOT / "manifest.json"),
        "evidence_inventory_sha256": values["inventory"]["sha256"],
        "claim_source_catalog_sha256": values["catalog"]["sha256"],
        "claim_ledger_sha256": values["claims"]["sha256"],
        "readout_sha256": values["readout"]["sha256"],
    }
    return {**body, "sha256": canonical_digest(body)}


def _campaign_inputs(
    predecessor: Mapping[str, Any], effect_readout: Mapping[str, Any]
) -> CampaignInputs:
    return CampaignInputs(
        config_digest=canonical_digest(_CONTRACT),
        bank_digest=str(predecessor["claim_source_catalog_sha256"]),
        task_digest=canonical_digest(
            {
                "predecessor_sha256": predecessor["sha256"],
                "effect_readout_sha256": effect_readout["sha256"],
            }
        ),
        campaign_id=REVIEW_CORRECTION_CAMPAIGN_ID,
    )


def _readout_rows(effect_readout: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    rows = effect_readout.get("rows")
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise ReviewCorrectionArtifactError("corrected effect rows are unavailable")
    return [row for row in rows if isinstance(row, Mapping)]


def _render_index(effect_readout: Mapping[str, Any]) -> str:
    rows = _readout_rows(effect_readout)
    table_rows = []
    for row in rows:
        coverage = row["coverage"]
        outcomes = coverage["paired_outcomes"]
        table_rows.append(
            "<tr>"
            + "".join(
                f"<td>{html.escape(str(value))}</td>"
                for value in (
                    row["column_id"],
                    row["bank_id"],
                    row["policy_id"],
                    row["estimate"],
                    row["unit"],
                    coverage["intended"],
                    f"{coverage['defined']}/{coverage['attempted']}",
                    coverage["missing"],
                    outcomes["both_success"],
                    outcomes["fourbar_only_success"],
                    outcomes["gearbox_only_success"],
                    outcomes["neither_success"],
                    row["outcome_semantics"],
                )
            )
            + "</tr>"
        )
    return (
        """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>V4.8 review coverage corrections</title>
<style>
body{font-family:system-ui,sans-serif;line-height:1.45;max-width:96rem;margin:auto;padding:1rem;color:#17202a}
.status{border-left:.35rem solid #a65f00;background:#fff6e6;padding:.8rem 1rem}
.table-wrap{max-width:100%;overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:.9rem}
th,td{border:1px solid #aeb6bf;padding:.45rem;text-align:left;
overflow-wrap:anywhere;word-break:normal}
th{background:#eef2f5}code{overflow-wrap:anywhere}a{color:#075fa6}
</style>
</head>
<body>
<h1>V4.8 review coverage corrections</h1>
<p class="status"><strong>Scientific status: incomplete execution.</strong> This
derived view corrects deterministic coverage presentation only. V4.7 population
and confirmation evidence are absent; owner review remains pending.</p>
<p>The table reports <strong>defined / attempted</strong>. The archived
<code>eligible</code> field remains a compatibility field equal to the defined
contrast count and is not used as the displayed denominator.</p>
<div class="table-wrap"><table>
<thead><tr><th>Column</th><th>Bank</th><th>Policy</th><th>Selected mean</th>
<th>Unit</th><th>Intended</th><th>Defined / attempted</th><th>Missing</th>
<th>Both</th><th>Four-bar only</th><th>Gearbox only</th><th>Neither</th>
<th>Outcome meaning</th></tr></thead>
<tbody>"""
        + "".join(table_rows)
        + """</tbody></table></div>
<h2>Interpretation</h2>
<p>Force contrasts are defined by finite capacities in both arms; its four outcome
categories instead describe unit-demand feasibility. Flow means are conditional on
both arms converging under the unscaled U-Euclidean policy, in normalized policy
time with fixed horizon 20; they are not percentage speedups.</p>
<p><a href="effect_readout.json">Machine-readable corrected readout</a> ·
<a href="RESEARCH_REPORT.md">Corrected research report</a> ·
<a href="predecessor.json">Frozen predecessor identity</a></p>
</body></html>
"""
    )


def _render_readme(predecessor: Mapping[str, Any]) -> str:
    return f"""# V4.8 derived review corrections

This package corrects the visible deterministic coverage denominator and exposes
the full paired outcome partition without changing the eight selected means or any
archived field meaning.

- Scientific status: `incomplete_execution`.
- V4.7 population and confirmation evidence: absent.
- Frozen predecessor: `{PREDECESSOR_ROOT}`.
- Predecessor identity: `{predecessor["sha256"]}`.
- Display denominator: `defined / attempted`.
- Archived `eligible` meaning: defined contrast count (compatibility only).
- Owner review: pending.

Force outcome categories describe unit-demand feasibility, while the force contrast
is defined by finite directional capacity. Flow estimates are conditional on joint
convergence under unscaled U-Euclidean flow in normalized policy time, horizon 20.
"""


def _render_payloads(
    repo: Path, values: Mapping[str, Mapping[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any], dict[str, bytes]]:
    predecessor = _predecessor_record(repo, values)
    effect_readout = build_review_correction_effect_readout(values["catalog"])
    corrected_readout = apply_review_coverage_correction(
        values["readout"], values["catalog"]
    )
    denominators = values["denominators"].get("records")
    if not isinstance(denominators, Sequence) or isinstance(denominators, (str, bytes)):
        raise ReviewCorrectionArtifactError("joint denominator records changed")
    report = render_trade_space_research_report(
        inventory=values["inventory"],
        claim_ledger=values["claims"],
        readout=corrected_readout,
        joint_denominators=denominators,
        confirmation=None,
        refinement=None,
    )
    payloads = {
        "README.md": _render_readme(predecessor).encode(),
        "RESEARCH_REPORT.md": report.encode(),
        "effect_readout.json": b"",
        "index.html": _render_index(effect_readout).encode(),
        "predecessor.json": b"",
        "production_identity.json": b"",
    }
    return predecessor, effect_readout, payloads


def _json_bytes(payload: Mapping[str, Any]) -> bytes:
    from inequality_mechanisms.audits.v4_4_artifact import strict_json

    return (strict_json(payload) + "\n").encode()


def _file_inventory(
    root: Path, *, allow_manifest: bool = False
) -> list[dict[str, Any]]:
    if root.is_symlink() or root.resolve(strict=True) != root:
        raise ReviewCorrectionArtifactError("correction package root is aliased")
    output: list[dict[str, Any]] = []
    for path in sorted(root.iterdir()):
        if path.is_symlink() or path.resolve(strict=True) != path or not path.is_file():
            raise ReviewCorrectionArtifactError(
                "correction package member is irregular"
            )
        if path.name == "manifest.json" and allow_manifest:
            continue
        output.append(
            {
                "path": path.name,
                "byte_count": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    paths = {str(row["path"]) for row in output}
    if paths != _PACKAGE_PATHS:
        raise ReviewCorrectionArtifactError(
            f"correction package topology changed: {sorted(paths)}"
        )
    return output


def _write_package(
    destination: Path,
    *,
    mission_id: str,
    identity: ProductionIdentity,
    predecessor: Mapping[str, Any],
    effect_readout: Mapping[str, Any],
    payloads: Mapping[str, bytes],
) -> dict[str, Any]:
    destination.mkdir()
    identity_payload = asdict(identity)
    complete_payloads = dict(payloads)
    complete_payloads["effect_readout.json"] = _json_bytes(effect_readout)
    complete_payloads["predecessor.json"] = _json_bytes(predecessor)
    complete_payloads["production_identity.json"] = _json_bytes(identity_payload)
    for relative, payload in complete_payloads.items():
        publish_population_bytes(destination / relative, payload)
    files = _file_inventory(destination)
    manifest = {
        "schema_version": REVIEW_CORRECTION_MANIFEST_SCHEMA,
        "package": REVIEW_CORRECTION_PACKAGE,
        "package_status": "complete_derived_correction",
        "scientific_status": "incomplete_execution",
        "mission_id": mission_id,
        "registered_root": REGISTERED_REVIEW_CORRECTION_ROOT,
        "source_git_revision": identity.source_revision,
        "production_identity": identity_payload,
        "predecessor_sha256": predecessor["sha256"],
        "effect_readout_sha256": effect_readout["sha256"],
        "n_files": len(files),
        "files": files,
        "files_digest": inventory_digest(files),
        "owner_review": "pending",
    }
    publish_population_json(destination / "manifest.json", manifest)
    return {key: value for key, value in manifest.items() if key != "files"}


def generate_v4_8_review_corrections(repo: Path) -> dict[str, Any]:
    """Generate the registered derived correction after a fresh-root preflight."""
    repository = _canonical_repo(repo)
    values = _predecessor_inputs(repository)
    predecessor, effect_readout, payloads = _render_payloads(repository, values)
    plan = preflight_fresh_generation(
        repository,
        registered_root=REGISTERED_REVIEW_CORRECTION_ROOT,
        inputs=_campaign_inputs(predecessor, effect_readout),
        mission_path=REVIEW_FIX_MISSION_PATH,
    )
    destination = plan.destination
    if destination.exists() or destination.is_symlink():
        raise ReviewCorrectionArtifactError("correction root became occupied")
    with tempfile.TemporaryDirectory(
        dir=destination.parent, prefix=f".{destination.name}-"
    ) as directory:
        pending = Path(directory) / "packet"
        result = _write_package(
            pending,
            mission_id=plan.mission_id,
            identity=plan.identity,
            predecessor=predecessor,
            effect_readout=effect_readout,
            payloads=payloads,
        )
        if destination.exists() or destination.is_symlink():
            raise ReviewCorrectionArtifactError("correction root became occupied")
        os.rename(pending, destination)
    return result


def verify_v4_8_review_corrections(repo: Path) -> dict[str, Any]:
    """Independently rebuild and verify the registered correction package."""
    repository = _canonical_repo(repo)
    registry = load_mission_registry(repository, mission_path=REVIEW_FIX_MISSION_PATH)
    if REGISTERED_REVIEW_CORRECTION_ROOT not in registry.result_roots:
        raise ReviewCorrectionArtifactError("correction root is not registered")
    verify_mission_locks(repository, registry)
    root = repository / REGISTERED_REVIEW_CORRECTION_ROOT
    if root.is_symlink() or root.resolve(strict=True) != root or not root.is_dir():
        raise ReviewCorrectionArtifactError("registered correction root is unavailable")
    manifest = read_population_json(_regular_file(root / "manifest.json"))
    if (
        set(manifest) != _MANIFEST_FIELDS
        or manifest.get("schema_version") != REVIEW_CORRECTION_MANIFEST_SCHEMA
        or manifest.get("package") != REVIEW_CORRECTION_PACKAGE
        or manifest.get("package_status") != "complete_derived_correction"
        or manifest.get("scientific_status") != "incomplete_execution"
        or manifest.get("mission_id") != registry.mission_id
        or manifest.get("registered_root") != REGISTERED_REVIEW_CORRECTION_ROOT
        or manifest.get("owner_review") != "pending"
    ):
        raise ReviewCorrectionArtifactError("correction manifest identity changed")
    values = _predecessor_inputs(repository)
    predecessor, effect_readout, payloads = _render_payloads(repository, values)
    source_revision = _verify_source_revision(
        repository, manifest.get("source_git_revision")
    )
    expected_identity = asdict(
        ProductionIdentity(
            source_revision=source_revision,
            **asdict(_campaign_inputs(predecessor, effect_readout)),
        )
    )
    if (
        manifest.get("production_identity") != expected_identity
        or read_population_json(root / "production_identity.json") != expected_identity
        or manifest.get("predecessor_sha256") != predecessor["sha256"]
        or read_population_json(root / "predecessor.json") != predecessor
        or manifest.get("effect_readout_sha256") != effect_readout["sha256"]
        or read_population_json(root / "effect_readout.json") != effect_readout
    ):
        raise ReviewCorrectionArtifactError("correction input identity changed")
    actual = _file_inventory(root, allow_manifest=True)
    if (
        manifest.get("n_files") != len(actual)
        or manifest.get("files") != actual
        or manifest.get("files_digest") != inventory_digest(actual)
    ):
        raise ReviewCorrectionArtifactError("correction file inventory changed")
    expected_payloads = dict(payloads)
    expected_payloads["effect_readout.json"] = _json_bytes(effect_readout)
    expected_payloads["predecessor.json"] = _json_bytes(predecessor)
    expected_payloads["production_identity.json"] = _json_bytes(expected_identity)
    for relative, expected in expected_payloads.items():
        if (root / relative).read_bytes() != expected:
            raise ReviewCorrectionArtifactError(
                f"re-rendered correction file differs: {relative}"
            )
    return {
        "status": "verified_derived_correction",
        "scientific_status": "incomplete_execution",
        "files_digest": manifest["files_digest"],
        "source_git_revision": source_revision,
        "selected_effect_count": effect_readout["selected_effect_count"],
        "owner_review": "pending",
    }
