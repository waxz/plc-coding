// The folder that is worked on, and what its project files say: the source folder and the PLCs
// (plc-project.json, written by the Python tools; tia-project.json where there is none). Read only.
"use strict";
const fs = require("fs");
const path = require("path");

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

// {sourceFolder, plcs: [{name, folder (absolute), address, instance}]}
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
    address: p.bridge?.address || p.address || described.get(p.name)?.address || "", instance: p.bridge?.instance || "" })) };
}

const inside = (folder, file) => {
  const to = path.relative(folder, file);
  return !!to && !to.startsWith("..") && !path.isAbsolute(to);
};

// The address TIA reaches the file's PLC at. With one PLC the chosen target comes first; with several only the
// file's own PLC counts, never another's: "" when the file is in none, or its PLC has no address.
function addressOf(root, file, target) {
  const { plcs } = read(root);
  if (plcs.length < 2) return target || plcs[0]?.address || "";
  return plcs.find(p => inside(p.folder, file))?.address || "";
}

module.exports = { SOURCE, use, folder, read, addressOf, inside };
