"use strict";
// The work area: one tab per opened object, each with its editor, and the monitor when asked for.
//   const bench = Workbench(tabs, body, monitorView, { canWatch, watch, status, find, changed })
//   bench.open(id, path, label); bench.monitor(); bench.refresh()
function Workbench(tabs, body, monitorView, { canWatch, watch, status, find, pathOf, monitorShown, monitorActive }) {
  // inside the VS Code extension: the files are where code is edited, so it is only shown here
  const tell = message => HOSTED && parent.postMessage({ tia: message }, "*");
  const node = (tag, props = {}, ...children) => {
    const element = Object.assign(document.createElement(tag), props);
    element.append(...children);
    return element;
  };
  // pages that are not one object of the project; the first three show (parts of) the monitor
  const MONITOR = "monitor", WATCH = "watch", TRENDS = "trends", TAGS = "tags";
  const PAGES = { [MONITOR]: "Online & monitor", [WATCH]: "Watch table", [TRENDS]: "Trends", [TAGS]: "PLC tags" };
  const ofMonitor = path => [MONITOR, WATCH, TRENDS].includes(path);
  const opened = new Map();  // path -> {label, pane, dirty, goTo}
  let current = null, saving = null;
  const start = node("div", { className: "start" },
    node("h3", { textContent: "PLC Workbench" }),
    node("p", { textContent: "Open an object from the project tree to view or edit it, or go online." }),
    node("button", { className: "primary", textContent: "Online & monitor", onclick: () => monitor() }));
  body.prepend(start);

  async function call(path, data) {
    const reply = await fetch(path, data === undefined ? {} :
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
    const out = await reply.json();
    if (!reply.ok) throw new Error(out.error);
    return out;
  }

  function activate(path) {
    current = path;
    start.hidden = path !== null;
    monitorView.classList.toggle("hidden", !ofMonitor(path));
    if (ofMonitor(path)) monitorView.dataset.page = path;
    for (const [key, tab] of opened) if (tab.pane) tab.pane.classList.toggle("hidden", key !== path);
    drawTabs();
    monitorActive(path);
    if (ofMonitor(path)) monitorShown();
  }
  function drawTabs() {
    tabs.replaceChildren(...[...opened].map(([path, tab]) => {
      const close = node("span", { className: "close", textContent: "×", title: "close" });
      close.onclick = e => { e.stopPropagation(); shut(path); };
      const element = node("button", { className: "etab" + (path === current ? " active" : ""), title: path },
        (tab.dirty ? "● " : "") + tab.label, close);
      element.onclick = () => activate(path);
      return element;
    }));
  }
  // ---- tag collisions of the open tables, in the top bar ----
  const chip = document.getElementById("conflicts");
  let known = new Set(), next = 0;
  const flash = element => {  // restart the animation
    element.classList.remove("flash");
    void element.offsetWidth;
    element.classList.add("flash");
  };
  const rank = f => f.severity === "error" ? 0 : /shares memory/.test(f.message) ? 1 : 2;
  const collisions = () => [...opened].flatMap(([path, tab]) => (tab.found || []).map(f => ({ path, tab, ...f })))
    .sort((a, b) => rank(a) - rank(b));
  function showConflicts() {
    const found = collisions(), errors = found.filter(f => f.severity === "error").length;
    const messages = found.map(f => `${f.tab.label}, row ${f.row + 1}: ${f.message}`);
    chip.classList.toggle("hidden", !found.length);
    chip.classList.toggle("error", errors > 0);
    if (found.length) {
      const first = found[0];
      chip.textContent = `⚠ ${first.message}${found.length > 1 ? `  (+${found.length - 1} more)` : ""}`;
      chip.title = `${messages.join("\n")}\nClick to go to the row.`;
      if (messages.some(m => !known.has(m))) flash(chip);
    }
    known = new Set(messages);
  }
  chip.onclick = () => {  // to each collision in turn
    const found = collisions();
    if (!found.length) return;
    const one = found[next++ % found.length];
    activate(one.path);
    const row = one.tab.pane.querySelectorAll("table.grid tbody tr")[one.row];
    if (!row) return;
    row.scrollIntoView({ block: "nearest" });
    flash(row);
  };

  async function shut(path) {
    const tab = opened.get(path);
    if (tab.dirty && !await Dialogs.confirm(`Throw away the unsaved changes to ${tab.label}?`)) return;
    tab.pane?.remove();
    opened.delete(path);
    showConflicts();
    activate(current === path ? [...opened.keys()].pop() ?? null : current);
  }
  // a page of its own that already shows the watch table is not left for the combined one
  // "wanted" is "watch" or "trends" when only that part is needed; the combined page has both, so it stays
  function monitor(wanted = ofMonitor(current) ? current : MONITOR) {
    show(current === MONITOR ? MONITOR : wanted);
  }
  function show(page) {
    if (page === TAGS) return tags();
    if (!opened.has(page)) opened.set(page, { label: PAGES[page] });
    activate(page);
  }

  // every tag of every table, to search and to watch; a table's name opens its editor
  async function fillTags(tab) {
    const found = [];
    const walk = async nodes => {
      for (const entry of nodes) {
        if (entry.icon === "tags" && entry.id !== undefined) {
          const object = await call("/api/object?id=" + encodeURIComponent(entry.id));
          if (object.tags && object.edit) found.push({ entry, object });
        }
        await walk(entry.children || []);
      }
    };
    await walk((await call("/api/tree")).nodes);
    const rows = node("tbody", {}, ...found.flatMap(({ entry, object }) => object.tags.map(([name, type, address, comment]) => {
      const edit = node("button", { textContent: object.edit.table, title: "edit this table",
        onclick: () => open(entry.id, pathOf(entry.id), object.edit.table) });
      return node("tr", {}, ...[name, type, address, comment].map(v => node("td", { textContent: v })),
        node("td", {}, edit), node("td", {}, watchButton(name)));
    })));
    const filter = node("input", { placeholder: "filter by name, type, address or comment", size: 40,
      oninput: () => [...rows.children].forEach(r => r.hidden = !r.textContent.toLowerCase().includes(filter.value.toLowerCase())) });
    tab.pane.replaceChildren(node("h3", { textContent: "PLC tags" }),
      found.length ? bar(filter, node("span", { textContent: `${rows.children.length} tags in ${found.length} tables` })) : node("p", { textContent: "Load a project to see its tags." }),
      node("table", {}, node("thead", {}, node("tr", {}, ...["Name", "Data type", "Address", "Comment", "Table", ""].map(h => node("th", { textContent: h })))), rows));
  }
  async function tags() {
    if (!opened.has(TAGS)) {
      const tab = { label: PAGES[TAGS], pane: node("div", { className: "pane" }), dirty: false };
      opened.set(TAGS, tab);
      body.append(tab.pane);
    }
    activate(TAGS);
    try { await fillTags(opened.get(TAGS)); }
    catch (error) { opened.get(TAGS)?.pane.replaceChildren(node("p", { textContent: error.message })); }
  }
  const dirty = (tab, value = true) => { if (tab.dirty !== value) { tab.dirty = value; drawTabs(); } };

  // ---- editors ----
  async function save(tab, change) {
    if (change.kind === "tags") {
      let found;
      try { found = await tab.check(); } catch (error) { return status("failed", [error.message]); }
      const listed = list => list.map(f => `Row ${f.row + 1}: ${f.message}`).join("\n");
      const stop = found.filter(f => f.severity === "error" && !f.overwrite);
      if (stop.length) return Dialogs.tell(`Not saved.\n\n${listed(stop)}`);
      const over = found.filter(f => f.overwrite);
      if (over.length) {
        if (!await Dialogs.confirm(`Conflicts:\n\n${listed(over)}\n\nOverwrite and save anyway? A later row replaces an earlier one of the same name; tags keep the addresses they have. The project is backed up first.`)) return;
        change.force = true;
      }
    }
    if (!change.dry && !change.force && !await Dialogs.confirm("Save into the TIA project?\n\nThe project is backed up first. The change is compiled and saved only if there are no errors. The PLC is not downloaded.")) return;
    try {
      await call("/api/edit", change);
    } catch (error) { return status("failed", [error.message]); }
    saving = tab;
    tab.dry = !!change.dry;
    follow();
  }
  async function follow() {
    let job;
    try { job = await call("/api/edit/status"); } catch (error) { return status("failed", [error.message]); }
    status(job.state, job.log.join("\n").replace(/(?<!\.\w{2,3})\s+(?=(?:editor\.\w+ )?Row \d+:)/g, "\n").split("\n").filter(Boolean));
    if (job.state === "working") return setTimeout(follow, 1000);
    if (job.state === "done" && saving && !saving.dry) { dirty(saving, false); tell({ saved: true }); }
  }
  function goToLine(line) {
    const tab = saving;
    if (!tab?.goTo) return;
    const path = [...opened].find(([, value]) => value === tab)?.[0];
    if (path) activate(path);
    tab.goTo(line);
  }

  function table(headers, rows) {
    return node("table", {}, node("thead", {}, node("tr", {}, ...headers.map(h => node("th", { textContent: h })))), node("tbody", {}, ...rows));
  }
  const watchButton = name => canWatch(name)
    ? node("button", { textContent: "Watch", title: "add to the watch table", onclick: () => watch(name) }) : "";
  const bar = (...children) => node("div", { className: "editbar" }, ...children);
  const saveButton = (object, run) => node("button", { className: "primary", textContent: "Save to project (compile)",
    disabled: !object.editable, title: object.editable ? "" : "load a .ap2x project to save", onclick: run });

  function interfaceTable(object) {
    return table(["Name", "Data type", "Start value", "Comment", ""], object.members.map(m => {
      if (m.section) return node("tr", { className: "section" }, node("td", { colSpan: 5, textContent: m.section }));
      const name = node("td", { textContent: m.name });
      name.style.paddingLeft = `${6 + 16 * m.depth}px`;
      return node("tr", {}, name, ...[m.type, m.start, m.comment].map(v => node("td", { textContent: v })), node("td", {}, watchButton(m.path)));
    }));
  }

  function codeEditor(tab, object) {
    const change = dry => ({ kind: "source", suffix: object.edit.suffix, text: code.text.value, dry });
    const code = SclEditor(object.source, { readOnly: !object.editable, lint: object.edit.suffix !== ".awl",
      changed: value => dirty(tab, value !== object.source.replace(/\r\n/g, "\n")),
      check: async text => (await call("/api/check", { text })).diagnostics });
    tab.goTo = code.goTo;
    const parts = [bar(saveButton(object, () => save(tab, change(false))),
      node("button", { textContent: "Check with TIA", disabled: !object.editable,
        title: "import and compile in TIA Portal without saving (takes about half a minute)", onclick: () => save(tab, change(true)) }),
      code.summary)];
    if (object.members?.length) parts.push(node("details", {}, node("summary", { textContent: "Interface" }), interfaceTable(object)));
    parts.push(code.element, code.problems);
    return parts;
  }

  function tagEditor(tab, object) {
    const rows = node("tbody");
    const addRow = (name = "", type = "Bool", address = "", comment = "") => {
      const fields = [name, type, address, comment].map(value => node("input", { value, readOnly: !object.editable }));
      fields.forEach(f => f.oninput = () => { dirty(tab); recheck(); });
      const remove = node("button", { textContent: "✕", title: "delete the tag", disabled: !object.editable });
      const row = node("tr", {}, ...fields.map(f => node("td", {}, f)), node("td", {}, watchButton(name)), node("td", {}, remove));
      row.dataset.original = name;
      remove.onclick = () => { row.remove(); dirty(tab); recheck(); };
      rows.append(row);
      return fields[0];
    };
    let timer;
    const recheck = () => { clearTimeout(timer); timer = setTimeout(() => tab.check().catch(() => {}), 300); };
    // names and addresses that collide, marked while typing
    tab.check = async () => {
      const found = (await call("/api/check-tags", { table: object.edit.table, rows: change().rows })).conflicts;
      const before = tab.found || [];
      tab.found = found;
      showConflicts();
      [...rows.children].forEach((row, number) => {
        const mine = found.filter(f => f.row === number);
        row.classList.toggle("bad", mine.some(f => f.severity === "error"));
        row.classList.toggle("warn", mine.length > 0 && mine.every(f => f.severity === "warning"));
        row.title = mine.map(f => f.message).join("\n");
        if (mine.length && !before.some(f => f.row === number)) flash(row);
      });
      return found;
    };
    object.tags.forEach(t => addRow(...t));
    recheck();
    const change = () => ({ kind: "tags", table: object.edit.table, rows: [...rows.children].map(row => {
      const [name, type, address, comment] = [...row.querySelectorAll("input")].map(i => i.value);
      return { original: row.dataset.original, name, type, address, comment };
    }) });
    return [bar(saveButton(object, () => save(tab, change())),
        node("button", { textContent: "+ Tag", disabled: !object.editable, onclick: () => { addRow().focus(); dirty(tab); } })),
      node("table", { className: "grid" }, node("thead", {}, node("tr", {}, ...["Name", "Data type", "Address", "Comment", "", ""].map(h => node("th", { textContent: h })))), rows)];
  }

  function hardwareEditor(tab, object) {
    const port = object.modules.flatMap(m => m.addresses ?? [])[0];
    const field = (value = "", size = 16, placeholder = "") => node("input", { value, size, placeholder, oninput: () => dirty(tab), readOnly: !object.editable });
    const ip = field(port?.address), mask = field(port?.mask);
    const type = field("", 40, "OrderNumber:6ES7 521-1BL00-0AB0/V2.1"), name = field("", 14, "name"), slot = field("", 4, "slot");
    const changed = new Map();
    const filter = node("input", { placeholder: "filter settings", size: 20 });
    const rows = node("tbody", {}, ...object.settings.map(s => {
      const input = s.boolean
        ? node("input", { type: "checkbox", checked: s.value === "True", disabled: !object.editable })
        : node("input", { value: s.value, readOnly: !object.editable });
      input.onchange = () => {
        const value = s.boolean ? String(input.checked) : input.value;
        value.toLowerCase() === s.value.toLowerCase() ? changed.delete(s) : changed.set(s, value);
        dirty(tab);
      };
      return node("tr", {}, node("td", { textContent: s.item }), node("td", { textContent: s.name }), node("td", {}, input));
    }));
    filter.oninput = () => [...rows.children].forEach(r => r.hidden = !r.textContent.toLowerCase().includes(filter.value.toLowerCase()));
    const change = () => ({ kind: "hardware",
      ip: ip.value !== (port?.address ?? "") || mask.value !== (port?.mask ?? "") ? ip.value : "", mask: mask.value,
      settings: [...changed].map(([s, value]) => ({ item: s.item, name: s.name, value })),
      module: type.value || name.value || slot.value ? { type: type.value.trim(), name: name.value.trim(), slot: slot.value.trim() } : null });
    return [bar(saveButton(object, () => save(tab, change()))),
      node("h4", { textContent: "Rack" }),
      table(["Slot", "Module", "Order number / type", "IP address"], object.modules.map(m => node("tr", {},
        ...[m.slot ?? "", m.name, m.type_identifier, (m.addresses ?? []).map(a => `${a.port}: ${a.address}`).join(", ")].map(v => node("td", { textContent: v }))))),
      node("h4", { textContent: `PROFINET interface${port ? " " + port.port : ""}` }),
      bar(node("label", { textContent: "IP address" }), ip, node("label", { textContent: "Subnet mask" }), mask),
      node("h4", { textContent: "Add a module" }),
      bar(type, name, slot),
      node("h4", { textContent: "Settings" }),
      object.settings.length ? node("div", {}, filter, table(["Module", "Setting", "Value"], []), ) : node("p", { textContent: "No settings were read." })]
      .map(part => {
        const empty = part.querySelector?.(":scope > table > tbody:empty");
        if (empty) empty.replaceWith(rows);
        return part;
      });
  }

  function view(tab, object) {
    const head = [node("h3", { textContent: object.title }),
      node("dl", {}, ...object.facts.flatMap(([k, v]) => [node("dt", { textContent: k }), node("dd", { textContent: v })]))];
    const kind = object.edit?.kind;
    const rest = kind === "source" ? codeEditor(tab, object) : kind === "tags" ? tagEditor(tab, object)
      : kind === "hardware" ? hardwareEditor(tab, object)
      : object.members?.length ? [interfaceTable(object)] : [];
    tab.pane.replaceChildren(...head, ...rest);
  }

  async function open(id, path, label) {
    if (opened.has(path)) return activate(path);
    let object, failed;
    try { object = await call("/api/object?id=" + encodeURIComponent(id)); } catch (error) { failed = error; }
    // inside VS Code code has one place, its file: a second view of it would only disagree
    if (HOSTED && object?.edit?.kind === "source") {
      return tell({ edit: { name: object.title.replace(/ \[[^\]]*\]$/, ""), type: object.edit.suffix === ".udt" } });
    }
    const tab = { label, pane: node("div", { className: "pane" }), dirty: false };
    opened.set(path, tab);
    body.append(tab.pane);
    activate(path);
    if (failed) tab.pane.replaceChildren(node("p", { textContent: failed.message }));
    else view(tab, object);
  }

  // after a load or a save: show what the project holds now, but never over unsaved edits
  async function refresh() {
    for (const [path, tab] of [...opened]) {
      if (path === TAGS) { await fillTags(tab).catch(() => {}); continue; }
      if (ofMonitor(path) || tab.dirty) continue;
      const id = find(path);
      if (id === undefined) { tab.pane.remove(); opened.delete(path); continue; }
      try { view(tab, await call("/api/object?id=" + id)); } catch { /* the next refresh tries again */ }
    }
    activate(opened.has(current) ? current : [...opened.keys()].pop() ?? null);
  }

  addEventListener("beforeunload", e => { if ([...opened.values()].some(t => t.dirty)) e.preventDefault(); });
  activate(null);
  return { open, monitor, show, refresh, goToLine };
}
