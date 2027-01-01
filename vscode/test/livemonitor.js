"use strict";
// The editor monitor's evaluation and the ladder's power flow. Plain node: node vscode/test/livemonitor.js
const assert = require("assert");
const Module = require("module");
const load = Module._load;
const asked = [], answers = [];  // the pick lists shown, and what is chosen in each
const fake = { EventEmitter: class { fire() { } }, TreeItemCollapsibleState: {}, window: { showWarningMessage: () => { }, showQuickPick: async (items, { title }) => { asked.push(title); return items.find(answers.shift() || (() => false)); } } };
Module._load = function (name, ...rest) { return name === "vscode" ? fake : load.call(this, name, ...rest); };
const { evaluate, lineTexts, differing, Sources } = require("../livemonitor");
const { power } = require("../ladder");

assert.strictEqual(evaluate(["AND", ["NOT", ["VAR", "a"]], [">", ["VAR", "n"], ["LIT", 10]]], { a: false, n: 11 }), true);
assert.strictEqual(evaluate(["AND", ["VAR", "a"], ["VAR", "gone"]], { a: false }), false);
assert.strictEqual(evaluate(["OR", ["VAR", "a"], ["VAR", "gone"]], { a: false }), null);
assert.deepStrictEqual(lineTexts({ items: [{ line: 3, text: "#a", name: "a", type: "Bool" }],
  conditions: [{ line: 3, tree: ["VAR", "a"] }] }, { a: true }), { 3: "▶ TRUE    #a = TRUE" });

// two sources beside each other: only what differs is marked
const two = { items: [{ line: 1, text: "#n", name: "n", type: "Int" }, { line: 1, text: "#m", name: "m", type: "Int" }, { line: 2, text: "#c", name: "c", type: "WChar" },
  { line: 3, text: "#gone", name: "gone", type: "Int" }, { line: 4, text: "#n", name: "n", type: "Int" }], conditions: [{ line: 4, tree: [">", ["VAR", "n"], ["LIT", 6]] }] };
const here = { n: 5, m: 1, c: "d", gone: 3 }, there = { n: 7, m: 1, c: 100 };
assert.deepStrictEqual(lineTexts(two, here, { values: there, name: "PLC" }),
  { 1: "#n = 5 ≠ PLC 7    #m = 1", 2: "#c = d", 3: "#gone = 3", 4: "▶ FALSE ≠ PLC TRUE    #n = 5 ≠ PLC 7" });
assert.deepStrictEqual(differing(two, here, there), ["n"]);
assert.deepStrictEqual(lineTexts(two, here)[1], "#n = 5    #m = 1");

const contact = (operand, kind = "NO") => ({ t: "contact", kind, operand });
const coil = { t: "coil", kind: "=", operand: "q" };
const net = { t: "series", items: [{ t: "parallel", branches: [{ t: "series", items: [contact("a")] },
  { t: "series", items: [contact("b")] }] }, contact("c", "NC"), coil] };
const values = { a: false, b: true, c: false };
assert.strictEqual(power(net, true, text => values[text]), true);
assert.strictEqual(net.items[0].branches[0].pout, false);
values.c = true;
assert.strictEqual(power(net, true, text => values[text]), false);
assert.strictEqual(coil.pin, false);

// whose values: the file's own PLC, and for each PLC the simulation or the bridge
(async () => {
  const kept = {}, north = { name: "north", folder: "/p/north", address: "192.168.0.1" }, south = { name: "south", folder: "/p/south", address: "" };
  let plcs = [north, south], bridge = "https://bridge", target = "10.0.0.9";
  const sources = new Sources({ memory: { get: k => kept[k], update: async (k, v) => { kept[k] = v; } }, plcs: () => plcs, target: () => target, bridgeUrl: () => bridge,
    plcOf: file => plcs.length < 2 ? plcs[0] : plcs.find(p => file.startsWith(p.folder + "/")), simulation: async file => `sim:${file}`.replaceAll("\\", "/"),
    askAddress: async name => { asked.push(`address of ${name}`); return south.address = "192.168.0.2"; } });
  answers.push(i => i.kind === "bridge");
  assert.strictEqual((await sources.resolve("/p/north/a.scl")).url, "bridge:192.168.0.1");
  assert.strictEqual((await sources.resolve("/p/north/b.scl")).url, "bridge:192.168.0.1");
  assert.deepStrictEqual(asked.splice(0), ["Monitor north from"]);  // once
  assert.ok((await sources.resolve("/p/south/a.scl")).url.startsWith("sim:/p/south"));  // no address: nothing to choose, nor the target's
  assert.strictEqual((await sources.resolve("/p/south/a.scl", "bridge")).url, "bridge:192.168.0.2");
  assert.deepStrictEqual(asked.splice(0), ["address of south"]);
  answers.push(i => i.plc === north);
  assert.strictEqual((await sources.resolve("/p/library/a.scl")).url, "bridge:192.168.0.1");
  assert.strictEqual(await sources.resolve("/p/library/a.scl"), undefined);  // cancelled
  assert.ok((await sources.resolve("/p/north/a.scl", "simulation")).url.startsWith("sim:/p/north"));
  assert.deepStrictEqual(kept.editorSource, { north: "simulation", south: "bridge" });
  // the editors and the PLC's Monitor page hear the same change, once
  const heard = [], ear = sources.onChange(name => heard.push(name));
  await sources.choose(north, "bridge");
  await sources.choose(north, "bridge");
  assert.deepStrictEqual(heard, ["north"]);
  assert.strictEqual((await sources.current(north)).url, "bridge:192.168.0.1");
  // beside each other: the source that is not chosen
  assert.ok((await sources.second(north)).url.startsWith("sim:/p/north"));
  await sources.choose(north, "simulation");
  assert.strictEqual((await sources.second(north)).url, "bridge:192.168.0.1");
  await sources.compare(north, true);
  await sources.compare(north, true);
  assert.deepStrictEqual([sources.comparing(north), sources.comparing(south), heard.splice(0)], [true, false, ["north", "north", "north"]]);
  await sources.compare(north, false);
  await sources.choose(north, "bridge");
  assert.strictEqual(await sources.second({ name: "none", folder: "/p/none", address: "" }), undefined);
  plcs = [{ ...north, address: "192.168.0.7" }, south];  // the project file was edited
  assert.strictEqual((await sources.current(north)).url, "bridge:192.168.0.7");
  plcs = [north, south];
  // Direct IP: the simulation, or an address that this machine reaches; it stays when Over Bridge is chosen meanwhile
  sources.deps.simulation = async () => "opc.tcp://127.0.0.1:4841";
  heard.length = 0;
  await sources.useDirect(north, "192.168.0.50");
  assert.deepStrictEqual([(await sources.current(north)).url, sources.about("", north).kind, sources.about("", north).address], ["opc.tcp://192.168.0.50:4840", "direct", "192.168.0.50"]);
  await sources.useDirect(north, "opc.tcp://192.168.0.50:4845/");
  assert.strictEqual((await sources.current(north)).url, "opc.tcp://192.168.0.50:4845");
  await sources.choose(north, "bridge");
  assert.strictEqual((await sources.current(north)).url, "bridge:192.168.0.1");
  assert.strictEqual((await sources.resolve("/p/north/a.scl", "direct")).url, "opc.tcp://192.168.0.50:4845");
  assert.deepStrictEqual(sources.offers(north).map(o => [o.label, o.kind]), [["Direct IP", "simulation"], ["Direct IP", "direct"], ["Over Bridge", "bridge"]]);
  await assert.rejects(sources.useDirect(north, "two words"), /type an address/);
  await sources.useDirect(north, "127.0.0.1:4841");  // the simulation's own address
  assert.deepStrictEqual([sources.about("", north).kind, sources.direct(north)], ["simulation", ""]);
  assert.strictEqual((await sources.resolve("/p/north/a.scl", "direct")).kind, "simulation");
  assert.deepStrictEqual(heard, Array(5).fill("north"));
  const { servers, networks } = require("../directscan");
  assert.deepStrictEqual(networks({ lo: [{ family: "IPv4", address: "127.0.0.1", internal: true }], eth0: [{ family: "IPv4", address: "192.168.10.5" }], docker0: [{ family: "IPv4", address: "172.17.0.1" }],
    ppp: [{ family: "IPv4", address: "8.8.8.8" }] }), ["192.168.10"]);
  const tried = [], up = ["127.0.0.1:4841", "192.168.10.21:4840", "192.168.10.3:4840"];
  const seen = await servers([{ address: "opc.tcp://127.0.0.1:4841", label: "simulation of north" }, { address: "opc.tcp://127.0.0.1:4842", label: "off" }],
    { near: ["192.168.10"], probe: async (host, port) => { tried.push(`${host}:${port}`); return up.includes(`${host}:${port}`); } });
  assert.deepStrictEqual(seen, { found: [{ address: "opc.tcp://127.0.0.1:4841", label: "simulation of north" }, { address: "192.168.10.3", label: "OPC UA server" }, { address: "192.168.10.21", label: "OPC UA server" }], note: "" });
  assert.strictEqual(new Set(tried).size, 256);
  assert.match((await servers([], { near: ["10.0.0"], probe: async () => false })).note, /10\.0\.0\.\*/);
  await sources.choose(north, "bridge");
  ear.dispose();
  bridge = "";
  assert.strictEqual((await sources.resolve("/p/north/a.scl", "bridge")).url, "opc.tcp://192.168.0.1:4840");
  plcs = [];  // a folder without a project file: the online target
  assert.strictEqual((await sources.resolve("/p/a.scl", "bridge")).url, "opc.tcp://10.0.0.9:4840");
  target = "";
  assert.strictEqual(await sources.resolve("/p/a.scl", "bridge"), undefined);
  console.log("livemonitor: PASSED");
})().catch(error => { console.error(error); process.exit(1); });
