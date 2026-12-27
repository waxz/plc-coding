"use strict";
// commissioning/<PLC>.json of the open folder: where this plant's PLC is (target IP, the PC interface used
// to reach it). Kept with the design under git, so another checkout or another programmer finds the same PLC.
const fs = require("fs");
const path = require("path");

function file(folder) {
  if (!folder) return "";
  let config = {};
  try { config = JSON.parse(fs.readFileSync(path.join(folder, "tia-project.json"), "utf8")); } catch { return ""; }
  const plc = config.plc?.name;
  return config.commissioning ? path.join(folder, config.commissioning) : plc ? path.join(folder, "commissioning", `${plc}.json`) : "";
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

module.exports = { file, target, remember };
