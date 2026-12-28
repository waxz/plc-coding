// The monitor: watch tables and trends of one data source, fed by a helper (python/plc_watch.py). The source
// is a URL: an OPC UA server (softplc, a PLC, PLCSIM) or bridge:<PLC address>. What is watched and how is a
// config, kept with the workspace and saved to a .monitor.json file. The page: media/monitor-page.js.
const vscode = require("vscode");
const path = require("path");
const readline = require("readline");

let panel, child;

const PAGE = (nonce, uri, csp) => `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src ${csp} data: blob:; style-src ${csp} 'unsafe-inline'; script-src ${csp} 'nonce-${nonce}';">
<link rel="stylesheet" href="${uri("media/monitor.css")}">
</head><body>
<header>
  <span id="dot" class="dot"></span><span id="status">not connected</span>
  <select id="preset" title="data sources known or found"></select>
  <input id="url" spellcheck="false" placeholder="opc.tcp://host:port  or  bridge:PLC-address">
  <button id="scan" title="look for OPC UA servers on this machine and the known PLCs">Scan</button>
  <button id="connect" class="primary">Connect</button>
  <span class="gap"></span>
  <button id="load">Load…</button><button id="save">Save…</button>
</header>
<div id="message" hidden></div>
<main>
  <aside>
    <div class="side-head"><b>Variables</b><button id="browse" title="read the list from the server">↻</button></div>
    <input id="search" placeholder="search" spellcheck="false">
    <div id="variables"></div>
    <div class="side-foot"><button id="to-watch">→ Watch table</button><button id="to-trend">→ Trend</button></div>
  </aside>
  <section id="work">
    <div id="watch">
      <div class="tabs" id="tables"></div>
      <div class="toolbar">
        <button id="monitoring" class="on" title="show live values">👓 Monitor all</button>
        <button id="modify" title="write every ticked modify value once">⚡ Modify selected now</button>
        <button id="rename">Rename</button><button id="remove-table">Delete table</button>
      </div>
      <table><thead><tr><th class="n"></th><th>Name</th><th>Address</th><th>Data type</th><th>Display format</th><th>Monitor value</th>
        <th>Modify value</th><th title="write with Modify selected now">⚡</th><th>Comment</th><th></th></tr></thead>
        <tbody id="rows"></tbody></table>
    </div>
    <div id="splitter" title="drag to resize"></div>
    <div id="trends">
      <div class="tabs" id="trend-tabs"></div>
      <div class="toolbar">
        <button id="pause">Pause</button>
        <label>Time span <select id="span"><option value="30">30 s</option><option value="60">1 min</option>
          <option value="300">5 min</option><option value="900">15 min</option></select></label>
      </div>
      <div id="charts"></div>
    </div>
  </section>
</main>
<div id="suggest" hidden></div>
<script nonce="${nonce}" src="${uri("vendor/plotly-basic.min.js")}"></script>
<script nonce="${nonce}" src="${uri("media/monitor-types.js")}"></script>
<script nonce="${nonce}" src="${uri("media/monitor-page.js")}"></script>
</body></html>`;

// deps: {start(args) -> child process, output, memory: the workspace's state, root: () => folder,
//        softplcUrl: () => url, plc: () => the target PLC's address or "", bridgeUrl: () => url,
//        instances: async () => [PLCSIM addresses]}
function open(context, deps) {
  if (panel) return panel.reveal();
  const here = vscode.Uri.file(context.extensionPath);
  panel = vscode.window.createWebviewPanel("tiaScl.monitor", "Monitor", vscode.ViewColumn.Active, {
    enableScripts: true, retainContextWhenHidden: true,
    localResourceRoots: [vscode.Uri.joinPath(here, "media"), vscode.Uri.joinPath(here, "vendor")] });
  const post = message => panel?.webview.postMessage(message);
  const config = () => deps.memory.get("monitorConfig") || { url: deps.softplcUrl(), tables: [], trends: [] };
  let watched = [];

  const stop = () => {
    const old = child;
    child = undefined;
    if (old) { try { old.stdin.end(); old.kill(); } catch { } }
  };
  const send = message => child?.stdin.write(JSON.stringify(message) + "\n");
  const start = url => {
    stop();
    const root = deps.root();
    const run = child = deps.start(["watch", "--source", url, ...(root ? ["--root", root] : [])]);
    readline.createInterface({ input: run.stdout }).on("line", line => {
      if (child !== run) return;  // a source left behind has nothing to say
      try { post(JSON.parse(line)); } catch { deps.output.appendLine(line); }
    });
    run.stderr.on("data", data => deps.output.append(String(data)));
    run.on("error", error => post({ error: error.message }));
    run.on("exit", code => { if (child === run && code) post({ error: `the monitor's helper ended (${code}): see the TIA SCL output` }); });
    run.stdin.on("error", () => { });
    send({ watch: watched });
  };

  const presets = () => {
    const plc = deps.plc();
    return [...(deps.softplcs?.().length ? deps.softplcs() : [{ label: "softplc (this machine)", url: deps.softplcUrl() }]),
      ...(plc && deps.bridgeUrl() ? [{ label: `PLC ${plc} through the bridge`, url: `bridge:${plc}` }] : []),
      ...(plc ? [{ label: `PLC ${plc} directly`, url: `opc.tcp://${plc}:4840` }] : [])];
  };

  // OPC UA servers on this machine, the chosen PLC, the running PLCSIM instances and the host typed in the URL
  async function scan(typed) {
    const hosts = ["127.0.0.1", deps.plc(), /^opc\.tcp:\/\/([^/:]+)/.exec(typed || "")?.[1], ...await deps.instances()].filter(Boolean);
    const run = deps.start(["watch-scan", ...new Set(hosts)]);
    let found, why = "the scan ended without an answer";
    readline.createInterface({ input: run.stdout }).on("line", line => {
      try { const said = JSON.parse(line); found = said.result?.found || found; why = said.error || why; } catch { }
    });
    run.stderr.on("data", data => deps.output.append(String(data)));
    run.on("close", () => post(found ? { found, hosts: [...new Set(hosts)] } : { message: why }));
    run.on("error", error => post({ message: error.message }));
  }

  const folder = () => vscode.Uri.file(path.join(deps.root() || "", "monitor"));
  const filters = { "Monitor config": ["monitor.json", "json"] };

  panel.webview.onDidReceiveMessage(async message => {
    if (message.ready) {
      post({ setup: { config: config(), presets: presets() } });
    } else if (message.connect) {
      start(message.connect);
    } else if (message.disconnect) {
      stop();
      post({ disconnected: true });
    } else if (message.watch) {
      watched = message.watch;
      send({ watch: watched });
    } else if (message.write) {
      send({ write: message.write });
    } else if (message.browse) {
      send({ browse: true });
    } else if (message.scan !== undefined) {
      await scan(message.scan);
    } else if (message.config) {
      await deps.memory.update("monitorConfig", message.config);
    } else if (message.save) {
      const target = await vscode.window.showSaveDialog({ title: "Save the monitor config", filters,
        defaultUri: vscode.Uri.joinPath(folder(), "default.monitor.json") });
      if (!target) return;
      await vscode.workspace.fs.createDirectory(vscode.Uri.file(path.dirname(target.fsPath)));
      await vscode.workspace.fs.writeFile(target, Buffer.from(JSON.stringify(message.save, null, 2) + "\n"));
      post({ message: `saved to ${target.fsPath}`, good: true });
    } else if (message.load) {
      const picked = await vscode.window.showOpenDialog({ title: "Load a monitor config", filters, canSelectMany: false,
        defaultUri: folder() });
      if (!picked) return;
      try {
        const loaded = JSON.parse(Buffer.from(await vscode.workspace.fs.readFile(picked[0])).toString("utf8"));
        if (!Array.isArray(loaded.tables) || !Array.isArray(loaded.trends)) throw new Error("not a monitor config");
        post({ load: loaded });
      } catch (error) { post({ message: `not loaded: ${error.message}` }); }
    }
  });
  panel.onDidDispose(() => { panel = undefined; stop(); });
  context.subscriptions.push({ dispose: stop });
  panel.webview.html = PAGE(require("crypto").randomBytes(16).toString("base64"),
    file => panel.webview.asWebviewUri(vscode.Uri.joinPath(here, ...file.split("/"))).toString(), panel.webview.cspSource);
}

module.exports = { open, PAGE };
