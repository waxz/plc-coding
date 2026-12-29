// The monitor of one PLC: watch tables and trends, fed by a helper (python/plc_watch.py). Its source is the one the
// editors use for that PLC (livemonitor.js, Sources): the simulation, or the PLC through the bridge. What is watched
// is kept in the PLC's own folder, monitor/watch.monitor.json. The page: media/monitor-page.js.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const { leave } = require("./livemonitor");
const readline = require("readline");

const panels = new Map();  // a PLC's name -> its panel

const PAGE = (nonce, uri, csp) => `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src ${csp} data: blob:; style-src ${csp} 'unsafe-inline'; script-src ${csp} 'nonce-${nonce}';">
<link rel="stylesheet" href="${uri("media/monitor.css")}">
</head><body>
<header>
  <span id="dot" class="dot"></span><span id="status">not connected</span>
  <span id="kind"><button data-kind="simulation" title="this PLC's simulation, on this machine">Simulation</button><button data-kind="bridge" title="the PLC or PLCSIM at this PLC's address, read through the bridge">Bridge</button></span>
  <input id="address" spellcheck="false" autocomplete="off">
  <button id="find" title="PLCSIM instances on the bridge's PC">Find</button>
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

const FILE = path.join("monitor", "watch.monitor.json");  // in the PLC's folder
const parse = text => {
  const found = JSON.parse(text.replace(/^\uFEFF/, ""));
  if (!Array.isArray(found.tables) || !Array.isArray(found.trends)) throw new Error("not a monitor config");
  return { tables: found.tables, trends: found.trends, span: found.span };
};
const empty = config => !config.tables.some(t => t.rows?.length) && !config.trends.some(t => t.variables?.length);

// plc: {name, folder}; a folder that names no PLC: {name: "", folder}.
// deps: {start(args) -> child process, output, memory: the workspace's state, sources: a Sources, plc: undefined for no PLC,
//        setAddress: async (address), instances: async () => [PLCSIM addresses]}
function open(context, plc, deps) {
  if (panels.has(plc.name)) return panels.get(plc.name).reveal();
  const here = vscode.Uri.file(context.extensionPath);
  const panel = vscode.window.createWebviewPanel("tiaScl.monitor", plc.name ? `Monitor: ${plc.name}` : "Monitor", vscode.ViewColumn.Active, {
    enableScripts: true, retainContextWhenHidden: true,
    localResourceRoots: [vscode.Uri.joinPath(here, "media"), vscode.Uri.joinPath(here, "vendor")] });
  panels.set(plc.name, panel);
  let closed = false, child, watched = [], url;  // url: what the helper reads, undefined when disconnected
  const post = message => closed || panel.webview.postMessage(message);
  const file = path.join(plc.folder, FILE);

  function config() {
    try { return parse(fs.readFileSync(file, "utf8")); }
    catch (error) {
      if (error.code !== "ENOENT") post({ message: `${file}: ${error.message}` });
      // up to 0.44 one monitor was kept with the workspace: the first PLC's page that is opened takes it over
      const old = deps.memory.get("monitorConfig");
      return old?.tables && old.trends && !empty(old) ? { tables: old.tables, trends: old.trends, span: old.span } : { tables: [], trends: [] };
    }
  }
  function keep(found) {
    if (!fs.existsSync(file) && empty(found)) return;  // looking at a page leaves no file
    try {
      fs.mkdirSync(path.dirname(file), { recursive: true });
      fs.writeFileSync(file, JSON.stringify({ version: 1, ...found }, null, 2) + "\n");
      if (deps.memory.get("monitorConfig")) deps.memory.update("monitorConfig", undefined);
    } catch (error) { post({ message: `not saved: ${error.message}` }); }
  }

  const stop = () => {
    const old = child;
    child = url = undefined;
    leave(old);
  };
  const send = message => child?.stdin.write(JSON.stringify(message) + "\n");
  const start = from => {
    stop();
    url = from;
    post({ connecting: true });
    const run = child = deps.start(["watch", "--source", url, "--root", plc.folder]);
    readline.createInterface({ input: run.stdout }).on("line", line => {
      if (child !== run) return;  // a source left behind has nothing to say
      try { post(JSON.parse(line)); } catch { deps.output.appendLine(line); }
    });
    run.stderr.on("data", data => deps.output.append(String(data)));
    run.on("error", error => post({ error: error.message }));
    run.on("exit", code => { if (child === run && code) post({ error: `the monitor's helper ended (${code}): see the PLC Proof output` }); });
    run.stdin.on("error", () => { });
    send({ watch: watched });
  };

  // shows the choice the editors have too, and reads from it: always, or only when something is being read
  async function follow(connect) {
    const now = await deps.sources.current(deps.plc);
    if (closed) return;
    post({ choice: { ...deps.sources.about(undefined, deps.plc), url: now?.url || "" } });
    if (!now) {
      stop();
      return post({ disconnected: true, why: "type the PLC's address; it is kept in the project file" });
    }
    if (connect ? child === undefined || now.url !== url : url && now.url !== url) start(now.url);
  }
  const heard = deps.sources.onChange(name => { if (name === undefined || name === plc.name) follow(name !== undefined); });

  const folder = () => vscode.Uri.file(path.dirname(file));
  const filters = { "Monitor config": ["monitor.json", "json"] };

  panel.webview.onDidReceiveMessage(async message => {
    if (message.ready) {
      post({ setup: { config: config() } });
      await follow(true);
    } else if (message.connect) {
      if (message.address && message.address !== deps.sources.address(deps.plc)) {
        try { await deps.setAddress(message.address); } catch (error) { return post({ message: error.message }); }
      }
      await follow(true);
    } else if (message.disconnect) {
      stop();
      post({ disconnected: true });
    } else if (message.kind) {
      if (deps.sources.chosen(deps.plc) === message.kind) await follow(true);
      else await deps.sources.choose(deps.plc, message.kind);  // every view of this PLC follows, this one too
    } else if (message.watch) {
      watched = message.watch;
      send({ watch: watched });
    } else if (message.write) {
      send({ write: message.write });
    } else if (message.browse) {
      send({ browse: true });
    } else if (message.find) {
      post({ found: (await deps.instances()).map(ip => ({ address: ip, label: "PLCSIM" })) });
    } else if (message.config) {
      keep(message.config);
    } else if (message.save) {
      const target = await vscode.window.showSaveDialog({ title: "Save a copy of these watch tables and trends", filters,
        defaultUri: vscode.Uri.joinPath(folder(), "copy.monitor.json") });
      if (!target) return;
      await vscode.workspace.fs.createDirectory(vscode.Uri.file(path.dirname(target.fsPath)));
      await vscode.workspace.fs.writeFile(target, Buffer.from(JSON.stringify({ version: 1, ...message.save }, null, 2) + "\n"));
      post({ message: `saved to ${target.fsPath}`, good: true });
    } else if (message.load) {
      const picked = await vscode.window.showOpenDialog({ title: "Load watch tables and trends", filters, canSelectMany: false,
        defaultUri: fs.existsSync(folder().fsPath) ? folder() : vscode.Uri.file(plc.folder) });
      if (!picked) return;
      try { post({ load: parse(Buffer.from(await vscode.workspace.fs.readFile(picked[0])).toString("utf8")) }); }
      catch (error) { post({ message: `not loaded: ${error.message}` }); }
    }
  });
  panel.onDidDispose(() => { closed = true; panels.delete(plc.name); heard.dispose(); stop(); });
  panel.webview.html = PAGE(require("crypto").randomBytes(16).toString("base64"),
    name => panel.webview.asWebviewUri(vscode.Uri.joinPath(here, ...name.split("/"))).toString(), panel.webview.cspSource);
}
const closeAll = () => [...panels.values()].forEach(panel => panel.dispose());

module.exports = { open, closeAll, PAGE };
