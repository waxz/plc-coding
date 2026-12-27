"use strict";
// The scan page and PLC <-> project, on a copy of a project. The PLC at SCL_TEST_IP is only read:
// the difference is resolved by upload, never by download.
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
  const setting = () => vscode.workspace.getConfiguration("tiaScl").get("project");
  try {
    await vscode.extensions.getExtension("local.tia-scl").activate();
    await vscode.workspace.getConfiguration("tiaScl").update("project", process.env.SCL_TEST_PROJECT, true);
    await run("tiaScl.setTarget", process.env.SCL_TEST_IP, "PLCSIM");
    const scan = await run("tiaScl.scan");
    note(`scan: ${JSON.stringify(scan.devices.map(d => [d.name, d.ip]))}`);
    assert.ok(scan.devices.some(d => d.ip === process.env.SCL_TEST_IP));
    await run("tiaScl.pull");
    let report = await run("tiaScl.comparePlc");
    note(`plc before: ${JSON.stringify(report)}`);
    assert.deepStrictEqual([report.error, report.differences.length], [null, 0]);

    // a change that reaches the project but not the PLC
    const main = vscode.Uri.joinPath(vscode.workspace.workspaceFolders[0].uri, "tia-source/PLC_1/blocks/Main.scl");
    const text = Buffer.from(await vscode.workspace.fs.readFile(main)).toString("utf8");
    const changed = text.replace("END_ORGANIZATION_BLOCK", '\t"Lamp" := "Lamp"; // resolve test\nEND_ORGANIZATION_BLOCK');
    assert.notStrictEqual(changed, text);
    await vscode.workspace.fs.writeFile(main, Buffer.from(changed));
    assert.ok((await run("tiaScl.push")).saved);
    report = await run("tiaScl.comparePlc");
    note(`plc after push: ${JSON.stringify(report)}`);
    assert.ok(report.differences.length);

    await run("tiaScl.resolvePlc", report, "upload");
    note(`project now: ${setting()}`);
    assert.notStrictEqual(setting(), process.env.SCL_TEST_PROJECT);
    report = await run("tiaScl.comparePlc");
    note(`plc after upload: ${JSON.stringify(report)}`);
    const files = await run("tiaScl.compare");
    note("files: " + files.rows.map(r => `${r.name}=${r.status}/${r.plc}`).join(" "));
    await run("tiaScl.release");
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
