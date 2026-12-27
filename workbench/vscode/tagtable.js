"use strict";
// The tag table editor: a PLC tag table (SimaticML .xml) as a table to edit, checked as you type
// (addresses, the data type against the address' width, names unique in the PLC, memory shared),
// saved back in the exact shape TIA exports. Tables are also made from CSV or Excel (TIA's own export
// columns, or simpler ones). The work is done by python/tagtable.py through vscode_bridge.py.
const vscode = require("vscode");
const fs = require("fs");
const os = require("os");
const path = require("path");

const pages = new Map();  // file -> panel

function tempRows(rows) {
  const file = path.join(os.tmpdir(), `tia-tags-${process.pid}-${Date.now()}.json`);
  fs.writeFileSync(file, JSON.stringify(rows));
  return file;
}

// where a new table goes: tia-source/<PLC>/tags of the open folder, or a folder the person picks
async function tagsFolder() {
  const root = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
  if (root) {
    try {
      const config = JSON.parse(fs.readFileSync(path.join(root, "tia-project.json"), "utf8"));
      if (config.plc?.name) return path.join(root, config.sources || "tia-source", config.plc.name, "tags");
    } catch { }
  }
  const picked = await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false,
    title: "Folder for the tag table (the PLC's tags folder)", defaultUri: root ? vscode.Uri.file(root) : undefined });
  return picked?.[0]?.fsPath;
}

function register(context, deps) {
  const { bridge, output } = deps;
  const run = args => bridge(args, () => {});
  const command = (name, fn) => context.subscriptions.push(vscode.commands.registerCommand(name, async (...args) => {
    try { return await fn(...args); } catch (error) {
      output.appendLine(error.message);
      vscode.window.showErrorMessage(`Tag table: ${error.message.split("\n")[0].slice(0, 300)}`);
    }
  }));

  async function open(file) {
    let panel = pages.get(file);
    if (panel) { panel.reveal(); return panel; }
    const loaded = await run(["tagtable", "read", "--file", file]);
    panel = vscode.window.createWebviewPanel("tiaScl.tagTable", `Tags: ${path.basename(file, ".xml")}`,
      vscode.ViewColumn.Active, { enableScripts: true, retainContextWhenHidden: true });
    pages.set(file, panel);
    panel.onDidDispose(() => pages.delete(file));
    panel.webview.html = page(loaded, file);
    panel.webview.onDidReceiveMessage(async message => {
      try {
        if (message.check) {
          const found = await run(["tagtable", "check", "--file", file, "--rows", tempRows(message.rows)]);
          panel.webview.postMessage({ findings: found.findings, seq: message.seq });
        } else if (message.save) {
          const saved = await run(["tagtable", "save", "--file", file, "--rows", tempRows(message.rows), "--name", message.name]);
          panel.webview.postMessage({ saved: true, findings: saved.findings });
          const errors = saved.findings.filter(f => f.severity === "error").length;
          vscode.window.setStatusBarMessage(`Saved ${saved.count} entries to ${path.basename(file)}` +
            (errors ? ` (${errors} errors)` : ""), 5000);
        } else if (message.importFile) {
          const picked = await vscode.window.showOpenDialog({ canSelectMany: false, title: "Add tags from CSV or Excel",
            filters: { "Tag lists": ["csv", "xlsx", "txt"] } });
          if (!picked) return;
          const found = await run(["tagtable", "import", "--source", picked[0].fsPath]);
          const rows = found.tables.flatMap(t => t.rows);
          panel.webview.postMessage({ add: rows, from: path.basename(picked[0].fsPath) });
        } else if (message.exportCsv) {
          const target = await vscode.window.showSaveDialog({ defaultUri: vscode.Uri.file(file.replace(/\.xml$/i, ".csv")),
            filters: { CSV: ["csv"] } });
          if (!target) return;
          await run(["tagtable", "export", "--file", file, "--to", target.fsPath]);
          vscode.window.setStatusBarMessage(`Exported to ${target.fsPath} (the saved table)`, 5000);
        } else if (message.openXml) {
          await vscode.window.showTextDocument(vscode.Uri.file(file), { viewColumn: vscode.ViewColumn.Beside });
        }
      } catch (error) {
        output.appendLine(error.message);
        vscode.window.showErrorMessage(`Tag table: ${error.message.split("\n")[0].slice(0, 300)}`);
      }
    });
    return panel;
  }

  command("tiaScl.editTagTable", async uri => {
    const file = uri instanceof vscode.Uri ? uri.fsPath : vscode.window.activeTextEditor?.document.uri.fsPath;
    if (!file || !file.toLowerCase().endsWith(".xml")) throw new Error("open a tag table's .xml first");
    return open(file);
  });

  command("tiaScl.newTagTable", async () => {
    const folder = await tagsFolder();
    if (!folder) return;
    const name = await vscode.window.showInputBox({ title: "Name of the new tag table", value: "Tag table",
      validateInput: v => v.trim() ? (/[<>:"/\\|?*]/.test(v) ? "no < > : \" / \\ | ? *" : undefined) : "a name" });
    if (!name) return;
    const file = path.join(folder, `${name}.xml`);
    if (fs.existsSync(file)) throw new Error(`${file} exists already`);
    await run(["tagtable", "save", "--file", file, "--rows", tempRows([]), "--name", name]);
    return open(file);
  });

  command("tiaScl.importTagTable", async uri => {
    let source = uri instanceof vscode.Uri ? uri.fsPath : undefined;
    if (!source) {
      const picked = await vscode.window.showOpenDialog({ canSelectMany: false, title: "Make tag tables from CSV or Excel",
        filters: { "Tag lists": ["csv", "xlsx", "txt"] } });
      source = picked?.[0]?.fsPath;
    }
    if (!source) return;
    const found = await run(["tagtable", "import", "--source", source]);
    if (!found.tables.length) throw new Error(`${path.basename(source)} has no tags`);
    const folder = await tagsFolder();
    if (!folder) return;
    const written = [];
    for (const table of found.tables) {
      const file = path.join(folder, `${table.name.replace(/[<>:"/\\|?*]/g, "_")}.xml`);
      if (fs.existsSync(file)) {
        const answer = await vscode.window.showWarningMessage(`${path.basename(file)} exists. Replace it with the ${table.rows.length} tags of ${path.basename(source)}?`,
          { modal: true }, "Replace");
        if (answer !== "Replace") continue;
      }
      await run(["tagtable", "save", "--file", file, "--rows", tempRows(table.rows), "--name", table.name]);
      written.push(file);
    }
    for (const file of written) await open(file);
    const problems = found.tables.reduce((n, t) => n + t.findings.filter(f => f.severity === "error").length, 0);
    vscode.window.showInformationMessage(`${written.length} tag table(s) made from ${path.basename(source)}` +
      (problems ? `: ${problems} errors to fix (marked in the table)` : ""));
  });
}

function esc(text) {
  return String(text ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}

function page(loaded, file) {
  const data = JSON.stringify({ name: loaded.name, rows: loaded.rows, findings: loaded.findings, types: loaded.types })
    .replace(/</g, "\\u003c");
  return `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline';">
<style>
body { font-family: var(--vscode-font-family); color: var(--vscode-foreground); background: var(--vscode-editor-background); padding: 8px 16px 40px; }
header { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 6px 0 10px; }
header h1 { font-size: 1.1em; margin: 0 12px 0 0; }
input[type=text] { font-family: var(--vscode-editor-font-family); font-size: 0.95em; color: var(--vscode-input-foreground);
  background: var(--vscode-input-background); border: 1px solid var(--vscode-input-border, transparent); padding: 2px 4px; width: 100%; box-sizing: border-box; }
#tablename { width: 18em; }
button { color: var(--vscode-button-foreground); background: var(--vscode-button-background); border: none; padding: 4px 10px; cursor: pointer; }
button.secondary { color: var(--vscode-button-secondaryForeground); background: var(--vscode-button-secondaryBackground); }
table { border-collapse: collapse; width: 100%; }
th { text-align: left; font-weight: 600; font-size: 0.9em; padding: 4px; border-bottom: 1px solid var(--vscode-panel-border, #8884); position: sticky; top: 0; background: var(--vscode-editor-background); }
td { padding: 2px 4px; border-bottom: 1px solid var(--vscode-panel-border, #8882); vertical-align: middle; }
td.n { opacity: 0.6; width: 2.5em; text-align: right; font-size: 0.85em; }
td.flag { width: 2.2em; text-align: center; }
td.error input { border-color: var(--vscode-inputValidation-errorBorder, #f14c4c); }
td.warning input { border-color: var(--vscode-inputValidation-warningBorder, #cca700); }
#status { margin-left: auto; opacity: 0.8; font-size: 0.9em; }
#findings { margin-top: 12px; font-size: 0.9em; }
#findings div { padding: 2px 6px; border-left: 3px solid; margin: 2px 0; cursor: pointer; }
#findings .error { border-color: var(--vscode-errorForeground); }
#findings .warning { border-color: var(--vscode-editorWarning-foreground); }
.dirty { color: var(--vscode-editorWarning-foreground); }
</style></head><body>
<header>
  <h1>Tag table</h1><input type="text" id="tablename" title="the table's name in TIA">
  <button id="add">Add tag</button><button id="addconst" class="secondary">Add constant</button>
  <button id="import" class="secondary">Add from CSV/Excel…</button><button id="export" class="secondary">Export CSV…</button>
  <button id="xml" class="secondary">Show XML</button><button id="save">Save</button>
  <span id="status"></span>
</header>
<table><thead><tr><th></th><th>Name</th><th>Data type</th><th>Address / value</th><th>Comment</th>
<th title="visible in HMI engineering">V</th><th title="accessible from HMI/OPC UA">A</th><th title="writable from HMI/OPC UA">W</th><th></th></tr></thead>
<tbody id="rows"></tbody></table>
<datalist id="types"></datalist>
<div id="findings"></div>
<p style="opacity:.6;font-size:.85em">${esc(path.basename(file))}: saved in the shape TIA exports. Checked as you type: addresses, data type against the address, names unique in the PLC (with the other tag tables of this folder), memory shared.</p>
<script>
const vscode = acquireVsCodeApi();
const state = ${data};
let findings = state.findings, dirty = false, seq = 0, timer;
const $ = id => document.getElementById(id);
$("types").innerHTML = state.types.map(t => '<option value="' + t + '">').join("");
$("tablename").value = state.name;
function cell(row, n, field, value, placeholder) {
  const marks = findings.filter(f => f.row === n && f.field === field);
  const cls = marks.some(f => f.severity === "error") ? "error" : marks.length ? "warning" : "";
  return '<td class="' + cls + '" title="' + marks.map(f => f.message.replace(/"/g, "&quot;")).join("\\n") + '">' +
    '<input type="text" data-row="' + n + '" data-field="' + field + '" value="' + String(value ?? "").replace(/"/g, "&quot;") +
    '" placeholder="' + placeholder + '"' + (field === "type" ? ' list="types"' : "") + '></td>';
}
function flag(row, n, field) {
  return '<td class="flag">' + (row.constant ? "" : '<input type="checkbox" data-row="' + n + '" data-field="' + field + '"' +
    (row[field] !== false ? " checked" : "") + '>') + '</td>';
}
function render() {
  $("rows").innerHTML = state.rows.map((row, n) => '<tr><td class="n">' + (n + 1) + (row.constant ? " C" : "") + '</td>' +
    cell(row, n, "name", row.name, "name") + cell(row, n, "type", row.type, "Bool") +
    cell(row, n, row.constant ? "value" : "address", row.constant ? row.value : row.address, row.constant ? "value" : "%I0.0") +
    cell(row, n, "comment", row.comment, "") + flag(row, n, "visible") + flag(row, n, "accessible") + flag(row, n, "writable") +
    '<td><button class="secondary" data-delete="' + n + '" title="delete this row">✕</button></td></tr>').join("");
  const errors = findings.filter(f => f.severity === "error").length, warnings = findings.length - errors;
  $("status").innerHTML = (dirty ? '<span class="dirty">● not saved</span> · ' : "") + state.rows.length + " entries · " +
    errors + " errors · " + warnings + " warnings";
  $("findings").innerHTML = findings.map(f => '<div class="' + f.severity + '" data-goto="' + f.row + ":" + f.field + '">row ' +
    (f.row + 1) + " (" + (state.rows[f.row]?.name || "?") + "), " + f.field + ": " + f.message + '</div>').join("");
}
function changed() {
  dirty = true;
  clearTimeout(timer);
  timer = setTimeout(() => vscode.postMessage({ check: true, rows: state.rows, seq: ++seq }), 350);
  render();
}
document.addEventListener("change", e => {
  const t = e.target;
  if (t.id === "tablename") { state.name = t.value; dirty = true; render(); return; }
  if (t.dataset.row === undefined) return;
  const row = state.rows[+t.dataset.row];
  row[t.dataset.field] = t.type === "checkbox" ? t.checked : t.value.trim();
  if (t.dataset.field === "comment") row.comments = undefined;
  changed();
});
document.addEventListener("click", e => {
  const t = e.target;
  if (t.dataset.delete !== undefined) { state.rows.splice(+t.dataset.delete, 1); findings = []; changed(); }
  else if (t.id === "add") { state.rows.push({ name: "", type: "Bool", address: "", comment: "", accessible: true, visible: true, writable: true }); changed(); focusLast(); }
  else if (t.id === "addconst") { state.rows.push({ name: "", type: "Int", value: "", comment: "", constant: true }); changed(); focusLast(); }
  else if (t.id === "save") vscode.postMessage({ save: true, rows: state.rows, name: state.name });
  else if (t.id === "import") vscode.postMessage({ importFile: true });
  else if (t.id === "export") vscode.postMessage({ exportCsv: true });
  else if (t.id === "xml") vscode.postMessage({ openXml: true });
  else if (t.closest("[data-goto]")) {
    const [r, f] = t.closest("[data-goto]").dataset.goto.split(":");
    document.querySelector('input[data-row="' + r + '"][data-field="' + f + '"]')?.focus();
  }
});
function focusLast() { document.querySelector('input[data-row="' + (state.rows.length - 1) + '"][data-field="name"]')?.focus(); }
document.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); vscode.postMessage({ save: true, rows: state.rows, name: state.name }); }
});
window.addEventListener("message", e => {
  const m = e.data;
  if (m.findings && (m.seq === undefined || m.seq === seq)) findings = m.findings;
  if (m.saved) dirty = false;
  if (m.add) { state.rows.push(...m.add); changed(); return; }
  render();
});
render();
</script></body></html>`;
}

module.exports = { register, page };
