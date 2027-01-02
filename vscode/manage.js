// The files of a project from the side bar: make, rename and delete tests, sources, watch tables and trends. A block or
// data type is known to TIA and to the other blocks by its name, not by its file's: renaming one changes both, and
// every use of it in the PLC's sources, tests and monitor.
"use strict";
const fs = require("fs");
const path = require("path");
const blocks = require("./blocks");
const projectFiles = require("./project");
const { isDefault } = blocks;

const KEPT = [".tia-sync", "deleted"], TRASH = "It goes to the trash, or to .tia-sync/deleted where there is no trash.";
const MONITOR = path.join("monitor", "watch.monitor.json");
const plain = text => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const xml = text => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const same = (a, b) => a.toLowerCase() === b.toLowerCase();

// {text, count}: a file's text with the block, data type or data block "name" called "to". own: the file that declares it
function renamed(file, text, name, to, own) {
  let count = 0;
  const put = said => { count++; return said; };
  if (/\.xml$/i.test(file) || /^\uFEFF?\s*</.test(text)) {
    const old = plain(xml(name)), now = xml(to);
    // global symbols only: a local variable or a member may have the same name
    text = text.replace(new RegExp(`(<(?:Access|Instance)\\b[^>]*\\bScope="Global(?:Variable|Constant)"[^>]*>\\s*(?:<Symbol\\b[^>]*>\\s*)?<Component Name=")${old}(?=")`, "gi"), (_, head) => put(head + now))
      .replace(new RegExp(`(<CallInfo\\b[^>]*\\bName=")${old}(?=")`, "gi"), (_, head) => put(head + now))
      .replace(new RegExp(`(<InstanceOfName>)${old}(?=</)`, "gi"), (_, head) => put(head + now))
      .replace(new RegExp(`(^|[^.])&quot;${old}&quot;`, "gi"), (_, before) => put(`${before}&quot;${now}&quot;`))
      .replace(new RegExp(`(>[^<>]*)"${old}"(?=[^<>]*</)`, "gi"), (_, head) => put(`${head}"${now}"`));
    if (own) text = text.replace(/(<AttributeList>(?:(?!<\/AttributeList>)[\s\S])*?<Name>)[^<]*(?=<\/Name>)/, (_, head) => put(head + now));
    return { text, count };
  }
  if (/\.json$/i.test(file)) {  // watch tables and trends name variables as "DB".member
    const start = new RegExp(`^"?${plain(name)}"?(?=\\.|$)`, "i"), config = JSON.parse(text.replace(/^\uFEFF/, ""));
    const one = said => typeof said === "string" && start.test(said) ? put(said.replace(start, () => `"${to}"`)) : said;
    for (const table of config.tables || []) for (const row of table.rows || []) row.name = one(row.name);
    for (const trend of config.trends || []) trend.variables = (trend.variables || []).map(one);
    return { text: count ? JSON.stringify(config, null, 2) + "\n" : text, count };
  }
  const code = /\.(scl|udt|db|awl)$/i.test(file);
  // comments and strings stay; in a test script an apostrophe is only one in a comment
  const parts = code ? /\(\*[\s\S]*?\*\)|\(\/\*[\s\S]*?\*\/\)|\/\/[^\n]*|'(?:\$.|[^'\n$])*'|"([^"\n]+)"/g : /^[ \t]*(?:#|\/\/)[^\n]*|"([^"\n]+)"/gm;
  text = text.replace(parts, (all, quoted, at, whole) => quoted && same(quoted, name) && !/[.#]\s*$/.test(whole.slice(Math.max(0, at - 20), at)) ? put(`"${to}"`) : all);
  if (own) {
    const word = "ORGANIZATION_BLOCK|FUNCTION_BLOCK|FUNCTION|DATA_BLOCK|TYPE";
    text = text.replace(new RegExp(`^([ \\t\\uFEFF]*(?:${word})[ \\t]+)${plain(name)}(?![\\w"])`, "gmi"), (_, head) => put(`${head}"${to}"`));
    if (/^[ \t\uFEFF]*FUNCTION[ \t]/mi.test(text))  // a function gives its result to its own name
      text = text.replace(new RegExp(`#(?:"${plain(name)}"|${plain(name)}(?!\\w))`, "gi"), () => /^[A-Za-z_]\w*$/.test(to) ? `#${to}` : `#"${to}"`);
  }
  return { text, count };
}

const read = file => { try { return fs.readFileSync(file, "utf8"); } catch { return undefined; } };
function under(folder, keep) {
  let entries;
  try { entries = fs.readdirSync(folder, { withFileTypes: true }); } catch { return []; }
  return entries.filter(e => !e.name.startsWith(".") && !["node_modules", "backups", "__pycache__"].includes(e.name))
    .flatMap(e => e.isDirectory() ? under(path.join(folder, e.name), keep) : keep.test(e.name) ? [path.join(folder, e.name)] : []);
}

// {files, folders}: what may use a block of this file, and where its name has to be free. A shared library's block is
// known to every PLC that uses the library.
function around(root, file) {
  const { plcs } = projectFiles.read(root), libraries = projectFiles.libraries(root).filter(l => !l.reference.startsWith("library:"));
  const home = libraries.filter(l => projectFiles.inside(l.path, file));
  const own = projectFiles.plcOf(root, file);
  const users = home.length ? projectFiles.usersOf(root, file) : own ? [own] : plcs;
  const folders = users.length ? users.map(p => p.folder) : home.length ? [] : [root];
  if (home.length) folders.push(...home.map(l => l.path));
  const code = folders.flatMap(f => under(f, /\.(scl|udt|db|awl|xml)$/i));
  const tests = under(path.join(root, "tests"), /\.(txt|plctest)$/i).filter(f => {
    const of = plcs.find(p => projectFiles.inside(path.join(root, "tests", p.name), f));
    return !of || users.includes(of);
  }).concat(folders.flatMap(f => under(f, /(_test\.txt|\.plctest)$/i)), folders.flatMap(f => under(path.join(f, "tests"), /\.txt$/i)));
  return { folders, files: [...new Set([...code, ...tests, ...(users.length ? users.map(p => p.folder) : home.length ? [] : [root]).map(f => path.join(f, MONITOR)).filter(f => fs.existsSync(f))])] };
}

// the one block a file holds; undefined for several, and for none
const only = file => { const found = blocks.of(file); return found.length === 1 ? found[0] : undefined; };
// {file: count} of the other files that use a file's blocks
function uses(root, file) {
  const found = new Map(), names = blocks.of(file).map(b => b.name);
  if (names.length) for (const other of around(root, file).files.filter(f => f !== file)) {
    const text = read(other);
    let count = 0;
    try { for (const name of names) count += text ? renamed(other, text, name, name).count : 0; } catch { }  // a monitor file that can't be read
    if (count) found.set(other, count);
  }
  return found;
}

const NOT = /[<>:"/\\|?*\x00-\x1f]/;
const fileRefuses = name => !name.trim() ? "a name" : NOT.test(name) || /^\.|[. ]$/.test(name) ? "no < > : \" / \\ | ? *, and no dot at an end"
  : /^(con|prn|aux|nul|com\d|lpt\d)$/i.test(name) ? "Windows takes no file of this name" : undefined;

// why a source cannot have this name; its extension stays
function refuses(root, file, name) {
  const wanted = name.trim(), wrong = fileRefuses(wanted);
  if (wrong) return wrong;
  const block = !fs.statSync(file).isDirectory() && only(file), to = target(file, wanted);
  if (block) {
    const there = around(root, file).folders.flatMap(f => blocks.under(f)).filter(b => b.file !== file);
    const why = blocks.refuses(wanted, there);
    if (why) return why;
  }
  if (isDefault(to)) return "TIA's default tag table has this name";
  return to !== file && fs.existsSync(to) && !same(to, file) ? `${path.basename(to)} is there already` : undefined;
}
const extension = file => fs.statSync(file).isDirectory() ? "" : path.extname(file);
const target = (file, name) => path.join(path.dirname(file), name.trim() + extension(file));
// what the person renames: the block when there is one, else the file
const nameOf = file => fs.statSync(file).isDirectory() ? path.basename(file) : only(file)?.name || path.basename(file, path.extname(file));

// {file, to, changes: Map file -> text, uses}: what a new name changes; nothing is written
// {file, text} of plc-project.json when a PLC imports this block of a library by its name: with the new one, or without it
function imports(root, file, name, to) {
  const at = path.join(root, "plc-project.json"), homes = projectFiles.libraries(root).filter(l => projectFiles.inside(l.path, file)).map(l => l.reference);
  if (!homes.length) return undefined;
  const data = JSON.parse(read(at).replace(/^\uFEFF/, ""));
  let found = false;
  for (const where of [data, ...data.plcs]) for (const entry of where.libraries || []) {
    if (!homes.includes(entry.path) || !entry.blocks?.some(n => same(n, name))) continue;
    found = true;
    entry.blocks = entry.blocks.filter(n => to || !same(n, name)).map(n => same(n, name) ? to : n);
  }
  if (!found) return undefined;
  for (const plc of data.plcs) if (plc.libraries) {
    plc.libraries = plc.libraries.filter(e => typeof e === "string" || e.blocks?.length);
    if (!plc.libraries.length) delete plc.libraries;
  }
  return { file: at, text: JSON.stringify(data, null, 2) + "\n" };
}

function plan(root, file, name) {
  const to = target(file, name), changes = new Map(), folder = fs.statSync(file).isDirectory(), block = folder ? undefined : only(file);
  let count = 0;
  if (block) for (const one of around(root, file).files.concat(file).filter((f, n, all) => all.indexOf(f) === n)) {
    const text = read(one);
    if (text === undefined) continue;
    let done;
    try { done = renamed(one, text, block.name, name.trim(), one === file); } catch { continue; }
    if (done.text !== text) changes.set(one, done.text);
    if (one !== file) count += done.count;
  }
  if (block) {
    const listed = imports(root, file, block.name, name.trim());
    if (listed) changes.set(listed.file, listed.text);
  } else if (!folder && /\.xml$/i.test(file)) {  // a tag table or watch table of TIA: its name is in it too
    const text = read(file), done = /<SW\.(Tags|WatchAndForceTables)\.\w+Table[\s>]/.test(text) ? renamed(file, text, "\u0000", name.trim(), true) : { text };
    if (done.text !== text) changes.set(file, done.text);
  }
  return { file, to, block, changes, uses: count };
}

// ---- tests ----
const TEMPLATE = `# One step on each line. Take the names of your own data blocks and tags:
#   set "DB".start = true
#   wait 0.5
#   expect "DB".speed > 10
#   expect "DB".speed ~ 600 +- 5 within 10
wait 0.1
`;
// where a PLC's tests are kept: beside those it has, else tests/<PLC>/, or tests/ for the only PLC
function testFolder(root, plc, several, scripts = []) {
  const usual = several && plc ? path.join(root, "tests", plc.name) : path.join(root, "tests");
  return fs.existsSync(usual) || !scripts.length ? usual : path.dirname(scripts[0]);
}
// a script outside a tests/ folder is found by the end of its name
const testFile = (folder, name) => {
  const bare = name.trim().replace(/(\.txt|\.plctest)$/i, "");
  const inTests = folder.split(path.sep).some(part => part === "tests");
  return path.join(folder, /\.plctest$/i.test(name.trim()) ? `${bare}.plctest` : inTests || /_test$/i.test(bare) ? `${bare}.txt` : `${bare}_test.txt`);
};

// deps: {root, tree, source, soft, monitor, edited: () => after files changed}
function register(context, deps) {
  const vscode = require("vscode"), failures = require("./failures");
  const command = (name, run) => context.subscriptions.push(failures.command(name, run));
  const root = () => { const found = deps.root(); if (!found) throw new Error("open the project folder first"); return found; };
  const refresh = () => { deps.source.refresh(); deps.tree.refresh(); deps.soft.refresh(); };
  const sure = async (text, detail, yes) => await vscode.window.showWarningMessage(text, { modal: true, detail }, yes) === yes;
  const at = file => vscode.Uri.file(file);
  const short = file => path.relative(root(), file).split(path.sep).join("/");
  const holds = (file, one) => file === one || projectFiles.inside(file, one);
  // unsaved text would be lost, or bring the old name back
  async function save(files) {
    for (const d of vscode.workspace.textDocuments) if (d.isDirty && files.some(f => holds(f, d.uri.fsPath)) && !await d.save()) throw new Error(`${path.basename(d.uri.fsPath)} has unsaved changes and could not be saved`);
  }
  const close = files => vscode.window.tabGroups.close(vscode.window.tabGroups.all.flatMap(g => g.tabs).filter(t => {
    const uri = t.input?.modified || t.input?.uri;
    return uri?.scheme === "file" && files.some(f => holds(f, uri.fsPath));
  }));
  async function remove(files) {
    await save(files);
    const stamp = new Date().toISOString().slice(0, 19).replace(/\D/g, "");
    for (const file of files) {
      try { await vscode.workspace.fs.delete(at(file), { recursive: true, useTrash: true }); }
      catch {  // a computer without a trash, such as the far end of a remote window: kept in the project
        if (!fs.existsSync(file)) continue;
        const to = path.join(root(), ...KEPT, stamp, projectFiles.inside(root(), file) ? path.relative(root(), file) : path.basename(file));
        fs.mkdirSync(path.dirname(to), { recursive: true });
        fs.cpSync(file, to, { recursive: true });
        fs.rmSync(file, { recursive: true });
      }
    }
    await close(files);
  }
  async function move(file, to) {
    const edit = new vscode.WorkspaceEdit();  // the editor's own way: open tabs follow
    edit.renameFile(at(file), at(to), { overwrite: same(file, to) });
    if (!await vscode.workspace.applyEdit(edit) || !fs.existsSync(to)) throw new Error(`${path.basename(file)} could not be renamed`);
  }

  // ---- tests ----
  // the PLC of a tests row: its own, or the only one; asked for when it is neither
  async function plcOf(node) {
    const { plcs } = projectFiles.read(root()), name = node?.testsOf || node?.plc;
    if (name) return plcs.find(p => p.name === name) || { name };
    if (plcs.length < 2) return plcs[0] || {};
    return (await vscode.window.showQuickPick(plcs.map(p => ({ label: p.name, plc: p })), { title: "Tests of which PLC?" }))?.plc;
  }
  async function place(node) {
    const plc = await plcOf(node);
    if (!plc) return;
    const listed = await deps.soft.instances(), scripts = (await deps.soft.tests()).filter(f => !plc.name || deps.soft.owner(listed, f)?.name === plc.name);
    return { plc, scripts, folder: testFolder(root(), plc, projectFiles.read(root()).plcs.length > 1, scripts) };
  }
  command("tiaScl.newTestFolder", async node => {
    const found = await place(node);
    if (!found) return;
    fs.mkdirSync(found.folder, { recursive: true });
    deps.soft.refresh();
    return { folder: found.folder };
  });
  command("tiaScl.newTest", async (node, given) => {
    const found = await place(node);
    if (!found) return;
    let free = found.scripts.length + 1;
    while (fs.existsSync(testFile(found.folder, `test_${free}`))) free++;
    const name = given || await vscode.window.showInputBox({ title: `New test${found.plc.name ? ` of ${found.plc.name}` : ""}`, prompt: `Its file is made in ${short(found.folder)}/`, value: `test_${free}`,
      validateInput: t => fileRefuses(t) || (fs.existsSync(testFile(found.folder, t)) ? "this test is there already" : undefined) });
    if (!name) return;
    const file = testFile(found.folder, name);
    fs.mkdirSync(found.folder, { recursive: true });
    fs.writeFileSync(file, TEMPLATE, { flag: "wx" });
    deps.soft.refresh();
    await vscode.window.showTextDocument(at(file));
    return { file };
  });
  command("tiaScl.renameTest", async (node, given) => {
    const file = node?.resourceUri?.fsPath;
    if (!file) throw new Error("choose a test in the side bar");
    const taken = t => { const to = testFile(path.dirname(file), t + (/\.plctest$/i.test(file) && !/\.txt$/i.test(t) ? ".plctest" : "")); return { to, there: !same(to, file) && fs.existsSync(to) }; };
    const name = given || await vscode.window.showInputBox({ title: `Rename the test ${path.basename(file)}`, value: path.basename(file, path.extname(file)),
      validateInput: t => fileRefuses(t) || (taken(t).there ? "this test is there already" : undefined) });
    if (!name) return;
    const { to, there } = taken(name);
    if (there) throw new Error(`${path.basename(to)} is there already`);
    if (to === file) return { file };
    await save([file]);
    await move(file, to);
    deps.soft.forget([file]);
    return { file: to };
  });
  // a test's row, or a PLC's: then which of its tests is asked
  command("tiaScl.deleteTest", async node => {
    let files = node?.resourceUri ? [node.resourceUri.fsPath] : undefined;
    if (!files) {
      const found = await place(node);
      if (!found) return;
      if (!found.scripts.length) throw new Error("there is no test to delete");
      files = (await vscode.window.showQuickPick(found.scripts.map(f => ({ label: path.basename(f), description: short(path.dirname(f)), file: f })),
        { title: `Delete which tests${found.plc.name ? ` of ${found.plc.name}` : ""}?`, canPickMany: true }))?.map(p => p.file);
    }
    if (!files?.length) return;
    if (!await sure(files.length > 1 ? `Delete ${files.length} tests?` : `Delete the test ${path.basename(files[0])}?`, `${files.map(short).join("\n")}\n\n${TRASH}`, "Delete")) return;
    await remove(files);
    deps.soft.forget(files);
    return { deleted: files };
  });

  // ---- sources: a file, or a folder of them ----
  const sourceOf = node => {
    const file = node?.path || node?.resourceUri?.fsPath;
    if (!file || !fs.existsSync(file)) throw new Error("choose a file under Project in the side bar");
    if (projectFiles.isOwn(file)) throw new Error("This file comes with PLC Proof, and every project uses it: it can't be renamed or deleted.");
    if (isDefault(file)) throw new Error("Every PLC has its default tag table: TIA lets nobody rename or delete it.");
    return file;
  };
  command("tiaScl.renameSource", async (node, given) => {
    const file = sourceOf(node), before = nameOf(file), block = !fs.statSync(file).isDirectory() && only(file);
    const used = block ? [...uses(root(), file).values()].reduce((a, b) => a + b, 0) : 0;
    // TIA numbers an OB by its name
    const event = block?.kind === "OB" && blocks.EVENTS.find(e => same(e.name, before));
    const name = given || await vscode.window.showInputBox({ title: `Rename ${block ? `${block.kind} ` : ""}${before}`, value: before,
      prompt: [block ? `The block, its file${used ? ` and its ${used} use${used > 1 ? "s" : ""} in this project` : ""} get the new name.` : "", event ? `Under another name it is no longer OB${event.number}.` : ""].filter(Boolean).join(" "),
      validateInput: t => refuses(root(), file, t) });
    if (!name || name.trim() === before) return;
    const why = refuses(root(), file, name);
    if (why) throw new Error(`"${name}": ${why}`);
    await save([file, ...uses(root(), file).keys()]);
    const { to, changes, uses: count } = plan(root(), file, name);
    const old = new Map([...changes.keys()].map(f => [f, fs.readFileSync(f)]));
    try {
      for (const [f, text] of changes) fs.writeFileSync(f, text);
      if (to !== file) await move(file, to);
    } catch (error) {  // all of it or nothing
      for (const [f, text] of old) if (fs.existsSync(f)) fs.writeFileSync(f, text);
      throw error;
    }
    deps.edited([...changes.keys(), file, to]);
    for (const f of changes.keys()) if (path.basename(f) === path.basename(MONITOR)) deps.monitor.reload(path.dirname(path.dirname(f)));
    refresh();
    if (count) vscode.window.showInformationMessage(`${before} is now ${name.trim()}, and so are its ${count} use${count > 1 ? "s" : ""}. The next push deletes ${before} in the TIA project and adds ${name.trim()}.`);
    return { file: to, changed: [...changes.keys()].map(short), uses: count };
  });
  command("tiaScl.deleteSource", async node => {
    const file = sourceOf(node), folder = fs.statSync(file).isDirectory(), inside = folder ? under(file, /./) : [file];
    if (inside.some(isDefault)) throw new Error("TIA's default tag table is in this folder: every PLC has it, and it can't be deleted.");
    const others = new Map();
    for (const one of inside) for (const [user, count] of uses(root(), one)) if (!inside.includes(user)) others.set(user, (others.get(user) || 0) + count);
    const library = projectFiles.libraries(root()).some(l => projectFiles.inside(l.path, file));
    const detail = [folder ? `${inside.length} file${inside.length === 1 ? "" : "s"}: ${inside.slice(0, 8).map(f => path.basename(f)).join(", ")}${inside.length > 8 ? ", …" : ""}` : "",
      others.size ? `STILL USED in ${[...others.keys()].slice(0, 8).map(f => path.basename(f)).join(", ")}${others.size > 8 ? ` and ${others.size - 8} more` : ""}: they won't compile without it.` : "",
      library ? "It belongs to a shared library: other projects that use the library lose it too." : "",
      `${TRASH} A block that is in the TIA project stays there until the next push, which asks first.`].filter(Boolean).join("\n\n");
    if (!await sure(`Delete ${nameOf(file)}?`, detail, "Delete")) return;
    const lists = library ? inside.flatMap(f => blocks.of(f).map(b => [f, b.name])) : [];
    for (const [f, name] of lists) {
      const listed = imports(root(), f, name);
      if (listed) fs.writeFileSync(listed.file, listed.text);
    }
    await remove([file]);
    deps.edited(inside);
    refresh();
    return { deleted: inside.map(short) };
  });

  // ---- watch tables and trends: in the PLC's monitor/watch.monitor.json ----
  function kept(node) {
    const { folder, what, n } = node?.kept || {};
    if (!folder) throw new Error("choose a watch table or trend under Monitor in the side bar");
    const file = path.join(folder, MONITOR), config = JSON.parse(read(file).replace(/^\uFEFF/, "")), list = config[`${what}s`];
    if (!list?.[n]) throw new Error("it is no longer there");
    return { list, n, entry: list[n], word: what === "table" ? "watch table" : "trend", label: list[n].name || `${what} ${n + 1}`,
      write: () => { fs.writeFileSync(file, JSON.stringify(config, null, 2) + "\n"); deps.monitor.reload(folder); deps.tree.refresh(); } };
  }
  command("tiaScl.renameWatch", async (node, given) => {
    const { list, entry, word, label } = kept(node), taken = t => list.some(e => e !== entry && same(e.name || "", t.trim()));
    const name = given || await vscode.window.showInputBox({ title: `Rename the ${word} ${label}`, value: label,
      validateInput: t => !t.trim() ? "a name" : taken(t) ? `there is a ${word} with this name` : undefined });
    if (!name || name.trim() === label) return;
    if (taken(name)) throw new Error(`there is a ${word} with this name`);
    const now = kept(node);  // the page may have written since
    now.entry.name = name.trim();
    now.write();
    return { name: name.trim() };
  });
  command("tiaScl.deleteWatch", async node => {
    const { entry, word, label } = kept(node), count = (entry.rows || entry.variables || []).length;
    if (!await sure(`Delete the ${word} ${label}?`, `${count ? `It has ${count} variable${count > 1 ? "s" : ""}. ` : ""}It can't be brought back, unless git has it. The PLC is not touched.`, "Delete")) return;
    const now = kept(node);
    if (now.label !== label) throw new Error("the list changed meanwhile: try again");
    now.list.splice(now.n, 1);
    now.write();
    return { deleted: label };
  });
}

module.exports = { register, around, renamed, plan, refuses, uses, nameOf, testFolder, testFile, TEMPLATE };
