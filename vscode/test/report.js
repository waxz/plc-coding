"use strict";
// The result page, through a compile and a push on a copy of a project. No PLC is touched.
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
  const tabs = () => vscode.window.tabGroups.all.flatMap(g => g.tabs.map(t => t.label));
  try {
    await vscode.extensions.getExtension("local.tia-scl").activate();
    await vscode.workspace.getConfiguration("tiaScl").update("project", process.env.SCL_TEST_PROJECT, true);
    await run("tiaScl.pull");
    const built = await run("tiaScl.compileProject");
    note(`compile: ${built.errors}/${built.warnings} ${JSON.stringify(built.findings.map(f => f.message))}`);
    assert.ok(tabs().includes("TIA Result"), tabs().join());
    const main = vscode.Uri.joinPath(vscode.workspace.workspaceFolders[0].uri, "tia-source/PLC_1/blocks/Main.scl");
    const text = Buffer.from(await vscode.workspace.fs.readFile(main)).toString("utf8");
    await vscode.workspace.fs.writeFile(main, Buffer.from(text.replace("END_ORGANIZATION_BLOCK", '\t"Lamp" := "Lamp";\nEND_ORGANIZATION_BLOCK')));
    const pushed = await run("tiaScl.push");
    note(`push: saved ${pushed.saved}, ${pushed.messages?.length} lines from TIA`);
    assert.ok(pushed.saved && pushed.messages.length);
    await run("tiaScl.release");
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
