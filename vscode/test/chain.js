"use strict";
// The chain in the real editor. Reads the PLC at SCL_TEST_IP, never downloads: Deploy is only tried
// against an address where no PLC is, so that it has to stop.
// Should that guard break, it downloads to the address in the project: simulator only.
const vscode = require("vscode");
const assert = require("assert");
const fs = require("fs");

exports.run = async function () {
  const note = text => fs.appendFileSync(process.env.SCL_TEST_REPORT, text + "\n");
  const run = async (...args) => {
    const result = await vscode.commands.executeCommand(...args);
    assert.ok(!result?.failed, result?.failed);
    return result;
  };
  try {
    await vscode.extensions.getExtension("local.tia-scl").activate();
    await vscode.workspace.getConfiguration("tiaScl").update("project", process.env.SCL_TEST_PROJECT, true);
    await run("tiaScl.setTarget", process.env.SCL_TEST_IP, "PLCSIM");
    await run("tiaScl.pull");
    let found = await run("tiaScl.compare");
    note(`plc: ${JSON.stringify(found.plc)}`);
    note("rows: " + found.rows.map(r => `${r.name}=${r.status || "-"}/${r.plc}`).join(" "));
    assert.ok(!found.plc.error, found.plc.error);
    await run("tiaScl.setTarget", "192.168.10.99", "PLCSIM");
    const since = Date.now();
    const deployed = await run("tiaScl.deploy");
    note(`deploy to nobody (${((Date.now() - since) / 1000).toFixed(0)} s): ${JSON.stringify(deployed)}`);
    assert.strictEqual(deployed.deployed, false);
    await run("tiaScl.release");
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
