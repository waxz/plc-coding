"use strict";
// The comparison shown before a pull or a push: the files against the TIA project, object by object.
const vscode = require("vscode");

const STATUS = {
  here: ["▲", "changed here", "push sends it"],
  tia: ["▼", "changed in TIA", "pull brings it"],
  both: ["⚠", "changed on both sides", "compare, then merge or overwrite"],
  "only-here": ["＋", "only here", "push adds it"],
  "only-tia": ["↓", "only in TIA", "pull adds it"],
  gone: ["✕", "no longer in TIA", "the file stays"],
  deleted: ["✕", "deleted here", "push deletes it in TIA"],
  skipped: ["–", "not compared", ""],
  same: ["=", "identical", ""],
};
const PUSHABLE = file => /\.(scl|udt|db|awl)$/i.test(file || "") || /\/(tags|blocks|watch)\/.*\.xml$/i.test(file || "");
const sendable = row => PUSHABLE(row.file) && ["here", "only-here", "both", "deleted"].includes(row.status);

let panel, handle;

const escape = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// what each side of an object looks like: [your file, the TIA project]
const SIDES = {
  same: ["=", "="], here: ["\u25b2 changed", "older"], tia: ["older", "\u25bc changed"], both: ["\u26a0 changed", "\u26a0 changed"],
  "only-here": ["\uff0b new", "missing"], "only-tia": ["missing", "\u25bc new"], gone: ["kept", "deleted"],
  deleted: ["\u2715 deleted", "still there"], skipped: ["not compared", "not compared"], "": ["\u2014", "="],
};
const PLC = { same: "=", differs: "\u2260 differs", unknown: "?" };
const differs = row => !["same", "skipped", ""].includes(row.status) || row.plc === "differs";

// every page of the extension that has a table looks the same
const shell = (nonce, classes, body) => `<!DOCTYPE html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-${nonce}';">
<style>
body { padding: 0 12px; } h2 { font-size: 15px; margin: 10px 0 6px; font-weight: normal; }
.bar { display: flex; gap: 8px; align-items: center; margin: 8px 0; flex-wrap: wrap; }
button { background: var(--vscode-button-secondaryBackground); color: var(--vscode-button-secondaryForeground); border: 0; padding: 5px 12px; cursor: pointer; }
button.primary { background: var(--vscode-button-background); color: var(--vscode-button-foreground); font-weight: bold; }
button:disabled { opacity: .45; cursor: default; }
table { border-collapse: collapse; width: 100%; } td, th { text-align: left; padding: 3px 8px; border-bottom: 1px solid var(--vscode-panel-border); }
tr[data-open] { cursor: pointer; } tr[data-open]:hover { background: var(--vscode-list-hoverBackground); }
.muted { opacity: .65; } .mine { color: var(--vscode-charts-orange); } .theirs { color: var(--vscode-charts-blue); }
.plc, .bad { color: var(--vscode-charts-red); } .good { color: var(--vscode-charts-green); } .unknown { opacity: .65; }
h2 span { margin: 0 14px; }
tr.both { background: var(--vscode-inputValidation-warningBackground); }
body:not(.all) tr.equal { display: none; }
</style></head><body class="${classes}">
${body}</body></html>`;

const WHERE = { LeftMissing: "only in the PLC", RightMissing: "only in the project" };

// The PLC against the TIA project: step one, before the files. TIA tells which objects differ, not how.
function onlinePage(report, nonce) {
  const { address, error, differences } = report, count = differences.length;
  const state = error ? `<span class="unknown">? not compared</span>`
    : count ? `<span class="bad">\u2717 ${count} differ</span>` : `<span class="good">\u2713 same</span>`;
  const lines = differences.map(d => `<tr><td><b>${escape(d.name)}</b></td><td class="muted">${escape(d.path)}</td>
    <td class="plc">${WHERE[d.state] || "\u2260 differs"}</td></tr>`).join("");
  return shell(nonce, "", `<h2><b>TIA project</b> ${state} <b>PLC ${escape(address)}</b></h2>
<div class="muted">${error ? escape(error) : count
    ? "Choose which side wins. <b>Download</b> replaces what the PLC runs with the project's. <b>Upload</b> reads the PLC into a new project, keeps your current one and works on the new one; the PLC is not changed."
    : "The PLC runs what the project holds."} After that your files are compared with the project.</div>
<div class="bar">
  <button id="download" ${error || !count ? "disabled" : ""}>Download project \u2192 PLC</button>
  <button id="upload" ${error && !/configured for/.test(error) || !error && !count ? "disabled" : ""}>Upload PLC \u2192 new project</button>
  <button id="again">Compare again</button>
  <button id="files" class="primary">Next: files \u2194 project</button>
</div>
${count ? `<table><tr><th>Object</th><th>Where</th><th></th></tr>${lines}</table>` : ""}
<script nonce="${nonce}">
const host = acquireVsCodeApi();
for (const button of document.querySelectorAll("button")) button.onclick = () => {
  for (const b of document.querySelectorAll("button")) b.disabled = true;
  host.postMessage({ [button.id]: true });
};
</script>`);
}

// The one chain, files -> TIA project -> PLC, and where it is broken.
function chain(rows, plc) {
  const count = test => rows.filter(test).length;
  const here = count(r => ["here", "only-here", "both", "deleted"].includes(r.status)), tia = count(r => ["tia", "only-tia", "both"].includes(r.status));
  const project = plc && !plc.error ? count(r => r.plc === "differs") : null;
  const link = (bad, text) => `<span class="${bad === null ? "unknown" : bad ? "bad" : "good"}">${bad === null ? "?" : bad ? "\u2717" : "\u2713"} ${text}</span>`;
  return {
    here, tia, project,
    html: `<b>Your files</b> ${link(here + tia, here + tia ? [here && `${here} to push`, tia && `${tia} to pull`].filter(Boolean).join(", ") : "same")}
      <b>TIA project</b> ${link(project, project === null ? plc?.error ? "not compared" : "not asked" : project ? `${project} differ` : "same")} <b>PLC</b>`,
  };
}

function page(rows, chosen, nonce, plc) {
  const order = Object.keys(STATUS);
  const wanted = chosen?.map(file => file.toLowerCase());
  const line = row => {
    const [file, project] = SIDES[row.status] || SIDES[""];
    const box = sendable(row) ? `<input type="checkbox" data-file="${escape(row.file)}" ${!wanted || wanted.includes(row.file.toLowerCase()) ? "checked" : ""}>` : "";
    const open = row.file && row.status !== "skipped" ? `data-open="${escape(row.file)}" data-status="${row.status}"` : "";
    return `<tr class="${row.status || "plc-only"}${differs(row) ? "" : " equal"}" ${open}>
      <td>${box}</td><td><b>${escape(row.name)}</b></td><td class="${file === "=" ? "muted" : "mine"}">${file}</td>
      <td class="${project === "=" ? "muted" : "theirs"}">${project}</td><td class="${row.plc === "differs" ? "plc" : "muted"}">${PLC[row.plc] || "?"}</td>
      <td class="muted">${escape(row.why || row.file)}</td></tr>`;
  };
  const sorted = [...rows].sort((a, b) => differs(b) - differs(a) || order.indexOf(a.status) - order.indexOf(b.status) || a.name.localeCompare(b.name));
  const state = chain(rows, plc), differ = rows.filter(differs).length;
  const deployable = !state.tia && (state.here || state.project !== 0);
  return shell(nonce, differ ? "" : "all", `<h2>${state.html}</h2>
<div class="muted">${state.tia ? "The TIA project was changed: pull (or merge) before deploying." : deployable
    ? "Deploy pushes your files into the project and downloads it to the PLC; it asks before the PLC is touched."
    : "Everything is the same."}${plc?.error ? " " + escape(plc.error) : ""} Click a row to see your file beside the project's.</div>
<div class="bar">
  <button id="deploy" class="primary" ${deployable ? "" : "disabled"}>Deploy</button>
  <button id="pull" ${state.tia ? "" : "disabled"}>Pull from TIA</button>
  <button id="push" ${rows.some(sendable) ? "" : "disabled"} title="into the project only, not the PLC">Push checked only</button>
  <button id="again">Compare again</button>
  <button id="plc" title="what differs between the PLC and the TIA project">Compare with PLC</button>
  <label><input type="checkbox" id="all" ${differ ? "" : "checked"}> show identical</label>
</div>
<table><tr><th></th><th>Object</th><th>Your file</th><th>TIA project</th><th>PLC</th><th></th></tr>${sorted.map(line).join("")}</table>
<script nonce="${nonce}">
const host = acquireVsCodeApi(), $ = id => document.getElementById(id);
$("plc").onclick = () => { busy(); host.postMessage({ plc: true }); };
const busy = () => { for (const b of document.querySelectorAll("button")) b.disabled = true; };
$("deploy").onclick = () => host.postMessage({ deploy: true });
$("pull").onclick = () => { busy(); host.postMessage({ pull: true }); };
$("push").onclick = () => host.postMessage({ push: [...document.querySelectorAll("input[data-file]:checked")].map(b => b.dataset.file) });
$("again").onclick = () => { busy(); host.postMessage({ again: true }); };
$("all").onchange = e => document.body.classList.toggle("all", e.target.checked);
for (const row of document.querySelectorAll("tr[data-open]")) row.onclick = e => {
  if (e.target.tagName !== "INPUT") host.postMessage({ diff: row.dataset.open, status: row.dataset.status });
};
</script>`);
}

// on(message) is told what was pressed; "chosen" are the files to check for a push (all when not given).
function open(context, html, on) {
  handle = on;
  if (!panel) {
    panel = vscode.window.createWebviewPanel("tiaScl.compare", "TIA Compare", vscode.ViewColumn.Active, { enableScripts: true });
    panel.onDidDispose(() => { panel = undefined; }, null, context.subscriptions);
    panel.webview.onDidReceiveMessage(message => handle(message), null, context.subscriptions);
  }
  panel.webview.html = html;
  panel.reveal();
}
const nonce = () => require("crypto").randomBytes(16).toString("base64");
const show = (context, rows, chosen, on, plc) => open(context, page(rows, chosen, nonce(), plc), on);
const showOnline = (context, report, on) => open(context, onlinePage(report, nonce()), on);

module.exports = { show, showOnline, page, onlinePage, shell, escape, nonce, sendable, chain };
