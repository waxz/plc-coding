"use strict";
// The accessible devices of a network interface, as a page: choose the interface, scan, connect.
const vscode = require("vscode");
const { shell, escape, nonce } = require("./compare");

let panel, handle;

// {interfaces, selected, devices, target, busy, error}
function page(view, key) {
  const { interfaces, selected, devices, target, busy, error } = view;
  const options = interfaces.map((a, i) => `<option value="${i}" ${i === selected ? "selected" : ""}>${escape(a.name)} \u2014 ${escape(a.description)} (${escape(a.addresses.join(", "))})</option>`);
  const rows = (devices || []).map((d, i) => {
    const usable = d.ip && d.ip !== "0.0.0.0", current = usable && d.ip === target;
    return `<tr><td><b>${escape(d.name || "(no name)")}</b></td><td>${escape(d.type || "unknown")}</td><td>${escape(d.ip || "no IP address")}</td>
      <td class="muted">${escape(d.mac)}</td><td>${current ? '<span class="good">\u2713 connected</span>'
        : `<button data-device="${i}" ${usable ? "" : "disabled"}>Connect</button>`}</td></tr>`;
  });
  const said = error ? escape(error) : busy ? "Scanning\u2026" : !devices ? "" : devices.length
    ? `${devices.length} device${devices.length > 1 ? "s" : ""} answered. Nothing is connected until you choose one.`
    : "No PROFINET device answered on this interface.";
  return shell(key, "", `<h2><b>Accessible devices</b></h2>
<div class="bar">
  <label>Interface <select id="adapter" ${busy ? "disabled" : ""}>${options.join("")}</select></label>
  <button id="scan" class="primary" ${busy ? "disabled" : ""}>Scan</button>
</div>
<div class="${error ? "bad" : "muted"}">${said}</div>
${rows.length ? `<table><tr><th>Name</th><th>Type</th><th>IP address</th><th>MAC address</th><th></th></tr>${rows.join("")}</table>` : ""}
<style>select { background: var(--vscode-dropdown-background); color: var(--vscode-dropdown-foreground); border: 1px solid var(--vscode-dropdown-border); padding: 4px; }</style>
<script nonce="${key}">
const host = acquireVsCodeApi(), list = document.getElementById("adapter");
document.getElementById("scan").onclick = () => host.postMessage({ scan: Number(list.value) });
list.onchange = () => host.postMessage({ scan: Number(list.value) });
for (const b of document.querySelectorAll("button[data-device]")) b.onclick = () => host.postMessage({ connect: Number(b.dataset.device) });
</script>`);
}

// on(message) is told what was pressed
function show(context, view, on) {
  handle = on;
  if (!panel) {
    panel = vscode.window.createWebviewPanel("tiaScl.scan", "TIA Devices", vscode.ViewColumn.Active, { enableScripts: true });
    panel.onDidDispose(() => { panel = undefined; }, null, context.subscriptions);
    panel.webview.onDidReceiveMessage(message => handle(message), null, context.subscriptions);
  }
  panel.webview.html = page(view, nonce());
  panel.reveal();
}

module.exports = { show, page };
