"""Reconcile raw P05A calibration operands before any numerical promotion."""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Iterator, Mapping
from dataclasses import asdict
from typing import Any

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    AttemptKey,
    RefinementSetting,
    evaluate_refinement,
    frozen_input_digests,
)
from inequality_mechanisms.experiments.planar_paths.calibration_resources import (
    build_resource_workload,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
    ExpectedGraph,
    ResolveExpectedGraph,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    canonical_bytes as canonical_bytes,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    check_timing_pairs,
    digest_operands,
    validate_execution_operand,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    P05A_PROTOCOL_SHA256,
    P05A_STUDY_ID,
)
from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import (
    TimingProof,
    TimingVerifier,
    timing_proof_event,
)
from inequality_mechanisms.experiments.planar_paths.p05a_work import TimingWorkContract
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol
from inequality_mechanisms.experiments.planar_paths.study_run import Emit

WorkSlot = tuple[str, tuple[str, str, str], RefinementSetting]
WorkContracts = Mapping[WorkSlot, TimingWorkContract]

P05A_REFINEMENT_SCHEMA = "planar.paths.p05a.refinement.v4"
P05A_RAW_ATTEMPT_SCHEMA = "planar.paths.p05a.raw_attempt.v4"
_MEASURED_PHASES = frozenset({"generation", "independent_replay"})
_BINDING_FIELDS = frozenset(
    {
        "study_id",
        "protocol_sha256",
        "run_config_sha256",
        "geometry_sha256",
        "case_bank_sha256",
        "task_bank_sha256",
        "source_revision",
        "execution_sha256",
        "archive_id",
        "cache_regime",
        "workload_sha256",
    }
)


def calibration_workload_sha256(protocol: PlanarProtocol) -> str:
    return digest_operands(
        [
            {
                "key": asdict(work.key),
                "attempt_count": len(work.attempts),
                "roster_sha256": work.roster_sha256,
            }
            for work in build_resource_workload(protocol.config, scope="calibration")
        ]
    )


def _binding(protocol: PlanarProtocol, binding: Mapping[str, Any]) -> None:
    if (
        protocol.config.get("study_id") != P05A_STUDY_ID
        or protocol.digest != P05A_PROTOCOL_SHA256
        or set(binding) != _BINDING_FIELDS
        or binding["study_id"] != P05A_STUDY_ID
        or binding["protocol_sha256"] != protocol.digest
        or binding["workload_sha256"] != calibration_workload_sha256(protocol)
    ):
        raise ValueError("P05A calibration provenance or workload identity differs")
    pinned = protocol.config["upstream"]
    if (
        binding["geometry_sha256"] != pinned["geometry_digest"]
        or binding["task_bank_sha256"]
        != pinned["file_sha256"]["configs/v4/integrated_task_bank_v1.json"]
        or binding["case_bank_sha256"]
        != pinned["file_sha256"]["results/v3_review/v3_6d_span_corpus/registry.json"]
    ):
        raise ValueError("P05A frozen case geometry or task identity differs")
    for name in ("run_config_sha256", "execution_sha256", "source_revision"):
        value = binding[name]
        length = 40 if name == "source_revision" else 64
        if (
            not isinstance(value, str)
            or len(value) != length
            or any(ch not in "0123456789abcdef" for ch in value)
        ):
            raise ValueError(f"P05A invalid {name}")
    if binding["archive_id"] != f"{P05A_STUDY_ID}/p05a_calibration_v1" or not (
        isinstance(binding["cache_regime"], str) and binding["cache_regime"].strip()
    ):
        raise ValueError("P05A calibration archive and cache identity are required")


def bound_raw_attempt(
    observation: Attempt,
    *,
    execution: Mapping[str, Any],
    binding_sha256: str,
    phase: str,
) -> dict[str, Any]:
    if phase not in _MEASURED_PHASES:
        raise ValueError("P05A calibration attempt phase is unknown")
    return {
        "schema_version": P05A_RAW_ATTEMPT_SCHEMA,
        "binding_sha256": binding_sha256,
        "phase": phase,
        "attempt": asdict(observation),
        "execution": dict(execution),
    }


def _read_attempt(
    row: Mapping[str, Any],
    *,
    protocol: PlanarProtocol,
    bound_sha256: str,
    phase: str,
    resolve_graph: ResolveExpectedGraph,
    timing: TimingVerifier | None = None,
) -> Attempt:
    if (
        set(row)
        != {"schema_version", "binding_sha256", "phase", "attempt", "execution"}
        or row["schema_version"] != P05A_RAW_ATTEMPT_SCHEMA
        or row["binding_sha256"] != bound_sha256
        or row["phase"] != phase
    ):
        raise ValueError("P05A raw row has a legacy schema or foreign replay identity")
    operands = dict(row["attempt"])
    operands["key"] = AttemptKey(**operands["key"])
    operands["setting"] = RefinementSetting(**operands["setting"])
    stated = Attempt(**operands)
    if timing is not None and timing.phase not in {"isolated", phase}:
        raise ValueError("P05A calibration verifier phase differs")
    observed = validate_execution_operand(
        protocol,
        stated,
        row["execution"],
        expected_graph=resolve_graph(stated.key, stated.setting),
        timing=timing or TimingVerifier(phase=phase),
    )
    if stated != observed:
        raise ValueError(
            "P05A scored outcome contradicts measured solver status or reason"
        )
    return observed


def reconcile_calibration(
    protocol: PlanarProtocol,
    binding: Mapping[str, Any],
    generation: Iterable[Mapping[str, Any]],
    independent_replay: Iterable[Mapping[str, Any]],
    *,
    generation_graph: ResolveExpectedGraph,
    replay_graph: ResolveExpectedGraph,
    emit_timing: Emit | None = None,
    work_contracts: WorkContracts | None = None,
) -> dict[str, Any]:
    """Recompute all groups from raw attempts, independent of any asserted verdict.

    Source and package authenticity are a prerequisite of a production adapter.
    This operation also serves the isolated numerical and adversarial fixtures.
    """
    _binding(protocol, binding)
    if generation_graph is replay_graph:
        raise ValueError("P05A generation and replay require separate graph caches")
    identity = digest_operands(dict(binding))
    inputs = frozen_input_digests(protocol, contract_sha256=binding["workload_sha256"])

    def index(
        rows: Iterable[Mapping[str, Any]],
        phase: str,
        resolve_graph: ResolveExpectedGraph,
    ) -> tuple[dict[tuple[AttemptKey, RefinementSetting], tuple[Attempt, str]], bool]:
        materialized = tuple(rows)

        def report(
            graph: ExpectedGraph, key: AttemptKey, horizon: int, proof: TimingProof
        ) -> None:
            if emit_timing is not None:
                emit_timing(
                    timing_proof_event(graph, key, horizon, proof) | {"phase": phase}
                )

        fallback = TimingVerifier(phase=phase, on_proof=report if emit_timing else None)
        verifiers: dict[WorkSlot, TimingVerifier] = {}

        def verifier(row: Mapping[str, Any]) -> TimingVerifier:
            key = AttemptKey(**row["attempt"]["key"])
            if work_contracts is None or not key.timed:
                return fallback
            setting = RefinementSetting(**row["attempt"]["setting"])
            task = key.case_id, key.bank_id, key.task_id
            slot = phase, task, setting
            if slot not in verifiers:
                work = work_contracts.get(slot)
                if (
                    type(work) is not TimingWorkContract
                    or work.phase != phase
                    or work.source_revision != binding["source_revision"]
                    or work.execution_sha256 != binding["execution_sha256"]
                    or work.run_id != binding["archive_id"].rsplit("/", 1)[-1]
                    or setting.timed_ticks is None
                ):
                    raise ValueError("P05A calibration work missing or misbound")
                work.check_input(
                    *task, setting.grid_n, setting.edge_samples, setting.timed_ticks
                )
                verifiers[slot] = work.new_verifier(report if emit_timing else None)
            return verifiers[slot]

        def paired_claims() -> Iterator[tuple[Hashable, Mapping[str, Any]]]:
            for raw in materialized:
                if (
                    raw.get("schema_version") != P05A_RAW_ATTEMPT_SCHEMA
                    or raw.get("phase") != phase
                    or raw.get("binding_sha256") != identity
                ):
                    raise ValueError(
                        "P05A raw row has a legacy schema or foreign replay identity"
                    )
                key = AttemptKey(**raw["attempt"]["key"])
                if key.timed:
                    setting = RefinementSetting(**raw["attempt"]["setting"])
                    execution = raw["execution"]
                    slot = (
                        key.case_id,
                        key.bank_id,
                        key.task_id,
                        key.arm_id,
                        key.domain_id,
                        setting,
                        execution["graph"]["sha256"],
                    )
                    yield slot, execution["witness"]

        paired = check_timing_pairs(paired_claims())
        found = {}

        for row in materialized:
            attempt = _read_attempt(
                row,
                protocol=protocol,
                bound_sha256=identity,
                phase=phase,
                resolve_graph=resolve_graph,
                timing=verifier(row),
            )
            key = (attempt.key, attempt.setting)
            if key in found:
                raise ValueError(f"P05A duplicate {phase} slot")
            if inputs.get(attempt.key) != attempt.input_sha256:
                raise ValueError(f"P05A changed frozen {phase} operands")
            found[key] = attempt, digest_operands(row["execution"])
        return found, paired

    original, generation_paired = index(generation, "generation", generation_graph)
    replayed, replay_paired = index(
        independent_replay, "independent_replay", replay_graph
    )
    if original != replayed:
        raise ValueError(
            "P05A independent replay changed or omitted a calibration slot"
        )
    result = evaluate_refinement(
        (entry[0] for entry in original.values()), inputs, protocol.config
    )
    if (
        result["expected_primary_attempts"] != 2160
        or result["expected_timed_attempts"] != 720
        or len(result["comparisons"]) != 40
    ):
        raise ValueError(
            "P05A calibration denominator or comparison group inventory changed"
        )
    eligibility = protocol.config["deterministic_selection"]
    selected = RefinementSetting(eligibility["grid_n"], eligibility["edge_samples"])
    settings = {setting for key, setting in original if not key.timed}
    if selected != RefinementSetting(65, 32):
        raise ValueError(
            "P05A deterministic setting differs from the frozen primary anchor"
        )
    paired = generation_paired and replay_paired
    if result["status"] == "pass" and not paired:
        result["status"] = "incomplete_execution"
    complete = result["status"] == "pass" and selected in settings
    rows_digest = digest_operands(
        [
            {"attempt": asdict(original[key][0]), "execution_sha256": original[key][1]}
            for key in sorted(
                original,
                key=lambda item: (
                    item[0],
                    item[1].grid_n,
                    item[1].edge_samples,
                    item[1].timed_ticks or 0,
                ),
            )
        ]
    )
    return result | {
        "schema_version": P05A_REFINEMENT_SCHEMA,
        "timing_policy_pairs_complete": paired,
        "binding": dict(binding),
        "binding_sha256": identity,
        "raw_scientific_rows_sha256": rows_digest,
        "selected_setting": asdict(selected) if complete else None,
    }
