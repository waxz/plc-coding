"use strict";
// Draws the I/O exchange table (ioeditor.js), which reads, checks and writes the file.
(() => {
  const host = acquireVsCodeApi(), root = document.getElementById("table");
  let plcs = [], rows = [], changed = false;
  const el = (tag, set, ...children) => { const made = Object.assign(document.createElement(tag), set); made.append(...children); return made; };
  const messages = el("div"), saved = el("span", { className: "note" });
  messages.setAttribute("role", "alert");
  let save;

  const range = (end, bytes) => `%${end.area}B${end.byte}${bytes > 1 ? ` \u2026 %${end.area}B${end.byte + bytes - 1}` : ""}`;
  function edited() {
    changed = true;
    save.disabled = false; saved.textContent = "not saved";
    host.postMessage({ check: rows });
  }
  function choice(value, options, set, label) {
    const known = options.includes(value) ? options : [value, ...options];
    const made = el("select", { onchange: () => { set(made.value); edited(); draw(); } }, ...known.map(o => el("option", { value: o, textContent: o })));
    made.value = value;
    made.setAttribute("aria-label", label);
    return made;
  }
  function number(value, min, set, label, then) {
    const made = el("input", { type: "number", min, max: 65535, value, oninput: () => { set(made.value === "" ? NaN : Number(made.value)); edited(); then(); } });
    made.setAttribute("aria-label", label);
    return made;
  }

  function line(row, n) {
    const from = el("td", { className: "range" }), to = el("td", { className: "range" });
    const ranges = () => { const ok = Number.isInteger(row.bytes) && row.bytes > 0; from.textContent = ok ? range(row.from, row.bytes) : ""; to.textContent = ok ? range(row.to, row.bytes) : ""; };
    ranges();
    const end = (side, areas, word) => [el("td", {}, choice(row[side].plc, plcs, v => row[side].plc = v, `row ${n + 1}, ${word} PLC`)),
      el("td", {}, choice(row[side].area, areas, v => row[side].area = v, `row ${n + 1}, ${word} area`)),
      el("td", {}, number(row[side].byte, 0, v => row[side].byte = v, `row ${n + 1}, ${word} byte`, ranges))];
    return el("tr", {}, el("td", { textContent: n + 1 }), ...end("from", ["Q", "M"], "from"), from, ...end("to", ["I", "M"], "to"), to,
      el("td", {}, number(row.bytes, 1, v => row.bytes = v, `row ${n + 1}, bytes`, ranges)),
      el("td", {}, el("button", { textContent: "Remove", onclick: () => { rows.splice(n, 1); edited(); draw(); } })));
  }

  // a new row: the next free bytes of the other PLC's inputs
  function add() {
    const from = plcs[0] || "", to = plcs[1] || from;
    const free = (side, plc, area) => Math.max(100, ...rows.filter(r => r[side].plc === plc && r[side].area === area).map(r => r[side].byte + r.bytes || 0));
    rows.push({ from: { plc: from, area: "Q", byte: free("from", from, "Q") }, to: { plc: to, area: "I", byte: free("to", to, "I") }, bytes: 8 });
    edited(); draw();
  }

  function draw() {
    const head = (text, span) => el("th", { textContent: text, colSpan: span || 1, className: span ? "end" : "" });
    save = el("button", { textContent: "Save", className: "primary", disabled: !changed, onclick: () => host.postMessage({ save: rows }) });
    root.replaceChildren(
      el("h2", { textContent: "I/O exchange between simulated PLCs" }),
      el("p", { className: "note", textContent: "One PLC's outputs or marks become another's inputs, once a cycle. A partner in STOP or not running gives zeros." }),
      el("table", {}, el("thead", {}, el("tr", {}, head(""), head("From", 4), head("To", 4), head(""), head("")),
        el("tr", {}, ...["#", "PLC", "Area", "Byte", "Range", "PLC", "Area", "Byte", "Range", "Bytes", ""].map(t => el("th", { textContent: t })))),
        el("tbody", {}, ...rows.map(line))),
      el("div", {}, el("button", { textContent: "Add Transfer", onclick: add }), save,
        el("button", { textContent: "Reload", onclick: () => { changed = false; saved.textContent = ""; host.postMessage({ reload: true }); } }),
        el("button", { textContent: "Open as Text", onclick: () => host.postMessage({ text: true }) }), saved),
      messages);
  }

  addEventListener("message", ({ data }) => {
    if (data.broken) return root.replaceChildren(el("p", { className: "wrong", textContent: data.broken }),
      el("button", { textContent: "Open as Text", onclick: () => host.postMessage({ text: true }) }), el("button", { textContent: "Reload", onclick: () => host.postMessage({ reload: true }) }));
    if (data.rows) { plcs = data.plcs; rows = data.rows; changed = false; saved.textContent = ""; draw(); }
    if (data.saved) { changed = false; save.disabled = true; saved.textContent = "saved. A simulation takes it over when it is restarted"; }
    if (data.wrong) messages.replaceChildren(...data.wrong.map(text => el("div", { className: "wrong", textContent: text })));
  });
  host.postMessage({ ready: true });
})();
