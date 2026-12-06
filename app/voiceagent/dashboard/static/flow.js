// thunaivi call flow builder. Plain JavaScript, no libraries.
// The flow is {nodes: [...], links: [...]}; the server checks everything again on save (flow.py).
// Made for people who have never used a "flow builder": every step can be added with a click
// (the + on a step), every arrow can also be set from a plain list, mistakes show on the step
// itself, and "Try it" walks through the flow like a caller, without a phone.
(() => {
  "use strict";
  const data = JSON.parse(document.getElementById("flow-data").textContent);
  const TYPES = data.types;
  const SAY = data.defaults || {};
  const SAMPLES = data.samples || {};
  // Customer details a sentence can include; filled in from the contact list on each call.
  const PH = [["name", "Name"], ["details", "Details"], ["amount", "Amount"], ["due_date", "Due date"],
              ["business", "Business name"]];
  const fillSample = (t) => (t || "").replace(/\{([A-Za-z_]+)\}/g, (m, k) => SAMPLES[k] || "")
    .replace(/[ \t]+([,.!?])/g, "$1").replace(/[ \t]{2,}/g, " ").trim();
  const KEYS = "1234567890".split("");
  const DAYS = [["mon", "Monday"], ["tue", "Tuesday"], ["wed", "Wednesday"], ["thu", "Thursday"],
                ["fri", "Friday"], ["sat", "Saturday"], ["sun", "Sunday"]];
  const ICON = { start: "start", say: "say", menu: "keypad", hours: "clock", ask: "ask", ai: "ai",
                 transfer: "transfer", hangup: "hangup" };
  const ADDABLE = ["say", "menu", "hours", "ask", "ai", "transfer", "hangup"];
  const HINT = { say: "Speak a sentence", menu: "Press 1, 2, 3… or say it", hours: "One way when open, another when closed",
                 ask: "Ask and save the answer", ai: "The AI talks from here", transfer: "Ring your staff",
                 hangup: "Say goodbye and end" };
  const END_NOTE = { ai: "The AI talks with the caller from here.",
                     transfer: "Rings your staff. If nobody answers, the AI takes a message.",
                     hangup: "The call ends here." };
  const PORT_LABEL = { next: "Then", open: "If open", closed: "If closed", none: "If no key is pressed" };
  const AI_TAKES_OVER = "AI takes over";
  const NODE_W = 230;

  const form = document.getElementById("flow-form");
  const wrap = document.getElementById("fb-wrap");
  const sizer = document.getElementById("fb-sizer");
  const canvas = document.getElementById("fb-canvas");
  const wires = document.getElementById("fb-wires");
  const inspector = document.getElementById("fb-inspector");
  const statusBox = document.getElementById("fb-status");
  const zoomLabel = document.getElementById("zoom-level");
  const undoBtn = document.getElementById("undo");
  const redoBtn = document.getElementById("redo");
  const flowOn = document.getElementById("flow-on");
  const SVG = "http://www.w3.org/2000/svg";

  let flow = clone(data.flow && data.flow.nodes ? data.flow : { nodes: [], links: [] });
  if (!flow.nodes.some((n) => n.type === "start")) flow.nodes.unshift({ id: "start", type: "start", x: 40, y: 160 });
  let selected = null;        // {kind: "node", id} or {kind: "link", index}
  let dirty = (data.errors || []).length > 0;   // came back from a save that was refused
  let scale = 1;             // board zoom; positions are always stored unzoomed
  let history = [], future = [];
  let typing = false;         // one undo step per text box visit, not per letter
  let sim = null;             // "Try it" state
  let picker = null;          // the open "what happens next?" menu

  // ---------- small helpers ----------
  function clone(v) { return JSON.parse(JSON.stringify(v)); }
  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function button(cls, text, onClick, title) {
    const b = el("button", cls, text);
    b.type = "button";
    if (title) b.title = title;
    b.addEventListener("click", onClick);
    return b;
  }
  function icon(name) { return document.getElementById("ico-" + name).content.firstElementChild.cloneNode(true); }
  function node(id) { return flow.nodes.find((n) => n.id === id); }
  function startNode() { return flow.nodes.find((n) => n.type === "start"); }
  function linkFrom(id, port) { return flow.links.find((l) => l.from === id && l.port === port); }
  function newId(type) {
    let i = 1;
    while (node(type + i)) i++;
    return type + i;
  }
  function ports(n) {
    if (["start", "say", "ask"].includes(n.type)) return ["next"];
    if (n.type === "menu") return KEYS.filter((k) => k in (n.keys || {})).concat(["none"]);
    if (n.type === "hours") return ["open", "closed"];
    return [];
  }
  function portLabel(n, p) {
    if (n.type === "menu" && p !== "none") return `Press ${p}` + (n.keys[p] ? ` · ${n.keys[p]}` : "");
    return PORT_LABEL[p] || p;
  }
  function short(text, len = 38) {
    text = (text || "").trim();
    return text.length > len ? text.slice(0, len - 1) + "…" : text;
  }
  function stepName(n) {
    const words = { say: n.text, menu: n.text, ask: n.label || n.text, ai: n.goal, transfer: n.number, hangup: n.text }[n.type];
    return TYPES[n.type] + (words ? ": " + short(words, 30) : "");
  }
  function prune() {   // drop arrows whose step or way out no longer exists
    flow.links = flow.links.filter((l) => node(l.from) && node(l.to) && ports(node(l.from)).includes(l.port));
  }

  // ---------- opening hours "09:00-13:00, 14:00-18:00" <-> [["09:00","13:00"], ...] ----------
  function parseSpans(raw) {
    const spans = [];
    for (let part of (raw || "").split(/[,;]/)) {
      part = part.trim();
      if (!part) continue;
      const m = part.match(/^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$/);
      if (!m) return null;
      const a = m[1].padStart(2, "0") + ":" + m[2], b = m[3].padStart(2, "0") + ":" + m[4];
      if (a >= b || +m[1] > 23 || +m[3] > 24 || +m[2] > 59 || +m[4] > 59) return null;
      spans.push([a, b]);
    }
    return spans;
  }
  function joinSpans(spans) { return spans.map(([a, b]) => `${a}-${b}`).join(", "); }
  function secondTime([a, b]) {   // split for lunch, or add an evening time; null if neither fits
    if (a < "13:00" && b > "14:00") return [[a, "13:00"], ["14:00", b]];
    if (b <= "17:00") return [[a, b], ["18:00", "21:00"]];
    return null;
  }

  // ---------- what still needs doing on a step (the server checks the same) ----------
  function problems(n) {
    const out = [];
    if (["say", "menu"].includes(n.type) && !(n.text || "").trim()) out.push("Write what to say");
    if (n.type === "ask" && !(n.text || "").trim()) out.push("Write the question");
    if (n.type === "menu") {
      const keys = n.keys || {};
      if (!Object.keys(keys).length) out.push("Add at least one option");
      for (const k of KEYS) if (k in keys && !keys[k].trim()) out.push(`Name option ${k}`);
    }
    if (n.type === "hours") {
      for (const [d, name] of DAYS) if (parseSpans((n.hours || {})[d]) === null) out.push(`Check the times on ${name}`);
    }
    if (n.type === "transfer" && ((n.number || "").replace(/\D/g, "").length < 3)) out.push("Add the staff phone number");
    return out;
  }
  function stepsWithProblems() { return flow.nodes.filter((n) => problems(n).length); }

  // ---------- undo / redo ----------
  function record() {
    history.push(JSON.stringify(flow));
    if (history.length > 100) history.shift();
    future = [];
    dirty = true;
    updateUndo();
  }
  function restore(from, to) {
    if (!from.length) return;
    to.push(JSON.stringify(flow));
    flow = JSON.parse(from.pop());
    if (selected && (selected.kind === "link" || !node(selected.id))) selected = null;
    dirty = true;
    closePicker();
    render();
    updateUndo();
  }
  function updateUndo() {
    undoBtn.disabled = !history.length;
    redoBtn.disabled = !future.length;
  }
  undoBtn.addEventListener("click", () => restore(history, future));
  redoBtn.addEventListener("click", () => restore(future, history));

  // ---------- the line above the board: ready or not, saved or not ----------
  function updateStatus() {
    statusBox.replaceChildren();
    const todo = stepsWithProblems();
    if (todo.length) {
      statusBox.append(button("fb-state warn", todo.length === 1 ? "1 step needs your attention" :
        `${todo.length} steps need your attention`, () => focusStep(todo[0].id), "Show me"));
    } else {
      const ok = el("span", "fb-state ok");
      ok.append(icon("check"), document.createTextNode(" All steps ready"));
      statusBox.append(ok);
    }
    if (dirty) statusBox.append(el("span", "fb-state dirty", "Not saved yet"));
  }
  function changed() {
    dirty = true;
    updateStatus();
  }

  // ---------- steps on the board ----------
  function summary(n) {
    switch (n.type) {
      case "start": return "Every call begins here.";
      case "say": case "menu": return n.text || "Write what to say…";
      case "ask": return n.text || "Write the question…";
      case "hours": {
        const open = DAYS.filter(([d]) => (n.hours || {})[d]).length;
        return open ? `Open ${open} day${open === 1 ? "" : "s"} a week` : "Closed every day. Set the hours…";
      }
      case "ai": return n.goal || "The AI helps the caller.";
      case "transfer": return n.number ? "Rings " + n.number : "Add the staff phone number…";
      case "hangup": return n.text || SAY.goodbye || "Says goodbye.";
    }
    return "";
  }

  function drawNode(n) {
    const box = el("div", `fb-node t-${n.type}`);
    box.dataset.id = n.id;
    box.style.left = n.x + "px";
    box.style.top = n.y + "px";
    if (selected && selected.kind === "node" && selected.id === n.id) box.classList.add("sel");
    if (sim && sim.at === n.id) box.classList.add("live");
    const todo = problems(n);
    if (todo.length) box.classList.add("todo");
    const head = el("div", "fb-head");
    const ico = el("span", "fb-ico");
    ico.append(icon(ICON[n.type]));
    head.append(ico, el("b", "", TYPES[n.type]));
    if (n.type !== "start") {
      const del = button("fb-del", "", (e) => { e.stopPropagation(); removeNode(n.id); }, "Remove this step");
      del.setAttribute("aria-label", "Remove this step");
      del.append(icon("x"));
      head.append(del);
    }
    box.append(head, el("p", "fb-text" + (n.type === "say" || n.type === "menu" || n.type === "ask" ? " tamil-text" : ""), summary(n)));
    if (todo.length) box.append(el("p", "fb-todo", "⚠ " + todo[0]));
    if (n.type !== "start") box.append(el("i", "fb-in"));
    const outs = ports(n);
    if (outs.length) {
      const list = el("div", "fb-outs");
      for (const p of outs) {
        const row = el("div", "fb-out");
        row.dataset.port = p;
        const linked = linkFrom(n.id, p);
        const label = el("span", "fb-out-label", portLabel(n, p));
        if (!linked) label.append(el("small", "", " → " + AI_TAKES_OVER));
        const dot = el("button", "fb-dot" + (linked ? " on" : ""), linked ? "" : "+");
        dot.type = "button";
        dot.title = linked ? "Change what happens next (or drag to another step)" : "Add what happens next (or drag to a step)";
        dot.setAttribute("aria-label", `${portLabel(n, p)}: ${linked ? "change" : "add"} the next step`);
        dot.addEventListener("pointerdown", (e) => startWire(e, n, p, dot));
        dot.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openPicker(n, p, dot); } });
        row.append(label, dot);
        list.append(row);
      }
      box.append(list);
    } else {
      box.append(el("p", "fb-end", END_NOTE[n.type] || ""));
    }
    head.addEventListener("pointerdown", (e) => startMove(e, n, box));
    box.addEventListener("click", (e) => {
      select({ kind: "node", id: n.id });
      // On a phone the panel sits under the board: bring it into view (not when a + was tapped).
      if (window.matchMedia("(max-width: 860px)").matches && !e.target.closest(".fb-dot, .fb-del")) {
        inspector.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });
    return box;
  }

  function render() {
    canvas.querySelectorAll(".fb-node").forEach((e) => e.remove());
    for (const n of flow.nodes) canvas.append(drawNode(n));
    resizeCanvas();
    drawWires();
    drawInspector();
    updateStatus();
  }

  function resizeCanvas() {
    const w = Math.max(wrap.clientWidth / scale, ...flow.nodes.map((n) => n.x + NODE_W + 190));
    const h = Math.max(wrap.clientHeight / scale, ...flow.nodes.map((n) => n.y + 360));
    canvas.style.width = w + "px";
    canvas.style.height = h + "px";
    canvas.style.transform = `scale(${scale})`;
    sizer.style.width = Math.floor(w * scale) + "px";
    sizer.style.height = Math.floor(h * scale) + "px";
    wires.setAttribute("width", w);
    wires.setAttribute("height", h);
    zoomLabel.textContent = Math.round(scale * 100) + "%";
  }

  // ---------- zoom ----------
  function zoomTo(s) {
    scale = Math.min(1.25, Math.max(0.4, Math.round(s * 100) / 100));
    resizeCanvas();
    drawWires();
  }
  // smallest = the lowest zoom allowed; opening the page uses 80% so the words stay readable
  // (the board scrolls), the Fit button shows everything
  function fit(smallest = 0.8) {
    const right = Math.max(...flow.nodes.map((n) => n.x + NODE_W)) + 40;
    const bottom = Math.max(...flow.nodes.map((n) => n.y)) + 260;
    zoomTo(Math.max(smallest, Math.min(1, wrap.clientWidth / right, wrap.clientHeight / bottom)));
    wrap.scrollTo(0, 0);
  }
  document.getElementById("zoom-in").addEventListener("click", () => zoomTo(scale + 0.1));
  document.getElementById("zoom-out").addEventListener("click", () => zoomTo(scale - 0.1));
  document.getElementById("zoom-fit").addEventListener("click", () => fit(0.4));
  function boardPoint(ev) {    // pointer position on the board, in unzoomed board units
    const c = canvas.getBoundingClientRect();
    return { x: (ev.clientX - c.left) / scale, y: (ev.clientY - c.top) / scale };
  }
  function focusStep(id) {     // select a step and scroll it into view
    select({ kind: "node", id });
    const box = canvas.querySelector(`.fb-node[data-id="${id}"]`);
    if (box) box.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" });
  }

  // ---------- arrows ----------
  function centre(elm) {
    const r = elm.getBoundingClientRect(), c = canvas.getBoundingClientRect();
    return { x: (r.left + r.width / 2 - c.left) / scale, y: (r.top + r.height / 2 - c.top) / scale };
  }
  function curve(a, b) {
    const dx = Math.max(40, Math.abs(b.x - a.x) / 2);
    return `M${a.x},${a.y} C${a.x + dx},${a.y} ${b.x - dx},${b.y} ${b.x},${b.y}`;
  }
  function drawWires(temp) {
    wires.replaceChildren();
    const defs = document.createElementNS(SVG, "defs");
    const marker = document.createElementNS(SVG, "marker");
    marker.setAttribute("id", "arrow");
    marker.setAttribute("viewBox", "0 0 10 10");
    marker.setAttribute("refX", "8");
    marker.setAttribute("refY", "5");
    marker.setAttribute("markerWidth", "7");
    marker.setAttribute("markerHeight", "7");
    marker.setAttribute("orient", "auto-start-reverse");
    const tip = document.createElementNS(SVG, "path");
    tip.setAttribute("d", "M0,0 L10,5 L0,10 z");
    tip.setAttribute("class", "fb-tip");
    marker.append(tip);
    defs.append(marker);
    wires.append(defs);
    flow.links.forEach((l, i) => {
      const from = canvas.querySelector(`.fb-node[data-id="${l.from}"] .fb-out[data-port="${l.port}"] .fb-dot`);
      const to = canvas.querySelector(`.fb-node[data-id="${l.to}"] .fb-in`);
      if (!from || !to) return;
      const d = curve(centre(from), centre(to));
      const hit = document.createElementNS(SVG, "path");
      hit.setAttribute("d", d);
      hit.setAttribute("class", "fb-hit");
      hit.addEventListener("click", (e) => { e.stopPropagation(); select({ kind: "link", index: i }); });
      const path = document.createElementNS(SVG, "path");
      path.setAttribute("d", d);
      path.setAttribute("marker-end", "url(#arrow)");
      path.setAttribute("class", "fb-wire" + (selected && selected.kind === "link" && selected.index === i ? " sel" : ""));
      wires.append(path, hit);
    });
    if (temp) {
      const path = document.createElementNS(SVG, "path");
      path.setAttribute("d", curve(temp.a, temp.b));
      path.setAttribute("class", "fb-wire temp");
      wires.append(path);
    }
  }

  function setLink(from, port, to) {   // to = null removes the arrow
    flow.links = flow.links.filter((l) => !(l.from === from && l.port === port));
    if (to) flow.links.push({ from, port, to });
  }

  // Pressing on a way-out button: a click opens "what happens next?", a drag draws an arrow.
  function startWire(e, n, port, dot) {
    if (e.button !== undefined && e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const a = centre(dot), sx = e.clientX, sy = e.clientY;
    let dragging = false;
    const move = (ev) => {
      if (!dragging && Math.hypot(ev.clientX - sx, ev.clientY - sy) < 6) return;
      dragging = true;
      drawWires({ a, b: boardPoint(ev) });
    };
    const up = (ev) => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", up);
      if (!dragging) { openPicker(n, port, dot); return; }
      const target = document.elementFromPoint(ev.clientX, ev.clientY);
      const box = target && target.closest(".fb-node");
      const to = box && node(box.dataset.id);
      if (to && to.id !== n.id && to.type !== "start") {
        record();
        setLink(n.id, port, to.id);
      }
      render();
    };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", up);
  }

  // ---------- "What happens next?" menu ----------
  function closePicker() {
    if (picker) picker.remove();
    picker = null;
  }
  function openPicker(n, port) {
    closePicker();
    picker = el("div", "fb-picker");
    picker.setAttribute("role", "menu");
    picker.append(el("p", "fb-picker-title", `${portLabel(n, port)}: what happens next?`));
    for (const t of ADDABLE) {
      const b = button(`fb-pick t-${t}`, "", () => { closePicker(); addAfter(n, port, t); });
      b.setAttribute("role", "menuitem");
      const ico = el("span", "fb-ico");
      ico.append(icon(ICON[t]));
      const words = el("span");
      words.append(el("b", "", TYPES[t]), el("small", "", HINT[t]));
      b.append(ico, words);
      picker.append(b);
    }
    if (linkFrom(n.id, port)) {
      picker.append(button("fb-pick-remove", "Remove the arrow (the AI takes over here)", () => {
        closePicker(); record(); setLink(n.id, port, null); render();
      }));
    }
    picker.append(el("p", "fb-picker-tip", "To go back to a step already on the board, drag from the + to that step."));
    document.body.append(picker);
    picker.anchor = { id: n.id, port };
    placePicker();
    const first = picker.querySelector("button");
    if (first) first.focus({ preventScroll: true });
  }
  function placePicker() {     // keep the menu next to its + even while the board scrolls
    if (!picker) return;
    const dot = canvas.querySelector(`.fb-node[data-id="${picker.anchor.id}"] .fb-out[data-port="${picker.anchor.port}"] .fb-dot`);
    if (!dot) { closePicker(); return; }
    const r = dot.getBoundingClientRect(), pw = picker.offsetWidth, ph = picker.offsetHeight;
    picker.style.left = Math.max(8, Math.min(window.innerWidth - pw - 8, r.right + 8)) + "px";
    picker.style.top = Math.max(8, Math.min(window.innerHeight - ph - 8, r.top - 20)) + "px";
  }
  document.addEventListener("pointerdown", (e) => {
    if (picker && !picker.contains(e.target) && !e.target.closest(".fb-dot")) closePicker();
  });
  window.addEventListener("scroll", (e) => { if (picker && !picker.contains(e.target)) placePicker(); }, true);

  // ---------- moving steps ----------
  function startMove(e, n, box) {
    if (e.target.closest(".fb-del")) return;
    e.preventDefault();
    const sx = e.clientX, sy = e.clientY, ox = n.x, oy = n.y;
    const before = JSON.stringify(flow);
    box.classList.add("moving");
    const move = (ev) => {
      n.x = Math.min(6000, Math.max(0, Math.round((ox + (ev.clientX - sx) / scale) / 10) * 10));
      n.y = Math.min(6000, Math.max(0, Math.round((oy + (ev.clientY - sy) / scale) / 10) * 10));
      box.style.left = n.x + "px";
      box.style.top = n.y + "px";
      drawWires();
    };
    const up = () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", up);
      box.classList.remove("moving");
      if (n.x !== ox || n.y !== oy) {
        history.push(before);
        future = [];
        changed();
        updateUndo();
        resizeCanvas();
      }
      select({ kind: "node", id: n.id });
    };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", up);
  }

  // ---------- adding and removing ----------
  function blank(type) {
    switch (type) {
      case "say": return { text: "" };
      case "ask": return { text: "", label: "" };
      case "menu": return { text: "", keys: { 1: "", 2: "" } };
      case "hours": return { hours: Object.fromEntries(DAYS.map(([d]) => [d, d === "sun" ? "" : "09:00-18:00"])) };
      case "ai": return { goal: "", text: "" };
      case "transfer": return { number: data.staff || "", text: "" };
      case "hangup": return { text: "" };
    }
    return {};
  }
  function freeSpot(x, y) {    // move down until the new step does not sit on another one
    const height = (m) => { const b = canvas.querySelector(`.fb-node[data-id="${m.id}"]`); return b ? b.offsetHeight : 160; };
    const hits = () => flow.nodes.some((m) => Math.abs(m.x - x) < NODE_W + 20 && y < m.y + height(m) + 20 && m.y < y + 180);
    for (let i = 0; i < 80 && hits(); i++) y += 40;
    return { x: Math.max(0, Math.round(x / 10) * 10), y: Math.max(0, Math.round(y / 10) * 10) };
  }
  function makeNode(type, x, y) {
    const spot = freeSpot(x, y);
    const n = { id: newId(type), type, ...spot, ...blank(type) };
    flow.nodes.push(n);
    return n;
  }
  function afterAdding(n) {
    selected = { kind: "node", id: n.id };
    render();
    focusStep(n.id);
    const first = inspector.querySelector("textarea, input:not([type=checkbox])");
    if (first) first.focus({ preventScroll: true });
  }
  function addAfter(from, port, type) {
    record();
    const i = Math.max(0, ports(from).indexOf(port));
    const n = makeNode(type, from.x + NODE_W + 70, from.y + i * 40);
    setLink(from.id, port, n.id);
    afterAdding(n);
  }
  function addNode(type, x, y) {
    record();
    afterAdding(makeNode(type, x, y));
  }
  function removeNode(id) {
    const n = node(id);
    if (!n || n.type === "start") return;
    record();
    flow.nodes = flow.nodes.filter((m) => m.id !== id);
    flow.links = flow.links.filter((l) => l.from !== id && l.to !== id);
    selected = null;
    render();
  }

  document.querySelectorAll(".fb-tool").forEach((tool) => {
    tool.addEventListener("dragstart", (e) => e.dataTransfer.setData("text/x-block", tool.dataset.type));
    tool.addEventListener("click", () => {
      // After the selected step if it has a free way out; else in the middle of what is on screen.
      const sel = selected && selected.kind === "node" ? node(selected.id) : null;
      const freePort = sel && ports(sel).find((p) => p !== "none" && !linkFrom(sel.id, p));
      if (freePort) addAfter(sel, freePort, tool.dataset.type);
      else addNode(tool.dataset.type, (wrap.scrollLeft + wrap.clientWidth / 2) / scale - NODE_W / 2, wrap.scrollTop / scale + 60);
    });
  });
  wrap.addEventListener("dragover", (e) => e.preventDefault());
  wrap.addEventListener("drop", (e) => {
    const type = e.dataTransfer.getData("text/x-block");
    if (!TYPES[type] || type === "start") return;
    e.preventDefault();
    const p = boardPoint(e);
    addNode(type, p.x - NODE_W / 2, p.y - 20);
  });
  wrap.addEventListener("click", (e) => { if ([wrap, sizer, canvas, wires].includes(e.target)) select(null); });

  // ---------- tidy up: steps in columns, left to right in call order ----------
  function tidy() {
    record();
    const depth = new Map([[startNode().id, 0]]), order = [startNode().id];
    for (let i = 0; i < order.length; i++) {
      const n = node(order[i]);
      for (const p of ports(n)) {
        const l = linkFrom(n.id, p);
        if (l && !depth.has(l.to)) { depth.set(l.to, depth.get(n.id) + 1); order.push(l.to); }
      }
    }
    const last = Math.max(...depth.values()) + 1;
    for (const n of flow.nodes) if (!depth.has(n.id)) { depth.set(n.id, last); order.push(n.id); }
    const nextY = {};
    for (const id of order) {
      const n = node(id), d = depth.get(id);
      const box = canvas.querySelector(`.fb-node[data-id="${id}"]`);
      n.x = 40 + d * (NODE_W + 70);
      n.y = nextY[d] === undefined ? 80 : nextY[d];   // 80: below the Undo / Tidy up buttons
      nextY[d] = n.y + (box ? box.offsetHeight : 150) + 36;
    }
    render();
    fit();
  }
  document.getElementById("tidy").addEventListener("click", tidy);

  // ---------- the panel on the right ----------
  function select(sel) {
    if (sim && sel) sim = null;      // clicking a step leaves "Try it"
    selected = sel;
    canvas.querySelectorAll(".fb-node").forEach((b) => {
      b.classList.toggle("sel", !!sel && sel.kind === "node" && b.dataset.id === sel.id);
      b.classList.remove("live");
    });
    drawWires();
    drawInspector();
  }

  // A text box. Typing changes the step at once; one visit to the box = one undo step.
  function field(label, value, onInput, opts = {}) {
    const lab = el("label", "field");
    lab.append(document.createTextNode(label));
    if (opts.hint) lab.append(el("span", "hint", opts.hint));
    const input = opts.area ? el("textarea") : el("input");
    if (opts.area) input.rows = opts.rows || 3;
    if (opts.tamil) input.className = "tamil-text";
    if (opts.placeholder) input.placeholder = opts.placeholder;
    if (opts.type) input.type = opts.type;
    input.maxLength = opts.max || 500;
    input.value = value || "";
    input.addEventListener("focus", () => { typing = false; });
    input.addEventListener("input", () => {
      if (!typing) { record(); typing = true; }
      onInput(input.value);
      changed();
      refreshNode();
    });
    lab.append(input);
    if (!opts.ph) return lab;
    // Buttons that put {name}, {details}... where the cursor is.
    const box = el("div");
    const row = el("div", "fb-ph");
    row.append(el("span", "", "Add the customer’s:"));
    for (const [key, name] of PH) {
      row.append(button("", name, () => {
        const ins = "{" + key + "}";
        const a = input.selectionStart ?? input.value.length, b = input.selectionEnd ?? a;
        input.focus();
        input.value = input.value.slice(0, a) + ins + input.value.slice(b);
        input.setSelectionRange(a + ins.length, a + ins.length);
        input.dispatchEvent(new Event("input"));
      }, `Puts {${key}} here. On each call it becomes the person’s ${name.toLowerCase()} from the contact list.`));
    }
    box.append(lab, row);
    return box;
  }
  function edit(fn) {          // a one-click change from the panel
    record();
    fn();
    render();
  }

  function refreshNode() {     // redraw the selected step without losing focus in the panel
    if (!selected || selected.kind !== "node") return;
    const n = node(selected.id);
    const old = canvas.querySelector(`.fb-node[data-id="${n.id}"]`);
    prune();
    if (old) old.replaceWith(drawNode(n));
    drawWires();
    const box = inspector.querySelector(".fb-problems");
    if (box) fillProblems(box, n);
  }
  function fillProblems(box, n) {
    const todo = problems(n);
    box.replaceChildren(...todo.map((t) => el("p", "", "⚠ " + t)));
    box.hidden = !todo.length;
  }

  function nextSection(n) {    // "What happens next": one plain list per way out
    const outs = ports(n);
    if (!outs.length) return [el("p", "fb-end-note", END_NOTE[n.type] || "")];
    const wrapEl = el("div", "fb-next");
    wrapEl.append(el("p", "fb-subtitle", "What happens next"));
    for (const p of outs) {
      const lab = el("label", "fb-next-row");
      lab.append(el("span", "", portLabel(n, p)));
      const sel = el("select");
      const cur = linkFrom(n.id, p);
      sel.append(new Option(AI_TAKES_OVER, ""));
      const others = flow.nodes.filter((m) => m.id !== n.id && m.type !== "start");
      if (others.length) {
        const g = el("optgroup");
        g.label = "Go to a step on the board";
        others.forEach((m) => g.append(new Option(stepName(m), m.id)));
        sel.append(g);
      }
      const g2 = el("optgroup");
      g2.label = "Add a new step";
      ADDABLE.forEach((t) => g2.append(new Option("+ " + TYPES[t], "new:" + t)));
      sel.append(g2);
      sel.value = cur ? cur.to : "";
      sel.addEventListener("change", () => {
        if (sel.value.startsWith("new:")) { addAfter(n, p, sel.value.slice(4)); return; }
        edit(() => setLink(n.id, p, sel.value || null));
      });
      lab.append(sel);
      wrapEl.append(lab);
    }
    wrapEl.append(el("p", "hint", `“${AI_TAKES_OVER}” means the AI talks with the caller from there.`));
    return [wrapEl];
  }

  function menuEditor(n) {
    const box = el("div", "fb-options");
    box.append(el("p", "fb-subtitle", "Options"),
      el("p", "hint", "Callers press the number, or just say it (“ரெண்டு”) or the option’s name."));
    n.keys = n.keys || {};
    for (const k of KEYS.filter((k) => k in n.keys)) {
      const row = el("div", "fb-option");
      row.append(el("span", "key", k));
      const input = el("input");
      input.maxLength = 40;
      input.value = n.keys[k];
      input.placeholder = "For example: Booking";
      input.setAttribute("aria-label", `Option ${k} name`);
      input.addEventListener("focus", () => { typing = false; });
      input.addEventListener("input", () => {
        if (!typing) { record(); typing = true; }
        n.keys[k] = input.value;
        changed();
        refreshNode();
      });
      const del = button("fb-option-del", "", () => edit(() => { delete n.keys[k]; prune(); }), `Remove option ${k}`);
      del.setAttribute("aria-label", `Remove option ${k}`);
      del.append(icon("x"));
      row.append(input, del);
      box.append(row);
    }
    const free = KEYS.find((k) => !(k in n.keys));
    if (free) box.append(button("btn light tiny", "+ Add option", () => { edit(() => { n.keys[free] = ""; }); focusLastOption(); }));
    box.append(button("btn light tiny fb-write", "Write the menu sentence for me", () => {
      const named = KEYS.filter((k) => (n.keys[k] || "").trim());     // read now: names may have just been typed
      if (!named.length) { focusLastOption(); return; }
      edit(() => { n.text = named.map((k) => `${n.keys[k].trim()}-க்கு ${k} அழுத்தவும்.`).join(" "); });
    }, "Fills “What callers hear” from the option names"));
    return box;
  }
  function focusLastOption() {
    const inputs = inspector.querySelectorAll(".fb-option input");
    if (inputs.length) inputs[inputs.length - 1].focus();
  }

  function hoursEditor(n) {
    const box = el("div", "fb-hours");
    n.hours = n.hours || {};
    box.append(el("p", "hint", "Tick the days you are open. Add a second time for a lunch break."));
    for (const [d, name] of DAYS) {
      const spans = parseSpans(n.hours[d]);
      const row = el("div", "fb-day");
      const open = el("label", "fb-day-name");
      const cb = el("input");
      cb.type = "checkbox";
      cb.checked = !!(n.hours[d] || "").trim();
      cb.addEventListener("change", () => edit(() => { n.hours[d] = cb.checked ? "09:00-18:00" : ""; }));
      open.append(cb, document.createTextNode(" " + name.slice(0, 3)));
      row.append(open);
      const times = el("div", "fb-times");
      if (spans === null) {
        times.append(el("span", "fb-bad", "Closing time must be after opening time. "),
          button("btn light tiny", "Reset to 09:00–18:00", () => edit(() => { n.hours[d] = "09:00-18:00"; })));
      } else if (!spans.length) {
        times.append(el("span", "muted small", "Closed"));
      } else {
        spans.forEach((span, i) => {
          const pair = el("span", "fb-span");
          for (const j of [0, 1]) {
            const t = el("input");
            t.type = "time";
            t.value = span[j];
            t.setAttribute("aria-label", `${name} ${j ? "closes" : "opens"}${i ? " (second time)" : ""}`);
            t.addEventListener("change", () => {
              if (!t.value) return;
              edit(() => { span[j] = t.value; n.hours[d] = joinSpans(spans); });
            });
            pair.append(t);
            if (!j) pair.append(el("span", "muted", "–"));
          }
          if (i) {
            const del = button("fb-option-del", "", () => edit(() => { spans.splice(i, 1); n.hours[d] = joinSpans(spans); }), "Remove the second time");
            del.append(icon("x"));
            pair.append(del);
          }
          times.append(pair);
        });
        const two = spans.length === 1 && secondTime(spans[0]);
        if (two) times.append(button("fb-link", "+ second time", () => edit(() => { n.hours[d] = joinSpans(two); }), "For example a lunch break"));
      }
      row.append(times);
      box.append(row);
    }
    box.append(button("btn light tiny", "Copy Monday to Tuesday–Saturday", () => edit(() => {
      for (const d of ["tue", "wed", "thu", "fri", "sat"]) n.hours[d] = n.hours.mon || "";
    })));
    return box;
  }

  function drawInspector() {
    inspector.replaceChildren();
    if (sim) { drawSim(); return; }
    if (selected && selected.kind === "link") {
      const l = flow.links[selected.index];
      if (!l) { selected = null; drawInspector(); return; }
      inspector.append(el("p", "fb-title", "Arrow"),
        el("p", "small", `From “${stepName(node(l.from))}” (${portLabel(node(l.from), l.port)})`),
        el("p", "small", `to “${stepName(node(l.to))}”.`));
      inspector.append(button("btn danger wide", "Remove arrow", () => { record(); flow.links.splice(selected.index, 1); selected = null; render(); }));
      return;
    }
    const n = selected && selected.kind === "node" ? node(selected.id) : null;
    if (!n) {
      inspector.append(el("p", "fb-title", "How it works"));
      const steps = ["Every call begins at “Call starts”.",
        "Click + on a step to choose what happens next.",
        "Click a step to change its words.",
        "If nothing comes after a step, the AI takes over the call.",
        "Press “Try it” to test the flow without a phone.",
        "Press Save. Then use it for incoming calls, or in a campaign."];
      const ol = el("ol", "fb-steps");
      steps.forEach((s) => ol.append(el("li", "", s)));
      inspector.append(ol, el("p", "hint", "Made a mistake? Press Undo, or Ctrl+Z."));
      return;
    }
    const head = el("div", `fb-insp-head t-${n.type}`);
    const ico = el("span", "fb-ico");
    ico.append(icon(ICON[n.type]));
    const names = el("span");
    names.append(el("b", "", TYPES[n.type]), el("small", "", n.type === "start" ? "Every call begins here" : HINT[n.type]));
    head.append(ico, names);
    inspector.append(head);
    const probs = el("div", "fb-problems");
    fillProblems(probs, n);
    inspector.append(probs);
    const T = { tamil: true, area: true, ph: true };
    switch (n.type) {
      case "say":
        inspector.append(field("What callers hear", n.text, (v) => { n.text = v; }, { ...T, rows: 4, placeholder: "வணக்கம் {name}! …" }));
        break;
      case "ask":
        inspector.append(field("Question", n.text, (v) => { n.text = v; }, { ...T, placeholder: "உங்கள் பெயர் என்ன?" }));
        inspector.append(field("Save the answer as", n.label, (v) => { n.label = v; },
          { max: 60, placeholder: "Name", hint: "Shown on the call page. Callers can also type numbers and press #." }));
        {
          const chips = el("div", "fb-chips");
          ["Name", "Phone number", "Address", "What they need"].forEach((c) =>
            chips.append(button("fb-chip", c, () => edit(() => { n.label = c; }))));
          inspector.append(chips);
        }
        break;
      case "menu":
        inspector.append(field("What callers hear", n.text, (v) => { n.text = v; }, { ...T, rows: 4, placeholder: "Booking-க்கு 1 அழுத்தவும்…" }));
        inspector.append(menuEditor(n));
        inspector.append(field("Save the choice as", n.label, (v) => { n.label = v; },
          { max: 60, placeholder: "Choice", hint: "Shown with the answer, e.g. “Appointment: Confirm”. In a campaign it is the person’s result." }));
        break;
      case "hours":
        inspector.append(hoursEditor(n));
        break;
      case "ai":
        inspector.append(
          field("What should the AI do?", n.goal, (v) => { n.goal = v; }, { area: true, ph: true, rows: 4, max: 2000, hint: "In simple words. The AI also knows your business details.", placeholder: "Take a booking for a technician visit." }),
          field("First sentence", n.text, (v) => { n.text = v; }, { ...T, rows: 2, hint: "Optional. Empty = “" + (SAY.help || "") + "”", placeholder: SAY.help || "" }));
        break;
      case "transfer":
        inspector.append(
          field("Staff phone number", n.number, (v) => { n.number = v; }, { max: 20, type: "tel", placeholder: "98765 43210" }),
          field("Say before connecting", n.text, (v) => { n.text = v; }, { ...T, rows: 2, hint: "Optional. Empty = “" + (SAY.hold || "") + "”", placeholder: SAY.hold || "" }));
        break;
      case "hangup":
        inspector.append(field("Goodbye sentence", n.text, (v) => { n.text = v; }, { ...T, rows: 2, hint: "Optional. Empty = “" + (SAY.goodbye || "") + "”", placeholder: SAY.goodbye || "" }));
        break;
    }
    inspector.append(...nextSection(n));
    if (n.type !== "start") {
      const del = button("btn danger wide fb-remove", "", () => removeNode(n.id));
      del.append(icon("trash"), document.createTextNode(" Remove this step"));
      inspector.append(del);
    }
  }

  // ---------- "Try it": walk through the flow like a caller ----------
  function simStart() {
    closePicker();
    selected = null;
    sim = { log: [], answers: [], at: null, wait: null, steps: 0, done: false };
    simGo(startNode().id);
  }
  function simSay(text) { sim.log.push({ who: "bot", text: fillSample(text) }); }
  function simNote(text) { sim.log.push({ who: "note", text }); }
  function simEnd(text) {
    if (text) simNote(text);
    sim.done = true;
    sim.wait = null;
  }
  function simFollow(n, port) {
    const l = linkFrom(n.id, port);
    if (l) simGo(l.to);
    else { simAI(null, "Nothing comes after this, so the AI takes over the call."); show(); }
  }
  function simAI(n, why) {
    if (why) simNote(why);
    simSay((n && n.text) || SAY.help || "");
    const known = sim.answers.filter((a) => a.answer).map((a) => `${a.label}: ${a.answer}`).join(", ");
    simEnd("The AI talks with the caller from here" + (n && n.goal ? `. Its job: ${fillSample(n.goal)}` : ".") +
           (known ? ` It already knows ${known}.` : ""));
  }
  function simGo(id) {
    const n = node(id);
    sim.at = id;
    if (++sim.steps > 40) { simEnd("The flow goes round in a circle too many times. Check your arrows."); return show(); }
    switch (n.type) {
      case "start": simFollow(n, "next"); return;
      case "say":
        simSay(n.text || "(empty: write what to say)");
        simFollow(n, "next");
        return;
      case "menu": simSay(n.text || "(empty: write what to say)"); sim.wait = { kind: "menu", n, tries: 0 }; break;
      case "hours": simNote("Is the business open right now?"); sim.wait = { kind: "hours", n }; break;
      case "ask": simSay(n.text || "(empty: write the question)"); sim.wait = { kind: "ask", n }; break;
      case "ai": simAI(n); break;
      case "transfer":
        simSay(n.text || SAY.hold || "");
        simEnd(`Your staff phone (${n.number || "no number yet"}) rings. If nobody answers, the AI takes a message.`);
        break;
      case "hangup": simSay(n.text || SAY.goodbye || ""); simEnd("The call ends."); break;
    }
    show();
  }
  function show() {
    canvas.querySelectorAll(".fb-node").forEach((b) => b.classList.toggle("live", !!sim && b.dataset.id === sim.at));
    canvas.querySelectorAll(".fb-node.sel").forEach((b) => b.classList.remove("sel"));
    drawWires();
    drawInspector();
    const box = canvas.querySelector(".fb-node.live");
    if (box) box.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
  }
  function drawSim() {
    const head = el("div", "fb-sim-head");
    head.append(el("p", "fb-title", "Try your flow"), button("fb-link", "Close", () => { sim = null; show(); }));
    inspector.append(head, el("p", "hint", "Nobody is called. This uses the board as it is now, even before you save."));
    if (flow.nodes.some((n) => /\{[A-Za-z_]+\}/.test((n.text || "") + (n.goal || "")))) {
      inspector.append(el("p", "hint", `Customer details are examples here: {name} = “${SAMPLES.name || ""}”, ` +
        `{details} = “${SAMPLES.details || ""}”. In a campaign they come from your contact list.`));
    }
    const chat = el("div", "fb-chat");
    for (const m of sim.log) {
      const b = el("div", "fb-msg " + m.who);
      if (m.who !== "note") b.append(el("small", "", m.who === "bot" ? "Caller hears" : "Caller"));
      b.append(el("span", m.who === "note" ? "" : "tamil-text", m.text));
      chat.append(b);
    }
    inspector.append(chat);
    const act = el("div", "fb-sim-actions");
    const w = sim.wait;
    const reply = (text, then, who = "me") => () => { sim.log.push({ who, text }); sim.wait = null; then(); };
    if (w && w.kind === "menu") {
      for (const k of KEYS.filter((k) => k in (w.n.keys || {}))) {
        act.append(button("btn light tiny", `Press ${k}` + (w.n.keys[k] ? ` · ${w.n.keys[k]}` : ""),
          reply(`(presses ${k})`, () => {
            sim.answers.push({ label: w.n.label || "Choice", answer: w.n.keys[k] || k });
            simFollow(w.n, k);
          })));
      }
      act.append(button("btn light tiny", "Press nothing", () => {
        if (w.tries === 0) {
          sim.log.push({ who: "note", text: "(no key)" });
          simSay(SAY.not_heard || "");
          simSay(w.n.text || "");
          w.tries = 1;
          show();
        } else {
          sim.log.push({ who: "note", text: "(no key again)" });
          sim.answers.push({ label: w.n.label || "Choice", answer: "No key pressed" });
          sim.wait = null;
          simFollow(w.n, "none");
        }
      }));
    } else if (w && w.kind === "hours") {
      act.append(button("btn light tiny", "Open now", reply("Open now.", () => simFollow(w.n, "open"), "note")),
                 button("btn light tiny", "Closed now", reply("Closed now.", () => simFollow(w.n, "closed"), "note")));
    } else if (w && w.kind === "ask") {
      const input = el("input", "tamil-text");
      input.placeholder = "Type the caller's answer";
      input.maxLength = 200;
      const send = () => {
        const v = input.value.trim();
        sim.answers.push({ label: w.n.label || "Answer", answer: v });
        sim.log.push({ who: v ? "me" : "note", text: v || "(no answer)" });
        sim.wait = null;
        simFollow(w.n, "next");
      };
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); send(); } });
      act.append(input, button("btn primary tiny", "Answer", send));
      setTimeout(() => input.focus({ preventScroll: true }), 0);
    }
    if (sim.done) {
      const again = button("btn light tiny", "", simStart);
      again.append(icon("play"), document.createTextNode(" Start again"));
      act.append(again);
    }
    inspector.append(act);           // the buttons right under the chat, so they are always in view
    if (sim.done && sim.answers.length) {
      const dl = el("dl", "answers");
      sim.answers.forEach((a) => dl.append(el("dt", "", a.label), el("dd", "", a.answer || "—")));
      inspector.append(el("p", "fb-subtitle", "Saved on the call page"), dl);
    }
    chat.scrollTop = chat.scrollHeight;
  }
  document.getElementById("try-flow").addEventListener("click", simStart);

  // ---------- templates, keys, saving ----------
  document.querySelectorAll(".tpl").forEach((b) => b.addEventListener("click", () => {
    const t = data.templates[b.dataset.template];
    if (!t) return;
    record();
    flow = clone(t.flow);
    selected = null;
    sim = null;
    b.closest("details").open = false;
    render();
    fit();
  }));

  document.addEventListener("keydown", (e) => {
    const inBox = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName);
    if ((e.ctrlKey || e.metaKey) && !inBox && e.key.toLowerCase() === "z") {
      e.preventDefault();
      if (e.shiftKey) restore(future, history); else restore(history, future);
      return;
    }
    if ((e.ctrlKey || e.metaKey) && !inBox && e.key.toLowerCase() === "y") { e.preventDefault(); restore(future, history); return; }
    if (e.key === "Escape") { if (picker) closePicker(); else if (!inBox) select(null); return; }
    if (!selected || inBox) return;
    if (e.key === "Delete" || e.key === "Backspace") {
      e.preventDefault();
      if (selected.kind === "node") removeNode(selected.id);
      else { record(); flow.links.splice(selected.index, 1); selected = null; render(); }
    }
  });

  flowOn.addEventListener("change", changed);
  document.getElementById("flow-name").addEventListener("input", changed);
  form.addEventListener("submit", (e) => {
    prune();
    const todo = stepsWithProblems();
    if (todo.length) {             // say what is missing, on the step itself, before sending
      e.preventDefault();
      sim = null;
      focusStep(todo[0].id);
      statusBox.classList.remove("shake");
      void statusBox.offsetWidth;
      statusBox.classList.add("shake");
      return;
    }
    document.getElementById("flow-json").value = JSON.stringify(flow);
    dirty = false;
  });
  window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });
  window.addEventListener("resize", () => { resizeCanvas(); drawWires(); placePicker(); });

  prune();
  render();
  fit();
})();
