"use strict";
// The page of the shared libraries (libraries.js): a row for each block, a column for each PLC.
(() => {
  const host = acquireVsCodeApi();
  const root = document.getElementById("page");
  let state = JSON.parse(document.getElementById("data").textContent), search = "", busy = false;
  const at = state.at || {}, edited = new Map();  // reference -> {PLC: Set of names}, not applied yet
  const esc = t => String(t ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  const saved = library => Object.fromEntries(state.plcs.map(p => [p, new Set((library.picks[p] || (library.picks[p] === null ? library.blocks.map(b => b.name) : [])).filter(n => library.blocks.some(b => b.name === n)))]));
  const picked = library => edited.get(library.reference) || saved(library);
  const differs = library => edited.has(library.reference) && state.plcs.some(p => { const a = saved(library)[p], b = edited.get(library.reference)[p]; return a.size !== b.size || [...a].some(n => !b.has(n)); });
  // what comes along: name -> the block that needs it
  function needed(library, names) {
    const found = new Map(), waiting = [...names], by = new Map(library.blocks.map(b => [b.name, b]));
    while (waiting.length) {
      const name = waiting.pop();
      for (const other of by.get(name)?.needs || []) if (!found.has(other)) { found.set(other, name); if (!names.has(other)) waiting.push(other); }
    }
    return found;
  }

  function draw() {
    const several = state.libraries.length > 1 || state.libraries.some(l => l.blocks.length > 12);
    root.innerHTML = `<h2><b>Shared libraries</b></h2>
<p class="muted">Tick the blocks that a PLC imports. Only these, and what they need, are checked, simulated and sent to TIA with it; the rest of the library stays out. The files stay where they are.</p>
<div class="bar"><button data-do="add" class="${state.libraries.length ? "" : "primary"}">Import a library…</button>${several ? `<input type="search" id="search" placeholder="Find a block" aria-label="Find a block" value="${esc(search)}">` : ""}</div>
${state.libraries.map(library).join("") || `<p>This project uses no library yet. PLC Proof brings some (TCP, MQTT); any folder of SCL files can be one.</p>`}`;
    root.querySelectorAll("button, input[type=checkbox]").forEach(e => { if (busy) e.disabled = true; });
    root.querySelectorAll("input[data-half]").forEach(e => { e.indeterminate = true; });
  }

  function library(one, n) {
    const picks = picked(one), needs = Object.fromEntries(state.plcs.map(p => [p, needed(one, picks[p])])), changed = differs(one);
    const own = !one.reference.startsWith("library:"), rows = one.blocks.filter(b => !search || `${b.name} ${b.says}`.toLowerCase().includes(search.toLowerCase()));
    const cell = (b, p) => {
      const on = picks[p].has(b.name), by = !on && needs[p].get(b.name);
      return `<td class="pick"><input type="checkbox" data-n="${n}" data-plc="${esc(p)}" data-name="${esc(b.name)}" ${on ? "checked" : by ? "data-half" : ""} aria-label="${esc(b.name)} in ${esc(p)}"${by ? ` title="comes along: ${esc(by)} needs it"` : ""}>${by ? `<div class="needed">needed</div>` : ""}
${b.kind === "FB" && (on || by) && !changed ? `<div><a data-do="instance" data-plc="${esc(p)}" data-of="${esc(b.name)}" tabindex="0" role="button" title="New instance data block of ${esc(b.name)} in ${esc(p)}">+ DB</a></div>` : ""}</td>`;
    };
    return `<div class="library${one.reference === at.reference ? " at" : ""}" data-library="${n}"><h2><b>${esc(one.name)}</b><span class="muted">${esc(one.reference)}</span>
${own && one.there ? ["FB", "FC", "UDT"].map(k => `<button data-do="make" data-n="${n}" data-kind="${k}" title="A new ${k} in this library's folder">New ${k}…</button>`).join("") : ""}
<button data-do="remove" data-n="${n}" title="For every PLC. Its files are not deleted">Remove</button></h2>
${!one.there ? `<p class="bad">Its folder is not there: ${esc(one.path)}</p>` : !one.blocks.length ? `<p class="muted">No blocks in it yet.</p>` : `<table><thead><tr><th>Block</th><th>Type</th><th>What it is</th>
${state.plcs.map(p => `<th class="pick${p === at.plc ? " on" : ""}">${esc(p)}<br><a data-do="all" data-n="${n}" data-plc="${esc(p)}" tabindex="0" role="button">${picks[p].size === one.blocks.length ? "none" : "all"}</a></th>`).join("")}</tr></thead><tbody>
${rows.map(b => `<tr class="${state.plcs.some(p => picks[p].has(b.name) || needs[p].has(b.name)) ? "" : "none"}"><td><a data-do="open" data-file="${esc(b.file)}" tabindex="0" role="button">${esc(b.name)}</a></td><td>${esc(b.kind)}</td><td class="says muted">${esc(b.says)}</td>${state.plcs.map(p => cell(b, p)).join("")}</tr>`).join("")}
</tbody></table>
<div class="bar"><button data-do="apply" data-n="${n}" class="primary"${changed ? "" : " disabled"}>Apply</button><button data-do="undo" data-n="${n}"${changed ? "" : " disabled"}>Undo</button>
<span class="muted">${changed ? "Not applied yet. " : ""}A block that a PLC no longer imports is deleted from the TIA project with the next push, which asks first.</span></div>`}</div>`;
  }

  const ask = message => { busy = true; draw(); host.postMessage(message); };
  const edit = (one, plc, change) => {
    const now = picked(one);
    change(now[plc]);
    edited.set(one.reference, now);
    draw();
  };
  function press(e) {
    const from = e.target.closest("[data-do]");
    if (!from || from.disabled || busy) return;
    const { n, plc, kind, file, of } = from.dataset, one = state.libraries[n];
    if (from.dataset.do === "undo") { edited.delete(one.reference); draw(); }
    else if (from.dataset.do === "all") edit(one, plc, names => { const all = names.size === one.blocks.length; names.clear(); if (!all) one.blocks.forEach(b => names.add(b.name)); });
    else if (from.dataset.do === "apply") ask({ type: "apply", picks: { reference: one.reference, plcs: Object.fromEntries(state.plcs.map(p => [p, [...picked(one)[p]]])) } });
    else ask({ type: from.dataset.do, reference: one?.reference, library: one && { reference: one.reference, path: one.path }, plc, kind, file, of });
  }
  root.addEventListener("click", press);
  root.addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && e.target.matches("a[data-do]")) { e.preventDefault(); press(e); } });
  root.addEventListener("change", e => {
    const { n, plc, name } = e.target.dataset;
    if (name) edit(state.libraries[n], plc, names => e.target.checked ? names.add(name) : names.delete(name));
  });
  root.addEventListener("input", e => {
    if (e.target.id !== "search") return;
    search = e.target.value;
    draw();
    const box = document.getElementById("search");
    box.focus(); box.setSelectionRange(search.length, search.length);
  });
  addEventListener("message", ({ data }) => {
    if (data.state) {
      state = data.state;
      for (const reference of [...edited.keys()]) { const one = state.libraries.find(l => l.reference === reference); if (!one || !differs(one)) edited.delete(reference); }
    }
    if (data.done) busy = false;
    draw();
  });
  draw();
  root.querySelector(".library.at")?.scrollIntoView({ block: "start" });
})();
