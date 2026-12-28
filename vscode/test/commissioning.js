// commissioning.js: which PLC a folder's tia-project.json means. node vscode/test/commissioning.js
"use strict";
const assert = require("assert"), fs = require("fs"), os = require("os"), path = require("path");
const commissioning = require("../commissioning");

const folder = fs.mkdtempSync(path.join(os.tmpdir(), "tia-"));
const write = config => fs.writeFileSync(path.join(folder, "tia-project.json"), JSON.stringify(config));
try {
  assert.strictEqual(commissioning.plc(folder, ""), null);
  write({ plc: { name: "PLC_1" }, commissioning: "commissioning/PLC_1.json" });
  assert.deepStrictEqual(commissioning.plc(folder, ""),
    { name: "PLC_1", sources: "tia-source", commissioning: "commissioning/PLC_1.json" });
  assert(commissioning.remember(folder, "ip", "192.168.0.1"));
  assert.strictEqual(commissioning.target(folder).ip, "192.168.0.1");
  write({ plcs: [{ name: "PLC_1", commissioning: "commissioning/PLC_1.json" }, { name: "PLC_2" }] });
  assert.strictEqual(commissioning.plc(folder, ""), null);  // none named: none is picked
  assert.strictEqual(commissioning.plc(folder, "PLC_2").commissioning, "commissioning/PLC_2.json");
  assert.strictEqual(commissioning.remember(folder, "ip", "10.0.0.1"), false);
  console.log("commissioning: PASSED");
} finally {
  fs.rmSync(folder, { recursive: true, force: true });
}
