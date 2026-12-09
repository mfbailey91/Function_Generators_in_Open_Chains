"""Guards, config, and independent verification for the V4.4 velocity atlas.

The smoke package remains frozen. Atlas writers may only create
``results/v4_review/v4_4_intrinsic_velocity_atlas/`` from a clean source into
an empty root. Per-row algebra reuses ``verify_velocity_record``.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import subprocess
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.audits.v4_2b_artifact import expected_case_ids
from inequality_mechanisms.audits.v4_4_artifact import (
    DIRECTIONS,
    POLICIES,
    RATE_POLICIES,
    V4_4ArtifactError,
    V4_4DirtySourceError,
    VelocityAggregateAccumulator,
    inventory_digest,
    read_json_text,
    sha256,
    strict_json,
    verify_velocity_record,
)
from inequality_mechanisms.audits.v4_artifact_guard import (
    git_rev_parse_head,
    git_status_porcelain,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench import (
    assert_v4_2b_source_lock,
    iter_retained_atlas_rows,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
    FROZEN_V4_2B_N_GEOMETRY_ROWS,
    FROZEN_V4_2B_N_ROWS_PER_ARM,
    SourceLock,
)

CANONICAL_REPO_ROOT = Path(__file__).resolve().parents[3]
REPO_ROOT = CANONICAL_REPO_ROOT

SMOKE_PACKAGE = "v4_4_velocity_ik_smoke"
SMOKE_OUTPUT_REL = Path("results/v4_review") / SMOKE_PACKAGE
ATLAS_PACKAGE = "v4_4_intrinsic_velocity_atlas"
ATLAS_OUTPUT_REL = Path("results/v4_review") / ATLAS_PACKAGE
DEFAULT_ATLAS_CONFIG_REL = Path("configs/v4/intrinsic_velocity_atlas_v1.json")
ATLAS_CONFIG_SCHEMA = "v4.4.intrinsic_velocity.atlas.config.v1"
ATLAS_ROW_SCHEMA = "v4.4.intrinsic_velocity.row.v1"
ATLAS_MANIFEST_SCHEMA = "v4.4.intrinsic_velocity.atlas.manifest.v1"
CORRECTIVE_ATLAS_PACKAGE = "v4_4_velocity_atlas_corrective"
CORRECTIVE_ATLAS_OUTPUT_REL = Path("results/v4_review") / CORRECTIVE_ATLAS_PACKAGE
CORRECTIVE_ATLAS_CONFIG_SCHEMA = "v4.4.intrinsic_velocity.atlas.corrective.config.v1"
CORRECTIVE_ATLAS_MANIFEST_SCHEMA = (
    "v4.4.intrinsic_velocity.atlas.corrective.manifest.v1"
)
INSPECTOR_SCHEMA_V2 = "v4.4.velocity_atlas.inspector.v2"
INSPECTOR_PROFILE_V2 = "full_three_arm_directional_ik.v1"
INSPECTOR_SHARD_SCHEMA_V1 = "v4.4.velocity_atlas.inspector_shard.v1"
INSPECTOR_SHARDED_PROFILE_V1 = "full_three_arm_directional_ik_sharded.v1"
INSPECTOR_INDEX_SCHEMA_V1 = "v4.4.velocity_atlas.inspector_index.v1"
INSPECTOR_GRID_I_BLOCK_WIDTH = 3
INSPECTOR_SHARDS_PER_CASE = 11
INSPECTOR_ROWS_PER_SHARD = 297
INSPECTOR_SAMPLES_PER_SHARD = 99
INSPECTOR_IK_REQUESTS_PER_SHARD = 7_128
INSPECTOR_MAX_SHARD_BYTES = 20_000_000
INSPECTOR_MAX_PACKAGE_FILE_BYTES = 90_000_000
LEGACY_ATLAS_MAX_PACKAGE_FILE_BYTES = 200_000_000
ATLAS_MAX_JSONL_RECORD_BYTES = 1_000_000
ATLAS_MAX_METADATA_BYTES = 5_000_000
ATLAS_HASH_CHUNK_BYTES = 1_048_576
ATLAS_MAX_PACKAGE_ENTRIES = 2_000
FROZEN_HISTORICAL_ATLAS_REVISION = "e03aba327c6c518e809bcf4f396c7d78945aba50"
FROZEN_HISTORICAL_ATLAS_FILES_DIGEST = (
    "2afeea5bd941a639ba3cbd38ac5b03c3d10138ccf67f64a9022c337e1c50abea"
)
ATLAS_CASE_IDS = expected_case_ids()
GRID_SHAPE = (33, 33)
PRIMARY_MECHANISM_PAIR = ("fourbar", "span_matched_gearbox")
ATLAS_FIGURES = (
    "scalar",
    "identity_scalar",
    "status",
    *DIRECTIONS,
    *(f"{name}_diagnostic" for name in DIRECTIONS),
    "polygons",
    "true_scale_detail",
    "delta",
    "ratio",
)
ROOT_FILES = frozenset(
    {
        "README.md",
        "config.json",
        "source_lock.json",
        "schema.json",
        "coverage.json",
        "validation.json",
        "aggregate.json",
        "cases.json",
        "assets/atlas.css",
        "assets/atlas.js",
        "index.html",
    }
)


def _read_bounded_bytes(path: Path, *, max_bytes: int, label: str) -> bytes:
    """Read one package member without trusting a racy size precheck."""
    try:
        declared_size = path.stat().st_size
    except OSError as exc:
        raise V4_4ArtifactError(f"unable to stat {label}") from exc
    if declared_size > max_bytes:
        raise V4_4ArtifactError(f"{label} exceeds {max_bytes}-byte ceiling")
    try:
        with path.open("rb") as stream:
            payload = stream.read(max_bytes + 1)
    except OSError as exc:
        raise V4_4ArtifactError(f"unable to read {label}") from exc
    if len(payload) > max_bytes:
        raise V4_4ArtifactError(f"{label} exceeds {max_bytes}-byte ceiling")
    if len(payload) != declared_size:
        raise V4_4ArtifactError(f"{label} changed while it was being verified")
    return payload


def _read_bounded_text(path: Path, *, max_bytes: int, label: str) -> str:
    try:
        return _read_bounded_bytes(path, max_bytes=max_bytes, label=label).decode(
            "utf-8"
        )
    except UnicodeDecodeError as exc:
        raise V4_4ArtifactError(f"{label} is not valid UTF-8") from exc


def _read_bounded_json(
    path: Path, *, max_bytes: int = ATLAS_MAX_METADATA_BYTES, label: str
) -> Any:
    return read_json_text(_read_bounded_text(path, max_bytes=max_bytes, label=label))


def _streaming_file_record(
    path: Path, *, rel: str, max_bytes: int | None
) -> dict[str, Any]:
    """Hash a member in fixed-size chunks, enforcing any profile byte ceiling."""
    try:
        declared_size = path.stat().st_size
    except OSError as exc:
        raise V4_4ArtifactError(f"unable to stat atlas package member {rel}") from exc
    if max_bytes is not None and declared_size > max_bytes:
        raise V4_4ArtifactError(
            f"atlas package member {rel} exceeds {max_bytes}-byte ceiling"
        )
    digest = hashlib.sha256()
    observed_size = 0
    try:
        with path.open("rb") as stream:
            while chunk := stream.read(ATLAS_HASH_CHUNK_BYTES):
                observed_size += len(chunk)
                if max_bytes is not None and observed_size > max_bytes:
                    raise V4_4ArtifactError(
                        f"atlas package member {rel} exceeds {max_bytes}-byte ceiling"
                    )
                digest.update(chunk)
    except OSError as exc:
        raise V4_4ArtifactError(f"unable to hash atlas package member {rel}") from exc
    if observed_size != declared_size:
        raise V4_4ArtifactError(
            f"atlas package member {rel} changed while it was being verified"
        )
    return {"path": rel, "sha256": digest.hexdigest(), "byte_count": observed_size}


def _corrective_inspector_transport_contract() -> dict[str, Any]:
    return {
        "index_schema_version": INSPECTOR_INDEX_SCHEMA_V1,
        "page_schema_version": INSPECTOR_SHARD_SCHEMA_V1,
        "projection_profile": INSPECTOR_SHARDED_PROFILE_V1,
        "shard_axis": "grid_i_block",
        "grid_i_block_width": INSPECTOR_GRID_I_BLOCK_WIDTH,
        "grid_shape": [33, 33],
        "expected_shards_per_case": INSPECTOR_SHARDS_PER_CASE,
        "expected_rows_per_shard": INSPECTOR_ROWS_PER_SHARD,
        "expected_physical_samples_per_shard": INSPECTOR_SAMPLES_PER_SHARD,
        "expected_ik_requests_per_shard": INSPECTOR_IK_REQUESTS_PER_SHARD,
        "max_shard_bytes": INSPECTOR_MAX_SHARD_BYTES,
        "max_package_file_bytes": INSPECTOR_MAX_PACKAGE_FILE_BYTES,
        "html_transport": "catalog_links_to_bounded_inline_shard_pages",
        "external_transport": "deterministic_gzip_json",
        "shards": [
            {
                "shard_id": f"i_{start:02d}_{start + 2:02d}",
                "grid_i_start": start,
                "grid_i_end": start + 2,
                "data_path": f"inspector/shards/i_{start:02d}_{start + 2:02d}.json.gz",
                "html_path": f"inspector/shards/i_{start:02d}_{start + 2:02d}.html",
            }
            for start in range(0, 33, INSPECTOR_GRID_I_BLOCK_WIDTH)
        ],
    }


_INSPECTOR_CAPABILITY_FIELDS_V2 = (
    "status",
    "rank",
    "isotropic_speed",
    "directions",
    "direction_status",
    "directional_support",
    "directional_ray_speed",
    "rate_limits",
    "velocity_corners",
)
_INSPECTOR_RESULT_FIELDS_V2 = (
    "solver_status",
    "physical_status",
    "command_status",
    "requested_rates",
    "commanded_rates",
    "requested_achieved_velocity",
    "achieved_velocity",
    "requested_residual",
    "requested_residual_norm",
    "residual",
    "residual_norm",
    "applied_scale",
    "utilization_requested",
    "utilization_commanded",
    "requested_peak_utilization",
    "commanded_peak_utilization",
    "requested_feasible",
    "commanded_feasible",
    "damping",
)


def default_velocity_atlas_config() -> dict[str, Any]:
    """Fixed full-corpus atlas contract; scientific knobs match the smoke."""
    return {
        "schema_version": ATLAS_CONFIG_SCHEMA,
        "package": ATLAS_PACKAGE,
        "output_dir": ATLAS_OUTPUT_REL.as_posix(),
        "source": SourceLock().model_dump(mode="json"),
        "selection": {
            "mode": "full_corpus",
            "grid": list(GRID_SHAPE),
            "mechanisms": list(FROZEN_MECHANISM_IDS),
        },
        "rate_limits": [1.0, 1.0],
        "rate_units": "normalized_actuator_coordinate_rate",
        "velocity_units": "length_per_normalized_time",
        "actuator_weight": [[1.0, 0.0], [0.0, 1.0]],
        "directions": list(DIRECTIONS),
        "target_speed": 1.0,
        "ik_policies": list(POLICIES),
        "rate_policies": list(RATE_POLICIES),
        "damping": 0.05,
        "no_inference_statement": (
            "Full intrinsic velocity and differential IK atlas on frozen V4.2B "
            "snapshots. Unit actuator rates are a comparison convention, not motor "
            "ratings. No trajectory, tracking, dynamics, or application claims."
        ),
    }


def load_velocity_atlas_config(path: Path | None = None) -> dict[str, Any]:
    """Require an exact match to the frozen atlas contract."""
    source = (
        CANONICAL_REPO_ROOT / DEFAULT_ATLAS_CONFIG_REL if path is None else Path(path)
    )
    payload = _read_bounded_json(source, label="V4.4 atlas config")
    expected = default_velocity_atlas_config()
    if strict_json(payload) != strict_json(expected):
        raise V4_4ArtifactError("V4.4 atlas config must match the frozen contract")
    return expected


def allowed_velocity_atlas_output_root() -> Path:
    return REPO_ROOT.resolve() / ATLAS_OUTPUT_REL


def canonical_v4_4_smoke_root() -> Path:
    return CANONICAL_REPO_ROOT.resolve() / SMOKE_OUTPUT_REL


def canonical_v4_4_atlas_root() -> Path:
    return CANONICAL_REPO_ROOT.resolve() / ATLAS_OUTPUT_REL


def preflight_velocity_atlas(path: Path | None = None) -> tuple[Path, str]:
    """Refuse smoke/frozen aliases, occupied atlas roots, and dirty source."""
    repo = REPO_ROOT.resolve()
    canonical = CANONICAL_REPO_ROOT.resolve()
    if repo != canonical and (canonical in repo.parents or repo in canonical.parents):
        raise V4_4ArtifactError(
            "V4.4 atlas test roots must be isolated from the canonical tree"
        )
    smoke = repo / SMOKE_OUTPUT_REL
    allowed = repo / ATLAS_OUTPUT_REL
    candidate = allowed if path is None else Path(path).expanduser().absolute()
    if candidate == smoke or smoke in candidate.parents or candidate in smoke.parents:
        raise V4_4ArtifactError(
            f"Refusing to write into frozen V4.4 smoke evidence at {candidate}"
        )
    real_smoke = canonical_v4_4_smoke_root()
    if candidate == real_smoke or real_smoke in candidate.parents:
        raise V4_4ArtifactError(
            f"Refusing to write into frozen V4.4 smoke evidence at {candidate}"
        )
    if candidate != allowed or candidate.resolve() != allowed:
        raise V4_4ArtifactError(
            f"V4.4 atlas may write only the exact fresh root {allowed}"
        )
    for part in (candidate, *candidate.parents):
        if part == repo:
            break
        if part.is_symlink():
            raise V4_4ArtifactError("V4.4 atlas output paths may not contain symlinks")
    if candidate.exists() and (not candidate.is_dir() or any(candidate.iterdir())):
        raise V4_4ArtifactError(f"Refusing nonempty V4.4 atlas output root {candidate}")
    status = git_status_porcelain()
    if status.strip():
        raise V4_4DirtySourceError(
            "V4.4 atlas generation requires a clean committed source tree before mkdir"
        )
    revision = git_rev_parse_head()
    if len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
        raise V4_4DirtySourceError(
            "V4.4 atlas source HEAD must be a full hexadecimal revision"
        )
    return candidate, revision


def case_velocity_rel(case_id: str) -> str:
    return f"cases/{case_id}/velocity_samples.jsonl.gz"


def iter_case_rows(path: Path) -> Iterator[dict[str, Any]]:
    """Yield bounded decompressed JSONL records from one case shard."""
    try:
        with gzip.open(path, "rb") as stream:
            while True:
                raw_line = stream.readline(ATLAS_MAX_JSONL_RECORD_BYTES + 1)
                if not raw_line:
                    break
                if len(raw_line) > ATLAS_MAX_JSONL_RECORD_BYTES:
                    raise V4_4ArtifactError(
                        "atlas JSONL record exceeds decompressed byte ceiling"
                    )
                if not raw_line.endswith(b"\n"):
                    raise V4_4ArtifactError(
                        "atlas JSONL record must end with a newline"
                    )
                if not raw_line.strip():
                    raise V4_4ArtifactError("atlas JSONL may not contain blank records")
                try:
                    line = raw_line.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise V4_4ArtifactError(
                        "atlas JSONL record is not valid UTF-8"
                    ) from exc
                payload = read_json_text(line)
                if not isinstance(payload, dict):
                    raise V4_4ArtifactError("atlas JSONL record must be an object")
                yield payload
    except (EOFError, OSError) as exc:
        raise V4_4ArtifactError("invalid atlas case gzip") from exc


def primary_eligible(capability: Mapping[str, Any]) -> bool:
    return capability.get("status") == "regular"


def _strict_grid_index(value: Any, *, label: str) -> tuple[int, int]:
    """Return a JSON grid identity, rejecting bools and numeric coercion."""
    if not isinstance(value, list) or len(value) != 2:
        raise V4_4ArtifactError(f"{label} must be a two-item JSON integer array")
    coordinates: list[int] = []
    for axis, raw in enumerate(value):
        if type(raw) is not int:
            raise V4_4ArtifactError(
                f"{label}[{axis}] must be an integer (booleans are forbidden)"
            )
        if raw < 0 or raw >= GRID_SHAPE[axis]:
            raise V4_4ArtifactError(
                f"{label}[{axis}]={raw} is outside [0, {GRID_SHAPE[axis]})"
            )
        coordinates.append(raw)
    return coordinates[0], coordinates[1]


def _pop_joined_source_row(
    row: Mapping[str, Any],
    source_rows: dict[tuple[str, str], tuple[Any, Any]],
) -> tuple[tuple[int, int], str, str]:
    """Consume the one exact frozen-source identity joined to an atlas row."""
    grid = _strict_grid_index(row.get("grid_index"), label="atlas grid_index")
    q_sample_id = row.get("q_sample_id")
    mechanism_id = row.get("mechanism_id")
    if not isinstance(q_sample_id, str) or not isinstance(mechanism_id, str):
        raise V4_4ArtifactError("invalid atlas source identity fields")
    identity_key = (q_sample_id, mechanism_id)
    source = source_rows.pop(identity_key, None)
    if source is None:
        raise V4_4ArtifactError("duplicate or unknown atlas source identity")
    identity, atlas_row = source
    if grid != tuple(identity.grid_index):
        raise V4_4ArtifactError("grid_index mismatch for joined frozen source identity")
    if row.get("source_relpath") != identity.source_relpath:
        raise V4_4ArtifactError("source_relpath mismatch")
    if row.get("mechanism_pair_id") != identity.mechanism_pair_id:
        raise V4_4ArtifactError("mechanism_pair_id mismatch")
    if row.get("source_config_digest") != identity.config_digest:
        raise V4_4ArtifactError("source_config_digest mismatch")
    if row.get("source_revision") != identity.source_revision:
        raise V4_4ArtifactError("source_revision mismatch")
    if row.get("source_snapshot") != atlas_row.to_dict()["snapshot"]:
        raise V4_4ArtifactError("frozen snapshot mismatch")
    return grid, q_sample_id, mechanism_id


def _project_fields(
    payload: Mapping[str, Any], fields: Sequence[str], *, label: str
) -> dict[str, Any]:
    projected: dict[str, Any] = {}
    for field in fields:
        if field not in payload:
            raise V4_4ArtifactError(f"canonical {label} is missing {field!r}")
        projected[field] = payload[field]
    return projected


def _legacy_positive_x_requests(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    compact: list[dict[str, Any]] = []
    for request in row["ik_requests"]:
        if request["direction"] != "positive_x":
            continue
        result = request["result"]
        compact.append(
            {
                "policy": request["policy"],
                "rate_policy": request["rate_policy"],
                "status": request["status"],
                "failure_code": request["failure_code"],
                "requested_peak": (
                    None if result is None else result["requested_peak_utilization"]
                ),
                "commanded_peak": (
                    None if result is None else result["commanded_peak_utilization"]
                ),
                "residual_norm": None if result is None else result["residual_norm"],
            }
        )
    return compact


def _legacy_inspector_projection(
    case_id: str, rows: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    """Independently reconstruct the exact pinned historical projection."""
    projected_rows: list[dict[str, Any]] = []
    for row in rows:
        capability = row["capability"]
        projected_rows.append(
            {
                "q_sample_id": row["q_sample_id"],
                "grid_index": row["grid_index"],
                "mechanism_id": row["mechanism_id"],
                "primary_eligible": row["primary_eligible"],
                "capability": _project_fields(
                    capability,
                    (
                        "status",
                        "isotropic_speed",
                        "directions",
                        "directional_support",
                        "directional_ray_speed",
                        "velocity_corners",
                    ),
                    label="legacy inspector capability",
                ),
                "ik_positive_x": _legacy_positive_x_requests(row),
            }
        )
    return {"case_id": case_id, "rows": projected_rows}


def _inspector_projection_v2(
    case_id: str, rows: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    """Derive the full inspector contract only from canonical scientific rows."""
    projected_rows: list[dict[str, Any]] = []
    for row in rows:
        requests: list[dict[str, Any]] = []
        for request in row["ik_requests"]:
            result = request["result"]
            requests.append(
                {
                    "direction": request["direction"],
                    "policy": request["policy"],
                    "rate_policy": request["rate_policy"],
                    "status": request["status"],
                    "failure_code": request["failure_code"],
                    "failure_detail": request["failure_detail"],
                    "target_velocity": request["target_velocity"],
                    "result": (
                        None
                        if result is None
                        else _project_fields(
                            result,
                            _INSPECTOR_RESULT_FIELDS_V2,
                            label="inspector IK result",
                        )
                    ),
                }
            )
        projected_rows.append(
            {
                "q_sample_id": row["q_sample_id"],
                "grid_index": row["grid_index"],
                "mechanism_id": row["mechanism_id"],
                "primary_eligible": row["primary_eligible"],
                "capability": _project_fields(
                    row["capability"],
                    _INSPECTOR_CAPABILITY_FIELDS_V2,
                    label="inspector capability",
                ),
                "ik_requests": requests,
                # Transitional mirror for frozen readers. The v2 UI consumes
                # ``ik_requests`` and never treats this compact list as complete.
                "ik_positive_x": _legacy_positive_x_requests(row),
            }
        )
    return {
        "schema_version": INSPECTOR_SCHEMA_V2,
        "projection_profile": INSPECTOR_PROFILE_V2,
        "case_id": case_id,
        "mechanism_ids": list(FROZEN_MECHANISM_IDS),
        "directions": list(DIRECTIONS),
        "ik_policies": list(POLICIES),
        "rate_policies": list(RATE_POLICIES),
        "units": {
            "velocity": "length_per_normalized_time",
            "actuator_rate": "normalized_actuator_coordinate_rate",
        },
        "rows": projected_rows,
    }


def _inspector_projection_sharded_v1(
    case_id: str, rows: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    payload = _inspector_projection_v2(case_id, rows)
    payload["schema_version"] = INSPECTOR_SHARD_SCHEMA_V1
    payload["projection_profile"] = INSPECTOR_SHARDED_PROFILE_V1
    payload["rows"].sort(
        key=lambda row: (
            int(row["grid_index"][0]),
            int(row["grid_index"][1]),
            FROZEN_MECHANISM_IDS.index(str(row["mechanism_id"])),
        )
    )
    for row in payload["rows"]:
        row.pop("ik_positive_x")
    return payload


class _AtlasDataHTMLParser(HTMLParser):
    """Extract exactly one application/json script with id ``atlas-data``."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._active = False
        self._found = False
        self._closed = False
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "script":
            return
        attributes = dict(attrs)
        if attributes.get("id") != "atlas-data":
            return
        if self._found:
            raise V4_4ArtifactError("case HTML contains duplicate atlas-data scripts")
        if attributes.get("type") != "application/json":
            raise V4_4ArtifactError("atlas-data script must use application/json")
        self._found = True
        self._active = True

    def handle_endtag(self, tag: str) -> None:
        if self._active and tag.lower() == "script":
            self._active = False
            self._closed = True

    def handle_data(self, data: str) -> None:
        if self._active:
            self._chunks.append(data)

    def payload(self) -> dict[str, Any]:
        if not self._found or not self._closed or self._active:
            raise V4_4ArtifactError("case HTML is missing a complete atlas-data script")
        payload = read_json_text("".join(self._chunks))
        if not isinstance(payload, dict):
            raise V4_4ArtifactError("inline atlas-data must be a JSON object")
        return payload


def _inline_inspector_payload(
    path: Path,
    *,
    max_bytes: int = LEGACY_ATLAS_MAX_PACKAGE_FILE_BYTES,
    text: str | None = None,
) -> dict[str, Any]:
    parser = _AtlasDataHTMLParser()
    parser.feed(
        _read_bounded_text(path, max_bytes=max_bytes, label="inspector HTML")
        if text is None
        else text
    )
    parser.close()
    return parser.payload()


def _inspector_rows_by_identity(
    payload: Mapping[str, Any], *, label: str
) -> dict[tuple[str, str], Mapping[str, Any]]:
    raw_rows = payload.get("rows")
    if not isinstance(raw_rows, list) or not raw_rows:
        raise V4_4ArtifactError(f"{label} inspector rows must be a nonempty array")
    indexed: dict[tuple[str, str], Mapping[str, Any]] = {}
    for position, row in enumerate(raw_rows):
        if not isinstance(row, dict):
            raise V4_4ArtifactError(
                f"{label} inspector row {position} must be an object"
            )
        sample = row.get("q_sample_id")
        mechanism = row.get("mechanism_id")
        if not isinstance(sample, str) or not isinstance(mechanism, str):
            raise V4_4ArtifactError(
                f"{label} inspector row {position} has invalid identity fields"
            )
        _strict_grid_index(row.get("grid_index"), label=f"{label} grid_index")
        key = (sample, mechanism)
        if key in indexed:
            raise V4_4ArtifactError(f"duplicate {label} inspector row identity {key}")
        indexed[key] = row
    return indexed


def _request_map(
    requests: Any, *, fields: tuple[str, ...], label: str
) -> dict[tuple[str, ...], Mapping[str, Any]]:
    if not isinstance(requests, list):
        raise V4_4ArtifactError(f"{label} must be an array")
    indexed: dict[tuple[str, ...], Mapping[str, Any]] = {}
    for position, request in enumerate(requests):
        if not isinstance(request, dict):
            raise V4_4ArtifactError(f"{label}[{position}] must be an object")
        key_values = tuple(request.get(field) for field in fields)
        if not all(isinstance(value, str) for value in key_values):
            raise V4_4ArtifactError(
                f"{label}[{position}] has an invalid request identity"
            )
        key = tuple(str(value) for value in key_values)
        if key in indexed:
            raise V4_4ArtifactError(f"duplicate {label} request identity {key}")
        indexed[key] = request
    return indexed


def _assert_json_equal(actual: Any, expected: Any, *, label: str) -> None:
    if strict_json(actual, indent=None) != strict_json(expected, indent=None):
        raise V4_4ArtifactError(f"{label} disagrees with canonical atlas rows")


def _verify_request_maps(
    actual: Mapping[tuple[str, ...], Mapping[str, Any]],
    expected: Mapping[tuple[str, ...], Mapping[str, Any]],
    *,
    label: str,
) -> None:
    if set(actual) != set(expected):
        raise V4_4ArtifactError(f"{label} request coverage mismatch")
    ordered_keys = sorted(expected)
    _assert_json_equal(
        [actual[key] for key in ordered_keys],
        [expected[key] for key in ordered_keys],
        label=label,
    )


def _verify_inspector_payload(
    actual: Mapping[str, Any],
    expected: Mapping[str, Any],
    *,
    label: str,
    legacy: bool,
    sharded: bool = False,
) -> None:
    expected_root_keys = set(expected) - {"rows"}
    if set(actual) != set(expected):
        raise V4_4ArtifactError(f"{label} inspector root fields disagree with profile")
    _assert_json_equal(
        {key: actual[key] for key in expected_root_keys},
        {key: expected[key] for key in expected_root_keys},
        label=f"{label} inspector metadata",
    )
    actual_rows = _inspector_rows_by_identity(actual, label=label)
    expected_rows = _inspector_rows_by_identity(expected, label="canonical")
    if set(actual_rows) != set(expected_rows):
        raise V4_4ArtifactError(f"{label} inspector row coverage mismatch")
    for key, expected_row in expected_rows.items():
        actual_row = actual_rows[key]
        if set(actual_row) != set(expected_row):
            raise V4_4ArtifactError(
                f"{label} inspector row fields disagree for identity {key}"
            )
        list_fields = (
            ("ik_requests",)
            if sharded
            else ("ik_positive_x",)
            if legacy
            else ("ik_requests", "ik_positive_x")
        )
        _assert_json_equal(
            {
                name: value
                for name, value in actual_row.items()
                if name not in list_fields
            },
            {
                name: value
                for name, value in expected_row.items()
                if name not in list_fields
            },
            label=f"{label} inspector row {key}",
        )
        if not sharded:
            actual_legacy = _request_map(
                actual_row["ik_positive_x"],
                fields=("policy", "rate_policy"),
                label=f"{label} ik_positive_x {key}",
            )
            expected_legacy = _request_map(
                expected_row["ik_positive_x"],
                fields=("policy", "rate_policy"),
                label=f"canonical ik_positive_x {key}",
            )
            _verify_request_maps(
                actual_legacy,
                expected_legacy,
                label=f"{label} ik_positive_x {key}",
            )
        if not legacy:
            actual_requests = _request_map(
                actual_row["ik_requests"],
                fields=("direction", "policy", "rate_policy"),
                label=f"{label} ik_requests {key}",
            )
            expected_requests = _request_map(
                expected_row["ik_requests"],
                fields=("direction", "policy", "rate_policy"),
                label=f"canonical ik_requests {key}",
            )
            _verify_request_maps(
                actual_requests, expected_requests, label=f"{label} ik_requests {key}"
            )


def _verify_case_inspectors(
    package_root: Path,
    *,
    case_id: str,
    rows: Iterable[Mapping[str, Any]],
    legacy: bool,
) -> None:
    case_dir = package_root / "cases" / case_id
    expected = (
        _legacy_inspector_projection(case_id, rows)
        if legacy
        else _inspector_projection_v2(case_id, rows)
    )
    external = _read_bounded_json(
        case_dir / "inspector.json",
        max_bytes=LEGACY_ATLAS_MAX_PACKAGE_FILE_BYTES,
        label="external inspector JSON",
    )
    if not isinstance(external, dict):
        raise V4_4ArtifactError("external inspector must be a JSON object")
    _verify_inspector_payload(external, expected, label="external", legacy=legacy)
    del external
    inline = _inline_inspector_payload(case_dir / "index.html")
    _verify_inspector_payload(inline, expected, label="inline", legacy=legacy)


def _read_exact_gzip_inspector(
    path: Path,
    expected: Mapping[str, Any],
    *,
    raw_data: bytes | None = None,
) -> Mapping[str, Any]:
    """Require the exact deterministic gzip bytes for the canonical payload."""
    expected_bytes = (strict_json(expected) + "\n").encode("utf-8")
    canonical_stream = io.BytesIO()
    with gzip.GzipFile(
        filename="", fileobj=canonical_stream, mode="wb", mtime=0
    ) as stream:
        stream.write(expected_bytes)
    canonical_gzip = canonical_stream.getvalue()
    observed_raw = (
        _read_bounded_bytes(
            path,
            max_bytes=INSPECTOR_MAX_SHARD_BYTES,
            label="corrective inspector gzip",
        )
        if raw_data is None
        else raw_data
    )
    if observed_raw != canonical_gzip:
        raise V4_4ArtifactError(
            "corrective inspector differs from deterministic canonical gzip"
        )
    try:
        with gzip.open(path, "rb") as stream:
            observed = stream.read(len(expected_bytes) + 1)
    except (EOFError, OSError) as exc:
        raise V4_4ArtifactError("invalid corrective inspector gzip") from exc
    if observed != expected_bytes:
        raise V4_4ArtifactError(
            "external corrective inspector shard differs from canonical rows"
        )
    payload = read_json_text(observed.decode("utf-8"))
    if not isinstance(payload, Mapping):
        raise V4_4ArtifactError("external inspector shard must be an object")
    return payload


def _verify_case_sharded_inspectors(
    package_root: Path,
    *,
    case_id: str,
    rows: Iterable[Mapping[str, Any]],
) -> None:
    case_dir = package_root / "cases" / case_id
    contract = _corrective_inspector_transport_contract()
    expected_shards: list[dict[str, Any]] = []

    def verify_block(block_index: int, block_rows: list[Mapping[str, Any]]) -> None:
        declared = contract["shards"][block_index]
        if len(block_rows) != INSPECTOR_ROWS_PER_SHARD:
            raise V4_4ArtifactError("corrective inspector shard row count mismatch")
        expected = _inspector_projection_sharded_v1(case_id, block_rows)
        sample_ids = sorted({str(row["q_sample_id"]) for row in expected["rows"]})
        if len(sample_ids) != INSPECTOR_SAMPLES_PER_SHARD:
            raise V4_4ArtifactError("corrective inspector shard sample count mismatch")
        data_path = case_dir / str(declared["data_path"])
        raw_data = _read_bounded_bytes(
            data_path,
            max_bytes=INSPECTOR_MAX_SHARD_BYTES,
            label="corrective inspector gzip",
        )
        if raw_data[:3] != b"\x1f\x8b\x08" or raw_data[4:8] != b"\0\0\0\0":
            raise V4_4ArtifactError("corrective inspector gzip is not deterministic")
        external = _read_exact_gzip_inspector(data_path, expected, raw_data=raw_data)
        _verify_inspector_payload(
            external,
            expected,
            label="external sharded",
            legacy=False,
            sharded=True,
        )
        html_path = case_dir / str(declared["html_path"])
        html_bytes = _read_bounded_bytes(
            html_path,
            max_bytes=INSPECTOR_MAX_SHARD_BYTES,
            label="corrective inspector HTML",
        )
        try:
            html_text = html_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise V4_4ArtifactError(
                "corrective inspector HTML is not valid UTF-8"
            ) from exc
        inline = _inline_inspector_payload(
            html_path,
            max_bytes=INSPECTOR_MAX_SHARD_BYTES,
            text=html_text,
        )
        if 'option value="">Choose a sample' not in html_text or (
            "location.hash.slice(1)" not in html_text
        ):
            raise V4_4ArtifactError(
                "corrective inspector page has an implicit sample fallback"
            )
        _verify_inspector_payload(
            inline,
            expected,
            label="inline sharded",
            legacy=False,
            sharded=True,
        )
        expected_shards.append(
            {
                **declared,
                "n_rows": INSPECTOR_ROWS_PER_SHARD,
                "n_physical_samples": INSPECTOR_SAMPLES_PER_SHARD,
                "q_sample_ids": sample_ids,
                "data_byte_count": len(raw_data),
                "data_sha256": sha256(raw_data),
                "html_byte_count": len(html_bytes),
                "html_sha256": sha256(html_bytes),
            }
        )

    current_block = 0
    buffered: list[Mapping[str, Any]] = []
    for row in rows:
        grid = _strict_grid_index(
            row.get("grid_index"), label="corrective inspector grid_index"
        )
        block = grid[0] // INSPECTOR_GRID_I_BLOCK_WIDTH
        if block != current_block:
            if block != current_block + 1:
                raise V4_4ArtifactError(
                    "corrective inspector rows are not in frozen block order"
                )
            verify_block(current_block, buffered)
            buffered = []
            current_block = block
        buffered.append(row)
    verify_block(current_block, buffered)
    if len(expected_shards) != INSPECTOR_SHARDS_PER_CASE:
        raise V4_4ArtifactError("corrective inspector shard bank is incomplete")

    expected_catalog = {
        "schema_version": INSPECTOR_INDEX_SCHEMA_V1,
        "inspector_schema_version": INSPECTOR_SHARD_SCHEMA_V1,
        "projection_profile": INSPECTOR_SHARDED_PROFILE_V1,
        "case_id": case_id,
        "mechanism_ids": list(FROZEN_MECHANISM_IDS),
        "directions": list(DIRECTIONS),
        "ik_policies": list(POLICIES),
        "rate_policies": list(RATE_POLICIES),
        "units": {
            "velocity": "length_per_normalized_time",
            "actuator_rate": "normalized_actuator_coordinate_rate",
        },
        "shard_axis": "grid_i_block",
        "grid_i_block_width": INSPECTOR_GRID_I_BLOCK_WIDTH,
        "grid_shape": [33, 33],
        "max_shard_bytes": INSPECTOR_MAX_SHARD_BYTES,
        "max_package_file_bytes": INSPECTOR_MAX_PACKAGE_FILE_BYTES,
        "n_rows": 33 * 33 * len(FROZEN_MECHANISM_IDS),
        "n_physical_samples": 33 * 33,
        "shards": expected_shards,
    }
    catalog_path = case_dir / "inspector/catalog.json"
    catalog = _read_bounded_json(
        catalog_path,
        max_bytes=INSPECTOR_MAX_SHARD_BYTES,
        label="corrective inspector catalog",
    )
    if strict_json(catalog) != strict_json(expected_catalog):
        raise V4_4ArtifactError("corrective inspector catalog mismatch")
    case_html = _read_bounded_text(
        case_dir / "index.html",
        max_bytes=INSPECTOR_MAX_SHARD_BYTES,
        label="corrective case index HTML",
    )
    if 'id="atlas-data"' in case_html or "inspector.json" in case_html:
        raise V4_4ArtifactError("corrective case page embeds a monolithic inspector")
    for shard in contract["shards"]:
        if str(shard["html_path"]) not in case_html:
            raise V4_4ArtifactError("corrective case page omits an inspector shard")


def _legacy_schema_documentation() -> dict[str, Any]:
    """Exact catalog retained by the immutable historical atlas package."""
    return {
        "schemas": {
            "config": ATLAS_CONFIG_SCHEMA,
            "row": ATLAS_ROW_SCHEMA,
            "manifest": ATLAS_MANIFEST_SCHEMA,
            "package": "v4.4.intrinsic_velocity.atlas.package.v1",
        },
        "directions": list(DIRECTIONS),
        "ik_policies": list(POLICIES),
        "rate_policies": list(RATE_POLICIES),
        "figures": list(ATLAS_FIGURES),
        "primary_eligibility": "capability.status == regular",
    }


def schema_documentation(*, sharded_inspector: bool = False) -> dict[str, Any]:
    """Catalog the corrected inspector projection and its explicit omissions."""
    documentation = _legacy_schema_documentation()
    documentation["inspector"] = {
        "schema_version": (
            INSPECTOR_SHARD_SCHEMA_V1 if sharded_inspector else INSPECTOR_SCHEMA_V2
        ),
        "projection_profile": (
            INSPECTOR_SHARDED_PROFILE_V1 if sharded_inspector else INSPECTOR_PROFILE_V2
        ),
        "canonical_source": "cases/<case_id>/velocity_samples.jsonl.gz",
        "root_fields": [
            "case_id",
            "mechanism_ids",
            "directions",
            "ik_policies",
            "rate_policies",
            "units",
        ],
        "row_fields": [
            "q_sample_id",
            "grid_index",
            "mechanism_id",
            "primary_eligible",
            "capability",
            "ik_requests",
            *([] if sharded_inspector else ["ik_positive_x"]),
        ],
        "capability_fields": list(_INSPECTOR_CAPABILITY_FIELDS_V2),
        "ik_result_fields": list(_INSPECTOR_RESULT_FIELDS_V2),
        "omission_policy": (
            "Source snapshots, Jacobian provenance, and redundant solver metadata "
            "remain in canonical rows; all three-arm directional capability and all "
            "declared direction/policy/rate-policy IK results are present here."
        ),
        "deprecated_fields": ([] if sharded_inspector else ["rows[].ik_positive_x"]),
    }
    if sharded_inspector:
        documentation["inspector"]["transport"] = (
            _corrective_inspector_transport_contract()
        )
    return documentation


def inventory_atlas_files(
    root: Path,
    case_ids: Sequence[str],
    *,
    sharded_inspector: bool = False,
) -> list[dict[str, Any]]:
    """Inventory every file except the root manifest; enforce required set."""
    root = Path(root)
    actual: set[str] = set()
    entry_count = 0
    for path in root.rglob("*"):
        entry_count += 1
        if entry_count > ATLAS_MAX_PACKAGE_ENTRIES:
            raise V4_4ArtifactError("atlas package exceeds frozen entry ceiling")
        if path.is_symlink():
            raise V4_4ArtifactError(f"symlink in atlas package: {path}")
        if path.is_file() and path != root / "manifest.json":
            actual.add(path.relative_to(root).as_posix())
    required = set(ROOT_FILES)
    if sharded_inspector:
        required.update({"task_bank.json", "production_identity.json"})
    for case_id in case_ids:
        case_required = {
            case_velocity_rel(case_id),
            f"cases/{case_id}/summary.json",
            f"cases/{case_id}/index.html",
            *(f"cases/{case_id}/figures/{name}.png" for name in ATLAS_FIGURES),
        }
        if sharded_inspector:
            case_required.add(f"cases/{case_id}/inspector/catalog.json")
            for shard in _corrective_inspector_transport_contract()["shards"]:
                case_required.add(f"cases/{case_id}/{shard['data_path']}")
                case_required.add(f"cases/{case_id}/{shard['html_path']}")
        else:
            case_required.add(f"cases/{case_id}/inspector.json")
        required.update(case_required)
    if missing := required - actual:
        raise V4_4ArtifactError(f"missing required atlas files: {sorted(missing)}")
    cases_dir = root / "cases"
    actual_cases = {path.name for path in cases_dir.iterdir() if path.is_dir()}
    if actual_cases != set(case_ids):
        raise V4_4ArtifactError("atlas case-directory set disagrees with case_ids")
    if sharded_inspector and actual != required:
        raise V4_4ArtifactError(
            "atlas package member mismatch: "
            f"missing={sorted(required - actual)}, extra={sorted(actual - required)}"
        )
    return [
        _streaming_file_record(
            root / rel,
            rel=rel,
            max_bytes=(
                INSPECTOR_MAX_PACKAGE_FILE_BYTES
                if sharded_inspector
                else LEGACY_ATLAS_MAX_PACKAGE_FILE_BYTES
            ),
        )
        for rel in sorted(actual)
    ]


def _exact_mapping(value: Any, *, fields: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise V4_4ArtifactError(f"{label} fields disagree with corrective contract")
    return value


def _corrective_git_bytes(*args: str) -> bytes:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=CANONICAL_REPO_ROOT,
            check=True,
            capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise V4_4ArtifactError(
            f"corrective source Git lookup failed: git {' '.join(args)}"
        ) from exc


def _verify_corrective_source_revision(
    revision: str, config: Mapping[str, Any]
) -> None:
    """Prove the claimed clean revision contains the generation implementation."""
    _corrective_git_bytes("cat-file", "-e", f"{revision}^{{commit}}")
    retained_config = read_json_text(
        _corrective_git_bytes(
            "show",
            f"{revision}:configs/v4/intrinsic_velocity_atlas_corrective_v1.json",
        ).decode("utf-8")
    )
    if strict_json(retained_config) != strict_json(config):
        raise V4_4ArtifactError(
            "corrective retained config differs from its source revision"
        )
    for relative in (
        "src/inequality_mechanisms/experiments/v4/"
        "intrinsic_velocity_atlas_corrective.py",
        "src/inequality_mechanisms/audits/v4_4_atlas_artifact.py",
        "src/inequality_mechanisms/audits/v4_production_guard.py",
        "scripts/generate_v4_4_velocity_atlas_corrective.py",
    ):
        _corrective_git_bytes("cat-file", "-e", f"{revision}:{relative}")


def _verify_corrective_package_identity(
    package_root: Path,
    *,
    manifest: Mapping[str, Any],
    config: Mapping[str, Any],
    source_lock: Mapping[str, Any],
    revision: str,
) -> None:
    """Verify prospective package identities independently of the writer."""
    from inequality_mechanisms.audits.v4_production_guard import (
        V4ProductionGuardError,
        load_mission_registry,
        verify_mission_locks,
    )
    from inequality_mechanisms.experiments.v4 import (
        intrinsic_velocity_atlas_corrective as corrective_atlas,
    )

    _verify_corrective_source_revision(revision, config)

    _exact_mapping(
        manifest,
        fields={
            "schema_version",
            "package",
            "mission_id",
            "registered_root",
            "source_git_revision",
            "source_git_dirty",
            "production_identity",
            "predecessor",
            "correction_findings",
            "inspector_transport",
            "config_digest",
            "task_bank_digest",
            "case_ids",
            "n_rows",
            "n_pairs",
            "n_ik_requests",
            "n_cases",
            "n_typed_failures",
            "n_silent_drops",
            "n_files",
            "files",
            "files_digest",
        },
        label="corrective manifest",
    )
    task_bank = _read_bounded_json(
        package_root / "task_bank.json", label="corrective task bank"
    )
    expected_task_bank = corrective_atlas.corrective_task_bank()
    if strict_json(task_bank) != strict_json(expected_task_bank):
        raise V4_4ArtifactError("corrective task bank disagrees with prospective lock")
    task_digest = sha256(strict_json(task_bank, indent=None).encode("utf-8"))
    config_digest = sha256(strict_json(config, indent=None).encode("utf-8"))
    expected_identity = {
        "source_revision": revision,
        "config_digest": config_digest,
        "bank_digest": config["source"]["files_digest"],
        "task_digest": task_digest,
        "campaign_id": corrective_atlas.CORRECTIVE_CAMPAIGN_ID,
    }
    if manifest.get("production_identity") != expected_identity:
        raise V4_4ArtifactError("corrective manifest production identity mismatch")
    if manifest.get("config_digest") != config_digest:
        raise V4_4ArtifactError("corrective manifest config digest mismatch")
    if manifest.get("task_bank_digest") != task_digest:
        raise V4_4ArtifactError("corrective manifest task-bank digest mismatch")
    if manifest.get("registered_root") != CORRECTIVE_ATLAS_OUTPUT_REL.as_posix():
        raise V4_4ArtifactError("corrective registered root mismatch")
    if manifest.get("predecessor") != corrective_atlas.CORRECTIVE_PREDECESSOR:
        raise V4_4ArtifactError("corrective predecessor identity mismatch")
    if manifest.get("correction_findings") != list(
        corrective_atlas.CORRECTIVE_FINDINGS
    ):
        raise V4_4ArtifactError("corrective finding coverage mismatch")
    expected_transport = _corrective_inspector_transport_contract()
    if manifest.get("inspector_transport") != expected_transport:
        raise V4_4ArtifactError("corrective inspector transport mismatch")
    if config.get("correction_profile", {}).get("inspector_transport") != (
        expected_transport
    ):
        raise V4_4ArtifactError("corrective config inspector transport mismatch")

    try:
        registry = load_mission_registry(CANONICAL_REPO_ROOT)
        locks = verify_mission_locks(CANONICAL_REPO_ROOT, registry)
    except V4ProductionGuardError as exc:
        raise V4_4ArtifactError(
            f"corrective mission lock verification failed: {exc}"
        ) from exc
    expected_locks = [
        {"path": lock.path, "kind": lock.kind, "object_id": lock.object_id}
        for lock in locks
    ]
    if manifest.get("mission_id") != registry.mission_id:
        raise V4_4ArtifactError("corrective mission identity mismatch")

    production = _exact_mapping(
        _read_bounded_json(
            package_root / "production_identity.json",
            label="corrective production identity",
        ),
        fields={
            "mission_id",
            "registered_root",
            "production_identity",
            "verified_mission_locks",
        },
        label="corrective production_identity",
    )
    expected_envelope = {
        "mission_id": registry.mission_id,
        "registered_root": CORRECTIVE_ATLAS_OUTPUT_REL.as_posix(),
        "production_identity": expected_identity,
        "verified_mission_locks": expected_locks,
    }
    if production != expected_envelope:
        raise V4_4ArtifactError("corrective production identity envelope mismatch")

    _exact_mapping(
        source_lock,
        fields={
            "schema_version",
            "generation_git_revision",
            "frozen_source",
            "verified_source",
            "predecessor",
            "mission_id",
            "registered_root",
            "production_identity",
            "verified_mission_locks",
        },
        label="corrective source_lock",
    )
    if (
        source_lock.get("schema_version")
        != corrective_atlas.CORRECTIVE_SOURCE_LOCK_SCHEMA
    ):
        raise V4_4ArtifactError("corrective source-lock schema mismatch")
    if source_lock.get("predecessor") != corrective_atlas.CORRECTIVE_PREDECESSOR:
        raise V4_4ArtifactError("corrective source-lock predecessor mismatch")
    for field, expected in expected_envelope.items():
        if source_lock.get(field) != expected:
            raise V4_4ArtifactError(f"corrective source-lock {field} mismatch")

    coverage = _read_bounded_json(
        package_root / "coverage.json", label="corrective coverage"
    )
    validation = _read_bounded_json(
        package_root / "validation.json", label="corrective validation"
    )
    if coverage.get("mode") != "canonical_corrective_no_reselection":
        raise V4_4ArtifactError("corrective coverage mode mismatch")
    if coverage.get("correction_findings") != list(
        corrective_atlas.CORRECTIVE_FINDINGS
    ):
        raise V4_4ArtifactError("corrective coverage finding mismatch")
    expected_validation = {
        "correction_findings": list(corrective_atlas.CORRECTIVE_FINDINGS),
        "inspector_schema_version": INSPECTOR_SHARD_SCHEMA_V1,
        "inspector_projection_profile": INSPECTOR_SHARDED_PROFILE_V1,
        "inspector_transport": expected_transport,
        "grid_coordinate_contract": "grid[i,j]_maps_to_plot_x_i_y_j",
        "predecessor": corrective_atlas.CORRECTIVE_PREDECESSOR,
        **expected_envelope,
    }
    for field, expected in expected_validation.items():
        if validation.get(field) != expected:
            raise V4_4ArtifactError(f"corrective validation {field} mismatch")


def _verify_corrective_closeout_documents(
    package_root: Path,
    *,
    config: Mapping[str, Any],
    manifest: Mapping[str, Any],
    live_source: Mapping[str, Any],
    n_rows: int,
    n_pairs: int,
    n_ik: int,
    per_arm: Mapping[str, int],
    statuses: Mapping[str, int],
    case_catalog: Sequence[Mapping[str, Any]],
) -> None:
    """Recompute every corrective coverage, validation, and case-catalog field."""
    from inequality_mechanisms.experiments.v4 import (
        intrinsic_velocity_atlas_corrective as corrective_atlas,
    )

    expected_coverage = {
        "mode": "canonical_corrective_no_reselection",
        "n_rows": n_rows,
        "n_cases": len(ATLAS_CASE_IDS),
        "n_pairs": n_pairs,
        "n_ik_requests": n_ik,
        "n_typed_failures": 0,
        "n_silent_drops": 0,
        "n_rows_per_arm": dict(per_arm),
        "mechanisms": list(FROZEN_MECHANISM_IDS),
        "status_counts": dict(statuses),
        "correction_findings": list(corrective_atlas.CORRECTIVE_FINDINGS),
    }
    coverage = _read_bounded_json(
        package_root / "coverage.json", label="corrective coverage"
    )
    if strict_json(coverage) != strict_json(expected_coverage):
        raise V4_4ArtifactError("corrective coverage document mismatch")

    production = _read_bounded_json(
        package_root / "production_identity.json",
        label="corrective production identity",
    )
    expected_validation = {
        "source_lock": dict(live_source),
        "no_inference_statement": config["no_inference_statement"],
        "n_typed_failures": 0,
        "n_silent_drops": 0,
        "status_counts": dict(statuses),
        "require_full_corpus": True,
        "n_ik_requests": n_ik,
        "correction_findings": list(corrective_atlas.CORRECTIVE_FINDINGS),
        "inspector_schema_version": INSPECTOR_SHARD_SCHEMA_V1,
        "inspector_projection_profile": INSPECTOR_SHARDED_PROFILE_V1,
        "inspector_transport": _corrective_inspector_transport_contract(),
        "grid_coordinate_contract": "grid[i,j]_maps_to_plot_x_i_y_j",
        "predecessor": corrective_atlas.CORRECTIVE_PREDECESSOR,
        **production,
    }
    validation = _read_bounded_json(
        package_root / "validation.json", label="corrective validation"
    )
    if strict_json(validation) != strict_json(expected_validation):
        raise V4_4ArtifactError("corrective validation document mismatch")

    cases = _read_bounded_json(package_root / "cases.json", label="corrective cases")
    if strict_json(cases) != strict_json(list(case_catalog)):
        raise V4_4ArtifactError("corrective cases catalog mismatch")
    if manifest.get("n_cases") != len(case_catalog):
        raise V4_4ArtifactError("corrective manifest/case catalog count mismatch")


def _verify_v4_4_atlas_profile(
    root: Path | str,
    *,
    manifest_schema: str,
    package: str,
    config_loader: Callable[[Path], dict[str, Any]],
    allow_pinned_historical: bool,
    corrective: bool,
) -> dict[str, Any]:
    """Verify one declared atlas profile with shared scientific checks."""
    requested_root = Path(root).expanduser()
    if requested_root.is_symlink():
        raise V4_4ArtifactError("V4.4 atlas package root cannot be a symlink")
    package_root = requested_root.resolve()
    manifest_path = package_root / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise V4_4ArtifactError("missing atlas manifest.json")
    manifest = _read_bounded_json(manifest_path, label="atlas manifest")
    if manifest.get("schema_version") != manifest_schema:
        raise V4_4ArtifactError("atlas manifest schema mismatch")
    if manifest.get("package") != package:
        raise V4_4ArtifactError("atlas manifest package mismatch")
    if manifest.get("source_git_dirty") is not False:
        raise V4_4ArtifactError("atlas source_git_dirty must be false")
    revision = manifest.get("source_git_revision")
    if (
        not isinstance(revision, str)
        or len(revision) != 40
        or any(c not in "0123456789abcdef" for c in revision)
    ):
        raise V4_4ArtifactError("invalid atlas generation revision")
    case_ids = tuple(manifest.get("case_ids") or ())
    if case_ids != ATLAS_CASE_IDS:
        raise V4_4ArtifactError("atlas case_ids disagree with frozen V4.2B order")
    inventory = inventory_atlas_files(
        package_root, case_ids, sharded_inspector=corrective
    )
    if corrective and any(
        int(item["byte_count"]) > INSPECTOR_MAX_PACKAGE_FILE_BYTES for item in inventory
    ):
        raise V4_4ArtifactError("corrective package file exceeds frozen byte ceiling")
    raw_declared = manifest.get("files")
    if not isinstance(raw_declared, list):
        raise V4_4ArtifactError("atlas files must be an inventory array")
    declared: dict[str, Mapping[str, Any]] = {}
    for index, item in enumerate(raw_declared):
        if not isinstance(item, Mapping) or set(item) != {
            "path",
            "sha256",
            "byte_count",
        }:
            raise V4_4ArtifactError(f"atlas files[{index}] field mismatch")
        rel = item.get("path")
        if not isinstance(rel, str) or rel in declared:
            raise V4_4ArtifactError("atlas inventory paths must be unique strings")
        declared[rel] = item
    live = {item["path"]: item for item in inventory}
    if corrective and not {
        "task_bank.json",
        "production_identity.json",
    }.issubset(live):
        raise V4_4ArtifactError("corrective atlas identity documents are missing")
    if set(declared) != set(live):
        raise V4_4ArtifactError("atlas files[] path set mismatch")
    for rel, record in live.items():
        if declared[rel] != record:
            raise V4_4ArtifactError(f"sha256 mismatch for {rel}")
    if manifest.get("n_files") != len(inventory):
        raise V4_4ArtifactError("atlas manifest n_files mismatch")
    digest = inventory_digest(inventory)
    if manifest.get("files_digest") != digest:
        raise V4_4ArtifactError("atlas files_digest mismatch")
    legacy_historical = (
        allow_pinned_historical
        and digest == FROZEN_HISTORICAL_ATLAS_FILES_DIGEST
        and revision == FROZEN_HISTORICAL_ATLAS_REVISION
    )
    config = config_loader(package_root / "config.json")
    if manifest.get("config_digest") != sha256(
        strict_json(config, indent=None).encode()
    ):
        raise V4_4ArtifactError("atlas config digest mismatch")
    source_lock = _read_bounded_json(
        package_root / "source_lock.json", label="atlas source lock"
    )
    if source_lock.get("frozen_source") != config["source"]:
        raise V4_4ArtifactError("atlas source freeze lock mismatch")
    if source_lock.get("generation_git_revision") != revision:
        raise V4_4ArtifactError("atlas generation revision mismatch")
    live_source = {
        key: value for key, value in assert_v4_2b_source_lock().items() if key != "root"
    }
    if strict_json(source_lock.get("verified_source")) != strict_json(live_source):
        raise V4_4ArtifactError("atlas verified source identity mismatch")
    if corrective:
        _verify_corrective_package_identity(
            package_root,
            manifest=manifest,
            config=config,
            source_lock=source_lock,
            revision=revision,
        )
    schemas = _read_bounded_json(package_root / "schema.json", label="atlas schema")
    expected_schemas = (
        _legacy_schema_documentation()
        if legacy_historical
        else schema_documentation(sharded_inspector=corrective)
    )
    if schemas != expected_schemas:
        raise V4_4ArtifactError("atlas schema catalog mismatch")

    per_arm: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    n_pairs = 0
    n_ik = 0
    aggregate_accumulator = VelocityAggregateAccumulator()
    case_catalog: list[dict[str, Any]] = []
    for case_id in case_ids:
        source_rows: dict[tuple[str, str], tuple[Any, Any]] = {}
        source_grid_arms: set[tuple[tuple[int, int], str]] = set()
        for identity, atlas_row in iter_retained_atlas_rows(case_id):
            if identity.case_id != case_id:
                raise V4_4ArtifactError("frozen source case identity mismatch")
            source_grid = _strict_grid_index(
                list(identity.grid_index), label="frozen source grid_index"
            )
            identity_key = (identity.q_sample_id, identity.mechanism_id)
            if identity_key in source_rows:
                raise V4_4ArtifactError("duplicate frozen source identity")
            grid_key = (source_grid, identity.mechanism_id)
            if grid_key in source_grid_arms:
                raise V4_4ArtifactError("duplicate frozen source grid/arm identity")
            source_rows[identity_key] = (identity, atlas_row)
            source_grid_arms.add(grid_key)
        if len(source_rows) != 33 * 33 * 3:
            raise V4_4ArtifactError("frozen source identity coverage mismatch")
        expected_source_grid_arms = {
            ((i, j), mechanism)
            for i in range(GRID_SHAPE[0])
            for j in range(GRID_SHAPE[1])
            for mechanism in FROZEN_MECHANISM_IDS
        }
        if source_grid_arms != expected_source_grid_arms:
            raise V4_4ArtifactError("frozen source grid/arm coverage mismatch")
        grid_arms: dict[
            tuple[int, int], dict[str, tuple[str, Sequence[Any], Sequence[Any]]]
        ] = {}
        case_count = 0
        for row in iter_case_rows(package_root / case_velocity_rel(case_id)):
            if row.get("schema_version") != ATLAS_ROW_SCHEMA:
                raise V4_4ArtifactError("atlas row schema mismatch")
            if row.get("case_id") != case_id:
                raise V4_4ArtifactError("case_id mismatch inside atlas rows")
            grid, q_sample_id, mechanism_id = _pop_joined_source_row(row, source_rows)
            verify_velocity_record(row)
            if primary_eligible(row["capability"]) != bool(row.get("primary_eligible")):
                raise V4_4ArtifactError("primary_eligible disagrees with capability")
            arms_at_grid = grid_arms.setdefault(grid, {})
            if mechanism_id in arms_at_grid:
                raise V4_4ArtifactError("duplicate atlas grid/arm identity")
            snapshot = row["source_snapshot"]
            arms_at_grid[mechanism_id] = (
                q_sample_id,
                snapshot["q"],
                snapshot["x"],
            )
            per_arm[mechanism_id] += 1
            statuses[row["capability"]["status"]] += 1
            n_ik += len(row["ik_requests"])
            aggregate_accumulator.add(row)
            case_count += 1
        if source_rows:
            raise V4_4ArtifactError("silent drop: frozen source identities missing")
        if set(grid_arms) != {(i, j) for i in range(33) for j in range(33)}:
            raise V4_4ArtifactError("per-case grid coverage mismatch")
        for arms in grid_arms.values():
            if set(arms) != set(FROZEN_MECHANISM_IDS):
                raise V4_4ArtifactError("incomplete three-arm pair")
            reference = arms["fourbar"]
            for q_sample_id, q, x in arms.values():
                if q_sample_id != reference[0]:
                    raise V4_4ArtifactError(
                        "paired arms do not share the frozen q_sample_id"
                    )
                for value, reference_value in ((q, reference[1]), (x, reference[2])):
                    if not np.allclose(
                        value,
                        reference_value,
                        rtol=0,
                        atol=1e-9,
                    ):
                        raise V4_4ArtifactError("paired arms do not share physical Q/X")
        n_pairs += len(grid_arms)
        if corrective:
            _verify_case_sharded_inspectors(
                package_root,
                case_id=case_id,
                rows=iter_case_rows(package_root / case_velocity_rel(case_id)),
            )
        else:
            _verify_case_inspectors(
                package_root,
                case_id=case_id,
                rows=iter_case_rows(package_root / case_velocity_rel(case_id)),
                legacy=legacy_historical,
            )
        summary = _read_bounded_json(
            package_root / f"cases/{case_id}/summary.json",
            label=f"atlas case summary {case_id}",
        )
        if not isinstance(summary, Mapping):
            raise V4_4ArtifactError("case summary must be a JSON object")
        expected_summary_fields = {
            "case_id",
            "n_records",
            "assets",
            "color_limits",
            "samples_href",
        }
        if corrective:
            expected_summary_fields.update(
                {
                    "inspector_index_href",
                    "n_inspector_shards",
                    "inspector_max_shard_bytes",
                }
            )
        if set(summary) != expected_summary_fields:
            raise V4_4ArtifactError("case summary field set mismatch")
        if summary.get("case_id") != case_id or summary.get("n_records") != case_count:
            raise V4_4ArtifactError("case summary identity/count mismatch")
        if summary.get("samples_href") != "velocity_samples.jsonl.gz":
            raise V4_4ArtifactError("case summary samples link mismatch")
        if corrective and (
            summary.get("inspector_index_href") != "inspector/catalog.json"
            or summary.get("n_inspector_shards") != INSPECTOR_SHARDS_PER_CASE
            or summary.get("inspector_max_shard_bytes") != INSPECTOR_MAX_SHARD_BYTES
        ):
            raise V4_4ArtifactError("case summary inspector transport mismatch")
        assets = summary.get("assets") or {}
        if set(assets) != set(ATLAS_FIGURES):
            raise V4_4ArtifactError("case assets must expose every atlas figure")
        for name in ATLAS_FIGURES:
            rel = assets[name].get("src")
            if rel != f"figures/{name}.png":
                raise V4_4ArtifactError("case asset link must name local figure")
            if not (package_root / "cases" / case_id / rel).is_file():
                raise V4_4ArtifactError("case asset targets a missing figure")
        case_entry = {
            "case_id": case_id,
            "n_records": case_count,
            "href": f"cases/{case_id}/index.html",
            "assets": summary["assets"],
            "color_limits": summary["color_limits"],
        }
        if corrective:
            case_entry.update(
                {
                    "inspector_index_href": "inspector/catalog.json",
                    "n_inspector_shards": INSPECTOR_SHARDS_PER_CASE,
                    "inspector_max_shard_bytes": INSPECTOR_MAX_SHARD_BYTES,
                }
            )
        case_catalog.append(case_entry)

    n_rows = sum(per_arm.values())
    expected_per_arm = {
        mech: FROZEN_V4_2B_N_ROWS_PER_ARM for mech in FROZEN_MECHANISM_IDS
    }
    if dict(per_arm) != expected_per_arm or n_rows != FROZEN_V4_2B_N_GEOMETRY_ROWS:
        raise V4_4ArtifactError("atlas row/arm counts disagree with frozen corpus")
    if n_pairs != FROZEN_V4_2B_N_ROWS_PER_ARM:
        raise V4_4ArtifactError("atlas pair count mismatch")
    if n_ik != n_rows * 24:
        raise V4_4ArtifactError("atlas IK request accounting mismatch")
    aggregate = aggregate_accumulator.result()
    stored_aggregate = _read_bounded_json(
        package_root / "aggregate.json", label="atlas aggregate"
    )
    if stored_aggregate != aggregate:
        raise V4_4ArtifactError("root aggregate disagrees with retained rows")
    coverage = _read_bounded_json(
        package_root / "coverage.json", label="atlas coverage"
    )
    validation = _read_bounded_json(
        package_root / "validation.json", label="atlas validation"
    )
    for document in (manifest, coverage):
        if document.get("n_rows") != n_rows or document.get("n_pairs") != n_pairs:
            raise V4_4ArtifactError("coverage/manifest counts mismatch")
        if document.get("n_ik_requests") != n_ik:
            raise V4_4ArtifactError("coverage/manifest IK count mismatch")
    if manifest.get("n_cases") != len(case_ids):
        raise V4_4ArtifactError("atlas manifest case count mismatch")
    if manifest.get("n_typed_failures") != 0 or manifest.get("n_silent_drops") != 0:
        raise V4_4ArtifactError("atlas manifest failures must be zero")
    if coverage.get("n_rows_per_arm") != dict(per_arm):
        raise V4_4ArtifactError("atlas coverage per-arm counts mismatch")
    if validation.get("status_counts") != dict(statuses):
        raise V4_4ArtifactError("validation status_counts mismatch")
    if validation.get("n_ik_requests") != n_ik:
        raise V4_4ArtifactError("validation IK count mismatch")
    if validation.get("n_typed_failures") != 0 or validation.get("n_silent_drops") != 0:
        raise V4_4ArtifactError("atlas typed failures / silent drops must be zero")
    if corrective:
        _verify_corrective_closeout_documents(
            package_root,
            config=config,
            manifest=manifest,
            live_source=live_source,
            n_rows=n_rows,
            n_pairs=n_pairs,
            n_ik=n_ik,
            per_arm=dict(per_arm),
            statuses=dict(statuses),
            case_catalog=case_catalog,
        )
    return {
        "package": package,
        "root": str(package_root),
        "n_files": len(inventory),
        "n_rows": n_rows,
        "n_cases": len(case_ids),
        "n_pairs": n_pairs,
        "n_ik_requests": n_ik,
        "files_digest": digest,
        "n_rows_per_arm": dict(per_arm),
        "status_counts": dict(statuses),
        "n_typed_failures": 0,
        "n_silent_drops": 0,
        "source_git_revision": revision,
        "verification_profile": (
            "atlas_v1_pinned_historical"
            if legacy_historical
            else "atlas_corrective_v2"
            if corrective
            else "atlas_v2_grid_and_inspector_corrected"
        ),
    }


def verify_v4_4_atlas_artifact(root: Path | str) -> dict[str, Any]:
    """Verify the immutable historical atlas or a corrected-schema test copy."""
    return _verify_v4_4_atlas_profile(
        root,
        manifest_schema=ATLAS_MANIFEST_SCHEMA,
        package=ATLAS_PACKAGE,
        config_loader=load_velocity_atlas_config,
        allow_pinned_historical=True,
        corrective=False,
    )


def verify_v4_4_corrective_atlas_artifact(root: Path | str) -> dict[str, Any]:
    """Read-only verify the fresh prospective V4.4 corrective atlas."""
    from inequality_mechanisms.experiments.v4 import (
        intrinsic_velocity_atlas_corrective as corrective_atlas,
    )

    return _verify_v4_4_atlas_profile(
        root,
        manifest_schema=CORRECTIVE_ATLAS_MANIFEST_SCHEMA,
        package=CORRECTIVE_ATLAS_PACKAGE,
        config_loader=corrective_atlas.load_corrective_velocity_atlas_config,
        allow_pinned_historical=False,
        corrective=True,
    )


__all__ = [
    "ATLAS_CASE_IDS",
    "ATLAS_FIGURES",
    "ATLAS_MANIFEST_SCHEMA",
    "ATLAS_OUTPUT_REL",
    "ATLAS_PACKAGE",
    "ATLAS_ROW_SCHEMA",
    "CORRECTIVE_ATLAS_CONFIG_SCHEMA",
    "CORRECTIVE_ATLAS_MANIFEST_SCHEMA",
    "CORRECTIVE_ATLAS_OUTPUT_REL",
    "CORRECTIVE_ATLAS_PACKAGE",
    "DEFAULT_ATLAS_CONFIG_REL",
    "FROZEN_HISTORICAL_ATLAS_FILES_DIGEST",
    "FROZEN_HISTORICAL_ATLAS_REVISION",
    "INSPECTOR_PROFILE_V2",
    "INSPECTOR_SCHEMA_V2",
    "SMOKE_OUTPUT_REL",
    "SMOKE_PACKAGE",
    "allowed_velocity_atlas_output_root",
    "canonical_v4_4_atlas_root",
    "canonical_v4_4_smoke_root",
    "case_velocity_rel",
    "default_velocity_atlas_config",
    "inventory_atlas_files",
    "iter_case_rows",
    "load_velocity_atlas_config",
    "preflight_velocity_atlas",
    "primary_eligible",
    "schema_documentation",
    "verify_v4_4_atlas_artifact",
    "verify_v4_4_corrective_atlas_artifact",
]
