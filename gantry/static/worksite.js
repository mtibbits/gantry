"use strict";
// The worksite page's own script (#9): the leaf details pane (#80), the trace and zoom,
// and the lane schedule drawn from gantrySchedule.plan. Every record value is
// inserted as text, or through esc; a class comes from CLASS_SET only; a
// lookup by key is a Map. Listeners are delegated on document, but for load and
// hashchange, which only the window gets.
(function () {
  const ESC = new Map([["&", "&amp;"], ["<", "&lt;"], [">", "&gt;"], ['"', "&quot;"], ["'", "&#39;"]]);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ESC.get(c));
  // gantry/render.py's CLASS_TOKENS; a test holds the two equal.
  const CLASS_SET = new Set([
    "m-haiku", "m-sonnet", "m-opus", "m-fable", "m-other", "m-none",
    "st-pending", "st-wip", "st-stuck", "st-blocked", "st-parked", "st-other",
    "crit", "near", "free", "unest", "pr-hi", "pr-p0",
  ]);
  const tok = (t) => (typeof t === "string" && CLASS_SET.has(t) ? t : "");
  const classTokens = () => Array.from(CLASS_SET).sort();
  globalThis.gantryPage = Object.freeze({ esc, classTokens });

  // --- the trace selection (#20): a reducer and its marks, with no DOM ---------
  // state: {selected: string|null, hover: string|null}; the page feeds the
  // pinned leaf (#80) in as the hover. Rows and lanes are
  // looked up in Maps built from the data's arrays: no key indexes an object.

  const isText = (v) => typeof v === "string";
  const isObj = (v) => v !== null && typeof v === "object";

  function step(state, event) {
    const ok = isObj(state) && (state.selected === null || isText(state.selected));
    const e = isObj(event) ? event : {};
    if (!ok) return state;
    const next = (selected, hover) => ({ selected, hover });
    if (e.type === "select" && isText(e.id)) return next(state.selected === e.id ? null : e.id, state.hover);
    if (e.type === "key" && e.key === "Escape") return next(null, state.hover);
    if (e.type === "key" && (e.key === "Enter" || e.key === " ") && isText(e.id)) {
      return step(state, { type: "select", id: e.id });
    }
    if (e.type === "hover" && isText(e.leaf)) return next(state.selected, e.leaf);
    if (e.type === "leave") return next(state.selected, null);
    return state;
  }

  const HOWS = new Set(["direct", "indirect"]);

  // view: {lane_of: [[leafKey, laneIndex], ...], collapsed: [laneIndex, ...]}
  function marks(trace, state, view) {
    const hover = isObj(state) && isText(state.hover) ? state.hover : null;
    const out = { selected: null, selecting: false, leaves: new Map(), needs: [], lanes: [], tracing: hover,
      upstream: [], chain: [], foreign: new Map(), objective: [] };
    if (!isObj(trace) || !Array.isArray(trace.requirements)) return out;
    const rows = new Map(trace.requirements.map((r) => [r.id, r]));
    const id = isObj(state) && isText(state.selected) ? state.selected : null;
    const row = id === null ? undefined : rows.get(id);
    if (row === undefined) return out;
    out.selected = id;
    out.leaves = new Map(row.light);
    // The objective mark (#79): the drawn serving leaves that serve the row at objective only, in row order.
    const tail = Array.isArray(row.objective_only) ? row.objective_only : [];
    out.objective = tail.filter((k) => isText(k) && out.leaves.has(k));
    // Leaves on other sites (#21): index into trace.foreign -> how. They light
    // their panel item and never dim the network, so `selecting` ignores them.
    const lit = Array.isArray(row.foreign) ? row.foreign : [];
    out.foreign = new Map(lit.filter((f) => Array.isArray(f) && Number.isInteger(f[0]) && HOWS.has(f[1])));
    // The path (#77): the open leaves the serving leaves wait on, in work order, and the heaviest chain.
    const path = isObj(row.path) ? row.path : {};
    const order = Array.isArray(path.order) ? path.order : [];
    out.upstream = order.filter((o) => Array.isArray(o) && o[1] === "upstream").map((o) => o[0]);
    out.chain = Array.isArray(path.chain) ? path.chain.slice() : [];
    out.selecting = out.leaves.size > 0 || out.upstream.length > 0;
    out.needs = row.needs.filter((n) => rows.has(n));
    const v = isObj(view) ? view : {};
    const laneOf = new Map(Array.isArray(v.lane_of) ? v.lane_of : []);
    const collapsed = new Set(Array.isArray(v.collapsed) ? v.collapsed : []);
    const counts = new Map();
    for (const k of [...out.leaves.keys(), ...out.upstream]) {
      const lane = laneOf.get(k);
      if (lane !== undefined && collapsed.has(lane)) counts.set(lane, (counts.get(lane) || 0) + 1);
    }
    out.lanes = Array.from(counts).sort((a, b) => a[0] - b[0]);
    return out;
  }

  // The working day a plan ends the targets' work in (#77): views/worksite.py's
  // plan_finish_day, with toFixed(9) for its round(end, 9). `plan` is a Map or
  // its [key, [start, end, lane]] pairs; null when no target is in it.
  function endDay(plan, targets, hoursPerDay) {
    const p = plan instanceof Map ? plan : new Map(plan);
    let end = null;
    for (const k of targets) {
      const v = p.get(k);
      if (v !== undefined) end = Math.max(end === null ? 0 : end, v[1] / hoursPerDay);
    }
    return end === null ? null : Math.max(1, Math.ceil(Number(end.toFixed(9))));
  }

  // Hours as text: half up to one decimal, a whole number bare (views/worksite.py's _num1).
  const num = (x) => (Math.round(x * 10) / 10).toString();

  globalThis.gantryTrace = Object.freeze({ step, marks, endDay, num });

  const block = document.getElementById("gantry-data");
  if (block === null) return;
  const DATA = JSON.parse(block.textContent);
  const leaves = new Map(DATA.leaves.map((leaf) => [leaf.key, leaf]));
  // The page's trace (#20); null on a page rendered without one.
  const TRACE = DATA.trace === undefined ? null : DATA.trace;
  const traceIds = new Map(TRACE === null ? [] : TRACE.leaves);
  const lanes = DATA.lanes;
  const items = DATA.schedule.items;
  const HPD = DATA.hours_per_day;
  const ELLIPSIS = "\u2026";
  const cut = (s, n) => (s.length > n ? s.slice(0, n - 1).trimEnd() + ELLIPSIS : s);
  const laneText = (i) => [lanes[i].tag, lanes[i].name].filter((s) => s !== "").join(" ");
  const lanesText = (k) => (k === 1 ? "1 lane" : k + " lanes");
  // The page's count texts (#10): numbers only are filled in.
  const count = (n, many, one) => (n === 1 ? one : many.split("{n}").join(String(n)));
  const includes = (n) => count(n, DATA.texts.includes, DATA.texts.includes_one);
  const fillIn = (t, pairs) => pairs.reduce((s, [name, v]) => s.split("{" + name + "}").join(String(v)), t);
  const onPath = new Set(DATA.network.path);
  // A leaf's hours come from its own est (devagent's reading, #13), shown as a range when it is one.
  const sourceText = (leaf) => {
    if (leaf.source === "est") {
      return leaf.lo === leaf.hi ? " (from its est: value)"
        : " (from its est: range " + num(leaf.lo) + " to " + num(leaf.hi) + ")";
    }
    return leaf.source === "default" ? " (unestimated: the default unit)" : "";
  };

  // --- the leaf details, built as text ---------------------------------------

  function line(parent, parts) {
    const div = document.createElement("div");
    parts.forEach(([label, value], i) => {
      if (i) div.append(" \u00b7 ");
      if (label !== null) {
        const k = document.createElement("span");
        k.className = "k";
        k.textContent = label;
        div.append(k, " ");
      }
      div.append(String(value));
    });
    parent.append(div);
  }

  function leafLines(box, leaf) {
    const title = document.createElement("div");
    const key = document.createElement("span");
    key.className = "mono";
    key.textContent = leaf.key;
    title.append(key, " ", leaf.title);
    box.append(title);
    line(box, [["Epic:", laneText(leaf.lane)], ["priority", leaf.priority === null ? "none" : leaf.priority],
      ["scheduled as", "P" + leaf.eff]]);
    // The provenance label (a fixed text) only on an est estimate; the effort bucket from the leaf's row.
    line(box, [["Hours:", num(leaf.hours) + sourceText(leaf)]]
      .concat(leaf.provenance === null ? [] : [[null, leaf.provenance]])
      .concat(leaf.effort === null ? [] : [["effort", leaf.effort]])
      .concat(leaf.non_time === null ? [] : [["Not in the hours:", leaf.non_time]])
      .concat(leaf.mark === null ? [] : [["state", leaf.mark]]));
    if (leaf.models !== null) {
      line(box, [["Thinking:", leaf.models[0] === null ? "none" : leaf.models[0]],
        ["checking", leaf.models[1] === null ? "none" : leaf.models[1]]]);
    }
    if (leaf.flags.length) line(box, [["Flags:", leaf.flags.join(", ")]]);
    if (leaf.meta.length) line(box, [["Metadata:", leaf.meta.map(([k, v]) => k + ": " + v).join("; ")]]);
    const ids = traceIds.get(leaf.key);
    if (ids !== undefined) line(box, [[DATA.texts.satisfies, ids.map(([, label]) => label).join(", ")]]);
    // A full build's flag (#68): the leaf waits on a leaf of another site.
    if (leaf.other_site !== null) line(box, [[null, leaf.other_site]]);
    if (leaf.foreign.length) line(box, [["Waits on:", leaf.foreign.join("; ")]]);
  }

  // --- the network ----------------------------------------------------------

  const svg = document.querySelector("svg.net");

  function walk(start, side) {
    const seen = new Set();
    const stack = leaves.get(start)[side].slice();
    while (stack.length) {
      const k = stack.pop();
      if (seen.has(k)) continue;
      seen.add(k);
      stack.push(...leaves.get(k)[side]);
    }
    return seen;
  }

  // A leaf's network lines in the pane: its slot, slack, neighbours and trace size.
  function netLines(box, leaf) {
    const up = walk(leaf.key, "preds");
    const down = walk(leaf.key, "succs");
    line(box, [["Earliest slot:", leaf.es + 1], ["slack", leaf.slack === null ? DATA.texts.slack_none : leaf.slack]]);
    // A leaf with boxes on another site has its waits-on line already; "none" would contradict it.
    const waits = leaf.preds.length || !leaf.fboxes.length ? [["Waits on:", leaf.preds.join(", ") || "none"]] : [];
    line(box, waits.concat([["unblocks", leaf.succs.join(", ") || "none"],
      [null, up.size + " upstream, " + down.size + " downstream"]]));
  }

  function setZoom(mode) {
    if (svg !== null) svg.classList.toggle("mode-wave", mode === "wave");
    for (const b of controls("zoom")) b.setAttribute("aria-pressed", String(b.getAttribute("data-value") === mode));
  }

  // --- the schedule ---------------------------------------------------------

  const host = document.getElementById("gantt");
  const limitLine = document.getElementById("g-limit");
  const datesLine = document.getElementById("g-dates");
  const summaryLine = document.getElementById("g-sum");
  const select = Array.from(document.querySelectorAll("select[data-control]"))
    .find((s) => s.getAttribute("data-control") === "lanes");
  const LABW = 320;
  const TW = 860;
  const PADR = 70;
  const TOP = 34;
  const LH = 19;
  const TRK = 16;
  // A chain rail's stroke width: .rail.req-chain's in worksite.html, held equal by a test (#139).
  const RAIL = 3;
  const WLH = 40;
  // .g-lit's font size in worksite.html, held equal by a test: a collapsed lane's
  // `{n} lit` takes the line under its subtitle (y + 33 + 11 <= y + GH, GH >= 44), so it
  // overprints no label text (#116).
  const LIT_DY = 11;
  const open = new Set();
  let k = select === undefined ? DATA.lanes_default : Number(select.value);
  let group = "epic";
  let rows = [];
  let byKey = new Map();
  let end = 0;
  let critEnd = 0;
  let span = 20;
  let planNow = new Map();
  const W = LABW + TW + PADR;
  const px = (d) => LABW + (d / span) * TW;

  function controls(name) {
    return Array.from(document.querySelectorAll("button[data-control]"))
      .filter((b) => b.getAttribute("data-control") === name);
  }

  function compute() {
    const p = gantrySchedule.plan(items, k);
    planNow = p;
    rows = items.map((item) => {
      const [a, b, wl] = p.get(item.key);
      return { leaf: leaves.get(item.key), a: a / HPD, b: b / HPD, wl };
    });
    byKey = new Map(rows.map((r) => [r.leaf.key, r]));
    end = rows.reduce((m, r) => Math.max(m, r.b), 0);
    span = Math.max(5, Math.ceil(end / 5) * 5);
    // gantry/views/worksite.py's summary_text, step for step (U6): sums in
    // items order, rounding last and half up.
    let busy = 0;
    let chain = 0;
    critEnd = 0;
    for (const r of rows) {
      busy += r.b - r.a;
      if (onPath.has(r.leaf.key)) {
        chain += r.b - r.a;
        critEnd = Math.max(critEnd, r.b);
      }
    }
    if (summaryLine !== null) {
      const u = DATA.unestimated;
      summaryLine.setAttribute("data-unestimated", String(u.site));
      summaryLine.setAttribute("data-unestimated-chain", String(u.path));
      let text = "";
      if (rows.length) {
        const figures = [["lanes", lanesText(k)], ["end", Math.round(end)], ["even", Math.round(busy / k)],
          ["busy", Math.round(busy / (k * end) * 100)]];
        if (onPath.size === 0) {
          // No chain: no chain figures (summary_text's same branch).
          text = fillIn(DATA.texts.summary_no_chain, figures) + (u.site ? " The plan " + includes(u.site) + "." : "");
        } else {
          text = fillIn(DATA.texts.summary, figures.concat([["crit", Math.round(critEnd)], ["chain", Math.round(chain)]]));
          if (u.site) {
            const form = u.site === 1 ? DATA.texts.summary_unest_one : DATA.texts.summary_unest;
            text += " The plan " + fillIn(form, [["n", u.site], ["m", u.path]]) + ".";
          }
        }
      }
      summaryLine.textContent = text;
    }
    if (limitLine !== null) {
      const name = items.length ? gantrySchedule.limit(items, k) : null;
      const text = name === "chain" ? DATA.texts.chain : name === "capacity" ? DATA.texts.capacity : "";
      limitLine.textContent = text.split("{lanes}").join(lanesText(k));
    }
  }

  function stack(list) {
    const ends = [];
    const at = list.map((r) => {
      let t = ends.findIndex((e) => e <= r.a + 1e-9);
      if (t < 0) {
        t = ends.length;
        ends.push(0);
      }
      ends[t] = r.b;
      return t;
    });
    return { at, n: Math.max(1, ends.length) };
  }

  function segClass(leaf) {
    return ["seg", leaf.sclass === "crit" ? "crit" : "", leaf.mc === null ? "" : tok(leaf.mc[0]), tok(leaf.sc),
      leaf.unestimated ? tok("unest") : ""].filter((c) => c !== "").join(" ");
  }

  function extent(r) {
    const x = px(r.a);
    return [x, Math.max(1.2, px(r.b) - x)];
  }

  function bar(r, y, h) {
    const [x, w] = extent(r);
    // Its rails first: they carry no data-item, so a data-item lookup still finds the bar before its mark.
    let out = rail(r.leaf.key, x, w, y, h) +
      '<rect class="' + segClass(r.leaf) + '" data-item="' + esc(r.leaf.key) + '" data-lane="' + r.leaf.lane +
      '" x="' + num(x) + '" y="' + num(y) + '" width="' + num(w) + '" height="' + h + '" tabindex="0"/>';
    const mark = tok(r.leaf.prio_mark);
    if (mark !== "") {
      out += '<circle class="pmark ' + mark + '" data-item="' + esc(r.leaf.key) + '" cx="' + num(x + Math.min(w / 2, 5)) +
        '" cy="' + num(y - 3) + '" r="2.2"/>';
    }
    return out;
  }

  // A bar's rails (#139): one stroke just above its top edge and one just below its bottom edge,
  // each as wide as the bar. Painted only on a chain leaf, so its heavier mark lies over no other
  // bar and shows through no fill.
  function rail(key, x, w, y, h) {
    return '<path class="rail" data-leaf="' + esc(key) + '" aria-hidden="true" d="M' + num(x) + " " +
      num(y - RAIL / 2) + "h" + num(w) + "M" + num(x) + " " + num(y + h + RAIL / 2) + "h" + num(w) + '"/>';
  }

  function laneRect(i, y, h) {
    return '<rect class="lane' + (i % 2 ? " alt" : "") + '" x="0" y="' + y + '" width="' + W + '" height="' + h + '"/>';
  }

  function text(cls, x, y, value, anchor) {
    return '<text class="' + cls + '" x="' + num(x) + '" y="' + num(y) + '"' +
      (anchor ? ' text-anchor="' + anchor + '"' : "") + ">" + esc(value) + "</text>";
  }

  function render() {
    draw();
    applyMarks();
    lightBars();
    // A redraw that detached a resting item leaves no pointerout to cancel its rest.
    if (rest !== null && !rest.item.isConnected) cancelRest();
  }

  function draw() {
    for (const b of controls("expand")) b.disabled = group !== "epic";
    if (datesLine !== null) {
      // Every drawn date depends on the whole schedule: the site's N.
      const n = DATA.unestimated.site;
      datesLine.setAttribute("data-unestimated", String(n));
      datesLine.textContent = n ? count(n, DATA.texts.dates, DATA.texts.dates_one) : "";
    }
    if (host === null) return;
    if (!rows.length) {
      host.replaceChildren();
      return;
    }
    const out = [];
    let y = TOP;
    if (group === "epic") {
      lanes.forEach((ln, li) => {
        const list = rows.filter((r) => r.leaf.lane === li).sort((p, q) => p.a - q.a);
        if (!list.length) return;
        const isOpen = open.has(li);
        const st = stack(list);
        const GH = Math.max(44, st.n * TRK + 12);
        const h = GH + (isOpen ? list.length * LH + 6 : 0);
        const hours = list.reduce((s, r) => s + r.leaf.hours, 0);
        const first = list[0].a;
        const last = list.reduce((m, r) => Math.max(m, r.b), 0);
        out.push(laneRect(li, y, h));
        const unest = ln.unestimated;
        out.push('<g class="g-toggle" data-lane="' + li + '" data-unestimated="' + unest +
          '" tabindex="0" role="button" aria-expanded="' + isOpen + '">' +
          '<rect x="0" y="' + y + '" width="' + (LABW - 8) + '" height="' + GH + '"/>' +
          text("g-name", 14, y + 18, (isOpen ? "\u25be " : "\u25b8 ") + cut(laneText(li), 40)) +
          text("g-sub", 28, y + 33, list.length + (list.length === 1 ? " leaf" : " leaves") + " \u00b7 " + num(hours) +
            " h \u00b7 days " + num(first) + "\u2013" + num(last) + (unest ? " \u00b7 " + includes(unest) : "")) +
          "</g>");
        const top = y + (GH - st.n * TRK) / 2;
        list.forEach((r, j) => out.push(bar(r, top + st.at[j] * TRK + 5, TRK - 5)));
        if (isOpen) {
          list.forEach((r, j) => {
            const ry = y + GH + j * LH + 13;
            const [x, w] = extent(r);
            out.push(text("g-leaf", 28, ry, cut(r.leaf.key + " " + r.leaf.title, 44)));
            if (r.leaf.priority !== null) out.push(text("g-prio", LABW - 12, ry, cut(r.leaf.priority, 8), "end"));
            out.push(bar(r, ry - 9, 11));
            out.push(text("g-hrs", x + w + 5, ry, num(r.leaf.hours) + " h" + (r.leaf.unestimated ? ", unestimated" : "")));
            if (r.leaf.mark !== null) out.push(text("g-mark", x + w + 90, ry, r.leaf.mark));
          });
        }
        y += h;
      });
    } else {
      for (let wl = 0; wl < k; wl++) {
        const list = rows.filter((r) => r.wl === wl).sort((p, q) => p.a - q.a);
        const busy = list.reduce((s, r) => s + (r.b - r.a), 0);
        out.push(laneRect(wl, y, WLH));
        out.push(text("g-name", 14, y + 17, "Lane " + (wl + 1)));
        out.push(text("g-sub", 14, y + 32, list.length + (list.length === 1 ? " leaf" : " leaves") + " \u00b7 busy " +
          Math.round((busy / end) * 100) + "% of the plan"));
        list.forEach((r) => out.push(bar(r, y + 12, 20)));
        y += WLH;
      }
    }
    const H = y + 8;
    const axis = [];
    // At most about 40 ticks past 800 days: a leaf's hours come from an untrusted document (#13).
    const step = span > 120 ? Math.max(20, Math.ceil(span / 800) * 20) : span > 40 ? 10 : 5;
    for (let d = 0; d <= span; d += step) {
      axis.push('<line class="g-grid" x1="' + num(px(d)) + '" y1="' + (TOP - 6) + '" x2="' + num(px(d)) + '" y2="' + H + '"/>');
      axis.push(text("g-axis", px(d), TOP - 12, d === 0 ? "day 0" : String(d), "middle"));
    }
    axis.push(text("g-axis", 14, TOP - 12, "working days, " + HPD + " agent-hours per lane"));
    // Both finish marks are built on every leaf's hours: the site's N.
    const u = DATA.unestimated.site;
    const note = u ? "; " + includes(u) : "";
    const markLine = (cls, d, label) => '<line class="' + cls + '" data-unestimated="' + u + '" x1="' + num(px(d)) +
      '" y1="' + (TOP - 4) + '" x2="' + num(px(d)) + '" y2="' + H + '"><title>' + esc(label + num(d) + note) +
      "</title></line>";
    const chainShown = DATA.network.path.length > 0;
    const marks = (chainShown ? markLine("mk-crit", critEnd, "the critical chain ends around day ") : "") +
      markLine("mk-end", end, "all open work ends around day ");
    const label = "Schedule of the open leaves on " + lanesText(k) + "." + (chainShown
      ? " The critical chain finishes around working day " + Math.round(critEnd) + " and all work around day " +
        Math.round(end) + "."
      : " All work finishes around working day " + Math.round(end) + ".");
    host.innerHTML = '<svg class="gantt" viewBox="0 0 ' + W + " " + H + '" width="' + W + '" height="' + H +
      '" role="img" aria-label="' + esc(label) + '">' + axis.join("") + out.join("") + marks + "</svg>";
  }

  // A leaf's schedule line in the pane, from the current plan.
  function schedLines(box, key) {
    const r = byKey.get(key);
    if (r === undefined) return;
    line(box, [["Scheduled:", "lane " + (r.wl + 1) + ", days " + num(r.a) + "\u2013" + num(r.b)],
      [null, schedRole(r.leaf)]]);
  }

  function schedRole(leaf) {
    if (leaf.sclass === "crit") return onPath.has(leaf.key) ? DATA.texts.crit_path : DATA.texts.crit_other;
    if (leaf.linked) return "linked in the network";
    return leaf.other_site !== null ? leaf.other_site : "no links: could move anywhere";
  }

  function setGroup(g) {
    group = g;
    for (const b of controls("group")) b.setAttribute("aria-pressed", String(b.getAttribute("data-value") === g));
    render();
  }

  function toggle(li) {
    if (open.has(li)) open.delete(li);
    else open.add(li);
    render();
  }

  // --- the trace selection, applied (#20) ------------------------------------
  // One state; every change goes through gantryTrace.step, then applyMarks,
  // which sets fixed classes on elements matched with getAttribute.

  const HOW_CLASS = new Map([["direct", "req-direct"], ["indirect", "req-indirect"], ["upstream", "req-upstream"]]);
  let sel = { selected: null, hover: null };
  const LANE_OF = DATA.leaves.map((leaf) => [leaf.key, leaf.lane]);

  function view() {
    return {
      lane_of: LANE_OF,
      collapsed: group === "epic" ? lanes.map((_, i) => i).filter((i) => !open.has(i)) : [],
    };
  }

  // One mark per leaf: how it serves the selection, else "upstream"; the chain and objective marks compose with it.
  function mark(el, m, upstream, chain, objective) {
    const key = el.getAttribute("data-item") ?? el.getAttribute("data-leaf");
    const how = m.leaves.has(key) ? m.leaves.get(key) : upstream.has(key) ? "upstream" : undefined;
    for (const c of HOW_CLASS.values()) el.classList.remove(c);
    if (how !== undefined) el.classList.add(HOW_CLASS.get(how));
    el.classList.toggle("req-chain", chain.has(key));
    el.classList.toggle("req-objective", objective.has(key));
  }

  // --- the path box (#77), built as text -------------------------------------

  const pathBox = document.getElementById("req-path");
  const MARK_WORDS = new Map([["direct", DATA.texts.path_direct], ["indirect", DATA.texts.path_indirect],
    ["upstream", DATA.texts.path_upstream]]);
  let boxFor = null;

  function para(parent, text, cls) {
    const p = document.createElement("p");
    if (cls !== undefined) p.setAttribute("class", cls);
    p.textContent = text;
    parent.append(p);
    return p;
  }

  function list(cls, entries, fill) {
    if (!entries.length) return;
    const ul = document.createElement("ul");
    ul.setAttribute("class", cls);
    for (const entry of entries) {
      const li = document.createElement("li");
      fill(li, entry);
      ul.append(li);
    }
    pathBox.append(ul);
  }

  // E (#77) or, with texts.path_end_t, E_t (#79): the day the plan at the current lane count ends `path`'s targets.
  function endText(path, template) {
    const day = gantryTrace.endDay(planNow, path.targets, HPD);
    return day === null ? null : fillIn(template, [["lanes", lanesText(k)], ["day", day]]);
  }

  function section(word, statement) {
    para(pathBox, word, "path-section");
    if (isText(statement) && statement !== "") para(pathBox, statement, "path-statement");
  }

  function figures(path, lines, cls, template) {
    if (path.order.length) para(pathBox, DATA.texts.label, "label");
    for (const text of lines) para(pathBox, text);
    const end = endText(path, template);
    if (end !== null) para(pathBox, end, cls).setAttribute("aria-live", "polite");
  }

  function reasons(path) {
    if (path.incomplete.length) para(pathBox, DATA.texts.path_incomplete, "label");
    list("path-why", path.incomplete, (li, text) => { li.textContent = text; });
  }

  function workOrder(order, chainKeys, tail) {
    const chain = new Set(chainKeys);
    list("path-list", order, (li, [key, how]) => {
      const leaf = leaves.get(key);
      const id = document.createElement("span");
      id.setAttribute("class", "mono");
      id.textContent = key;
      const parts = leaf === undefined ? [] : [leaf.issue === null ? DATA.texts.no_issue_id : leaf.issue, leaf.title,
        num(leaf.hours) + " h"];
      parts.push(MARK_WORDS.get(how) || how);
      if (tail.has(key)) parts.push(DATA.texts.mark_objective);
      if (chain.has(key)) parts.push(DATA.texts.mark_chain);
      li.append(id, document.createTextNode(" \u00b7 " + parts.join(" \u00b7 ")));
    });
  }

  // #77's box; split into Threshold and Objective (#79) when the row has a threshold_path.
  // `tail` is marks()' objective set: the row's drawn objective-only leaves.
  function fillBox(row, tail) {
    pathBox.replaceChildren();
    const path = row.path;
    const t = isObj(row.threshold_path) ? row.threshold_path : null;
    if (t === null) {
      if (isText(row.threshold)) section(DATA.texts.section_t, row.threshold);
      if (isText(row.objective)) section(DATA.texts.section_o, row.objective);
      figures(path, path.lines, "path-end", DATA.texts.path_end);
      workOrder(path.order, path.chain, tail);
      reasons(path);
      return;
    }
    section(DATA.texts.section_t, row.threshold);
    figures(t, t.lines, "path-end-t", DATA.texts.path_end_t);
    list("path-waits", t.waits, (li, text) => { li.textContent = text; });
    reasons(t);
    section(DATA.texts.section_o, row.objective);
    figures(path, t.objective_lines, "path-end", DATA.texts.path_end);
    reasons(path);
    workOrder(t.order, t.chain, tail);
    if (t.order.length && t.rest.length) {
      const hr = document.createElement("hr");
      hr.setAttribute("class", "path-divider");
      pathBox.append(hr);
    }
    workOrder(t.rest, path.chain, tail);
  }

  // Rebuilt only when the selection changes; a lane change rewrites the end-day line alone,
  // so its aria-live region announces the new day and every other redraw leaves the box be.
  function applyBox(id, objective) {
    if (pathBox === null) return;
    const row = id === null || TRACE === null ? undefined : TRACE.requirements.find((r) => r.id === id);
    const path = row === undefined || !isObj(row.path) || row.path.state === "constraint" ? null : row.path;
    const key = path === null ? null : id;
    if (key !== (boxFor === null ? null : boxFor.id)) {
      boxFor = key === null ? null : { id: key, lanes: k };
      if (path === null) pathBox.replaceChildren();
      else fillBox(row, objective);
      pathBox.classList.toggle("gone", path === null);
      return;
    }
    if (boxFor !== null && boxFor.lanes !== k) {
      boxFor.lanes = k;
      const end = pathBox.querySelector(".path-end");
      if (end !== null) end.textContent = endText(path, DATA.texts.path_end) || "";
      const endT = pathBox.querySelector(".path-end-t");
      if (endT !== null) endT.textContent = endText(row.threshold_path, DATA.texts.path_end_t) || "";
    }
  }

  function applyMarks() {
    const m = gantryTrace.marks(TRACE, sel, view());
    const needs = new Set(m.needs);
    const upstream = new Set(m.upstream);
    const chain = new Set(m.chain);
    const objective = new Set(m.objective);
    applyBox(m.selected, objective);
    if (svg !== null) {
      svg.classList.toggle("tracing", m.tracing !== null);
      svg.classList.toggle("selecting", m.selecting);
      for (const g of svg.querySelectorAll(".node")) mark(g, m, upstream, chain, objective);
    }
    if (host !== null) {
      host.classList.toggle("selecting", m.selecting);
      for (const s of host.querySelectorAll(".seg, .rail")) mark(s, m, upstream, chain, objective);
      const lit = new Map(m.lanes);
      for (const g of host.querySelectorAll(".g-toggle")) {
        for (const old of g.querySelectorAll(".g-lit")) old.remove();
        const n = lit.get(Number(g.getAttribute("data-lane")));
        if (n === undefined) continue;
        const sub = g.querySelector(".g-sub");
        const t = document.createElementNS("http://www.w3.org/2000/svg", "text");
        t.setAttribute("class", "g-lit");
        t.setAttribute("data-lane", g.getAttribute("data-lane"));
        t.setAttribute("x", String(LABW - 16));
        t.setAttribute("y", sub === null ? "0" : String(Number(sub.getAttribute("y")) + LIT_DY));
        t.setAttribute("text-anchor", "end");
        // One form for every n.
        t.textContent = fillIn(DATA.texts.lit, [["n", n]]);
        g.append(t);
      }
    }
    for (const li of document.querySelectorAll("li.xleaf")) {
      const how = m.foreign.get(Number(li.getAttribute("data-item")));
      for (const c of HOW_CLASS.values()) li.classList.remove(c);
      if (how !== undefined) li.classList.add(HOW_CLASS.get(how));
    }
    for (const el of document.querySelectorAll("li.req, g.chip")) {
      const r = el.getAttribute("data-req");
      el.classList.toggle("req-on", r === m.selected);
      el.classList.toggle("req-need", needs.has(r));
      if (el.classList.contains("chip")) el.setAttribute("aria-pressed", String(r === m.selected));
    }
    for (const b of controls("requirement")) b.setAttribute("aria-pressed", String(b.getAttribute("data-value") === m.selected));
  }

  function choose(event) {
    const was = sel;
    sel = gantryTrace.step(sel, event);
    // Only the tracing class follows the hover, the pinned leaf (#80); a new selection redraws every mark.
    // The hover branch mirrors marks().tracing: change both together.
    if (sel.selected !== was.selected) applyMarks();
    else if (svg !== null) svg.classList.toggle("tracing", sel.hover !== null);
  }

  // A row's detail list: #20's serving leaves not drawn, or its linked tests (#74).
  function toggleDetail(button, cls = "req-detail") {
    const li = button.closest("li");
    const box = li === null ? undefined : Array.from(li.children).find((c) => c.classList.contains(cls));
    if (box === undefined) return;
    const shown = box.classList.toggle("gone") === false;
    button.setAttribute("aria-expanded", String(shown));
  }

  // --- the leaf details pane (#80) ---------------------------------------------
  // One pinned leaf, kept until another is pinned or it is unpinned. Its
  // details fill the pane, its trace feeds the selection state as its hover,
  // and each change is announced on one status element that is never rebuilt.

  const REST_MS = 300;
  const pane = document.getElementById("pane");
  const pinStatus = document.getElementById("pin-status");
  const sheet = pane === null ? null : pane.closest(".sheet");
  // The pane's resting content, saved as the server rendered it.
  const restPane = pane === null ? null : Array.from(pane.childNodes, (n) => n.cloneNode(true));
  let pinned = null; // the pinned leaf's key
  let pinnedBy = null; // the item that last pinned it
  let rest = null; // a pending rest: {item, timer}
  let lastFocusin = null;
  let scriptFocus = false;

  // The drawn item holding node: a network box or a schedule bar of a leaf
  // this page knows. A priority dot belongs to its bar. A chip is not its
  // leaf (#20), and a box on another site is no item.
  function itemOf(node) {
    if (!(node instanceof Element) || node.closest(".chip") !== null) return null;
    let el = node.closest(".node, .seg, .pmark");
    if (el !== null && el.classList.contains("pmark")) {
      const prev = el.previousElementSibling;
      const key = el.getAttribute("data-item");
      el = prev !== null && prev.classList.contains("seg") && key !== null && prev.getAttribute("data-item") === key
        ? prev : null;
    }
    if (el === null) return null;
    const key = el.getAttribute("data-item");
    return key !== null && leaves.has(key) ? el : null;
  }

  // Whether the leaf has a box in the network: the data sets es exactly for drawn boxes.
  function inNet(key) {
    return key !== null && svg !== null && leaves.get(key).es !== null;
  }

  // Whether node lies in item: a chip inside a box is outside it, a bar's priority dot inside its bar.
  function inside(node, item) {
    return itemOf(node) === item;
  }

  function cancelRest() {
    if (rest !== null) {
      clearTimeout(rest.timer);
      rest = null;
    }
  }

  function fillPane(key) {
    const leaf = leaves.get(key);
    const head = document.createElement("div");
    head.className = "pin";
    const label = document.createElement("span");
    label.className = "k";
    label.textContent = DATA.texts.pinned;
    const id = document.createElement("span");
    id.className = "mono";
    id.textContent = key;
    const button = document.createElement("button");
    button.setAttribute("type", "button");
    button.setAttribute("data-control", "unpin");
    button.textContent = DATA.texts.unpin;
    head.append(label, " ", id, button);
    pane.replaceChildren(head);
    leafLines(pane, leaf);
    if (inNet(key)) netLines(pane, leaf);
    const sched = document.createElement("div");
    sched.className = "pane-sched";
    pane.append(sched);
    refreshSched();
  }

  // The pane's schedule lines, from the current plan.
  function refreshSched() {
    const sched = pinned === null ? null : pane.querySelector(".pane-sched");
    if (sched === null) return;
    sched.replaceChildren();
    schedLines(sched, pinned);
  }

  function pin(item) {
    cancelRest();
    if (pane === null) return;
    const key = item.getAttribute("data-item");
    pinnedBy = item;
    // The same leaf again: only where focus returns to on unpin changes.
    if (key === pinned) return;
    // Read before the rebuild, as unpin does: focus inside the pane moves to the new Unpin.
    const active = document.activeElement;
    const inPane = active !== pane && active !== null && pane.contains(active);
    pinned = key;
    fillPane(key);
    pane.scrollTop = 0;
    sheet.classList.add("pinned");
    light();
    const words = { key, title: leaves.get(key).title.replace(/\.$/, "") };
    pinStatus.textContent = DATA.texts.pin_status.replace(/\{(key|title)\}/g, (_, name) => words[name]);
    if (inPane) quietFocus(pane.querySelector('[data-control="unpin"]'));
  }

  // The first drawn item of the key in one view, else in the other; the view
  // is the one `by` was drawn in, read from its class, since a redraw may have
  // detached it.
  function drawnItem(key, by) {
    const views = by !== null && by.classList.contains("seg") ? [host, svg] : [svg, host];
    for (const view of views) {
      if (view === null) continue;
      const found = Array.from(view.querySelectorAll(".node, .seg")).find((el) => el.getAttribute("data-item") === key);
      if (found !== undefined) return found;
    }
    return null;
  }

  function unpin() {
    cancelRest();
    if (pinned === null) return;
    // Read before the rebuild: the aside itself stays, and focus on it stays.
    const active = document.activeElement;
    const inPane = active !== pane && active !== null && pane.contains(active);
    const key = pinned;
    pinned = null;
    pane.replaceChildren(...restPane.map((n) => n.cloneNode(true)));
    sheet.classList.remove("pinned");
    light();
    pinStatus.textContent = DATA.texts.unpinned;
    if (inPane) {
      // Focus goes back to the item that last pinned the leaf, else to the leaf's
      // drawn item, else to the pane; a script's focus pins nothing.
      const target = pinnedBy !== null && pinnedBy.isConnected ? pinnedBy : drawnItem(key, pinnedBy);
      quietFocus(target === null ? pane : target);
    }
    pinnedBy = null;
  }

  // Focus moved by the page itself: it pins nothing and scrolls nothing.
  function quietFocus(target) {
    scriptFocus = true;
    try {
      target.focus({ preventScroll: true });
    } finally {
      scriptFocus = false;
    }
  }

  // The pinned leaf's highlights: its trace in the network, its bars in the schedule.
  function light() {
    const on = inNet(pinned);
    choose(on ? { type: "hover", leaf: pinned } : { type: "leave" });
    if (svg !== null) {
      const up = on ? walk(pinned, "preds") : new Set();
      const down = on ? walk(pinned, "succs") : new Set();
      const inUp = (x) => on && (x === pinned || up.has(x));
      const inDown = (x) => on && (x === pinned || down.has(x));
      for (const g of svg.querySelectorAll(".node")) {
        const x = g.getAttribute("data-item");
        g.classList.toggle("lit", inUp(x) || inDown(x));
      }
      for (const e of svg.querySelectorAll(".edge")) {
        const u = e.getAttribute("data-u");
        const v = e.getAttribute("data-v");
        e.classList.toggle("lit", (inUp(u) && inUp(v)) || (inDown(u) && inDown(v)));
      }
    }
    lightBars();
  }

  // The pinned leaf's bars; a redraw of the schedule alone needs only these.
  function lightBars() {
    if (host === null) return;
    for (const s of host.querySelectorAll(".seg")) s.classList.toggle("hot", pinned !== null && s.getAttribute("data-item") === pinned);
  }

  // --- delegated listeners ----------------------------------------------------

  document.addEventListener("focusin", (e) => {
    const prev = lastFocusin;
    lastFocusin = e.target;
    // A script's own focus, and focus coming back to the same element (a
    // return to the window), pin nothing.
    if (scriptFocus || e.target === prev) return;
    const item = itemOf(e.target);
    if (item !== null) pin(item);
  });
  // A mouse or pen resting REST_MS on an item pins it; a touch never rests.
  const restsBy = (e) => e.pointerType === "mouse" || e.pointerType === "pen";
  document.addEventListener("pointerover", (e) => {
    if (!restsBy(e)) return;
    const item = itemOf(e.target);
    // Moving within one item keeps its rest.
    if (item === null || inside(e.relatedTarget, item)) return;
    cancelRest();
    // Set before rest is assigned: without a clock the call throws, and nothing is left pending.
    const timer = setTimeout(() => {
      rest = null;
      pin(item);
    }, REST_MS);
    rest = { item, timer };
  });
  document.addEventListener("pointerout", (e) => {
    if (!restsBy(e)) return;
    if (rest !== null && itemOf(e.target) === rest.item && !inside(e.relatedTarget, rest.item)) cancelRest();
  });
  document.addEventListener("change", (e) => {
    if (e.target === select) {
      k = Number(select.value);
      compute();
      render();
      // Only the pane's schedule lines follow the new plan, so Unpin and the scroll stay.
      refreshSched();
    }
  });
  document.addEventListener("click", (e) => {
    const target = e.target instanceof Element ? e.target : null;
    if (target === null) return;
    const button = target.closest("button[data-control]");
    if (button !== null) {
      const control = button.getAttribute("data-control");
      const value = button.getAttribute("data-value");
      if (control === "zoom") setZoom(value);
      if (control === "group") setGroup(value);
      if (control === "requirement") choose({ type: "select", id: value });
      if (control === "requirement-detail") toggleDetail(button);
      if (control === "requirement-tests") toggleDetail(button, "req-tests");
      if (control === "unpin") unpin();
      if (control === "expand") {
        if (value === "all") lanes.forEach((_, i) => open.add(i));
        else open.clear();
        render();
      }
      return;
    }
    const chip = target.closest(".chip");
    if (chip !== null) {
      choose({ type: "select", id: chip.getAttribute("data-req") });
      return;
    }
    const item = itemOf(target);
    if (item !== null) {
      pin(item);
      return;
    }
    const row = target.closest(".g-toggle");
    if (row !== null) toggle(Number(row.getAttribute("data-lane")));
  });
  document.addEventListener("keydown", (e) => {
    const target = e.target instanceof Element ? e.target : null;
    // One Escape clears the requirement selection if there is one, else unpins (#80).
    if (e.key === "Escape") {
      cancelRest();
      if (sel.selected !== null) choose({ type: "key", key: "Escape", id: null });
      else unpin();
      return;
    }
    // A button already turns Enter and Space into a click: a row must not toggle twice.
    const chip = target === null || target.closest("button") !== null ? null : target.closest(".chip");
    if (chip !== null && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      choose({ type: "key", key: e.key, id: chip.getAttribute("data-req") });
      return;
    }
    const row = target === null ? null : target.closest(".g-toggle");
    if (row !== null && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      const li = Number(row.getAttribute("data-lane"));
      toggle(li);
      const again = Array.from(host.querySelectorAll(".g-toggle")).find((g) => g.getAttribute("data-lane") === String(li));
      if (again !== undefined) again.focus();
    }
  });

  // --- a link to a leaf (#110) --------------------------------------------------
  // A #leaf-<key> fragment pins the open leaf it names and brings it into view.
  // The fragment is only compared with the page's own keys.

  const LEAF_LINK = "#leaf-";

  // The open leaf the URL names, percent-decoded as gantry/links.py encodes it, or null.
  function linkedKey() {
    if (!location.hash.startsWith(LEAF_LINK)) return null;
    try {
      const key = decodeURIComponent(location.hash.slice(LEAF_LINK.length));
      return leaves.has(key) ? key : null;
    } catch (e) {
      return null; // not valid percent encoding
    }
  }

  function reveal(el) {
    if (typeof el.scrollIntoView === "function") el.scrollIntoView({ block: "center", inline: "nearest" });
  }

  // The shape a network box shows now: worksite.html's rule that hides the other one, held equal by a test.
  // Firefox does not scroll to the g itself, which has no box there.
  function nodeShape(item) {
    const dot = item.classList.contains("compact") && svg.classList.contains("mode-wave");
    return item.querySelector(dot ? ".dot-form .dot" : ".full-form .box");
  }

  // The bar of a leaf only the schedule shows. An open epic draws it twice, in the band and then in the
  // leaf's own row; grouped by lane it is drawn once. Only a .seg: a priority dot has the leaf's key too.
  function ownBar(key) {
    const li = leaves.get(key).lane;
    if (group === "epic" && !open.has(li)) toggle(li);
    return Array.from(host.querySelectorAll(".seg")).filter((s) => s.getAttribute("data-item") === key).pop();
  }

  function followLink() {
    const key = linkedKey();
    if (key === null) return;
    const net = inNet(key);
    const item = net ? drawnItem(key, null) : ownBar(key);
    // Pinned first: below 900 px that shows the bottom bar the scroll must clear.
    pin(item);
    reveal(net ? nodeShape(item) : item);
  }

  // At load, not before: a scroll made while the page parses loses to the browser's own scroll to the anchor.
  window.addEventListener("load", followLink);
  window.addEventListener("hashchange", followLink);

  compute();
  render();
})();
