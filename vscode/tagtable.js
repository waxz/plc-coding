"use strict";
// The tag table editor: a PLC tag table (SimaticML .xml) as a table to edit, checked as you type
// (addresses, the data type against the address' width, names unique in the PLC, memory shared),
// saved back in the exact shape TIA exports. Tables are also made from CSV or Excel (TIA's own export
// columns, or simpler ones). The work is done by python/tagtable.py through vscode_bridge.py.
const vscode = require("vscode");
const failures = require("./failures");
const fs = require("fs");
const os = require("os");
const path = require("path");
const sources = require("./sources");

const pages = new Map();  // file -> panel

// The tag table every PLC has, as TIA names it in its languages (project_sync.py has the same list). As in TIA it can
// neither be deleted nor renamed.
const DEFAULTS = ["Default tag table", "\u9ed8\u8ba4\u53d8\u91cf\u8868", "Standard-Variablentabelle", "Table de variables standard", "Tabla de variables est\u00e1ndar", "Tabella delle variabili standard"];
const isDefault = file => /\.xml$/i.test(file) && DEFAULTS.includes(path.basename(file, path.extname(file))) && /[\\/]tags[\\/]/.test(file) && !/[\\/]\.tia-sync[\\/]/.test(file);

// Deleted or renamed in the editor: put back at once, with what it held. Elsewhere, project_sync.keep_default does it.
function keepDefault(context) {
  const held = new Map();  // file -> its text, while it is being deleted
  const inside = file => {
    if (isDefault(file)) return [file];
    if (path.basename(file) !== "tags" || !fs.existsSync(file)) return [];  // the folder of a whole PLC may go
    return fs.readdirSync(file, { recursive: true }).map(f => path.join(file, String(f))).filter(isDefault);
  };
  const said = what => vscode.window.showInformationMessage(`${what}: every PLC has its default tag table, and TIA lets no one delete or rename it.`);
  context.subscriptions.push(
    vscode.workspace.onWillDeleteFiles(e => {
      for (const file of e.files.flatMap(f => inside(f.fsPath))) try { held.set(file, fs.readFileSync(file)); } catch { /* a folder of that name */ }
    }),
    vscode.workspace.onDidDeleteFiles(e => {
      for (const [file, text] of held) {
        if (!e.files.some(f => file === f.fsPath || file.startsWith(f.fsPath + path.sep))) continue;
        held.delete(file);
        fs.mkdirSync(path.dirname(file), { recursive: true });
        fs.writeFileSync(file, text);
        said("Put back");
      }
    }),
    vscode.workspace.onDidRenameFiles(async e => {
      for (const { oldUri, newUri } of e.files) {
        if (!isDefault(oldUri.fsPath) || fs.existsSync(oldUri.fsPath) || !fs.existsSync(newUri.fsPath)) continue;
        fs.mkdirSync(path.dirname(oldUri.fsPath), { recursive: true });
        fs.renameSync(newUri.fsPath, oldUri.fsPath);
        said("Named back");
      }
    }));
}

let count = 0;
function temp(what) {
  const file = path.join(os.tmpdir(), `tia-tags-${process.pid}-${++count}.json`);
  fs.writeFileSync(file, JSON.stringify(what));
  return file;
}

// where a new table goes: tia-source/<PLC>/tags of the open folder, or a folder the person picks
async function tagsFolder() {
  const root = require("./project").folder();
  if (root) {
    const plc = require("./commissioning").plc(root);
    if (plc) return path.join(root, plc.sources, plc.name, "tags");
  }
  const picked = await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false,
    title: "Folder for the tag table (the PLC's tags folder)", defaultUri: root ? vscode.Uri.file(root) : undefined });
  return picked?.[0]?.fsPath;
}

function register(context, deps) {
  const { bridge, output } = deps;
  // the data types count as they are in the editor, saved or not
  const run = async args => {
    const files = args.filter(a => typeof a === "object").map(a => [a, temp(a.json)]), texts = sources.unsaved();
    if (["read", "check", "save"].includes(args[1]) && Object.keys(texts).length) {
      const extra = { json: texts };
      files.push([extra, temp(texts)]);
      args = [...args, "--unsaved", extra];
    }
    try { return await bridge(args.map(a => files.find(([made]) => made === a)?.[1] ?? a), () => {}); }
    finally { for (const [, file] of files) fs.rmSync(file, { force: true }); }
  };
  const tempRows = json => ({ json });
  keepDefault(context);
  // a type made or changed elsewhere, a table that was pulled: the open tables follow
  context.subscriptions.push(sources.onChange(batch => {
    const touched = new Set(batch.filter(c => c.type).map(c => path.resolve(c.uri.fsPath)));
    for (const [file, panel] of pages) {
      if (!fs.existsSync(file)) continue;
      run(["tagtable", "read", "--file", file]).then(({ name, rows, udts }) =>
        panel.webview.postMessage({ udts, ...(touched.has(path.resolve(file)) ? { disk: { name, rows } } : {}) })).catch(error => pages.has(file) && output.appendLine(`${path.basename(file)}: ${error.message}`));
    }
  }));
  const command = (name, fn) => context.subscriptions.push(failures.command(name, async (...args) => {
    try { return await fn(...args); } catch (error) {
      output.appendLine(error.message);
      vscode.window.showErrorMessage(`Tag table: ${failures.short(error.message)}`);
      return { failed: error.message };
    }
  }));

  async function open(file) {
    let panel = pages.get(file);
    if (panel) { panel.reveal(); return panel; }
    const loaded = await run(["tagtable", "read", "--file", file]);
    panel = vscode.window.createWebviewPanel("tiaScl.tagTable", `Tags: ${path.basename(file, ".xml")}`,
      vscode.ViewColumn.Active, { enableScripts: true, retainContextWhenHidden: true,
        localResourceRoots: [vscode.Uri.joinPath(vscode.Uri.file(context.extensionPath), "media")] });
    pages.set(file, panel);
    panel.onDidDispose(() => pages.delete(file));
    panel.webview.html = page(loaded, file, name => panel.webview.asWebviewUri(
      vscode.Uri.joinPath(vscode.Uri.file(context.extensionPath), ...name.split("/"))).toString(), panel.webview.cspSource);
    panel.webview.onDidReceiveMessage(async message => {
      try {
        if (message.check) {
          const found = await run(["tagtable", "check", "--file", file, "--rows", tempRows(message.rows)]);
          panel.webview.postMessage({ findings: found.findings, spots: found.spots, seq: message.seq });
        } else if (message.save) {
          const saved = await run(["tagtable", "save", "--file", file, "--rows", tempRows(message.rows), "--name", message.name]);
          sources.changed(vscode.Uri.file(file), 2);
          panel.webview.postMessage({ saved: true, findings: saved.findings, spots: saved.spots });
          const errors = saved.findings.filter(f => f.severity === "error").length;
          vscode.window.setStatusBarMessage(`Saved ${saved.count} entries to ${path.basename(file)}` +
            (errors ? ` (${errors} errors)` : ""), 5000);
        } else if (message.toBlock) {  // TIA compiles no tag of a PLC data type in %M
          const made = await run(["tagtable", "to-block", "--file", file, "--rows", tempRows(message.rows), "--name", message.name, "--tag", message.toBlock]);
          sources.changed(vscode.Uri.file(made.block), 1);
          sources.changed(vscode.Uri.file(file), 2);
          panel.webview.postMessage({ disk: { name: made.name, rows: made.rows }, taken: true });
          vscode.window.showInformationMessage(`"${message.toBlock}" is a data block now: ${path.basename(made.block)}. The code that uses it stays as it is.`);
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
        vscode.window.showErrorMessage(`Tag table: ${failures.short(error.message)}`);
        failures.note("editTagTable", error.message, { title: "Tag table: failed" });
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

// uri: a file of the extension as the webview names it; csp: the webview's source
function page(loaded, file, uri, csp) {
  const data = JSON.stringify({ name: loaded.name, rows: loaded.rows, findings: loaded.findings, spots: loaded.spots,
    types: loaded.types, sizes: loaded.sizes, udts: loaded.udts }).replace(/</g, "\\u003c");
  return `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${csp} 'unsafe-inline'; script-src ${csp};">
<link rel="stylesheet" href="${uri("media/tagtable.css")}">
</head><body>
<header>
  <h1>Tag table</h1><input type="text" id="tablename" title="${isDefault(file) ? "TIA's default tag table: it cannot be renamed or deleted" : "the table's name in TIA"}"${isDefault(file) ? " readonly" : ""}>
  <button id="add">Add tag</button><button id="addconst" class="secondary">Add constant</button>
  <button id="import" class="secondary">Add from CSV/Excel…</button><button id="export" class="secondary">Export CSV…</button>
  <button id="xml" class="secondary">Show XML</button><button id="save">Save</button>
  <span id="status"></span>
</header>
<table id="tags"><thead><tr><th></th><th>Name</th><th>Data type</th><th>Address / value</th><th>Comment</th>
<th title="visible in HMI engineering">V</th><th title="accessible from HMI/OPC UA">A</th><th title="writable from HMI/OPC UA">W</th><th></th></tr></thead>
<tbody id="rows"></tbody></table>
<div id="findings"></div>
<details open><summary>Assignment list</summary>
<div class="legend"><span style="background: color-mix(in srgb, var(--vscode-button-background, #0a66c2) 55%, transparent)"></span>this table
<span style="background: color-mix(in srgb, var(--vscode-button-background, #0a66c2) 22%, transparent)"></span>another table
<span style="background: color-mix(in srgb, var(--vscode-errorForeground, #e33) 60%, transparent)"></span>shared by two tags</div>
<div id="assignment"></div></details>
<p style="opacity:.6;font-size:.85em">${esc(path.basename(file))}: saved in the shape TIA exports. Checked as you type: addresses, data type against the address, names unique in the PLC (with the other tag tables of this folder), memory shared.</p>
<div id="suggest" hidden></div>
<script type="application/json" id="data">${data}</script>
<script src="${uri("media/tagtable-page.js")}"></script>
</body></html>`;
}

module.exports = { register, page, isDefault };
