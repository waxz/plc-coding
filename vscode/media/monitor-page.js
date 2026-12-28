"use strict";
// The monitor's page. The config (url, watch tables, trends) is the only thing kept; values and history live here.
(() => {
  const host = acquireVsCodeApi();
  const $ = id => document.getElementById(id);
  const el = (tag, props = {}, ...children) => {
    const e = Object.assign(document.createElement(tag), props);
    e.append(...children);
    return e;
  };
  const LONGEST = 900;  // the history kept, seconds

  let config = { url: "", tables: [], trends: [], span: 60 };
  let table = 0, chart = 0, monitoring = true, paused = false, connected = false, wanted = false, writable = false;
  let folder = [], browsed = null;  // [{name, address}], [{name, type}]
  const values = {}, errors = {}, history = {}, chosen = new Set(), closed = new Set();
  const problems = new WeakMap();  // watch row -> why its modify value was not written
  let now = 0, dirty = false;

  // ---- the config ----
  const newTable = () => ({ name: `Watch table_${config.tables.length + 1}`, rows: [] });
  const newTrend = () => ({ name: `Trend ${config.trends.length + 1}`, variables: [] });
  function adopt(found) {
    config = { url: found.url || config.url, span: found.span || 60, tables: found.tables || [], trends: found.trends || [] };
    if (!config.tables.length) config.tables.push(newTable());
    if (!config.trends.length) config.trends.push(newTrend());
    table = chart = 0;
    $("url").value = config.url;
    $("span").value = String(config.span);
    drawTables(); drawTrends(); watch();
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
  let suggesting = null, offered = [], marked = 0;
  const unsuggest = () => { suggesting = null; $("suggest").hidden = true; };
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
    offered = offered.slice(0, 200);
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
        marked = (marked + (e.key === "ArrowDown" ? 1 : offered.length - 1)) % offered.length;
        [...$("suggest").children].forEach((c, n) => c.className = n === marked ? "on" : "");
        $("suggest").children[marked].scrollIntoView({ block: "nearest" });
      } else if (e.key === "Escape") unsuggest();
      else if (e.key === "Enter") {
        // what was typed wins when it is a whole name or matches nothing
        if (offered.length && !variables().some(v => v.name === field.value.trim()) || offered[marked] !== field.value) {
          e.preventDefault();
          pick(offered[marked]);
        } else unsuggest();
      }
    });
    return field;
  }

  // ---- watch tables ----
  function typeOf(name) {
    return types.typeOf(folder.find(v => v.name === name)?.type, (browsed || []).find(v => v.name === name)?.type);
  }
  // the problem of a row, said where it was typed
  function complain(row, text) {
    text ? problems.set(row, text) : problems.delete(row);
    const at = config.tables[table].rows.indexOf(row), cell = at < 0 ? null : $("rows").querySelector(`td.modify[data-row="${at}"]`);
    if (!cell) return;
    cell.classList.toggle("wrong", !!text);
    cell.querySelector("div").textContent = cell.title = text || "";
  }
  function drawTables() {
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
        title: writable ? "Enter writes it" : "only softplc is written from here",
        onchange: () => { row.modify = modify.value.trim(); row.apply = !!row.modify; tick.checked = row.apply; keep(); check(row); },
        onkeydown: e => { if (e.key === "Enter" && modify.value.trim()) { row.modify = modify.value.trim(); write(row); keep(); } } });
      const tick = el("input", { type: "checkbox", checked: !!row.apply, disabled: !writable,
        onchange: () => { row.apply = tick.checked; keep(); } });
      const comment = el("input", { type: "text", value: row.comment || "", onchange: () => { row.comment = comment.value; keep(); } });
      const value = el("td", { className: "value" });
      value.dataset.row = n;
      const problem = problems.get(row) || "";
      const edited = el("td", { className: "modify" + (problem ? " wrong" : ""), title: problem }, modify, el("div", { textContent: problem }));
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
  function write(row) {
    const found = check(row);
    if (!found.error) host.postMessage({ write: { name: row.name, value: found.value } });
  }
  function paintValues() {
    const rows = config.tables[table].rows;
    for (const cell of $("rows").querySelectorAll("td.value")) {
      const row = rows[+cell.dataset.row], error = errors[row.name];
      const live = monitoring && connected && row.name in values;
      cell.textContent = !monitoring ? "" : error ? "?" : types.show(values[row.name], row.format || "Auto", typeOf(row.name));
      cell.title = error || "";
      cell.className = "value" + (error ? " error" : live ? values[row.name] === true ? " live true" : " live" : "");
    }
  }

  // ---- trends ----
  function drawTrends() {
    unsuggest();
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
    for (const name of list) if (name && !trend.variables.includes(name)) trend.variables.push(name);
    changed(); drawTrends();
  }
  function paintTrends() {
    const color = getComputedStyle(document.body).color, grid = "rgba(128,128,128,0.25)";
    const plot = $("charts").querySelector(".plot"), trend = config.trends[chart];
    if (!plot) return;
    const data = trend.variables.map(name => {
      const points = history[name] || [];
      return { name: name.replaceAll('"', ""), x: points.map(p => p[0] - now), y: points.map(p => p[1]),
        type: "scatter", mode: "lines", line: { shape: "hv", width: 1.6 } };
    });
    Plotly.react(plot, data, { margin: { l: 48, r: 10, t: 8, b: 32 }, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: { color }, showlegend: true, legend: { orientation: "h", y: 1.15 }, uirevision: `${trend.name}:${config.span}`,
      xaxis: { range: [-config.span, 0], title: { text: "seconds before now" }, gridcolor: grid },
      yaxis: { gridcolor: grid, autorange: true } }, { displaylogo: false, responsive: true });
  }
  setInterval(() => { if (dirty && !paused) { dirty = false; paintTrends(); } }, 500);

  // ---- the top bar ----
  function status(kind, text) {
    $("dot").className = `dot ${kind}`;
    $("status").textContent = $("status").title = text;
    $("connect").textContent = wanted ? "Disconnect" : "Connect";
  }
  function message(text, good) {
    $("message").hidden = !text;
    $("message").textContent = text || "";
    $("message").className = good ? "good" : "";
  }
  function connect() {
    config.url = $("url").value.trim();
    if (!config.url) return;
    wanted = true; connected = false; browsed = null;
    for (const name in history) delete history[name];
    for (const name in values) delete values[name];
    message(""); status("busy", "connecting…"); keep(); watch();
    host.postMessage({ connect: config.url });
  }
  function presets(list, found) {
    const options = [el("option", { value: "", textContent: "data source…" }),
      ...list.map(p => el("option", { value: p.url, textContent: p.label }))];
    if (found) options.push(el("optgroup", { label: "found by the scan" }, ...found.map(p => el("option", { value: p.url, textContent: p.label }))));
    $("preset").replaceChildren(...options);
  }

  let known = [];
  $("connect").onclick = () => { if (wanted) { wanted = false; host.postMessage({ disconnect: true }); } else connect(); };
  $("url").onkeydown = e => { if (e.key === "Enter") connect(); };
  $("preset").onchange = () => { if ($("preset").value) { $("url").value = $("preset").value; connect(); } };
  $("scan").onclick = () => { $("scan").disabled = true; message("scanning…", true); host.postMessage({ scan: $("url").value.trim() }); };
  $("save").onclick = () => host.postMessage({ save: config });
  $("load").onclick = () => host.postMessage({ load: true });
  $("search").oninput = drawVariables;
  $("browse").onclick = () => connected ? host.postMessage({ browse: true }) : message("connect first");
  $("to-watch").onclick = () => {
    const rows = config.tables[table].rows;
    for (const name of chosen) if (!rows.some(r => r.name === name)) rows.push({ name, format: "Auto" });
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
  $("modify").onclick = () => config.tables[table].rows.filter(r => r.apply && r.modify).forEach(write);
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
  $("span").onchange = () => { config.span = +$("span").value; keep(); paintTrends(); };

  addEventListener("message", ({ data: m }) => {
    if (m.setup) { known = m.setup.presets; presets(known); adopt(m.setup.config); drawVariables(); connect(); }
    if (m.load) { adopt(m.load); message("config loaded", true); connect(); }
    if (m.names) { folder = m.names; drawVariables(); drawTables(); }
    if (m.source && wanted) {
      connected = true; writable = m.source.writable;
      status("good", `connected: ${m.source.what}`); message(""); drawTables();
      host.postMessage({ browse: true });
    }
    if (m.browse) { browsed = m.browse; drawVariables(); drawTables(); }
    if (m.written) for (const row of config.tables.flatMap(t => t.rows)) {
      if (row.name === m.written.name) complain(row, m.written.error && `not written: ${m.written.error}`);
    }
    if (m.error && wanted) { connected = false; status("bad", "not connected"); message(m.error); paintValues(); }
    if (m.message) { message(m.message, m.good); $("scan").disabled = false; }
    if (m.found) {
      $("scan").disabled = false;
      presets(known, m.found);
      message(m.found.length ? `found ${m.found.length}: choose one in "data source…"` : `no OPC UA server on ${m.hosts.join(", ")}`, m.found.length > 0);
    }
    if (m.disconnected) { connected = false; status("", "not connected"); paintValues(); }
    if (m.values && wanted) {
      for (const name in values) delete values[name];
      for (const name in errors) delete errors[name];
      Object.assign(values, m.values); Object.assign(errors, m.errors);
      now = m.t;
      for (const [name, value] of Object.entries(m.values)) {
        if (typeof value !== "number" && typeof value !== "boolean") continue;
        const points = history[name] ||= [];
        points.push([m.t, Number(value)]);
        while (points.length && points[0][0] < m.t - LONGEST) points.shift();
      }
      dirty = true;
      paintValues();
    }
  });
  host.postMessage({ ready: true });
})();
