// Optimized block access of a data block, switched in the source. Off, its members have addresses: S7 (PUT/GET), absolute
// addresses and PEEK reach them. TIA takes an instance data block's from its function block, so that one is changed
// with all its instance data blocks. Files only: the PLC has it after a deploy, which a person confirms as always.
"use strict";
const fs = require("fs");
const path = require("path");
const blocks = require("./blocks");
const projectFiles = require("./project");
const { around } = require("./manage");

const same = (a, b) => a.toLowerCase() === b.toLowerCase();
const isXml = (file, text) => /\.xml$/i.test(file) || /^\uFEFF?\s*</.test(text);

// [{kind: "DB" | "FB", name, line from 0, type: what an instance is of, on: as it is written, put(on) -> [from, to, text]}]
function found(file, text) {
  if (isXml(file, text)) {
    const block = blocks.read(file, text)[0], layout = /<MemoryLayout>([^<]*)<\/MemoryLayout>/.exec(text);
    if (!block || !["DB", "FB"].includes(block.kind)) return [];
    return [{ kind: block.kind, name: block.name, line: 0, type: /<InstanceOfName>([^<]*)</.exec(text)?.[1], on: layout ? layout[1] === "Optimized" : undefined,
      put: layout && (on => [layout.index, layout.index + layout[0].length, `<MemoryLayout>${on ? "Optimized" : "Standard"}</MemoryLayout>`]) }];
  }
  const code = text.replace(/\(\*[\s\S]*?\*\)|\(\/\*[\s\S]*?\*\/\)|\/\/[^\n]*/g, all => all.replace(/[^\n]/g, " "));  // same places
  return [...code.matchAll(/^[ \t\uFEFF]*(FUNCTION_BLOCK|DATA_BLOCK)[ \t]+(?:"([^"\n]+)"|([\w.]+))/gmi)].map(m => {
    const from = m.index + m[0].length, rest = code.slice(from);
    const attributes = /^[^{]*?\{[^}]*\}/.exec(rest.replace(/\b(BEGIN|END_\w+|VAR\w*|STRUCT|FUNCTION_BLOCK|DATA_BLOCK|FUNCTION|ORGANIZATION_BLOCK)\b[\s\S]*/i, ""));
    const open = attributes && from + attributes[0].indexOf("{"), close = attributes && from + attributes[0].length;
    const value = attributes && /S7_Optimized_Access\s*:=\s*'(TRUE|FALSE)'/i.exec(code.slice(open, close));
    const head = rest.replace(/\{[^}]*\}/g, "").split(/\b(?:BEGIN|END_\w+|VAR\w*|STRUCT)\b/i)[0];
    const type = m[1].toUpperCase() === "DATA_BLOCK" ? /^[ \t]*(?:"([^"\n]+)"|(?!(?:NON_RETAIN|RETAIN|READ_ONLY|UNLINKED)\b)([A-Za-z_]\w*))[ \t]*\r?$/mi.exec(head) : undefined;
    const end = text.includes("\r\n") ? "\r\n" : "\n";
    return { kind: blocks.WORDS[m[1].toUpperCase()], name: m[2] || m[3], line: text.slice(0, m.index).split("\n").length - 1, type: type?.[1] || type?.[2],
      on: value ? value[1].toUpperCase() === "TRUE" : undefined,
      put: on => {
        const said = `S7_Optimized_Access := '${on ? "TRUE" : "FALSE"}'`;
        return value ? [open + value.index, open + value.index + value[0].length, said] : attributes ? [open + 1, open + 1, ` ${said};`] : [from, from, `${end}{ ${said} }`];
      } };
  });
}

const read = file => fs.readFileSync(file, "utf8");
const seen = new Map();  // file -> {at, state}: the tree asks each time it is drawn
// "on" or "off" of a file's data blocks ("on" when one of several is), undefined for a file without any
function state(file) {
  try {
    if (!blocks.of(file).some(b => b.kind === "DB")) return undefined;
    const { mtimeMs, size } = fs.statSync(file), at = `${mtimeMs}:${size}`;
    if (seen.get(file)?.at !== at) seen.set(file, { at, state: found(file, read(file)).some(b => b.kind === "DB" && b.on !== false) ? "on" : "off" });
    return seen.get(file).state;
  } catch { return undefined; }
}
// whether one block of a file is optimized; not written: it is, as in TIA
const of = (file, name) => { try { return found(file, read(file)).find(b => same(b.name, name))?.on ?? true; } catch { return true; } };
// What switching these data blocks changes: {changes: Map file -> [[from, to, text]], blocks: ["FB \"Motor\"", ...], already}
// file: where they are declared, or another file of the same PLC. text(file): an editor's unsaved text counts.
function plan(root, file, names, on, text = read) {
  const changes = new Map(), named = [], wrong = [];
  const files = at => [...new Set([file, ...around(root, at).files, ...projectFiles.libraries(root).flatMap(l => blocks.under(l.path).map(b => b.file))])].filter(f => blocks.of(f).length);
  const everywhere = files(file).flatMap(f => found(f, text(f)).map(b => ({ ...b, file: f })));
  const change = block => {
    if (named.some(n => n.file === block.file && n.name === block.name) || (block.on ?? true) === on) return;  // not written: on, as in TIA
    if (projectFiles.isOwn(block.file)) return wrong.push(`"${block.name}" belongs to PLC Proof's own library`);
    if (!block.put) return wrong.push(`${path.basename(block.file)} does not say its memory layout: change it in TIA Portal`);
    named.push(block);
    changes.set(block.file, [...(changes.get(block.file) || []), block.put(on)]);
  };
  for (const name of names) {
    const db = everywhere.find(b => b.kind === "DB" && same(b.name, name));
    if (!db) { wrong.push(`there is no data block "${name}" in the files`); continue; }
    const owner = db.type && everywhere.find(b => b.kind === "FB" && same(b.name, db.type));
    if (owner) {
      change(owner);
      const users = files(owner.file).flatMap(f => found(f, text(f)).map(b => ({ ...b, file: f })));
      for (const other of users) if (other.kind === "DB" && other.type && same(other.type, owner.name) && other.on !== undefined) change(other);
    } else change(db);
  }
  if (wrong.length) throw new Error(wrong.join("; "));
  return { changes, blocks: named.map(b => `${b.kind} "${b.name}"`) };
}

// deps: {root, edited: files => after they changed}
function register(context, deps) {
  const vscode = require("vscode"), failures = require("./failures");
  const opened = file => vscode.workspace.textDocuments.find(d => d.uri.scheme === "file" && d.uri.fsPath === vscode.Uri.file(file).fsPath);
  const textOf = file => opened(file)?.getText() ?? read(file);
  // a data block's row in the side bar: on its right-click menu, the one of the two that changes something
  for (const [name, wanted] of [["tiaScl.optimizedOff", false], ["tiaScl.optimizedOn", true]])
    context.subscriptions.push(failures.command(name, node => {
      const file = node?.path || node?.resourceUri?.fsPath;
      if (!file) throw new Error("choose a data block in the side bar");
      const names = found(file, textOf(file)).filter(b => b.kind === "DB" && (b.on ?? true) !== wanted).map(b => b.name);
      return vscode.commands.executeCommand("tiaScl.optimizedAccess", vscode.Uri.file(file), names, wanted);
    }));

  // uri: the data blocks' file, or another one of the same PLC
  context.subscriptions.push(failures.command("tiaScl.optimizedAccess", async (uri, names, wanted) => {
    const file = uri.fsPath;
    if (names.length > 1) names = (await vscode.window.showQuickPick(names.map(n => ({ label: n, picked: true })), { title: `Turn ${wanted ? "on" : "off"} optimized access of which data blocks?`, canPickMany: true }))?.map(p => p.label);
    if (!names?.length) return;
    // the file's own project: another one may be open beside the work folder's
    const root = projectFiles.elsewhere(deps.root(), file) || deps.root() || path.dirname(file);
    const first = plan(root, file, names, wanted, textOf);
    if (!first.changes.size) return void vscode.window.showInformationMessage(`Optimized access is ${wanted ? "on" : "off"} already in your files. The PLC has it after you deploy.`);
    const button = `Turn ${wanted ? "on" : "off"}`, many = first.blocks.length > names.length;
    const detail = [`Changes ${first.blocks.join(", ")}.${many ? " An instance data block has the setting of its function block, so they change together." : ""}`,
      wanted ? "Code that uses addresses of them (such as %DB1.DBW0, AT or PEEK) and S7 clients (HMI, PUT/GET) no longer reach them."
        : "Every S7 client can then read and write them, where the CPU allows PUT/GET. OPC UA reads them either way.",
      "Only your files change now. At the next deploy the PLC rebuilds these data blocks, and their values start again from the start values."].join("\n\n");
    if (await vscode.window.showWarningMessage(`Turn ${wanted ? "on" : "off"} optimized access of ${names.map(n => `"${n}"`).join(", ")}?`, { modal: true, detail }, button) !== button) return;
    for (const one of first.changes.keys()) await vscode.workspace.openTextDocument(vscode.Uri.file(one));
    const { changes, blocks: changed } = plan(root, file, names, wanted, textOf), edit = new vscode.WorkspaceEdit();  // the places as the editor counts them
    for (const [one, places] of changes) {
      const document = await vscode.workspace.openTextDocument(vscode.Uri.file(one));
      for (const [from, to, text] of places) edit.replace(document.uri, new vscode.Range(document.positionAt(from), document.positionAt(to)), text);
    }
    if (!await vscode.workspace.applyEdit(edit)) throw new Error("the files could not be changed");
    for (const one of changes.keys()) if (!await opened(one)?.save()) throw new Error(`${path.basename(one)} is changed and could not be saved`);
    deps.edited([...changes.keys()]);
    vscode.window.showInformationMessage(`Optimized access is ${wanted ? "on" : "off"} for ${changed.join(", ")} in your files. The PLC keeps the old setting until you deploy.`, "Deploy\u2026")
      .then(pressed => pressed && vscode.commands.executeCommand("tiaScl.deployPanel"));
    return { changed };
  }));
}

module.exports = { found, of, plan, state, register };
