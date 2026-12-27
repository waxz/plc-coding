"use strict";
// CHANGES THE PLC: a full Deploy of SCL_TEST_PROJECT to the PLCSIM instance at SCL_TEST_IP. Simulator only.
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
  const summary = found => `plc differences ${found.plc.differences}; ` +
    found.rows.filter(r => r.status !== "same" || r.plc !== "same").map(r => `${r.name}=${r.status}/${r.plc}`).join(" ");
  try {
    await vscode.extensions.getExtension("local.tia-scl").activate();
    await vscode.workspace.getConfiguration("tiaScl").update("project", process.env.SCL_TEST_PROJECT, true);
    await run("tiaScl.setTarget", process.env.SCL_TEST_IP, "PLCSIM");
    await run("tiaScl.pull");
    const main = vscode.Uri.joinPath(vscode.workspace.workspaceFolders[0].uri, "tia-source/PLC_1/blocks/Main.scl");
    const text = Buffer.from(await vscode.workspace.fs.readFile(main)).toString("utf8");
    const changed = text.replace("END_ORGANIZATION_BLOCK", '\t"Lamp" := "Lamp"; // deploy test\nEND_ORGANIZATION_BLOCK');
    assert.notStrictEqual(changed, text);
    await vscode.workspace.fs.writeFile(main, Buffer.from(changed));
    note("before: " + summary(await run("tiaScl.compare")));
    let since = Date.now();
    const first = await run("tiaScl.deploy");
    note(`deploy (${((Date.now() - since) / 1000).toFixed(0)} s): ${JSON.stringify(first)}`);
    assert.strictEqual(first.deployed, true);
    assert.notStrictEqual(first.downloaded, false);
    note("after: " + summary(await run("tiaScl.compare")));
    note(`cpu: ${(await run("tiaScl.plcState"))[0].state}`);
    since = Date.now();
    const again = await run("tiaScl.deploy");
    note(`deploy again (${((Date.now() - since) / 1000).toFixed(0)} s): ${JSON.stringify(again)}`);
    assert.deepStrictEqual(again, { deployed: true, downloaded: false });
    await run("tiaScl.release");
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
