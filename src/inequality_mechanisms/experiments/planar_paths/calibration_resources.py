"""Read-only admission arithmetic for the finite planar calibration and study."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Set
from dataclasses import asdict, dataclass
from fractions import Fraction
from typing import Any, Literal

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    AttemptKey,
    RefinementSetting,
    build_refinement_plan,
    expected_attempt_keys,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    execution_identity_issues,
)

_SHA256 = re.compile(r"[a-f0-9]{64}")
Scope = Literal["calibration", "deterministic"]
PhaseStatus = Literal["completed", "censored", "failed", "not_run"]


def _sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def _digest(value: str) -> None:
    if not _SHA256.fullmatch(value):
        raise ValueError("resource evidence identity must be SHA-256")


def _count(value: int, *, minimum: int = 0) -> None:
    if type(value) is not int or value < minimum:
        raise ValueError("invalid resource count")


@dataclass(frozen=True, slots=True)
class ResourceKey:
    case_id: str
    domain_id: str
    objective: str
    setting: RefinementSetting


@dataclass(frozen=True, slots=True)
class ResourceWork:
    """All arm–bank–task attempts sharing one comparable benchmark key."""

    key: ResourceKey
    attempts: tuple[AttemptKey, ...]

    @property
    def roster_sha256(self) -> str:
        return _sha256([asdict(attempt) for attempt in self.attempts])


@dataclass(frozen=True, slots=True)
class Cost:
    """Device-independent units for one metered sequential phase."""

    cpu_seconds: float
    retained_bytes: int
    transient_bytes: int
    aggregate_rss_bytes: int

    def __post_init__(self) -> None:
        if (
            type(self.cpu_seconds) not in (float, int)
            or not math.isfinite(self.cpu_seconds)
            or self.cpu_seconds < 0
        ):
            raise ValueError("CPU seconds must be finite and nonnegative")
        for count in (
            self.retained_bytes,
            self.transient_bytes,
            self.aggregate_rss_bytes,
        ):
            _count(count)


@dataclass(frozen=True, slots=True)
class BenchmarkDimensions:
    """Actual graph, task, time-layer and publication dimensions."""

    graph_vertices: int
    directed_edges: int
    attachment_edges: int
    direction_count: int
    timed_arcs: int
    archive_shards: int

    def __post_init__(self) -> None:
        for value in (self.graph_vertices, self.direction_count, self.archive_shards):
            _count(value, minimum=1)
        for value in (self.directed_edges, self.attachment_edges, self.timed_arcs):
            _count(value)


@dataclass(frozen=True, slots=True)
class RosterEnvelope:
    """Independently checked same-key proof covering every target attempt."""

    target_roster_sha256: str
    target_attempt_count: int
    dominating_dimensions: BenchmarkDimensions
    proof_artifact_sha256: str

    def __post_init__(self) -> None:
        _digest(self.target_roster_sha256)
        _digest(self.proof_artifact_sha256)
        _count(self.target_attempt_count, minimum=1)


@dataclass(frozen=True, slots=True)
class PhaseMeasurement:
    """Observation and independently declared upper ceiling for an exact phase."""

    status: PhaseStatus
    completed_attempts: int
    roster_sha256: str
    artifact_sha256: str
    measured: Cost
    ceiling: Cost
    envelope: RosterEnvelope | None = None

    def __post_init__(self) -> None:
        if self.status not in {"completed", "censored", "failed", "not_run"}:
            raise ValueError("unknown resource phase status")
        _count(self.completed_attempts)
        _digest(self.roster_sha256)
        _digest(self.artifact_sha256)


@dataclass(frozen=True, slots=True)
class BenchmarkReceipt:
    """Authenticate the referenced receipts separately before qualifying a run."""

    scope: Scope
    key: ResourceKey
    contract_sha256: str
    execution_sha256: str
    dimensions: BenchmarkDimensions
    generation: PhaseMeasurement
    independent_replay: PhaseMeasurement
    bounded_retry: PhaseMeasurement

    def __post_init__(self) -> None:
        _digest(self.contract_sha256)
        _digest(self.execution_sha256)


@dataclass(frozen=True, slots=True)
class RegisteredBudget:
    """An external run ceiling, with explicit out-of-key headroom."""

    aggregate_cpu_seconds: float
    retained_bytes: int
    peak_combined_bytes: int
    aggregate_rss_bytes: int
    headroom: Cost

    def __post_init__(self) -> None:
        if (
            type(self.aggregate_cpu_seconds) not in (float, int)
            or not math.isfinite(self.aggregate_cpu_seconds)
            or self.aggregate_cpu_seconds <= 0
            or self.headroom.cpu_seconds <= 0
        ):
            raise ValueError("registered CPU ceiling and headroom must be positive")
        for value in (
            self.retained_bytes,
            self.peak_combined_bytes,
            self.aggregate_rss_bytes,
        ):
            _count(value, minimum=1)
        if self.peak_combined_bytes < self.retained_bytes:
            raise ValueError("combined peak ceiling must enclose the retained ceiling")


def binding_sha256(identity: Mapping[str, Any]) -> str:
    """Bind actual machine, source, contract, affinity and archive volume."""
    return _sha256(dict(identity))


def benchmark_receipt_sha256(receipt: BenchmarkReceipt) -> str:
    """Hash the full, independently checked key, identities and phase operands."""
    return _sha256(asdict(receipt))


def _key_order(key: ResourceKey) -> tuple[str, str, str, int, int, int]:
    level = key.setting
    return (
        key.case_id,
        key.domain_id,
        key.objective,
        level.grid_n,
        level.edge_samples,
        level.timed_ticks or 0,
    )


def build_resource_workload(
    config: Mapping[str, Any],
    *,
    scope: Scope,
    deterministic_setting: RefinementSetting | None = None,
) -> tuple[ResourceWork, ...]:
    """Deduplicate anchor levels and preserve exact primary and timed rosters."""
    if scope == "calibration":
        if deterministic_setting is not None:
            raise ValueError("calibration derives its levels from the frozen ladders")
        levels = {
            timed: {
                level
                for pair in build_refinement_plan(config)
                if pair.timed == timed
                for level in (pair.coarse, pair.fine)
            }
            for timed in (False, True)
        }
        keys = expected_attempt_keys(config, scope=scope)
    elif scope == "deterministic":
        if deterministic_setting is None:
            raise ValueError(
                "deterministic work requires a qualified calibration setting"
            )
        represented = {
            level
            for pair in build_refinement_plan(config, include_timed=False)
            for level in (pair.coarse, pair.fine)
        }
        if deterministic_setting not in represented:
            raise ValueError(
                "deterministic setting is outside the calibrated primary design"
            )
        levels = {False: {deterministic_setting}}
        keys = expected_attempt_keys(config, scope=scope, include_timed=False)
    else:
        raise ValueError("resource qualification requires a registered campaign scope")

    groups: dict[ResourceKey, list[AttemptKey]] = defaultdict(list)
    for key in keys:
        for level in levels[key.timed]:
            benchmark_key = ResourceKey(
                key.case_id, key.domain_id, key.objective, level
            )
            groups[benchmark_key].append(key)
    return tuple(
        ResourceWork(key, tuple(sorted(groups[key])))
        for key in sorted(groups, key=_key_order)
    )


def _phase_issues(
    phase: PhaseMeasurement,
    work: ResourceWork,
    measured_dimensions: BenchmarkDimensions,
    verified_artifact_sha256s: Set[str],
    verified_bound_proof_sha256s: Set[str],
) -> list[str]:
    issues: list[str] = []
    if phase.status != "completed":
        issues.append(phase.status)
    count_matches = phase.completed_attempts == len(work.attempts)
    digest_matches = phase.roster_sha256 == work.roster_sha256
    if not (count_matches and digest_matches):
        possible_witness = (
            0 < phase.completed_attempts < len(work.attempts) and not digest_matches
        )
        if not possible_witness or phase.envelope is None:
            issues.append("incomplete_or_mismatched_roster")
    envelope = phase.envelope
    if envelope is not None:
        if envelope.proof_artifact_sha256 not in verified_bound_proof_sha256s:
            issues.append("unverified_roster_upper_bound_proof")
        if (
            envelope.target_attempt_count != len(work.attempts)
            or envelope.target_roster_sha256 != work.roster_sha256
        ):
            issues.append("proof_target_roster_mismatch")
        if any(
            value > getattr(envelope.dominating_dimensions, field)
            for field, value in asdict(measured_dimensions).items()
        ):
            issues.append("proof_dimensions_do_not_dominate_measurement")
    if phase.artifact_sha256 not in verified_artifact_sha256s:
        issues.append("unverified_measurement_artifact")
    if phase.measured.cpu_seconds <= 0 or phase.measured.aggregate_rss_bytes <= 0:
        issues.append("missing_meter_values")
    for field in (
        "cpu_seconds",
        "retained_bytes",
        "transient_bytes",
        "aggregate_rss_bytes",
    ):
        if getattr(phase.measured, field) > getattr(phase.ceiling, field):
            issues.append(f"measurement_exceeds_declared_{field}_ceiling")
    return issues


def _cpu_upper(values: Iterable[float]) -> float:
    exact = sum(map(Fraction, values), Fraction(0))
    nearest = float(exact)
    return math.nextafter(nearest, math.inf) if Fraction(nearest) < exact else nearest


def _closed_bound(
    qualified: Iterable[BenchmarkReceipt], headroom: Cost
) -> dict[str, Any]:
    receipts = tuple(qualified)
    phases = {
        name: tuple(getattr(receipt, name).ceiling for receipt in receipts)
        for name in ("generation", "independent_replay", "bounded_retry")
    }
    all_costs = [cost for phase in phases.values() for cost in phase]
    cpu = {
        name: _cpu_upper(cost.cpu_seconds for cost in costs)
        for name, costs in phases.items()
    }
    retained = headroom.retained_bytes + sum(cost.retained_bytes for cost in all_costs)
    scratch = headroom.transient_bytes + max(
        (cost.transient_bytes for cost in all_costs), default=0
    )
    peak_rss = headroom.aggregate_rss_bytes + max(
        (cost.aggregate_rss_bytes for cost in all_costs), default=0
    )
    return {
        "cpu_seconds_by_phase": cpu | {"headroom": headroom.cpu_seconds},
        "aggregate_cpu_seconds": _cpu_upper([*cpu.values(), headroom.cpu_seconds]),
        "retained_bytes": retained,
        "peak_combined_bytes": retained + scratch,
        "aggregate_rss_bytes": peak_rss,
    }


def qualify_resources(
    config: Mapping[str, Any],
    *,
    scope: Scope,
    contract_sha256: str,
    execution_identity: Mapping[str, Any] | None = None,
    benchmark_receipts: Iterable[BenchmarkReceipt] = (),
    verified_artifact_sha256s: Set[str] = frozenset(),
    verified_receipt_sha256s: Set[str] = frozenset(),
    verified_bound_proof_sha256s: Set[str] = frozenset(),
    budget: RegisteredBudget | None = None,
    deterministic_setting: RefinementSetting | None = None,
    calibration_report: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Match metered keys to an exact workload and an existing external budget.

    Observations are never promoted into upper bounds. Receipts carry an explicit
    metered ceiling per sequential phase. Coverage requires a full measured
    roster or a verified same-key proof whose bounds apply to the target roster.
    Publication and retained retry artifacts are cumulatively charged.
    """
    _digest(contract_sha256)
    for artifact in (
        verified_artifact_sha256s
        | verified_receipt_sha256s
        | verified_bound_proof_sha256s
    ):
        _digest(artifact)
    blockers = []
    identity_issues = execution_identity_issues(
        execution_identity, workers=1, require_storage=True
    )
    execution_sha = None
    if execution_identity:
        execution_sha = binding_sha256(execution_identity)
        if execution_identity.get("design_digest") != contract_sha256:
            identity_issues.append("execution_workload_contract_mismatch")
        if not identity_issues:
            pools = execution_identity["environment"]["numerical_runtime"]["pools"]
            if any(pool["num_threads"] != 1 for pool in pools):
                identity_issues.append("execution_requires_one_thread_per_pool")
    if identity_issues:
        blockers.append("unqualified_execution_identity")
    if budget is None:
        blockers.append("missing_registered_budget")
    if scope == "deterministic" and (
        not calibration_report
        or calibration_report.get("schema_version") != "planar.paths.p05.refinement.v1"
        or calibration_report.get("scope") != "calibration"
        or calibration_report.get("status") != "pass"
    ):
        blockers.append("calibration_gate_has_not_passed")
    work: tuple[ResourceWork, ...]
    if scope == "deterministic" and deterministic_setting is None:
        blockers.append("missing_calibrated_setting")
        work = ()
    else:
        work = build_resource_workload(
            config, scope=scope, deterministic_setting=deterministic_setting
        )

    provided: dict[ResourceKey, BenchmarkReceipt] = {}
    duplicates: set[ResourceKey] = set()
    for metric in benchmark_receipts:
        if metric.key in provided:
            duplicates.add(metric.key)
        provided[metric.key] = metric
    expected_keys = {group.key for group in work}
    unexpected = set(provided) - expected_keys
    if duplicates:
        blockers.append("duplicate_benchmark_keys")
    if unexpected:
        blockers.append("unexpected_benchmark_keys")

    missing: list[ResourceWork] = []
    unqualified: list[dict[str, Any]] = []
    qualified: list[BenchmarkReceipt] = []
    for group in work:
        receipt = provided.get(group.key)
        if receipt is None:
            missing.append(group)
            continue
        reasons = []
        if benchmark_receipt_sha256(receipt) not in verified_receipt_sha256s:
            reasons.append("unverified_receipt_operands")
        if identity_issues or receipt.execution_sha256 != execution_sha:
            reasons.append("unverified_or_mismatched_execution_identity")
        if receipt.scope != scope or receipt.contract_sha256 != contract_sha256:
            reasons.append("benchmark_scope_or_contract_mismatch")
        if group.key in duplicates:
            reasons.append("non_unique_benchmark_evidence")
        if not group.key.setting.timed_ticks and receipt.dimensions.timed_arcs:
            reasons.append("timed_dimensions_in_untimed_benchmark")
        artifacts = set()
        for name in ("generation", "independent_replay", "bounded_retry"):
            phase = getattr(receipt, name)
            reasons.extend(
                f"{name}/{issue}"
                for issue in _phase_issues(
                    phase,
                    group,
                    receipt.dimensions,
                    verified_artifact_sha256s,
                    verified_bound_proof_sha256s,
                )
            )
            artifacts.add(phase.artifact_sha256)
        if len(artifacts) != 3:
            reasons.append("phase_measurements_are_not_distinct")
        if reasons:
            unqualified.append(
                {
                    "key": asdict(group.key),
                    "expected_attempts": len(group.attempts),
                    "reasons": reasons,
                }
            )
        else:
            qualified.append(receipt)

    if missing:
        blockers.append("missing_same_key_measurements")
    if unqualified:
        blockers.append("unqualified_same_key_measurements")
    bound = None
    if work and not blockers:
        assert budget is not None
        bound = _closed_bound(qualified, budget.headroom)
        for name in (
            "aggregate_cpu_seconds",
            "retained_bytes",
            "peak_combined_bytes",
            "aggregate_rss_bytes",
        ):
            if bound[name] > getattr(budget, name):
                blockers.append(f"{name}_budget_exceeded")

    missing_attempts: Counter[str] = Counter()
    for group in missing:
        family = "timed" if group.attempts[0].timed else "primary"
        missing_attempts[family] += len(group.attempts)
    expected = Counter[str]()
    for group in work:
        family = "timed" if group.attempts[0].timed else "primary"
        expected[family] += len(group.attempts)
    if scope == "deterministic" and not work:
        expected["primary"] = len(
            expected_attempt_keys(config, scope=scope, include_timed=False)
        )
        missing_attempts["primary"] = expected["primary"]
    return {
        "schema_version": "planar.paths.p05.resources.v1",
        "scope": scope,
        "status": "held" if blockers else "qualified",
        "execution_sha256": execution_sha,
        "execution_identity_issues": identity_issues,
        "contract_sha256": contract_sha256,
        "registered_budget": asdict(budget) if budget else None,
        "expected_attempts": dict(sorted(expected.items())),
        "expected_keys": len(work) if work else None,
        "received_keys": len(provided),
        "qualified_keys": len(qualified),
        "missing_attempts_by_family": dict(sorted(missing_attempts.items())),
        "missing_keys": [
            {
                "key": asdict(group.key),
                "expected_attempts": len(group.attempts),
                "roster_sha256": group.roster_sha256,
            }
            for group in missing
        ],
        "unqualified_keys": unqualified,
        "unexpected_keys": [asdict(key) for key in sorted(unexpected, key=_key_order)],
        "duplicate_keys": [asdict(key) for key in sorted(duplicates, key=_key_order)],
        "upper_bound": bound,
        "blockers": blockers,
    }
