"use strict";
// The ladder view: a LAD block's networks drawn from its SimaticML file, read only, beside the XML.
// The drawing comes from sclang/ladder_draw.py (the parse the checker uses); this file only lays it out.
const vscode = require("vscode");
const types = require("./media/monitor-types");

const panels = new Map();  // file -> panel

// ---- power flow: true, false or null (not known) before (.pin) and after (.pout) every element ----
const and3 = (a, b) => a === false || b === false ? false : a === null || b === null ? null : true;
const or3 = list => list.includes(true) ? true : list.includes(null) ? null : false;
const not3 = a => a === null ? null : !a;
const COMPARE = { Eq: (a, b) => a === b, Ne: (a, b) => a !== b, Gt: (a, b) => a > b, Lt: (a, b) => a < b,
  Ge: (a, b) => a >= b, Le: (a, b) => a <= b };

// value(text): what an operand holds (undefined: not known); output(node): a box's output that carries the power
function power(node, input, value, output) {
  node.pin = input;
  const known = text => { const found = value(text); return found === undefined ? null : found; };
  let out = input;
  if (node.t === "series") for (const item of node.items) out = power(item, out, value, output);
  else if (node.t === "parallel") out = or3(node.branches.map(b => power(b, input, value, output)));
  else if (node.t === "contact") {
    const held = known(node.operand);  // an edge contact's memory is not watched
    out = and3(input, node.kind === "NO" ? held : node.kind === "NC" ? not3(held) : null);
  } else if (node.t === "not") out = not3(input);
  else if (node.t === "open") out = null;
  else if (node.t === "box") {
    if (COMPARE[node.name]) {
      const [a, b] = node.inputs.map(([, text]) => known(text));
      out = and3(input, a === null || b === null ? null : COMPARE[node.name](a, b));
    } else if (node.eno && node.eno.toUpperCase() !== "ENO") out = output(node);
  }
  return node.pout = out;
}
const flow = state => state === true ? " on" : state === false ? " off" : "";

// what the drawing reads from the PLC, and what an operand stands for in it
function reading(plan, drawing) {
  const named = text => plan.operands[text];
  const outputName = node => {
    const instance = node.instance && named(node.instance);
    return instance ? `${instance.name}."${node.eno.toUpperCase()}"` : null;
  };
  const names = new Set(Object.values(plan.operands).filter(o => o.type).map(o => o.name));
  const walk = node => {
    if (!node) return;
    if (node.t === "box" && node.eno && node.eno.toUpperCase() !== "ENO" && outputName(node)) names.add(outputName(node));
    (node.items || node.branches || []).forEach(walk);
  };
  (drawing.blocks || []).forEach(b => b.networks.forEach(n => walk(n.tree)));
  const literal = text => /^true$/i.test(text) ? true : /^false$/i.test(text) ? false : /^-?\d+(\.\d+)?$/.test(text) ? Number(text) : undefined;
  return {
    names: [...names],
    value: values => text => named(text) ? values[named(text).name] : literal(text || ""),
    output: values => node => { const found = values[outputName(node)]; return found === undefined ? null : !!found; },
  };
}

// ---- layout: every element measures {w, h, f}; f is where the power line runs, from its top ----
const CELL = { w: 96, h: 58, f: 36 };
const LINK = 14;  // the margin a parallel needs for its vertical links
const ROW = 18;   // a box's pin row

function measure(node) {
  switch (node.t) {
    case "contact": case "coil": return node.m = { w: CELL.w, h: node.bit !== undefined ? CELL.h + 16 : CELL.h, f: CELL.f };
    case "not": return node.m = { w: 56, h: CELL.h, f: CELL.f };
    case "open": return node.m = { w: 44, h: CELL.h, f: CELL.f };
    case "box": {
      const rows = Math.max(node.inputs.length, node.outputs.length) + 1;  // the first row: EN / ENO
      return node.m = { w: 370, h: 22 + 22 + rows * ROW + 12, f: 22 + 22 + ROW / 2 };
    }
    case "series": {
      if (!node.items.length) return node.m = { w: 28, h: CELL.h, f: CELL.f };
      const sizes = node.items.map(measure);
      const f = Math.max(...sizes.map(s => s.f));
      return node.m = { w: sizes.reduce((a, s) => a + s.w, 0), h: Math.max(...sizes.map(s => f - s.f + s.h)), f };
    }
    case "parallel": {
      const sizes = node.branches.map(measure);
      return node.m = { w: Math.max(...sizes.map(s => s.w)) + 2 * LINK, h: sizes.reduce((a, s) => a + s.h, 0), f: sizes[0].f };
    }
  }
  return node.m = { w: 0, h: 0, f: 0 };
}

const esc = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const cut = (text, n) => (text = String(text ?? "")).length > n ? text.slice(0, n - 1) + "…" : text;

// SVG for a node with its top-left at (x, y); marked: set of uids with findings
function draw(node, x, y, marked, out) {
  const m = node.m, fy = y + m.f;
  const line = (x1, y1, x2, y2, cls = "w") => out.push(`<line class="${cls}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>`);
  const before = `w${flow(node.pin)}`, after = `w${flow(node.pout)}`, symbol = `s${flow(node.pout)}`;
  // "name = value" of an operand while monitoring; a Bool is shown by the colour
  const live = written => node.live?.(written) ?? "";
  const text = (tx, ty, value, cls, anchor = "middle", full) =>
    out.push(`<text class="${cls}" x="${tx}" y="${ty}" text-anchor="${anchor}">${full ? `<title>${esc(full)}</title>` : ""}${esc(value)}</text>`);
  const open = `<g class="el${marked.has(node.uid) ? " bad" : ""}" data-line="${node.line || 0}">`;
  switch (node.t) {
    case "series": {
      if (!node.items.length) { line(x, fy, x + m.w, fy, before); return; }
      let cx = x;
      for (const item of node.items) { draw(item, cx, fy - item.m.f, marked, out); cx += item.m.w; }
      return;
    }
    case "parallel": {
      let by = y, last = fy;
      line(x, fy, x + LINK, fy, before);
      line(x + m.w - LINK, fy, x + m.w, fy, after);
      for (const branch of node.branches) {
        draw(branch, x + LINK, by, marked, out);
        const bf = by + branch.m.f;
        line(x + LINK + branch.m.w, bf, x + m.w - LINK, bf, `w${flow(branch.pout)}`);
        last = bf;
        by += branch.m.h;
      }
      line(x + LINK, fy, x + LINK, last, before);
      line(x + m.w - LINK, fy, x + m.w - LINK, last, after);
      return;
    }
    case "contact": case "coil": {
      out.push(open);
      const cx = x + m.w / 2;
      line(x, fy, cx - 14, fy, before);
      line(cx + 14, fy, x + m.w, fy, after);
      if (node.t === "contact") {
        line(cx - 14, fy - 12, cx - 14, fy + 12, symbol);
        line(cx + 14, fy - 12, cx + 14, fy + 12, symbol);
        if (node.kind === "NC") line(cx - 9, fy + 10, cx + 9, fy - 10, symbol);
        if (node.kind === "P" || node.kind === "N") text(cx, fy + 5, node.kind, "k");
      } else {
        out.push(`<path class="${symbol}" d="M${cx - 8} ${fy - 12} Q${cx - 16} ${fy} ${cx - 8} ${fy + 12}"/>`);
        out.push(`<path class="${symbol}" d="M${cx + 8} ${fy - 12} Q${cx + 16} ${fy} ${cx + 8} ${fy + 12}"/>`);
        if (node.kind !== "=") text(cx, fy + 5, node.kind, "k");
      }
      text(cx, y + 14, cut(node.operand || "???", 15), node.operand ? "op" : "op missing", "middle", node.operand);
      if (node.bit !== undefined) text(cx, fy + 30, cut(node.bit || "???", 15), "op small", "middle", node.bit);
      out.push(`<rect class="hit" x="${x}" y="${y}" width="${m.w}" height="${m.h}"/></g>`);
      return;
    }
    case "not": {
      out.push(open);
      line(x, fy, x + 12, fy, before); line(x + m.w - 12, fy, x + m.w, fy, after);
      out.push(`<rect class="s" x="${x + 12}" y="${fy - 10}" width="${m.w - 24}" height="20" rx="3"/>`);
      text(x + m.w / 2, fy + 4, "NOT", "k small");
      out.push(`<rect class="hit" x="${x}" y="${y}" width="${m.w}" height="${m.h}"/></g>`);
      return;
    }
    case "open": {
      line(x, fy, x + m.w - 12, fy, "w dashed");
      text(x + m.w - 8, fy + 4, "?", "op missing");
      return;
    }
    case "box": {
      out.push(open);
      const left = x + 125, right = x + m.w - 125, top = y + 22, rows = m.h - 22 - 12;
      line(x, fy, left, fy, before);
      line(right, fy, x + m.w, fy, after);
      if (node.instance) text((left + right) / 2, y + 14, cut(node.instance, 22), "op", "middle", node.instance);
      out.push(`<rect class="box" x="${left}" y="${top}" width="${right - left}" height="${rows}" rx="2"/>`);
      text((left + right) / 2, top + 15, cut(node.name, 16), "name", "middle", node.name);
      text(left + 4, fy + 4, node.en || "EN", "pin", "start");
      text(right - 4, fy + 4, node.eno || "ENO", "pin", "end");
      node.inputs.forEach(([pin, value], n) => {
        const py = fy + (n + 1) * ROW;
        line(left - 10, py, left, py);
        text(left + 4, py + 4, pin, "pin", "start");
        text(left - 13, py + 4, cut(value || "…", 13) + live(value), value ? "op" : "op missing", "end", value);
      });
      node.outputs.forEach(([pin, value], n) => {
        const py = fy + (n + 1) * ROW;
        line(right, py, right + 10, py);
        text(right - 4, py + 4, pin, "pin", "end");
        text(right + 13, py + 4, cut(value || "…", 13) + live(value), value ? "op" : "op missing", "start", value);
      });
      out.push(`<rect class="hit" x="${left}" y="${top}" width="${right - left}" height="${rows}"/></g>`);
      return;
    }
  }
}

function svg(tree, marked, live) {
  measure(tree);
  if (live) {
    power(tree, true, live.value, live.output);
    const shown = text => { const v = live.value(text); return typeof v === "number" && !/^-?[\d.]+$/.test(text) ? ` = ${Number(v.toPrecision(7))}` : ""; };
    const give = node => { node.live = shown; (node.items || node.branches || []).forEach(give); };
    give(tree);
  } else {
    const clear = node => { delete node.pin; delete node.pout; delete node.live; (node.items || node.branches || []).forEach(clear); };
    clear(tree);
  }
  const out = [], rail = 10, width = tree.m.w + rail + 24, height = tree.m.h + 8;
  out.push(`<line class="rail${live ? " on" : ""}" x1="${rail}" y1="2" x2="${rail}" y2="${height - 2}"/>`);
  draw(tree, rail, 4, marked, out);
  return `<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">${out.join("")}</svg>`;
}

// diagnostics on the XML -> {network number: [{line, message, severity}]} and the uids they touch
function findingsBy(networks, diagnostics) {
  const starts = networks.map(n => n.line);
  const by = new Map(), lines = new Set();
  for (const d of diagnostics) {
    const at = d.range.start.line + 1;
    let index = 0;
    starts.forEach((start, n) => { if (start <= at) index = n; });
    const number = networks[index]?.number;
    if (!by.has(number)) by.set(number, []);
    by.get(number).push({ line: at, message: d.message, severity: d.severity === vscode.DiagnosticSeverity.Error ? "error" : "warning" });
    lines.add(at);
  }
  return { by, lines };
}

function uidsAt(tree, lines, found = new Set()) {
  if (!tree) return found;
  if (tree.uid && lines.has(tree.line)) found.add(tree.uid);
  for (const child of [...(tree.items || []), ...(tree.branches || [])]) uidsAt(child, lines, found);
  return found;
}

function page(file, drawing, diagnostics) {
  const blocks = drawing.blocks || [];
  const body = blocks.length ? blocks.map(block => {
    const { by, lines } = findingsBy(block.networks, diagnostics);
    const networks = block.networks.map(n => {
      const found = by.get(n.number) || [];
      const picture = n.tree ? svg(n.tree, uidsAt(n.tree, lines))
        : n.language && n.language.toUpperCase() !== "LAD" ? `<p class="note">${esc(n.language)}: shown as text; the drawing is for LAD.</p>`
          : `<p class="note">empty network</p>`;
      return `<section><h2 data-line="${n.line}">Network ${n.number}${n.title ? ": " + esc(n.title) : ""}
        <span class="lang">${esc(n.language || "")}</span></h2>
        <div class="net">${picture}</div>
        ${n.text.length ? `<pre>${n.text.map(esc).join("\n")}</pre>` : ""}
        ${found.map(f => `<div class="finding ${f.severity}" data-line="${f.line}">${f.severity}: ${esc(f.message)} <span>line ${f.line}</span></div>`).join("")}
      </section>`;
    }).join("");
    return `<h1>${esc(block.kind)} "${esc(block.name)}"${block.number ? ` (${esc(block.kind)}${block.number})` : ""}
      <span class="lang">${esc(block.language || "")}</span></h1>${networks}`;
  }).join("") : `<p class="note">No LAD or FBD block in this file.</p>`;
  return `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline';">
<style>
body { font-family: var(--vscode-font-family); color: var(--vscode-foreground); background: var(--vscode-editor-background); padding: 0 16px 24px; }
h1 { font-size: 1.15em; font-weight: 600; margin: 14px 0 6px; }
h2 { font-size: 1em; font-weight: 600; margin: 0 0 6px; cursor: pointer; }
.lang { font-weight: normal; opacity: .65; font-size: .85em; margin-left: 6px; }
section { border-top: 1px solid var(--vscode-panel-border, #8884); padding: 10px 0 8px; }
.net { overflow-x: auto; }
pre { font-family: var(--vscode-editor-font-family); font-size: .85em; opacity: .75; margin: 6px 0 0; white-space: pre-wrap; }
.note { opacity: .7; font-style: italic; }
.ro { opacity: .7; font-size: .85em; margin-top: 10px; }
.finding { font-size: .9em; padding: 2px 6px; margin-top: 4px; border-left: 3px solid; cursor: pointer; }
.finding.error { border-color: var(--vscode-errorForeground); }
.finding.warning { border-color: var(--vscode-editorWarning-foreground); }
.finding span { opacity: .6; }
svg { display: block; font-family: var(--vscode-editor-font-family); font-size: 12px; }
.w, .s, .rail { stroke: var(--vscode-foreground); stroke-width: 1.5; fill: none; }
.rail { stroke-width: 3; }
.dashed { stroke-dasharray: 3 3; opacity: .6; }
.w.on, .s.on, .rail.on { stroke: var(--vscode-testing-iconPassed, #1b1); stroke-width: 2.5; }
.w.off, .s.off { stroke: var(--vscode-textLink-foreground, #25e); stroke-dasharray: 6 4; }
.bar { position: sticky; top: 0; background: var(--vscode-editor-background); padding: 6px 0; display: flex; gap: 10px; align-items: center; }
.bar .kind { display: flex; } .bar button, #plc { white-space: nowrap; } .bar .kind button { background: transparent; color: var(--vscode-foreground); border: 1px solid var(--vscode-button-background); }
.bar .kind button.chosen { background: var(--vscode-button-background); color: var(--vscode-button-foreground); }
.bar button { color: var(--vscode-button-foreground); background: var(--vscode-button-background); border: none; padding: 4px 10px; cursor: pointer; }
.box { fill: var(--vscode-editorWidget-background, transparent); stroke: var(--vscode-foreground); stroke-width: 1.5; }
text { fill: var(--vscode-foreground); }
.op { fill: var(--vscode-textLink-foreground); }
.op.missing { fill: var(--vscode-errorForeground); }
.small { font-size: 10px; }
.k { font-weight: 600; font-size: 11px; }
.name { font-weight: 600; }
.pin { font-size: 10px; opacity: .8; }
.hit { fill: transparent; stroke: none; cursor: pointer; }
.el:hover .s, .el:hover .box { stroke: var(--vscode-focusBorder); stroke-width: 2.5; }
.bad .s, .bad .box { stroke: var(--vscode-errorForeground); stroke-width: 2.5; }
</style></head><body>
<div class="bar"><button id="monitor">👓 Monitor</button><span class="kind"><button data-kind="direct" title="this PLC's simulation, or an address this machine reaches by itself">Direct IP</button><button data-kind="bridge" title="the PLC or PLCSIM, reached by the TIA PC">Over Bridge</button></span><span class="kind"><button data-protocol="opcua" title="every variable, by its name">OPC UA</button><button data-protocol="s7" title="S7 communication (PUT/GET): a PLC's tags, and data blocks that are not optimized">S7</button></span><span id="plc"></span><span id="state"></span></div>
${body}
<p class="ro">Read only: drawn from ${esc(require("path").basename(file))}. Change the block in TIA Portal and pull, or edit the XML. Click an element to see it in the XML.</p>
<script>
const vscode = acquireVsCodeApi();
addEventListener("message", ({ data: m }) => {
  if (m.nets) document.querySelectorAll(".net").forEach((net, n) => { if (m.nets[n] !== null) net.innerHTML = m.nets[n]; });
  if (m.source) {
    document.querySelectorAll("[data-kind]").forEach(b => b.classList.toggle("chosen", b.dataset.kind === (m.source.kind === "bridge" ? "bridge" : "direct")));
    document.querySelector("[data-kind=bridge]").disabled = !m.source.bridge;
    document.querySelectorAll("[data-protocol]").forEach(b => b.classList.toggle("chosen", b.dataset.protocol === m.source.protocol));
    document.querySelector("[data-protocol=s7]").disabled = m.source.kind === "simulation";
    document.getElementById("plc").textContent = [m.source.plc, m.source.kind === "simulation" ? "simulation" : m.source.address || "no address yet"].filter(Boolean).join(" · ");
  }
  if (m.state !== undefined) {
    document.getElementById("state").textContent = m.state;
    document.getElementById("monitor").textContent = m.on ? "■ Stop monitoring" : "👓 Monitor";
  }
});
vscode.postMessage({ ready: true });
document.addEventListener("click", event => {
  if (event.target.id === "monitor") return vscode.postMessage({ monitor: true });
  if (event.target.dataset.kind) return vscode.postMessage({ source: event.target.dataset.kind });
  if (event.target.dataset.protocol) return vscode.postMessage({ protocol: event.target.dataset.protocol });
  const at = event.target.closest("[data-line]");
  if (at && +at.dataset.line) vscode.postMessage({ line: +at.dataset.line });
});
</script></body></html>`;
}

// show(uri, run): run(args) gives the helper's result (vscode_bridge.py, run here, no TIA); live: livemonitor.js
// here: in the place of the editor in front, not beside it; monitor: on or off, as it was not
async function show(uri, run, output, live, { here, monitor } = {}) {
  const file = uri.fsPath;
  let panel = panels.get(file);
  if (panel) panel.reveal(here ? panel.viewColumn : vscode.ViewColumn.Beside, true);
  else {
    panel = vscode.window.createWebviewPanel("tiaScl.ladder", `Ladder: ${require("path").basename(file, ".xml")}`,
      { viewColumn: here ? vscode.ViewColumn.Active : vscode.ViewColumn.Beside, preserveFocus: !here }, { enableScripts: true });
    panels.set(file, panel);
    let closed = false;
    const post = message => closed || panel.webview.postMessage(message);  // a closed page can't be told anything
    const heard = live?.onChange(() => post({ source: live.about(file) }));
    panel.onDidDispose(() => { closed = true; panels.delete(file); heard?.dispose(); live?.remove(file); subscriptions.forEach(s => s.dispose()); });
    const answer = panel.answer = async message => {
      const source = () => { if (live) post({ source: live.about(file) }); };
      if (message.ready) source();
      if (message.ready && panel.monitoring) panel.refresh?.();
      if (message.source) {
        await live.setSource(uri, message.source);
        return source();
      }
      if (message.protocol) {
        await live.setProtocol(uri, message.protocol);
        return source();
      }
      if (message.monitor) {
        if (panel.monitoring) return live.remove(file);
        let read;
        const plan = await live.ladder(uri, found => (read = reading(found, panel.drawing)).names, (values, link) => {
          if (values === undefined) {  // stopped: the plain drawing again
            panel.monitoring = false;
            post({ state: "", on: false, nets: nets(panel.drawing) });
            return;
          }
          panel.monitoring = true;
          panel.refresh = () => update(values, link);
          update(values, link);
        });
        function update(values, link) {
          if (values === null) return post({ state: link.why, on: true, nets: nets(panel.drawing) });
          const gone = link.folder ? types.notOverS7(Object.keys({ ...values, ...link.errors }), link.errors) : { text: "" };
          post({ state: `live, read only${gone.text && `. ${gone.text}`}`, on: true,
            nets: nets(panel.drawing, { value: read.value(values), output: read.output(values) }) });
        }
        if (!plan) panel.monitoring = false;
        source();
        return;
      }
      if (!message.line) return;
      const document = await vscode.workspace.openTextDocument(uri);
      const editor = await vscode.window.showTextDocument(document, { viewColumn: vscode.ViewColumn.One, preserveFocus: false });
      const place = new vscode.Position(message.line - 1, 0);
      editor.selection = new vscode.Selection(place, place);
      editor.revealRange(new vscode.Range(place, place), vscode.TextEditorRevealType.InCenter);
    };
    panel.webview.onDidReceiveMessage(answer);
    let timer;
    const later = () => { clearTimeout(timer); timer = setTimeout(() => paint(), 300); };
    const subscriptions = [
      require("./sources").onChange(batch => { if (batch.some(c => c.type && c.type !== 3 && c.uri.fsPath === file)) later(); }),
      vscode.languages.onDidChangeDiagnostics(e => { if (e.uris.some(u => u.fsPath === file)) later(); }),
    ];
  }
  async function paint() {
    try {
      const drawing = await run(["ladder", "--file", file]);
      panel.drawing = drawing;
      panel.webview.html = page(file, drawing, vscode.languages.getDiagnostics(uri));
    } catch (error) {
      output?.appendLine(error.message);
      panel.webview.html = `<!doctype html><body><p>The ladder could not be drawn: ${esc(error.message)}</p></body>`;
    }
  }
  if (!monitor || !panel.drawing) await paint();
  if (monitor && panel.drawing && live) await panel.answer({ monitor: true });
  return panel;
}

// one picture per network, in the page's order (null: a network without a drawing)
function nets(drawing, live) {
  return (drawing?.blocks || []).flatMap(b => b.networks.map(n => n.tree ? svg(n.tree, new Set(), live) : null));
}

module.exports = { show, page, svg, measure, power, reading, nets };
