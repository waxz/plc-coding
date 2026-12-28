"use strict";
// Pull and push against a COPY of a TIA project (push saves it). Runs inside the editor on an empty folder:
//   SCL_TEST_PROJECT=<copy.ap21> SCL_TEST_REPORT=<file>
//   <editor> --extensionDevelopmentPath=<vscode> --extensionTestsPath=<vscode>/test/sync.js <empty folder>
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const assert = require("assert");

exports.run = async function () {
  const report = [], note = text => report.push(text);
  const run = name => vscode.commands.executeCommand(name);
  try {
    const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
    await vscode.workspace.getConfiguration("tiaScl").update("project", process.env.SCL_TEST_PROJECT, vscode.ConfigurationTarget.Global);

    let result = await run("tiaScl.pull");
    note(`first pull: ${JSON.stringify(result)}`);
    assert.ok(result.added.length);
    result = await run("tiaScl.pull");
    note(`second pull: ${JSON.stringify(result)}`);
    assert.deepStrictEqual([result.added, result.updated, result.kept, result.conflicts], [[], [], [], []]);

    const file = result && fs.readdirSync(path.join(root, "tia-source"), { recursive: true }).map(String)
      .find(n => n.endsWith("Wave.scl"));
    const full = path.join(root, "tia-source", file);
    const original = fs.readFileSync(full, "utf8");

    fs.writeFileSync(full, original.replace("BEGIN\n", "BEGIN\n\t#nothing := 1;\n"));
    result = await run("tiaScl.push");
    note(`push with a mistake: ${JSON.stringify(result)}`);
    assert.ok(result.errors && !result.saved);

    fs.writeFileSync(full, original.replace("BEGIN\n", "BEGIN\n\t// pushed by the test\n"));
    result = await run("tiaScl.push");
    note(`good push: ${JSON.stringify(result)}`);
    assert.ok(result.saved);
    assert.ok(fs.readFileSync(full, "utf8").includes("pushed by the test"));

    result = await run("tiaScl.pull");
    note(`pull after push: ${JSON.stringify(result)}`);
    assert.deepStrictEqual([result.added, result.updated, result.kept, result.conflicts], [[], [], [], []]);
    // a file elsewhere in the folder goes through the TIA source
    const other = path.join(root, "extra.scl");
    fs.writeFileSync(other, 'FUNCTION "Extra" : Void\nBEGIN\n\t;\nEND_FUNCTION\n');
    result = await vscode.commands.executeCommand("tiaScl.stage", vscode.Uri.file(other));
    note(`stage: ${JSON.stringify(result)}`);
    assert.strictEqual(result.staged.length, 1);
    result = await vscode.commands.executeCommand("tiaScl.pushNow", vscode.Uri.file(result.staged[0]));
    note(`push of the new block: ${JSON.stringify(result)}`);
    assert.ok(result.saved);

    // a library entry pushes directly
    const library = path.join(process.env.SCL_TEST_LIBRARY, "tcp");
    result = await vscode.commands.executeCommand("tiaScl.pushNow", vscode.Uri.file(library));
    note(`push of the TCP library: ${JSON.stringify(result)}`);
    assert.ok(result.saved);

    const url = await run("tiaScl.openViewer");
    note(`viewer: ${url}`);
    const state = async () => (await fetch(new URL("api/project", url))).json();
    let loaded = await state();
    for (let i = 0; i < 120 && loaded.state === "loading"; i++) { await new Promise(r => setTimeout(r, 1000)); loaded = await state(); }
    note(`viewer project: ${loaded.state} ${loaded.message || ""}`);
    assert.strictEqual(loaded.state, "ready");
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  } finally {
    if (process.env.SCL_TEST_REPORT) fs.writeFileSync(process.env.SCL_TEST_REPORT, report.join("\n"));
  }
};
