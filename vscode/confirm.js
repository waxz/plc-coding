"use strict";
// A request of the bridge that waits for a person, as a page: what will be done, exactly, with Allow and Deny. A page and
// not a dialog, because it must close by itself when the request is answered at the TIA PC, and a dialog cannot.
const vscode = require("vscode");
const { shell, escape, nonce } = require("./compare");

const open = new Map();  // request id -> its panel

const FREED = { "opcua-auto": "OPC UA", "s7-auto": "S7" };  // writes that are to go without a confirmation each
const titleOf = request => FREED[request.action] ? `Stop confirming ${FREED[request.action]} writes to ${request.target}?`
  : `${verbOf(request)} the ${request.target || "real PLC"} at ${request.address || ""}?`;
const verbOf = request => request.action === "download" ? "Download to" : request.action === "scan" ? "Scan"
  : FREED[request.action] ? `Free ${FREED[request.action]} writes to` : "Write to";

function page(approval, key) {
  const request = approval.request || {};
  return shell(key, "", `<div class="card ask"><h2><b>${escape(titleOf(request))}</b></h2>
<pre>${escape(request.command || JSON.stringify(request, null, 1))}</pre>
${approval.needs_code ? `<p><label>Code from the authenticator app on your phone <input id="code" inputmode="numeric" maxlength="6" autocomplete="off" spellcheck="false"></label></p>` : ""}
<p id="wrong" class="bad" role="alert"></p>
<div class="bar"><button id="deny" autofocus>Deny</button><button id="allow" class="primary">Allow</button>
${request.action === "write" ? `<button id="session">Allow writes for 10 minutes</button>` : ""}</div>
<p class="muted">The same question is on the TIA PC's screen. The first answer counts, and the other window closes. Without an answer nothing is done.</p></div>
<style>pre { white-space: pre-wrap; } #code { background: var(--vscode-input-background); color: var(--vscode-input-foreground); border: 1px solid var(--vscode-input-border, #8886); padding: 4px 8px; width: 90px; letter-spacing: 3px; }</style>
<script nonce="${key}">
const host = acquireVsCodeApi(), byId = id => document.getElementById(id), buttons = [...document.querySelectorAll("button")];
const lock = on => buttons.forEach(b => { b.disabled = on; });
const answer = (allow, scope) => {
  const code = byId("code")?.value.trim();
  if (allow && byId("code") && !/^\\d{6}$/.test(code)) { byId("wrong").textContent = "Type the 6 digits first."; return byId("code").focus(); }
  lock(true); byId("wrong").textContent = ""; host.postMessage({ allow, scope, code });
};
byId("deny").onclick = () => answer(false); byId("allow").onclick = () => answer(true, "once");
if (byId("session")) byId("session").onclick = () => answer(true, "session");
addEventListener("message", event => { lock(false); byId("wrong").textContent = event.data.wrong; });
byId("deny").focus();
</script>`);
}

// answer: ({id, allow, scope, code}) => sends it. Closing the page answers nothing: the request goes on waiting.
function show(approval, answer) {
  const there = open.get(approval.id);
  if (there) return there.reveal();
  const panel = vscode.window.createWebviewPanel("tiaScl.confirm", "Confirm", vscode.ViewColumn.Active, { enableScripts: true, retainContextWhenHidden: true });
  open.set(approval.id, panel);
  panel.iconPath = new vscode.ThemeIcon("shield");
  panel.webview.onDidReceiveMessage(({ allow, scope, code }) => answer({ id: approval.id, allow: allow === true, ...(allow ? { scope, code } : {}) }));
  panel.onDidDispose(() => open.delete(approval.id));
  panel.webview.html = page(approval, nonce());
}
const close = id => open.get(id)?.dispose();
const wrong = (id, text) => open.get(id)?.webview.postMessage({ wrong: text });

module.exports = { show, close, wrong, page, verbOf, isOpen: id => open.has(id) };
