"use strict";
// The comparison shown before a pull or a push: the files against the TIA project, object by object.
const vscode = require("vscode");
const { isDefault } = require("./tagtable");
const blocks = require("./blocks");

const STATUS = {
  here: ["▲", "changed here", "push sends it"],
  tia: ["▼", "changed in TIA", "pull brings it"],
  both: ["⚠", "changed on both sides", "compare, then merge or overwrite"],
  "only-here": ["＋", "only here", "push adds it"],
  "only-tia": ["↓", "only in TIA", "pull adds it"],
  gone: ["✕", "no longer in TIA", "the file stays"],
  deleted: ["✕", "deleted here", "push deletes it in TIA"],
  skipped: ["–", "not compared", ""],
  same: ["=", "identical", ""],
};
const PUSHABLE = file => /\.(scl|udt|db|awl)$/i.test(file || "") || /\/(tags|blocks|watch)\/.*\.xml$/i.test(file || "");
const sendable = row => PUSHABLE(row.file) && ["here", "only-here", "both", "deleted"].includes(row.status);

// What "Synchronize" can do with one object: [what, sign, colour, what it does, its button]. The first is proposed.
// tia: their version into your file; push: yours into the TIA project; delete: your file goes; drop: the object goes from
// the TIA project; mine: noted that yours stays; none. careful: propose nothing (two programs that have little in common).
// other.into: the left side is a PLC of a TIA project, and "tia" writes the uploaded version into it.
function operations(row, other, careful) {
  const plc = other?.side === "PLC", them = other ? plc ? "the PLC's version" : "their version" : "TIA's version", sends = !other && PUSHABLE(row.file);
  const none = (sign, says) => ["none", sign, "grey", says];
  const Take = `Take ${other ? plc ? "the PLC's" : "theirs" : "TIA's"}`;
  if (other?.into && row.file) {
    const nothing = [...none("\u2260", "Different. The project keeps what it has"), "Keep"];
    if (["tia", "here", "both"].includes(row.status)) return [["tia", "\u2190", "blue", "Replace it in the TIA project with the PLC's version", Take], nothing];
    if (row.status === "only-tia") return [["tia", "\u2190", "blue", "Add it to the TIA project", "Add"], nothing];
    if (["gone", "only-here"].includes(row.status)) return [["delete", "\u2715", "red", "Delete it in the TIA project: the PLC does not have it", "Delete"], nothing];
  }
  const take = ["tia", "\u2190", "blue", row.absent ? `Bring the file back: ${them}` : row.status === "only-tia" ? `Add to your files: ${them}` : `Replace your file with ${them}`,
    row.absent && row.status !== "only-tia" ? "Restore" : row.status === "only-tia" ? "Add to mine" : Take];
  const push = sends && (row.absent ? ["drop", "\u2715\u2192", "red", "Delete it in the TIA project, as you deleted the file", "Delete in TIA"]
    : ["push", "\u2192", "green", "Send your file into the TIA project", row.status === "only-here" ? "Add to TIA" : "Keep mine"]);
  const gone = says => ["delete", "\u2715", "red", says, "Delete mine"];
  const stay = other && ["mine", "\u2713", "green", "Your file stays as it is", "Keep mine"];
  const nothing = none("\u2260", "Different. Nothing is done with it");
  let ways;
  if (row.status === "removed") ways = [none("\u2713", "Deleted from your files")];
  else if (row.status === "skipped") ways = [none("?", `Not compared: ${row.why || "not readable"}`)];
  else if (row.status === "same" || !row.status) ways = [none("=", "The same")];
  else if (row.library) ways = ["here", "only-here"].includes(row.status) ? [push, none("\u2260", "From a shared library. Nothing is done with it")] : [none("\u2260", "From a shared library: its file is not changed from here"), push];
  else ways = {
    here: other ? [nothing, take, stay] : [push, take, nothing], tia: other ? [nothing, take, stay] : [take, push, nothing], both: [nothing, take, push, stay],
    "only-here": [push || nothing, gone("Delete your file: the other side has no such object. A copy is kept"), push && nothing],
    "only-tia": [take, sends && ["drop", "\u2715\u2192", "red", "Delete it in the TIA project", "Delete in TIA"], nothing],
    gone: [none("\u2260", "No longer in the TIA project. Nothing is done with your file"), gone("Delete your file too. A copy is kept")],
    deleted: [push, take, nothing] }[row.status];
  ways = ways.filter(w => w && !(["drop", "delete"].includes(w[0]) && isDefault(`/${row.file}`)));  // TIA never lets it go
  const still = ways.findIndex(w => w[0] === "none");
  return careful && still > 0 ? [ways[still], ...ways.filter((_, n) => n !== still)] : ways;
}

// What an object is: {type: "OB", "FB", "FC", "DB", "UDT", "Tags" or "Watch", language}, of the versions that are there.
// files: [yours, the other side's]
function kindOf(row, files) {
  if (row.kind === "tag" || /(^|\/)tags\//.test(row.file || "")) return { type: "Tags", language: "" };
  if (row.kind === "watch" || /(^|\/)watch\//.test(row.file || "")) return { type: "Watch", language: "" };
  const found = files.map(f => blocks.of(f)).filter(b => b.length), each = pick => [...new Set(found.map(pick).filter(Boolean))].join(" / ");
  return { type: each(b => b[0].kind) || (row.kind === "type" ? "UDT" : ""), language: each(b => b[0].kind === "DB" ? "" : b[0].language) };
}

let panel, handle;

const escape = text => String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// what each side of an object looks like: [your file, the TIA project]; "": it is not there
const SIDES = {
  same: ["", ""], here: ["changed", ""], tia: ["", "changed"], both: ["changed", "changed"], "only-here": ["new", null], "only-tia": [null, "new"], gone: ["", null],
  deleted: [null, ""], removed: [null, null], skipped: ["", "not readable"], "": ["", ""],
};
const PLC = { same: "=", differs: "\u2260 differs", unknown: "?" };
const differs = row => !["same", "skipped", "removed", ""].includes(row.status) || row.plc === "differs";

// every page of the extension that has a table looks the same
const shell = (nonce, classes, body) => `<!DOCTYPE html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-${nonce}';">
<style>
body { padding: 0 12px; } h2 { font-size: 15px; margin: 10px 0 6px; font-weight: normal; }
.bar { display: flex; gap: 8px; align-items: center; margin: 8px 0; flex-wrap: wrap; }
button { background: var(--vscode-button-secondaryBackground); color: var(--vscode-button-secondaryForeground); border: 0; padding: 5px 12px; cursor: pointer; }
button.primary { background: var(--vscode-button-background); color: var(--vscode-button-foreground); font-weight: bold; }
button:disabled { opacity: .45; cursor: default; }
table { border-collapse: collapse; width: 100%; } td, th { text-align: left; padding: 3px 8px; border-bottom: 1px solid var(--vscode-panel-border); }
tr[data-open] { cursor: pointer; } tr[data-open]:hover { background: var(--vscode-list-hoverBackground); }
.muted { opacity: .65; } .mine { color: var(--vscode-charts-orange); } .theirs { color: var(--vscode-charts-blue); }
.plc, .bad { color: var(--vscode-charts-red); } .good { color: var(--vscode-charts-green); } .unknown { opacity: .65; }
h2 span { margin: 0 14px; }
tr.both { background: var(--vscode-inputValidation-warningBackground); }
.card { --tone: var(--vscode-charts-blue); margin: 10px 0; padding: 4px 12px 10px; border-radius: 5px; border: 1px solid color-mix(in srgb, var(--tone) 35%, transparent); border-left-width: 4px; background: color-mix(in srgb, var(--tone) 7%, var(--vscode-editor-background)); }
.card.fine { --tone: var(--vscode-charts-green); } .card.wrong { --tone: var(--vscode-charts-red); } .card.warned, .card.ask { --tone: var(--vscode-charts-orange); }
body:not(.all) tr.equal { display: none; }
</style></head><body class="${classes}">
${body}</body></html>`;

const WHERE = { LeftMissing: "only in the PLC", RightMissing: "only in the project" };

// The PLC against the TIA project: step one, before the files. TIA tells which objects differ, not how.
function onlinePage(report, nonce) {
  const { address, error, differences } = report, count = differences.length;
  const state = error ? `<span class="unknown">? not compared</span>`
    : count ? `<span class="bad">\u2717 ${count} differ</span>` : `<span class="good">\u2713 same</span>`;
  const lines = differences.map(d => `<tr><td><b>${escape(d.name)}</b></td><td class="muted">${escape(d.path)}</td>
    <td class="plc">${WHERE[d.state] || "\u2260 differs"}</td></tr>`).join("");
  return shell(nonce, "", `<h2><b>TIA project</b> ${state} <b>PLC ${escape(address)}</b></h2>
<div class="muted">${error ? escape(error) : count
    ? "Choose which side wins. <b>Download</b> replaces what the PLC runs with the project's. <b>Upload</b> reads the PLC into a new project, keeps your current one and works on the new one; the PLC is not changed."
    : "The PLC runs what the project holds."} After that your files are compared with the project.</div>
<div class="bar">
  <button id="download" ${error || !count ? "disabled" : ""}>Download project \u2192 PLC</button>
  <button id="upload" ${error && !/configured for/.test(error) || !error && !count ? "disabled" : ""}>Upload PLC \u2192 new project</button>
  <button id="again">Compare again</button>
  <button id="files" class="primary">Next: files \u2194 project</button>
</div>
${count ? `<table><tr><th>Object</th><th>Where</th><th></th></tr>${lines}</table>` : ""}
<script nonce="${nonce}">
const host = acquireVsCodeApi();
for (const button of document.querySelectorAll("button")) button.onclick = () => {
  for (const b of document.querySelectorAll("button")) b.disabled = true;
  host.postMessage({ [button.id]: true });
};
</script>`);
}

// The one chain, files -> TIA project -> PLC, and where it is broken.
function chain(rows, plc) {
  const count = test => rows.filter(test).length;
  const here = count(r => ["here", "only-here", "both", "deleted"].includes(r.status)), tia = count(r => ["tia", "only-tia", "both"].includes(r.status));
  const project = plc && !plc.error ? count(r => r.plc === "differs") : null;
  const link = (bad, text) => `<span class="${bad === null ? "unknown" : bad ? "bad" : "good"}">${bad === null ? "?" : bad ? "\u2717" : "\u2713"} ${text}</span>`;
  return {
    here, tia, project,
    html: `<b>Your files</b> ${link(here + tia, here + tia ? [here && `${here} to push`, tia && `${tia} to pull`].filter(Boolean).join(", ") : "same")}
      <b>TIA project</b> ${link(project, project === null ? plc?.error ? "not compared" : "not asked" : project ? `${project} differ` : "same")} <b>PLC</b>`,
  };
}

const script = name => require("fs").readFileSync(require("path").join(__dirname, "media", name), "utf8");
const PANEL = `<style>
html, body { height: 100%; } body { display: flex; flex-direction: column; box-sizing: border-box; overflow: hidden; } [hidden] { display: none !important; }
.bar { margin: 5px 0; gap: 5px; } .bar i { flex: 1; } .bar button { padding: 3px 9px; } .bar b.sep { width: 1px; height: 18px; background: var(--vscode-panel-border); margin: 0 4px; }
.bar button.toggle { min-width: 28px; opacity: .55; } .bar button.toggle.on { opacity: 1; outline: 1px solid var(--vscode-focusBorder, #3794ff); }
#filter { background: var(--vscode-input-background); color: var(--vscode-input-foreground); border: 1px solid var(--vscode-input-border, #8886); padding: 3px 6px; width: 130px; }
.paths { display: grid; grid-template-columns: 1fr 44px 1fr; gap: 0; margin: 2px 0; } .paths div { border: 1px solid var(--vscode-panel-border); padding: 4px 8px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.paths span { text-align: center; align-self: center; }
#split { flex: 1; min-height: 0; display: grid; } #border { cursor: row-resize; background: var(--vscode-panel-border); opacity: .6; } #border:hover { opacity: 1; background: var(--vscode-focusBorder, #3794ff); }
#list { overflow: auto; outline: none; user-select: none; } #list table { table-layout: fixed; min-width: 880px; } #list td, #list th { padding: 3px 8px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
#list th { position: sticky; top: 0; background: var(--vscode-editor-background, #1e1e1e); z-index: 1; } #list th.op { text-align: center; } #list tr.both { background: none; }
#list td.op { text-align: center; font-weight: bold; cursor: pointer; font-size: 15px; padding: 1px; border-left: 1px solid var(--vscode-panel-border); border-right: 1px solid var(--vscode-panel-border); } #list td.op:hover { background: var(--vscode-list-hoverBackground); }
.op.blue { color: var(--vscode-charts-blue); } .op.green { color: var(--vscode-charts-green); } .op.red { color: var(--vscode-charts-red); } .op.grey { opacity: .75; } tr.both .op.grey { color: var(--vscode-charts-red); opacity: 1; }
#list tr.on { background: var(--vscode-list-activeSelectionBackground); color: var(--vscode-list-activeSelectionForeground); } td.new { color: var(--vscode-charts-green); } td.changed { color: var(--vscode-charts-blue); } #list tr.on td.new, #list tr.on td.changed { color: inherit; }
#list td.act { padding: 1px 6px; } .act div { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; } .act button { padding: 1px 4px; font-size: 12px; overflow: hidden; text-overflow: ellipsis; color: var(--vscode-foreground); background: none; border: 1px solid var(--vscode-panel-border); }
.act button:hover { background: var(--vscode-list-hoverBackground); } .act button.on { background: var(--vscode-button-background); color: var(--vscode-button-foreground); border-color: transparent; } #list tr.on .act button:not(.on) { color: inherit; border-color: currentColor; }
#nothing { padding: 8px; } .hint { text-align: center; font-size: 11px; opacity: .6; }
#detail { display: flex; flex-direction: column; min-width: 0; min-height: 0; padding-bottom: 8px; } #detail > .bar { flex: none; } #detail p { margin: 3px 0; }
.heads { display: grid; grid-template-columns: 1fr 132px 1fr; flex: none; padding: 1px 0 3px; } .heads b { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: normal; opacity: .8; padding-left: 6px; }
#parts { flex: 3; min-height: 60px; overflow: auto; border: 1px solid var(--vscode-panel-border); font-family: var(--vscode-editor-font-family, monospace); font-size: var(--vscode-editor-font-size, 13px); }
.pair { display: grid; grid-template-columns: 1fr 132px 1fr; min-height: 1.45em; line-height: 1.45em; } .side { min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; padding: 0 6px; color: inherit; } .side code { font: inherit; color: inherit; background: none; }
.gutter { display: grid; grid-template-columns: 38px 1fr 1fr 22px; background: var(--vscode-editorGutter-background, #8881); border: solid var(--vscode-panel-border); border-width: 0 1px; } .gutter span { opacity: .55; text-align: right; padding-right: 5px; user-select: none; } .gutter i { font-style: normal; white-space: nowrap; }
button.arrow { background: none; color: var(--vscode-charts-blue); padding: 0 3px; font: bold 15px/1.2 var(--vscode-font-family, sans-serif); } button.arrow:hover { background: var(--vscode-list-hoverBackground); } button.arrow.on { background: var(--vscode-button-background); color: var(--vscode-button-foreground); }
.part.changed .side { background: #3794ff24; } .part.changed mark { background: #3794ff5c; color: inherit; } .part.one .side { background: #4caf5030; } .part.took .side { background: #4caf5024; } .part .side.none { background: #88888824; }
.part.waits { box-shadow: inset 3px 0 var(--vscode-charts-red); } .part.at { outline: 1px solid var(--vscode-focusBorder, #3794ff); outline-offset: -1px; }
button.fold { display: block; width: 100%; padding: 1px; opacity: .7; font-size: 12px; }
#result { flex: 2; min-height: 60px; resize: none; margin-top: 5px; tab-size: 3; white-space: pre; font-family: var(--vscode-editor-font-family, monospace); font-size: var(--vscode-editor-font-size, 13px); background: var(--vscode-input-background); color: var(--vscode-input-foreground); border: 1px solid var(--vscode-focusBorder, #3794ff); }
</style>`;

// what the other side holds, in words: an upload without data types is not one that forgot them
function holds(rows) {
  const there = rows.filter(r => !["only-here", "gone", "removed", "skipped"].includes(r.status)), lost = rows.filter(r => r.status === "skipped");
  const count = (kind, one, many) => { const n = there.filter(r => r.kind === kind).length; return `${n || "no"} ${n === 1 ? one : many}`; };
  return `${count("block", "block", "blocks")}, ${count("type", "data type (UDT)", "data types (UDT)")}, ${count("tag", "tag table", "tag tables")}${lost.length ? `. Not readable: ${lost.map(r => escape(r.name)).join(", ")} (click for why)` : ""}`;
}

// other: {label} when the project is not the one the folder is synced with; decided: the files a choice was made for;
// more: {own: the PLC's name in the folder, there: what the other side is, check: {errors: [{file, line, message}]} after the
// last choices, undo: how many can be undone}. chosen: the only files to propose something for.
function page(rows, chosen, nonce, plc, other, decided = new Set(), more = {}) {
  const wanted = chosen?.map(file => file.toLowerCase());
  const inBoth = rows.filter(r => !["only-here", "only-tia", "gone", "skipped", "removed"].includes(r.status)).length;
  const into = other?.into, stranger = !into && rows.length > 3 && inBoth < rows.length / 2 && !rows.some(r => r.status === "same");
  const waits = row => row.status === "both" && !decided.has(row.file);
  const line = row => {
    const [file, project] = SIDES[row.status] || SIDES[""], done = decided.has(row.file);
    let ways = operations(row, other, stranger || wanted && !wanted.includes(String(row.file).toLowerCase()));
    if (done && other) ways = [["none", "\u2713", "green", other.into ? "Written" : "Decided"], ...(other.into ? [] : ways.filter(w => !["none", "mine"].includes(w[0])))];
    const shows = ["same", ""].includes(row.status || "") && row.plc !== "differs" ? "equal" : ["only-here", "gone"].includes(row.status) ? "left" : ["only-tia", "deleted"].includes(row.status) ? "right" : "differ";
    const side = (state, name, right) => { const cells = [`<td class="${state || ""}">${state === null ? "" : `<b>${escape(name)}</b>`}</td>`, `<td class="${state || "muted"}">${state || ""}</td>`]; return right ? cells.reverse().join("") : cells.join(""); };
    const open = row.file ? `data-open="${escape(row.file)}" data-status="${row.status}"` : `data-open="${escape(row.name)}" data-status=""`;
    return `<tr class="${row.status || "plc-only"}${done ? " done" : ""}" ${open} data-name="${escape(row.name)}" data-type="${escape(row.type)}" data-show="${shows}" data-ops="${escape(JSON.stringify(ways))}" title="${escape(row.why || row.file)}">${side(file, row.name)}<td class="type">${escape(row.type)}</td><td class="muted">${escape(row.language)}</td><td class="op"></td><td class="act"></td>${side(project, row.name, true)}${other ? "" : `<td class="${row.plc === "differs" ? "plc" : "muted"}">${PLC[row.plc] || "?"}</td>`}</tr>`;
  };
  const sorted = [...rows].sort((a, b) => waits(b) - waits(a) || differs(b) - differs(a) || a.name.localeCompare(b.name));
  const state = chain(rows, plc), differ = rows.filter(differs).length;
  const deployable = !state.tia && (state.here || state.project !== 0);
  const left = rows.filter(waits).length, solved = rows.filter(r => decided.has(r.file)).length;
  const progress = left ? `<b class="bad">${left} conflict${left > 1 ? "s" : ""} to resolve${solved ? `, ${solved} done` : ""}.</b> ` : solved ? `<b class="good">\u2713 All conflicts are resolved.</b> ` : differ ? "" : `<b class="good">\u2713 Everything is the same.</b> `;
  const errors = more.check?.errors || [], own = more.own || "Your files";
  const checked = !more.check ? "" : errors.length
    ? `<div class="bad">\u26a0 With these choices ${escape(more.own || "the program")} has ${errors.length} error${errors.length > 1 ? "s" : ""}: ${errors.slice(0, 3).map(e => `${escape(e.file)}:${e.line} ${escape(e.message)}`).join("; ")}${errors.length > 3 ? "; \u2026" : ""}. Blocks that belong together must come from the same side.</div>`
    : `<div class="good">\u2713 ${escape(more.own || "The program")} has no errors after these choices (checked offline).</div>`;
  const right = other ? other.label : more.there || "TIA project";
  const toggle = (what, sign, says) => `<button id="show-${what}" class="toggle" title="show: ${says}">${sign}</button>`;
  const sep = '<b class="sep"></b>';
  return shell(nonce, "all", `<div class="bar"><button id="again" title="Compare again">\u21bb</button>${sep}${toggle("left", "\u2192", into ? "only in the TIA project" : "only in your files")}${toggle("differ", "\u2260", "different")}${toggle("equal", "=", "the same")}${toggle("right", "\u2190", `only in ${escape(right)}`)}${sep}
<button id="some" title="Does what the selected rows say (Enter)" disabled></button><button id="apply" class="primary" title="Does what every row says. You confirm it first." disabled></button>${more.undo ? `<button id="undo" title="Puts back your files as they were before the last choice">\u21b6 Undo (${more.undo} file${more.undo > 1 ? "s" : ""})</button>` : ""}${sep}
<span class="muted">Set all:</span><button id="allmine" title="${into ? "Every row: the project keeps what it has" : other ? "Every row: keep your files as they are" : "Every row: your files into the TIA project. What you do not have is deleted there"}">${into ? "Keep the project's" : other ? "Keep mine" : "\u2192 Mine"}</button><button id="alltheirs" title="${into ? "Every row: as the PLC has it. What the PLC does not have is deleted in the project" : "Every row: into your files. What they do not have is deleted from your files"}">\u2190 ${other ? other.side === "PLC" ? "The PLC's" : "Theirs" : "TIA's"}</button>${into ? "" : `<button id="none" title="Every row: do nothing">\u2260 None</button>`}<i></i>
${into ? "" : other ? `<button id="files" title="your files against the TIA project you work on">Compare with your TIA project</button>` : `<button id="more" title="with the PLC, its own code, or another TIA project">Compare with\u2026</button><button id="deploy" ${deployable ? "" : "disabled"} title="your files into the TIA project and then into the PLC; asks before the PLC is touched">Deploy</button>`}
<input id="filter" placeholder="Filter" title="part of an object's name"></div>
<div class="paths"><div title="${into ? escape(into) : "your files"}"><b>${escape(own)}</b>${into ? ` <span class="muted">will be written to</span>` : more.own ? ` <span class="muted">your files</span>` : ""}</div><span class="${differ ? "bad" : "good"}">${differ || "="}</span><div title="${escape(right)}"><b>${escape(right)}</b> <span class="muted">${holds(rows)}</span></div></div>
${more.said ? `<div class="good">\u2713 ${escape(more.said)}</div>` : ""}<div>${into ? "" : progress}<span class="muted">${into ? "Nothing is written yet. Write backs the project up first and saves it only if it compiles. The PLC and your files stay as they are; so do the project's hardware and watch tables." : other ? "What you decide changes your files only; send them to your TIA project afterwards." : plc?.error ? escape(plc.error) : state.project ? `The PLC differs from the TIA project in ${state.project} object${state.project > 1 ? "s" : ""}.` : ""}</span></div>
${stranger ? `<div class="bad">\u26a0 This looks like another program: only ${inBoth} of ${rows.length} objects are on both sides, and none of them is the same. So nothing is proposed. Blocks taken one by one can break yours: set all to one side, or keep yours.</div>` : ""}${checked}
<div id="split"><div id="list" tabindex="0"><table><colgroup><col><col style="width:80px"><col style="width:52px"><col style="width:90px"><col style="width:40px"><col style="width:236px"><col style="width:96px"><col>${other ? "" : '<col style="width:80px">'}</colgroup><tr><th>Name</th><th></th><th>Type</th><th>Language</th><th class="op" title="what is done with it">*</th><th class="op">Action</th><th></th><th>Name</th>${other ? "" : "<th>PLC</th>"}</tr>${sorted.map(line).join("")}</table>
<div id="nothing" class="muted" hidden>No object to show with this filter.</div><div class="hint">Choose an action in each row, then ${other?.into ? "Write" : "Synchronize"}. Shift or Ctrl selects several rows: a button or Space then changes them all.</div></div>
<div id="border" title="drag"></div><div id="detail"></div></div>${PANEL}
<script nonce="${nonce}">${script("merge-diff.js")}</script><script nonce="${nonce}">${script("merge-page.js")}</script>`).replace("<body ", `<body data-word="${into ? "Write" : "Synchronize"}" ${chosen || into && !decided.size ? 'data-fresh="1" ' : ""}`);
}

// on(message) is told what was pressed; "chosen" are the files to check for a push (all when not given).
function open(context, html, on) {
  handle = on;
  if (!panel) {
    panel = vscode.window.createWebviewPanel("tiaScl.compare", "TIA Compare", vscode.ViewColumn.Active, { enableScripts: true, retainContextWhenHidden: true });
    panel.onDidDispose(() => { panel = undefined; }, null, context.subscriptions);
    panel.webview.onDidReceiveMessage(message => handle(message), null, context.subscriptions);
  }
  panel.webview.html = html;
  panel.reveal();
}
const nonce = () => require("crypto").randomBytes(16).toString("base64");
const show = (context, rows, chosen, on, plc, other, decided, more) => open(context, page(rows, chosen, nonce(), plc, other, decided, more), on);
const post = message => panel?.webview.postMessage(message);
const showOnline = (context, report, on) => open(context, onlinePage(report, nonce()), on);

module.exports = { show, post, showOnline, page, onlinePage, shell, escape, nonce, sendable, chain, operations, kindOf };
