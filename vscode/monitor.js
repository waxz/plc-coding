// The monitor: a watch table with trends, fed by one helper (python/plc_watch.py). The data source is a URL:
// softplc's OPC UA server, any OPC UA server, or bridge:<PLC address>. Changing it changes where the values
// come from; the watch list stays.
const vscode = require("vscode");
const readline = require("readline");

let panel, child;

const PAGE = nonce => `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-${nonce}';">
<style>
body { font-family: var(--vscode-font-family); color: var(--vscode-foreground); padding: 8px 16px; }
input, select, button { background: var(--vscode-input-background); color: var(--vscode-input-foreground);
  border: 1px solid var(--vscode-input-border, #8884); padding: 3px 6px; font: inherit; }
button { cursor: pointer; }
.bar { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; margin-bottom: 8px; }
#url, #name { flex: 1; min-width: 220px; }
#state { font-size: .9em; margin-bottom: 10px; }
.ok { color: var(--vscode-testing-iconPassed, #3a3); } .bad { color: var(--vscode-errorForeground, #c33); }
table { border-collapse: collapse; width: 100%; }
td, th { border-bottom: 1px solid var(--vscode-panel-border, #8884); padding: 4px 8px; text-align: left; }
td.value { font-family: var(--vscode-editor-font-family); min-width: 90px; }
td input[type=text] { width: 90px; }
.trend { margin-top: 12px; } .trend div { font-size: .85em; opacity: .8; }
canvas { width: 100%; height: 80px; display: block; border: 1px solid var(--vscode-panel-border, #8884); }
</style></head><body>
<div class="bar"><select id="preset"></select><input id="url" spellcheck="false"><button id="connect">Connect</button></div>
<div id="state">connecting…</div>
<div class="bar"><input id="name" list="names" placeholder='variable, for example "Cmd"."start"' spellcheck="false">
<datalist id="names"></datalist><button id="add">Add</button><button id="all">Add all</button></div>
<table><thead><tr><th>Trend</th><th>Variable</th><th>Value</th><th>Modify</th><th></th></tr></thead><tbody id="rows"></tbody></table>
<div id="trends"></div>
<script nonce="${nonce}">
const host = acquireVsCodeApi(), $ = id => document.getElementById(id);
let list = [], trended = new Set(), names = [], writable = false, history = {}, presets = [];
const save = () => host.postMessage({ watch: list, trended: [...trended] });
const element = (tag, text) => { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; return e; };
function state(text, good) { $("state").textContent = text; $("state").className = good ? "ok" : "bad"; }

function table() {
  $("rows").replaceChildren(...list.map(name => {
    const row = element("tr"), tick = element("input"), value = element("td", "…"), modify = element("td");
    tick.type = "checkbox"; tick.checked = trended.has(name);
    tick.onchange = () => { tick.checked ? trended.add(name) : trended.delete(name); save(); charts(); };
    value.className = "value"; value.dataset.name = name;
    if (writable) {
      const field = element("input"); field.type = "text"; field.placeholder = "new value";
      field.onkeydown = e => { if (e.key === "Enter" && field.value.trim()) { host.postMessage({ write: { name, value: field.value.trim() } }); field.value = ""; } };
      modify.append(field);
    } else modify.textContent = "read only";
    const drop = element("button", "✕");
    drop.onclick = () => { list = list.filter(n => n !== name); trended.delete(name); save(); table(); charts(); };
    const cell = element("td"), last = element("td"); cell.append(tick); last.append(drop);
    row.append(cell, element("td", name), value, modify, last);
    return row;
  }));
}

function charts() {
  $("trends").replaceChildren(...list.filter(n => trended.has(n)).map(name => {
    const box = element("div"), canvas = element("canvas");
    box.className = "trend"; canvas.dataset.name = name;
    box.append(element("div", name), canvas);
    return box;
  }));
  paint();
}

function paint() {
  const color = getComputedStyle(document.body).color;
  for (const canvas of document.querySelectorAll("canvas")) {
    const points = history[canvas.dataset.name] || [];
    const w = canvas.width = canvas.clientWidth || 600, h = canvas.height = 80, g = canvas.getContext("2d");
    if (!points.length) continue;
    const end = points[points.length - 1][0], begin = end - 60;
    let low = Math.min(...points.map(p => p[1])), high = Math.max(...points.map(p => p[1]));
    if (low === high) { low -= 1; high += 1; }
    const x = t => (t - begin) / 60 * w, y = v => h - 6 - (v - low) / (high - low) * (h - 12);
    g.strokeStyle = g.fillStyle = color; g.font = "10px sans-serif";
    g.beginPath();
    points.forEach(([t, v], n) => n ? (g.lineTo(x(t), y(points[n - 1][1])), g.lineTo(x(t), y(v))) : g.moveTo(x(t), y(v)));
    g.stroke();
    g.fillText(String(high), 2, 10); g.fillText(String(low), 2, h - 2); g.fillText("last 60 s", w - 48, h - 2);
  }
}

function add(name) {
  if (name && !list.includes(name)) list.push(name);
}
$("add").onclick = () => { add($("name").value.trim()); $("name").value = ""; save(); table(); };
$("name").onkeydown = e => { if (e.key === "Enter") $("add").onclick(); };
$("all").onclick = () => { names.slice(0, 100).forEach(add); save(); table(); };
const connect = () => { history = {}; charts(); state("connecting…", true); host.postMessage({ source: $("url").value.trim() }); };
$("connect").onclick = connect;
$("url").onkeydown = e => { if (e.key === "Enter") connect(); };
$("preset").onchange = () => { if ($("preset").value) { $("url").value = $("preset").value; connect(); } };

addEventListener("message", ({ data: m }) => {
  if (m.setup) {
    ({ watch: list, presets } = m.setup); trended = new Set(m.setup.trended); $("url").value = m.setup.url;
    $("preset").replaceChildren(...[["", "data source…"], ...presets.map(p => [p.url, p.label])].map(([v, t]) => Object.assign(element("option", t), { value: v })));
    table(); charts();
  }
  if (m.names) { names = m.names; $("names").replaceChildren(...names.map(n => Object.assign(element("option"), { value: n }))); }
  if (m.source) { writable = m.source.writable; state("connected: " + m.source.what, true); table(); }
  if (m.error) state(m.error, false);
  if (m.values) {
    if ($("state").className === "bad" && !m.error) $("state").className = "ok";
    for (const cell of document.querySelectorAll("td.value")) {
      const name = cell.dataset.name;
      cell.textContent = name in m.values ? String(m.values[name]) : m.errors[name] ? "?" : cell.textContent;
      cell.title = m.errors[name] || "";
    }
    for (const [name, value] of Object.entries(m.values)) {
      if (typeof value !== "number" && typeof value !== "boolean") continue;
      const points = history[name] ||= [];
      points.push([m.t, Number(value)]);
      while (points.length && points[0][0] < m.t - 60) points.shift();
    }
    paint();
  }
});
host.postMessage({ ready: true });
</script></body></html>`;

// deps: {start(args) -> child process, output, memory: the workspace's state, root: () => folder,
//        softplcUrl: () => url, plc: () => the target PLC's address or "", bridgeUrl: () => url}
function open(context, deps) {
  if (panel) return panel.reveal();
  panel = vscode.window.createWebviewPanel("tiaScl.monitor", "Monitor", vscode.ViewColumn.Active,
    { enableScripts: true, retainContextWhenHidden: true });
  const source = () => deps.memory.get("monitorSource") || deps.softplcUrl();
  const watched = () => deps.memory.get("monitorWatch") || [];
  const stop = () => {
    const old = child;
    child = undefined;
    if (old) { try { old.stdin.end(); old.kill(); } catch { } }
  };
  const start = () => {
    stop();
    const root = deps.root();
    const run = child = deps.start(["watch", "--source", source(), ...(root ? ["--root", root] : [])]);
    readline.createInterface({ input: run.stdout }).on("line", line => {
      if (child !== run) return;  // a source left behind has nothing to say
      try { panel?.webview.postMessage(JSON.parse(line)); } catch { deps.output.appendLine(line); }
    });
    run.stderr.on("data", data => deps.output.append(String(data)));
    run.on("error", error => panel?.webview.postMessage({ error: error.message }));
    run.on("exit", code => { if (child === run && code) panel?.webview.postMessage({ error: `the monitor's helper ended (${code}): see the TIA SCL output` }); });
    run.stdin.on("error", () => { });
    run.stdin.write(JSON.stringify({ watch: watched() }) + "\n");
  };
  panel.webview.onDidReceiveMessage(async message => {
    if (message.ready) {
      const plc = deps.plc();
      const presets = [{ label: "softplc (this machine)", url: deps.softplcUrl() },
        ...(plc && deps.bridgeUrl() ? [{ label: `PLC ${plc} through the bridge`, url: `bridge:${plc}` }] : []),
        ...(plc ? [{ label: `PLC ${plc} directly (OPC UA)`, url: `opc.tcp://${plc}:4840` }] : [])];
      panel.webview.postMessage({ setup: { url: source(), watch: watched(), trended: deps.memory.get("monitorTrended") || [], presets } });
      start();
    } else if (message.source) {
      await deps.memory.update("monitorSource", message.source);
      start();
    } else if (message.watch) {
      await deps.memory.update("monitorWatch", message.watch);
      await deps.memory.update("monitorTrended", message.trended);
      child?.stdin.write(JSON.stringify({ watch: message.watch }) + "\n");
    } else if (message.write) {
      child?.stdin.write(JSON.stringify({ write: message.write }) + "\n");
    }
  });
  panel.onDidDispose(() => { panel = undefined; stop(); });
  context.subscriptions.push({ dispose: stop });
  panel.webview.html = PAGE(require("crypto").randomBytes(16).toString("base64"));
}

module.exports = { open, PAGE };
