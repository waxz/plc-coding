// The folder that is worked on, and what its project files say: the source folder and the PLCs
// (plc-project.json, written by the Python tools; tia-project.json where there is none). Read only.
"use strict";
const fs = require("fs");
const path = require("path");
const blocks = require("./blocks");

const SOURCE = "tia-source";
const json = file => { try { return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, "")); } catch { return null; } };

// The one folder that softplc, TIA, the checks and the side bar work on: the chosen one (kept in the
// workspace's state), else the folder open in the editor.
let memory;
const use = state => { memory = state; };
function folder() {
  const chosen = memory?.get("workFolder") || memory?.get("softplcFolder");  // softplcFolder: up to 0.37
  if (chosen && fs.existsSync(chosen)) return chosen;
  return require("vscode").workspace.workspaceFolders?.[0]?.uri.fsPath;
}

// {sourceFolder, plcs: [{name, folder (absolute), address, instance, station}]}
function read(root) {
  const own = root && json(path.join(root, "plc-project.json"));
  const tia = root && json(path.join(root, "tia-project.json"));
  const sourceFolder = String(own?.sourceFolder || tia?.sources || SOURCE).replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
  let listed = own?.plcs || tia?.plcs || (tia?.plc?.name ? [tia.plc] : null);
  if (!listed && root) {
    try {
      listed = fs.readdirSync(path.join(root, sourceFolder), { withFileTypes: true })
        .filter(e => e.isDirectory() && !e.name.startsWith(".")).map(e => ({ name: e.name }));
    } catch { }
  }
  const described = new Map((tia?.plcs || (tia?.plc ? [tia.plc] : [])).map(p => [p.name, p]));
  return { sourceFolder, plcs: (listed || []).filter(p => p?.name).map(p => ({ name: p.name,
    folder: path.join(root, sourceFolder, p.folder || p.name),
    address: p.bridge?.address || p.address || described.get(p.name)?.address || "", instance: p.bridge?.instance || "",
    station: p.tia || "" })) };  // its name in the TIA project, when that is another
}

// The PLC every job is about: the chosen one (tiaScl.device), "" when none is. The setting may be from another folder:
// the folder's only PLC is the one, whatever it says (with another name its files are not seen, all that TIA holds would
// look like something to delete, and a download would be for the other project's PLC); of several, only one of them is.
function current(root, chosen = "") {
  const { plcs } = read(root);
  if (plcs.length > 1) return plcs.some(p => p.name === chosen) ? chosen : "";
  if (plcs.length === 1 && (plcs[0].station || root && fs.existsSync(path.join(root, "plc-project.json")))) return plcs[0].name;
  return chosen || "";
}

// Folders beside the PLCs' that hold a PLC's code (blocks/ or types/ in them) and are not in plc-project.json
function strays(root) {
  if (!root || !fs.existsSync(path.join(root, "plc-project.json"))) return [];
  const { sourceFolder, plcs } = read(root), top = path.join(root, sourceFolder), taken = [...plcs.map(p => p.folder), ...libraries(root).map(l => l.path)];
  let entries;
  try { entries = fs.readdirSync(top, { withFileTypes: true }); } catch { return []; }
  return entries.filter(e => e.isDirectory() && !e.name.startsWith(".") && !["tia-project", "node_modules", "backups"].includes(e.name)
    && ["blocks", "types"].some(part => fs.existsSync(path.join(top, e.name, part)))).map(e => ({ name: e.name, folder: path.join(top, e.name) }))
    .filter(s => !taken.some(t => t === s.folder || inside(s.folder, t) || inside(t, s.folder)));
}

// ---- shared libraries, as sclang/plcs.py reads them ----
const OWN = "library:";
let ownLibrary = () => undefined;  // plc-coding's own library folder; set by the extension
const setLibrary = get => { ownLibrary = get; };

// [{reference, name, path, plc: undefined for every PLC, there, blocks: the chosen ones, undefined for all}]
function libraries(root) {
  const own = root && json(path.join(root, "plc-project.json"));
  if (!own) return [];
  const found = [], names = new Set();
  const list = value => Array.isArray(value) ? value.map(r => typeof r === "string" ? { path: r } : { path: r?.path, blocks: r?.blocks || [] }).filter(r => typeof r.path === "string" && r.path.trim()) : [];
  for (const [plc, listed] of [[undefined, list(own.libraries)], ...(own.plcs || []).map(p => [p.name, list(p.libraries)])]) {
    for (const { path: reference, blocks: picked } of listed) {
      const at = reference.startsWith(OWN) ? path.join(ownLibrary() || path.join(root, "library"), reference.slice(OWN.length)) : path.resolve(root, reference);
      const seen = found.find(f => f.path === at)?.name, base = path.basename(at);
      let name = seen || base;
      for (let n = 2; !seen && names.has(name.toLowerCase()); n++) name = `${base}~${n}`;
      names.add(name.toLowerCase());
      found.push({ reference, name, path: at, plc, there: fs.existsSync(at), blocks: picked });
    }
  }
  return found;
}

// What one PLC has of the libraries: [{..., blocks, every: it is listed for every PLC}], one entry for each
function librariesOf(root, plc) {
  const found = new Map();
  for (const one of libraries(root).filter(l => !l.plc || l.plc === plc)) {
    const before = found.get(one.path);
    found.set(one.path, { ...one, every: !one.plc && !before, blocks: !before ? one.blocks : one.blocks && before.blocks && [...before.blocks, ...one.blocks] });
  }
  return [...found.values()].filter(l => !l.blocks || l.blocks.length);
}

const texts = new Map();  // library file -> {at, uses: the names in it, in lower case}
function usesOf(file) {
  const { mtimeMs, size } = fs.statSync(file), at = `${mtimeMs}:${size}`;
  if (texts.get(file)?.at !== at) {
    let text = fs.readFileSync(file, "utf8");
    const xml = /\.xml$/i.test(file);
    if (!xml) text = text.replace(/\(\*[\s\S]*?\*\)|\(\/\*[\s\S]*?\*\/\)|\/\/[^\n]*|'(?:\$.|[^'\n$])*'/g, " ");
    texts.set(file, { at, uses: new Set([...text.matchAll(xml ? /"([^"<>&]+)"|&quot;([^&<>]+)&quot;|<InstanceOfName>([^<]+)</g : /(?<![.#])"([^"\n]+)"|(?<![\w.#"])([A-Za-z_]\w*)/g)].map(m => (m[1] || m[2] || m[3]).toLowerCase())) });
  }
  return texts.get(file).uses;
}
// The files that belong to the PLC of a library it has some blocks of: these and what they need, in turn (files_of in plcs.py)
// -> [{path, block name, needed: not chosen itself}]
function filesOf(library) {
  const holder = new Map(blocks.under(library.path, new Set(["node_modules", "backups", "__pycache__"])).map(b => [b.name.toLowerCase(), b.file]));
  const chosen = new Set(library.blocks.map(n => holder.get(n.toLowerCase())).filter(Boolean)), every = new Set(), waiting = [...chosen];
  while (waiting.length) {
    const file = waiting.pop();
    if (every.has(file)) continue;
    every.add(file);
    for (const use of usesOf(file)) if (holder.has(use)) waiting.push(holder.get(use));
  }
  return [...every].sort().map(file => ({ path: file, needed: !chosen.has(file) }));
}
// the PLCs that have a library's file
const isOwn = file => !!ownLibrary() && inside(ownLibrary(), file);  // one that comes with PLC Proof: not the project's to change
const usersOf = (root, file) => read(root).plcs.filter(p => librariesOf(root, p.name).some(l => inside(l.path, file) && (!l.blocks || filesOf(l).some(f => f.path === file))));

// The file behind a path of the sync record: <source>/<PLC>/@library/<name>/... is only a name for a library's file.
function real(root, relative) {
  const parts = relative.split("/"), at = parts.indexOf("@library");
  const library = at < 0 || relative.startsWith(".tia-sync/") ? undefined : libraries(root).find(l => l.name === parts[at + 1]);
  return library ? path.join(library.path, ...parts.slice(at + 2)) : path.join(root, ...parts);
}

// The tools name files by their real place. When the folder was opened through a link, that is another name than the
// editor's, and results would not find their rows, nor findings their open files: they are given the editor's names.
function respell(value) {
  const { workspace, Uri } = require("vscode");
  const pairs = [];
  for (const shown of new Set([folder(), ...(workspace.workspaceFolders || []).map(f => f.uri.fsPath)].filter(Boolean))) {
    let real;
    try { real = fs.realpathSync(shown); } catch { continue; }
    if (real !== shown) pairs.push([real, shown], [Uri.file(real).toString(), Uri.file(shown).toString()]);
  }
  if (!pairs.length) return value;
  const text = s => {
    for (const [real, shown] of pairs) if (s === real || s.startsWith(real) && /[\\/]/.test(s[real.length])) return shown + s.slice(real.length);
    return s;
  };
  const walk = v => typeof v === "string" ? text(v) : Array.isArray(v) ? v.map(walk)
    : v && typeof v === "object" ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, walk(x)])) : v;
  return walk(value);
}

// The folder of another project that a file belongs to, or undefined: it is the work folder's, one of its libraries', or
// nobody's. That project has PLCs, addresses and blocks of its own, perhaps of the same names.
function elsewhere(root, file) {
  const real = name => { try { return fs.realpathSync(name); } catch { return name; } };
  let at = path.dirname(file);
  while (!fs.existsSync(path.join(at, "plc-project.json"))) {
    if (path.dirname(at) === at) return;
    at = path.dirname(at);
  }
  if (root && (!path.relative(real(at), real(root)) || inside(real(at), real(root)) || usersOf(root, file).length)) return;
  return at;
}

const inside = (folder, file) => {
  const to = path.relative(folder, file);
  return !!to && !to.startsWith("..") && !path.isAbsolute(to);
};

// The PLC whose subfolder a file lies in: {name, folder, address}. With one PLC every file is its; with several,
// undefined for a file that is in none of them (a shared library's): never another PLC.
function plcOf(root, file) {
  const { plcs } = read(root);
  if (plcs.length < 2) return plcs[0];
  const real = name => { try { return fs.realpathSync(name); } catch { return name; } };  // a folder opened through a link
  return plcs.find(p => inside(p.folder, file) || inside(real(p.folder), real(file)));
}

module.exports = { SOURCE, use, folder, read, current, strays, plcOf, elsewhere, inside, libraries, librariesOf, filesOf, usersOf, isOwn, setLibrary, real, respell };
