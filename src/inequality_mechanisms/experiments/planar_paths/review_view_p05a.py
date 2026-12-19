"""Offline display for isolated P05A smoke readout fixtures."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

_PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Planar 2R · P05A smoke readout</title>
<style>
body{font:16px system-ui;color:#182832;max-width:1060px;margin:auto;padding:20px}
.controls{display:flex;gap:12px;flex-wrap:wrap;align-items:center}
.controls label{min-width:0;max-width:100%}
.controls select{max-width:min(100%,300px)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));
gap:12px}figure{margin:0;border:1px solid #dae2e7;padding:9px;border-radius:7px}
canvas{display:block;width:100%;height:auto} select,button{font:inherit}
.scroll{overflow:auto}th,td{padding:6px 12px;text-align:left;white-space:nowrap}
</style>
<h1>P05A smoke readout</h1>
<p>Frozen P03/P04 smoke. The resource and numerical gates remain pending.</p>
<div class="controls">
<label>Task <select id="task"></select></label>
<label>Timing
<select id="timing"><option value="fixed">Fixed feed</option>
<option value="with_waits">Exact duration with waits</option>
<option value="no_waits">Exact duration without waits</option></select></label>
<button id="play">Play</button>
<label>Elapsed time <input id="clock" type="range" min="0" value="0" step="any"></label>
<output id="elapsed"></output></div>
<p>Playback uses linear approximations for U and X between verified vertices.
The mounted Q route is piecewise linear.</p>
<p id="statuses" aria-live="polite"></p>
<div class="grid" id="charts"></div>
<h2>Direct and graph loss in historical B</h2>
<p>Both paths use the fixed joint feed. Their durations can differ.</p>
<p id="direct-summary"></p>
<div class="scroll"><table>
<thead><tr><th>Case</th><th>Bank</th><th>Task</th><th>Arm</th>
<th>Direct certificate</th><th>Direct loss</th>
<th>Direct time</th><th>Graph status</th><th>Graph loss</th><th>Graph time</th>
</tr></thead>
<tbody id="direct"></tbody>
</table></div>
<script type="application/json" id="operands">@DATA@</script>
<script>
const data=JSON.parse(document.querySelector("#operands").textContent);
const [task,timing,play,clock,elapsed,status,charts,direct,summary]=
  ["task","timing","play","clock","elapsed","statuses","charts","direct","direct-summary"]
  .map(id=>document.getElementById(id));
const colors=["#176e83","#b04932","#574ca1"];
for(const [i,item] of data.examples.entries()){
  task.add(new Option([item.bank,item.rule,item.case_id,item.task_id].filter(Boolean)
    .join(" · "),i));
}
const number=x=>Number.isFinite(x)?x.toPrecision(5):"—";
summary.textContent=`${data.direct_certified_lower} of ${data.direct_certified} `+
 `certified controls had lower loss. `+
 `${data.direct_unresolved} controls are unresolved.`;
for(const row of data.direct_fixed_feed){
  const tr=direct.insertRow();
  for(const value of [row.case,row.bank,row.task,row.arm,
    row.direct.status,number(row.direct.loss),
    number(row.direct.duration),row.graph_status,number(row.graph_loss),
    number(row.graph_duration)]) tr.insertCell().textContent=value;
}
let active,frames=[],animation=null;
function markerAt(series,t,key,space){
  if(!series.length||t<series[0].t||t>series.at(-1).t)return null;
  const k=series.findIndex(x=>x.t>=t);
  const b=series[k],a=series[Math.max(k-1,0)];
  const f=b.t===a.t?0:(t-a.t)/(b.t-a.t);
  if(space) return b[key].map((v,i)=>a[key][i]+f*(v-a[key][i]));
  return Number.isFinite(a[key])&&Number.isFinite(b[key])
    ? [t,a[key]+f*(b[key]-a[key])] : null;
}
function frame(label,key,space){
  const fig=document.createElement("figure"),cap=document.createElement("figcaption");
  cap.textContent=label;
  const canvas=document.createElement("canvas");
  canvas.width=420;canvas.height=260;canvas.setAttribute("aria-label",label);
  fig.append(cap,canvas);charts.append(fig);
  const tracks=active.map(t=>space?t.vertices:t.samples);
  const points=tracks.map(track=>track.map(p=>space?p[key]:[p.t,p[key]]));
  const finite=points.flat().filter(p=>p.every(Number.isFinite));
  const context=canvas.getContext("2d");
  if(!finite.length){context.fillText("No samples",30,35);return;}
  const lo=[0,1].map(i=>Math.min(...finite.map(p=>p[i])));
  const hi=[0,1].map(i=>Math.max(...finite.map(p=>p[i])));
  const dx=hi[0]-lo[0]||1,dy=hi[1]-lo[1]||1;
  const xScale=space?Math.min(360/dx,210/dy):360/dx;
  const yScale=space?xScale:210/dy;
  canvas.dataset.equalAspect=String(xScale===yScale);
  const pixel=([x,y])=>[210+(x-(lo[0]+hi[0])/2)*xScale,
    130-(y-(lo[1]+hi[1])/2)*yScale];
  frames.push(t=>{
    context.clearRect(0,0,420,260);
    context.strokeStyle="#d5dee2";context.strokeRect(29,24,362,212);
    points.forEach((p,i)=>{
      context.strokeStyle=colors[i];context.lineWidth=2;context.beginPath();
      let open=false;
      for(const v of p){
        if(!v.every(Number.isFinite)){open=false;continue;}
        if(open)context.lineTo(...pixel(v));else context.moveTo(...pixel(v));
        open=true;
      }
      context.stroke();
      const point=markerAt(tracks[i],t,key,space);
      if(point){
        context.beginPath();context.fillStyle=colors[i];
        context.arc(...pixel(point),5,0,2*Math.PI);context.fill();
      }
    });
  });
}
function render(){
  const t=Number(clock.value);elapsed.textContent=`${t.toFixed(2)} s`;
  frames.forEach(f=>f(t));
}
function clearPlay(){
  if(animation!==null)cancelAnimationFrame(animation);
  animation=null;play.textContent="Play";
}
function reset(){
  clearPlay();frames=[];charts.replaceChildren();
  const chosen=data.examples[Number(task.value)], mode=timing.value;
  active=(chosen?.traces??[]).map(r=>mode==="fixed"?r:{
    ...r.timed[mode],arm:r.arm,samples:[]
  });
  clock.max=Math.max(0,...active.map(r=>r.vertices.at(-1)?.t??0));
  clock.value="0";
  status.textContent=active.map(r=>`${r.arm}: ${r.status}`+
    (r.wait_ticks?` · ${r.wait_ticks} wait ticks`:"")).join(" | ")||"Category absent";
  if(active.length){
    frame("Actuator route U","u",true);frame("Mounted route Q","q",true);
    frame("Cartesian route X","x",true);
    if(mode==="fixed") for(const [label,key] of [
      ["Static ray capacity","load_capacity"],["Peak motor effort","motor_effort_peak"],
      ["Tip speed","tip_speed"],["Rate-box speed","rate_box_speed"],
      ["Modeled loss power","loss_power"]])frame(label,key,false);
  }
  render();
}
play.onclick=()=>{
  if(animation!==null){clearPlay();return;}
  if(Number(clock.value)>=Number(clock.max))clock.value="0";
  const start=performance.now()-1000*Number(clock.value);
  const loop=now=>{
    clock.value=String(Math.min(Number(clock.max),(now-start)/1000));
    render();
    if(Number(clock.value)<Number(clock.max))animation=requestAnimationFrame(loop);
    else clearPlay();
  };
  play.textContent="Pause";animation=requestAnimationFrame(loop);
};
clock.oninput=render;task.onchange=reset;timing.onchange=reset;reset();
</script>
</html>"""


def render_p05a_smoke_view(data: Mapping[str, Any]) -> str:
    """Render an offline preview with exact vertices and separate sample clocks."""
    if data.get("schema_version") != "planar.paths.p05a.smoke_view.v1":
        raise ValueError("P05A viewer requires corrected replay operands")
    encoded = json.dumps(data, allow_nan=False, sort_keys=True).replace("<", r"\u003c")
    return _PAGE.replace("@DATA@", encoded)
