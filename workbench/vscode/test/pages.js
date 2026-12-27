"use strict";
// Opening the viewer at its pages. Does not touch a PLC. SCL_TEST_PROJECT, SCL_TEST_REPORT.
const vscode = require("vscode");
const assert = require("assert");
const fs = require("fs");

exports.run = async function () {
  const note = text => fs.appendFileSync(process.env.SCL_TEST_REPORT, text + "\n");
  try {
    await vscode.extensions.getExtension("local.tia-scl").activate();
    await vscode.workspace.getConfiguration("tiaScl").update("project", process.env.SCL_TEST_PROJECT, true);
    for (const command of ["openTags", "openWatch", "openTrends", "openViewer"]) {
      const url = await vscode.commands.executeCommand(`tiaScl.${command}`);
      assert.match(String(url), /^http:\/\/127\.0\.0\.1:\d+\/$/, `${command}: ${JSON.stringify(url)}`);
      note(`${command}: ${url}`);
    }
    const tabs = vscode.window.tabGroups.all.flatMap(g => g.tabs).filter(t => t.label === "TIA Project");
    assert.strictEqual(tabs.length, 1, "one viewer tab for all pages");
    // the side bar tree, and the button beside a scanned device (it passes the row, not the device)
    await vscode.commands.executeCommand("tiaScl.main.focus");
    const used = await vscode.commands.executeCommand("tiaScl.useDevice", { device: { ip: "192.168.10.20", name: "plc" } });
    assert.ok(!used?.failed, used?.failed);
    note("side bar and Use button work");
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
