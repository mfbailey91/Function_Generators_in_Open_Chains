"""Portable, offline charts for the bounded planar review packet."""

from __future__ import annotations

import html
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Planar 2R · P05 evidence review</title>
<style>
:root { color-scheme: light; font: 16px system-ui; color: #17252b;
  background: #f5f6f4; }
body { margin: 0 auto; max-width: 1120px; padding: 32px 20px 60px; }
h1 { font-size: clamp(1.8rem,4vw,3rem); margin: .25em 0; }
h2 { margin-top: 1.8em; }
p { max-width: 76ch; line-height: 1.55; }
section { background: white; padding: 14px 18px 20px; margin: 20px 0;
  border: 1px solid #d5dddc; border-radius: 8px; }
a { color: #0d6172; text-underline-offset: .16em; }
table { border-collapse: collapse; width: 100%; text-align: left; }
.table-scroll { overflow-x: auto; }
th, td { padding: .62em .6em; border-bottom: 1px solid #d5dddc; }
.status { color: #754416; font-weight: 650; }
.grid { display: grid; gap: 14px;
  grid-template-columns: repeat(auto-fit,minmax(min(100%,290px),1fr)); }
figure { margin: 0; padding: .5rem; border: 1px solid #e6eae9; }
figcaption { font-weight: 650; font-size: .92rem; margin: 0 0 .35em; }
canvas { width: 100%; height: 168px; display: block; }
label, select { font: inherit; }
select { max-width: 100%; padding: .35em; margin: .25em 0; }
ul { padding-left: 1.15em; }
li { margin: .35em 0; }
</style>
</head>
<body>
<header>
<h1>P05 evidence review</h1>
<p class="status">Finite comparison pending</p>
<p>The planar 2R smoke and fine resource probes are ready for owner review.
The full calibration and deterministic comparison remain gated.</p>
</header>
<section>
<h2>Execution coverage</h2>
<div class="table-scroll"><table>
<thead><tr><th>Work</th><th>Retained attempts</th><th>Disposition</th></tr></thead>
<tbody>
@COVERAGE@
</tbody>
</table></div>
<p><a href="status.json">Resource and execution records</a> ·
<a href="refinement_inventory.json">Frozen refinement denominator</a> ·
<a href="paired_smoke.json">Paired smoke denominators and example rules</a></p>
</section>
<section>
<h2>Paired smoke results</h2>
<p>Four-bar compared with the span-matched gearbox on shared tasks. Lower
travel and loss are favorable. Higher sustained capacity is favorable.</p>
<div class="table-scroll"><table>
<thead><tr><th>Bank</th><th>Domain</th><th>Objective</th><th>Both feasible</th>
<th>Common finite</th><th>Four-bar lower</th><th>Tie</th><th>Four-bar higher</th>
</tr></thead><tbody>@PAIRED@</tbody>
</table></div>
</section>
<section>
<h2>Nominal loss-route smoke examples</h2>
<p>Example tasks follow the frozen P03 load-contrast rules. The plots show
P04 loss-route candidates under the common load and joint feed in the
expanded domain. A certified incumbent can coexist with unresolved optimality.
The static ray capacity and power curves are sampled. The rate-box
speed limit describes the separate kinematic model.</p>
<label for="example">Task</label>
<select id="example"></select>
<p id="legend"></p>
<div class="grid" id="plots"></div>
</section>
<p><a href="../../../../docs/software/planning/codex/PLANAR_P05/index.html">
Historical P05 audit</a></p>
<script type="application/json" id="examples">@EXAMPLES@</script>
<script>
const examples = JSON.parse(document.querySelector("#examples").textContent);
const select = document.querySelector("#example");
const holder = document.querySelector("#plots");
const legend = document.querySelector("#legend");
const colors = ["#117884", "#b04724", "#5b5b79"];
const charts = [
  ["Actuator path U", "u"], ["Joint path Q", "q"], ["Tip path X", "x"],
  ["Static ray capacity vs time", "load_capacity"],
  ["Peak motor effort vs time", "motor_effort_peak"],
  ["Tip speed vs time", "tip_speed"], ["Rate-box speed vs time", "rate_box_speed"],
  ["Modeled loss power vs time", "loss_power"]
];
for (const [i, item] of examples.entries()) {
  const option = document.createElement("option");
  option.value = i;
  option.textContent = [item.bank, item.rule, item.case_id, item.task_id]
    .filter(Boolean).join(" · ");
  select.append(option);
}
function plot(series, name, key) {
  const fig = document.createElement("figure");
  const caption = document.createElement("figcaption");
  caption.textContent = name;
  const canvas = document.createElement("canvas");
  canvas.width = 420;
  canvas.height = 200;
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", name);
  fig.append(caption, canvas);
  holder.append(fig);
  const ctx = canvas.getContext("2d");
  const path = ["u","q","x"].includes(key);
  const points = series.map(s => s.samples.map(row => (
    path ? row[key] : [row.t, row[key]]
  )));
  const finite = points.flat().filter(v => v.every(Number.isFinite));
  if (!finite.length) {
    ctx.fillStyle = "#657275";
    ctx.fillText("No route samples", 22, 64);
    return;
  }
  const min = [0,1].map(i => Math.min(...finite.map(v => v[i])));
  const end = [0,1].map(i => Math.max(...finite.map(v => v[i])));
  const span = end.map((v,i) => (v - min[i]) || 1);
  const x = v => 58 + 344*(v-min[0])/span[0];
  const y = v => 163 - 140*(v-min[1])/span[1];
  ctx.font = "12px system-ui";
  ctx.fillStyle = "#53666c";
  ctx.strokeStyle = "#d5dddc";
  for (let step=0;step<=4;step++) {
    const yy = 163 - step*35;
    ctx.beginPath(); ctx.moveTo(58, yy); ctx.lineTo(402, yy); ctx.stroke();
    ctx.fillText((min[1]+step*span[1]/4).toPrecision(3), 2, yy+4);
  }
  ctx.fillText(min[0].toPrecision(3), 58, 183);
  ctx.fillText(end[0].toPrecision(3), 362, 183);
  points.forEach((values,i) => {
    ctx.strokeStyle = colors[i % colors.length];
    ctx.lineWidth = 2.2;
    ctx.beginPath();
    let open = false;
    for (const v of values) {
      if (!v.every(Number.isFinite)) { open = false; continue; }
      if (open) ctx.lineTo(x(v[0]),y(v[1]));
      else ctx.moveTo(x(v[0]),y(v[1]));
      open = true;
    }
    ctx.stroke();
  });
}
function draw() {
  const item = examples[Number(select.value)];
  holder.replaceChildren();
  legend.replaceChildren();
  if (!item || !item.traces) { legend.textContent = "Category absent"; return; }
  item.traces.forEach((s,i) => {
    if (i) legend.append(" · ");
    const label = document.createElement("span");
    label.style.color = colors[i];
    label.textContent = [s.arm, s.status, s.loss?.toPrecision(5)].filter(Boolean)
      .join(" / ");
    legend.append(label);
  });
  charts.forEach(([name,key]) => plot(item.traces,name,key));
}
select.addEventListener("change", draw);
draw();
</script>
</body></html>
"""


def review_html(
    status: Mapping[str, Any],
    examples: Sequence[Mapping[str, Any]],
    pairs: Sequence[Mapping[str, Any]],
) -> str:
    """Embed only the selected verified smoke traces and observed probe outcomes."""
    names = {
        "p05_probe_spatial_fine_v1": "Fine spatial witness (129/32/64)",
        "p05_probe_timing_fine_v1": "Fine timing witness (65/32/128)",
    }

    def table_row(*values: str | int) -> str:
        cells = "".join(f"<td>{html.escape(str(value))}</td>" for value in values)
        return f"<tr>{cells}</tr>"

    summary = status["p04_summary"]
    rows = [
        table_row(
            "P04 fixed-feed and sensitivities",
            f"{summary['fixed_feed_attempts']:,}",
            "Verified smoke",
        ),
        table_row(
            "P04 exact-duration controls",
            f"{summary['timed_attempts']:,}",
            "Verified smoke",
        ),
    ]
    for probe in status["probes"]:
        count = probe["readback"]["verified_probe_rows"]
        outcome = (
            "Independent replay passed"
            if probe["readback"]["status"] == "pass"
            else probe["status"].replace("_", " ")
        )
        reason = probe["settlement"].get("reason")
        if reason:
            outcome += f" · {reason}"
        settlement = probe["settlement"]
        outcome += f" · {settlement['total_cpu_seconds']:.1f} generation CPU s"
        rows.append(
            table_row(
                names[probe["id"]], f"{count} of {probe['expected_rows']}", outcome
            )
        )
    for scope, label in (
        ("calibration", "P05 full calibration"),
        ("deterministic", "P05 deterministic matrix"),
    ):
        inventory = status[scope]
        planned = sum(inventory["expected_attempts"].values())
        recorded = status["campaign_attempts_in_packet"][scope]
        gate = (
            "Calibration and resource gates held"
            if "calibration_gate_has_not_passed" in inventory["blockers"]
            else "Resource gate held"
            if inventory["status"] == "held"
            else inventory["status"].replace("_", " ")
        )
        rows.append(table_row(label, f"{recorded:,} of {planned:,}", gate))
    cohorts: dict[tuple[str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for pair in pairs:
        cohorts[pair["bank_id"], pair["domain_id"], pair["objective"]].append(pair)
    domain_names = {"historical_b": "Historical B", "full_paired": "Expanded"}
    objectives = {
        "load": "Sustained capacity",
        "loss": "Modeled loss",
        "travel": "Travel",
    }
    paired_rows = []
    for (bank, domain, objective), group in sorted(cohorts.items()):
        finite = [
            pair["fourbar_minus_gearbox"]
            for pair in group
            if pair["fourbar_minus_gearbox"] is not None
        ]
        feasible = sum(pair["classification"] == "both_feasible" for pair in group)
        paired_rows.append(
            table_row(
                bank.title(),
                domain_names[domain],
                objectives[objective],
                f"{feasible} of {len(group)}",
                f"{len(finite)} of {len(group)}",
                sum(value < 0 for value in finite),
                sum(value == 0 for value in finite),
                sum(value > 0 for value in finite),
            )
        )
    data = json.dumps(examples, sort_keys=True, allow_nan=False).replace("<", r"\u003c")
    return (
        _TEMPLATE.replace("@COVERAGE@", "\n".join(rows))
        .replace("@PAIRED@", "\n".join(paired_rows))
        .replace("@EXAMPLES@", data)
    )
