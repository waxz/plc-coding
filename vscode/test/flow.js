"use strict";
// One flow: a block is edited in its file and pushed, while the viewer is open; then pulled again.
// A COPY of a project: SCL_TEST_PROJECT, SCL_TEST_REPORT. Saves the project; no PLC.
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
    const url = await run("tiaScl.openViewer");  // starts loading the project with TIA
    // while it loads: the block's file is asked for, which pulls, and TIA must wait for TIA
    const file = await run("tiaScl.editBlock", "Main", false);
    note(`edit in VS Code: ${file}`);
    assert.ok(file && file.endsWith("Main.scl"));
    const document = vscode.window.activeTextEditor.document;
    const edit = new vscode.WorkspaceEdit();
    edit.insert(document.uri, new vscode.Position(document.lineCount, 0), "\n");
    edit.insert(document.uri, new vscode.Position(document.getText().split("\n").findIndex(l => l.startsWith("BEGIN")) + 1, 0), "\t// flow test\n");
    await vscode.workspace.applyEdit(edit);
    await document.save();
    const pushed = await run("tiaScl.push");
    note(`push: saved ${pushed.saved}, errors ${pushed.errors}`);
    assert.ok(pushed.saved);
    const pulled = await run("tiaScl.pull");  // the viewer is reloading the project now
    note(`pull: updated ${pulled.updated}, conflicts ${pulled.conflicts}, gone ${pulled.gone}`);
    assert.strictEqual(pulled.conflicts.length, 0);
    let state;
    for (let i = 0; i < 300; i++) {
      state = await (await fetch(new URL("api/project", url))).json();
      if (state.state !== "loading") break;
      await new Promise(r => setTimeout(r, 1000));
    }
    note(`viewer: ${state.state} ${state.message || ""}`);
    assert.strictEqual(state.state, "ready");
    // one TIA Portal served all of that; a second pull reuses it, release closes it
    let since = Date.now();
    await run("tiaScl.pull");
    note(`pull with TIA Portal running: ${((Date.now() - since) / 1000).toFixed(1)} s`);
    const held = async () => (await (await fetch(new URL("api/session", url))).json()).held;
    assert.ok(await held(), "the session holds the project");
    // compare: identical after the pull, then one local edit shows as changed here
    let compared = await run("tiaScl.compare");
    note("compare: " + compared.rows.map(r => `${r.name}=${r.status}`).join(" "));
    assert.ok(compared.rows.every(r => r.status === "same" || r.status === "skipped"), "identical after a pull");
    const main = vscode.Uri.joinPath(vscode.workspace.workspaceFolders[0].uri, "tia-source/PLC_1/blocks/Main.scl");
    const before = await vscode.workspace.fs.readFile(main);
    await vscode.workspace.fs.writeFile(main, Buffer.concat([before, Buffer.from("// edited\n")]));
    compared = await run("tiaScl.compare");
    assert.strictEqual(compared.rows.find(r => r.name === "Main").status, "here");
    await vscode.workspace.fs.writeFile(main, before);
    note("compare: a local edit shows as changed here");
    await run("tiaScl.release");
    assert.strictEqual(await held(), null);
    since = Date.now();
    await run("tiaScl.pull");
    note(`pull after release: ${((Date.now() - since) / 1000).toFixed(1)} s`);
    await run("tiaScl.release");
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
