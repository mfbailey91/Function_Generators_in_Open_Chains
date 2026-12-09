"""OMPL geometric PRM planner adapter (Sprint V3.5 / V3-504)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from typing import Any

from inequality_mechanisms.adapters.ompl._availability import require_ompl
from inequality_mechanisms.adapters.ompl.planner_base import (
    solve_configured_ompl_session,
)
from inequality_mechanisms.adapters.ompl.session import (
    OmplAdapterConfig,
    OmplSolveSession,
    build_ompl_session,
    configure_goal,
)
from inequality_mechanisms.core.goals import GoalStateGenerator
from inequality_mechanisms.core.planner import PlannerCapabilities, PlannerLifecycle
from inequality_mechanisms.core.problem import PlanningProblem
from inequality_mechanisms.core.results import PlanningResult, PlanningStatus


@dataclass(frozen=True, slots=True)
class _BufferedTraceRecord:
    family: str
    phase: str
    event_type: str
    payload: dict[str, Any]


@dataclass(slots=True)
class _TraceBuffer:
    """Keep one candidate's OMPL trace private until result selection."""

    records: list[_BufferedTraceRecord] = field(default_factory=list)

    def record(
        self,
        *,
        family: str,
        phase: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        self.records.append(
            _BufferedTraceRecord(
                family=str(family),
                phase=str(phase),
                event_type=str(event_type),
                payload=dict(payload or {}),
            )
        )


def _replay_selected_trace(
    buffers: list[_TraceBuffer],
    *,
    selected_index: int,
    candidate_ids: list[str],
    trace_sink: Any | None,
) -> None:
    """Publish exactly one final snapshot for the selected PRM attempt."""
    if trace_sink is None:
        return
    if len(buffers) != len(candidate_ids):
        raise RuntimeError("OMPL PRM candidate trace count does not match goal count")
    if not 0 <= selected_index < len(buffers):
        raise RuntimeError("OMPL PRM selected trace index is out of bounds")
    for index, buffer in enumerate(buffers):
        if len(buffer.records) != 1:
            raise RuntimeError(
                "OMPL PRM candidate trace must contain exactly one final snapshot; "
                f"attempt {index} contained {len(buffer.records)} records"
            )
        if buffer.records[0].event_type != "planner_data_final":
            raise RuntimeError(
                "OMPL PRM candidate trace contained a non-final snapshot event"
            )

    selected = buffers[selected_index].records[0]
    payload = dict(selected.payload)
    payload.update(
        {
            "ompl_prm_sequential_selected": True,
            "ompl_prm_sequential_attempt_index": selected_index,
            "ompl_prm_goal_sample_id": candidate_ids[selected_index],
        }
    )
    trace_sink.record(
        family=selected.family,
        phase=selected.phase,
        event_type=selected.event_type,
        payload=payload,
    )


def _merge_sequential_results(
    results: list[PlanningResult],
    *,
    source_session: OmplSolveSession,
    wall_s: float,
) -> PlanningResult:
    """Merge sequential single-goal PRM attempts without hiding their cost."""

    def _successful_cost(item: tuple[int, PlanningResult]) -> float:
        cost = item[1].objective_cost
        if cost is None:
            raise RuntimeError("successful PRM result is missing objective cost")
        return float(cost)

    indexed_successes = [
        (index, result)
        for index, result in enumerate(results)
        if result.status == PlanningStatus.SUCCESS and result.objective_cost is not None
    ]
    if indexed_successes:
        selected_index, best = min(
            indexed_successes,
            key=_successful_cost,
        )
    elif results:
        selected_index, best = len(results) - 1, results[-1]
    else:
        raise RuntimeError("OMPL PRM sequential solve produced no results")

    attempts = len(results)
    successes = len(indexed_successes)
    generated = int(source_session.goal_metadata["goal_samples_generated"])
    accepted = int(source_session.goal_metadata["goal_samples_accepted"])
    candidate_ids = [
        str(candidate.provenance.get("goal_sample_id", f"candidate_{index}"))
        for index, candidate in enumerate(source_session.candidates)
    ]
    statuses = [result.status.value for result in results]
    costs = [result.objective_cost for result in results]
    aggregate_budget_s = attempts * float(source_session.solve_time_s)

    metrics = dict(best.planner_metrics)
    ompl_metrics = dict(metrics.get("ompl") or {})
    ompl_metrics.update(source_session.goal_metadata)
    ompl_metrics["direct_connector_available"] = source_session.ompl_metrics.get(
        "direct_connector_available"
    )
    ompl_metrics["ompl_prm_sequential_goal_states"] = True
    ompl_metrics["ompl_prm_sequential_attempts"] = attempts
    ompl_metrics["ompl_prm_sequential_successes"] = successes
    ompl_metrics["ompl_prm_selected_attempt_index"] = selected_index
    ompl_metrics["ompl_prm_attempt_statuses"] = statuses
    ompl_metrics["ompl_prm_attempt_objective_costs"] = costs
    ompl_metrics["ompl_prm_candidate_goal_sample_ids"] = candidate_ids
    ompl_metrics["ompl_prm_solve_time_budget_policy"] = "per_represented_goal"
    ompl_metrics["ompl_prm_aggregate_solve_time_budget_s"] = aggregate_budget_s
    metrics["ompl"] = ompl_metrics
    # Keep the established worker-level keys while also recording them in the
    # OMPL namespace used by direct adapter consumers.
    metrics["ompl_prm_sequential_goal_states"] = True
    metrics["ompl_prm_sequential_attempts"] = attempts
    metrics["ompl_prm_sequential_successes"] = successes

    extras = dict(best.provenance.extras)
    extras["ompl_prm_sequential_goal_states"] = True
    extras["ompl_prm_multi_goalstates_workaround"] = (
        "OMPL PRM native multi-GoalStates solve can deadlock under nanobind "
        "while a worker thread reacquires the Python GIL; the adapter evaluates "
        "the frozen represented goal set via sequential single-goal solves"
    )
    extras["ompl_prm_goal_samples_generated"] = generated
    extras["ompl_prm_goal_samples_accepted"] = accepted
    extras["ompl_prm_candidate_goal_sample_ids"] = candidate_ids
    extras["ompl_prm_solve_time_budget_policy"] = "per_represented_goal"
    extras["ompl_prm_aggregate_solve_time_budget_s"] = aggregate_budget_s

    source_counters = source_session.counters
    source_state_checks = source_session.presearch_state_checks
    source_motion_checks = source_session.direct_checks
    if source_counters is not None:
        source_state_checks += source_counters.state_checks
        source_motion_checks += source_counters.motion_checks
    query_s = sum((result.query_time_s or 0.0) for result in results)
    return replace(
        best,
        total_wall_time_s=float(wall_s),
        query_time_s=float(query_s),
        task_class=source_session.task_class or best.task_class,
        planner_metrics=metrics,
        provenance=replace(best.provenance, extras=extras),
        state_validity_checks=source_state_checks
        + sum((result.state_validity_checks or 0) for result in results),
        motion_validity_checks=source_motion_checks
        + sum((result.motion_validity_checks or 0) for result in results),
    )


@dataclass(frozen=True, slots=True)
class OmplPRMPlanner:
    """Thin Version 3 adapter around OMPL geometric ``PRM``.

    Lifecycle is ``SINGLE_QUERY`` in V3.5 (no amortized multi-query claims).
    Nearest-neighbor distance inside OMPL is Euclidean in ``U`` and is declared
    in provenance / metrics as ``nn_distance: euclidean_u``. Reported path cost
    uses actuator-travel along the returned polyline.
    """

    seed: int = 0
    max_goal_candidates: int = 8
    goal_generator: GoalStateGenerator | None = None
    solve_time_s: float = 2.0
    max_nearest_neighbors: int | None = 10
    repetition_index: int = 0
    code_revision: str | None = None
    lifecycle: PlannerLifecycle = PlannerLifecycle.SINGLE_QUERY
    trace_sink: Any | None = None

    @property
    def planner_id(self) -> str:
        """Stable planner registry name."""
        return "ompl_prm"

    @property
    def capabilities(self) -> PlannerCapabilities:
        """Declare stochastic OMPL PRM capabilities for the V3.5 wrapper."""
        return PlannerCapabilities(
            deterministic=False,
            reproducible_with_seed=False,
            multi_query=False,
            optimizing=False,
            probabilistically_complete=None,
            asymptotically_optimal=None,
            requires_metric_space=True,
            supports_optimization_objective=True,
            supports_goal_region=True,
            supports_goal_sampling=True,
            supports_multi_start=False,
            supports_path_constraints=False,
            supports_approximate_solution=False,
            supports_incremental_solutions=False,
            reports_graph_exploration=False,
            supports_exact_start=True,
        )

    def solve(self, problem: PlanningProblem) -> PlanningResult:
        """Solve via OMPL PRM and return a Version 3 ``PlanningResult``.

        The nanobind OMPL build can deadlock when PRM receives a native
        ``GoalStates`` containing more than one Python-backed validity target.
        Such represented goal sets are therefore frozen once and evaluated as
        sequential single-goal PRM queries. The aggregate result retains the
        original goal counts, every attempt status, and the total work.
        """
        _ob, og = require_ompl()
        knn = self.max_nearest_neighbors

        def _make(si: Any) -> Any:
            planner = og.PRM(si)
            if knn is not None and hasattr(planner, "setMaxNearestNeighbors"):
                planner.setMaxNearestNeighbors(int(knn))
            return planner

        config = OmplAdapterConfig(
            planner_id=self.planner_id,
            seed=self.seed,
            repetition_index=self.repetition_index,
            code_revision=self.code_revision,
            goal_generator=self.goal_generator,
            max_goal_candidates=self.max_goal_candidates,
            solve_time_s=self.solve_time_s,
            extras_base={
                "ompl_planner": "PRM",
                "family_metrics": {"max_nearest_neighbors": knn},
            },
            trace_sink=self.trace_sink,
        )
        session = build_ompl_session(problem, config)
        if session.early_result is not None:
            return session.early_result
        configure_goal(session, frozen_candidates=None)
        if session.early_result is not None:
            return session.early_result
        if len(session.candidates) <= 1:
            return solve_configured_ompl_session(session, make_planner=_make)

        results: list[PlanningResult] = []
        trace_buffers: list[_TraceBuffer] = []
        for candidate in session.candidates:
            trace_buffer = _TraceBuffer() if self.trace_sink is not None else None
            candidate_config = replace(config, trace_sink=trace_buffer)
            candidate_session = build_ompl_session(problem, candidate_config)
            if candidate_session.early_result is None:
                configure_goal(candidate_session, frozen_candidates=(candidate,))
                # The source session already performed and counted validity
                # checks for every generated candidate. Frozen configuration
                # allocates the accepted goal state but does not revalidate it;
                # only the repeated start-state check belongs to this attempt.
                candidate_session.presearch_state_checks = 1
            results.append(
                solve_configured_ompl_session(
                    candidate_session,
                    make_planner=_make,
                )
            )
            if trace_buffer is not None:
                trace_buffers.append(trace_buffer)
        merged = _merge_sequential_results(
            results,
            source_session=session,
            wall_s=time.perf_counter() - session.t0,
        )
        merged_ompl = merged.planner_metrics["ompl"]
        selected_index = int(merged_ompl["ompl_prm_selected_attempt_index"])
        candidate_ids = [
            str(candidate.provenance.get("goal_sample_id", f"candidate_{index}"))
            for index, candidate in enumerate(session.candidates)
        ]
        _replay_selected_trace(
            trace_buffers,
            selected_index=selected_index,
            candidate_ids=candidate_ids,
            trace_sink=self.trace_sink,
        )
        return merged
