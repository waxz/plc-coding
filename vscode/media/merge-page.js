// The compare window, laid out as CLion's: above, the two folders side by side with what is done to each object between
// them; below, the chosen object's two versions with an arrow at each difference. Its page is made by compare.js.
"use strict";
(() => {
  const host = acquireVsCodeApi(), $ = id => document.getElementById(id), { parts, open, result, inside } = mergeDiff;
  const el = (tag, props = {}, ...children) => { const e = Object.assign(document.createElement(tag), props); e.append(...children.filter(c => c !== undefined && c !== null)); return e; };
  const busy = () => { for (const b of document.querySelectorAll("button")) b.disabled = true; };
  const send = message => host.postMessage(message);
  const state = () => host.getState() || {}, keep = more => host.setState({ ...state(), ...more });
  const WAIT = "// ???  choose a version of this part above";
  const WORD = document.body.dataset.word;
  let shown, found, byHand = false, at = -1;

  // ---- the toolbar ----
  const press = { again: { again: true }, files: { files: true }, undo: { undo: true } };
  for (const [id, message] of Object.entries(press)) if ($(id)) $(id).onclick = () => { busy(); send(message); };
  for (const way of ["go", "cancel"]) if ($(`gate-${way}`)) $(`gate-${way}`).onclick = () => { busy(); send({ gate: way }); };
  if ($("deploy")) $("deploy").onclick = () => send({ deploy: true });
  if ($("load")) $("load").onclick = () => { busy(); send({ load: true }); };
  if ($("other")) $("other").onclick = () => send({ other: true });
  if ($("more")) $("more").onclick = () => send({ more: true });

  // ---- the operation of each row ----
  const rows = [...document.querySelectorAll("tr[data-open]")];
  const ops = new Map(rows.map(r => [r, JSON.parse(r.dataset.ops)]));  // [[what, sign, colour, what it does]], the first is proposed
  const key = r => `${r.dataset.open}|${r.dataset.status}`;
  const now = r => ops.get(r)[+r.dataset.at];
  const set = (r, what) => { const n = ops.get(r).findIndex(o => o[0] === what); if (n >= 0) draw(r, n); return n >= 0; };
  function draw(r, n) {
    r.dataset.at = n;
    const [what, , , says] = now(r);
    r.querySelector(".act").title = says;
    r.classList.toggle("does", what !== "none");
    for (const b of r.querySelectorAll(".act button")) b.classList.toggle("on", b.dataset.what === what);
  }
  const doing = list => list.filter(r => now(r)[0] !== "none").map(r => ({ file: r.dataset.open, side: now(r)[0] }));
  // what Synchronize would do, in words, beside its button
  const SAYS = { push: ["green", n => `\u2192 ${n} into TIA`], tia: ["blue", n => `\u2190 ${n} into ${document.body.dataset.side}`], mine: ["green", n => `\u2713 ${n} kept`], drop: ["red", n => `\u2715 ${n} deleted in TIA`], delete: ["red", n => `\u2715 ${n} deleted from ${document.body.dataset.side}`] };
  function will() {
    const said = Object.entries(SAYS).map(([what, [colour, text]]) => [colour, text, rows.filter(r => now(r)[0] === what).length]).filter(([, , n]) => n).map(([colour, text, n]) => el("b", { className: `op ${colour}`, textContent: text(n) }));
    const open = rows.filter(r => r.dataset.status === "both" && !r.classList.contains("done") && now(r)[0] === "none").length;
    if (open) said.push(el("b", { className: "bad", textContent: `? ${open} conflict${open > 1 ? "s" : ""} not decided` }));
    $("will").replaceChildren(...(said.length ? said : [el("span", { className: "muted", textContent: rows.some(r => r.dataset.status !== "same" && ops.get(r).length > 1) ? "choose in the rows below" : "\u2713 nothing to do" })]));
  }
  function counted(store = true) {
    will();
    const all = doing(rows).length, some = doing(chosen()).length;
    $("apply").disabled = !all;
    $("some").textContent = `${WORD} selected${some ? ` (${some})` : ""}`;
    $("some").disabled = !some;
    $("some").hidden = chosen().length < 2;  // for one row, its own buttons and "all" say enough
    if (store) keep({ ops: Object.fromEntries(rows.map(r => [key(r), now(r)[0]])) });
  }
  const next = list => { for (const r of list) draw(r, (+r.dataset.at + 1) % ops.get(r).length); counted(); };
  const go = list => { const apply = doing(list); if (!apply.length) return; busy(); send({ apply }); };
  // the buttons of a row: their version to the left, yours to the right, as the arrows go. Pressed again: nothing is done
  for (const r of rows) {
    const cell = el("div"), can = ops.get(r).filter(o => o[4]);
    for (const [what, , , says, label] of can) {
      const left = ["tia", "delete"].includes(what), arrow = { tia: "\u2190 ", delete: "\u2715 " }[what] || "";
      const b = el("button", { textContent: left ? arrow + label : label + ({ push: " \u2192", drop: " \u2715" }[what] || ""), title: says, onclick: e => {
        e.stopPropagation();
        const list = r.classList.contains("on") ? chosen() : [r], off = now(r)[0] === what;
        if (!r.classList.contains("on")) select(r.dataset.open);
        for (const one of list) set(one, off ? "none" : what);
        counted();
      } });
      b.dataset.what = what;
      b.style.gridColumn = left ? 1 : 2;
      b.style.gridRow = 1;
      cell.append(b);
    }
    r.querySelector(".act").append(cell);
  }
  const kept = document.body.dataset.fresh ? {} : state().ops || {};
  for (const r of rows) if (!set(r, kept[key(r)])) draw(r, 0);
  $("allmine").onclick = () => { for (const r of rows) set(r, "push") || set(r, "drop") || set(r, "mine") || set(r, "none"); counted(); };
  $("alltheirs").onclick = () => { for (const r of rows) set(r, "tia") || set(r, "delete") || set(r, "none"); counted(); };
  if ($("none")) $("none").onclick = () => { for (const r of rows) set(r, "none"); counted(); };
  $("apply").onclick = () => go(rows);
  $("some").onclick = () => go(chosen());
  if ($("writeback")) $("writeback").onclick = () => { const gone = rows.filter(r => r.dataset.status === "gone"); for (const r of gone) set(r, "push"); counted(); go(gone); };
  if ($("nextconflict")) $("nextconflict").onclick = () => { const open = rows.filter(r => r.dataset.status === "both" && !r.classList.contains("done")); for (const r of open) if (r.hidden) $("filter").value = ""; sift(); const at = open.findIndex(r => r.dataset.open === state().file); const to = open[(at + 1) % open.length]; if (to) select(to.dataset.open); };

  // ---- which rows are shown ----
  // what needs a decision is always there; the rest only when asked for, or when the PLC's rows are all there is
  const shows = { plc: !rows.some(r => r.dataset.show === "work"), equal: false, ...state().seen };
  function sift() {
    const find = $("filter").value.trim().toLowerCase();
    for (const r of rows) r.hidden = find ? !r.dataset.open.toLowerCase().includes(find) && !r.dataset.name.toLowerCase().includes(find) && r.dataset.type.toLowerCase() !== find : shows[r.dataset.show] === false;
    for (const what of Object.keys(shows)) $(`show-${what}`).classList.toggle("on", shows[what]);
    $("nothing").hidden = rows.some(r => !r.hidden);
    $("nothing").textContent = find ? "No object has this name." : "Nothing here needs you. The buttons above show the rest.";
  }
  for (const what of Object.keys(shows)) $(`show-${what}`).onclick = () => { shows[what] = !shows[what]; keep({ seen: { ...state().seen, [what]: shows[what] } }); sift(); };
  $("filter").value = state().filter || "";
  $("filter").oninput = () => { keep({ filter: $("filter").value }); sift(); };
  sift();

  // ---- the chosen rows ----
  const chosen = () => rows.filter(r => r.classList.contains("on") && !r.hidden);
  let from;
  function select(file, how = {}) {
    const row = rows.find(r => r.dataset.open === file);
    if (!row) return;
    if (how.range && from) {
      const seen = rows.filter(r => !r.hidden), [a, b] = [seen.indexOf(from), seen.indexOf(row)].sort((x, y) => x - y);
      for (const r of rows) r.classList.toggle("on", seen.indexOf(r) >= a && seen.indexOf(r) <= b);
    } else if (how.add) { row.classList.toggle("on"); from = row; }
    else { for (const r of rows) r.classList.toggle("on", r === row); from = row; }
    $("split").classList.remove("alone");
    row.scrollIntoView({ block: "nearest" });
    keep({ file });
    counted(false);
    if (shown?.file === file && !how.again) return;
    $("detail").replaceChildren(el("p", { className: "muted", textContent: "Reading both versions\u2026" }));
    shown = undefined;
    send({ select: file });
  }
  for (const row of rows) row.onclick = e => {
    select(row.dataset.open, { range: e.shiftKey, add: e.ctrlKey || e.metaKey });
  };
  $("list").addEventListener("scroll", () => keep({ y: $("list").scrollTop }));
  $("list").onkeydown = e => {
    const seen = rows.filter(r => !r.hidden), here = seen.findIndex(r => r.dataset.open === state().file);
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step) { const to = seen[Math.min(seen.length - 1, Math.max(0, here + step))]; if (to) select(to.dataset.open, { range: e.shiftKey }); }
    else if (e.key === " ") next(chosen());
    else if (e.key === "Enter") go(chosen());
    else return;
    e.preventDefault();
  };
  addEventListener("keydown", e => { if (e.key === "F7") { e.preventDefault(); step(e.shiftKey ? -1 : 1); } });

  // ---- the border between the two halves ----
  const height = part => { $("split").style.gridTemplateRows = `${part}% 7px 1fr`; };
  height(state().part || 40);
  $("border").onpointerdown = e => {
    $("border").setPointerCapture(e.pointerId);
    const box = $("split").getBoundingClientRect();
    const move = m => { const part = Math.min(85, Math.max(12, (m.clientY - box.top) / box.height * 100)); height(part); keep({ part }); };
    $("border").onpointermove = move;
    $("border").onpointerup = () => { $("border").onpointermove = null; };
  };

  // ---- the menus: one open at a time, closed by a press elsewhere ----
  const pop = (name, ...items) => el("details", { className: "pop" }, el("summary", { textContent: name }), el("div", {}, ...items.map(([button, text]) => el("div", { className: "item" }, button, el("span", { textContent: text })))));
  addEventListener("click", e => { for (const d of document.querySelectorAll("details.pop[open]")) if (!d.contains(e.target) || e.target.tagName === "BUTTON") d.open = false; });
  addEventListener("keydown", e => { if (e.key === "Escape") for (const d of document.querySelectorAll("details.pop[open]")) d.open = false; });

  // ---- one object ----
  const decide = (side, more) => { busy(); send({ side, file: shown.file, ...more }); };
  function code(text, other) {
    const box = el("code");
    if (text === undefined) return box;
    if (other !== undefined && other !== text) {
      const [start, end] = inside(text, other);
      box.append(text.slice(0, start), el("mark", { textContent: text.slice(start, end) }), text.slice(end));
    } else box.textContent = text;
    return box;
  }
  const taken = p => p.pick === "theirs" ? p.theirs : p.pick === "both" ? [...p.mine, ...p.theirs] : p.mine;

  function draw2() {
    const box = el("div", { className: "lines" }), left = shown.mergeable;
    let a = 1, b = 1, number = 0;
    // one row for each line: your text, the numbers with the arrows, the other text
    const pair = (mine, theirs, x, y, cls, arrows, marks) => el("div", { className: `pair ${cls}` },
      el("div", { className: `side mine ${mine === undefined ? "none" : ""}` }, code(mine, marks ? theirs : undefined)),
      el("div", { className: "gutter" }, arrows?.[0] || el("i"), el("span", { textContent: mine === undefined ? "" : x }), el("span", { textContent: theirs === undefined ? "" : y }), arrows?.[1] || el("i")),
      el("div", { className: `side theirs ${theirs === undefined ? "none" : ""}` }, code(theirs, marks ? mine : undefined)));
    found.forEach((part, n) => {
      if (part.kind === "same") {
        const all = part.mine.length, long = all > 9 && !part.wide, head = n ? 3 : 0, tail = n < found.length - 1 ? 3 : 0;
        const piece = (start, to) => part.mine.slice(start, to).map((t, k) => pair(t, part.theirs[start + k], a + start + k, b + start + k, ""));
        if (!long) box.append(...piece(0, all));
        else box.append(...piece(0, head), el("button", { className: "fold", textContent: `\u2195 ${all - head - tail} equal lines`, title: "show them", onclick: () => { part.wide = true; draw2(); } }), ...piece(all - tail, all));
        a += all;
      } else {
        number++;
        const mine = taken(part), waits = part.pick === null && left;
        const pick = (what, sign, says) => el("button", { className: `arrow ${part.pick === what ? "on" : ""}`, textContent: sign, title: part.pick === what ? "Take this choice back" : says,
          onclick: () => { part.pick = part.pick === what ? null : what; byHand = false; at = n; draw2(); const after = part.pick === null ? -1 : found.findIndex((p, m) => m > n && p.pick === null); if (after >= 0) jump(after); } });
        const arrows = left && [el("i", {}, pick("mine", "\u00bb", "Keep your lines"), pick("both", "+", `Your lines, then ${shown.names.short}`)), el("i", {}, pick("theirs", "\u00ab", `Take ${shown.names.short} lines into your file`))];
        const kind = part.pick === "theirs" || part.pick === "both" ? "took" : !part.mine.length || !part.theirs.length ? "one" : "changed";
        const lines = Math.max(mine.length, part.theirs.length, 1);
        const says = !left ? "" : { conflict: shown.base === null ? "" : "both sides changed this", mine: "only you changed this", theirs: `only ${shown.names.short.replace(/'s$/, "")} changed this` }[part.kind];
        const block = el("div", { className: `part ${kind} ${waits ? "waits" : ""}`, id: `part${n}`, title: `Difference ${number}${says ? `: ${says}` : ""}` });
        for (let k = 0; k < lines; k++) block.append(pair(mine[k], part.theirs[k], a + k, b + k, "", k ? undefined : arrows, kind === "changed"));
        box.append(block);
        a += mine.length;
      }
      b += part.theirs.length;
    });
    $("parts").replaceChildren(box);
    if (left) {
      if (!byHand) $("result").value = result(found, [WAIT]);
      ready();
    }
  }
  const mark = n => { at = n; for (const p of document.querySelectorAll(".part")) p.classList.toggle("at", p.id === `part${n}`); };
  function jump(n) { mark(n); $(`part${n}`)?.scrollIntoView({ block: "center" }); }
  function step(by) {
    if (!found) return;
    const stops = found.map((p, n) => [p, n]).filter(([p]) => p.kind !== "same").map(([, n]) => n);
    if (stops.length) jump(by > 0 ? stops.find(n => n > at) ?? stops[0] : [...stops].reverse().find(n => n < at) ?? stops[stops.length - 1]);
  }
  function ready() {
    const text = $("result").value, left = byHand ? 0 : open(found), waits = text.includes(WAIT);
    const same = text === mergeDiff.lines(shown.mine).join("\n");
    $("left").textContent = left ? `${left} still to choose` : waits ? "a ??? line is left in the text" : same ? shown.status === "both" ? "yours is kept" : "" : byHand ? "edited by hand" : "changed, not saved yet";
    $("left").className = left || waits ? "bad" : "good";
    $("save").disabled = !!left || waits || same && shown.status !== "both";
    for (const id of ["restmine", "resttheirs"]) $(id).hidden = !left;
  }

  function show(detail) {
    shown = detail; byHand = false; at = -1;
    const { names } = detail, one = detail.mine === null || detail.theirs === null;
    found = one ? [] : parts(detail.mergeable ? detail.base : null, detail.mine, detail.theirs);
    const differences = found.filter(p => p.kind !== "same").length;
    const tool = (textContent, title, onclick, more) => el("button", { textContent, title, onclick, ...more });
    const rest = side => () => { for (const p of found) if (p.pick === null) p.pick = side; byHand = false; draw2(); };
    $("detail").replaceChildren(el("div", { className: "bar tools" },
      ...(one ? [] : [tool("\u2191", "Previous difference (Shift+F7)", () => step(-1)), tool("\u2193", "Next difference (F7)", () => step(1)), el("b", { className: "sep" })]),
      ...(detail.mergeable ? [
        tool("Save to my file", "Puts the chosen lines into your file", () => decide("text", { text: $("result").value }), { id: "save", className: "primary" }), el("span", { id: "left" }),
        tool("Keep mine for the rest", "", rest("mine"), { id: "restmine" }), tool(`Take ${names.short} for the rest`, "", rest("theirs"), { id: "resttheirs" }), el("b", { className: "sep" })] : []),
      el("i"), el("span", { className: "muted", textContent: one ? "" : differences ? `${differences} difference${differences > 1 ? "s" : ""}` : "no difference in the text" }),
      ...(one ? [] : [pop("More \u25be", ...(detail.mergeable ? [[tool("\u270e Edit", "", () => { const box = $("result"); box.hidden = !box.hidden; keep({ edits: !box.hidden }); if (!box.hidden) box.focus(); }), "Type in the text that goes into your file."],
        [tool("Merge editor", "", () => { busy(); send({ side: "merge", file: detail.file }); }), "The editor's own three-way merge, on a copy."]] : []),
      [tool("Open in editor", "", () => send({ diff: detail.file, status: detail.status })), "Both versions side by side, in a tab of their own."])]),
      tool("\u2715", "Close the lines", () => { for (const r of rows) r.classList.remove("on"); shown = undefined; keep({ file: undefined }); $("split").classList.add("alone"); counted(false); })));
    const box = $("detail");
    if (detail.mergeable && differences) box.append(el("p", { className: "muted", textContent: `Left: your file. Right: ${names.theirs}. At each difference press \u00ab to take ${names.short} lines or \u00bb to keep yours, then Save to my file.` }));
    if (detail.note) box.append(el("p", { className: "muted", textContent: detail.note }));
    if (detail.mine === null && detail.theirs === null) return;
    box.append(el("div", { className: "heads" }, el("b", { textContent: detail.mine === null ? "" : `${names.mine}: ${detail.file}` }), el("span"), el("b", { textContent: detail.theirs === null ? "" : `${names.theirs}: ${detail.name}` })), el("div", { id: "parts" }));
    if (one) {
      const mine = detail.mine !== null;
      $("parts").append(el("div", { className: "lines" }, ...mergeDiff.lines(detail.mine ?? detail.theirs).map((t, n) => el("div", { className: "pair part one" },
        el("div", { className: `side mine ${mine ? "" : "none"}` }, code(mine ? t : undefined)), el("div", { className: "gutter" }, el("i"), el("span", { textContent: mine ? n + 1 : "" }), el("span", { textContent: mine ? "" : n + 1 }), el("i")),
        el("div", { className: `side theirs ${mine ? "none" : ""}` }, code(mine ? undefined : t))))));
      return;
    }
    if (detail.mergeable) box.append(el("textarea", { id: "result", spellcheck: false, hidden: !state().edits, title: "The text that goes into your file", oninput: () => { byHand = true; ready(); } }));
    draw2();
    const first = found.findIndex(p => p.pick === null && detail.mergeable), other = found.findIndex(p => p.kind !== "same");
    if (first >= 0 || other >= 0) jump(first >= 0 ? first : other);
  }

  addEventListener("message", ({ data }) => {
    if (data.detail && data.detail.file === state().file) show(data.detail);
    if (data.idle) { for (const b of document.querySelectorAll("button")) b.disabled = false; counted(false); }  // nothing came of it: choose again
    if (data.select) select(data.select);
  });
  // the page is written anew after each decision: go on with the next conflict, else stay with the object
  $("list").scrollTop = state().y || 0;
  const was = rows.find(r => r.dataset.open === state().file && !r.hidden), waits = rows.find(r => r.classList.contains("both") && !r.classList.contains("done"));
  const first = was && !was.classList.contains("done") ? was : waits || was;
  if (first) select(first.dataset.open, { again: true });
  counted(false);
})();
