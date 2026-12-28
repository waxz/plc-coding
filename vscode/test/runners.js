"use strict";
// What the Runners view lists for the TIA side. Plain node: node vscode/test/runners.js
const assert = require("assert");
const Module = require("module");
const load = Module._load;
Module._load = function (name, ...rest) { return name === "vscode" ? { TreeItemCollapsibleState: {} } : load.call(this, name, ...rest); };
const { bridged } = require("../runners");

const rows = bridged({
  configured: [{ name: "PLC_1", address: "10.0.0.1" }, { name: "PLC_2", address: "10.0.0.2" }],
  target: "10.0.0.3",
  instances: [{ name: "Sim1", state: "Stop", addresses: ["10.0.0.1"] }],
  states: { "10.0.0.1": { state: "RUN", instance: "Sim1", kind: "plcsim" }, "10.0.0.2": { state: "RUN", kind: "real" } },
  devices: [{ ip: "10.0.0.1", name: "plc1" }, { ip: "10.0.0.9", name: "hmi", type: "HMI" }, { ip: "0.0.0.0", name: "new" }],
});
assert.deepStrictEqual(rows.map(r => [r.name, r.kind, r.state]), [["PLC_1", "plcsim", "RUN"], ["PLC_2", "real", "RUN"],
  ["PLC 10.0.0.3", "?", "?"], ["hmi", "device", ""]]);
assert.strictEqual(rows[0].instance, "Sim1");
assert.strictEqual(bridged({ instances: [{ name: "S", state: "Stop", addresses: [] }] })[0].state, "STOP");
assert.deepStrictEqual(bridged({}), []);
console.log("runners: PASSED");
