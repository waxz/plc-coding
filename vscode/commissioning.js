"use strict";
// commissioning/<PLC>.json of the open folder: where this plant's PLC is (target IP, the PC interface used
// to reach it). Kept with the design under git, so another checkout or another programmer finds the same PLC.
const fs = require("fs");
const path = require("path");

const chosen = () => {
  try { return require("vscode").workspace.getConfiguration("tiaScl").get("device") || ""; } catch { return ""; }
};

// The PLC the folder's tia-project.json is about: {name, sources, commissioning}. A file with several PLCs
// gives the one named (tiaScl.device); null when none is named, or there is no file.
function plc(folder, device = chosen()) {
  let config;
  try { config = JSON.parse(fs.readFileSync(path.join(folder, "tia-project.json"), "utf8")); } catch { return null; }
  const found = config.plcs ? config.plcs.find(p => p.name === device) : config.plc;
  if (!found?.name) return null;
  return { name: found.name, sources: require("./project").read(folder).sourceFolder,
    commissioning: (config.plcs ? found : config).commissioning || `commissioning/${found.name}.json` };
}

function file(folder) {
  const found = folder && plc(folder);
  return found ? path.join(folder, found.commissioning) : "";
}

// {ip, pcInterface} from the file, or {}
function target(folder) {
  try { return JSON.parse(fs.readFileSync(file(folder), "utf8")).target || {}; } catch { return {}; }
}

// Writes one key of the target; the rest of the file (interfaces from the pull) stays as it is.
function remember(folder, key, value) {
  const where = file(folder);
  if (!where) return false;
  let data = {};
  try { data = JSON.parse(fs.readFileSync(where, "utf8")); } catch { }
  if ((data.target || {})[key] === value) return true;
  data.target = { ...(data.target || {}), [key]: value };
  fs.mkdirSync(path.dirname(where), { recursive: true });
  fs.writeFileSync(where, JSON.stringify(data, null, 2) + "\n");
  return true;
}

module.exports = { plc, file, target, remember };
