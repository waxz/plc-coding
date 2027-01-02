"use strict";
// The page of one PLC's monitor. The config (watch tables, trends) is the only thing kept; values and history live here.
(() => {
  const host = acquireVsCodeApi();
  const $ = id => document.getElementById(id);
  const el = (tag, props = {}, ...children) => {
    const e = Object.assign(document.createElement(tag), props);
    e.append(...children);
    return e;
  };
  const LONGEST = 900000;  // the history kept, ms

  let config = { tables: [], trends: [], span: 60 };
  let table = 0, chart = 0, monitoring = true, paused = false, connected = false, wanted = false, writable = false, simulation = false, locked = "";
  let folder = [], browsed = null;  // [{name, address}], [{name, type}]
  const values = {}, errors = {}, history = {}, chosen = new Set(), closed = new Set();
  const waiting = new Set();  // watch rows whose write waits for a person's confirmation
  const problems = new WeakMap();  // watch row -> why its modify value was not written
  let now = 0, dirty = false, recorded = "";  // recorded: whose values the history holds

  // ---- the config ----
  const newTable = () => ({ name: `Watch table_${config.tables.length + 1}`, rows: [] });
  const newTrend = () => ({ name: `Trend ${config.trends.length + 1}`, variables: [] });
  function adopt(found) {
    config = { span: found.span || 60, tables: found.tables || [], trends: found.trends || [] };
    if (!config.tables.length) config.tables.push(newTable());
    if (!config.trends.length) config.trends.push(newTrend());
    table = chart = 0;
    $("span").value = String(config.span);
    drawTables(); drawTrends(); watch();
  }
  const trips = [];  // the last round trips, ms
  function latency(ms) {
    const box = $("latency");
    if (ms === undefined) { trips.length = 0; box.hidden = true; return; }
    trips.push(ms); if (trips.length > 20) trips.shift();
    const middle = [...trips].sort((a, b) => a - b)[trips.length >> 1], text = v => v < 10 ? v.toFixed(1) : String(Math.round(v));
    box.hidden = false;
    box.textContent = `${text(ms)} ms`;
    box.className = middle < 200 ? "good" : middle < 1000 ? "slow" : "bad";
    box.title = `Round trip: from asking for the values to having them${source.kind === "bridge" ? ", through the bridge to the PLC and back" : ""}.\nOf the last ${trips.length}: ${text(Math.min(...trips))} to ${text(Math.max(...trips))} ms, middle ${text(middle)} ms.`;
  }
  const keep = () => host.postMessage({ config });
  const names = () => [...new Set([...config.tables.flatMap(t => t.rows.map(r => r.name)), ...config.trends.flatMap(t => t.variables)].filter(Boolean))];
  const watch = () => host.postMessage({ watch: names() });
  const changed = () => { keep(); watch(); };

  // ---- the variable list ----
  function variables() {
    const addresses = Object.fromEntries(folder.map(v => [v.name, v.address]));
    return (browsed || folder).map(v => ({ name: v.name, type: typeOf(v.name), address: addresses[v.name] || "" }));
  }
  const groupOf = name => /^"[^"]*"(?=[.[])/.exec(name)?.[0] || "Tags";
  function drawVariables() {
    const find = $("search").value.trim().toLowerCase().replaceAll('"', "");
    const groups = new Map();
    for (const v of variables()) {
      if (find && !v.name.toLowerCase().replaceAll('"', "").includes(find)) continue;
      const group = groupOf(v.name);
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push(v);
    }
    const out = [];
    for (const [group, list] of groups) {
      const open = find || !closed.has(group);
      out.push(el("div", { className: "group", textContent: `${open ? "▾" : "▸"} ${group.replaceAll('"', "")}`,
        onclick: () => { closed.has(group) ? closed.delete(group) : closed.add(group); drawVariables(); } }));
      if (!open) continue;
      for (const v of list.slice(0, 500)) {
        const tick = el("input", { type: "checkbox", checked: chosen.has(v.name),
          onchange: () => tick.checked ? chosen.add(v.name) : chosen.delete(v.name) });
        const short = group === "Tags" ? v.name : v.name.slice(group.length).replace(/^\./, "");
        out.push(el("label", { title: v.name }, tick, el("span", { textContent: short.replaceAll('"', "") }),
          el("small", { textContent: v.address || v.type })));
      }
    }
    if (!out.length) out.push(el("div", { className: "hint", textContent: folder.length || browsed ? "nothing matches" : "connect, then ↻" }));
    $("variables").replaceChildren(...out);
  }

  // ---- suggestions under a field (the browser's own list opens in the wrong place in an editor's webview) ----
  let suggesting = null, offered = [], marked = 0, moved = false;
  const unsuggest = () => { suggesting = null; listing = false; $("suggest").hidden = true; };
  function pick(name) {
    const field = suggesting;
    unsuggest();
    field.value = name;
    field.onchange();
  }
  function offer(field) {
    const find = field.value.trim().toLowerCase().replaceAll('"', "");
    const all = variables().map(v => v.name);
    offered = all.filter(n => n === field.value || n.toLowerCase().replaceAll('"', "").includes(find));
    if (all.includes(field.value)) offered = all;  // a chosen name: offer the others too
    const from = Math.max(0, offered.indexOf(field.value) - 20);  // the chosen name is in the part that is shown
    offered = offered.slice(from, from + 200);
    moved = false;
    if (!offered.length) return unsuggest();
    suggesting = field; marked = Math.max(0, offered.indexOf(field.value));
    const box = $("suggest"), at = field.getBoundingClientRect();
    const below = innerHeight - at.bottom - 8, above = at.top - 8, up = below < 160 && above > below;
    Object.assign(box.style, { left: `${at.left}px`, minWidth: `${at.width}px`, maxHeight: `${Math.min(260, up ? above : below)}px`,
      top: up ? "auto" : `${at.bottom}px`, bottom: up ? `${innerHeight - at.top}px` : "auto" });
    box.replaceChildren(...offered.map((name, n) => el("div", { textContent: name, className: n === marked ? "on" : "",
      onmousedown: e => { e.preventDefault(); pick(name); } })));
    box.hidden = false;
  }
  function suggest(field) {
    field.autocomplete = "off";
    field.onfocus = field.onclick = field.oninput = () => offer(field);
    field.onblur = () => { if (suggesting === field) unsuggest(); };
    field.addEventListener("keydown", e => {
      if (suggesting !== field) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        moved = true;
        marked = (marked + (e.key === "ArrowDown" ? 1 : offered.length - 1)) % offered.length;
        [...$("suggest").children].forEach((c, n) => c.className = n === marked ? "on" : "");
        $("suggest").children[marked].scrollIntoView({ block: "nearest" });
      } else if (e.key === "Escape") unsuggest();
      else if (e.key === "Enter") {
        // what was typed wins when it is a whole name, unless another was chosen with the arrows
        if (moved ? offered[marked] !== field.value : !variables().some(v => v.name === field.value.trim())) {
          e.preventDefault();
          pick(offered[marked]);
        } else unsuggest();
      }
    });
    return field;
  }

  // ---- watch tables ----
  function typeOf(name) {
    const same = v => types.same(v.name, name);
    return types.typeOf(folder.find(same)?.type, (browsed || []).find(same)?.type);
  }
  // the problem of a row, said where it was typed
  const WAITS = "waiting for your confirmation\u2026";
  function complain(row, text) {
    waiting.delete(row);
    text ? problems.set(row, text) : problems.delete(row);
    const at = config.tables[table].rows.indexOf(row), cell = at < 0 ? null : $("rows").querySelector(`td.modify[data-row="${at}"]`);
    if (!cell) return;
    cell.classList.toggle("wrong", !!text);
    cell.querySelector("div").textContent = cell.title = text || "";
  }
  function drawTables() {
    $("modify").disabled = !writable;
    $("modify").title = !writable ? locked : simulation ? "write every ticked modify value once" : "write every ticked modify value once, after one confirmation";
    unsuggest();
    table = Math.min(table, config.tables.length - 1);
    $("tables").replaceChildren(...config.tables.map((t, n) => el("button", { textContent: t.name, className: n === table ? "on" : "",
      onclick: () => { table = n; drawTables(); } })),
      el("button", { textContent: "+", title: "new watch table", onclick: () => { config.tables.push(newTable()); table = config.tables.length - 1; changed(); drawTables(); } }));
    const current = config.tables[table];
    const addresses = Object.fromEntries(folder.map(v => [v.name, v.address]));
    const rows = [...current.rows, { name: "", format: "Auto" }];  // the empty last line takes a new variable
    $("rows").replaceChildren(...rows.map((row, n) => {
      const last = n === current.rows.length;
      const name = el("input", { type: "text", value: row.name, placeholder: last ? "<add variable>" : "", spellcheck: false });
      suggest(name);
      name.onchange = () => {
        name.onchange = null;  // once: redrawing removes the field, which would report the change a second time
        const text = name.value.trim();
        if (last && text) current.rows.push({ name: text, format: "Auto" });
        else if (!last) { problems.delete(row); text ? row.name = text : current.rows.splice(n, 1); }
        changed(); drawTables();
      };
      const cells = [el("td", { className: "n", textContent: String(n + 1) }), el("td", { className: "name" }, name)];
      if (last) return el("tr", {}, ...cells, ...Array.from({ length: 8 }, () => el("td")));
      const how = el("select", { onchange: () => { row.format = how.value; keep(); paintValues(); } },
        ...types.formats(typeOf(row.name)).map(f => el("option", { value: f, textContent: f })));
      how.value = types.formats(typeOf(row.name)).includes(row.format) ? row.format : "Auto";
      const modify = el("input", { type: "text", value: row.modify || "", disabled: !writable,
        title: !writable ? locked : simulation ? "Enter writes it" : source.lock?.free ? "Enter writes it to the PLC at once: its writes are free" : "Enter writes it to the PLC, after a confirmation",
        onchange: () => { row.modify = modify.value.trim(); row.apply = !!row.modify; tick.checked = row.apply; keep(); check(row); },
        onkeydown: e => { if (e.key === "Enter" && modify.value.trim()) { row.modify = modify.value.trim(); write([row]); keep(); } } });
      const tick = el("input", { type: "checkbox", checked: !!row.apply, disabled: !writable,
        onchange: () => { row.apply = tick.checked; keep(); } });
      const comment = el("input", { type: "text", value: row.comment || "", onchange: () => { row.comment = comment.value; keep(); } });
      const value = el("td", { className: "value" });
      value.dataset.row = n;
      const problem = problems.get(row) || "", note = problem || (waiting.has(row) ? WAITS : "");
      const edited = el("td", { className: "modify" + (problem ? " wrong" : waiting.has(row) ? " waits" : ""), title: note }, modify, el("div", { textContent: note }));
      edited.dataset.row = n;
      cells.push(el("td", { textContent: addresses[row.name] || "" }), el("td", { textContent: typeOf(row.name) }), el("td", {}, how), value, edited, el("td", {}, tick),
        el("td", {}, comment), el("td", {}, el("button", { textContent: "✕", title: "delete the line",
          onclick: () => { current.rows.splice(n, 1); changed(); drawTables(); } })));
      return el("tr", {}, ...cells);
    }));
    paintValues();
  }
  // what is typed must be a value of the variable's type; says why not on the row
  function check(row) {
    const found = row.modify ? types.parse(row.modify, typeOf(row.name)) : { value: "" };
    complain(row, found.error);
    return found;
  }
  // all of them as one request, so that a PLC's are confirmed once; none when one is wrong
  function write(rows) {
    const found = rows.map(row => ({ row, ...check(row) }));
    if (!found.length || found.some(f => f.error)) return;
    host.postMessage({ write: found.map(f => ({ name: f.row.name, value: f.value })) });
    if (simulation) return;
    for (const { row } of found) waiting.add(row);
    drawTables();
  }
  function paintValues() {
    const rows = config.tables[table].rows;
    for (const cell of $("rows").querySelectorAll("td.value")) {
      const row = rows[+cell.dataset.row], error = errors[row.name];
      const live = monitoring && connected && row.name in values;
      const gone = /BadNodeIdUnknown| is not in the PLC: /.test(error || "");
      cell.textContent = !monitoring ? "" : /^no S7 address/.test(error || "") ? "no S7 address" : gone ? "not in the PLC" : error ? "?" : connected && row.name && !(row.name in values) ? "\u2026" : types.show(values[row.name], row.format || "Auto", typeOf(row.name));
      cell.title = error || "";
      cell.className = "value" + (error ? " error" : live ? values[row.name] === true ? " live true" : " live" : "");
    }
  }

  // names the PLC does not have are said once, in words, with the reason: a column of "?" looks like a slow connection
  let loaded = null;
  function explainMissing() {
    const all = [...new Set([...Object.keys(values), ...Object.keys(errors)])], s7 = source.protocol === "s7", gone = all.filter(n => /BadNodeIdUnknown/.test(errors[n] || ""));
    const some = gone.length === all.length ? `None of these ${all.length} variables is` : `${gone.length} of ${all.length} variables ${gone.length > 1 ? "are" : "is"} not`;
    const reason = simulation ? "Your files are newer than the simulation: load the changes into it."
      : !loaded ? "The PLC runs an older or another program: these files were not loaded into it from this window. Deploy loads them."
        : loaded.ok ? `The PLC was last loaded ${loaded.when}, and these are not in that program: they are newer, or not reachable for OPC UA in their data block. Deploy loads what changed.`
          : `The last download failed (${loaded.when}), so the PLC still runs its old program: ${loaded.text}`;
    const text = s7 ? monitoring ? types.notOverS7(all, errors).text : "" : gone.length && monitoring ? `${some} in the ${simulation ? "simulation" : "PLC"}. ${reason}` : "", box = $("missing");
    if (box.lastText !== text) { box.lastText = text; box.children[1].textContent = text; }
    box.hidden = !text;
    $("deploy").hidden = simulation || s7;
    $("optimized").hidden = !s7 || !types.optimizedIn(errors).length;
  }

  // ---- trends ----
  function drawTrends() {
    unsuggest(); hold(false);
    for (const plot of $("charts").querySelectorAll(".plot")) Plotly.purge(plot);
    chart = Math.min(chart, config.trends.length - 1);
    $("trend-tabs").replaceChildren(...config.trends.map((t, n) => el("button", { textContent: t.name, className: n === chart ? "on" : "",
      onclick: () => { chart = n; drawTrends(); } })),
      el("button", { textContent: "+", title: "new trend", onclick: () => { config.trends.push(newTrend()); chart = config.trends.length - 1; changed(); drawTrends(); } }));
    const trend = config.trends[chart];
    const title = el("input", { className: "title", value: trend.name, onchange: () => { trend.name = title.value || trend.name; keep(); drawTrends(); } });
    const add = suggest(el("input", { placeholder: "add variable", spellcheck: false }));
    add.onchange = () => { add.onchange = null; addToTrend(trend, [add.value.trim()]); };
    const chips = trend.variables.map(v => el("span", { className: "chip" }, v, el("button", { textContent: "✕", title: "remove",
      onclick: () => { trend.variables = trend.variables.filter(x => x !== v); changed(); drawTrends(); } })));
    const plot = el("div", { className: "plot" });
    $("charts").replaceChildren(el("div", { className: "trend" }, el("div", { className: "trend-head" }, title, ...chips, add,
      el("button", { textContent: "Delete trend", onclick: () => { config.trends.splice(chart, 1); if (!config.trends.length) config.trends.push(newTrend()); changed(); drawTrends(); } })), plot));
    paintTrends();
  }
  function addToTrend(trend, list) {
    for (const name of list) if (name && !trend.variables.some(v => types.same(v, name))) trend.variables.push(name);
    changed(); drawTrends();
  }
  // the plot library shows times in UTC: moved, they read as this machine's
  const local = at => at - new Date(at).getTimezoneOffset() * 60000;
  let held = false;  // a person zoomed or moved the trend: it stays there until "Back to live"
  function hold(on) { held = on; $("live").hidden = !on; }
  function paintTrends() {
    const color = getComputedStyle(document.body).color, grid = "rgba(128,128,128,0.25)";
    const plot = $("charts").querySelector(".plot"), trend = config.trends[chart];
    if (!plot) return;
    const to = now || Date.now(), from = to - config.span * 1000;
    const shown = trend.variables.map(name => held ? history[name] || [] : types.visible(history[name] || [], from, to));
    const data = trend.variables.map((name, n) => ({ name: name.replaceAll('"', ""), x: shown[n].map(p => local(p[0])), y: shown[n].map(p => p[1]),
      type: "scatter", mode: "lines", line: { shape: "hv", width: 1.6 }, hovertemplate: "%{x|%H:%M:%S.%L}  %{y}" }));
    const axes = held ? { x: plot.layout?.xaxis?.range?.slice(), y: plot.layout?.yaxis?.range?.slice() }
      : { x: [local(from), local(to)], y: types.room(shown.flat().map(p => p[1])) };
    Plotly.react(plot, data, { margin: { l: 48, r: 14, t: 8, b: 32 }, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: { color }, showlegend: true, legend: { orientation: "h", y: 1.15 },
      xaxis: { type: "date", range: axes.x, autorange: false, tickformat: "%H:%M:%S", nticks: 8, gridcolor: grid },
      yaxis: { range: axes.y, autorange: false, automargin: true, gridcolor: grid, zeroline: false } },
      { displaylogo: false, responsive: true, doubleClick: false, modeBarButtonsToRemove: ["autoScale2d", "resetScale2d"] });
    if (plot.on && !plot.heard) {
      plot.heard = true;
      plot.on("plotly_relayout", what => { if (Object.keys(what).some(k => /^[xy]axis\.range/.test(k))) hold(true); });
      plot.on("plotly_doubleclick", () => { hold(false); paintTrends(); });
    }
  }
  $("live").onclick = () => { hold(false); paintTrends(); };
  $("clear").onclick = () => {
    for (const name of config.trends[chart].variables) delete history[name];
    hold(false); paintTrends();
  };
  setInterval(() => { if (dirty && !paused) { dirty = false; paintTrends(); } }, 500);

  // ---- the top bar ----
  function status(kind, text) {
    $("dot").className = `dot ${kind}`;
    $("status").textContent = $("status").title = text;
    connectButton();
  }
  function message(text, good) {
    $("message").hidden = !text;
    $("message").textContent = text || "";
    $("message").className = good ? "good" : "";
  }
  // Disconnect only while the field says what is connected; an address that was changed can be connected
  const direct = () => source.kind !== "bridge", shownAddress = () => source.kind === "simulation" ? source.url : source.address;
  const same = () => direct() ? types.endpoint($("address").value).url === types.endpoint(shownAddress()).url : types.address($("address").value).host === source.address;
  const connectButton = () => { $("connect").textContent = !wanted || !same() ? "Connect" : connected ? "Disconnect" : "Cancel"; };
  function connect() {
    if (direct()) {
      const typed = $("address").value.trim(), { error } = types.endpoint(typed);
      return error && typed ? message(error) : host.postMessage({ connect: true, direct: typed });  // nothing typed: the simulation
    }
    const { host: address, error } = types.address($("address").value);
    if (error) return message(error);
    host.postMessage({ connect: true, address });
  }
  function connecting() {  // the values of another source say nothing about this one
    wanted = true; connected = false; browsed = null;
    for (const name in history) delete history[name];
    for (const name in values) delete values[name];
    message(""); status("busy", "connecting…"); watch(); paintValues();
  }

  // ---- the data source: an address that this machine reaches (this PLC's simulation, or a PLC), or the PLC through
  // the bridge. The SCL editors and the ladder view have the same choice, and it changes in all of them ----
  let source = { kind: "simulation", address: "", url: "", bridge: true, protocol: "opcua" }, listing = false;
  const scans = {};  // "direct" | "bridge" -> {found: [{address, label}], note, running}: what the last scan found
  const way = () => direct() ? "direct" : "bridge";
  function showSource(said) {
    source = said;
    for (const button of $("kind").children) button.className = button.dataset.kind === way() ? "on" : "";
    for (const button of $("protocol").children) {
      const { protocol } = button.dataset, s7 = protocol === "s7";
      button.className = protocol === (source.protocol || "opcua") ? "on" : "";
      button.disabled = s7 && source.kind === "simulation";
      button.title = !s7 ? "Reads every variable by its name; the PLC's OPC UA server must be on"
        : button.disabled ? "The simulation is read over OPC UA. Type a PLC's address, or choose Over Bridge"
          : "S7 communication (PUT/GET, port 102): tags, and data blocks that are not optimized. The addresses come from your files and the numbers from TIA, so the PLC must run the same version";
    }
    const lock = source.lock;
    $("lock").hidden = !lock;
    if (lock) {
      const name = lock.protocol === "s7" ? "S7" : "OPC UA";
      $("lock").textContent = lock.free ? "\u{1F513} Writes are free" : "\u{1F512} Writes are confirmed";
      $("lock").className = lock.free ? "free" : "";
      $("lock").title = (lock.free ? `${name} writes go to the PLC at once, without a confirmation. Click to lock them: a person confirms each again`
        : `A person confirms each ${name} write${lock.way === "bridge" ? ", at the TIA PC or here" : ", in this window"}. Click to free them for 8 hours; that is confirmed once`)
        + (lock.way === "bridge" ? ". It holds for everybody who uses the bridge's token, for every PLC" : ". It holds for this address, in this window");
    }
    $("address").value = shownAddress();
    $("address").title = source.kind === "simulation" ? "this PLC's simulation on this machine; type a PLC's address to read that one" : direct() ? "read from this machine, without the bridge; empty: the simulation" : "the PLC's address, kept in the project file";
    $("address").placeholder = direct() ? "an address, or empty for the simulation" : "the PLC's address, for example 192.168.0.1";
    showScan();
    connectButton();
  }
  function showScan() {
    const running = scans[way()]?.running;
    $("scan").disabled = !!running; $("scan").textContent = running ? "Scanning\u2026" : "Scan";
    if (listing) list();
  }
  function list() {
    unsuggest();
    listing = true;
    const { found = [], note = "", running } = scans[way()] || { note: "Not scanned yet: choose Scan." };
    const says = running ? "looking for PLCs\u2026" : note || (found.length ? "" : "nothing found: type the address");
    const box = $("suggest"), at = $("address").getBoundingClientRect();
    Object.assign(box.style, { left: `${at.left}px`, minWidth: `${at.width}px`, maxHeight: "260px", top: `${at.bottom}px`, bottom: "auto" });
    box.replaceChildren(...found.map(p => el("div", { className: p.address === $("address").value ? "on" : "",
      onmousedown: e => { e.preventDefault(); unlist(); $("address").value = p.address; connect(); } }, p.address, el("small", { textContent: p.label }))),
      ...(says ? [el("p", { textContent: says })] : []));
    box.hidden = false;
  }
  const unlist = () => { if (listing) unsuggest(); };

  $("connect").onclick = () => { unlist(); if (wanted && same()) { host.postMessage({ disconnect: true }); } else connect(); };
  $("address").onkeydown = e => { if (e.key === "Enter") { unlist(); connect(); } else if (e.key === "Escape") unlist(); };
  $("address").oninput = () => { unlist(); connectButton(); };
  for (const button of $("kind").children) button.onclick = () => { unlist(); message(""); host.postMessage({ kind: button.dataset.kind }); };
  for (const button of $("protocol").children) button.onclick = () => { unlist(); message(""); host.postMessage({ protocol: button.dataset.protocol }); };
  $("lock").onclick = () => host.postMessage({ lock: true });
  $("deploy").onclick = () => host.postMessage({ deploy: true });
  $("optimized").onclick = () => host.postMessage({ optimized: types.optimizedIn(errors) });
  $("scan").onclick = () => {
    scans[way()] = { ...scans[way()], note: "", running: true };
    listing = true; showScan();
    host.postMessage({ scan: way() });
  };
  $("found").onclick = () => listing ? unlist() : list();
  addEventListener("mousedown", e => { if (!$("suggest").contains(e.target) && !["found", "scan"].includes(e.target.id)) unlist(); });
  $("save").onclick = () => host.postMessage({ save: config });
  $("load").onclick = () => host.postMessage({ load: true });
  $("search").oninput = drawVariables;
  $("browse").onclick = () => connected ? host.postMessage({ browse: true }) : message("connect first");
  $("to-watch").onclick = () => {
    const rows = config.tables[table].rows;
    for (const name of chosen) if (!rows.some(r => types.same(r.name, name))) rows.push({ name, format: "Auto" });
    chosen.clear(); changed(); drawTables(); drawVariables();
  };
  $("to-trend").onclick = () => {
    const list = [...chosen];
    chosen.clear(); drawVariables(); addToTrend(config.trends[chart], list);
  };
  $("splitter").onmousedown = start => {
    const from = $("watch").offsetHeight;
    const move = e => { $("watch").style.height = `${Math.max(90, Math.min($("work").offsetHeight - 150, from + e.clientY - start.clientY))}px`; };
    const stop = () => { removeEventListener("mousemove", move); removeEventListener("mouseup", stop); Plotly.Plots.resize($("charts").querySelector(".plot")); };
    addEventListener("mousemove", move); addEventListener("mouseup", stop);
    start.preventDefault();
  };
  addEventListener("wheel", e => { if (!$("suggest").contains(e.target)) unsuggest(); });
  $("monitoring").onclick = () => { monitoring = !monitoring; $("monitoring").className = monitoring ? "on" : ""; paintValues(); };
  $("modify").onclick = () => write(config.tables[table].rows.filter(r => r.apply && r.modify));
  $("rename").onclick = () => {
    const tab = $("tables").children[table], field = el("input", { value: config.tables[table].name });
    field.onchange = () => { config.tables[table].name = field.value.trim() || config.tables[table].name; keep(); drawTables(); };
    field.onblur = () => drawTables();
    tab.replaceWith(field);
    field.focus(); field.select();
  };
  $("remove-table").onclick = () => {
    config.tables.splice(table, 1);
    if (!config.tables.length) config.tables.push(newTable());
    table = 0; changed(); drawTables();
  };
  $("pause").onclick = () => { paused = !paused; $("pause").className = paused ? "on" : ""; $("pause").textContent = paused ? "Resume" : "Pause"; };
  $("span").onchange = () => { config.span = +$("span").value; keep(); hold(false); paintTrends(); };

  addEventListener("message", ({ data: m }) => {
    if (m.setup) { adopt(m.setup.config); drawVariables(); }
    if (m.show) {
      if (m.show.add === "table") { if (config.tables.some(t => t.rows.length)) config.tables.push(newTable()); table = config.tables.length - 1; changed(); }
      if (m.show.add === "trend") { if (config.trends.some(t => t.variables.length)) config.trends.push(newTrend()); chart = config.trends.length - 1; changed(); }
      if (m.show.table < config.tables.length) table = m.show.table;
      if (m.show.trend < config.trends.length) chart = m.show.trend;
      drawTables(); drawTrends();
      $(m.show.table >= 0 || m.show.add === "table" ? "tables" : "trend-tabs").scrollIntoView({ block: "nearest" });
    }
    if (m.choice) showSource(m.choice);
    if (m.connecting) connecting();
    if ("loaded" in m) { loaded = m.loaded; if (connected) explainMissing(); }
    if (m.load) { adopt(m.load); keep(); message("loaded into this PLC's monitor", true); }
    if (m.names) { folder = m.names; drawVariables(); drawTables(); }
    if (m.source && wanted) {
      if (recorded !== m.source.url) { for (const name in history) delete history[name]; dirty = true; }  // another PLC's values do not go on in this one's line
      recorded = m.source.url;
      connected = true; writable = m.source.writable; simulation = !!m.source.simulation; locked = m.source.why || "";
      status("good", `connected: ${simulation ? "PLC Proof simulation" : m.source.what}`); message(""); drawTables();
      host.postMessage({ browse: true });
    }
    if (m.browse) { browsed = m.browse; drawVariables(); drawTables(); }
    if (m.written) for (const row of config.tables.flatMap(t => t.rows)) {
      if (row.name === m.written.name) complain(row, m.written.error && `not written: ${m.written.error}`);
    }
    if (m.error || m.disconnected || m.connecting) { waiting.clear(); latency(); }
    if (m.error && wanted) { connected = false; status("bad", "no connection, trying again…"); $("missing").hidden = true; message(m.error); paintValues(); }
    if (m.message) message(m.message, m.good);
    if (m.found) { scans[m.of] = m.found; showScan(); }
    if (m.disconnected) { wanted = connected = false; status("", "not connected"); $("missing").hidden = true; message(m.why || ""); paintValues(); }
    if (m.values && wanted) {
      for (const name in values) delete values[name];
      for (const name in errors) delete errors[name];
      Object.assign(values, m.values); Object.assign(errors, m.errors);
      now = m.at;
      latency(m.ms);
      for (const [name, value] of Object.entries(m.values)) {
        if (typeof value !== "number" && typeof value !== "boolean") continue;
        const points = history[name] ||= [];
        points.push([m.at, Number(value)]);
        while (points.length && points[0][0] < m.at - LONGEST) points.shift();
      }
      dirty = true;
      paintValues();
      explainMissing();
    }
  });
  host.postMessage({ ready: true });
})();
