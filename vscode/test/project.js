// project.js: the working folder, the source folder, and whose PLC a file is. node vscode/test/project.js
"use strict";
const assert = require("assert"), fs = require("fs"), os = require("os"), path = require("path");
const project = require("../project");

const root = fs.mkdtempSync(path.join(os.tmpdir(), "plc-"));
const write = (name, data) => fs.writeFileSync(path.join(root, name), JSON.stringify(data));
try {
  assert.deepStrictEqual(project.read(root), { sourceFolder: "tia-source", plcs: [] });
  write("tia-project.json", { sources: "src", plc: { name: "PLC_1", address: "192.168.0.1" } });
  assert.strictEqual(project.read(root).sourceFolder, "src");
  const one = path.join(root, "src", "PLC_1", "a.scl");
  assert.strictEqual(project.addressOf(root, one, "10.0.0.9"), "10.0.0.9");  // one PLC: the chosen target
  assert.strictEqual(project.addressOf(root, one, ""), "192.168.0.1");
  write("plc-project.json", { sourceFolder: "src", plcs: [
    { name: "PLC_1", bridge: { address: "192.168.0.1" } }, { name: "PLC_2", folder: "two" }] });
  assert.strictEqual(project.addressOf(root, one, "10.0.0.9"), "192.168.0.1");
  assert.strictEqual(project.addressOf(root, path.join(root, "src", "two", "a.scl"), "10.0.0.9"), "");  // none of its own
  assert.strictEqual(project.addressOf(root, path.join(root, "library", "a.scl"), "10.0.0.9"), "");
  const chosen = new Map([["softplcFolder", root]]);
  project.use(chosen);
  assert.strictEqual(project.folder(), root);
  console.log("project: PASSED");
} finally {
  fs.rmSync(root, { recursive: true, force: true });
}
