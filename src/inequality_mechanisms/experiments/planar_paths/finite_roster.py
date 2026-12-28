"""Exact, pre-lattice dispatch for the two finite 2R families."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypeAlias

from .p05a_protocol import P05A_PROTOCOL_SHA256, P05A_STUDY_ID
from .p05a_work import TimingWorkContract
from .protocol import PlanarProtocol

BatchSpec: TypeAlias = tuple[int, int, int | None, str]
Task: TypeAlias = tuple[str, str]
DESIGN_SHA256 = "6b92086bc9d8b7f9cd5a860718d52bcc0e0ddafb0656a736ce4479ef12634f24"
CASES = ("span_j1_095_j2_095", "span_j1_145_j2_145", "span_j1_175_j2_175")
B_TASK = (CASES[-1], "application", "application_000")
ARMS = ("fourbar", "span_matched_gearbox", "identity_on_shared_q")
DOMAINS = ("historical_b", "full_paired")
R_TASKS = frozenset(
    (bank, f"{bank}_{index:03d}")
    for bank in ("neutral", "application")
    for index in range(4)
)


def batch_plan(study: str, *, fixture: bool = False) -> tuple[BatchSpec, ...]:
    """Read-only dispatch inventory. A fixture cannot select a production cell."""
    if type(fixture) is not bool:
        raise ValueError("finite fixture mode must be explicit")
    if study == "B":
        grid, edge, horizons = (5, 4, (16, 8)) if fixture else (65, 32, (256, 128))
        return tuple((grid, edge, ticks, B_TASK[0]) for ticks in horizons)
    if study == "R":
        if fixture:
            return ((5, 4, None, B_TASK[0]),)
        return tuple(
            (grid, edge, None, case)
            for grid, edge in ((33, 16), (65, 16), (65, 32))
            for case in CASES
        )
    raise ValueError("unknown finite study")


def scoped_tasks(study: str, fixture: bool) -> frozenset[Task]:
    return frozenset({B_TASK[1:]}) if fixture or study == "B" else R_TASKS


def check_dispatch(
    protocol: PlanarProtocol,
    study: str,
    spec: BatchSpec,
    *,
    fixture: bool,
    primary: bool,
    timed: bool,
    work: Mapping[tuple[str, str, str], TimingWorkContract] | None,
) -> frozenset[Task]:
    """Bind exactly the authorized family before building any lattice."""
    grid, edge, ticks, _ = spec
    matrix = protocol.config["matrix"]
    allowed = matrix["scopes"]["calibration"]
    if (
        protocol.config["study_id"] != P05A_STUDY_ID
        or protocol.digest != P05A_PROTOCOL_SHA256
        or type(grid) is not int
        or type(edge) is not int
        or (ticks is not None and type(ticks) is not int)
        or spec not in batch_plan(study, fixture=fixture)
        or primary is not (study == "R")
        or timed is not (study == "B")
        or tuple(matrix["arm_ids"]) != ARMS
        or tuple(matrix["domain_ids"]) != DOMAINS
        or set(allowed["case_ids"]) != set(CASES)
        or {
            (bank, task)
            for bank, tasks in allowed["task_ids_by_bank"].items()
            for task in tasks
        }
        != R_TASKS
    ):
        raise ValueError("finite dispatch differs from the registered roster")
    if study == "B":
        if work is None or set(work) != {B_TASK} or ticks is None:
            raise ValueError("finite timing requires exactly one bound task")
        contract = work[B_TASK]
        contract.check_input(*B_TASK, grid, edge, ticks)
        if contract.run_id != ("fixture_b_01" if fixture else "p05b_timed_01"):
            raise ValueError("finite timing cannot use another study's work")
    elif work is not None:
        raise ValueError("primary-only work cannot carry a timing contract")
    return scoped_tasks(study, fixture)
