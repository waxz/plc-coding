"use strict";
// The PLC's settings in the TIA project as a page: the switches most needed on top with what they mean, the S7
// connections, and every other setting TIA lists, with a search. Changes are collected, then saved in one go.
const vscode = require("vscode");
const { shell, escape, nonce } = require("./compare");

const PUTGET = "ProtectionEnablePutGetCommunication", OPCUA = "OpcUaServer", LICENCE = "OpcUaPurchasedLicense";
const ACCESS = {
  [PUTGET]: ["PUT/GET access by others", "Anyone who reaches the PLC on the network can read and write its data over S7, without a login. Needed to monitor absolute addresses over S7, and by partners that use PUT and GET on this PLC."],
  [OPCUA]: ["OPC UA server", "Symbolic access for the watch table, the monitor and tests. Guest access, unsecured. The smallest runtime licence is chosen with it when none is."],
};
// the ones looked for most, by the start of their names; what a CPU does not have is not shown
const COMMON = /^(SystemMemory|ClockMemory|Web|Cycl|MaximumCycle|MinimumCycle|Startup|TimeOfDay|TimeZone|TimeSync|Daylight|Snmp)/i;

const keyOf = s => `${s.item}\u0000${s.name}`;
const on = value => /^(true|1)$/i.test(value);
const words = name => name.replace(/([a-z\d])([A-Z])/g, "$1 $2").replace(/([A-Z]+)([A-Z][a-z])/g, "$1 $2");
const isIp = text => /^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$/.test(text.trim());
const isId = text => /^((W#)?16#)?(?!0+$)[0-9A-F]{1,3}$/i.test(text.trim());
const plainId = text => text.trim().replace(/^.*#/, "").toUpperCase().replace(/^0+/, "");

// What the page asks for, checked against what was read: {changes: [[item, name, value]], links: [[partner, id]], lines: [text]}
function requested(read, message) {
  const known = new Map(read.settings.map(s => [keyOf(s), s])), changes = [], lines = [];
  for (const { item, name, value } of message.changes || []) {
    const setting = known.get(keyOf({ item, name }));
    if (!setting?.writable || typeof value !== "string") throw new Error(`${item}.${name} is not a setting that can be changed`);
    if (setting.value === value) continue;
    changes.push([item, name, value]);
    lines.push(`${ACCESS[name]?.[0] || `${item}: ${words(name)}`}: ${setting.value || "(empty)"} \u2192 ${value || "(empty)"}`);
  }
  // the hardware does not compile with the server on and no licence chosen
  const licence = read.settings.find(s => s.name === LICENCE && s.writable);
  if (changes.some(([, name, value]) => name === OPCUA && on(value)) && licence?.value === "0" && !changes.some(c => c[1] === LICENCE)) {
    changes.push([licence.item, LICENCE, "1"]);
    lines.push("OPC UA runtime licence: none \u2192 SIMATIC OPC UA S7-1500 small");
  }
  const links = (message.links || []).map(({ partner, id }) => {
    if (!isIp(String(partner)) || !isId(String(id))) throw new Error("an S7 connection needs an IPv4 address and a hexadecimal ID, 1 to FFF");
    lines.push(`New S7 connection to ${partner.trim()}, ID W#16#${plainId(id)}`);
    return [partner.trim(), plainId(id)];
  });
  if (links.length && read.subnet === null) lines.push(`The PLC's network interface is in no subnet, which an S7 connection needs: it gets one of its own, PN/IE_${read.plc}. Its IP address stays.`);
  return { changes, links, lines };
}

function control(s) {
  const data = `data-item="${escape(s.item)}" data-name="${escape(s.name)}" data-was="${escape(s.value)}"`;
  return s.boolean ? `<input type="checkbox" role="switch" aria-label="${escape(words(s.name))}" ${data} ${on(s.value) ? "checked" : ""}>`
    : `<input type="text" aria-label="${escape(words(s.name))}" ${data} value="${escape(s.value)}">`;
}
const line = s => `<tr class="set" data-find="${escape(`${s.item} ${s.name} ${words(s.name)}`.toLowerCase())}"><td>${escape(words(s.name))}</td><td class="muted">${escape(s.item)}</td><td>${control(s)}</td></tr>`;

// view: {project, read: {plc, settings, connections, note}, saved, error, busy}
function page(view, key) {
  const { read, saved, error, busy } = view;
  const head = `<h2><b>PLC settings</b> ${read ? escape(read.plc) : ""} <span class="muted">${escape(view.project || "")}</span></h2>
<div class="muted">These are the settings in the TIA project, not in the running PLC. The PLC gets them with a hardware download.</div>`;
  const told = error ? `<div class="card wrong"><b>\u2717 Nothing was read</b><p>${escape(error)}</p></div>`
    : saved ? `<div class="card fine"><b>\u2713 Saved in the TIA project</b><p>The hardware compiles. The PLC uses the new settings after a hardware download, which asks first.</p><button class="primary" data-act="download">Download hardware now\u2026</button></div>` : "";
  if (!read) return shell(key, "", `${head}${told || `<p>${busy ? "Reading the settings from TIA Portal\u2026" : ""}</p>`}
${busy ? "" : `<button class="primary" data-act="read">Read the settings</button>`}
<script nonce="${key}">const host = acquireVsCodeApi(); for (const b of document.querySelectorAll("button")) b.onclick = () => host.postMessage({ act: b.dataset.act });</script>`);
  const writable = read.settings.filter(s => s.writable);
  const access = Object.entries(ACCESS).map(([name, [title, hint]]) => {
    const s = writable.find(one => one.name === name);
    return s ? `<label class="switch">${control(s)}<span><b>${title}</b><br><span class="muted">${hint}</span></span></label>`
      : `<div class="switch muted"><span><b>${title}</b><br>This PLC has no such setting.</span></div>`;
  }).join("");
  const rest = writable.filter(s => !ACCESS[s.name]), common = rest.filter(s => COMMON.test(s.name)), other = rest.filter(s => !COMMON.test(s.name));
  const links = read.connections;
  const rows = (links || []).map(c => `<tr><td>W#16#${escape(plainId(String(c.id || "")))}</td><td>${escape(c.partner || "")}</td><td>${escape(c.name || "")}</td><td>${c.valid === false ? '<span class="bad">incomplete</span>' : ""}</td></tr>`).join("");
  return shell(key, "", `${head}${told}
<div class="card"><h2><b>Access to this PLC</b></h2>${access}</div>
<div class="card"><h2><b>S7 connections</b></h2>
<div class="muted">For PUT and GET in this PLC's own program. The ID is the one at ID of the instructions.</div>
${links ? `<table id="links"><tr><th>ID</th><th>Partner</th><th>Name</th><th></th></tr>${rows}</table>${rows ? "" : '<p class="muted" id="none">No S7 connection yet.</p>'}
<div class="bar"><label>Partner IP address <input type="text" id="partner" placeholder="192.168.0.10"></label><label>ID W#16# <input type="text" id="id" size="5" value="100"></label><button id="add">Add</button><span class="bad" id="why" role="alert"></span></div>`
    : `<p class="warned">${escape(read.note || "The connections could not be read.")}</p>`}</div>
${common.length ? `<div class="card"><h2><b>Common</b></h2><table>${common.map(line).join("")}</table></div>` : ""}
<details class="card" id="all"><summary><b>All other settings</b> <span class="muted">(${other.length})</span></summary>
<div class="bar"><input type="search" id="find" placeholder="Search by name or module" aria-label="Search settings"><span class="muted" id="count"></span></div>
<table>${other.map(line).join("")}</table></details>
<div id="foot"><span id="sum">No changes</span><button data-act="save" class="primary" disabled>Save to the TIA project\u2026</button><button id="undo" disabled>Undo changes</button><button data-act="read">Read again</button></div>
<style>
body { padding-bottom: 60px; } input { background: var(--vscode-input-background); color: var(--vscode-input-foreground); border: 1px solid var(--vscode-input-border, var(--vscode-panel-border)); padding: 4px; }
input[type=checkbox] { width: 16px; height: 16px; flex: none; accent-color: var(--vscode-button-background); }
.switch { display: flex; gap: 10px; align-items: flex-start; margin: 10px 0; } #find { width: 280px; } summary { cursor: pointer; padding: 6px 0; }
input.changed { outline: 2px solid var(--vscode-charts-orange); } tr.new td { color: var(--vscode-charts-orange); }
#foot { position: fixed; left: 0; right: 0; bottom: 0; display: flex; gap: 8px; align-items: center; padding: 10px 12px; background: var(--vscode-editor-background); border-top: 1px solid var(--vscode-panel-border); }
#sum { margin-right: auto; } .warned { color: var(--vscode-charts-orange); }
</style>
<script nonce="${key}">
const host = acquireVsCodeApi(), $ = id => document.getElementById(id), inputs = [...document.querySelectorAll("input[data-name]")];
const known = new Set(${JSON.stringify((links || []).map(c => plainId(String(c.id || "")))).replace(/</g, "\\u003c")});
let links = [];
const yes = text => /^(true|1)$/i.test(text);
const changed = i => i.type === "checkbox" ? i.checked !== yes(i.dataset.was) : i.value !== i.dataset.was;
const valueOf = i => i.type === "checkbox" ? i.checked ? "True" : "False" : i.value;
const save = document.querySelector("[data-act=save]");
function count() {
  let n = links.length;
  for (const i of inputs) { const c = changed(i); i.classList.toggle("changed", c); n += c; }
  $("sum").textContent = n ? n + (n > 1 ? " changes" : " change") + " not saved yet" : "No changes";
  save.disabled = $("undo").disabled = !n;
}
for (const i of inputs) i.oninput = count;
function addLink() {
  const partner = $("partner").value.trim(), id = $("id").value.trim().replace(/^.*#/, "").toUpperCase().replace(/^0+/, "");
  const why = !/^(25[0-5]|2[0-4]\\d|1?\\d?\\d)(\\.(25[0-5]|2[0-4]\\d|1?\\d?\\d)){3}$/.test(partner) ? "Enter an IPv4 address."
    : !/^[0-9A-F]{1,3}$/.test(id) ? "The ID is hexadecimal, 1 to FFF." : known.has(id) || links.some(l => l.id === id) ? "This ID is used already." : "";
  $("why").textContent = why;
  if (why) return false;
  links.push({ partner, id });
  const row = $("links").insertRow(); row.className = "new";
  for (const text of ["W#16#" + id, partner, "new"]) row.insertCell().textContent = text;
  const drop = document.createElement("button"); drop.textContent = "Remove";
  drop.onclick = () => { links = links.filter(l => l.id !== id); row.remove(); count(); };
  row.insertCell().append(drop);
  $("partner").value = ""; $("none")?.remove(); count();
  return true;
}
if ($("add")) $("add").onclick = addLink;
$("undo").onclick = () => {
  for (const i of inputs) if (i.type === "checkbox") i.checked = yes(i.dataset.was); else i.value = i.dataset.was;
  for (const row of document.querySelectorAll("tr.new")) row.remove();
  links = []; count();
};
$("find").oninput = () => {
  const wanted = $("find").value.trim().toLowerCase().split(/\\s+/), rows = [...document.querySelectorAll("#all tr.set")];
  let n = 0;
  for (const row of rows) { row.hidden = !wanted.every(w => row.dataset.find.includes(w)); n += !row.hidden; }
  $("count").textContent = n + " shown";
};
const buttons = () => document.querySelectorAll("button, input");
for (const b of document.querySelectorAll("button[data-act]")) b.onclick = () => {
  if (b.dataset.act === "save" && $("partner")?.value.trim() && !addLink()) return;  // typed, but Add not pressed
  host.postMessage({ act: b.dataset.act, links, changes: inputs.filter(changed).map(i => ({ item: i.dataset.item, name: i.dataset.name, value: valueOf(i) })) });
};
addEventListener("message", ({ data }) => { if ("busy" in data) { for (const b of buttons()) b.disabled = data.busy; if (data.busy) $("sum").textContent = data.busy; else count(); } });
</script>`);
}

let panel, state;

const draw = () => { if (panel) panel.webview.html = page(state, nonce()); };

// deps: {project(), own() => the folder's name for the chosen PLC, read(project) => result, save(project, plc, changes, links) => result, download()}
async function load(deps, ask) {
  const held = state;
  Object.assign(held, { busy: true, read: undefined, saved: false, error: undefined });
  draw();
  try {
    held.file = (ask && held.file) || await deps.project();
    held.project = held.file ? held.file.split(/[\\/]/).pop() : "";
    held.read = held.file ? await deps.read(held.file) : undefined;
    held.own = deps.own();
  } catch (error) { held.error = error.message; throw error; }
  finally { held.busy = false; if (state === held) draw(); }
  return held.read;
}

async function act(deps, message) {
  const held = state;
  if (message.act === "download") return deps.download(held.own);
  if (message.act === "read") {
    if ((message.changes?.length || message.links?.length) && await vscode.window.showWarningMessage("Read the settings again and drop your changes?", { modal: true }, "Read again") !== "Read again") return;
    return load(deps, true);
  }
  if (message.act !== "save" || held.busy) return;
  const { changes, links, lines } = requested(held.read, message);
  if (!changes.length && !links.length) return;
  const open = changes.some(([, name, value]) => name === PUTGET && on(value));
  const go = "Save to the TIA project";
  if (await vscode.window.showWarningMessage(`Save ${lines.length} change${lines.length > 1 ? "s" : ""} to ${held.read.plc} in ${held.project}?`, { modal: true, detail: lines.slice(0, 20).join("\n")
    + (lines.length > 20 ? `\n\u2026 and ${lines.length - 20} more` : "")
    + (open ? "\n\nWith PUT/GET on, anyone who reaches the PLC can read and write its data without a login." : "")
    + "\n\nThe project is saved (after a backup) only if the hardware then compiles; nothing is downloaded." }, go) !== go) return;
  held.busy = true;
  panel?.webview.postMessage({ busy: "Saving: backup, changes, hardware compile\u2026" });
  let failed;
  try {
    const result = await deps.save(held.file, held.read.plc, changes, links);
    if (result.saved) {
      Object.assign(held, { read: result.now, saved: true, error: undefined });
      if (state === held) draw();
      return result;
    }
    failed = `The hardware does not compile (${result.errors} error${result.errors === 1 ? "" : "s"}), so the project stays as it was. `
      + (result.findings || []).filter(f => f.severity === "error").map(f => f.message).join("; ").slice(0, 600);
  } catch (error) { failed = error.message; }
  finally { held.busy = false; }
  panel?.webview.postMessage({ busy: false });  // what was typed stays, to be corrected
  vscode.window.showErrorMessage(`Not saved: ${failed.slice(0, 400)}`);
  return { failed };
}

function show(context, deps, on = run => run()) {
  if (!panel) {
    panel = vscode.window.createWebviewPanel("tiaScl.settings", "PLC Settings", vscode.ViewColumn.Active, { enableScripts: true, retainContextWhenHidden: true });
    panel.onDidDispose(() => { panel = state = undefined; }, null, context.subscriptions);
    panel.webview.onDidReceiveMessage(message => on(() => act(deps, message)), null, context.subscriptions);
  } else if (state?.busy) return panel.reveal();
  panel.reveal();
  state = {};
  return load(deps);
}

module.exports = { show, page, requested };
