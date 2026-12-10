"""Run the guarded V4.7 population campaign from calibration to confirmation."""

from __future__ import annotations

import fcntl
import math
import os
import stat
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from inequality_mechanisms.analysis.v4.population_descriptor_confirmation import (
    evaluate_population_descriptor_confirmation,
    freeze_population_descriptor_models,
    verify_population_descriptor_model_freeze,
)
from inequality_mechanisms.analysis.v4.population_outcomes import (
    analyze_population_outcomes,
)
from inequality_mechanisms.audits.v4_4_artifact import (
    inventory_digest,
    read_json_text,
    strict_json,
)
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    project_population_budget,
)
from inequality_mechanisms.experiments.v4.population_campaign_calibration import (
    compare_calibration_observations,
    heldout_claim_sensitivity,
    phase_calibration_observations,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    ALL_COLUMNS,
    CAMPAIGN_ID,
    NUMERICAL_COLUMNS,
    PopulationPhase,
    calibration_phases,
    fine_calibration_columns,
    freeze_numerical_choice,
    population_digest,
    post_calibration_phases,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    PopulationCampaign,
    PopulationCampaignError,
    publish_population_bytes,
    publish_population_json,
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PopulationPhaseProgress,
    _peak_rss_bytes,
)
from inequality_mechanisms.visualization.v4.paired_population import (
    plot_population_descriptors,
    plot_population_effects,
    render_population_readout,
)

_RESOURCE_LOG = "resources.jsonl"
_PHASE_MANIFEST = "phase_manifest.json"
_INTERRUPT_AFTER_EMISSIONS = 64
_PILOT_INTERRUPTION_REPORT = "pilot_interruption.json"
_RESOURCE_LOG_LIMIT = 8 * 1024**2
_RESOURCE_EVENT_FIELDS = {
    "schema_version",
    "campaign_id",
    "source_revision",
    "run_id",
    "run_state",
    "event",
    "total_cpu_seconds",
    "total_wall_seconds",
    "peak_rss_bytes",
    "phase",
}
_RESOURCE_START_FIELDS = _RESOURCE_EVENT_FIELDS | {
    "run_base_cpu_seconds",
    "run_authorized_cpu_seconds",
}


def _tree_inventory(root: Path, *, hash_contents: bool) -> list[dict[str, Any]]:
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise PopulationCampaignError("population campaign contains a symlink")
        if path.is_dir() or (hash_contents and path == root / "manifest.json"):
            continue
        if not path.is_file():
            raise PopulationCampaignError(
                "population campaign contains a non-regular member"
            )
        record: dict[str, Any] = {
            "path": path.relative_to(root).as_posix(),
            "byte_count": path.stat().st_size,
        }
        if hash_contents:
            record["sha256"] = sha256_file(path)
        files.append(record)
    return files


class UnknownPopulationCpuUsage(PopulationCampaignError):
    """A terminated run has CPU after its last durable checkpoint."""

    def __init__(
        self,
        run_id: str,
        *,
        last_known_cpu_seconds: float,
        last_known_remaining_cpu_seconds: float,
        detail: str,
    ) -> None:
        super().__init__(detail)
        self.run_id = run_id
        self.last_known_cpu_seconds = last_known_cpu_seconds
        self.last_known_remaining_cpu_seconds = last_known_remaining_cpu_seconds


@dataclass(frozen=True, slots=True)
class PopulationResourceHistory:
    """Authenticated cumulative resource state at one journal boundary."""

    total_cpu_seconds: float
    total_wall_seconds: float
    peak_rss_bytes: int
    active_run_id: str | None
    terminal_state: str | None
    terminal_event: str | None
    event_count: int


def _valid_resource_run_id(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 32
        and all(character in "0123456789abcdef" for character in value)
    )


def _finite_nonnegative(value: Any, *, label: str) -> float:
    if isinstance(value, bool) or type(value) not in (int, float):
        raise PopulationCampaignError(
            f"resource {label} must be finite and nonnegative"
        )
    try:
        normalized = float(value)
    except OverflowError as exc:
        raise PopulationCampaignError(
            f"resource {label} must be finite and nonnegative"
        ) from exc
    if not math.isfinite(normalized) or normalized < 0.0:
        raise PopulationCampaignError(
            f"resource {label} must be finite and nonnegative"
        )
    return normalized


def _acquire_resource_lock(path: Path) -> int:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise PopulationCampaignError("resource log must be a regular file")
    try:
        descriptor = os.open(
            path, os.O_CREAT | os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW, 0o644
        )
    except OSError as exc:
        raise PopulationCampaignError(
            "resource log could not be opened safely"
        ) from exc
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise PopulationCampaignError("resource log must be a regular file")
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        os.close(descriptor)
        raise PopulationCampaignError(
            "another population resource run is already active"
        ) from exc
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _read_resource_history(
    campaign: PopulationCampaign,
    data: bytes,
    *,
    require_completion_boundary: bool = False,
) -> PopulationResourceHistory:
    if len(data) > _RESOURCE_LOG_LIMIT:
        raise PopulationCampaignError("resource log exceeds its limit")
    prior_attempt = campaign.prior_attempt_total_cpu_seconds
    prior_cpu = float(
        campaign.geometry_cpu_seconds if prior_attempt is None else prior_attempt
    )
    prior_wall = 0.0
    prior_rss = 0
    active_run: str | None = None
    boundary_seen = False
    terminal_state: str | None = None
    terminal_event: str | None = None
    event_count = 0
    torn = bool(data) and not data.endswith(b"\n")
    complete = data if not torn else data[: data.rfind(b"\n") + 1]
    for line in complete.splitlines():
        try:
            event = read_json_text(line.decode())
        except (UnicodeDecodeError, ValueError) as exc:
            raise PopulationCampaignError(
                "resource journal contains invalid JSON"
            ) from exc
        if not isinstance(event, Mapping):
            raise PopulationCampaignError("resource journal event must be an object")
        state = event.get("run_state")
        expected_fields = (
            _RESOURCE_START_FIELDS if state == "started" else _RESOURCE_EVENT_FIELDS
        )
        if (
            set(event) != expected_fields
            or event.get("schema_version") != "v4.7.population_resource_checkpoint.v1"
            or event.get("source_revision") != campaign.source_revision
            or event.get("campaign_id") != CAMPAIGN_ID
            or not isinstance(event.get("event"), str)
            or not event["event"]
            or (
                event.get("phase") is not None
                and not isinstance(event.get("phase"), Mapping)
            )
        ):
            raise PopulationCampaignError(
                "resource journal schema, identity, or event changed"
            )
        cpu = _finite_nonnegative(event.get("total_cpu_seconds"), label="CPU seconds")
        wall = _finite_nonnegative(
            event.get("total_wall_seconds"), label="wall seconds"
        )
        rss_value = event.get("peak_rss_bytes")
        if isinstance(rss_value, bool) or type(rss_value) is not int or rss_value < 0:
            raise PopulationCampaignError(
                "resource peak RSS must be a nonnegative integer"
            )
        if cpu < prior_cpu or wall < prior_wall or rss_value < prior_rss:
            raise PopulationCampaignError("resource journal usage regressed")
        run_id = event.get("run_id")
        if state == "started":
            run_base_cpu = _finite_nonnegative(
                event.get("run_base_cpu_seconds"), label="run base CPU seconds"
            )
            run_authorized_cpu = _finite_nonnegative(
                event.get("run_authorized_cpu_seconds"),
                label="run authorized CPU seconds",
            )
            if (
                active_run is not None
                or not _valid_resource_run_id(run_id)
                or event.get("event") != "run_started"
                or event.get("phase") is not None
                or run_base_cpu != prior_cpu
                or run_authorized_cpu
                != max(
                    0.0,
                    float(campaign.design["max_cpu_seconds"]) - prior_cpu,
                )
            ):
                raise PopulationCampaignError("resource run start identity changed")
            active_run = run_id
            boundary_seen = False
        elif state in {"active", "completion_boundary", "settled"}:
            if run_id != active_run or not _valid_resource_run_id(run_id):
                raise PopulationCampaignError(
                    "resource event is outside its active run"
                )
            if state == "completion_boundary":
                if (
                    boundary_seen
                    or event.get("event") != "run_completion_boundary"
                    or event.get("phase") is not None
                ):
                    raise PopulationCampaignError(
                        "resource completion boundary changed"
                    )
                boundary_seen = True
            if state == "settled":
                if event.get("phase") is not None:
                    raise PopulationCampaignError(
                        "settled resource event retains a phase snapshot"
                    )
                active_run = None
                boundary_seen = False
        else:
            raise PopulationCampaignError("resource run state changed")
        prior_cpu = cpu
        prior_wall = wall
        prior_rss = rss_value
        terminal_state = str(state)
        terminal_event = str(event["event"])
        event_count += 1
    completed = (
        not torn
        and active_run is not None
        and terminal_state == "completion_boundary"
        and terminal_event == "run_completion_boundary"
    )
    if require_completion_boundary:
        if not completed:
            raise PopulationCampaignError(
                "completed campaign lacks a terminal resource completion boundary"
            )
    elif torn or active_run is not None:
        remaining = max(
            0.0,
            float(campaign.design["max_cpu_seconds"]) - prior_cpu,
        )
        raise UnknownPopulationCpuUsage(
            active_run or "torn_resource_log",
            last_known_cpu_seconds=prior_cpu,
            last_known_remaining_cpu_seconds=remaining,
            detail=(
                "resource log has a nonempty torn tail"
                if torn
                else "prior process ended without a durable CPU settlement"
            ),
        )
    return PopulationResourceHistory(
        total_cpu_seconds=prior_cpu,
        total_wall_seconds=prior_wall,
        peak_rss_bytes=prior_rss,
        active_run_id=active_run,
        terminal_state=terminal_state,
        terminal_event=terminal_event,
        event_count=event_count,
    )


def read_population_resource_history(
    campaign: PopulationCampaign, *, require_completion_boundary: bool
) -> PopulationResourceHistory:
    """Read one bounded journal without acquiring or changing its writer lock."""
    path = campaign.root / _RESOURCE_LOG
    if path.resolve() != path or path.is_symlink() or not path.is_file():
        raise PopulationCampaignError("resource log must be a regular exact-path file")
    with path.open("rb") as stream:
        data = stream.read(_RESOURCE_LOG_LIMIT + 1)
    return _read_resource_history(
        campaign,
        data,
        require_completion_boundary=require_completion_boundary,
    )


def verify_completed_population_resources(
    campaign: PopulationCampaign, manifest: Mapping[str, Any]
) -> PopulationResourceHistory:
    """Bind a complete manifest to its terminal append-only resource record."""
    history = read_population_resource_history(
        campaign, require_completion_boundary=True
    )
    boundary = manifest.get("resource_completion_boundary")
    total_cpu = _finite_nonnegative(
        manifest.get("total_cpu_seconds"), label="manifest CPU seconds"
    )
    total_wall = _finite_nonnegative(
        manifest.get("total_wall_seconds"), label="manifest wall seconds"
    )
    peak_rss = manifest.get("peak_rss_bytes")
    if (
        manifest.get("source_revision") != campaign.source_revision
        or not isinstance(boundary, Mapping)
        or set(boundary)
        != {
            "run_id",
            "event",
            "total_cpu_seconds",
            "total_wall_seconds",
            "peak_rss_bytes",
        }
    ):
        raise PopulationCampaignError(
            "population resource boundary or terminal totals changed"
        )
    boundary_cpu = _finite_nonnegative(
        boundary.get("total_cpu_seconds"), label="boundary CPU seconds"
    )
    boundary_wall = _finite_nonnegative(
        boundary.get("total_wall_seconds"), label="boundary wall seconds"
    )
    boundary_rss = boundary.get("peak_rss_bytes")
    if (
        boundary.get("run_id") != history.active_run_id
        or boundary.get("event") != "run_completion_boundary"
        or boundary_cpu != history.total_cpu_seconds
        or boundary_wall != history.total_wall_seconds
        or isinstance(boundary_rss, bool)
        or type(boundary_rss) is not int
        or boundary_rss != history.peak_rss_bytes
        or total_cpu < history.total_cpu_seconds
        or total_wall < history.total_wall_seconds
        or isinstance(peak_rss, bool)
        or type(peak_rss) is not int
        or peak_rss < history.peak_rss_bytes
        or peak_rss
        > int(campaign.ram_capacity_bytes * float(campaign.design["max_ram_fraction"]))
    ):
        raise PopulationCampaignError(
            "population resource boundary or terminal totals changed"
        )
    return history


class _Budget:
    def __init__(
        self, campaign: PopulationCampaign, *, stop_requested: Callable[[], bool]
    ):
        self.campaign = campaign
        self.path = campaign.root / _RESOURCE_LOG
        self.operator_stop = stop_requested
        self._start_cpu = time.process_time()
        self._start_wall = time.monotonic()
        self._resource_lock_descriptor: int | None = _acquire_resource_lock(self.path)
        try:
            descriptor = self._resource_lock_descriptor
            if descriptor is None:
                raise AssertionError("resource lock descriptor was not retained")
            with os.fdopen(os.dup(descriptor), "rb") as stream:
                data = stream.read(_RESOURCE_LOG_LIMIT + 1)
            history = _read_resource_history(campaign, data)
            self.prior_cpu = history.total_cpu_seconds
            self.prior_wall = history.total_wall_seconds
            self.prior_peak_rss = history.peak_rss_bytes
            self.run_id = uuid.uuid4().hex
            self._settled = False
            self._completion_boundary: dict[str, Any] | None = None
            self._append(
                "run_started",
                run_state="started",
                extra={
                    "run_base_cpu_seconds": self.prior_cpu,
                    "run_authorized_cpu_seconds": max(
                        0.0,
                        float(campaign.design["max_cpu_seconds"]) - self.prior_cpu,
                    ),
                },
            )
        except BaseException:
            self._release_resource_lock()
            raise

    @property
    def cpu_seconds(self) -> float:
        return self.prior_cpu + time.process_time() - self._start_cpu

    @property
    def wall_seconds(self) -> float:
        return self.prior_wall + time.monotonic() - self._start_wall

    @property
    def peak_rss_bytes(self) -> int:
        return max(self.prior_peak_rss, _peak_rss_bytes())

    @property
    def completion_boundary_record(self) -> Mapping[str, Any]:
        if self._completion_boundary is None:
            raise PopulationCampaignError(
                "campaign finalization lacks its resource completion boundary"
            )
        return dict(self._completion_boundary)

    @property
    def artifact_bytes(self) -> int:
        return sum(
            item["byte_count"]
            for item in _tree_inventory(self.campaign.root, hash_contents=False)
        )

    def should_stop(self) -> bool:
        return self.operator_stop() or self.cpu_seconds >= float(
            self.campaign.design["max_cpu_seconds"]
        )

    def _append(
        self,
        event: str,
        *,
        run_state: str,
        snapshot: Mapping[str, Any] | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        manifest = self.campaign.root / "manifest.json"
        if manifest.exists() or manifest.is_symlink():
            raise PopulationCampaignError(
                "completed campaign resource evidence is immutable"
            )
        report = {
            "schema_version": "v4.7.population_resource_checkpoint.v1",
            "campaign_id": CAMPAIGN_ID,
            "source_revision": self.campaign.source_revision,
            "run_id": self.run_id,
            "run_state": run_state,
            "event": event,
            "total_cpu_seconds": self.cpu_seconds,
            "total_wall_seconds": self.wall_seconds,
            "peak_rss_bytes": self.peak_rss_bytes,
            "phase": None if snapshot is None else dict(snapshot),
        }
        if extra is not None:
            report.update(extra)
        record = (strict_json(report, indent=None) + "\n").encode()
        descriptor = self._resource_lock_descriptor
        if descriptor is None:
            raise PopulationCampaignError("resource log is not locked")
        with os.fdopen(os.dup(descriptor), "ab") as stream:
            if os.fstat(stream.fileno()).st_size + len(record) > _RESOURCE_LOG_LIMIT:
                raise PopulationCampaignError(
                    "population resource log exceeded its cap"
                )
            stream.write(record)
            stream.flush()
            os.fsync(stream.fileno())
        return report

    def _release_resource_lock(self) -> None:
        descriptor = self._resource_lock_descriptor
        if descriptor is None:
            return
        self._resource_lock_descriptor = None
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)

    def checkpoint(self, event: str, snapshot: Mapping[str, Any] | None = None) -> None:
        if self._settled:
            raise PopulationCampaignError("settled resource run cannot checkpoint")
        self._append(event, run_state="active", snapshot=snapshot)

    def completion_boundary(self) -> None:
        if self._settled:
            raise PopulationCampaignError("settled resource run cannot complete")
        if self._completion_boundary is not None:
            raise PopulationCampaignError("resource completion boundary already exists")
        self._completion_boundary = self._append(
            "run_completion_boundary", run_state="completion_boundary"
        )

    def settle(self, event: str) -> None:
        if self._settled:
            return
        self._append(event, run_state="settled")
        self._settled = True
        self._release_resource_lock()

    def finish_completed(self) -> None:
        manifest = self.campaign.root / "manifest.json"
        if manifest.is_symlink() or not manifest.is_file():
            raise PopulationCampaignError("completed resource run lacks its manifest")
        self._settled = True
        self._release_resource_lock()


class IncompletePopulationCampaign(RuntimeError):
    def __init__(self, detail: Mapping[str, Any]):
        super().__init__(str(detail["reason"]))
        self.detail = dict(detail)


def _write_report(
    campaign: PopulationCampaign,
    filename: str,
    produce: Callable[[], Mapping[str, Any]],
) -> dict[str, Any]:
    path = campaign.root / filename
    if path.exists() or path.is_symlink():
        result = read_population_json(path)
        if (
            set(result) != {"design_digest", "payload", "sha256"}
            or result["design_digest"] != campaign.design_digest
            or result["sha256"] != population_digest(result["payload"])
        ):
            raise PopulationCampaignError(f"stored report identity changed: {filename}")
        return dict(result["payload"])
    payload = dict(produce())
    publish_population_json(
        path,
        {
            "design_digest": campaign.design_digest,
            "payload": payload,
            "sha256": population_digest(payload),
        },
    )
    return payload


def _execute_phase(
    campaign: PopulationCampaign,
    phase: PopulationPhase,
    *,
    config_digest: str,
    budget: _Budget,
    on_progress: Callable[[Mapping[str, Any]], None],
    interrupt_after_emissions: int | None = None,
) -> dict[str, Any]:
    def progressed(progress: PopulationPhaseProgress) -> None:
        data = progress.to_dict()
        budget.checkpoint("phase_progress", data)
        on_progress(data)

    remaining_cpu_seconds = (
        float(campaign.design["max_cpu_seconds"]) - budget.cpu_seconds
    )
    remaining_artifact_bytes = (
        int(campaign.design["max_artifact_bytes"]) - budget.artifact_bytes
    )
    exhausted = []
    if remaining_cpu_seconds <= 0.0:
        exhausted.append("cpu")
    if remaining_artifact_bytes <= 0:
        exhausted.append("artifact_storage")
    if exhausted:
        raise IncompletePopulationCampaign(
            {
                "reason": "resource_budget_exhausted_before_phase",
                "phase_id": phase.phase_id,
                "exhausted_resources": exhausted,
                "remaining_cpu_seconds": remaining_cpu_seconds,
                "remaining_artifact_bytes": remaining_artifact_bytes,
            }
        )
    result = campaign.run_phase(
        phase,
        config_digest=config_digest,
        remaining_cpu_seconds=remaining_cpu_seconds,
        remaining_artifact_bytes=remaining_artifact_bytes,
        on_progress=progressed,
        stop_requested=budget.should_stop,
        interrupt_after_emissions=interrupt_after_emissions,
    )
    budget.checkpoint("phase_returned", result.get("progress"))
    if result["status"] == "complete":
        return read_population_json(campaign.phase_directory(phase) / _PHASE_MANIFEST)
    if (
        interrupt_after_emissions is not None
        and result.get("reason") == "controlled_shutdown"
        and not budget.should_stop()
    ):
        return result
    raise IncompletePopulationCampaign(
        {
            "reason": "phase_incomplete",
            "phase_id": phase.phase_id,
            "phase_result": result,
        }
    )


def _calibrate(
    campaign: PopulationCampaign,
    budget: _Budget,
    on_progress: Callable[[Mapping[str, Any]], None],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    coarse, middle, _ = calibration_phases(campaign.design)
    identity = campaign.design_digest
    executed = [
        _execute_phase(
            campaign,
            phase,
            config_digest=identity,
            budget=budget,
            on_progress=on_progress,
        )
        for phase in (coarse, middle)
    ]

    def compare_coarse() -> dict[str, Any]:
        left = phase_calibration_observations(
            campaign,
            coarse,
            config_digest=identity,
            columns=NUMERICAL_COLUMNS,
            stop_requested=budget.should_stop,
        )
        right = phase_calibration_observations(
            campaign,
            middle,
            config_digest=identity,
            columns=NUMERICAL_COLUMNS,
            stop_requested=budget.should_stop,
        )
        return compare_calibration_observations(left, right, columns=NUMERICAL_COLUMNS)

    adjacent = _write_report(
        campaign, "calibration_coarse_to_middle.json", compare_coarse
    )
    finer_columns = fine_calibration_columns(campaign.design, adjacent)
    finer_report: dict[str, Any] = {}
    if finer_columns:
        fine = calibration_phases(campaign.design, finer_columns=finer_columns)[2]
        executed.append(
            _execute_phase(
                campaign,
                fine,
                config_digest=identity,
                budget=budget,
                on_progress=on_progress,
            )
        )

        def compare_fine() -> dict[str, Any]:
            readings = [
                phase_calibration_observations(
                    campaign,
                    phase,
                    config_digest=identity,
                    columns=finer_columns,
                    stop_requested=budget.should_stop,
                )
                for phase in (middle, fine)
            ]
            return compare_calibration_observations(*readings, columns=finer_columns)

        finer_report = _write_report(
            campaign, "calibration_middle_to_fine.json", compare_fine
        )
    expected = freeze_numerical_choice(
        campaign.design,
        coarse_to_middle=adjacent,
        middle_to_fine=finer_report,
    )
    choice = _write_report(campaign, "calibration.json", lambda: expected)
    if choice != expected:
        raise PopulationCampaignError(
            "stored numerical choice differs from calibration"
        )
    budget.checkpoint("calibration_reports_complete")
    return choice, executed


def _run_pilot_replay(
    campaign: PopulationCampaign,
    replay: PopulationPhase,
    *,
    config_digest: str,
    budget: _Budget,
    on_progress: Callable[[Mapping[str, Any]], None],
) -> dict[str, Any]:
    def exercise_interruption() -> dict[str, Any]:
        interrupted = _execute_phase(
            campaign,
            replay,
            config_digest=config_digest,
            budget=budget,
            on_progress=on_progress,
            interrupt_after_emissions=_INTERRUPT_AFTER_EMISSIONS,
        )
        checkpoint = interrupted.get("remaining_inventory")
        if (
            interrupted.get("status") != "incomplete_execution"
            or not isinstance(checkpoint, Mapping)
            or checkpoint.get("reason") != "controlled_shutdown"
            or int(checkpoint["n_remaining"]) <= 0
        ):
            raise PopulationCampaignError("planned pilot replay never interrupted")
        return {
            "phase_id": replay.phase_id,
            "config_digest": config_digest,
            "interrupt_after_emissions": _INTERRUPT_AFTER_EMISSIONS,
            "checkpoint": dict(checkpoint),
        }

    # The report is written only after the deliberate stop returns. A partial
    # replay directory alone can also mean the process died before that stop.
    interruption = _write_report(
        campaign, _PILOT_INTERRUPTION_REPORT, exercise_interruption
    )
    if (
        interruption.get("phase_id") != replay.phase_id
        or interruption.get("config_digest") != config_digest
        or interruption.get("interrupt_after_emissions") != _INTERRUPT_AFTER_EMISSIONS
    ):
        raise PopulationCampaignError("planned pilot interruption identity changed")
    resumed = _execute_phase(
        campaign,
        replay,
        config_digest=config_digest,
        budget=budget,
        on_progress=on_progress,
    )
    if interruption.get("checkpoint") not in resumed["remaining_checkpoints"]:
        raise PopulationCampaignError("planned pilot interruption was lost on resume")
    return resumed


def _design_projection(
    campaign: PopulationCampaign,
    budget: _Budget,
    completed: Sequence[Mapping[str, Any]],
    remaining: Sequence[PopulationPhase],
) -> dict[str, Any]:
    counts: Counter[str] = Counter({name: 0 for name in ALL_COLUMNS})
    for phase in remaining:
        counts.update(phase.counts())
    cpu_rates = {name: 0.0 for name in ALL_COLUMNS}
    byte_rates = {name: 0.0 for name in ALL_COLUMNS}
    peak_rss = 0
    for manifest in completed:
        usage = manifest["resources_by_column"]
        peak_rss = max(peak_rss, int(manifest["resource_totals"]["peak_rss_bytes"]))
        sample_bytes = sum(
            int(pair["byte_count"]) for pair in manifest["completed_pairs"]
        )
        blob_bytes = sum(row["blob_byte_count"] for row in usage.values())
        shared_bytes = max(0, sample_bytes - blob_bytes) / manifest["n_cells"]
        for name, row in usage.items():
            if row["n_cells"]:
                n = row["n_cells"]
                cpu_rates[name] = max(
                    cpu_rates[name],
                    (
                        row["attempt_cpu_seconds"]
                        + row["scientific_validation_cpu_seconds"]
                    )
                    / n,
                )
                byte_rates[name] = max(
                    byte_rates[name], row["blob_byte_count"] / n + shared_bytes
                )
    if any(cpu_rates[name] <= 0.0 or byte_rates[name] <= 0.0 for name in ALL_COLUMNS):
        raise PopulationCampaignError("resource projection lacks a measured column")
    # Independent readback is a second budgeted pass over the complete matrix.
    projected_cpu = {name: measure * 2.0 for name, measure in cpu_rates.items()}
    projection = project_population_budget(
        completed_cpu_seconds=budget.cpu_seconds,
        completed_artifact_bytes=budget.artifact_bytes,
        remaining_cells_by_column=counts,
        cpu_seconds_per_cell=projected_cpu,
        artifact_bytes_per_cell=byte_rates,
        peak_work_unit_rss_bytes=peak_rss,
        available_ram_bytes=campaign.ram_capacity_bytes,
        max_workers=1,
    )
    return {
        "schema_version": "v4.7.population_resource_projection.v1",
        **projection,
        "remaining_cells_by_column": dict(counts),
        "cpu_seconds_per_cell": projected_cpu,
        "artifact_bytes_per_cell": byte_rates,
        "profile_method": "maximum_phase_mean_by_column_and_verification_pass",
    }


def _analyze_cohort(
    campaign: PopulationCampaign,
    phase: PopulationPhase,
    *,
    cohort: Literal["production", "heldout"],
    config_digest: str,
    budget: _Budget,
) -> dict[str, Any]:
    def rows() -> Iterator[tuple[PopulationCell, Mapping[str, Any]]]:
        for cell, outcome, _ in campaign.iter_phase(phase, config_digest=config_digest):
            if budget.should_stop():
                raise InterruptedError("stopped while verifying population outcomes")
            yield cell, outcome

    return analyze_population_outcomes(
        rows(), task_bank=campaign.tasks, allocation=campaign.allocation, cohort=cohort
    )


def _refinement_report(
    campaign: PopulationCampaign,
    heldout: PopulationPhase,
    refinement: PopulationPhase,
    *,
    config_digest: str,
    budget: _Budget,
    production_estimands: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    readings = [
        phase_calibration_observations(
            campaign,
            phase,
            config_digest=config_digest,
            columns=NUMERICAL_COLUMNS,
            stop_requested=budget.should_stop,
        )
        for phase in (heldout, refinement)
    ]
    return {
        "schema_version": "v4.7.population_heldout_refinement.v1",
        "pair_ids": list(campaign.allocation.heldout_refinement_pairs),
        "columns": compare_calibration_observations(
            *readings,
            columns=NUMERICAL_COLUMNS,
            pair_ids=campaign.allocation.heldout_refinement_pairs,
        ),
        "claim_sensitivity": heldout_claim_sensitivity(
            campaign,
            readings[0],
            readings[1],
            production_estimands=production_estimands,
        ),
    }


def _finalize_campaign(
    campaign: PopulationCampaign,
    budget: _Budget,
) -> dict[str, Any]:
    """Publish the final manifest only while cooperative execution remains active."""

    def stopped() -> dict[str, str] | None:
        if not budget.should_stop():
            return None
        budget.checkpoint("campaign_interrupted")
        return {
            "status": "incomplete_execution",
            "reason": "operator_or_resource_stop",
        }

    interrupted = stopped()
    if interrupted is not None:
        return interrupted
    files = _tree_inventory(campaign.root, hash_contents=True)
    interrupted = stopped()
    if interrupted is not None:
        return interrupted
    boundary = budget.completion_boundary_record
    boundary_summary = {
        "run_id": boundary["run_id"],
        "event": boundary["event"],
        "total_cpu_seconds": boundary["total_cpu_seconds"],
        "total_wall_seconds": boundary["total_wall_seconds"],
        "peak_rss_bytes": boundary["peak_rss_bytes"],
    }
    manifest = {
        "schema_version": "v4.7.population_campaign_manifest.v1",
        "package_status": "complete",
        "source_revision": campaign.source_revision,
        "design_digest": campaign.design_digest,
        "geometry_bank_digest": campaign.geometry["sha256"],
        "task_bank_digest": campaign.tasks["sha256"],
        "n_files": len(files),
        "files": files,
        "files_digest": inventory_digest(files),
        "resource_completion_boundary": boundary_summary,
        "total_cpu_seconds": budget.cpu_seconds,
        "total_wall_seconds": budget.wall_seconds,
        "peak_rss_bytes": budget.peak_rss_bytes,
        "artifact_bytes": sum(row["byte_count"] for row in files),
    }
    if (
        manifest["total_cpu_seconds"] < boundary_summary["total_cpu_seconds"]
        or manifest["total_wall_seconds"] < boundary_summary["total_wall_seconds"]
        or manifest["peak_rss_bytes"] < boundary_summary["peak_rss_bytes"]
    ):
        raise PopulationCampaignError(
            "campaign resource totals precede their completion boundary"
        )
    manifest_payload = (strict_json(manifest) + "\n").encode()
    max_rss_bytes = int(
        campaign.ram_capacity_bytes * float(campaign.design["max_ram_fraction"])
    )
    if (
        manifest["total_cpu_seconds"] >= float(campaign.design["max_cpu_seconds"])
        or manifest["artifact_bytes"] + len(manifest_payload)
        > int(campaign.design["max_artifact_bytes"])
        or manifest["peak_rss_bytes"] > max_rss_bytes
    ):
        budget.checkpoint("campaign_finalize_resources_exhausted")
        return {
            "status": "incomplete_execution",
            "reason": "resource_budget_exhausted_before_finalize",
        }
    interrupted = stopped()
    if interrupted is not None:
        return interrupted
    publish_population_bytes(campaign.root / "manifest.json", manifest_payload)
    return {
        "status": "complete",
        "n_files": len(files),
        "files_digest": manifest["files_digest"],
    }


def _publish_population_views(
    campaign: PopulationCampaign,
    budget: _Budget,
    estimates: Mapping[str, Any],
    confirmation: Mapping[str, Any],
    refined: Mapping[str, Any],
) -> None:
    if budget.should_stop():
        raise InterruptedError("stopped before rendering population views")
    views = {
        "index.html": render_population_readout(
            estimates, confirmation, refined
        ).encode(),
        "population_effects.png": plot_population_effects(estimates, confirmation),
        "population_descriptors.png": plot_population_descriptors(
            estimates, campaign.geometry["pairs"]
        ),
    }
    if budget.should_stop():
        raise InterruptedError("stopped while rendering population views")
    for name, rendered in views.items():
        if budget.should_stop():
            raise InterruptedError("stopped while publishing population views")
        path = campaign.root / name
        if path.is_file() and not path.is_symlink():
            if path.stat().st_size != len(rendered) or path.read_bytes() != rendered:
                raise PopulationCampaignError("retained population view changed")
        else:
            publish_population_bytes(path, rendered)
    if budget.should_stop():
        raise InterruptedError("stopped after publishing population views")


def _finish_population_campaign(
    campaign: PopulationCampaign, budget: _Budget
) -> dict[str, Any]:
    try:
        budget.completion_boundary()
        result = _finalize_campaign(campaign, budget)
    except BaseException:
        manifest = campaign.root / "manifest.json"
        if not manifest.exists() and not manifest.is_symlink():
            budget.settle("run_settled_finalize_exception")
        else:
            budget._release_resource_lock()
        raise
    if result["status"] == "complete":
        budget.finish_completed()
    else:
        budget.settle("run_settled_finalize_incomplete")
    return result


def run_population_campaign(
    campaign: PopulationCampaign,
    *,
    on_progress: Callable[[Mapping[str, Any]], None],
    stop_requested: Callable[[], bool],
) -> dict[str, Any]:
    """Advance only after exact calibration, resource, and production-freeze gates."""
    budget = _Budget(campaign, stop_requested=stop_requested)
    try:
        return _run_population_campaign(campaign, budget, on_progress)
    finally:
        budget._release_resource_lock()


def _run_population_campaign(
    campaign: PopulationCampaign,
    budget: _Budget,
    on_progress: Callable[[Mapping[str, Any]], None],
) -> dict[str, Any]:
    try:
        choice, completed = _calibrate(campaign, budget, on_progress)
        if choice["status"] != "selected":
            raise IncompletePopulationCampaign(
                {"reason": "population_resolution_limited", "numerical_choice": choice}
            )
        config_digest = choice["sha256"]
        pilot, production, heldout, refinement = post_calibration_phases(
            campaign.design, choice
        )
        replay = replace(pilot, phase_id="pilot_interrupted_replay")
        _write_report(
            campaign,
            "calibration_resource_projection.json",
            lambda: _design_projection(
                campaign,
                budget,
                completed,
                (pilot, replay, production, heldout, refinement),
            ),
        )
        pilot_budget = _write_report(
            campaign,
            "pilot_replay_resource_projection.json",
            lambda: _design_projection(campaign, budget, completed, (pilot, replay)),
        )
        if pilot_budget["resource_projection_status"] != "within_envelope":
            raise IncompletePopulationCampaign(
                {
                    "reason": "resource_projection_exceeds_envelope",
                    "projection": pilot_budget,
                }
            )
        run = _execute_phase(
            campaign,
            pilot,
            config_digest=config_digest,
            budget=budget,
            on_progress=on_progress,
        )
        resumed = _run_pilot_replay(
            campaign,
            replay,
            config_digest=config_digest,
            budget=budget,
            on_progress=on_progress,
        )
        if (
            run["n_cells"] != resumed["n_cells"]
            or run["scientific_digest"] != resumed["scientific_digest"]
            or not resumed["remaining_checkpoints"]
        ):
            raise PopulationCampaignError(
                "interrupted pilot replay differs from unbroken pilot"
            )
        _write_report(
            campaign,
            "pilot_audit.json",
            lambda: {
                "primary_phase": pilot.phase_id,
                "interrupted_replay_phase": replay.phase_id,
                "verified_cells": run["n_cells"],
                "scientific_digest": run["scientific_digest"],
                "retained_interruption_records": resumed["remaining_checkpoints"],
            },
        )
        projection = _write_report(
            campaign,
            "pilot_resource_projection.json",
            lambda: _design_projection(
                campaign,
                budget,
                (*completed, run, resumed),
                (production, heldout, refinement),
            ),
        )
        if projection["resource_projection_status"] != "within_envelope":
            raise IncompletePopulationCampaign(
                {
                    "reason": "resource_projection_exceeds_envelope",
                    "projection": projection,
                }
            )
        _execute_phase(
            campaign,
            production,
            config_digest=config_digest,
            budget=budget,
            on_progress=on_progress,
        )
        estimates = _write_report(
            campaign,
            "production_analysis.json",
            lambda: _analyze_cohort(
                campaign,
                production,
                cohort="production",
                config_digest=config_digest,
                budget=budget,
            ),
        )
        source_identity = {
            "campaign_id": CAMPAIGN_ID,
            "source_git_revision": campaign.source_revision,
            "config_digest": config_digest,
            "population_bank_digest": campaign.geometry["sha256"],
            "task_bank_digest": campaign.tasks["sha256"],
        }
        claims = [
            [row["bank_id"], row["metric_id"], row["policy_id"]]
            for row in estimates["estimands"]
        ]
        descriptor_path = campaign.root / "descriptor_freeze.json"
        if not descriptor_path.exists() and not descriptor_path.is_symlink():
            campaign.assert_confirmation_unopened(heldout, refinement)
        model = _write_report(
            campaign,
            "descriptor_freeze.json",
            lambda: freeze_population_descriptor_models(
                estimates["estimands"],
                population_bank=campaign.geometry,
                source_identity=source_identity,
                claim_identities=claims,
            ),
        )
        verify_population_descriptor_model_freeze(
            model,
            production_reports=estimates["estimands"],
            population_bank=campaign.geometry,
            source_identity=source_identity,
            claim_identities=claims,
        )
        budget.checkpoint("production_report_claims_and_models_frozen")
        _execute_phase(
            campaign,
            heldout,
            config_digest=config_digest,
            budget=budget,
            on_progress=on_progress,
        )
        confirmation = _write_report(
            campaign,
            "heldout_analysis.json",
            lambda: _analyze_cohort(
                campaign,
                heldout,
                cohort="heldout",
                config_digest=config_digest,
                budget=budget,
            ),
        )
        _write_report(
            campaign,
            "confirmation.json",
            lambda: evaluate_population_descriptor_confirmation(
                model,
                confirmation["estimands"],
                population_bank=campaign.geometry,
                source_identity=source_identity,
            ),
        )
        _execute_phase(
            campaign,
            refinement,
            config_digest=config_digest,
            budget=budget,
            on_progress=on_progress,
        )
        refined = _write_report(
            campaign,
            "heldout_refinement.json",
            lambda: _refinement_report(
                campaign,
                heldout,
                refinement,
                config_digest=config_digest,
                budget=budget,
                production_estimands=estimates["estimands"],
            ),
        )
        _publish_population_views(campaign, budget, estimates, confirmation, refined)
        budget.checkpoint("production_and_confirmation_analysis_complete")
        if budget.should_stop():
            raise InterruptedError("stopped before final campaign inventory")
    except IncompletePopulationCampaign as exc:
        budget.checkpoint("campaign_incomplete")
        budget.settle("run_settled_incomplete")
        return {"status": "incomplete_execution", **exc.detail}
    except InterruptedError:
        budget.checkpoint("campaign_interrupted")
        budget.settle("run_settled_interrupted")
        return {"status": "incomplete_execution", "reason": "operator_or_resource_stop"}
    except BaseException:
        budget.settle("run_settled_exception")
        raise

    return _finish_population_campaign(campaign, budget)
