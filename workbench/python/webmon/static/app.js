"use strict";
const $ = id => document.getElementById(id);
let variables = new Map(), samples = [], sequence = 0, sentWatch = "";
let forces = {}, connected = false, paused = null, projectState = "", ready = false;

async function api(path, body) {
  const reply = await fetch(path, body === undefined ? {} :
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error);
  return data;
}
const act = (path, body) => api(path, body).catch(error => Dialogs.tell(error.message));

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  const { style, ...rest } = props;
  Object.assign(node, rest);
  if (style) node.style.cssText = style;
  node.append(...children);
  return node;
}

// ---- layout: what is watched, plotted and tested, and how the page is arranged ----
function getLayout() {
  return { version: 1, tables: Watches.get(), charts: Charts.get(), columns: +$("columns").value, test: Tests.get(),
           topHeight: $("top").offsetHeight || parseInt($("top").style.height) || undefined, tab: document.querySelector(".tab.active").dataset.tab,
           path: $("path").value, address: $("address").value, slot: $("slot").value, interval: $("interval").value,
           filter: $("filter").value };
}
function setLayout(layout) {
  ready = false;
  for (const key of ["path", "address", "slot", "interval", "filter"]) if (layout[key]) $(key).value = layout[key];
  if (!layout.filter) $("filter").value = "";
  setColumns(layout.columns || 1);
  if (layout.topHeight) $("top").style.height = layout.topHeight + "px";
  showTab(layout.tab || "watchTab");
  Tests.set(layout.test);
  Charts.set(layout.charts);
  // older layouts have one list of watched names
  Watches.set(layout.tables || [{ title: "Watch table 1", names: layout.watched || [] }]);
  drawTree(); Tests.build();
  ready = true;
  changed(); sendWatch();
}
// The page as it is now is kept in the browser; named layouts are files on the server.
function changed() {
  if (ready) try { localStorage.setItem("monitor.layout", JSON.stringify(getLayout())); } catch {}
}
async function listLayouts(selected = "") {
  const { names } = await api("/api/layouts");
  $("layouts").replaceChildren(el("option", { value: "", textContent: names.length ? "choose…" : "none saved" }),
    ...names.map(n => el("option", { value: n, textContent: n, selected: n === selected })));
}
async function saveLayout(name) {
  await api("/api/layout", { name, layout: getLayout() });
  try { localStorage.setItem("monitor.name", name); } catch {}
  await listLayouts(name);
}
const report = error => Dialogs.tell(error.message);
$("layouts").onchange = () => {
  const name = $("layouts").value;
  if (name) api("/api/layout?name=" + encodeURIComponent(name)).then(layout => {
    setLayout(layout);
    bench.monitor();  // a layout is about what is watched and plotted
    try { localStorage.setItem("monitor.name", name); } catch {}
  }).catch(report);
};
$("layoutSaveAs").onclick = async () => { const name = await Dialogs.prompt("Name of the layout"); if (name) saveLayout(name.trim()).catch(report); };
$("layoutSave").onclick = () => $("layouts").value ? saveLayout($("layouts").value).catch(report) : $("layoutSaveAs").onclick();
$("layoutDelete").onclick = async () => {
  const name = $("layouts").value;
  if (name && await Dialogs.confirm(`Delete the layout “${name}”?`)) api("/api/layout/delete", { name }).then(() => listLayouts()).catch(report);
};

function showTab(name) {
  for (const tab of document.querySelectorAll(".tab")) {
    tab.classList.toggle("active", tab.dataset.tab === name);
    $(tab.dataset.tab).classList.toggle("hidden", tab.dataset.tab !== name);
    $(tab.dataset.tab).style.display = tab.dataset.tab !== name ? "none" : name === "testTab" ? "flex" : "";
  }
}
for (const tab of document.querySelectorAll(".tab")) tab.onclick = () => { showTab(tab.dataset.tab); changed(); };
function setColumns(count) {
  $("columns").value = count;
  $("charts").style.setProperty("--columns", count);
}

// ---- variables ----
function drawTree() {
  const text = $("filter").value.toLowerCase(), groups = new Map();
  for (const v of variables.values())
    if (v.name.toLowerCase().includes(text)) (groups.get(v.group) || groups.set(v.group, []).get(v.group)).push(v);
  const shown = [...groups.values()].flatMap(list => list.slice(0, 500).map(v => v.name));
  $("tree").replaceChildren(...[...groups].map(([group, list]) => el("details", { open: true },
    el("summary", { textContent: `${group} (${list.length})`, title: "double-click to watch all",
                    ondblclick: () => add(list.map(v => v.name)) }),
    ...list.slice(0, 500).map(v => el("div", { className: "var", title: `${v.address} · click to highlight, ⋯ or right-click to add`,
        onclick: () => select(v.name), oncontextmenu: e => quickMenu(e, v.name) },
      el("span", { textContent: v.name.startsWith(group + ".") ? v.name.slice(group.length + 1) : v.name }),
      el("small", { textContent: v.type }),
      el("button", { className: "more", textContent: "⋯", title: "add to watch table or trend", onclick: e => { e.stopPropagation(); quickMenu(e, v.name); } }))))));
  [...$("tree").querySelectorAll(".var")].forEach((row, i) => row.dataset.name = shown[i]);
  mark();
}

function add(names, table) {
  for (const name of names) Watches.add(name, table);
  Charts.build(); changed(); sendWatch();
}
// The server samples what the watch table, the charts and the test controls show.
function sendWatch() {
  if (!variables.size) return;
  const names = [...new Set([...Watches.names(), ...Charts.names(), ...Tests.names()])].filter(n => variables.has(n));
  sentWatch = JSON.stringify(names);
  act("/api/watch", { names });
}

// ---- watch tables (watch.js) and trends (charts.js) ----
function refreshChartLists() {
  for (const row of Watches.rows()) {
    const on = Charts.panelsOf(row.dataset.name);
    row.querySelector(".chartList").replaceChildren(
      el("option", { value: "", textContent: on.length ? on.join(", ") : "plot…" }),
      ...Charts.titles().map((t, i) => el("option", { value: i, textContent: "add to " + t })),
      el("option", { value: "new", textContent: "new panel" }));
  }
}

const latest = () => connected && samples.length ? samples[samples.length - 1][1] : {};
function showValues(errors = {}) {
  const last = latest();
  for (const row of Watches.rows()) {
    const name = row.dataset.name, cell = row.children[4];
    const value = last[name];
    cell.textContent = errors[name] || (value === undefined ? "—" : typeof value === "boolean" ? (value ? "TRUE" : "FALSE")
      : typeof value === "number" && !Number.isInteger(value) ? +value.toFixed(4) : value);
    cell.classList.toggle("on", value === true);
    row.classList.toggle("forced", name in forces);
  }
  Tests.show(last);
}

// ---- version: files -> TIA project -> PLC ----
let version;
const versionLines = v => [v.waiting ? `${v.waiting} file(s) changed here are not pushed to TIA.` : "",
  v.state === "mismatch" || v.state === "error" ? v.message : "",
  ...(v.differences || []).slice(0, 12).map(d => `  ${d.name}: ${d.state.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase()}`)]
  .filter(Boolean).join("\n");
function showVersion(found) {
  const before = version?.state;
  version = found;
  $("version").classList.toggle("hidden", !found);
  if (!found) return;
  const [kind, text] = found.state === "checking" ? ["busy", "Comparing with the PLC…"]
    : found.waiting ? ["bad", `✗ ${found.waiting} not pushed to TIA`]
    : found.state === "match" ? ["good", "✓ PLC runs this version"]
    : found.state === "mismatch" ? ["bad", "✗ PLC differs"]
    : found.state === "error" ? ["warn", "! version not verified"] : ["", "Version not checked"];
  $("version").className = kind;
  $("version").textContent = text;
  // a connect that was refused says why, once
  if (before === "checking" && (found.state === "mismatch" || found.state === "error"))
    Dialogs.tell(`Not online: ${found.state === "error" ? "the version could not be verified" : "the PLC does not run this version"}.\n\n${versionLines(found)}\n\nPush your files and download to the PLC, then connect again.`);
}
$("version").onclick = async () => {
  if (!version || version.state === "checking") return;
  const lines = versionLines(version);
  if (HOSTED && (version.waiting || version.state === "mismatch")) {
    if (await Dialogs.confirm(`${lines}\n\nDeploy now? Your files are pushed and the project is downloaded; VS Code asks before the PLC is touched.`))
      parent.postMessage({ tia: { deploy: true } }, "*");
    return;
  }
  if (lines && !await Dialogs.confirm(`${lines}\n\nCompare again now?`)) return;
  act("/api/version", { address: $("address").value });
};

// ---- polling ----
let revision, exported, wasConnected;
async function recent() {
  const found = await api("/api/recent");
  const group = (label, kind, values) => el("optgroup", { label },
    ...values.map(v => el("option", { value: kind + v, textContent: kind === "p:" ? v.split(/[\\/]/).pop() : v, title: v })));
  $("recent").replaceChildren(el("option", { value: "", textContent: "Recent…" }),
    ...(found.projects.length ? [group("Projects", "p:", found.projects)] : []),
    ...(found.plcs.length ? [group("PLCs", "a:", found.plcs)] : []));
}
$("recent").onchange = () => {
  const value = $("recent").value;
  $("recent").value = "";
  $(value.startsWith("p:") ? "path" : "address").value = value.slice(2);
  changed();
  if (value.startsWith("p:")) $("load").click();
  else act("/api/connect", { address: value.slice(2), slot: +$("slot").value, interval: +$("interval").value });
};
$("reload").onclick = () => { changed(); act("/api/load", { path: $("path").value, fresh: true }); };
CpuStatus($("cpu"), "/api/cpu");
async function loadProject() {
  const project = await api("/api/project");
  variables = new Map(project.variables.map(v => [v.name, v]));
  if (project.path && (HOSTED || !$("path").value)) $("path").value = project.path;
  exported = project.exported;
  $("problems").textContent = project.message || (project.skipped.length ? `Not monitorable: ${project.skipped.join("; ")}` : "");
  drawTree(); Watches.build(); Charts.build(); Tests.build();
  projectTree.show((await api("/api/tree")).nodes);
  await bench.refresh();
  if (project.state === "ready") sendWatch();
}

const panel = StatusPanel($("status"), { link: line => {
  const found = /Row 0*(\d+):/.exec(line);
  return found && (() => bench.goToLine(+found[1]));
} });
const projectTree = ProjectTree($("ptree"), { choose: (id, path, label) => bench.open(id, path, label) });
let jobShown = false;  // the log of a save stays in the panel until the next load or connect
const bench = Workbench($("etabs"), $("bench"), $("monitorView"), {
  canWatch: name => variables.has(name),
  watch: name => { add([name]); bench.monitor("watch"); showTab("watchTab"); changed(); },
  status: (state, lines) => { jobShown = true; panel.progress(state, lines); },
  find: path => projectTree.find(path),
  monitorShown: () => Charts.draw(),
  pathOf: id => projectTree.pathOf(id),
  monitorActive: page => { for (const link of document.querySelectorAll("nav [data-page]")) link.classList.toggle("here", link.dataset.page === page); },
});
// right-click or ⋯ on a variable: put it somewhere, or jump to where it already is
function quickMenu(event, name) {
  const watch = table => {
    if (table === undefined) { Watches.addTable(); table = Watches.titles().length - 1; }
    add([name], table); bench.monitor("watch"); showTab("watchTab"); select(name, { table });
  };
  const plot = trend => {
    if (!Watches.names().includes(name)) add([name]);
    if (trend === undefined) { Charts.addPanel(); trend = Charts.titles().length - 1; }
    Charts.add(trend, name); changed(); sendWatch(); bench.monitor("trends"); select(name, { trend });
  };
  const trends = Charts.titles(), on = Charts.indexesOf(name), tables = Watches.titles();
  QuickMenu(event, name, [
    ...tables.flatMap((title, i) => Watches.has(i, name)
      ? [[`Show in ${title}`, () => { bench.monitor("watch"); showTab("watchTab"); select(name, { table: i }); }]] : []),
    ...on.map(i => [`Show in ${trends[i]}`, () => { bench.monitor("trends"); select(name, { trend: i }); }]),
    ...tables.flatMap((title, i) => Watches.has(i, name) ? [] : [[`Add to ${title}`, () => watch(i)]]),
    ["Add to a new watch table", () => watch()],
    ...trends.flatMap((title, i) => on.includes(i) ? [] : [[`Add to ${title}`, () => plot(i)]]),
    ["Add to a new trend", () => plot()],
  ]);
}
Splitter($("splitTop"), "y", () => $("top").offsetHeight, size => $("top").style.height = `${size}px`, () => { changed(); Charts.draw(); });
const setLeft = size => $("layout").style.setProperty("--left", `${Math.min(600, Math.max(160, size))}px`);
try { setLeft(+localStorage.getItem("monitor.left") || 250); } catch {}
Splitter($("splitLeft"), "x", () => $("projectView").parentElement.offsetWidth, setLeft, () => {
  try { localStorage.setItem("monitor.left", $("projectView").parentElement.offsetWidth); } catch {}
  Charts.draw();
});
for (const link of document.querySelectorAll("nav [data-page]")) link.onclick = e => { e.preventDefault(); bench.show(link.dataset.page); };
// a page can be asked for by the address (#watch) or by the frame around us (the VS Code extension)
function useHost(settings) {
  if (settings.ip) $("address").value = settings.ip;
}
if (HOSTED) {
  document.body.classList.add("hosted");
  for (const [id, ask] of [["path", "selectProject"], ["address", "setTarget"]]) {
    Object.assign($(id), { readOnly: true, title: "set in VS Code: click to change", onclick: () => parent.postMessage({ tia: { [ask]: true } }, "*") });
  }
}
const PAGE_NAMES = ["tags", "watch", "trends", "monitor"];
const goTo = page => { if (PAGE_NAMES.includes(page)) bench.show(page); };
addEventListener("message", e => {
  if (e.source !== parent || parent === window) return;
  goTo(e.data?.page);
  if (e.data?.host) useHost(e.data.host);
});
goTo(location.hash.slice(1));
for (const id of ["load", "reload", "connect", "recent"]) $(id).addEventListener(id === "recent" ? "change" : "click", () => jobShown = false);
for (const tab of document.querySelectorAll(".ltab")) tab.onclick = () => {
  for (const other of document.querySelectorAll(".ltab")) {
    other.classList.toggle("active", other === tab);
    $(other.dataset.left).classList.toggle("hidden", other !== tab);
  }
};
async function poll() {
  try {
    const state = await api(`/api/state?since=${sequence}`);
    if (state.sequence < sequence || (state.connected && !connected)) samples = [];
    connected = state.connected;
    sequence = state.sequence;
    forces = state.forces;
    samples.push(...state.samples);
    if (samples.length > 6000) samples.splice(0, samples.length - 6000);
    if (state.project !== projectState || state.revision !== revision) {
      projectState = state.project; revision = state.revision; await loadProject(); await recent();
    }
    if (state.connected !== wasConnected) { wasConnected = state.connected; await recent(); }
    showVersion(state.version);
    $("connect").textContent = version?.state === "checking" ? "Checking…" : connected ? "Disconnect" : "Connect";
    $("connect").disabled = version?.state === "checking";
    panel.note(state.message);
    if (jobShown) { /* the save reports itself */ }
    else if (projectState === "loading") panel.progress("working", ["Loading project with TIA Portal…"]);
    else if (projectState === "failed") panel.progress("failed", ["Project failed to load", $("problems").textContent]);
    else panel.progress("idle", [`${variables.size} variables · ${connected ? "online" : "offline"}` + (exported
      ? ` · export of ${new Date(exported * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" })}` : "")]);
    const list = Object.entries(forces);
    $("forced").style.display = list.length ? "block" : "none";
    $("forced").textContent = "Forcing: " + list.map(([n, v]) => `${n} = ${v}`).join(", ") + " (the PLC program may still overwrite it)";
    showValues(state.errors);
    Tests.showResults(state.test);
  } catch (error) {
    panel.note("Server not reachable");
  }
  Charts.draw();
  setTimeout(poll, 300);
}

$("load").onclick = () => { changed(); act("/api/load", { path: $("path").value }); };
$("connect").onclick = () => {
  changed();
  connected ? act("/api/disconnect", {}) : act("/api/connect",
    { address: $("address").value, slot: +$("slot").value, interval: +$("interval").value });
};
DeviceScanner($("scan"), { connect: device => {
  $("address").value = device.ip;
  changed();
  act("/api/connect", { address: device.ip, slot: +$("slot").value, interval: +$("interval").value });
} });
$("filter").oninput = () => { drawTree(); changed(); };
for (const id of ["path", "address", "slot", "interval"]) $(id).onchange = changed;
$("columns").onchange = () => { setColumns(+$("columns").value); changed(); Charts.draw(); };
$("addTable").onclick = () => { showTab("watchTab"); Watches.addTable(); changed(); };
$("addChart").onclick = () => { Charts.addPanel(); changed(); };
new ResizeObserver(changed).observe($("top"));
$("pause").onclick = () => { paused = paused ? null : samples.slice(); $("pause").textContent = paused ? "Resume" : "Pause"; Charts.draw(); };
$("csv").onclick = () => {
  const names = Charts.names();
  const cell = v => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const rows = [["time", ...names].map(cell), ...(paused || samples).map(([t, v]) => [new Date(t * 1000).toISOString(), ...names.map(n => v[n])].map(cell))];
  el("a", { href: URL.createObjectURL(new Blob([rows.map(r => r.join(",")).join("\r\n")], { type: "text/csv" })), download: "trend.csv" }).click();
};

(async () => {
  let saved = {}, name = "";
  try { saved = JSON.parse(localStorage.getItem("monitor.layout") || "{}"); name = localStorage.getItem("monitor.name") || ""; } catch {}
  setLayout(saved.version ? saved : { charts: [{ title: "Trend 1", window: 30, height: 260, signals: [] }] });
  if (HOSTED) useHost({ ip: new URLSearchParams(location.search).get("ip") });  // over what the layout remembered
  await listLayouts(name).catch(() => {});
  poll();
})();
