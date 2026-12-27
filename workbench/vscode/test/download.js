"use strict";
// CHANGES THE PLC: downloads SCL_TEST_PROJECT to the PLCSIM instance at SCL_TEST_IP, then stops,
// starts and restarts it. Simulator only.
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
    const state = async () => (await run("tiaScl.plcState"))[0].state;

    const result = await run("tiaScl.download", "hardware");
    note(`download: ${result.state}, ${result.errors} error(s), ${result.warnings} warning(s), ${JSON.stringify(result.notes)}`);
    assert.strictEqual(result.errors, 0);
    note(`after download: ${await state()}`);
    for (const [command, expected] of [["plcStop", "Stop"], ["plcStart", "Run"], ["plcStop", "Stop"], ["plcRestart", "Run"]]) {
      await run(`tiaScl.${command}`);
      await new Promise(r => setTimeout(r, 2000));
      const now = await state();
      note(`${command}: ${now}`);
      assert.strictEqual(now, expected);
    }
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
