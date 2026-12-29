/* Finite 2R. Only published witnesses are drawn, never an inferred optimum. */
(() => {
  "use strict";
  const navy = "#132d39", teal = "#08796f", clay = "#ae5129", rule = "#d7dbd2";
  const names = { fourbar: "Four-bar", span_matched_gearbox: "Span-matched gearbox",
    identity_on_shared_q: "Identity" };
  const jobs = new WeakMap();
  const word = v => names[v] || String(v ?? "unavailable").replaceAll("_", " ");
  const number = (x, p = 4) => !Number.isFinite(x) ? "—" :
    x !== 0 && (Math.abs(x) < 10 ** -p || Math.abs(x) >= 1e5) ? x.toExponential(2) : x.toFixed(p);
  const coord = v => v?.map(x => number(x, 3)).join(", ") ?? "—";
  const end = a => a[a.length - 1];
  const mix = (a, b, f) => a.map((v, i) => (1 - f) * v + f * b[i]);
  const elements = (tag, parent, value, cls) => {
    const node = document.createElement(tag);
    if (value != null) node.textContent = value;
    if (cls) node.className = cls;
    parent.append(node);
    return node;
  };
  const set = (node, attrs) => {
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  };
  const svg = (parent, tag, attrs, text) => {
    const el = set(document.createElementNS("http://www.w3.org/2000/svg", tag), attrs);
    if (text != null) el.textContent = text;
    parent.append(el);
    return el;
  };
  const div = (p, cls) => elements("div", p, null, cls);
  const note = (p, t) => elements("p", p, t, "m-note");
  const panel = (p, title) => {
    const el = div(p, "m-panel");
    elements("h4", el, title);
    return el;
  };
  const style = `
.fm2r{--ink:#132d39;--soft:#435d63;--line:#d7dbd2;--teal:#08796f;--clay:#ae5129;color:var(--ink);font:14px/1.46 system-ui,sans-serif;font-variant-numeric:tabular-nums;display:grid;gap:14px;min-width:0;container:motion/inline-size}
.fm2r *{box-sizing:border-box}
.fm2r .m-grid,.fm2r .m-pair{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr))}
.fm2r .m-pair{grid-template-columns:repeat(auto-fit,minmax(min(100%,355px),1fr))}
.fm2r .m-panel{min-width:0;background:#fcfbf5;border:1px solid var(--line);border-radius:14px;padding:14px}
.fm2r .m-panel h4{font:normal 20px/1.2 Georgia,serif;letter-spacing:-.02em;margin:0 0 8px;color:var(--ink)}
.fm2r .m-note{font:13px/1.45 system-ui,sans-serif;color:var(--soft);margin:6px 0 0;overflow-wrap:anywhere}
.fm2r .m-controls{display:flex;align-items:center;flex-wrap:wrap;gap:9px;padding:12px 14px;background:var(--ink);color:#fffdf4;border-radius:14px}
.fm2r .m-controls input{flex:1 1 110px;width:auto;padding:0;min-width:80px;accent-color:#74dfc6;cursor:pointer}
.fm2r button,.fm2r select{border:1px solid #fff6;padding:8px 13px;border-radius:9px;font:600 13px system-ui,sans-serif;color:#fffdf4;background:var(--ink);cursor:pointer}
.fm2r button:hover,.fm2r button:focus-visible,.fm2r button.m-start{background:#f6f2e7;color:var(--ink)}
.fm2r button.m-start{min-width:76px}
.fm2r .m-clock{font-size:13px;white-space:nowrap}
.fm2r .m-badge{background:#ffffff1e;padding:3px 9px;font-size:12px;border-radius:6px}
.fm2r .m-scene{position:relative;max-width:510px;margin:0 auto}
.fm2r svg,.fm2r canvas{display:block;width:100%;height:auto}
.fm2r svg{position:relative;overflow:visible}
.fm2r .m-scene canvas{position:absolute;inset:0}
.fm2r svg text{font:12px system-ui,sans-serif;fill:var(--soft);letter-spacing:0}
.fm2r .m-readout{font-weight:600;color:var(--teal);padding:6px 0 0;text-align:center}
.fm2r .m-keys,.fm2r .m-inline{display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px}
.fm2r .m-keys span{display:inline-flex;align-items:center;gap:5px;font-size:12px}
.fm2r .m-keys i{display:inline-block;border-radius:3px;width:11px;height:11px}
.fm2r .m-stats{display:grid;gap:0;grid-template-columns:repeat(auto-fit,minmax(min(100%,118px),1fr));border-radius:10px;background:#f0efe5}
.fm2r .m-stats div{padding:10px 12px;display:grid;gap:3px;font-size:12px;color:var(--soft);overflow-wrap:anywhere}
.fm2r .m-stats strong{font:600 16px system-ui,sans-serif;color:var(--ink)}
.fm2r .m-scroll{overflow:auto;max-width:100%}
.fm2r .m-scroll table{width:100%;border-collapse:collapse;font-size:12px;background:none;white-space:nowrap}
.fm2r .m-scroll th,.fm2r .m-scroll td{padding:7px 8px;border:0;border-bottom:1px solid var(--line);text-align:right;font-size:12px;color:var(--ink);background:none;white-space:nowrap}
.fm2r .m-scroll th:first-child,.fm2r .m-scroll td:first-child{text-align:left}
.fm2r .m-scroll th{color:var(--soft);font-weight:500}
.fm2r .m-scroll th,.fm2r .m-scroll td{position:static}
.fm2r details>summary{font-size:14px;font-weight:600;cursor:pointer;padding:6px 0}
.fm2r .m-map-label{min-height:38px;color:var(--soft);font-size:12px;line-height:1.4;margin-top:7px}
.fm2r input[type=checkbox]{accent-color:var(--teal);width:auto;margin:0 6px 0 0}
@container motion (max-width: 440px){.fm2r .m-controls input{min-width:100%;order:10}.fm2r .m-controls{padding:10px}.fm2r .m-stats{grid-template-columns:repeat(2,1fr)}.fm2r .m-panel{padding:11px}}
`;
  function start(container) {
    jobs.get(container)?.();
    container.replaceChildren();
    const root = div(container, "fm2r");
    elements("style", root, style);
    return root;
  }
  function stats(parent, pairs) {
    const panel = div(parent, "m-stats");
    for (const [label, value] of pairs) {
      const cell = div(panel, "");
      elements("span", cell, label);
      elements("strong", cell, value);
    }
  }
  function keys(parent, pairs) {
    const legend = div(parent, "m-keys");
    for (const [color, label] of pairs) {
      const tag = elements("span", legend);
      elements("i", tag).style.background = color;
      elements("span", tag, label);
    }
    return legend;
  }
  function table(parent, headings, rows) {
    const box = div(parent, "m-scroll");
    const grid = elements("table", box);
    const header = elements("tr", elements("thead", grid));
    headings.forEach(label => elements("th", header, label).scope = "col");
    const body = elements("tbody", grid);
    for (const cells of rows) {
      const row = elements("tr", body);
      cells.forEach(cell => elements("td", row, cell ?? "—"));
    }
  }
  function seek(axis, t) {
    let left = 0, right = axis.length - 1;
    while (left + 1 < right) {
      const mid = (left + right) >>> 1;
      if (axis[mid] <= t) left = mid;
      else right = mid;
    }
    return [left, Math.max(0, Math.min(1, (t - axis[left]) / (axis[right] - axis[left])))];
  }
  function cursor(axis, points, t) {
    const [i, f] = seek(axis, t);
    return mix(points[i], points[i + 1], f);
  }
  function controls(container, root, axis, describe, target) {
    const duration = end(axis);
    const strip = div(root, "m-controls");
    const button = (text, title) => set(elements("button", strip, text), {type:"button", title});
    const play = button("▶ Play", "Play or pause motion");
    play.className = "m-start";
    const slider = set(elements("input", strip), {
      type: "range", min: 0, max: duration, step: "any", value: 0, "aria-label": "Scenario time"
    });
    const clock = elements("span", strip, null, "m-clock");
    const speed = set(elements("select", strip), {"aria-label":"Playback speed"});
    for (const value of [0.25, 0.5, 1, 2]) elements("option", speed, value + "×").value = value;
    speed.value = "1";
    const label = elements("span", strip, null, "m-badge");
    let frame, t = 0, anchor = 0;
    const update = [];
    function pause() {
      cancelAnimationFrame(frame);
      frame = 0;
      play.textContent = "▶ Play";
      play.setAttribute("aria-pressed", "false");
    }
    jobs.set(container, pause);
    function draw(time) {
      t = Math.max(0, Math.min(duration, time));
      slider.value = t;
      clock.textContent = number(t, 2) + " / " + number(duration, 2) + " s";
      label.textContent = t === duration ? "At goal" : describe(t);
      for (const plot of update) plot(t);
    }
    function next(now) {
      if (!root.isConnected || document.hidden) return pause();
      draw(t + (now - anchor) * Number(speed.value) / 1000);
      anchor = now;
      if (t >= duration) pause();
      else frame = requestAnimationFrame(next);
    }
    play.onclick = () => {
      if (frame) return pause();
      if (t >= duration) draw(0);
      play.textContent = "Ⅱ Pause";
      play.setAttribute("aria-pressed", "true");
      anchor = performance.now();
      frame = requestAnimationFrame(next);
    };
    slider.oninput = () => {
      pause();
      // Browsers can round the string representation of a fractional range maximum.
      const time = +slider.value;
      draw(Math.abs(time - duration) < 1e-10 * duration ? duration : time);
    };
    if (target) button(target[0], target[0]).onclick = () => { pause(); draw(target[1]); };
    return {update, draw, duration, jump: time => { pause(); draw(time); }};
  }

  // Static vector layers remain in the page. Only indicators move at playback rate.
  function plot(parent, width, height, name) {
    return svg(parent, "svg", {viewBox: "0 0 " + width + " " + height, role:"img",
      "aria-label":name, preserveAspectRatio:"xMidYMid meet"});
  }
  function line(g, a, b, stroke, w = 1, dash = "") {
    return svg(g, "line", {x1:a[0], y1:a[1], x2:b[0], y2:b[1], stroke,
      "stroke-width":w, "stroke-dasharray":dash});
  }
  function label(g, x, y, text, align = "middle") {
    return svg(g, "text", {x, y, "text-anchor":align}, text);
  }
  function poly(g, pts, stroke, w, dash) {
    return svg(g, "polyline", {fill:"none", points:pts.map(p=>p.join(",")).join(" "),
      "stroke-linejoin":"round", "stroke-linecap":"round", stroke, "stroke-width":w,
      "stroke-dasharray":dash || ""});
  }
  function spot(g, r, fill, stroke = "#fffdf7", w = 1.8) {
    const mark = svg(g, "circle", {r, fill, stroke, "stroke-width":w});
    return p => set(mark, {cx:p[0],cy:p[1]});
  }
  function dot(g, pos, color) {
    const [x, y] = pos;
    svg(g,"rect",{x:x-5,y:y-5,width:10,height:10,stroke:"#fffbec","stroke-width":1.6,
      fill:color, transform:"rotate(45 "+x+" "+y+")"});
  }
  function overlay(g, bounds, project, ink, dash) {
    const a = project(bounds[0]), b = project(bounds[1]);
    svg(g,"rect",{x:a[0], y:b[1], width:b[0]-a[0], height:a[1]-b[1], fill:"none",
      stroke:ink, "stroke-width":1.3, "stroke-dasharray":dash || ""});
  }
  const rayColors = [
    ["#d78c6c","< 0.25"],["#e7b889","0.25–0.5"],["#d9d7ad","0.5–0.75"],
    ["#9fcfc0","0.75–1"],["#5ea498","≥ 1"],["#8272ae","Ideal"],["#b5b3b0","Unavailable"]
  ];
  function paintField(scene, fig, card, map, name, domain, project) {
    const source = map.arms?.[name];
    if (!source || !map.q?.length) return note(card,"No directional map is available.");
    const canvas = document.createElement("canvas");
    canvas.width = 720;
    canvas.height = 572;
    scene.prepend(canvas);
    const ctx = canvas.getContext("2d");
    ctx.scale(2, 2);
    const xy = map.q.map(project);
    const visible = i => domain !== "historical_b" || map.b_nodes[i];
    const spacing = Math.sqrt(Math.abs((project(map.paired_box[1])[0] - project(map.paired_box[0])[0])
      * (project(map.paired_box[0])[1] - project(map.paired_box[1])[1])) / xy.length);
    const size = Math.max(1.2, Math.min(9, spacing * .94));
    for (let i = 0; i < xy.length; i++) {
      if (!visible(i)) continue;
      const [x,y] = xy[i], value = source.capacity[i];
      const c = !Number.isFinite(value) ? (source.ray_status[i] === 1 ? 5 : 6) :
        Math.min(4, Math.floor(value * 4));
      ctx.fillStyle = rayColors[c][0];
      ctx.fillRect(x - size/2,y - size/2,size,size);
    }
    const toggle = elements("label", card, null, "m-inline");
    const cb = set(elements("input",toggle), {type:"checkbox"});
    cb.checked = true;
    elements("span", toggle, "Sampled capacity · d = (" +
      map.direction.map(v => number(v,3)).join(", ") + ")");
    cb.onchange = () => { canvas.hidden = !cb.checked; canvas.style.display = cb.checked ? "block" : "none"; };
    keys(card,rayColors);
    const info = div(card,"m-map-label");
    info.textContent = "Point or tap on the field to inspect a sampled vertex.";
    const hover = svg(fig,"circle",{r:5, stroke:navy, fill:"none", visibility:"hidden"});
    fig.onpointermove = fig.onpointerdown = ev => {
      if (!cb.checked) return;
      const box = fig.getBoundingClientRect();
      const x = (ev.clientX-box.left)*360/box.width, y = (ev.clientY-box.top)*286/box.height;
      let best = -1, d = Math.max(8,size*1.7)**2;
      for (let i=0; i<xy.length; i++) {
        if (!visible(i)) continue;
        const ds = (x-xy[i][0])**2+(y-xy[i][1])**2;
        if (ds < d) { best = i; d = ds; }
      }
      if (best < 0) { hover.setAttribute("visibility","hidden"); return; }
      set(hover,{cx:xy[best][0],cy:xy[best][1],visibility:"visible"});
      const status = map.ray_codes[source.ray_status[best]];
      info.textContent = "Q (" + coord(map.q[best]) + ") · " +
        (status === "finite" ? number(source.capacity[best]) : word(status)) +
        " · set " + word(map.whole_set_codes[source.whole_set_status[best]]);
    };
  }
  const hasMotion = route => route?.time?.length > 1 && route.q?.length === route.time.length;
  function weakTime(route) {
    const {edge_offset:i,edge_fraction:f} = route.weakest;
    return route.time[i] + f * (route.time[i+1] - route.time[i]);
  }
  // The mounted input is a nonlinear lift of Q. Draw only the recorded
  // vertices, edge midpoints and limiting sample, interpolating for playback.
  function inputTrack(route) {
    const h = route.history;
    const axis = (h?.t?.length ? h.t : route.time).slice();
    const points = (h?.t?.length ? h.u : route.u).slice();
    if (route.weakest?.u) {
      const t = weakTime(route);
      const [i] = seek(axis,t);
      if (axis[i] < t && t < axis[i+1]) {
        axis.splice(i+1,0,t);
        points.splice(i+1,0,route.weakest.u);
      }
    }
    return {points,at:t=>cursor(axis,points,t)};
  }
  function armAt(q,links) {
    const [a,b] = q, [l,m] = links;
    const elbow = [l*Math.cos(a),l*Math.sin(a)];
    return [elbow,[elbow[0]+m*Math.cos(a+b),elbow[1]+m*Math.sin(a+b)]];
  }
  function motionSpace(grid, dim, track, peer, map, bundle, player) {
    const title = {u:"U · Shaft angles",q:"Q · Output angles",x:"X · Tool path"}[dim];
    const card = panel(grid,title);
    const scene = div(card,"m-scene");
    const g = plot(scene,360,286,title);
    const inBox = map.arms?.[bundle.arm_id]?.input_box;
    function getData(r) {
      if (dim === "u") return inputTrack(r);
      const qAt = t => cursor(r.time,r.q,t);
      if (dim === "q") return { points:r.q,at:qAt };
      const points = [armAt(r.q[0],map.links)[1]];
      for (let i=1; i<r.q.length; ++i) {
        const [a,b] = [r.q[i-1],r.q[i]];
        const n = Math.max(1,Math.ceil(Math.hypot(a[0]-b[0],a[1]-b[1])/.015));
        for (let j=1;j<=n;j++) points.push(armAt(mix(a,b,j/n),map.links)[1]);
      }
      return {points,at:t=>armAt(qAt(t),map.links)[1]};
    }
    const data = getData(track), other = peer && getData(peer);
    const all = [...data.points,...(other?.points||[])];
    if (dim === "q") all.push(...map.paired_box);
    if (dim === "u" && inBox) all.push(...inBox);
    if (dim === "x") {
      all.push([0,0]);
      for (const q of track.q) all.push(armAt(q,map.links)[0]);
    }
    const bounds = [Math.min,Math.max].map(fn=>[0,1].map(i=>fn(...all.map(p=>p[i]))));
    const [lo,hi] = bounds;
    const scale = Math.min(284/Math.max(.01,hi[0]-lo[0]),224/Math.max(.01,hi[1]-lo[1]));
    const project = ([x,y])=>[192+scale*(x-(hi[0]+lo[0])/2),128-scale*(y-(hi[1]+lo[1])/2)];
    const bottom = project(lo),top = project(hi);
    for (let i=0;i<=4;i++) {
      const [x,y] = project(mix(lo,hi,i/4));
      line(g,[x,top[1]],[x,bottom[1]],rule);
      line(g,[bottom[0],y],[top[0],y],rule);
    }
    for (const pt of bounds) {
      const [x,y] = project(pt);
      label(g,x,260,number(pt[0],2));
      label(g,40,y+4,number(pt[1],2),"end");
    }
    label(g,192,281,dim==="x" ? "x  ·  y" : dim.toUpperCase()+"₁  ·  "+dim.toUpperCase()+"₂   (rad)");
    if (dim === "q") {
      if (map.arms) paintField(scene,g,card,map,bundle.arm_id,bundle.domain,project);
      overlay(g,map.paired_box,project,navy);
      overlay(g,map.historical_box,project,clay,"5 3");
    }
    if (dim === "u" && inBox) overlay(g,inBox,project,navy);
    const readout = div(card,"m-readout");
    note(card, {
      u:"Mounted input range. U interpolates the recorded samples between markers.",
      q:"Solid boundary · full paired range. Dashed boundary · historical B.",
      x:"Equal axes. The arm is evaluated from interpolated Q at the selected time."
    }[dim]);
    poly(g,data.points.map(project),"#fffdf4",5.2);
    poly(g,data.points.map(project),teal,3);
    if (other) {
      poly(g,other.points.map(project),clay,1.9,"4 3");
      const mark = spot(g,4.5,clay);
      player.update.push(t=>mark(project(other.at(t/player.duration*end(peer.time)))));
    }
    spot(g,4,"white",navy)(project(data.points[0]));
    spot(g,4,navy)(project(end(data.points)));
    if (dim === "x") {
      const base = project([0,0]);
      const links = poly(g,[],navy,4.5);
      links.setAttribute("opacity",.86);
      spot(g,6,navy)(base);
      const joint = spot(g,5,"white",navy,2.4);
      player.update.push(t=>{
        const [elbow,tip] = armAt(cursor(track.time,track.q,t),map.links).map(project);
        links.setAttribute("points",[base,elbow,tip].map(p=>p.join(",")).join(" "));
        joint(elbow);
      });
    }
    const weak = track.weakest?.[dim];
    if (weak) dot(g,project(weak),"#853d69");
    const mark = spot(g,6,teal);
    player.update.push(t=>{
      const pos = data.at(t);
      mark(project(pos));
      readout.textContent = dim.toUpperCase()+"  ("+coord(pos)+")";
    });
  }
  function timeAxis(g, player, start, width, top, bottom) {
    const x = t => start + width*t/player.duration;
    const mark = line(g,[start,top],[start,bottom],navy,1.4);
    player.update.push(t=>set(mark,{x1:x(t),x2:x(t)}));
    g.style.cursor = "crosshair";
    g.onclick = ev => {
      const box = g.getBoundingClientRect();
      const u = (ev.clientX-box.left)/box.width*g.viewBox.baseVal.width;
      player.jump((u-start)/width*player.duration);
    };
    for (let i=0;i<=4;i++) {
      const t = player.duration*i/4;
      label(g,x(t),bottom+19,number(t,2)+(i===4?" s":""));
    }
    return x;
  }
  function trend(grid,title,times,series,player,bounds=false) {
    const card = panel(grid,title);
    const g = plot(card,420,172,title);
    const peak = Math.max(1,...series.flat().map(Math.abs))*1.07;
    const low = bounds ? 0 : -peak;
    const y = v=>139-126*(v-low)/(peak-low);
    for (const tick of bounds?[0,.5,1]:[-1,0,1]) {
      line(g,[40,y(tick)],[390,y(tick)],rule,1,tick ? "4 3":"");
      label(g,33,y(tick)+4,String(tick),"end");
    }
    const x = timeAxis(g,player,40,350,13,139);
    const marks = [teal,clay].map((color,d)=>{
      poly(g,times.map((t,i)=>[x(t),y(series[i][d])]),color,2);
      return spot(g,3.8,color);
    });
    const readout = div(card,"m-readout");
    player.update.push(t=>{
      const pair = cursor(times,series,t);
      marks.forEach((place,d)=>place([x(t),y(pair[d])]));
      readout.textContent = "1 · "+number(pair[0])+"     /     2 · "+number(pair[1]);
    });
  }
  function account(root,record) {
    if (!record) return;
    const card = panel(root,"Modeled loss and work");
    stats(card,[["Loss",number(record.loss)],["Copper",number(record.copper)],["Drag",number(record.drag)],
      ["Shaft work",number(record.shaft_work)],["External work",number(record.external_work)],
      ["Power residual",number(record.power_residual)]]);
    note(card, "Loss = copper + drag. Signed work terms are reported separately. Status · "+word(record.status)+".");
  }
  function capacity(r) {
    return Number.isFinite(r.capacity) ? number(r.capacity) : word(r.capacity_status);
  }
  function frontier(root,bundle,peerBundle) {
    const card = panel(root,"Load and travel");
    const rows = bundle.frontier || [];
    const series = [[bundle,teal]];
    if (peerBundle?.frontier) series.push([peerBundle,clay]);
    const drawable = series.flatMap(([b])=>b.frontier || []);
    if (!rows.length) return note(card,"No measured frontier.");
    const loads = drawable.map(r=>r.load).filter(Number.isFinite);
    const travels = drawable.map(r=>r.travel).filter(Number.isFinite);
    if (loads.length && travels.length) {
      const chart = div(card,"m-scene");
      const g = plot(chart,500,240,"Sampled actuator travel against requested load");
      const xmax = Math.max(1,...loads);
      const high = Math.max(...travels), low = Math.min(...travels);
      const span = Math.max(high-low,.02*high,.01);
      const x = v=>71+390*v/xmax, y = v=>177-139*(v-low)/span;
      for (let i=0;i<=4;i++) {
        const a = i*xmax/4, b = low+i*span/4;
        line(g,[x(a),26],[x(a),194],rule);
        line(g,[71,y(b)],[461,y(b)],rule);
        label(g,x(a),211,number(a,2));
        label(g,63,y(b)+4,number(b,3),"end");
      }
      label(g,71,14,"Travel (rad)","start");
      label(g,268,234,"Requested load");
      series.forEach(([b,color],i)=>{
        for (const r of b.frontier) {
          if (r.kind!=="unconstrained" && !Number.isFinite(r.load)) continue;
          const px = x(r.load ?? 0);
          if (Number.isFinite(r.travel)) {
            const point = [px,y(r.travel)];
            if (r.kind.endsWith("_limiting")) dot(g,point,color);
            else spot(g,i===0?5:3,color)(point);
          } else {
            const py = 186+i*9;
            line(g,[px-3,py-3],[px+3,py+3],color,1.7);
            line(g,[px-3,py+3],[px+3,py-3],color,1.7);
          }
        }
      });
      keys(card,series.map(([b,color])=>[color,word(b.arm_id)+" · "+word(b.domain)]));
    }
    note(card,"Only evaluated thresholds are shown. Zero marks the unconstrained search. Diamonds mark route limits. Crosses below the axis indicate gaps, with the selected arm’s statuses below.");
    table(card,["Search","Load","Travel","Capacity","Sampled","Continuous","Optimistic travel","Certified travel"],
      rows.map(r=>[word(r.kind),number(r.load),number(r.travel),capacity(r),word(r.status),
        word(r.continuous_status),number(r.optimistic_travel),number(r.certified_travel)]));
  }
  function comparisons(root,bundle,r) {
    const card = panel(root,"Same Q path under each transmission");
    const rows = [[bundle.arm_id,r],...Object.entries(r.replay||{})];
    table(card,["Transmission","Sampled","Travel","Demand","Capacity","Fixed feed","Loss","Time (s)"],
      rows.map(([arm,a])=>[word(arm),word(a.sampled_status||a.status),number(a.travel),number(a.demand),
        capacity(a),word(a.fixed_feed?.status),number(a.fixed_feed?.loss),number(a.fixed_feed?.duration)]));
    note(card,"The physical route stays fixed. Each arm is evaluated independently, without reoptimizing the path.");
    const controls = panel(root,"Direct and matched controls");
    const direct = bundle.direct_output_linear;
    const matched = bundle.matched_feasible_controls || {};
    table(controls,["Path","Fixed feed","Loss","Time (s)"],[
      ["Linear in Q",word(direct?.status),number(direct?.loss),number(direct?.duration)],
      ...["travel","load"].map(name=>["Matched "+name,matched[name] ? "feasible" : "unavailable",
        number(matched[name]?.loss),number(matched[name]?.duration)])
    ]);
    note(controls,"The direct control may carry a diagnostic value without a feasibility certificate. Matched paths use the fixed-feed feasible graph.");
  }
  const truth = value=>value===true?"Yes":value===false?"No":"—";
  window.finiteMotion = (container,bundle,map,objective="travel",peerBundle) => {
    const root = start(container);
    const r = bundle?.routes?.[objective];
    if (!bundle || !r) return note(root,"No selected control record.");
    if (!map?.links || !map.paired_box || !map.historical_box) return note(root,"The indexed map is unavailable.");
    if (!hasMotion(r)) {
      note(root,word(objective)+" · "+word(r.status)+". No moving path is recorded.");
      frontier(root,bundle,peerBundle);
      return;
    }
    const candidate = peerBundle?.routes?.[objective];
    const peer = hasMotion(candidate) ? candidate : null;
    const h = r.history, w = r.weakest;
    stats(root,[["Travel (rad)",number(r.travel)],["Sampled capacity",capacity(r)],["Safe request",number(r.safe_request_load)],
      ["Demand",number(r.demand)],["Duration (s)",number(end(r.time))],["Outside B (s)",number(r.outside_b_seconds)]]);
    note(root,word(objective)+" · "+word(r.status)+" · "+word(r.time_basis)+" at Q feed "+number(r.q_feed,2)+
      " rad/s and force 0.25. Fixed-feed status · "+word(r.fixed_feed?.status)+".");
    const player = controls(container,root,r.time,t=>"Edge "+(seek(r.time,t)[0]+1)+" / "+(r.time.length-1),
      w ? ["Limiting point",weakTime(r)] : null);
    const legend = [[teal,word(bundle.arm_id)+" · "+word(bundle.domain)],[navy,"○ start   ● goal"]];
    if (w) legend.push(["#853d69","◆ limiting sample"]);
    if (peer) legend.push([clay,word(peerBundle.arm_id)+" · dashed · "+number(end(peer.time),2)+" s"]);
    keys(root,legend);
    if (peer) note(root,"The dashed route is aligned by fraction of fixed-feed duration. Its own clock may differ.");
    else if (peerBundle) note(root,"Comparison path · "+word(candidate?.status)+". No moving witness.");
    const grid = div(root,"m-grid");
    for (const dim of ["u","q","x"]) motionSpace(grid,dim,r,peer,map,bundle,player);
    if (w) {
      const limit = panel(root,"Limiting force sample");
      const active = w.active_actuators?.map(a=>a+1).join(" + ");
      stats(limit,[["Actuator",active||"—"],["At endpoint",truth(w.at_endpoint)],["Q (rad)",coord(w.q)],
        ["Signed effort",coord(w.signed_effort)],["Sampled endpoint limit",truth(r.endpoint_limit?.sampled_endpoint_limited)],
        ["Certified exact endpoint limit",truth(r.endpoint_limit?.certified_exact_endpoint_limit_on_route)]]);
      note(limit,"Effort here is for a unit directional load. A sampled endpoint limit alone gives no continuous certificate.");
    }
    if (h?.t?.length) {
      keys(root,[[teal,"Shaft 1"],[clay,"Shaft 2"]]);
      const pair = div(root,"m-pair");
      trend(pair,"Shaft speed (rad/s)",h.t,h.shaft_velocity,player);
      trend(pair,"Motor effort",h.t,h.motor_effort,player);
      note(root,"The traces connect signed samples at the start, midpoint and end of each edge. Click either plot to seek. Unit budgets are normalized.");
    } else note(root,"History · "+word(h?.status));
    account(root,r.fixed_feed);
    frontier(root,bundle,peerBundle);
    comparisons(root,bundle,r);
    player.draw(0);
  };
  const percent = n => Number.isFinite(n) ? number(n*100,2)+"%" : "—";
  window.timedMotion = (container,row) => {
    const root = start(container);
    const w = row?.witness, m = row?.metrics;
    if (!w?.steps?.length || !w?.q_vertices?.length || !m) {
      return note(root,"Timed witness · "+word(row?.status)+". No moving path is recorded.");
    }
    if (!row.links || !row.paired_box || !row.historical_box) return note(root,"Missing timed geometry.");
    const dt = w.tick_duration;
    const axis = [0,...w.steps.map(s=>s.arrival_tick*dt)];
    const track = {q:w.q_vertices,time:axis};
    const wait = s => s.edge_index === null;
    const first = w.steps.find(wait);
    stats(root,[["Duration (s)",number(w.duration)],["Move (s)",number(w.move_time)],["Wait (s)",number(w.wait_time)],
      ["Wait fraction",percent(m.wait_fraction)],["Outside B (s)",number(m.time_outside_b)],["Q length (rad)",number(m.q_length)]]);
    const player = controls(container,root,axis,t=>{
      const i = seek(axis,t)[0], step = w.steps[i];
      const tick = Math.max(step.depart_tick,Math.min(step.arrival_tick-1,Math.floor(t/dt)));
      return (wait(step)?"Wait":"Move")+" · tick "+(tick+1)+" / "+w.ticks;
    },first ? ["First wait",first.depart_tick*dt] : null);
    const timeline = panel(root,"Exact schedule");
    keys(timeline,[[teal,w.move_ticks+" move ticks"],[clay,w.wait_ticks+" wait ticks"]]);
    const g = plot(timeline,640,61,"Exact moves and waits in seconds");
    const x = timeAxis(g,player,20,589,6,36);
    const group = svg(g,"g",{"shape-rendering":"crispEdges"});
    for (const s of w.steps) {
      const left = x(s.depart_tick*dt);
      svg(group,"rect",{x:left,y:10,width:x(s.arrival_tick*dt)-left,height:22,fill:wait(s)?clay:teal});
    }
    g.prepend(group);
    const desc = note(timeline,"");
    player.update.push(t=>{
      const i = seek(axis,t)[0],s=w.steps[i];
      const [a,b] = [track.q[i],track.q[i+1]];
      const speed = Math.hypot(a[0]-b[0],a[1]-b[1])/((s.arrival_tick-s.depart_tick)*dt);
      desc.textContent = (wait(s)?"Explicit wait":"Moving edge "+s.edge_index)+" · ticks "+s.depart_tick+" → "+
        s.arrival_tick+" · Q speed "+number(speed)+" rad/s · step loss "+number(s.loss,6);
    });
    note(timeline,"Choose a time on the schedule. Only explicit stationary steps count as waits. Slow moves retain their full tick duration.");
    const grid = div(root,"m-pair");
    for (const dim of ["q","x"]) motionSpace(grid,dim,track,null,row,row,player);
    stats(root,[["Longest move",m.longest_move_ticks+" ticks"],["Longest share",percent(m.longest_move_fraction)],
      ["Min speed",number(m.moving_q_speed_min)],["P10 speed",number(m.moving_q_speed_p10)],
      ["Median speed",number(m.moving_q_speed_median)],["U travel (rad)",number(w.actuator_travel)]]);
    note(root,"Moving Q speeds are in rad/s, weighted by moving ticks. The charts show per-step magnitude bounds.");
    keys(root,[[teal,"Shaft 1"],[clay,"Shaft 2"]]);
    const pair = div(root,"m-pair");
    const ticks = w.steps.flatMap(s=>[s.depart_tick*dt,s.arrival_tick*dt]);
    for (const [title,key] of [["Shaft speed bound (rad/s)","rate_upper"],["Motor effort bound","effort_upper"]]) {
      trend(pair,title,ticks,w.steps.flatMap(s=>[s[key],s[key]]),player,true);
    }
    account(root,w);
    player.draw(0);
  };
})();
