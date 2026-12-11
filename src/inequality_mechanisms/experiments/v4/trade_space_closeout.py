"""Assemble and verify the owner-review V4.8 evidence and reproduction packet."""

from __future__ import annotations

import gzip
import importlib.metadata
import os
import platform
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.analysis.v4.evidence_claim_contract import (
    canonical_digest,
    prerequisite_profiles,
)
from inequality_mechanisms.analysis.v4.trade_space_claims import (
    build_trade_space_claim_ledger,
)
from inequality_mechanisms.analysis.v4.trade_space_comparisons import (
    TRADE_SPACE_AXES,
    trade_space_denominators,
)
from inequality_mechanisms.audits.v4_4_artifact import inventory_digest, strict_json
from inequality_mechanisms.audits.v4_8_evidence_claim_audit import (
    build_v4_8_claim_source_catalog,
    build_v4_8_evidence_inventory,
    verify_v4_8_claim_ledger,
    verify_v4_8_claim_source_catalog,
    verify_v4_8_evidence_inventory,
)
from inequality_mechanisms.audits.v4_8_reproducibility import _fresh_disjoint_output
from inequality_mechanisms.audits.v4_production_guard import (
    CampaignInputs,
    ProductionIdentity,
    preflight_fresh_generation,
    sha256_file,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    publish_population_bytes,
    publish_population_json,
    read_population_json,
)
from inequality_mechanisms.experiments.v4.trade_space_provenance import (
    PROGRESS_PATH,
    _git,
    read_stage_verification_records,
    read_trade_space_mission,
)
from inequality_mechanisms.experiments.v4.trade_space_sources import (
    _at,
    _study,
    load_integrated_trade_space,
    trade_space_examples,
    trade_space_report_rows,
    trade_space_source_declarations,
)
from inequality_mechanisms.visualization.v4.trade_space_closeout import (
    build_trade_space_closeout_readout,
    plot_integrated_trade_space_comparisons,
    plot_trade_space_coverage,
    plot_trade_space_effect_estimates,
    render_integrated_trade_space_comparisons_document,
    render_trade_space_closeout_html,
)
from inequality_mechanisms.visualization.v4.trade_space_inspector import (
    iter_trade_space_inspector_documents,
    trade_space_inspector_paths,
)

REGISTERED_CLOSEOUT_ROOT = "results/v4_review/v4_8_trade_space_closeout"
_MANIFEST_SCHEMA = "v4.8.trade_space_closeout.manifest.v1"
_CAMPAIGN_ID = "v4_8_trade_space_closeout_v1"
_PARTIAL_CAMPAIGN_ID = "v4_8_trade_space_incomplete_review_v1"
_PARTIAL_SCOPE = "incomplete_review"
_ENVIRONMENT_SCHEMA = "v4.8.trade_space_closeout.environment.v1"
_ENVIRONMENT_PACKAGES = ("numpy", "scipy", "matplotlib")
_MANIFEST_FIELDS = {
    "schema_version",
    "package_status",
    "package",
    "mission_id",
    "registered_root",
    "scope",
    "source_git_revision",
    "production_identity",
    "environment_digest",
    "evidence_inventory_digest",
    "n_files",
    "files",
    "files_digest",
    "owner_review",
}
_RENDERED_PATHS = {
    "figures/effects.svg",
    "figures/coverage.svg",
    "figures.json",
    "joined_comparisons.jsonl.gz",
    "tradeoffs.html",
    "index.html",
    "RESEARCH_REPORT.md",
    "REVIEW_HANDOFF.md",
    "review_handoff.json",
} | {
    f"integrated_trade_space/{index:02d}_{comparison_id}.svg"
    for index, comparison_id in enumerate(TRADE_SPACE_AXES, start=1)
}
_PACKET_PATHS = _RENDERED_PATHS | {
    "mission_at_freeze.json",
    "progress_at_freeze.json",
    "environment.json",
    "production_identity.json",
    "verification_records.json",
    "evidence_inventory.json",
    "claim_source_declarations.json",
    "claim_sources.json",
    "claims.json",
    "readout.json",
    "joint_denominators.json",
    "trade_space.jsonl.gz",
}


class TradeSpaceCloseoutArtifactError(ValueError):
    """The review packet cannot be generated or verified from its declared inputs."""


def _required_predecessors(
    mission: Mapping[str, Any], progress: Mapping[str, Any]
) -> None:
    if any(
        progress["stages"][profile.stage_id]["state"] != "internally_complete"
        for profile in prerequisite_profiles(mission)
    ):
        raise TradeSpaceCloseoutArtifactError(
            "V4.4–V4.7 must pass their internal checks before canonical closeout"
        )


def _inventory(
    repo: Path,
    mission: Mapping[str, Any],
    progress: Mapping[str, Any],
    *,
    revision: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    _required_predecessors(mission, progress)
    records = read_stage_verification_records(repo, mission=mission, progress=progress)
    inventory = build_v4_8_evidence_inventory(
        repo,
        mission=mission,
        progress=progress,
        progress_snapshot_revision=revision,
        progress_source_path=PROGRESS_PATH.as_posix(),
        verification_records=records,
    )
    if len(records) != len(prerequisite_profiles(mission)):
        raise TradeSpaceCloseoutArtifactError(
            "a verified prerequisite receipt is absent"
        )
    return records, inventory


def _require_partial_predecessors(
    mission: Mapping[str, Any],
    progress: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    inventory: Mapping[str, Any],
) -> None:
    """Require complete deterministic stages and one terminal-incomplete V4.7."""
    profiles = prerequisite_profiles(mission)
    stages = progress["stages"]
    if (
        any(
            stages[stage_id]["state"] != "internally_complete"
            for stage_id in ("V4.4", "V4.5", "V4.6")
        )
        or stages["V4.7"]["state"] != "incomplete_execution"
    ):
        raise TradeSpaceCloseoutArtifactError(
            "partial review requires complete V4.4–V4.6 and terminal-incomplete V4.7"
        )
    expected_verified = {
        profile.evidence_id for profile in profiles if profile.stage_id != "V4.7"
    }
    if {record.get("evidence_id") for record in records} != expected_verified:
        raise TradeSpaceCloseoutArtifactError(
            "partial review prerequisite receipts are incomplete or unexpected"
        )
    rows = {
        row["evidence_id"]: row
        for row in inventory["evidence"]
        if row["stage_id"] in {"V4.4", "V4.5", "V4.6", "V4.7"}
    }
    if any(
        rows.get(evidence_id, {}).get("completion_status") != "verified_complete"
        for evidence_id in expected_verified
    ):
        raise TradeSpaceCloseoutArtifactError(
            "partial review has an unverified deterministic prerequisite"
        )
    population_profiles = [
        profile for profile in profiles if profile.stage_id == "V4.7"
    ]
    if len(population_profiles) != 1:
        raise TradeSpaceCloseoutArtifactError(
            "partial review population prerequisite identity changed"
        )
    population = rows.get(population_profiles[0].evidence_id)
    if (
        population is None
        or population.get("evidence_class") != "proposed_unavailable"
        or population.get("completion_status") != "incomplete_execution"
        or population.get("claim_eligibility") != "none"
    ):
        raise TradeSpaceCloseoutArtifactError(
            "partial review may not promote unfinished V4.7 evidence"
        )


def _partial_inventory(
    repo: Path,
    mission: Mapping[str, Any],
    progress: Mapping[str, Any],
    *,
    revision: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    records = read_stage_verification_records(repo, mission=mission, progress=progress)
    inventory = build_v4_8_evidence_inventory(
        repo,
        mission=mission,
        progress=progress,
        progress_snapshot_revision=revision,
        progress_source_path=PROGRESS_PATH.as_posix(),
        verification_records=records,
    )
    verify_v4_8_evidence_inventory(
        inventory,
        repo_root=repo,
        mission=mission,
        progress=progress,
        progress_snapshot_revision=revision,
        progress_source_path=PROGRESS_PATH.as_posix(),
        verification_records=records,
    )
    _require_partial_predecessors(mission, progress, records, inventory)
    return records, inventory


def _campaign_inputs(
    repo: Path, progress: Mapping[str, Any], inventory: Mapping[str, Any]
) -> CampaignInputs:
    population = _at(repo, _study(inventory, "V4.7"), "manifest.json")
    return CampaignInputs(
        config_digest=canonical_digest(progress),
        bank_digest=population["geometry_bank_digest"],
        task_digest=population["task_bank_digest"],
        campaign_id=_CAMPAIGN_ID,
    )


def _partial_campaign_inputs(
    repo: Path, progress: Mapping[str, Any], inventory: Mapping[str, Any]
) -> CampaignInputs:
    integrated = _at(repo, _study(inventory, "V4.6"), "manifest.json")
    return CampaignInputs(
        config_digest=canonical_digest(progress),
        bank_digest=integrated["source_bank_digest"],
        task_digest=integrated["task_bank_digest"],
        campaign_id=_PARTIAL_CAMPAIGN_ID,
    )


def _report_sources(
    repo: Path,
    *,
    inventory: Mapping[str, Any],
    revision: str,
    execution_status: str = "ready_for_review",
    include_population: bool = True,
) -> dict[str, Any]:
    if not include_population and execution_status != "incomplete_execution":
        raise TradeSpaceCloseoutArtifactError(
            "deterministic-only sources require incomplete execution status"
        )
    declarations = trade_space_source_declarations(
        repo, inventory, include_population=include_population
    )
    catalog = build_v4_8_claim_source_catalog(inventory, declarations, repo_root=repo)
    verify_v4_8_claim_source_catalog(
        catalog,
        inventory=inventory,
        declarations=declarations,
        repo_root=repo,
    )
    if include_population:
        population = _study(inventory, "V4.7")
        refinement = _at(repo, population, "heldout_refinement.json")["payload"]
        confirmation = _at(repo, population, "confirmation.json")["payload"]
        refinement_rows = refinement["claim_sensitivity"]
    else:
        refinement = None
        confirmation = None
        refinement_rows = ()
    claims = build_trade_space_claim_ledger(
        inventory,
        catalog,
        refinement_rows=refinement_rows,
        source_declarations=declarations,
    )
    verify_v4_8_claim_ledger(claims, inventory=inventory, source_catalog=catalog)
    comparisons = load_integrated_trade_space(repo, inventory)
    rows = trade_space_report_rows(
        repo, inventory=inventory, catalog=catalog, claims=claims
    )
    examples = (
        trade_space_examples(
            repo, inventory=inventory, comparisons=comparisons, summary_rows=rows
        )
        if include_population
        else []
    )
    readout = build_trade_space_closeout_readout(
        rows,
        representative_examples=examples,
        source_identity={
            "renderer_source_revision": revision,
            "evidence_inventory_sha256": inventory["sha256"],
            "claim_ledger_sha256": claims["sha256"],
        },
        execution_status=execution_status,
    )
    return {
        "declarations": declarations,
        "catalog": catalog,
        "claims": claims,
        "readout": readout,
        "comparisons": comparisons,
        "joint_denominators": trade_space_denominators(comparisons),
        "confirmation": confirmation,
        "refinement": refinement,
    }


def _write_rows(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=".table-", delete=False
    ) as raw:
        pending = Path(raw.name)
        try:
            with gzip.GzipFile(fileobj=raw, filename="", mode="wb", mtime=0) as stream:
                for row in rows:
                    stream.write((strict_json(dict(row), indent=None) + "\n").encode())
            raw.flush()
            os.fsync(raw.fileno())
            os.link(pending, path, follow_symlinks=False)
        finally:
            pending.unlink()


def _file_inventory(
    root: Path, *, required: set[str], allow_manifest: bool = False
) -> list[dict[str, Any]]:
    if root.is_symlink() or root.resolve(strict=True) != root:
        raise TradeSpaceCloseoutArtifactError("review packet root is aliased")
    required_directories = {
        parent.as_posix() for name in required for parent in Path(name).parents
    } - {"."}
    output = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or path.resolve(strict=True) != path:
            raise TradeSpaceCloseoutArtifactError("review packet has an aliased member")
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            if relative not in required_directories:
                raise TradeSpaceCloseoutArtifactError(
                    f"unexpected review packet directory: {relative}"
                )
            continue
        if relative == "manifest.json" and allow_manifest:
            continue
        if not path.is_file():
            raise TradeSpaceCloseoutArtifactError(
                "review packet has an irregular member"
            )
        output.append(
            {
                "path": relative,
                "byte_count": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    paths = {str(row["path"]) for row in output}
    if paths != required:
        raise TradeSpaceCloseoutArtifactError(
            f"review packet topology changed: missing {sorted(required - paths)}, "
            f"unexpected {sorted(paths - required)}"
        )
    return output


def _environment() -> dict[str, Any]:
    return {
        "schema_version": _ENVIRONMENT_SCHEMA,
        "python": sys.version,
        "platform": platform.platform(),
        "packages": {
            package: importlib.metadata.version(package)
            for package in _ENVIRONMENT_PACKAGES
        },
        "scientific_figures": "matplotlib_svg",
        "optional_pdf_export": "omitted",
        "primary_population_ompl": "outside_frozen_primary_matrix",
    }


def _verify_environment(root: Path, expected_digest: str) -> None:
    environment = read_population_json(root / "environment.json")
    expected = _environment()
    descriptive = {"python", "platform", "packages"}
    packages = environment.get("packages")
    if (
        set(environment) != set(expected)
        or any(
            environment[key] != expected[key] for key in expected.keys() - descriptive
        )
        or not isinstance(packages, dict)
        or set(packages) != set(_ENVIRONMENT_PACKAGES)
        or any(
            not isinstance(value, str) or not value.strip()
            for value in packages.values()
        )
        or any(
            not isinstance(environment[key], str) or not environment[key].strip()
            for key in ("python", "platform")
        )
        or canonical_digest(environment) != expected_digest
    ):
        raise TradeSpaceCloseoutArtifactError(
            "review packet environment identity changed"
        )


def _render(
    output: Path,
    *,
    inventory: Mapping[str, Any],
    sources: Mapping[str, Any],
) -> None:
    from inequality_mechanisms.analysis.v4.trade_space_report import (
        render_trade_space_research_report,
        render_trade_space_review_handoff,
        render_trade_space_review_handoff_markdown,
    )

    figure_root = output / "figures"
    figure_root.mkdir()
    readout = sources["readout"]
    figures = {
        "effects": plot_trade_space_effect_estimates(
            readout, figure_root / "effects.svg"
        ),
        "coverage": plot_trade_space_coverage(readout, figure_root / "coverage.svg"),
    }
    cross = plot_integrated_trade_space_comparisons(sources["comparisons"], output)
    for relative, document in iter_trade_space_inspector_documents(cross):
        path = output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        publish_population_bytes(path, document.encode())
    numeric_path = "joined_comparisons.jsonl.gz"
    _write_rows(output / numeric_path, cross["records"])
    publish_population_json(
        output / "figures.json",
        {
            "primary": figures,
            "integrated": {
                key: value for key, value in cross.items() if key != "records"
            },
            "integrated_numeric_records": numeric_path,
        },
    )
    publish_population_bytes(
        output / "tradeoffs.html",
        render_integrated_trade_space_comparisons_document(
            cross, numeric_export_path=numeric_path
        ).encode(),
    )
    html = render_trade_space_closeout_html(
        readout,
        figures={
            "Paired effects": "figures/effects.svg",
            "Exact task coverage": "figures/coverage.svg",
        },
    )
    links = (
        '<nav><a href="RESEARCH_REPORT.md">Research report</a> · '
        '<a href="tradeoffs.html">Physical tradeoffs</a> · '
        '<a href="inspector/index.html">Inspect a task</a> · '
        '<a href="REVIEW_HANDOFF.md">Review handoff</a> · '
        '<a href="claims.json">Claim ledger</a> · '
        '<a href="evidence_inventory.json">Evidence inventory</a></nav>'
    )
    publish_population_bytes(
        output / "index.html", html.replace("<body>", f"<body>{links}", 1).encode()
    )
    handoff = render_trade_space_review_handoff(
        inventory=inventory,
        claim_ledger=sources["claims"],
        readout=readout,
        joint_denominators=sources["joint_denominators"],
        confirmation=sources["confirmation"],
        refinement=sources["refinement"],
    )
    publish_population_json(output / "review_handoff.json", handoff)
    publish_population_bytes(
        output / "REVIEW_HANDOFF.md",
        render_trade_space_review_handoff_markdown(handoff).encode(),
    )
    publish_population_bytes(
        output / "RESEARCH_REPORT.md",
        render_trade_space_research_report(
            inventory=inventory,
            claim_ledger=sources["claims"],
            readout=readout,
            joint_denominators=sources["joint_denominators"],
            confirmation=sources["confirmation"],
            refinement=sources["refinement"],
        ).encode(),
    )


def _write_packet(
    destination: Path,
    *,
    mission: Mapping[str, Any],
    progress: Mapping[str, Any],
    identity: ProductionIdentity,
    records: Sequence[Mapping[str, Any]],
    inventory: Mapping[str, Any],
    sources: Mapping[str, Any],
    scope: str,
    package: str = _CAMPAIGN_ID,
    package_status: str = "complete",
) -> dict[str, Any]:
    destination.mkdir()
    environment = _environment()
    identity_payload = asdict(identity)
    for filename, payload in (
        ("mission_at_freeze.json", mission),
        ("progress_at_freeze.json", progress),
        ("environment.json", environment),
        ("production_identity.json", identity_payload),
        ("verification_records.json", {"records": list(records)}),
        ("evidence_inventory.json", inventory),
        ("claim_source_declarations.json", {"declarations": sources["declarations"]}),
        ("claim_sources.json", sources["catalog"]),
        ("claims.json", sources["claims"]),
        ("readout.json", sources["readout"]),
        ("joint_denominators.json", {"records": sources["joint_denominators"]}),
    ):
        publish_population_json(destination / filename, payload)
    _write_rows(destination / "trade_space.jsonl.gz", sources["comparisons"])
    _render(destination, inventory=inventory, sources=sources)
    files = _file_inventory(
        destination,
        required=_PACKET_PATHS | trade_space_inspector_paths(sources["comparisons"]),
    )
    manifest = {
        "schema_version": _MANIFEST_SCHEMA,
        "package_status": package_status,
        "package": package,
        "mission_id": mission["mission_id"],
        "registered_root": REGISTERED_CLOSEOUT_ROOT
        if scope == "canonical_review"
        else None,
        "scope": scope,
        "source_git_revision": identity.source_revision,
        "production_identity": identity_payload,
        "environment_digest": canonical_digest(environment),
        "evidence_inventory_digest": inventory["inventory_digest"],
        "n_files": len(files),
        "files": files,
        "files_digest": inventory_digest(files),
        "owner_review": "pending",
    }
    publish_population_json(destination / "manifest.json", manifest)
    return {key: value for key, value in manifest.items() if key != "files"}


def _publish_packet(
    destination: Path,
    *,
    mission: Mapping[str, Any],
    progress: Mapping[str, Any],
    identity: ProductionIdentity,
    records: Sequence[Mapping[str, Any]],
    inventory: Mapping[str, Any],
    sources: Mapping[str, Any],
    scope: str,
    package: str = _CAMPAIGN_ID,
    package_status: str = "complete",
) -> dict[str, Any]:
    if (
        destination.parent.resolve(strict=True) != destination.parent
        or destination.exists()
        or destination.is_symlink()
    ):
        raise TradeSpaceCloseoutArtifactError(
            "review publication requires an unoccupied path"
        )
    with tempfile.TemporaryDirectory(
        dir=destination.parent, prefix=f".{destination.name}-"
    ) as directory:
        pending = Path(directory) / "packet"
        result = _write_packet(
            pending,
            mission=mission,
            progress=progress,
            identity=identity,
            records=records,
            inventory=inventory,
            sources=sources,
            scope=scope,
            package=package,
            package_status=package_status,
        )
        if destination.exists() or destination.is_symlink():
            raise TradeSpaceCloseoutArtifactError(
                "review publication path became occupied"
            )
        # A competing complete packet is nonempty, so rename cannot replace it.
        os.rename(pending, destination)
    return result


def generate_trade_space_closeout(
    repo: Path, *, preview_output: Path | None = None
) -> dict[str, Any]:
    """Build the registered review packet or a disjoint visual-audit preview."""
    preview = (
        None if preview_output is None else _fresh_disjoint_output(repo, preview_output)
    )
    mission, progress = read_trade_space_mission(repo)
    _required_predecessors(mission, progress)
    revision = _git(repo, "rev-parse", "HEAD").decode().strip()
    records, inventory = _inventory(repo, mission, progress, revision=revision)
    plan = preflight_fresh_generation(
        repo,
        registered_root=REGISTERED_CLOSEOUT_ROOT,
        inputs=_campaign_inputs(repo, progress, inventory),
    )
    if (
        plan.identity.source_revision != revision
        or plan.mission_id != mission["mission_id"]
    ):
        raise TradeSpaceCloseoutArtifactError("V4.8 source changed during input checks")
    sources = _report_sources(
        repo,
        inventory=inventory,
        revision=revision,
        execution_status="ready_for_review"
        if preview is None
        else "incomplete_execution",
    )
    return _publish_packet(
        plan.destination if preview is None else preview,
        mission=mission,
        progress=progress,
        identity=plan.identity,
        records=records,
        inventory=inventory,
        sources=sources,
        scope="canonical_review" if preview is None else "inspection_preview",
    )


def _clean_revision(repo: Path) -> str:
    revision = _git(repo, "rev-parse", "HEAD").decode().strip()
    status = _git(repo, "status", "--porcelain=v1", "--untracked-files=all").decode()
    if status:
        raise TradeSpaceCloseoutArtifactError(
            "partial review requires a clean committed source"
        )
    return revision


def generate_incomplete_trade_space_review(repo: Path, output: Path) -> dict[str, Any]:
    """Build one disjoint deterministic review after terminal-incomplete V4.7."""
    destination = _fresh_disjoint_output(repo, output)
    mission, progress = read_trade_space_mission(repo)
    revision = _clean_revision(repo)
    records, inventory = _partial_inventory(repo, mission, progress, revision=revision)
    inputs = _partial_campaign_inputs(repo, progress, inventory)
    identity = ProductionIdentity(source_revision=revision, **asdict(inputs))
    sources = _report_sources(
        repo,
        inventory=inventory,
        revision=revision,
        execution_status="incomplete_execution",
        include_population=False,
    )
    return _publish_packet(
        destination,
        mission=mission,
        progress=progress,
        identity=identity,
        records=records,
        inventory=inventory,
        sources=sources,
        scope=_PARTIAL_SCOPE,
        package=_PARTIAL_CAMPAIGN_ID,
        package_status="incomplete_execution",
    )


def _verified_packet(
    repo: Path,
) -> tuple[
    dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]
]:
    root = repo / REGISTERED_CLOSEOUT_ROOT
    manifest = read_population_json(root / "manifest.json")
    if (
        manifest["schema_version"] != _MANIFEST_SCHEMA
        or manifest["package"] != _CAMPAIGN_ID
        or manifest["registered_root"] != REGISTERED_CLOSEOUT_ROOT
        or manifest["scope"] != "canonical_review"
        or manifest["package_status"] != "complete"
        or manifest["owner_review"] != "pending"
    ):
        raise TradeSpaceCloseoutArtifactError("V4.8 manifest identity changed")
    revision = manifest["source_git_revision"]
    mission = read_population_json(root / "mission_at_freeze.json")
    progress = read_population_json(root / "progress_at_freeze.json")
    records = read_population_json(root / "verification_records.json")["records"]
    retained = read_population_json(root / "evidence_inventory.json")
    live_mission, live_progress = read_trade_space_mission(repo)
    if (
        mission != live_mission
        or manifest["mission_id"] != mission["mission_id"]
        or any(
            progress["stages"][profile.stage_id]
            != live_progress["stages"][profile.stage_id]
            for profile in prerequisite_profiles(mission)
        )
    ):
        raise TradeSpaceCloseoutArtifactError(
            "V4.8 verified prerequisite state changed"
        )
    _required_predecessors(mission, progress)
    if records != read_stage_verification_records(
        repo, mission=mission, progress=progress
    ):
        raise TradeSpaceCloseoutArtifactError(
            "prerequisite verification receipts changed"
        )
    verify_v4_8_evidence_inventory(
        retained,
        repo_root=repo,
        mission=mission,
        progress=progress,
        progress_snapshot_revision=revision,
        progress_source_path=PROGRESS_PATH.as_posix(),
        verification_records=records,
    )
    if retained["inventory_digest"] != manifest["evidence_inventory_digest"]:
        raise TradeSpaceCloseoutArtifactError(
            "V4.8 prerequisite inventory identity changed"
        )
    inputs = _campaign_inputs(repo, progress, retained)
    expected_identity = asdict(
        ProductionIdentity(source_revision=revision, **asdict(inputs))
    )
    if (
        manifest["production_identity"] != expected_identity
        or read_population_json(root / "production_identity.json") != expected_identity
    ):
        raise TradeSpaceCloseoutArtifactError(
            "review packet production identity changed"
        )
    _verify_environment(root, manifest["environment_digest"])
    sources = _report_sources(repo, inventory=retained, revision=revision)
    actual = _file_inventory(
        root,
        required=_PACKET_PATHS | trade_space_inspector_paths(sources["comparisons"]),
        allow_manifest=True,
    )
    if (
        manifest["n_files"] != len(actual)
        or manifest["files"] != actual
        or manifest["files_digest"] != inventory_digest(actual)
    ):
        raise TradeSpaceCloseoutArtifactError("V4.8 inventoried bytes changed")
    for filename, expected in (
        ("claim_source_declarations.json", {"declarations": sources["declarations"]}),
        ("claim_sources.json", sources["catalog"]),
        ("claims.json", sources["claims"]),
        ("readout.json", sources["readout"]),
        ("joint_denominators.json", {"records": sources["joint_denominators"]}),
    ):
        if read_population_json(root / filename) != expected:
            raise TradeSpaceCloseoutArtifactError(
                f"rebuilt review input changed: {filename}"
            )
    with gzip.open(root / "trade_space.jsonl.gz", "rt") as stream:
        for line, expected in zip(stream, sources["comparisons"], strict=True):
            if line != strict_json(expected, indent=None) + "\n":
                raise TradeSpaceCloseoutArtifactError(
                    "stored cross-column rows changed"
                )
    return manifest, mission, progress, retained, sources


def verify_trade_space_closeout(repo: Path) -> dict[str, Any]:
    """Verify the frozen predecessor state, full joins, estimates and claim ledger."""
    manifest, _, _, inventory, sources = _verified_packet(repo)
    verify_v4_8_claim_source_catalog(
        sources["catalog"],
        inventory=inventory,
        declarations=sources["declarations"],
        repo_root=repo,
    )
    retained = {record["path"]: record for record in manifest["files"]}
    with tempfile.TemporaryDirectory(prefix="v4-8-review-replay-") as directory:
        scratch = Path(directory).resolve()
        _render(scratch, inventory=inventory, sources=sources)
        rendered = _RENDERED_PATHS | trade_space_inspector_paths(sources["comparisons"])
        for entry in _file_inventory(scratch, required=rendered):
            if entry != retained[entry["path"]]:
                raise TradeSpaceCloseoutArtifactError(
                    f"re-rendered review file differs: {entry['path']}"
                )
    return {
        "status": "verified",
        "files_digest": manifest["files_digest"],
        "source_git_revision": manifest["source_git_revision"],
        "n_claims": len(sources["claims"]["claims"]),
        "n_cross_column_rows": len(sources["comparisons"]),
        "owner_review": "pending",
    }


def _existing_disjoint_review_root(repo: Path, root: Path) -> Path:
    repository = repo.resolve(strict=True)
    raw = Path(root).expanduser()
    if not raw.is_absolute() or raw.is_symlink():
        raise TradeSpaceCloseoutArtifactError(
            "partial review root must be an absolute non-aliased directory"
        )
    resolved = raw.resolve(strict=True)
    if raw != resolved or not resolved.is_dir():
        raise TradeSpaceCloseoutArtifactError(
            "partial review root must be an absolute non-aliased directory"
        )
    if (
        resolved == repository
        or repository in resolved.parents
        or resolved in repository.parents
    ):
        raise TradeSpaceCloseoutArtifactError(
            "partial review root must be disjoint from the repository"
        )
    return resolved


def verify_incomplete_trade_space_review(repo: Path, root: Path) -> dict[str, Any]:
    """Independently rebuild one disjoint terminal-incomplete review packet."""
    retained_root = _existing_disjoint_review_root(repo, root)
    manifest = read_population_json(retained_root / "manifest.json")
    if (
        set(manifest) != _MANIFEST_FIELDS
        or manifest.get("schema_version") != _MANIFEST_SCHEMA
        or manifest.get("package") != _PARTIAL_CAMPAIGN_ID
        or manifest.get("registered_root") is not None
        or manifest.get("scope") != _PARTIAL_SCOPE
        or manifest.get("package_status") != "incomplete_execution"
        or manifest.get("owner_review") != "pending"
    ):
        raise TradeSpaceCloseoutArtifactError(
            "partial review manifest identity changed"
        )
    revision = str(manifest.get("source_git_revision"))
    if _clean_revision(repo) != revision:
        raise TradeSpaceCloseoutArtifactError("partial review source revision changed")
    mission = read_population_json(retained_root / "mission_at_freeze.json")
    progress = read_population_json(retained_root / "progress_at_freeze.json")
    verification = read_population_json(retained_root / "verification_records.json")
    if set(verification) != {"records"} or not isinstance(
        verification["records"], list
    ):
        raise TradeSpaceCloseoutArtifactError(
            "partial review verification records changed"
        )
    records = verification["records"]
    inventory = read_population_json(retained_root / "evidence_inventory.json")
    live_mission, live_progress = read_trade_space_mission(repo)
    if (
        mission != live_mission
        or progress != live_progress
        or manifest.get("mission_id") != mission.get("mission_id")
    ):
        raise TradeSpaceCloseoutArtifactError(
            "partial review frozen mission or progress changed"
        )
    expected_records, expected_inventory = _partial_inventory(
        repo, mission, progress, revision=revision
    )
    if records != expected_records or inventory != expected_inventory:
        raise TradeSpaceCloseoutArtifactError(
            "partial review evidence inventory changed"
        )
    inputs = _partial_campaign_inputs(repo, progress, inventory)
    expected_identity = asdict(
        ProductionIdentity(source_revision=revision, **asdict(inputs))
    )
    if (
        manifest.get("production_identity") != expected_identity
        or read_population_json(retained_root / "production_identity.json")
        != expected_identity
        or manifest.get("evidence_inventory_digest") != inventory["inventory_digest"]
    ):
        raise TradeSpaceCloseoutArtifactError(
            "partial review production identity changed"
        )
    _verify_environment(retained_root, str(manifest.get("environment_digest")))
    sources = _report_sources(
        repo,
        inventory=inventory,
        revision=revision,
        execution_status="incomplete_execution",
        include_population=False,
    )
    actual = _file_inventory(
        retained_root,
        required=_PACKET_PATHS | trade_space_inspector_paths(sources["comparisons"]),
        allow_manifest=True,
    )
    if (
        manifest.get("n_files") != len(actual)
        or manifest.get("files") != actual
        or manifest.get("files_digest") != inventory_digest(actual)
    ):
        raise TradeSpaceCloseoutArtifactError(
            "partial review inventoried bytes changed"
        )
    for filename, expected in (
        ("claim_source_declarations.json", {"declarations": sources["declarations"]}),
        ("claim_sources.json", sources["catalog"]),
        ("claims.json", sources["claims"]),
        ("readout.json", sources["readout"]),
        ("joint_denominators.json", {"records": sources["joint_denominators"]}),
    ):
        if read_population_json(retained_root / filename) != expected:
            raise TradeSpaceCloseoutArtifactError(
                f"rebuilt partial review input changed: {filename}"
            )
    try:
        with gzip.open(retained_root / "trade_space.jsonl.gz", "rt") as stream:
            for line, expected in zip(stream, sources["comparisons"], strict=True):
                if line != strict_json(expected, indent=None) + "\n":
                    raise TradeSpaceCloseoutArtifactError(
                        "stored partial cross-column rows changed"
                    )
    except (OSError, ValueError) as exc:
        raise TradeSpaceCloseoutArtifactError(
            "stored partial cross-column rows changed"
        ) from exc
    retained = {record["path"]: record for record in actual}
    with tempfile.TemporaryDirectory(prefix="v4-8-partial-replay-") as directory:
        scratch = Path(directory).resolve()
        _render(scratch, inventory=inventory, sources=sources)
        rendered = _RENDERED_PATHS | trade_space_inspector_paths(sources["comparisons"])
        for entry in _file_inventory(scratch, required=rendered):
            if entry != retained[entry["path"]]:
                raise TradeSpaceCloseoutArtifactError(
                    f"re-rendered partial review file differs: {entry['path']}"
                )
    return {
        "status": "verified_incomplete_review",
        "files_digest": manifest["files_digest"],
        "source_git_revision": revision,
        "n_claims": len(sources["claims"]["claims"]),
        "n_cross_column_rows": len(sources["comparisons"]),
        "ready_for_owner_review": False,
    }


def regenerate_retained_trade_space(repo: Path, output: Path) -> dict[str, Any]:
    """Rebuild only the derived report in a new isolated directory."""
    destination = _fresh_disjoint_output(repo, output)
    manifest, mission, progress, inventory, sources = _verified_packet(repo)
    records = read_population_json(
        repo / REGISTERED_CLOSEOUT_ROOT / "verification_records.json"
    )["records"]
    return _publish_packet(
        destination,
        mission=mission,
        progress=progress,
        identity=ProductionIdentity(**manifest["production_identity"]),
        records=records,
        inventory=inventory,
        sources=sources,
        scope="isolated_derived_view",
    )
