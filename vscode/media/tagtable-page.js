"use strict";
// The tag table's page: the table, what goes with a data type's address, and the assignment list.
// The checks are python/tagtable.py's; the data types' sizes and the PLC data types come from it too.
(() => {
  const vscode = acquireVsCodeApi();
  const state = JSON.parse(document.getElementById("data").textContent);
  let findings = state.findings, spots = state.spots, dirty = false, seq = 0, timer;
  const open = new Set();  // rows of a PLC data type shown with their members
  const $ = id => document.getElementById(id);
  const esc = t => String(t ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  $("tablename").value = state.name;

  // ---- data types and addresses ----
  let udts, TYPES;
  function learn(list) {
    state.udts = list;
    udts = Object.fromEntries(list.map(u => [u.name.toUpperCase(), u]));
    TYPES = [...state.types, ...list.map(u => `"${u.name}"`)];
    // a type written before it was there: in quotes now, as TIA has it
    let wrote = false;
    for (const row of state.rows) {
      const known = udts[String(row.type || "").trim().toUpperCase()];
      if (known) { row.type = `"${known.name}"`; if (!row.constant) retype(row); wrote = true; }
    }
    return wrote;
  }
  const sizes = Object.fromEntries(state.types.map(t => [t.toUpperCase(), state.sizes[t]]));
  const udtOf = type => String(type).startsWith('"') ? udts[String(type).slice(1, -1).toUpperCase()] : undefined;
  const bitsOf = type => udtOf(type) ? udtOf(type).bits || undefined : sizes[String(type).toUpperCase()];
  const SHAPE = /^%?\s*([IQMEA])([XBWDL]?)\s*(\d+)?(?:\.(\d+))?\s*(:P)?$/i;
  const AREA = { I: "I", E: "I", Q: "Q", A: "Q", M: "M" };
  const WIDTH = { X: 1, "": 1, B: 8, W: 16, D: 32, L: 64 };

  function parse(text) {
    const m = SHAPE.exec(String(text || "").trim());
    if (!m) return null;
    const area = AREA[m[1].toUpperCase()], size = m[2].toUpperCase(), peripheral = m[5] ? ":P" : "";
    if (m[3] === undefined) return { area, peripheral };  // "M": somewhere free in it
    return { area, peripheral, first: +m[3] * 8 + (WIDTH[size] === 1 ? +(m[4] || 0) : 0), bits: WIDTH[size] };
  }

  // TIA compiles a tag of a PLC data type only in %I and %Q
  const misplaced = row => !row.constant && !!udtOf(row.type) && parse(row.address)?.area === "M";

  // the address as TIA writes it for this type: %M1.0, %MB1, %MW1, %MD1; 64 bits as %M1.0, PLC data types as %I1.0
  function written(area, first, type, peripheral = "") {
    const byte = Math.floor(first / 8), bits = udtOf(type) ? 0 : bitsOf(type);
    const size = { 8: "B", 16: "W", 32: "D" }[bits];
    return `%${area}${size ? size + byte : `${byte}.${bits === 1 ? first % 8 : 0}`}${peripheral}`;
  }

  const taken = (row, at) => {
    const bits = bitsOf(row.type);
    return udtOf(row.type) || (bits === 64 && at.bits === 1) ? { ...at, bits: bits || at.bits } : at;
  };
  // [{area, first, bits, name, type, address, own}] of this table's rows (but one) and of the other tables
  function occupants(but = -1) {
    const list = spots.filter(s => s.row === null).map(s => ({ ...s, own: false }));
    state.rows.forEach((row, n) => {
      const at = parse(row.address);
      if (n === but || row.constant || at?.first === undefined) return;
      list.push({ ...taken(row, at), name: row.name, type: row.type, address: row.address, own: true, row: n });
    });
    return list;
  }

  function free(area, type, from, but) {
    const bits = bitsOf(type) || 1, step = bits === 1 && !udtOf(type) ? 1 : bits === 8 ? 8 : 16;
    const used = occupants(but).filter(o => o.area === area);
    for (let first = Math.ceil(from / step) * step; first < 65536 * 8; first += step)
      if (!used.some(o => first < o.first + o.bits && o.first < first + bits)) return first;
    return 0;
  }

  // the address follows the type: the same byte, in the new width
  function retype(row) {
    const at = parse(row.address);
    if (at?.first === undefined || !bitsOf(row.type)) return;
    const first = bitsOf(row.type) === 1 && !udtOf(row.type) && at.bits === 1 ? at.first : Math.floor(at.first / 8) * 8;
    row.address = written(at.area, first, row.type, at.peripheral);
  }

  function setAddress(row, n, text) {
    const at = parse(text);
    if (at && at.first === undefined && bitsOf(row.type))
      row.address = written(at.area, free(at.area, row.type, 0, n), row.type, at.peripheral);
    else row.address = text;
  }

  // ---- suggestions under the data type (the browser's own list opens in the wrong place in an editor) ----
  let field = null, offered = [], marked = 0;
  const unsuggest = () => { field = null; $("suggest").hidden = true; };
  function pick(value) {
    const input = field;
    unsuggest();
    input.value = value;
    apply(input);
  }
  function offer(input) {
    const find = input.value.trim().toLowerCase().replaceAll('"', "");
    const whole = TYPES.some(t => t === input.value);
    offered = whole ? TYPES : TYPES.filter(t => t.toLowerCase().replaceAll('"', "").includes(find));
    if (!offered.length) return unsuggest();
    field = input; marked = Math.max(0, offered.indexOf(input.value));
    const box = $("suggest"), at = input.getBoundingClientRect();
    const below = innerHeight - at.bottom - 8, above = at.top - 8, up = below < 160 && above > below;
    Object.assign(box.style, { left: `${at.left}px`, minWidth: `${at.width}px`, maxHeight: `${Math.min(280, up ? above : below)}px`,
      top: up ? "auto" : `${at.bottom}px`, bottom: up ? `${innerHeight - at.top}px` : "auto" });
    box.innerHTML = offered.map((t, n) => `<div class="${n === marked ? "on" : ""}" data-pick="${n}">${esc(t)}</div>`).join("");
    box.hidden = false;
    box.children[marked]?.scrollIntoView({ block: "nearest" });
  }
  $("suggest").onmousedown = e => { e.preventDefault(); if (e.target.dataset.pick !== undefined) pick(offered[+e.target.dataset.pick]); };

  // ---- the table ----
  function cell(row, n, name, value, placeholder) {
    const marks = findings.filter(f => f.row === n && f.field === name);
    const cls = marks.some(f => f.severity === "error") ? "error" : marks.length ? "warning" : "";
    return `<td class="${cls}" title="${esc(marks.map(f => f.message).join("\n"))}"><input type="text" autocomplete="off" ` +
      `data-row="${n}" data-field="${name}" value="${esc(value)}" placeholder="${placeholder}"></td>`;
  }
  const flag = (row, n, name) => `<td class="flag">${row.constant ? "" :
    `<input type="checkbox" data-row="${n}" data-field="${name}"${row[name] !== false ? " checked" : ""}>`}</td>`;

  function members(row) {
    const udt = udtOf(row.type), at = parse(row.address);
    return udt.members.map(m => {
      let address = "";
      if (at?.first !== undefined) {
        const first = Math.floor(at.first / 8) * 8 + m.offset, size = { 8: "B", 16: "W", 32: "D" }[m.bits];
        address = `%${at.area}${size && !m.type.startsWith("Array") && !m.type.startsWith("Struct") && !m.type.startsWith('"')
          ? size + first / 8 : `${Math.floor(first / 8)}.${first % 8}`}`;
      }
      return `<tr class="member"><td></td><td>&nbsp;&nbsp;&nbsp;&nbsp;${esc(m.name)}</td><td>${esc(m.type)}</td><td>${address}</td><td colspan="5"></td></tr>`;
    }).join("");
  }

  function render() {
    unsuggest();
    $("rows").innerHTML = state.rows.map((row, n) => {
      const udt = !row.constant && udtOf(row.type)?.members.length;
      return `<tr><td class="n">${udt ? `<button data-open="${n}" title="members">${open.has(n) ? "▾" : "▸"}</button>` : ""}${n + 1}${row.constant ? " C" : ""}</td>` +
        cell(row, n, "name", row.name, "name") + cell(row, n, "type", row.type, "Bool") +
        cell(row, n, row.constant ? "value" : "address", row.constant ? row.value : row.address, row.constant ? "value" : "%M0.0, or I, Q, M") +
        cell(row, n, "comment", row.comment, "") + flag(row, n, "visible") + flag(row, n, "accessible") + flag(row, n, "writable") +
        `<td><button class="secondary" data-delete="${n}" title="delete this row">✕</button></td></tr>` +
        (misplaced(row) ? `<tr class="member"><td></td><td colspan="8">A PLC data type works only in %I or %Q. <button data-area="I" data-of="${n}">Move to %I</button> <button data-area="Q" data-of="${n}">Move to %Q</button> <button data-block="${n}" title="saves the table; the code that uses the name stays as it is">Make it a data block</button></td></tr>` : "") +
        (udt && open.has(n) ? members(row) : "");
    }).join("");
    const errors = findings.filter(f => f.severity === "error").length, warnings = findings.length - errors;
    $("status").innerHTML = (dirty ? '<span class="dirty">● not saved</span> · ' : "") + `${state.rows.length} entries · ${errors} errors · ${warnings} warnings` +
      (overtaken ? ' · <span class="dirty">the file was changed by someone else meanwhile: saving replaces that</span>' : "");
    $("findings").innerHTML = findings.map(f => `<div class="${f.severity}" data-goto="${f.row}:${f.field}">row ${f.row + 1} ` +
      `(${esc(state.rows[f.row]?.name || "?")}), ${f.field}: ${esc(f.message)}</div>`).join("");
    assignment();
  }

  // ---- the assignment list: which byte and bit each tag takes, as TIA's "Assignment list" shows it ----
  function grid(title, areas, list) {
    const bytes = new Map();  // "I:0" -> [occupant]
    for (const o of list) {
      if (!areas.includes(o.area)) continue;
      for (let byte = Math.floor(o.first / 8); byte <= Math.floor((o.first + o.bits - 1) / 8); byte++) {
        const key = `${areas.indexOf(o.area)}:${byte}`;
        (bytes.get(key) || bytes.set(key, []).get(key)).push(o);
      }
    }
    const keys = [...bytes.keys()].map(k => k.split(":").map(Number)).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    let body = "", before;
    for (const [a, byte] of keys.slice(0, 2000)) {
      if (before && (before[0] !== a || before[1] !== byte - 1)) body += '<tr class="gap"><td colspan="13"></td></tr>';
      before = [a, byte];
      const here = bytes.get(`${a}:${byte}`);
      const clash = bit => here.filter(o => o.first <= bit && bit < o.first + o.bits).length > 1;
      const mark = (found, wide = "") => {
        if (!found.length) return `<td class="${wide}"></td>`;
        const bad = found.some(o => { for (let b = Math.max(o.first, byte * 8); b < Math.min(o.first + o.bits, byte * 8 + 8); b++) if (clash(b)) return true; return false; });
        const tip = found.map(o => `${o.name || "?"} : ${o.type} at ${o.address}${o.own ? "" : " (another table)"}`).join("\n");
        return `<td class="${wide} ${bad ? "clash" : found.some(o => o.own) ? "used" : "other"}" title="${esc(tip)}"></td>`;
      };
      let row = `<td class="byte">%${areas[a]}B${byte}</td>`;
      for (let bit = 7; bit >= 0; bit--) row += mark(here.filter(o => o.first <= byte * 8 + bit && byte * 8 + bit < o.first + o.bits));
      // the width columns: what is addressed as a byte, word, double word or long word, over its bytes
      for (const width of [8, 16, 32, 64])  // a PLC data type is not one of these, whatever its size: bits only
        row += mark(here.filter(o => o.bits === width && !String(o.type).startsWith('"')), "wide");
      body += `<tr>${row}</tr>`;
    }
    if (!body) body = '<tr><td colspan="13">nothing here</td></tr>';
    return `<div><h2>${title}</h2><div class="scroll"><table><thead><tr><th>Address</th>${[7, 6, 5, 4, 3, 2, 1, 0].map(n => `<th>${n}</th>`).join("")}` +
      `<th>B</th><th>W</th><th>DWORD</th><th>LWORD</th></tr></thead><tbody>${body}</tbody></table></div></div>`;
  }
  function assignment() {
    const list = occupants();
    $("assignment").innerHTML = grid("Input, Output", ["I", "Q"], list) + grid("Bit memory", ["M"], list);
  }

  // ---- changes ----
  // what the file holds, to tell a change by someone else from this page's own save
  const plain = (name, rows) => JSON.stringify([name, rows.map(r => [r.name, r.type, r.constant ? r.value : r.address, r.comment || "",
    ...(r.constant ? [] : [r.visible !== false, r.accessible !== false, r.writable !== false])])]);
  let disk, sent, overtaken = false;
  function save() {
    sent = plain(state.name, state.rows);
    vscode.postMessage({ save: true, rows: state.rows, name: state.name });
  }
  let quiet = false, pending;
  // draw again without losing the field the person is in (Tab has moved on by then). Not while they are typing
  // there: taking the field away would report half of it. Their change draws again.
  function redraw() {
    clearTimeout(pending);
    pending = undefined;
    const now = document.activeElement, at = now?.dataset?.row !== undefined ? { ...now.dataset } : null;
    if (at && now.type === "text" && now.value !== now.defaultValue && now.value.trim() !== now.done) { if (field) offer(field); return; }
    const listed = field !== null;
    render();
    const again = at && document.querySelector(`[data-row="${at.row}"][data-field="${at.field}"]`);
    if (!again) return;
    quiet = true;
    again.focus();
    quiet = false;
    if (listed) offer(again);
  }
  function changed() {
    dirty = true;
    clearTimeout(timer);
    timer = setTimeout(() => vscode.postMessage({ check: true, rows: state.rows, seq: ++seq }), 350);
    pending ??= setTimeout(redraw);
  }
  function apply(input) {
    const n = +input.dataset.row, row = state.rows[n], name = input.dataset.field;
    if (!row) return;
    const value = input.type === "checkbox" ? input.checked : input.value.trim();
    if (input.done === value) return;  // redrawing removes the field, which can report the change again
    input.done = value;
    findings = findings.filter(f => !(f.row === n && f.field === name));
    if (name === "address") setAddress(row, n, value);
    else {
      row[name] = value;
      if (name === "type") {
        const known = TYPES.find(t => t.toLowerCase() === value.toLowerCase() || t.toLowerCase() === `"${value}"`.toLowerCase());
        if (known) row.type = known;
        if (!row.constant) retype(row);
      }
      if (name === "comment") row.comments = undefined;
    }
    changed();
  }
  function add(row) {
    state.rows.push(row);
    changed();
    redraw();
    document.querySelector(`input[data-row="${state.rows.length - 1}"][data-field="name"]`)?.focus();
  }

  document.addEventListener("change", e => {
    const t = e.target;
    if (t.id === "tablename") { state.name = t.value; dirty = true; render(); return; }
    if (t.dataset.row !== undefined) apply(t);
  });
  const isType = t => t.dataset?.field === "type" && t.dataset.row !== undefined && !state.rows[+t.dataset.row]?.constant;
  document.addEventListener("focusin", e => { if (!quiet && isType(e.target)) offer(e.target); });
  document.addEventListener("input", e => { if (isType(e.target)) offer(e.target); });
  document.addEventListener("focusout", e => { if (e.target === field) unsuggest(); });
  addEventListener("wheel", e => { if (!$("suggest").contains(e.target)) unsuggest(); });
  document.addEventListener("keydown", e => {
    if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); save(); return; }
    if (e.target !== field) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      marked = (marked + (e.key === "ArrowDown" ? 1 : offered.length - 1)) % offered.length;
      [...$("suggest").children].forEach((c, n) => c.className = n === marked ? "on" : "");
      $("suggest").children[marked].scrollIntoView({ block: "nearest" });
    } else if (e.key === "Escape") unsuggest();
    else if (e.key === "Enter") { e.preventDefault(); pick(offered[marked]); }
  });
  document.addEventListener("click", e => {
    const t = e.target;
    if (isType(t) && !field) offer(t);
    if (t.dataset.open !== undefined) { const n = +t.dataset.open; open.has(n) ? open.delete(n) : open.add(n); render(); }
    else if (t.dataset.delete !== undefined) { state.rows.splice(+t.dataset.delete, 1); findings = []; open.clear(); changed(); }
    else if (t.dataset.of !== undefined) { const n = +t.dataset.of; setAddress(state.rows[n], n, t.dataset.area); findings = findings.filter(f => f.row !== n); changed(); }
    else if (t.dataset.block !== undefined) { const row = state.rows[+t.dataset.block]; if (row.name) vscode.postMessage({ toBlock: row.name, rows: state.rows, name: state.name }); }
    else if (t.id === "add") {
      const last = [...state.rows].reverse().find(r => !r.constant && parse(r.address)?.first !== undefined);
      const at = last && parse(last.address), type = "Bool", area = at?.area || "M";
      add({ name: "", type, address: written(area, free(area, type, at ? at.first : 0, -1), type), comment: "", accessible: true, visible: true, writable: true });
    }
    else if (t.id === "addconst") add({ name: "", type: "Int", value: "", comment: "", constant: true });
    else if (t.id === "save") save();
    else if (t.id === "import") vscode.postMessage({ importFile: true });
    else if (t.id === "export") vscode.postMessage({ exportCsv: true });
    else if (t.id === "xml") vscode.postMessage({ openXml: true });
    else if (t.closest("[data-goto]")) {
      const [r, f] = t.closest("[data-goto]").dataset.goto.split(":");
      document.querySelector(`input[data-row="${r}"][data-field="${f}"]`)?.focus();
    }
  });
  addEventListener("message", ({ data: m }) => {
    if (m.findings && (m.seq === undefined || m.seq === seq)) { findings = m.findings; spots = m.spots || spots; }
    if (m.saved) { dirty = plain(state.name, state.rows) !== sent; disk = sent; overtaken = false; }
    if (m.disk && plain(m.disk.name, m.disk.rows) !== disk) {  // written by someone else: a pull, the XML's own editor
      disk = plain(m.disk.name, m.disk.rows);
      if (dirty && !m.taken) overtaken = true;
      else { state.name = $("tablename").value = m.disk.name; state.rows = m.disk.rows; findings = []; open.clear(); if (m.taken) { changed(); dirty = overtaken = false; } }
    }
    if (m.udts) { const was = dirty; const wrote = learn(m.udts); changed(); dirty = was || wrote; return; }
    if (m.add) { state.rows.push(...m.add); changed(); return; }
    redraw();
  });
  disk = plain(state.name, state.rows);
  if (learn(state.udts)) changed();
  render();
})();
