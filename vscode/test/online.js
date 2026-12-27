"use strict";
// Online functions against PLCSIM Advanced and a COPY of a project. Reads the PLC only:
// no download, no start or stop, no write. SCL_TEST_PROJECT, SCL_TEST_IP, SCL_TEST_REPORT.
const vscode = require("vscode");
const assert = require("assert");
const fs = require("fs");
const path = require("path");

exports.run = async function () {
  const note = text => fs.appendFileSync(process.env.SCL_TEST_REPORT, text + "\n");
  const run = async (...args) => {
    const result = await vscode.commands.executeCommand(...args);
    assert.ok(!result?.failed, result?.failed);
    return result;
  };
  try {
    const ip = process.env.SCL_TEST_IP || "192.168.10.20";
    await vscode.extensions.getExtension("local.tia-scl").activate();
    await vscode.workspace.getConfiguration("tiaScl").update("project", process.env.SCL_TEST_PROJECT, true);

    await run("tiaScl.setTarget", ip, "PLCSIM");
    const scan = await run("tiaScl.scan", "PLCSIM");
    note(`scan: ${JSON.stringify(scan.devices.map(d => [d.name, d.ip, d.type]))}`);
    const state = await run("tiaScl.plcState");
    note(`plc: ${JSON.stringify(state)}`);

    for (const command of ["openTags", "openWatch", "openTrends"]) note(`${command}: ${await run(`tiaScl.${command}`)}`);

    const into = path.join(path.dirname(process.env.SCL_TEST_REPORT), "uploaded");
    const upload = await vscode.commands.executeCommand("tiaScl.upload", vscode.Uri.file(into));
    note(`upload: ${JSON.stringify(upload).slice(0, 900)}`);
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
