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
  assert.strictEqual(project.plcOf(root, path.join(root, "a.scl")).address, "192.168.0.1");  // one PLC: every file is its
  assert.strictEqual(project.current(root, "PLC1"), "PLC1");  // the TIA project's name for it
  write("plc-project.json", { plcs: [{ name: "instructions", folder: "src", tia: "PLC1" }] });
  assert.strictEqual(project.current(root, "north"), "instructions");  // the setting is left over from another folder
  write("plc-project.json", { sourceFolder: "src", plcs: [
    { name: "PLC_1", bridge: { address: "192.168.0.1" } }, { name: "PLC_2", folder: "two" }] });
  assert.strictEqual(project.plcOf(root, one).address, "192.168.0.1");
  assert.deepStrictEqual([project.current(root, "PLC_2"), project.current(root, "north"), project.current(root)], ["PLC_2", "", ""]);
  assert.deepStrictEqual([project.plcOf(root, path.join(root, "src", "two", "a.scl"))].map(p => [p.name, p.address]), [["PLC_2", ""]]);  // none of its own
  assert.strictEqual(project.plcOf(root, path.join(root, "library", "a.scl")), undefined);
  // a file of another project, as a tab beside this one: theirs, not this project's PLC of the same name
  const other = path.join(root, "other"), away = path.join(other, "src", "Main.scl");
  fs.mkdirSync(path.join(other, "src"), { recursive: true });
  assert.strictEqual(project.elsewhere(root, away), undefined);
  write("other/plc-project.json", { sourceFolder: ".", plcs: [{ name: "PLC_1", folder: "src" }] });
  assert.deepStrictEqual([project.elsewhere(root, away), project.elsewhere(undefined, away), project.elsewhere(root, one)], [other, other, undefined]);
  assert.deepStrictEqual([other, path.join(other, "src")].map(at => project.elsewhere(at, away)), [undefined, undefined]);  // a folder inside it
  write("plc-project.json", { sourceFolder: "src", libraries: ["other/src"], plcs: [{ name: "PLC_1" }] });
  assert.strictEqual(project.elsewhere(root, away), undefined);  // a library of this project
  // a library of which a PLC has some blocks: what they need comes along, as in plcs.py (test_libraries.py has the same)
  project.setLibrary(() => path.join(__dirname, "../../workbench/library"));
  write("plc-project.json", { sourceFolder: "src", libraries: [{ path: "library:tcpstd", blocks: [] }, "library:mqtt"],
    plcs: [{ name: "PLC_1", libraries: [{ path: "library:tcpstd", blocks: ["Tcp_GetDWord"] }] }, { name: "PLC_2" }] });
  const its = plc => project.librariesOf(root, plc).map(l => [l.name, l.blocks, l.every]);
  assert.deepStrictEqual([its("PLC_1"), its("PLC_2")], [[["tcpstd", ["Tcp_GetDWord"], false], ["mqtt", undefined, true]], [["mqtt", undefined, true]]]);
  const files = project.filesOf(project.librariesOf(root, "PLC_1")[0]);
  assert.deepStrictEqual(files.map(f => [path.basename(f.path), f.needed]), [["Tcp_GetDWord.scl", false], ["Tcp_typeBuffer.udt", true]]);
  const users = file => project.usersOf(root, path.join(__dirname, "../../workbench/library", file)).map(p => p.name);
  assert.deepStrictEqual([users("tcpstd/Tcp_typeBuffer.udt"), users("tcpstd/Tcp_Parser.scl"), users("mqtt/MqttPublisher.scl")], [["PLC_1"], [], ["PLC_1", "PLC_2"]]);
  const chosen = new Map([["softplcFolder", root]]);
  project.use(chosen);
  assert.strictEqual(project.folder(), root);
  console.log("project: PASSED");
} finally {
  fs.rmSync(root, { recursive: true, force: true });
}
