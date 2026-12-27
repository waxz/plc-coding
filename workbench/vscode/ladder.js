"use strict";
// The ladder view: a LAD block's networks drawn from its SimaticML file, read only, beside the XML.
// The drawing comes from sclang/ladder_draw.py (the parse the checker uses); this file only lays it out.
const vscode = require("vscode");

const panels = new Map();  // file -> panel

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
  const text = (tx, ty, value, cls, anchor = "middle", full) =>
    out.push(`<text class="${cls}" x="${tx}" y="${ty}" text-anchor="${anchor}">${full ? `<title>${esc(full)}</title>` : ""}${esc(value)}</text>`);
  const open = `<g class="el${marked.has(node.uid) ? " bad" : ""}" data-line="${node.line || 0}">`;
  switch (node.t) {
    case "series": {
      if (!node.items.length) { line(x, fy, x + m.w, fy); return; }
      let cx = x;
      for (const item of node.items) { draw(item, cx, fy - item.m.f, marked, out); cx += item.m.w; }
      return;
    }
    case "parallel": {
      let by = y, last = fy;
      line(x, fy, x + LINK, fy);
      line(x + m.w - LINK, fy, x + m.w, fy);
      for (const branch of node.branches) {
        draw(branch, x + LINK, by, marked, out);
        const bf = by + branch.m.f;
        line(x + LINK + branch.m.w, bf, x + m.w - LINK, bf);
        last = bf;
        by += branch.m.h;
      }
      line(x + LINK, fy, x + LINK, last);
      line(x + m.w - LINK, fy, x + m.w - LINK, last);
      return;
    }
    case "contact": case "coil": {
      out.push(open);
      const cx = x + m.w / 2;
      line(x, fy, cx - 14, fy);
      line(cx + 14, fy, x + m.w, fy);
      if (node.t === "contact") {
        line(cx - 14, fy - 12, cx - 14, fy + 12, "s");
        line(cx + 14, fy - 12, cx + 14, fy + 12, "s");
        if (node.kind === "NC") line(cx - 9, fy + 10, cx + 9, fy - 10, "s");
        if (node.kind === "P" || node.kind === "N") text(cx, fy + 5, node.kind, "k");
      } else {
        out.push(`<path class="s" d="M${cx - 8} ${fy - 12} Q${cx - 16} ${fy} ${cx - 8} ${fy + 12}"/>`);
        out.push(`<path class="s" d="M${cx + 8} ${fy - 12} Q${cx + 16} ${fy} ${cx + 8} ${fy + 12}"/>`);
        if (node.kind !== "=") text(cx, fy + 5, node.kind, "k");
      }
      text(cx, y + 14, cut(node.operand || "???", 15), node.operand ? "op" : "op missing", "middle", node.operand);
      if (node.bit !== undefined) text(cx, fy + 30, cut(node.bit || "???", 15), "op small", "middle", node.bit);
      out.push(`<rect class="hit" x="${x}" y="${y}" width="${m.w}" height="${m.h}"/></g>`);
      return;
    }
    case "not": {
      out.push(open);
      line(x, fy, x + 12, fy); line(x + m.w - 12, fy, x + m.w, fy);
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
      line(x, fy, left, fy);
      line(right, fy, x + m.w, fy);
      if (node.instance) text((left + right) / 2, y + 14, cut(node.instance, 22), "op", "middle", node.instance);
      out.push(`<rect class="box" x="${left}" y="${top}" width="${right - left}" height="${rows}" rx="2"/>`);
      text((left + right) / 2, top + 15, cut(node.name, 16), "name", "middle", node.name);
      text(left + 4, fy + 4, node.en || "EN", "pin", "start");
      text(right - 4, fy + 4, node.eno || "ENO", "pin", "end");
      node.inputs.forEach(([pin, value], n) => {
        const py = fy + (n + 1) * ROW;
        line(left - 10, py, left, py);
        text(left + 4, py + 4, pin, "pin", "start");
        text(left - 13, py + 4, cut(value || "…", 13), value ? "op" : "op missing", "end", value);
      });
      node.outputs.forEach(([pin, value], n) => {
        const py = fy + (n + 1) * ROW;
        line(right, py, right + 10, py);
        text(right - 4, py + 4, pin, "pin", "end");
        text(right + 13, py + 4, cut(value || "…", 13), value ? "op" : "op missing", "start", value);
      });
      out.push(`<rect class="hit" x="${left}" y="${top}" width="${right - left}" height="${rows}"/></g>`);
      return;
    }
  }
}

function svg(tree, marked) {
  measure(tree);
  const out = [], rail = 10, width = tree.m.w + rail + 24, height = tree.m.h + 8;
  out.push(`<line class="rail" x1="${rail}" y1="2" x2="${rail}" y2="${height - 2}"/>`);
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
${body}
<p class="ro">Read only: drawn from ${esc(require("path").basename(file))}. Change the block in TIA Portal and pull, or edit the XML. Click an element to see it in the XML.</p>
<script>
const vscode = acquireVsCodeApi();
document.addEventListener("click", event => {
  const at = event.target.closest("[data-line]");
  if (at && +at.dataset.line) vscode.postMessage({ line: +at.dataset.line });
});
</script></body></html>`;
}

// show(uri, run): run(args) gives the helper's result (vscode_bridge.py, run here, no TIA)
async function show(uri, run, output) {
  const file = uri.fsPath;
  let panel = panels.get(file);
  if (panel) panel.reveal(vscode.ViewColumn.Beside, true);
  else {
    panel = vscode.window.createWebviewPanel("tiaScl.ladder", `Ladder: ${require("path").basename(file, ".xml")}`,
      { viewColumn: vscode.ViewColumn.Beside, preserveFocus: true }, { enableScripts: true });
    panels.set(file, panel);
    panel.onDidDispose(() => { panels.delete(file); subscriptions.forEach(s => s.dispose()); });
    panel.webview.onDidReceiveMessage(async message => {
      if (!message.line) return;
      const document = await vscode.workspace.openTextDocument(uri);
      const editor = await vscode.window.showTextDocument(document, { viewColumn: vscode.ViewColumn.One, preserveFocus: false });
      const place = new vscode.Position(message.line - 1, 0);
      editor.selection = new vscode.Selection(place, place);
      editor.revealRange(new vscode.Range(place, place), vscode.TextEditorRevealType.InCenter);
    });
    let timer;
    const later = () => { clearTimeout(timer); timer = setTimeout(() => paint(), 300); };
    const subscriptions = [
      vscode.workspace.onDidSaveTextDocument(d => { if (d.uri.fsPath === file) later(); }),
      vscode.languages.onDidChangeDiagnostics(e => { if (e.uris.some(u => u.fsPath === file)) later(); }),
    ];
  }
  async function paint() {
    try {
      const drawing = await run(["ladder", "--file", file]);
      panel.webview.html = page(file, drawing, vscode.languages.getDiagnostics(uri));
    } catch (error) {
      output?.appendLine(error.message);
      panel.webview.html = `<!doctype html><body><p>The ladder could not be drawn: ${esc(error.message)}</p></body>`;
    }
  }
  await paint();
  return panel;
}

module.exports = { show, page, svg, measure };
