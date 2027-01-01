"use strict";
// Draws the side bar (sidebar.js) and tells what was clicked. It decides nothing: rows, menus and states come from there.
(() => {
  const host = acquireVsCodeApi(), side = document.getElementById("side");
  let stages = [], jobs = {}, menu;
  const held = new Map();  // stage -> what it shows
  const el = (tag, set, ...children) => { const made = Object.assign(document.createElement(tag), set); made.append(...children.filter(c => c !== undefined && c !== null)); return made; };
  const icon = (name, color, more = "") => { const made = el("span", { className: `icon ${name === "loading" ? "spin" : ""} ${more}`, textContent: ICONS[name] ? String.fromCodePoint(parseInt(ICONS[name], 16)) : "" }); made.setAttribute("aria-hidden", "true"); if (color) made.style.color = color; return made; };
  // the extension's own icon (icon.svg)
  const brand = () => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("class", "brand"); svg.setAttribute("aria-hidden", "true");
    for (const d of ["M5.5 3h13A2.5 2.5 0 0 1 21 5.5v13a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 18.5v-13A2.5 2.5 0 0 1 5.5 3z", "M3 8h18M9 12l-2.5 2.5L9 17M15 12l2.5 2.5L15 17"]) {
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path"); path.setAttribute("d", d); svg.append(path);
    }
    return svg;
  };
  const ask = document.getElementById("ask");
  ask.append(brand(), el("span", {}, el("b", { textContent: "Ask the AI Assistant" }), el("small", { textContent: "reads, edits and checks code" })), icon("arrow-right"));
  ask.onclick = () => host.postMessage({ ask: true });
  const MARK = { ok: "pass", bad: "error", now: "loading", todo: "circle-large-outline", run: "loading", wait: "bell-dot", off: "circle-slash" };

  const time = ms => { const s = Math.max(0, Math.round(ms / 1000)); return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`; };
  function jobBox(name) {
    const box = el("div", { className: "job-place" }), job = jobs[name];
    box.dataset.job = name;
    if (!job) return box;
    const running = job.state === "run" || job.state === "wait";
    const clock = el("time", { textContent: running ? time(Date.now() - job.began) : new Date(job.ended).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) });
    if (running) clock.dataset.began = job.began;
    const button = (label, message, primary) => el("button", { textContent: label, className: primary ? "primary" : "", onclick: event => { event.stopPropagation(); host.postMessage(message); } });
    const does = el("div", { className: "do" }, ...(job.fixes || []).map((label, at) => button(label, { fix: name, at }, at === 0)),
      job.steps ? button("Details", { details: true }) : null, running ? null : button("Dismiss", { dismiss: name }));
    const said = el("span", { className: "said", textContent: job.text });
    said.setAttribute("role", "status");
    box.append(el("div", { className: `job ${job.state}` },
      job.phases.length ? el("div", { className: "phases" }, ...job.phases.map(([label, state]) => el("span", { className: state }, icon(state === "now" && job.state === "wait" ? "bell-dot" : MARK[state]), label))) : null,
      el("div", { className: "line" }, icon(MARK[job.state]), said, clock), does.childNodes.length ? does : null));
    return box;
  }

  const closeMenu = () => { menu?.remove(); menu = undefined; };
  function openMenu(row, x, y) {
    closeMenu();
    const entries = [...(row.inline || []), ...(row.menu || [])].filter((e, n, all) => e.entries || all.findIndex(o => o.command === e.command) === n);
    if (!entries.length) return;
    menu = el("div", { className: "menu" });
    menu.setAttribute("role", "menu");
    const one = (e, sub) => { const b = el("button", { textContent: e.label, className: sub ? "sub" : "", onclick: () => { closeMenu(); host.postMessage({ key: row.key, action: e.command }); } }); b.setAttribute("role", "menuitem"); return b; };
    let group;
    for (const e of entries) {
      if (group !== undefined && group !== (e.group || "sub")) menu.append(el("hr"));
      group = e.group || "sub";
      if (e.entries) menu.append(el("small", { textContent: e.label }), ...e.entries.map(s => one(s, true))); else menu.append(one(e));
    }
    document.body.append(menu);
    menu.style.left = `${Math.max(4, Math.min(x, innerWidth - menu.offsetWidth - 6))}px`;
    menu.style.top = `${Math.max(4, Math.min(y, innerHeight - menu.offsetHeight - 6))}px`;
    menu.querySelector("button").focus();
    menu.onkeydown = event => {
      const all = [...menu.querySelectorAll("button")], at = all.indexOf(document.activeElement);
      if (event.key === "Escape") { closeMenu(); focusKey(row.key); }
      else if (event.key === "ArrowDown" || event.key === "ArrowUp") all[(at + (event.key === "ArrowDown" ? 1 : all.length - 1)) % all.length].focus();
      else return;
      event.preventDefault(); event.stopPropagation();
    };
  }

  function acts(row) {
    const button = (label, name, run) => { const b = el("button", { title: label, tabIndex: -1, textContent: ICONS[name] ? String.fromCodePoint(parseInt(ICONS[name], 16)) : label, onclick: event => { event.stopPropagation(); run(event); } }); b.setAttribute("aria-label", label); return b; };
    const all = (row.inline || []).map(e => button(e.label, e.icon, () => host.postMessage({ key: row.key, action: e.command })));
    if (row.menu?.length) all.push(button("More\u2026", "ellipsis", event => openMenu(row, event.clientX, event.clientY)));
    return all.length ? el("span", { className: "acts" }, ...all) : null;
  }

  const toggle = row => host.postMessage({ key: row.key, toggle: !row.open });
  function wire(line, row, depth, name) {
    Object.assign(line, { tabIndex: -1, title: row.tip || "" });
    line.dataset.key = row.key;
    line.setAttribute("role", "treeitem"); line.setAttribute("aria-level", depth + 1); line.setAttribute("aria-label", name);
    if (row.folds) line.setAttribute("aria-expanded", row.open);
    line.onclick = event => {
      line.focus();
      if (row.runs && !event.target.classList.contains("fold")) { host.postMessage({ key: row.key, run: true }); if (row.folds && !row.open) toggle(row); }
      else if (row.folds) toggle(row);
    };
    line.oncontextmenu = event => { event.preventDefault(); openMenu(row, event.clientX, event.clientY); };
    line.row = row;
    return line;
  }
  const fold = row => { const made = el("span", { className: "fold", textContent: row.folds ? String.fromCodePoint(parseInt(ICONS[row.open ? "chevron-down" : "chevron-right"], 16)) : "" }); made.setAttribute("aria-hidden", "true"); return made; };

  // Forms. Each stays the same node for as long as the page lives: a stage is drawn anew while somebody types
  const forms = new Map();
  function drawForm(set) {
    let form = forms.get(set.id);
    if (!form) {
      const inputs = set.fields.map(f => el("input", { name: f.name, type: f.secret ? "password" : "text", spellcheck: false, autocomplete: f.fill || "off" }));
      const note = el("div", { className: "note" }), said = el("div", { className: "bad" }), button = el("button", { type: "submit" });
      said.setAttribute("role", "alert");
      const node = el("form", { className: "login" }, note, ...set.fields.map((f, n) => el("label", {}, el("span", { textContent: f.label }), inputs[n])), said, button);
      node.onsubmit = event => {
        event.preventDefault();
        said.textContent = ""; button.disabled = true; button.textContent = "One moment\u2026";
        host.postMessage({ form: set.id, values: Object.fromEntries(inputs.map(i => [i.name, i.type === "password" ? i.value : i.value.trim()])) });
        for (const input of inputs) if (input.type === "password") input.value = "";
      };
      forms.set(set.id, form = { node, inputs, note, said, button });
    }
    form.name = set.button; form.note.textContent = set.note || "";
    if (!form.button.disabled) form.button.textContent = set.button;
    set.fields.forEach((f, n) => { form.inputs[n].required = !!f.required; form.inputs[n].placeholder = f.hint || ""; if (f.value && !form.inputs[n].value && document.activeElement !== form.inputs[n]) form.inputs[n].value = f.value; });
    return form.node;
  }
  function answered({ form: id, failed }) {
    const form = forms.get(id);
    if (!form) return;
    form.button.disabled = false; form.button.textContent = form.name; form.said.textContent = failed;
    if (failed) form.inputs.find(i => i.type === "password")?.focus(); else for (const input of form.inputs) input.value = "";
  }
  const clockOf = at => { const d = new Date(at), today = d.toDateString() === new Date().toDateString(); return d.toLocaleString([], { ...(today ? {} : { month: "short", day: "numeric" }), hour: "2-digit", minute: "2-digit" }); };

  // a row's list. Its stage is not drawn anew while it has the focus: an open list would close
  function list(row) {
    const made = el("select", { onchange: () => { host.postMessage({ key: row.key, select: made.value }); made.blur(); } },
      ...row.select.options.map(o => el("option", { value: o.value, textContent: o.label })));
    made.value = row.select.value;
    made.setAttribute("aria-label", row.label);
    for (const type of ["click", "keydown"]) made.addEventListener(type, event => event.stopPropagation());
    made.addEventListener("blur", () => { const id = made.closest("section")?.id.slice(6); if (waiting.delete(id)) setTimeout(() => drawStage(id)); });
    return made;
  }
  const waiting = new Set();

  function draw(row, depth) {
    if (row.form) return [drawForm(row.form)];
    if (row.flow) return [el("div", { className: "flow", title: row.tip }, ...row.flow.map(part => part.node ? el("b", {}, part.node)
      : el("span", { className: part.mark || "" }, "\u2192", el("i", { textContent: part.text }))))];
    const line = el("div", { className: `row${row.group ? " group" : ""}${row.button ? " button" : ""}` }, fold(row), row.icon ? icon(row.icon, row.color) : null, el("span", { className: `label${row.strong ? " strong" : ""}`, textContent: row.label }),
      row.select ? list(row) : el("span", { className: "text", textContent: [row.at && clockOf(row.at), row.text].filter(Boolean).join(" \u00b7 ") }), row.problems ? el("span", { className: `problems${row.problems.bad ? " bad" : ""}`, textContent: row.problems.count, title: row.problems.bad ? "errors" : "warnings" }) : null, acts(row));
    line.style.paddingLeft = `${4 + depth * 10}px`;
    wire(line, row, depth + 1, `${row.label} ${row.text}`);
    return [line, ...(row.job ? [jobBox(row.job)] : []), ...(row.rows || []).flatMap(r => draw(r, depth + 1))];
  }

  function drawStage(id) {
    const stage = held.get(id), old = document.getElementById(`stage-${id}`);
    if (!stage) return old;
    if (old && document.activeElement?.tagName === "SELECT" && old.contains(document.activeElement)) { waiting.add(id); return old; }
    const row = { ...stage, folds: id !== "none", tip: stage.text };
    const head = el("div", { className: "head" }, fold(row), icon(stage.icon, stage.color), el("span", { className: "label", textContent: stage.label }), el("span", { className: "text", textContent: stage.text || "" }), acts(row));
    wire(head, row, 0, `${stage.label} ${stage.text || ""}`);
    const made = el("section", { className: `panel ${id}`, id: `stage-${id}` }, head, ...stage.rows.flatMap(r => draw(r, 0)));
    if (old) old.replaceWith(made);
    return made;
  }

  const lines = () => [...side.querySelectorAll("[data-key]")];
  function focusKey(key) { const line = lines().find(l => l.dataset.key === key); line?.focus(); return line; }
  function keepOneTab() { const all = lines(), now = all.find(l => l === document.activeElement) || all[0]; for (const l of all) l.tabIndex = l === now ? 0 : -1; }

  side.addEventListener("focusin", keepOneTab);
  side.addEventListener("keydown", event => {
    const line = event.target.closest?.("[data-key]");
    if (!line || ["BUTTON", "INPUT"].includes(event.target.tagName)) return;
    const all = lines(), at = all.indexOf(line), row = line.row;
    if (event.key === "ArrowDown") all[at + 1]?.focus();
    else if (event.key === "ArrowUp") all[at - 1]?.focus();
    else if (event.key === "Home") all[0].focus();
    else if (event.key === "End") all.at(-1).focus();
    else if (event.key === "ArrowRight" && row.folds && !row.open || event.key === "ArrowLeft" && row.folds && row.open) toggle(row);
    else if (event.key === "ArrowLeft") all.slice(0, at).reverse().find(l => +l.getAttribute("aria-level") < +line.getAttribute("aria-level"))?.focus();
    else if (event.key === "Enter" || event.key === " ") row.runs ? host.postMessage({ key: row.key, run: true }) : row.folds && toggle(row);
    else if (event.key === "ContextMenu" || event.key === "F10" && event.shiftKey) { const box = line.getBoundingClientRect(); openMenu(row, box.left + 30, box.bottom); }
    else return;
    event.preventDefault();
  });
  addEventListener("pointerdown", event => { if (menu && !menu.contains(event.target)) closeMenu(); });
  addEventListener("blur", closeMenu);

  addEventListener("message", ({ data }) => {
    if (data.ask !== undefined) ask.hidden = !data.ask;
    if (data.welcome) {
      ask.hidden = true;
      stages = []; held.clear();
      side.replaceChildren(el("div", { className: "start" }, ...data.welcome.map(part => part.command
        ? el("button", { textContent: part.label, onclick: () => host.postMessage({ start: true, command: part.command }) }) : el("div", { textContent: part.text }))));
      return;
    }
    if (data.form) return answered(data);
    const typing = document.activeElement?.closest?.("form.login") && document.activeElement;
    const focused = document.activeElement?.dataset?.key, scroll = document.scrollingElement.scrollTop;
    if (data.jobs) {
      jobs = data.jobs;
      if (!data.stage) for (const place of side.querySelectorAll("[data-job]")) place.replaceWith(jobBox(place.dataset.job));
    }
    if (data.stages && data.stages.join() !== stages.join()) {
      stages = data.stages;
      for (const id of [...held.keys()]) if (!stages.includes(id)) held.delete(id);
      side.replaceChildren(...stages.map(drawStage).filter(Boolean));
    }
    if (data.stage && stages.includes(data.stage.id)) {
      const { id } = data.stage, there = document.getElementById(`stage-${id}`);
      held.set(id, data.stage);
      const made = drawStage(id);
      if (!there) { const next = stages.slice(stages.indexOf(id) + 1).map(s => document.getElementById(`stage-${s}`)).find(Boolean); side.insertBefore(made, next || null); }
    }
    document.scrollingElement.scrollTop = scroll;
    if (typing && typing.isConnected && document.activeElement !== typing) typing.focus();
    if (focused && document.activeElement?.dataset?.key !== focused) focusKey(focused);
    keepOneTab();
  });
  setInterval(() => { for (const clock of side.querySelectorAll("time[data-began]")) clock.textContent = time(Date.now() - clock.dataset.began); }, 1000);
  host.postMessage({ ready: true });
})();
