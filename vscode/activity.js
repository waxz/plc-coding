"use strict";
// Who did what through the bridge, as a page: the bridge's own log (workbench/python/bridge/activity.py), and whether
// it still holds what this machine saw of it before.
const vscode = require("vscode");
const { shell, escape, nonce } = require("./compare");

let panel;

const NAMES = { login: "logged in", logout: "logged out", "login refused": "login refused", refused: "not allowed", change: "TIA project", read: "looked",
  "turn taken": "took the turn", write: "wrote to a PLC", "test script": "test script", download: "download", simulator: "simulator", network: "network",
  confirmed: "confirmed", "not confirmed": "not confirmed", "bridge started": "bridge started", backup: "backup", cancelled: "cancelled a job" };
const plain = what => Array.isArray(what) ? what.join("\n") : what && typeof what === "object"
  ? Object.entries(what).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join("\n") : String(what ?? "");

// the entries, newest first, each change with its result in one row
function rows(entries) {
  const results = new Map(entries.filter(e => e.event === "result").map(e => [e.of, e]));
  const known = new Set(entries.map(e => e.n));
  return entries.filter(e => e.event !== "result" || !known.has(e.of)).reverse().map(e => {
    const result = e.event === "result" ? e.result : results.get(e.n)?.result ?? e.result ?? (e.by ? `by ${e.by}` : "");
    return { n: e.n, time: new Date(e.time).toLocaleString(), who: e.account && e.account !== e.user ? e.user === "the bridge token" ? e.account : `${e.account} (bridge login ${e.user})` : e.user, role: e.role || "", program: [e.program, e.id && `#${e.id}`, e.host && `on ${e.host}`].filter(Boolean).join(" "),
      event: e.event === "result" ? `result of ${e.of}` : NAMES[e.event] || e.event, what: plain(e.what), result: result || "",
      bad: /refused|not confirmed/.test(e.event) || /^(failed|refused)/.test(result || "") };
  });
}

function page(found, key) {
  const body = rows(found.entries).map(r => `<tr><td class="muted">${r.n}</td><td>${escape(r.time)}</td><td><b>${escape(r.who)}</b> <span class="muted">${escape(r.role)}</span></td>
    <td>${escape(r.event)}</td><td class="text">${escape(r.what.length > 600 ? `${r.what.slice(0, 600)}\u2026` : r.what)}</td><td class="text ${r.bad ? "bad" : ""}">${escape(r.result)}</td>
    <td class="muted">${escape(r.program)}</td></tr>`).join("");
  const state = found.problems.length ? `<h2 class="bad">\u2717 The log was changed on the TIA PC</h2><ul>${found.problems.slice(0, 20).map(p => `<li>${escape(p)}</li>`).join("")}</ul>`
    : `<h2 class="good">\u2713 The log is intact <span class="muted">checked from entry ${Number(found.since) || 0} on: nothing seen here since then was changed or removed</span></h2>`;
  return shell(key, "", `${state}<div class="bar"><button id="again">Refresh</button></div>
<table><tr><th>#</th><th>When</th><th>Who</th><th></th><th>What</th><th>Result</th><th>Program</th></tr>${body}</table>
<style>td { vertical-align: top; } td.text { white-space: pre-wrap; overflow-wrap: anywhere; }</style>
<script nonce="${key}">const host = acquireVsCodeApi(); document.getElementById("again").onclick = () => host.postMessage({ again: true });</script>`);
}

// load: async () => {entries, problems, since}
async function open(load) {
  const found = await load();
  if (!panel) {
    panel = vscode.window.createWebviewPanel("tiaScl.activity", "Bridge activity", vscode.ViewColumn.Active, { enableScripts: true });
    panel.onDidDispose(() => { panel = undefined; });
    panel.webview.onDidReceiveMessage(() => vscode.commands.executeCommand("tiaScl.bridgeActivity"));
  } else panel.reveal();
  panel.webview.html = page(found, nonce());
  return found;
}

module.exports = { open, page, rows };
