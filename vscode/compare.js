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
  gone: ["✕", "no longer in TIA", "add it again, or delete your file"],
  deleted: ["✕", "deleted here", "push deletes it in TIA"],
  skipped: ["–", "not compared", ""],
  same: ["=", "identical", ""],
};
const PUSHABLE = file => /\.(scl|udt|db|awl)$/i.test(file || "") || /\/(tags|blocks|watch)\/.*\.xml$/i.test(file || "");
const sendable = row => PUSHABLE(row.file) && ["here", "only-here", "gone", "both", "deleted"].includes(row.status);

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
    : ["push", "\u2192", "green", "Send your file into the TIA project", ["only-here", "gone"].includes(row.status) ? "Add to TIA" : "Keep mine"]);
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
    gone: [none("\u2260", "No longer in the TIA project. Nothing is done with your file"), push, gone("Delete your file too. A copy is kept")],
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

// What to do now: {tone of the card, title, hint, button: [id, text], stage: the step it is about}. Every state has one.
function nextStep(rows, state, plc, other, { left, solved, stranger, inBoth }) {
  const n = (count, one = "object") => `${count} ${one}${count === 1 ? "" : "s"}`, done = solved && !left ? "\u2713 All conflicts are resolved. " : "";
  const list = test => { const found = rows.filter(test).map(r => escape(r.name)); return `${found.slice(0, 5).join(", ")}${found.length > 5 ? ` and ${found.length - 5} more` : ""}`; };
  const gone = rows.filter(r => r.status === "gone").length;
  const conflict = { tone: "ask", stage: "sync", title: `${n(left, "conflict")} to resolve${solved ? `, ${solved} done` : ""}`, button: ["nextconflict", "Show the conflict"],
    hint: `Both sides changed ${list(r => r.status === "both")}. Press the version you want in its row, or choose line by line below the list.` };
  if (other?.into) return { tone: "", stage: "sync", title: "Choose what goes into the TIA project", hint: "Press a button in each row, then <b>Write</b>. The project is backed up first and saved only if it compiles. The PLC and your files stay as they are; so do the project's hardware and watch tables." };
  if (stranger) return { tone: "wrong", stage: "sync", title: "\u26a0 This looks like another program", hint: `Only ${inBoth} of ${rows.length} objects are on both sides, and none of them is the same, so nothing is proposed. Blocks taken one by one can break yours: set every row to one side, or keep yours.` };
  if (other) return left ? { ...conflict, hint: `${conflict.hint} This changes your files only.` } : { tone: rows.some(differs) ? "" : "fine", stage: rows.some(differs) ? "sync" : "", title: `${done}${rows.some(differs) ? "Choose what you want from there" : "\u2713 Everything is the same"}`, hint: "What you decide changes your files only; send them to your TIA project afterwards." };
  if (gone) return { tone: "wrong", stage: "sync", title: `\u26a0 The TIA project no longer has ${n(gone)} of yours`, button: ["writeback", `Write ${gone > 1 ? `all ${gone}` : "it"} back to TIA`],
    hint: `${list(r => r.status === "gone")}. Do not download before ${gone > 1 ? "they are" : "it is"} back: the PLC would lose ${gone > 1 ? "them" : "it"} too.` };
  if (left) return conflict;
  if (state.tia) return { tone: "", stage: "sync", title: `${done}TIA has ${n(state.tia, "change")} you don't have`, hint: "Look at the rows below. Press <b>2 Synchronize</b> to do what they say; then you can deploy." };
  if (state.here) return { tone: "", stage: "deploy", title: `${done}${n(state.here)} of yours ${state.here > 1 ? "are" : "is"} not in TIA yet`, hint: `Press <b>3 Deploy</b>: it sends ${state.here > 1 ? "them" : "it"} to TIA, compiles and downloads. You confirm before the PLC is touched. Synchronize alone only sends to TIA.` };
  if (state.project) return { tone: "", stage: "deploy", title: `${done}The PLC differs in ${n(state.project)}`, hint: `Your files and the TIA project are the same. Press <b>3 Deploy</b> to download. Different on the PLC: ${list(r => r.plc === "differs")}.` };
  if (state.project === null) return { tone: "ask", stage: "", title: `${done}The PLC was not compared`, hint: `Your files and the TIA project are the same.${plc?.error ? ` ${escape(plc.error)}` : " Choose the PLC's address, then compare again."}` };
  return { tone: "fine", stage: "", title: `${done}\u2713 Everything is the same`, hint: "Your files, the TIA project and the PLC agree. Nothing to do." };
}

// what is different about a row, in words
function different(row, other, done) {
  const into = other?.into, plc = other?.side === "PLC", there = other ? plc ? "the PLC" : "the other project" : "TIA";
  if (done) return into ? "\u2713 written" : "\u2713 decided";
  if (into && ["tia", "here", "both"].includes(row.status)) return "Different";
  return { same: row.plc === "differs" ? "Only the PLC differs" : "The same", here: "You changed it", tia: `Changed in ${there}`, both: "Both sides changed it",
    "only-here": `Only in ${into ? "the project" : "your files"}`, "only-tia": `New: only in ${there}`, gone: into ? "Only in the project" : `No longer in ${there}`, deleted: "You deleted the file", removed: "Deleted",
    skipped: "Not compared" }[row.status] || (row.plc === "differs" ? "Only the PLC differs" : "TIA's own block");
}

const script = name => require("fs").readFileSync(require("path").join(__dirname, "media", name), "utf8");
const PANEL = `<style>
html, body { height: 100%; } body { display: flex; flex-direction: column; box-sizing: border-box; overflow: hidden; } [hidden] { display: none !important; }
.bar { margin: 5px 0; gap: 5px; } .bar i { flex: 1; } .bar button { padding: 3px 9px; } .bar b.sep { width: 1px; height: 18px; background: var(--vscode-panel-border); margin: 0 4px; }
#filter { background: var(--vscode-input-background); color: var(--vscode-input-foreground); border: 1px solid var(--vscode-input-border, #8886); padding: 3px 6px; width: 150px; }
.chain { margin: 8px 0 2px; flex: none; font-size: 12px; display: flex; flex-wrap: wrap; gap: 2px 8px; } .chain .link { white-space: nowrap; } .chain .end span { opacity: .7; }
.steps { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); gap: 8px; margin: 8px 0 4px; flex: none; }
.steps button { text-align: left; padding: 7px 12px; border: 1px solid var(--vscode-panel-border); border-radius: 5px; background: none; color: var(--vscode-foreground); }
.steps button > b { display: block; font-size: 14px; } .steps small { display: block; font-size: 12px; opacity: .85; min-height: 1.3em; } .steps button:hover:enabled { background: var(--vscode-list-hoverBackground); }
.steps button.now, .steps button.now:hover:enabled { background: var(--vscode-button-background, #0e639c); color: var(--vscode-button-foreground, #fff); border-color: transparent; } .steps button.now .op, .steps button.now .muted, .steps button.now .bad { color: inherit; }
.steps button#deploy.now, .steps button#deploy.now:hover:enabled { background: #2e7d32; color: #fff; } .steps button:disabled { opacity: .55; }
.card.step { display: flex; align-items: center; gap: 12px; flex: none; margin: 4px 0; padding: 7px 12px; } .card.step span { flex: 1; } .card.step span > b:first-child { display: block; font-size: 14px; } .card.step button { font-weight: bold; padding: 6px 14px; white-space: nowrap; background: var(--vscode-button-background); color: var(--vscode-button-foreground); }
.bar button.chip, details.pop > summary { border: 1px solid var(--vscode-panel-border); border-radius: 11px; padding: 2px 10px; background: none; color: var(--vscode-foreground); cursor: pointer; list-style: none; } .bar button.chip:hover, details.pop > summary:hover { background: var(--vscode-list-hoverBackground); }
.bar button.chip.on { border-color: var(--vscode-focusBorder, #3794ff); background: color-mix(in srgb, var(--vscode-focusBorder, #3794ff) 18%, transparent); }
details.pop { position: relative; } details.pop > div { position: absolute; right: 0; top: calc(100% + 4px); z-index: 5; width: 430px; max-width: 86vw; max-height: 60vh; overflow: auto; padding: 8px 12px; border: 1px solid var(--vscode-focusBorder, #3794ff); border-radius: 5px; background: var(--vscode-editorWidget-background, #252526); box-shadow: 0 4px 14px #0006; }
details.pop .item { display: grid; grid-template-columns: 150px 1fr; gap: 10px; align-items: center; padding: 5px 0; } details.pop .item + .item { border-top: 1px solid var(--vscode-panel-border); } details.pop .item span { font-size: 12px; opacity: .85; } details.pop p { margin: 5px 0; }
.group { display: flex; } .group button { border: 1px solid var(--vscode-panel-border) !important; margin-left: -1px; background: none; color: var(--vscode-foreground); } .group button:hover:enabled { background: var(--vscode-list-hoverBackground); }
.steps #will b { display: inline; margin-right: 10px; font-weight: normal; white-space: nowrap; }
button:focus-visible, summary:focus-visible, tr:focus-visible, #list:focus-visible { outline: 1px solid var(--vscode-focusBorder, #3794ff); outline-offset: -1px; }
#pane { display: flex; flex-direction: column; min-height: 0; } #pane > #list { flex: 1; min-height: 0; } #split.alone #border, #split.alone #detail { display: none; } #split.alone { grid-template-rows: 1fr !important; }
#split { flex: 1; min-height: 0; display: grid; } #border { cursor: row-resize; background: var(--vscode-panel-border); opacity: .6; } #border:hover { opacity: 1; background: var(--vscode-focusBorder, #3794ff); }
#list { overflow: auto; outline: none; user-select: none; } #list table { table-layout: fixed; min-width: 560px; } #list td, #list th { padding: 3px 8px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
#list th { position: sticky; top: 0; background: var(--vscode-editor-background, #1e1e1e); z-index: 1; } #list tr.both { background: none; }
.op.blue { color: var(--vscode-charts-blue); } .op.green { color: var(--vscode-charts-green); } .op.red { color: var(--vscode-charts-red); }
#list tr.both td.diff { color: var(--vscode-charts-red); } #list tr.equal, #list tr.same { opacity: .8; }
#list tr.on { background: var(--vscode-list-activeSelectionBackground); color: var(--vscode-list-activeSelectionForeground); } #list tr.on td.diff { color: inherit; }
#list td.act { padding: 1px 6px; } .act div { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; } .act button { padding: 1px 4px; font-size: 12px; overflow: hidden; text-overflow: ellipsis; color: var(--vscode-foreground); background: none; border: 1px solid var(--vscode-panel-border); }
.act button:hover { background: var(--vscode-list-hoverBackground); } .act button.on { background: var(--vscode-button-background); color: var(--vscode-button-foreground); border-color: transparent; } #list tr.on .act button:not(.on) { color: inherit; border-color: currentColor; }
.bar.gate { flex: none; border: 1px solid var(--vscode-focusBorder, #3794ff); padding: 6px 8px; }
#nothing { padding: 8px; }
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
  const into = other?.into, stranger = !into && rows.length > 3 && inBoth < rows.length / 2 && !rows.some(r => r.status === "same")
    && rows.some(r => !["only-here", "gone"].includes(r.status));  // an empty PLC is not another program
  const waits = row => row.status === "both" && !decided.has(row.file);
  const line = row => {
    const done = decided.has(row.file);
    let ways = operations(row, other, stranger || wanted && !wanted.includes(String(row.file).toLowerCase()));
    if (done && other) ways = [["none", "\u2713", "green", other.into ? "Written" : "Decided"], ...(other.into ? [] : ways.filter(w => !["none", "mine"].includes(w[0])))];
    const shows = !["same", "", "skipped", "removed"].includes(row.status || "") ? "work" : row.plc === "differs" ? "plc" : row.status === "skipped" ? "work" : "equal";
    const open = row.file ? `data-open="${escape(row.file)}" data-status="${row.status}"` : `data-open="${escape(row.name)}" data-status=""`;
    return `<tr class="${row.status || "plc-only"}${done ? " done" : ""}" ${open} data-name="${escape(row.name)}" data-type="${escape(row.type)}" data-show="${shows}" data-ops="${escape(JSON.stringify(ways))}" title="${escape(row.why || row.file)}"><td><b>${escape(row.name)}</b></td><td class="type">${escape(row.type)}<span class="muted"> ${escape(row.language)}</span></td><td class="diff">${escape(different(row, other, done))}</td><td class="act"></td>${other ? "" : `<td class="${row.plc === "differs" ? "plc" : "muted"}">${PLC[row.plc] || "?"}</td>`}</tr>`;
  };
  const sorted = [...rows].sort((a, b) => waits(b) - waits(a) || differs(b) - differs(a) || a.name.localeCompare(b.name));
  const state = chain(rows, plc), differ = rows.filter(differs).length;
  const deployable = !state.tia && !rows.some(r => r.status === "gone") && (state.here || state.project !== 0);
  const left = rows.filter(waits).length, solved = rows.filter(r => decided.has(r.file)).length;
  const errors = more.check?.errors || [], own = more.own || "Your files";
  const checked = !more.check ? "" : errors.length
    ? `<div class="bad">\u26a0 With these choices ${escape(more.own || "the program")} has ${errors.length} error${errors.length > 1 ? "s" : ""}: ${errors.slice(0, 3).map(e => `${escape(e.file)}:${e.line} ${escape(e.message)}`).join("; ")}${errors.length > 3 ? "; \u2026" : ""}. Blocks that belong together must come from the same side.</div>`
    : `<div class="good">\u2713 ${escape(more.own || "The program")} has no errors after these choices (checked offline).</div>`;
  const right = other ? other.label : more.there || "TIA project";
  const shows = row => /data-show="(\w+)"/.exec(line(row))[1], count = {};
  for (const row of rows) count[shows(row)] = (count[shows(row)] || 0) + 1;
  const chip = (what, says, title) => `<button id="show-${what}" class="chip" ${count[what] ? "" : "hidden"} title="${title}">${says.replace("#", count[what] || 0)}</button>`;
  // a download that waits for these differences: what is left of them, and the two ways out
  const open = rows.filter(r => !["same", "skipped", "removed"].includes(r.status)), gate = more.gate;
  const named = `${open.slice(0, 6).map(r => escape(r.name)).join(", ")}${open.length > 6 ? ", \u2026" : ""}`;
  const waiting = !gate ? "" : `<div class="bar gate"><span><b>Download of ${escape(gate.name || "the program")} to ${escape(gate.ip)} is waiting.</b> ${open.length
    ? `<span class="bad">${open.length} object${open.length > 1 ? "s" : ""} differ: ${named}.</span> Choose an action in the rows below and press Synchronize; then continue. The PLC gets what the TIA project holds.`
    : `<span class="good">\u2713 Your files and the TIA project are the same.</span>`}</span><i></i>
<button id="gate-go" class="${open.length ? "" : "primary"}">${open.length ? "Download anyway" : "Continue download"}</button><button id="gate-cancel">Cancel download</button></div>`;
  // where it goes, in so many words: a folder's PLC may have another name in the TIA project
  const link = (bad, text) => `<span class="link ${bad === null ? "unknown" : bad === "todo" ? "theirs" : bad ? "bad" : "good"}">\u2014 ${text} \u2014</span>`;
  const end = (name, says, title) => `<span class="end" title="${escape(title || says)}"><b>${escape(name)}</b></span>`;
  const both = rows.filter(r => r.status === "both").length, moves = [state.here > both && `${state.here - both} to send`, state.tia > both && `${state.tia - both} to take`, both && `${both} conflict${both > 1 ? "s" : ""}`].filter(Boolean).join(" \u00b7 "), lost = other ? 0 : rows.filter(r => r.status === "gone").length;
  const path = `<div class="chain">${end(own, into ? "will be written to" : "your files", into)}${other ? link(differ ? "todo" : false, differ ? `${differ} differ` : "\u2713 same") : link(lost || both ? true : moves ? "todo" : false, lost ? `${lost} missing` : moves || "\u2713 same")}${end(right, `${!other && more.station ? `${escape(more.station)}: ` : ""}${holds(rows)}`)}${other ? "" : `${link(state.project === null ? null : state.project ? "todo" : false,
    state.project === null ? plc?.error ? "not compared" : "not asked" : state.project ? `${state.project} differ` : "\u2713 same")}${end(more.ip ? `PLC ${more.ip}` : "PLC", state.project === null ? "what it runs is not known" : "what it runs")}`}</div>`;
  const now = nextStep(rows, state, plc, other, { left, solved, stranger, inBoth }), word = into ? "Write" : "Synchronize";
  const card = gate ? "" : `<div class="card step ${now.tone}"><span><b>${now.title}</b>${now.hint}</span>${now.button ? `<button id="${now.button[0]}">${now.button[1]}</button>` : ""}</div>`;
  // the way, as three buttons: the one to press now is filled
  const at = stage => now.stage === stage && !now.button && !gate ? "now" : "";
  const waitsFor = state.tia || rows.some(r => r.status === "gone") ? "waits for step 2" : deployable ? "files \u2192 TIA \u2192 PLC, you confirm" : "nothing to deploy";
  const steps = `<div class="steps"><button id="again" title="Compares again. Changes nothing"><b>1 Compare \u21bb</b><small>${differ ? `${differ} differ` : "\u2713 all the same"}</small></button>
<button id="apply" class="${at("sync")}" title="Does what the rows below say. You confirm it first; nothing goes to the PLC" disabled><b>2 ${word}</b><small id="will"></small></button>
${other ? "" : `<button id="deploy" class="${at("deploy")}" ${deployable ? "" : "disabled"} title="${deployable ? "your files into the TIA project and then into the PLC; asks before the PLC is touched" : waitsFor === "waits for step 2" ? "Not yet: Synchronize first" : "Nothing to deploy"}"><b>3 Deploy \u25b6</b><small>${waitsFor}</small></button>`}</div>`;
  const item = (id, name, text) => `<div class="item"><button id="${id}">${name}</button><span>${text}</span></div>`;
  const menu = into ? "" : `<details class="pop"><summary>More \u25be</summary><div>${other ? item("files", "Compare with TIA", "Back to your files against the TIA project you work on.")
    : item("more", "Compare with\u2026", "With the PLC's own code, line by line, or with another TIA project.") + item("load", "Download only\u2026", "Sends what the TIA project holds to the PLC, without your newer files. You confirm it first.") + item("other", "Other downloads\u2026", "All blocks, the hardware, or a first load of an empty PLC. Asks first.")}</div></details>`;
  const from = other?.side === "PLC" ? "the PLC" : other ? "the other project" : "TIA";
  const help = `<details class="pop"><summary title="What the buttons and words mean">? Help</summary><div>
<p><b>The list</b> shows only what needs you. Click a row to see its lines. The filled button in a row is what will be done; press it again for nothing.</p>
<p><b class="op blue">\u2190</b> ${into ? "writes the PLC's version into the TIA project" : `takes the version of ${from} into your file`}.${other ? "" : ` <b class="op green">\u2192</b> sends your file into the TIA project.`} <b class="op red">\u2715</b> deletes.</p>
<p><b>${word}</b> does what the rows say, after one question. ${into ? "" : "Your old files are kept, and Undo puts them back. "}Nothing goes to a PLC.</p>
${other ? "" : "<p><b>Deploy</b> does the rest: your files into TIA, compile, save, download, and a comparison at the end. It asks before the PLC is touched.</p>"}
<p><b>Keys:</b> \u2191 \u2193 move, Space changes the choice, Shift or Ctrl selects several rows, F7 goes to the next difference.</p></div></details>`;
  const sent = other?.side === "PLC" ? "The PLC's" : other ? "Theirs" : "TIA's", choices = rows.filter(r => r.file && !["same", "skipped", "removed"].includes(r.status)).length;
  return shell(nonce, "all", `${path}${waiting}${steps}${card}
${more.said ? `<div class="good">\u2713 ${escape(more.said)}</div>` : ""}${checked}
<div class="bar"><span class="muted" ${choices > 2 ? "" : "hidden"}>Set every row:</span><div class="group" ${choices > 2 ? "" : "hidden"}><button id="alltheirs" title="${into ? "Every row: as the PLC has it. What the PLC does not have is deleted in the project" : "Every row: into your files. What they do not have is deleted from your files"}">\u2190 ${sent}</button>${into ? "" : `<button id="none" title="Every row: do nothing">Nothing</button>`}<button id="allmine" title="${into ? "Every row: the project keeps what it has" : other ? "Every row: keep your files as they are" : "Every row: your files into the TIA project. What you do not have is deleted there"}">${into ? "Keep the project's" : other ? "Keep mine" : "Mine \u2192"}</button></div><button id="some" title="Does what the selected rows say (Enter)" disabled hidden></button>
${chip("plc", "Only the PLC differs: #", "Your files and the TIA project agree on these; a deploy brings them to the PLC")}${chip("equal", "The same: #", "Show or hide what is the same everywhere")}<i></i>
${more.undo ? `<button id="undo" title="Puts back your files as they were before the last choice">\u21b6 Undo (${more.undo} file${more.undo > 1 ? "s" : ""})</button>` : ""}<input id="filter" placeholder="Find an object" title="part of an object's name, or a type such as FB" ${rows.length > 12 ? "" : "hidden"}>${menu}${help}</div>
<div id="split" class="alone"><div id="pane"><div id="list" tabindex="0"><table><colgroup><col><col style="width:84px"><col style="width:170px"><col style="width:230px">${other ? "" : '<col style="width:76px">'}</colgroup><tr><th>Object</th><th>Type</th><th>Difference</th><th>What to do</th>${other ? "" : "<th>PLC</th>"}</tr>${sorted.map(line).join("")}</table>
<div id="nothing" class="muted" hidden></div></div></div>
<div id="border" title="drag"></div><div id="detail"></div></div>${PANEL}
<script nonce="${nonce}">${script("merge-diff.js")}</script><script nonce="${nonce}">${script("merge-page.js")}</script>`).replace("<body ", `<body data-word="${word}" data-side="${into ? "the project" : "your files"}" ${chosen || into && !decided.size ? 'data-fresh="1" ' : ""}`);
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
