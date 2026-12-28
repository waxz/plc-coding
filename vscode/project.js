// What the folder's project files say: the source folder, the runner and the PLCs (plc-project.json, written by
// the Python tools; tia-project.json where there is none). Read only: the tools change them.
"use strict";
const fs = require("fs");
const path = require("path");

const SOURCE = "tia-source";
const json = file => { try { return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, "")); } catch { return null; } };

// {sourceFolder, runner ("softplc", "bridge" or ""), plcs: [{name, folder (absolute), address, instance}]}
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
  return { sourceFolder, runner: ["softplc", "bridge"].includes(own?.runner) ? own.runner : "",
    plcs: (listed || []).filter(p => p?.name).map(p => ({ name: p.name,
      folder: path.join(root, sourceFolder, p.folder || p.name),
      address: p.bridge?.address || p.address || "", instance: p.bridge?.instance || "" })) };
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

module.exports = { SOURCE, read, addressOf, inside };
