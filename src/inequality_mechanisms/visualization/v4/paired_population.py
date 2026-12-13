"""Portable V4.7 views over verified per-policy paired estimands."""

from __future__ import annotations

import html
import io
from collections.abc import Mapping, Sequence
from typing import Any

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

_METRIC_LABELS = {
    "planning_actuator_travel": "Actuator travel / shared Q diagonal",
    "tracking_rms_error": "Cartesian RMS error / robot reach",
    "directional_force_log_ratio": "Log directional force-capacity ratio",
    "flow_convergence_time": "Flow convergence time / horizon",
    "task_success": "Task success difference",
}
_PRIMARY_POLICIES = {
    "planning_actuator_travel": "dijkstra",
    "tracking_rms_error": "dls_0_05_uniform_scale",
    "directional_force_log_ratio": "unit_task_direction",
    "flow_convergence_time": "u_euclidean",
}
_COHORT_COLORS = {"neutral": "#1769aa", "application": "#a54c08"}


def _key(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return str(row["bank_id"]), str(row["metric_id"]), str(row["policy_id"])


def _number(value: Any) -> str:
    return "—" if value is None else f"{value:.5g}"


def _view_rows(
    production: Mapping[str, Any],
    heldout: Mapping[str, Any],
    refinement: Mapping[str, Any],
) -> list[tuple[str, ...]]:
    confirmations = {_key(row): row for row in heldout["estimands"]}
    refinements = {_key(row): row for row in refinement["claim_sensitivity"]}
    status = {
        (row["bank_id"], row["policy_id"]): row["denominators"]
        for row in production["policy_status"]
    }
    rows: list[tuple[str, ...]] = []
    for row in production["estimands"]:
        key = _key(row)
        bank_id, metric_id, policy = key
        interval = row["primary_ci"]
        confirmation = confirmations[key]
        denominator = status[bank_id, policy]
        rows.append(
            (
                bank_id,
                _METRIC_LABELS[metric_id],
                policy,
                str(denominator["attempted_tasks"]),
                f"{row['n_defined_pairs']} / {row['n_pairs']}",
                _number(row["estimate"]),
                "—"
                if interval is None
                else f"{_number(interval[0])} to {_number(interval[1])}",
                str(row["status"]),
                f"{_number(confirmation['estimate'])} "
                f"({confirmation['n_defined_pairs']} / {confirmation['n_pairs']})",
                str(refinements[key]["status"]),
            )
        )
    return rows


def render_population_readout(
    production: Mapping[str, Any],
    heldout: Mapping[str, Any],
    refinement: Mapping[str, Any],
) -> str:
    rows = _view_rows(production, heldout, refinement)
    table = "\n".join(
        "<tr>" + "".join(f"<td>{html.escape(text)}</td>" for text in row) + "</tr>"
        for row in rows
    )
    return f"""<!DOCTYPE html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>V4.7 paired mechanism population</title>
<style>
body {{font: 16px/1.5 system-ui,sans-serif; margin: 2rem auto; max-width: 86rem;
padding: 0 1.2rem; color: #17232e}}
img {{max-width: 100%; height: auto}}
table {{border-collapse: collapse; width: 100%; font-size: 0.9rem}}
th,td {{padding: .45rem; border-bottom: 1px solid #d4dde5; text-align: left}}
th {{background: #eef5fb; vertical-align: bottom}}
.matrix {{overflow-x: auto}}
</style>
<main>
<h1>V4.7 paired mechanism population</h1>
<p>The contrast is four-bar minus span-matched gearbox within each physical
task. The independent unit is a mechanism pair. The four strata contribute
equally. The task banks are finite and retain their original weights.</p>
<p>Continuous effects condition on defined paired outcomes. Success effects
use all attempted tasks. Production intervals resample whole pairs within
strata. Heldout means use the separately frozen confirmation allocation.</p>
<ul>
<li><a href="production_analysis.json">Production estimates and typed outcomes</a></li>
<li><a href="heldout_analysis.json">Heldout estimates and coverage</a></li>
<li><a href="confirmation.json">Frozen descriptor predictions and errors</a></li>
<li><a href="heldout_refinement.json">Fixed-subset numerical sensitivity</a></li>
</ul>
<img src="population_effects.png"
     alt="Production and heldout effects by bank and metric">
<img src="population_descriptors.png" alt="Pair effects by predeclared gain variation">
<div class="matrix" tabindex="0"><table>
<thead><tr><th>Bank</th><th>Metric</th><th>Policy</th><th>Tasks attempted</th>
<th>Production pairs defined</th><th>Production effect</th><th>95% interval</th>
<th>Coverage</th><th>Heldout effect and pairs</th><th>Refinement</th></tr></thead>
<tbody>{table}</tbody>
</table></div>
</main></html>
"""


def _png(figure: Figure) -> bytes:
    FigureCanvasAgg(figure)
    output = io.BytesIO()
    figure.savefig(
        output, format="png", metadata={"Software": "V4.7 population readout"}
    )
    return output.getvalue()


def plot_population_effects(
    production: Mapping[str, Any], heldout: Mapping[str, Any]
) -> bytes:
    """Plot the prespecified policy for each quantity on its own physical scale."""
    figure = Figure(figsize=(11, 6.6), dpi=150, layout="constrained")
    confirmations = {_key(row): row for row in heldout["estimands"]}
    for index, (metric, primary) in enumerate(_PRIMARY_POLICIES.items(), start=1):
        axes = figure.add_subplot(2, 2, index)
        axes.axvline(0, color="#88929a", linewidth=0.8)
        for row in production["estimands"]:
            bank_id, metric_id, policy = _key(row)
            if (metric_id, policy) != (metric, primary):
                continue
            color = _COHORT_COLORS[bank_id]
            y = 1 if bank_id == "neutral" else 0
            if row["estimate"] is not None:
                axes.plot(row["estimate"], y + 0.11, "o", color=color)
                if row["primary_ci"] is not None:
                    axes.hlines(y + 0.11, *row["primary_ci"], color=color)
            confirm = confirmations[bank_id, metric, policy]
            if confirm["estimate"] is not None:
                axes.plot(confirm["estimate"], y - 0.11, "x", color=color)
        axes.set_title(_METRIC_LABELS[metric])
        axes.set_yticks([0, 1], ["Application", "Neutral"])
        axes.set_ylim(-0.45, 1.45)
        axes.grid(axis="x", alpha=0.25)
    figure.suptitle("Four-bar minus gearbox · production circles · heldout crosses")
    return _png(figure)


def plot_population_descriptors(
    production: Mapping[str, Any],
    pairs: Sequence[Mapping[str, Any]],
) -> bytes:
    """Show stored per-pair effects against the prespecified strata descriptor."""
    variation = {
        item["pair_id"]: item["descriptors"]["mean_log_gain_variance"] for item in pairs
    }
    figure = Figure(figsize=(11, 7), dpi=150, layout="constrained")
    for index, (metric, primary) in enumerate(_PRIMARY_POLICIES.items(), start=1):
        axes = figure.add_subplot(2, 2, index)
        axes.axhline(0, color="#88929a", linewidth=0.8)
        for row in production["estimands"]:
            bank, metric_id, policy = _key(row)
            if (metric_id, policy) != (metric, primary):
                continue
            defined = [pair for pair in row["pairs"] if pair["mean"] is not None]
            axes.scatter(
                [variation[pair["pair_id"]] for pair in defined],
                [pair["mean"] for pair in defined],
                alpha=0.48,
                s=12,
                label=bank.title(),
                color=_COHORT_COLORS[bank],
            )
        axes.set_title(_METRIC_LABELS[metric])
        axes.set_xlabel("Mean variance of log absolute gain")
        handles, labels = axes.get_legend_handles_labels()
        if handles:
            axes.legend(handles, labels, loc="best", fontsize="small", frameon=False)
    figure.suptitle("Defined production pair effects by gain variation")
    return _png(figure)
