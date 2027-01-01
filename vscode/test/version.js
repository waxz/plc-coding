"use strict";
// Which build runs, is installed, and is at the bridge. Plain node: node vscode/test/version.js
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const { newer, later, verdict } = require("../version");

assert.deepStrictEqual([later("0.67.10", "0.67.9"), later("0.67.9", "0.67.10"), later("1.0.0", "0.99.9"), later("0.67.1", "0.67.1"), later("x", "0.1.0")], [true, false, true, false, false]);
const top = fs.mkdtempSync(path.join(require("os").tmpdir(), "versions-"));
try {
  const add = (name, whole = true) => { fs.mkdirSync(path.join(top, name)); if (whole) fs.writeFileSync(path.join(top, name, "package.json"), "{}"); return path.join(top, name); };
  const mine = add("local.tia-scl-0.67.9");
  add("local.tia-scl-0.67.2"); add("local.tia-scl-other-9.9.9"); add("else.tia-scl-5.0.0");
  assert.strictEqual(newer(mine, "0.67.9"), "");
  add("local.tia-scl-0.67.10"); add("local.tia-scl-0.67.11"); add("local.tia-scl-0.67.12", false);  // not unpacked yet
  assert.strictEqual(newer(mine, "0.67.9"), "0.67.11");
  fs.writeFileSync(path.join(top, ".obsolete"), JSON.stringify({ "local.tia-scl-0.67.11": true }));
  assert.strictEqual(newer(mine, "0.67.9"), "0.67.10");
  assert.strictEqual(newer(path.join(top, "vscode"), "0.67.9"), "");  // from the repository
} finally { fs.rmSync(top, { recursive: true }); }
const own = { version: "0.67.9", code: "aa" }, said = more => verdict({ connected: true, token: "ok", own, ...more }, "", "0.67.9");
assert.deepStrictEqual(said({ version: "0.67.3", code: "aa" }), { ok: true, text: "0.67.9 \u00b7 bridge 0.67.3, same code" });
assert.match(said({ version: "0.67.9", code: "bb" }).text, /other code/);
assert.match(said({}).text, /older one/);
assert.deepStrictEqual(verdict(undefined, "", "0.67.9"), { ok: true, text: "0.67.9" });
assert.ok(verdict(undefined, "0.67.10", "0.67.9").reload);
console.log("version: PASSED");
