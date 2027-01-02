"use strict";
// The project viewer: the web UI (python/webmon) and its server, in an editor tab.
const vscode = require("vscode");
const jobs = require("./jobs");

let panel, server, address, wanted, url;

const root = () => require("./project").folder() || "";
const token = require("crypto").randomBytes(24).toString("hex");  // only we may give the server jobs

// tia-source/<PLC>/watch of the open folder, or tia-source/watch when no one PLC is meant
function watchFolder() {
  const folder = root();
  if (!folder) return "";
  const path = require("path");
  const plc = require("./commissioning").plc(folder);
  return plc ? path.join(folder, plc.sources, plc.name, "watch") : path.join(folder, require("./project").read(folder).sourceFolder, "watch");
}

function stop() {
  server?.stdin.end();  // the server closes TIA Portal and leaves when its input closes
  server = address = url = undefined;
}

// Starts the server once; resolves with the address it printed. start(args, env) runs the Python bridge.
function serve(start, output) {
  return address ||= new Promise((resolve, reject) => {
    const child = server = start(["web"], { TIA_JOB_TOKEN: token, TIA_ROOT: root(),  // the root: whose files must be pushed
      TIA_WATCH_DIR: watchFolder() });  // watch lists go into the folder, under version control
    let said = "";
    const listen = data => {
      said = (said + data).slice(-4000);
      output.append(String(data));
      const found = /Monitor on (http:\/\/127\.0\.0\.1:\d+\/)/.exec(said)?.[1];
      if (found) resolve(url = found);
    };
    const gone = why => { if (server === child) server = address = url = undefined; reject(new Error(why)); };
    child.stdout.on("data", listen);
    child.stderr.on("data", listen);
    child.on("error", error => gone(error.message));
    child.on("exit", code => gone(`the TIA server stopped (${code}): ${said.trim().split("\n").pop()}`));
  });
}

async function api(path, body, headers) {
  const response = await fetch(new URL(path, url), body === undefined ? {}
    : { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) });
  const reply = await response.json();
  if (!response.ok) throw new Error(reply.error || response.statusText);
  return reply;
}

// This window's TIA jobs, newest first, for the Jobs panel (jobspanel.js):
// {n, args, row: the button it belongs to, state: "run" | "ok" | "bad" | "stopped", log: [{at, text}], began, ended, error, stopping, late}
const ran = [], KEEP = 40;
let count = 0;
const heard = new Set();
const changed = () => { for (const run of heard) run(); };
const STOPPED = "stopped at your request, before this step changed the TIA project or a PLC";

// A TIA job of the extension, run by the server so that it shares the viewer's TIA Portal.
async function job(start, output, args, report) {
  const parent = jobs.current(), entry = { n: ++count, args, row: parent?.row, state: "run", log: [], began: Date.now() };
  ran.unshift(entry);
  ran.splice(KEEP);
  changed();
  const halt = () => { if (parent?.stopping || entry.stopping) { entry.stopped = true; throw new Error(STOPPED); } };
  try {
    halt();
    await serve(start, output);
    halt();
    const { id } = await api("api/job", { args }, { "X-Job-Token": token });
    entry.id = id;
    if (entry.stopping) await askStop(entry);  // pressed while it was being sent
    for (;;) {
      const now = await api(`api/job?id=${id}`), known = entry.log.length;
      for (const text of now.log.slice(known)) { entry.log.push({ at: Date.now(), text }); output.appendLine(text); report(text); }
      if (now.log.length > known) changed();
      if (now.done) {
        entry.stopped = now.stopped;
        if (now.error) throw new Error(now.error);
        entry.state = "ok";
        return now.result;
      }
      await new Promise(r => setTimeout(r, 300));
    }
  } catch (error) {
    Object.assign(entry, { state: entry.stopped ? "stopped" : "bad", error: error.message });
    throw error;
  } finally {
    entry.ended = Date.now();
    changed();
  }
}

// It ends before its next request to TIA Portal. Once it saves the project or loads a PLC it goes on to its end ("late").
async function askStop(entry) {
  entry.late = !(await api("api/job/stop", { id: entry.id }, { "X-Job-Token": token })).stopping;
  if (entry.late) entry.stopping = false;
  changed();
}
async function stopJob(n) {
  const entry = ran.find(e => e.n === n && e.state === "run");
  if (!entry) return;
  entry.stopping = true;
  changed();
  if (entry.id !== undefined) await askStop(entry);
}

// Closes TIA Portal, so that the project can be opened elsewhere.
async function release() {
  if (url) await api("api/release", {});
}

// Makes a running viewer show this project, loading it again if "again" says it changed.
async function reload(projectFile, again = true) {
  if (!url || !projectFile) return;
  try {
    const now = await api("api/project");
    if (now.state === "loading" || (!again && now.path.toLowerCase() === projectFile.toLowerCase())) return;
    await api("api/load", { path: projectFile });
  } catch { /* the viewer says what went wrong */ }
}

// The frame shows the web UI; a message from the extension turns it to one of its pages,
// and what the page says to its host goes to the extension.
const page = (url, to, nonce, ip) => `<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; frame-src ${url}; style-src 'unsafe-inline'; script-src 'nonce-${nonce}';">
<style>html, body, iframe { margin: 0; padding: 0; width: 100%; height: 100vh; border: 0; overflow: hidden; background: #fff; }</style>
</head><body><iframe src="${url}?host=vscode&ip=${encodeURIComponent(ip || "")}${to ? "#" + to : ""}" allow="clipboard-read; clipboard-write"></iframe>
<script nonce="${nonce}">
const host = acquireVsCodeApi(), frame = document.querySelector("iframe");
addEventListener("message", e => {
  if (e.source === frame.contentWindow) { if (e.data?.tia) host.postMessage(e.data.tia); }
  else if (e.data?.open || e.data?.host) frame.contentWindow.postMessage({ page: e.data.open, host: e.data.host }, "${new URL(url).origin}");
});
</script></body></html>`;

// "to": "tags", "watch", "trends" or "monitor" to open the viewer at that page.
// The extension's settings, for a viewer that is open.
const tell = settings => panel?.webview.postMessage({ host: settings });

async function open(context, start, projectFile, output, to, said, ip) {
  wanted = to;
  if (panel) {
    panel.reveal();
    if (to) panel.webview.postMessage({ open: to });
    return address;
  }
  panel = vscode.window.createWebviewPanel("tiaScl.viewer", "TIA Project", vscode.ViewColumn.Active,
    { enableScripts: true, retainContextWhenHidden: true });
  panel.onDidDispose(() => { panel = undefined; }, null, context.subscriptions);
  panel.webview.html = "<p>Starting the project viewer…</p>";
  const shown = panel;
  shown.webview.onDidReceiveMessage(said, null, context.subscriptions);
  try {
    await serve(start, output);
    await reload(projectFile, false);
    const nonce = require("crypto").randomBytes(16).toString("base64");
    shown.webview.html = page(url, wanted, nonce, ip);
    return url;
  } catch (error) {
    shown.dispose();
    throw error;
  }
}

module.exports = { ran, stopJob, onDidChange: listener => { heard.add(listener); return { dispose: () => heard.delete(listener) }; }, open, job, release, reload, tell, stop };
