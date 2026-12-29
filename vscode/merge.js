// Compare and merge of one object: its two versions side by side, ladder as readable networks, and the editor's
// three-way merge. The merge works on a copy: the source file changes only when the person says so.
"use strict";
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");

const SCHEME = "plc-networks";
const isLadder = file => /\/blocks\/.*\.xml$/i.test(`/${file}`);

// a LAD/FBD block as text: SimaticML itself is wires and numbers, in which nobody sees what changed
function networks(drawing) {
  return (drawing.blocks || []).map(b => [`${b.kind} "${b.name}"  ${b.language || ""}`.trim(), ...b.networks.map(n =>
    [`\n// Network ${n.number}${n.title ? `: ${n.title}` : ""}`, ...(n.text || [])].join("\n"))].join("\n")).join("\n\n") + "\n";
}

// a tag table as TIA shows it: a line for each tag
const tags = xml => [...xml.matchAll(/<SW\.Tags\.Plc(?:Tag|UserConstant)\b[\s\S]*?<\/SW\.Tags\.Plc(?:Tag|UserConstant)>/g)].map(([tag]) => {
  const of = name => new RegExp(`<${name}>([^<]*)</${name}>`).exec(tag)?.[1] || "";
  const says = [...tag.matchAll(/<Text>([^<]*)<\/Text>/g)].map(m => m[1]).find(Boolean);
  return `${of("Name")} : ${of("DataTypeName")}  ${of("LogicalAddress") || of("Value")}${says ? `  // ${says}` : ""}`;
}).sort().join("\n") + "\n";

// deps: {bridge(args) -> result, output}
function register(context, deps) {
  const open = new Map();  // result file -> {mine, was, saved, done}
  const texts = new Map();
  context.subscriptions.push(
    vscode.workspace.registerTextDocumentContentProvider(SCHEME, { provideTextDocumentContent: uri => texts.get(uri.query) || "" }),
    vscode.workspace.onDidSaveTextDocument(document => { const key = document.uri.fsPath; if (open.has(key)) return saved(key); }));

  const diff = (left, right, title) => vscode.commands.executeCommand("vscode.diff", left, right, title, { preview: false });

  // a side as it is read: ladder as networks, a tag table as its tags, else the file itself
  async function readable(file, uri) {
    let text;
    try { text = fs.readFileSync(uri.fsPath, "utf8").replace(/^\uFEFF/, ""); } catch { return null; }
    if (!text.trimStart().startsWith("<")) return text;
    if (/<SW\.Tags\./.test(text)) return tags(text);
    if (/<SW\.Blocks\./.test(text)) try { return networks(await deps.bridge(["ladder", "--file", uri.fsPath])); } catch (error) { deps.output.appendLine(`shown as XML: ${error.message}`); }
    return text;
  }
  // what the resolve panel shows of an object. base: the file of the last sync
  async function detail(row, uris, names) {
    const [mine, theirs] = await Promise.all([readable(row.file, uris.mine), readable(row.file, uris.theirs)]);
    const mergeable = mine !== null && theirs !== null && !/\.xml$/i.test(row.file) && !row.mixed && !row.library;
    let base = null;
    if (mergeable) try { base = fs.readFileSync(uris.base.fsPath, "utf8"); } catch { /* never synced: not known who changed what */ }
    return { file: row.file, name: row.name, status: row.status, mine, theirs, base, mergeable, names,
      note: row.status === "skipped" ? `Not compared: ${row.why || "TIA did not export it"}` : row.status === "removed" ? "Deleted from your files. A copy is in .tia-sync/replaced." : row.mixed ? `Ladder on one side, ${row.language?.split(" / ").find(l => !/LAD|FBD/.test(l)) || "text"} on the other: it can't be merged line by line. Choose a side in its row above.` : row.library ? "From a shared library: it is not changed from here." : mergeable || mine === null || theirs === null ? ""
        : "Shown as text. A ladder block or a tag table is taken as a whole: choose a side in its row above, or change it in TIA Portal." };
  }

  let count = 0;
  async function show(theirs, mine, title, file) {
    if (isLadder(file)) {
      try {
        const [one, two] = (await Promise.all([theirs, mine].map(u => deps.bridge(["ladder", "--file", u.fsPath])))).map(networks);
        if (one !== two) {
          const uri = text => { const key = String(++count); texts.set(key, text); return vscode.Uri.from({ scheme: SCHEME, path: `/${path.basename(mine.fsPath, ".xml")}`, query: key }); };
          return diff(uri(one), uri(two), `${title} (networks as text)`);
        }
      } catch (error) { deps.output.appendLine(`shown as XML: ${error.message}`); }
    }
    return diff(theirs, mine, title);
  }

  async function saved(key) {
    const job = open.get(key), name = path.basename(job.mine);
    job.saved = true;
    if (job.asking) return;
    job.asking = true;
    try {
      if (await vscode.window.showInformationMessage(`${name} is merged. Put the merged text into your file?`, "Use Merged Text") === "Use Merged Text") await use(key);
    } finally { job.asking = false; }
  }

  async function use(key) {
    const job = open.get(key);
    if (!job) return;
    if (fs.readFileSync(job.mine, "utf8") !== job.was) {
      open.delete(key);
      return void vscode.window.showWarningMessage(`${path.basename(job.mine)} was changed during the merge, so it was not replaced. Compare and merge it again.`);
    }
    open.delete(key);
    return job.done(key);
  }

  // names: what the two sides are called; done(result file): the person takes the merged text
  async function merge(files, names, done) {
    const key = vscode.Uri.file(files.result).fsPath, uri = vscode.Uri.file;
    open.set(key, { mine: files.mine, was: fs.readFileSync(files.mine, "utf8"), done });
    try {
      await vscode.commands.executeCommand("_open.mergeEditor", { base: uri(files.base),
        input1: { uri: uri(files.mine), title: names.mine }, input2: { uri: uri(files.theirs), title: names.theirs }, output: uri(files.result) });
    } catch (error) {  // an editor without it
      open.delete(key);
      deps.output.appendLine(`no merge editor: ${error.message}`);
      await diff(uri(files.theirs), uri(files.mine), `${path.basename(files.mine)}: ${names.theirs} \u2194 ${names.mine}`);
      vscode.window.showInformationMessage("This editor has no merge view. Copy what you want into your file on the right, save it, then press Keep mine in the comparison.");
    }
  }
  // a merge that was saved and not used yet, of this file
  const waiting = mine => [...open].find(([, job]) => job.saved && job.mine === mine)?.[0];
  return { show, detail, merge, use, waiting };
}

module.exports = { register, networks, tags, isLadder };
