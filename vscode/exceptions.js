"use strict";
// What went wrong while a program ran, in a simulation or a test (softplc.js keeps the list), as a page: what it means,
// where it happened with its source, who called, and what to do about it.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const { shell, escape, nonce } = require("./compare");

const AROUND = 3;  // source lines before and after

const CHECK = { label: "Check the program", command: "tiaScl.check" }, COMPARE = { label: "Compare with TIA", command: "tiaScl.compare" };
// [kind or none, what the message says or none, a short name for it, what to do, more buttons]
const KNOWN = [
  [null, /Tag__\d{15,}/, "a name that only TIA knows", "TIA made this name for an address such as %MW50 and put it into the source. Compare with TIA and take its version: it has the address again. Or write the address yourself.", [COMPARE]],
  [null, /^"(.+?)" is not a DB, a tag or a block/, m => `"${m[1]}" is not in the program`, "No file of this PLC declares this name. Check its spelling. If TIA has it, compare and take it into your files.", [CHECK, COMPARE]],
  [null, /is not a parameter of/, "wrong parameter name", "The block has no parameter of this name. Compare the call with the block's declaration.", [CHECK]],
  ["index", null, "array index out of bounds", "Test the index before it is used, for example IF #i >= 0 AND #i <= 9 THEN. In a loop, compare its end with the array's upper bound."],
  ["division", /by zero/, "division by zero", "Test the divisor before the division: IF #n <> 0 THEN."],
  ["division", null, "not a number", "A Real became infinite or NaN. Look for a division by a very small number, or the root or logarithm of a negative one."],
  ["overflow", null, "number too big", "The value does not fit its data type and is cut. Use a larger type, and convert before the calculation: INT_TO_DINT(#a) * #b."],
  ["conversion", null, "conversion loses the value", "Limit the value to what the target type can hold, or choose a larger target type."],
  ["string", null, "text cut off", "The variable is too short for the text. Declare a longer String[n]."],
  ["unset", null, "read before it was written", "A real PLC has any value there. Give it a value at the block's start, in every branch."],
  ["buffer", null, "beyond the buffer", "The length or the start is outside the array. Limit it to the array's size."],
  ["not supported", null, "not known to the simulation", "This is a limit of the simulation, a real PLC may run it. Test this part on PLCSIM."],
  ["recursion", null, "calls nested too deep", "The blocks call each other without an end. Look at who called whom."],
  [null, /more than a million times|watchdog|cycle time/, "endless loop", "The loop never ends in one cycle. Check that its condition changes inside it."],
  ["I/O", null, "no partner for the I/O exchange", "The other simulated PLC does not run. Start it, or change the table.", [{ label: "Open the I/O exchange", command: "tiaScl.softplcTransfers" }]],
  ["backend", null, "runs on Python, not C++", "C++ cannot run this program. Python runs all of it, only slower. Nothing to do."],
];

// {title, hint, fixes}: an exception for a person
function explain(found) {
  for (const [kind, text, title, hint, fixes] of KNOWN) {
    const match = text ? text.exec(found.message) : [];
    if (match && (!kind || kind === found.kind)) return { title: typeof title === "function" ? title(match) : title, hint, fixes: fixes || [] };
  }
  return { title: found.stop || found.kind === "STOP" ? "the program stopped" : found.kind, hint: "", fixes: [] };
}
const where = found => found.block ? `${found.block}${found.line ? ` line ${found.line}` : ""}` : found.file ? `${path.basename(found.file)}${found.line ? ` line ${found.line}` : ""}` : found.plc;

// the source around the line as it ran: {first, lines}; none for a ladder block, whose line is one of its SCL form
function excerpt(file, line) {
  if (!file || !line || /\.(xml|json)$/i.test(file)) return undefined;
  try {
    const all = fs.readFileSync(file, "utf8").replace(/^\ufeff/, "").split(/\r?\n/);
    if (line > all.length) return undefined;
    const first = Math.max(1, line - AROUND);
    return { first, lines: all.slice(first - 1, line + AROUND).map(text => text.slice(0, 400)) };
  } catch { return undefined; }
}
// was the line edited since?
function edited(found) {
  const now = found.source && excerpt(found.file, found.line);
  return !!found.source && (!now || now.lines[found.line - now.first] !== found.source.lines[found.line - found.source.first]);
}

// a report's message without what was added to it for Problems: this page shows that by itself
const bare = message => message.replace(/^.*? of its SCL form \(softplc scl\): /, "").replace(/ \[[^[\]]*; cycle \d+(, \d+ times)?(; called from .*)?\]$/, "");

const time = at => new Date(at).toLocaleTimeString();
// as text, for a mail or a chat
const plain = found => [`${found.severity}: ${where(found)}: ${found.message}`, `PLC ${found.plc}${found.kind ? `, ${found.kind}` : ""}${found.cycle !== undefined ? `, cycle ${found.cycle}` : ""}, ${found.count}×`,
  ...(found.file ? [`${found.file}${found.line ? `:${found.line}` : ""}`] : []), ...(found.calls || []).map(call => `  called from ${call}`),
  ...(found.source ? found.source.lines.map((text, n) => `${found.source.first + n === found.line ? ">" : " "} ${String(found.source.first + n).padStart(4)}  ${text}`) : [])].join("\n");

function card(found, several) {
  const { title, hint, fixes } = explain(found), key = escape(found.key), bad = found.severity === "error";
  const button = (action, label, tip, first) => `<button data-key="${key}" data-act="${action}" ${first ? 'class="primary"' : ""} title="${escape(tip)}">${escape(label)}</button>`;
  const ladder = /\.xml$/i.test(found.file || "");
  const source = found.source && `<pre class="code" data-key="${key}" data-act="open" title="Open this line">${found.source.lines.map((text, n) => {
    const number = found.source.first + n;
    return `<span class="${number === found.line ? "hit" : ""}"><i>${number}</i>${escape(text) || " "}</span>`;
  }).join("")}</pre>`;
  const stack = found.stack?.length ? found.stack.map((c, n) => c.file ? `<a href="#" data-key="${key}" data-act="call" data-n="${n}">${escape(c.block)} line ${c.line}</a>` : `${escape(c.block)} line ${c.line}`)
    : (found.calls || []).map(call => escape(call));
  const facts = [found.scripts?.length ? `test ${found.scripts.map(s => path.basename(s)).join(", ")}` : found.kind === "backend" ? "" : "simulation", several ? found.plc : "",
    found.cycle !== undefined ? `cycle ${found.cycle}` : "", found.count > 1 ? `${found.count} times` : "", time(found.at)].filter(Boolean).join(" · ");
  const again = found.scripts?.length ? button("test", "Run the test again", "Runs your files as they are now", edited(found))
    : found.kind === "backend" || found.kind === "I/O" ? "" : button("reload", "Load changes and restart", `Loads your files into the simulation of ${found.plc} and starts it again. Its values start afresh.`, edited(found));
  return `<details class="card ${bad ? "wrong" : "warned"}" data-row="${key}" data-severity="${bad ? "error" : "warning"}"><summary><b class="${bad ? "bad" : "warn"}">${bad ? "✗" : "⚠"}</b> <b>${escape(where(found))}</b>: ${escape(title)}
<span class="facts">${found.stop ? '<span class="stop">STOP</span> ' : ""}${escape(facts)}</span></summary>
<p class="said">${escape(found.message)}</p>${source || ""}
${edited(found) ? `<p class="muted">You changed this line since. The code above is what ran.</p>` : ""}${ladder && found.line > 0 ? `<p class="muted">A ladder block: the line is one of its SCL form.</p>` : ""}
${stack.length ? `<p><span class="muted">Called from</span> ${stack.join(' <span class="muted">←</span> ')}</p>` : ""}
${hint ? `<p class="hint"><b>What to do:</b> ${escape(hint)}</p>` : ""}
<div class="bar">${found.file ? button("open", ladder ? "Open the block" : found.kind === "I/O" ? "Open the file" : `Open line ${found.line || 1}`, found.file, !edited(found)) : ""}${fixes.map((f, n) => button(`fix${n}`, f.label, f.label)).join("")}${again}${button("copy", "Copy", "Copies all of this as text")}${button("clear", "Remove", "Takes it off this list")}</div></details>`;
}

// the part that changes while the page is open. list: the latest first
function content(list) {
  const errors = list.filter(f => f.severity === "error").length, warnings = list.length - errors, several = new Set(list.map(f => f.plc)).size > 1;
  if (!list.length) return `<div class="card fine"><h2><b class="good">✓</b> No exceptions.</h2><p class="muted">What goes wrong while a simulation or a test runs is listed here.</p></div>`;
  return `<div class="bar"><h2>${[errors && `<b class="bad">${errors} error${errors > 1 ? "s" : ""}</b>`, warnings && `<b class="warn">${warnings} warning${warnings > 1 ? "s" : ""}</b>`].filter(Boolean).join(", ")}</h2>
${errors && warnings ? `<button id="only" title="Show or hide the warnings">Errors only</button>` : ""}<i class="grow"></i><button id="clear" title="Empties this list">Clear all</button></div>${list.map(f => card(f, several)).join("")}`;
}

const page = (list, key, chosen) => shell(key, "", `<div id="list">${content(list)}</div>
<style>.warn { color: var(--vscode-editorWarning-foreground, #bf8803); } .grow { flex: 1; } p { margin: 8px 0; } .card.fine { padding-bottom: 4px; }
summary { cursor: pointer; padding: 5px 0 3px; line-height: 1.5; } .facts { opacity: .75; margin-left: 10px; font-size: .92em; } .stop { color: var(--vscode-charts-red); font-weight: bold; }
.said { white-space: pre-wrap; overflow-wrap: anywhere; } .card .bar { margin-bottom: 2px; } a { color: var(--vscode-textLink-foreground); }
.code { margin: 8px 0; padding: 6px 0; overflow-x: auto; cursor: pointer; background: var(--vscode-editor-background); border: 1px solid var(--vscode-panel-border); font-family: var(--vscode-editor-font-family, monospace); font-size: var(--vscode-editor-font-size, 13px); tab-size: 4; }
.code span { display: block; width: max-content; min-width: 100%; box-sizing: border-box; padding-right: 12px; line-height: 1.5; } .code i { display: inline-block; width: 44px; padding-right: 12px; text-align: right; opacity: .55; font-style: normal; box-sizing: border-box; }
.code .hit { background: color-mix(in srgb, var(--tone) 24%, transparent); } .code .hit i { opacity: 1; font-weight: bold; }
.few .card[data-severity="warning"] { display: none; } button:focus-visible, summary:focus-visible, a:focus-visible { outline: 1px solid var(--vscode-focusBorder); outline-offset: 1px; }</style>
<script nonce="${key}">
const host = acquireVsCodeApi(), list = document.getElementById("list"), cards = () => [...list.querySelectorAll("[data-row]")];
let few = false;
function choose(key) {
  const wanted = cards().find(c => c.dataset.row === key) || (cards().some(c => c.open) ? null : cards()[0]);
  if (wanted) { wanted.open = true; if (key) wanted.scrollIntoView({ block: "nearest" }); }
}
const filter = () => { document.body.classList.toggle("few", few); const only = document.getElementById("only"); if (only) only.textContent = few ? "Show the warnings too" : "Errors only"; else document.body.classList.remove("few"); };
list.onclick = event => {
  const on = event.target.closest("[data-act], #only, #clear");
  if (!on) return;
  if (on.id === "only") { few = !few; return filter(); }
  if (on.id === "clear") return host.postMessage({ act: "clearall" });
  event.preventDefault();
  host.postMessage({ act: on.dataset.act, key: on.dataset.key, n: +on.dataset.n || 0 });
  if (on.dataset.act === "copy") { on.textContent = "Copied"; setTimeout(() => { on.textContent = "Copy"; }, 1500); }
};
addEventListener("message", ({ data }) => {
  if (data.html !== undefined) {
    const open = new Set(cards().filter(c => c.open).map(c => c.dataset.row)), known = new Set(cards().map(c => c.dataset.row)), had = known.size;
    list.innerHTML = data.html;
    for (const c of cards()) c.open = open.has(c.dataset.row);
    filter();
    if (!had) choose();
  }
  if (data.choose) { few = false; filter(); choose(data.choose); }
});
choose(${JSON.stringify(chosen || "").replace(/</g, "\\u003c")});
</script>`);

let panel, drawn;

// soft: {exceptions, clearExceptions(), onDidChangeTreeData}
const listed = soft => [...soft.exceptions].map(([key, found]) => ({ ...found, key })).reverse();

async function act(soft, message) {
  if (message.act === "clearall") return soft.clearExceptions();
  const held = soft.exceptions.get(message.key);
  if (!held) return;
  const run = (command, ...args) => vscode.commands.executeCommand(command, ...args);
  if (message.act === "open") return run("tiaScl.softplcShowException", held.file, held.line, held.column);
  if (message.act === "call") { const call = held.stack?.[message.n]; return call?.file && run("tiaScl.softplcShowException", call.file, call.line); }
  if (message.act === "copy") return vscode.env.clipboard.writeText(plain(held));
  if (message.act === "clear") return soft.clearException(message.key);
  if (message.act === "reload") {  // the update restarts a simulation that runs; one that is off is started
    const done = await run("tiaScl.softplcUpdate", held.plc);
    return done?.failed || soft.runs?.has(held.plc) ? done : run("tiaScl.softplcStart", held.plc);
  }
  if (message.act === "test") return run("tiaScl.softplcTest", { scripts: held.scripts });
  const fix = explain(held).fixes[+message.act.slice(3)];
  return fix && run(fix.command);
}

function show(context, soft, chosen) {
  const html = () => content(listed(soft));
  if (panel) {
    panel.reveal();
    if (chosen) panel.webview.postMessage({ choose: chosen });
    return;
  }
  panel = vscode.window.createWebviewPanel("tiaScl.exceptions", "Exceptions", vscode.ViewColumn.Active, { enableScripts: true, retainContextWhenHidden: true });
  drawn = html();
  panel.webview.html = page(listed(soft), nonce(), chosen);
  const follow = soft.onDidChangeTreeData(() => {
    const now = html();
    if (now !== drawn) panel?.webview.postMessage({ html: drawn = now });
  });
  panel.onDidDispose(() => { follow.dispose(); panel = undefined; }, null, context.subscriptions);
  panel.webview.onDidReceiveMessage(message => act(soft, message), null, context.subscriptions);
}

module.exports = { show, bare, page, content, explain, where, excerpt, edited, plain, act };
