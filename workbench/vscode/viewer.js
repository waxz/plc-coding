"use strict";
// The project viewer: the web UI (python/webmon) and its server, in an editor tab.
const vscode = require("vscode");

let panel, server, address, wanted, url;

const root = () => require("vscode").workspace.workspaceFolders?.[0]?.uri.fsPath || "";
const token = require("crypto").randomBytes(24).toString("hex");  // only we may give the server jobs

// tia-source/<PLC>/watch of the open folder (one PLC per folder: named in tia-project.json), or "" for none
function watchFolder() {
  const folder = root();
  if (!folder) return "";
  const fs = require("fs"), path = require("path");
  let plc = "";
  try { plc = JSON.parse(fs.readFileSync(path.join(folder, "tia-project.json"), "utf8")).plc?.name || ""; } catch { }
  return plc ? path.join(folder, "tia-source", plc, "watch") : path.join(folder, "tia-source", "watch");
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

// A TIA job of the extension, run by the server so that it shares the viewer's TIA Portal.
async function job(start, output, args, report) {
  await serve(start, output);
  const { id } = await api("api/job", { args }, { "X-Job-Token": token });
  for (let shown = 0; ;) {
    const now = await api(`api/job?id=${id}`);
    for (; shown < now.log.length; shown++) { output.appendLine(now.log[shown]); report(now.log[shown]); }
    if (now.done) {
      if (now.error) throw new Error(now.error);
      return now.result;
    }
    await new Promise(r => setTimeout(r, 300));
  }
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

module.exports = { open, job, release, reload, tell, stop };
