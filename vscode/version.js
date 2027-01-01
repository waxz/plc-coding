"use strict";
// Which build this window runs, and whether it is the one that is installed and the one the bridge has. Every build has a
// version of its own (package.py). An editor goes on with the old one after an install, until its window is reloaded.
const fs = require("fs");
const path = require("path");

const MINE = require("./package.json").version;
const numbers = version => /^(\d+)\.(\d+)\.(\d+)$/.exec(version || "")?.slice(1).map(Number);
const later = (a, b) => { const [x, y] = [numbers(a), numbers(b)]; if (!x || !y) return false; const at = x.findIndex((n, i) => n !== y[i]); return at >= 0 && x[at] > y[at]; };

// the newest version installed beside this one, when it is a later one; "" else. folder: this extension's own
function newer(folder, mine = MINE) {
  const named = /^(.+)-\d+\.\d+\.\d+$/.exec(path.basename(folder));
  if (!named) return "";  // run from the repository
  const beside = path.dirname(folder);
  let removed = {}, found = "";
  try { removed = JSON.parse(fs.readFileSync(path.join(beside, ".obsolete"), "utf8")); } catch { }
  try {
    for (const name of fs.readdirSync(beside)) {
      const version = name.startsWith(`${named[1]}-`) ? name.slice(named[1].length + 1) : "";
      if (later(version, found || mine) && !removed[name] && fs.existsSync(path.join(beside, name, "package.json"))) found = version;
    }
  } catch { }
  return found;
}

// {ok, text}: bridge: what bridge-status says, or undefined without one. own: this build's tools, {version, code}
function verdict(bridge, installed, mine = MINE) {
  if (installed) return { ok: false, reload: true, text: `${mine} \u00b7 ${installed} is installed: reload the window` };
  if (!bridge?.connected || bridge.token !== "ok" || !bridge.own) return { ok: true, text: mine };
  if (!bridge.code) return { ok: false, text: `${mine} \u00b7 the bridge is an older one: update it` };
  if (bridge.code !== bridge.own.code) return { ok: false, text: `${mine} \u00b7 the bridge (${bridge.version || "?"}) has other code: update and restart it` };
  return { ok: true, text: `${mine} \u00b7 bridge ${bridge.version || "?"}, same code` };
}

module.exports = { MINE, newer, later, verdict };
