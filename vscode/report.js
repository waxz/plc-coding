"use strict";
// What TIA is doing and what it said, as a page: the steps while they run, then every error and warning.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const { shell, escape, nonce } = require("./compare");
const jobs = require("./jobs");

let panel, shown, running;

const RANK = { error: 0, warning: 1 };
const ICON = { error: "\u2717", warning: "\u26a0" };

// The tags of the pulled tag tables that sit on an input or output: "name %I0.0".
function ioTags(root) {
  const found = [];
  let files = [];
  const source = require("./project").read(root).sourceFolder;
  try { files = fs.readdirSync(path.join(root, source), { recursive: true }); } catch { return found; }
  for (const file of files.map(String).filter(f => /tags[\\/].*\.xml$/i.test(f))) {
    const text = fs.readFileSync(path.join(root, source, file), "utf8");
    for (const [, at, name] of text.matchAll(/<LogicalAddress>(%[IQ][^<]*)<\/LogicalAddress>\s*<Name>([^<]*)<\/Name>/g)) found.push(`${name} ${at}`);
  }
  return found;
}

// TIA does not say which inputs and outputs it means: add the ones it can be about.
function explain(rows, tags) {
  return rows.map(row => !tags.length || !/do not exist in the configured hardware/i.test(row.message) ? row : { ...row,
    message: `${row.message}\nTIA does not say which. Tags on inputs and outputs in your tag tables, each of which needs a module in the hardware configuration:\n${tags.join(", ")}` });
}

// {title, steps, sections: [{title, summary, rows: [{severity, message, file, line}], messages}], verdict, ok, compare, done}
function page(view, key) {
  const short = file => file.replace(/\\/g, "/").split("/").slice(-2).join("/");
  const sections = view.sections.map((section, s) => {
    const rows = section.rows.map((row, r) => `<tr ${row.file ? `data-open="${s}.${r}"` : ""}>
      <td class="${row.severity === "error" ? "bad" : "warn"}">${ICON[row.severity] || ""} ${escape(row.severity)}</td>
      <td class="text">${escape(row.message)}</td><td class="muted">${row.file ? `${escape(short(row.file))}${row.line ? `:${row.line}` : ""}` : ""}</td></tr>`);
    const said = (section.messages || []).map(m => `${"  ".repeat(m.depth || 0)}${m.state ? `${m.state}: ` : ""}${m.text}`);
    return `<div class="card ${section.rows.some(r => r.severity === "error") ? "wrong" : section.rows.length ? "warned" : "fine"}"><h2><b>${escape(section.title)}</b> <span class="muted">${escape(section.summary || "")}</span></h2>
      ${rows.length ? `<table><tr><th></th><th>What TIA says</th><th>Where</th></tr>${rows.join("")}</table>` : `<div class="muted">No errors or warnings.</div>`}
      ${said.length ? `<details><summary>Everything TIA said (${said.length} lines)</summary><pre>${escape(said.join("\n"))}</pre></details>` : ""}</div>`;
  });
  const steps = view.steps.map((step, i) => `<li class="muted">${escape(step)}${!view.done && i === view.steps.length - 1 ? " \u23f3" : ""}</li>`);
  const verdict = view.verdict ? `<div class="card verdict ${view.ok ? "fine" : "wrong"}"><h2><b class="${view.ok ? "good" : "bad"}">${view.ok ? "\u2713" : "\u2717"}</b> ${escape(view.verdict)}</h2></div>`
    : view.done ? "" : `<h2 class="muted">Working\u2026</h2>`;
  return shell(key, "", `<h2><b>${escape(view.title)}</b></h2>${verdict}
${view.done ? "" : `<div class="bar"><button id="jobs">Jobs: log, progress and stop\u2026</button></div>`}
${view.compare && view.done ? `<div class="bar"><button id="compare" class="primary">Show the comparison</button></div>` : ""}
${sections.join("")}
<div class="card"><details ${view.done && view.ok ? "" : "open"}><summary>Steps</summary><ul>${steps.join("")}</ul></details></div>
<style>.warn { color: var(--vscode-editorWarning-foreground, #bf8803); } td.text { white-space: pre-wrap; } pre { white-space: pre-wrap; }
details { margin: 10px 0; } summary { cursor: pointer; } ul { padding-left: 18px; }</style>
<script nonce="${key}">
const host = acquireVsCodeApi(), compare = document.getElementById("compare");
const jobs = document.getElementById("jobs");
if (jobs) jobs.onclick = () => host.postMessage({ jobs: true });
if (compare) compare.onclick = () => host.postMessage({ compare: true });
for (const row of document.querySelectorAll("tr[data-open]")) row.onclick = () => host.postMessage({ open: row.dataset.open });
</script>`);
}

function paint(context, reveal) {
  if (!panel) {
    if (!reveal) return;  // closed by the user: do not bring it back for every step
    panel = vscode.window.createWebviewPanel("tiaScl.report", "TIA Result", vscode.ViewColumn.Active, { enableScripts: true });
    panel.onDidDispose(() => { panel = undefined; }, null, context.subscriptions);
    panel.webview.onDidReceiveMessage(async message => {
      if (message.jobs) return vscode.commands.executeCommand("tiaScl.jobs");
      if (message.compare) return vscode.commands.executeCommand("tiaScl.compare");
      const [s, r] = message.open.split(".").map(Number), row = shown.sections[s].rows[r];
      const at = new vscode.Position(Math.max(0, (row.line || 1) - 1), 0);
      await vscode.window.showTextDocument(vscode.Uri.file(row.file), { selection: new vscode.Range(at, at) });
    }, null, context.subscriptions);
  }
  panel.webview.html = page(shown, nonce());
  if (reveal) panel.reveal();
}

// Runs "work" with a page to report on. Inside another run (Deploy: push, then download) it adds to that page.
async function run(context, title, work) {
  if (running) return work(running);
  const view = shown = { title, steps: [], sections: [] };
  const part = {
    step(text) { view.steps.push(text); jobs.step(text); paint(context); },
    section(section) {
      const root = require("./project").folder();
      section.rows = explain(section.rows, root ? ioTags(root) : []).sort((a, b) => (RANK[a.severity] ?? 2) - (RANK[b.severity] ?? 2));
      view.sections.push(section);
      paint(context);
    },
    verdict(ok, text, compare) { jobs.verdict(ok, text); Object.assign(view, { ok, verdict: text, compare }); paint(context); },
  };
  running = part;
  paint(context, true);
  try {
    return await work(part);
  } catch (error) {
    part.verdict(false, require("./failures").short(error.message));
    if (!view.sections.some(s => s.failed)) part.section({ title: "What failed", failed: true, summary: "", rows: [{ severity: "error", message: require("./failures").short(error.message) }], messages: String(error.message).split("\n").map(text => ({ text })) });
    throw error;
  } finally {
    running = undefined;
    view.done = true;
    paint(context);
  }
}

const count = (rows, severity) => rows.filter(r => r.severity === severity).length;
const tally = (errors, warnings) => `${errors} error${errors === 1 ? "" : "s"}, ${warnings} warning${warnings === 1 ? "" : "s"}`;

// the page of the last job again, after it was closed
const again = context => shown ? (paint(context, true), true) : false;

module.exports = { run, again, page, count, tally, ioTags, explain };
