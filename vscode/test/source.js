"use strict";
// The folder as the source: import a copy of a project, make a new project from the files alone, then
// push a new tag, a new block and its deletion. The PLC at SCL_TEST_IP is only read.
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
  const setting = () => vscode.workspace.getConfiguration("tiaScl").get("project");
  try {
    await vscode.extensions.getExtension("local.tia-scl").activate();
    const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
    const read = name => fs.readFileSync(path.join(root, name), "utf8");
    await vscode.workspace.getConfiguration("tiaScl").update("project", process.env.SCL_TEST_PROJECT, true);
    await run("tiaScl.setTarget", process.env.SCL_TEST_IP, "PLCSIM");

    const imported = await run("tiaScl.importProject", process.env.SCL_TEST_PROJECT);
    note("config: " + read("tia-project.json").replace(/\s+/g, " "));
    note(`import: ${imported.pulled.added.length} added, conflicts ${JSON.stringify(imported.pulled.conflicts)}, skipped ${JSON.stringify(imported.pulled.skipped)}`);
    assert.ok(read(".gitignore").includes(".tia-sync/"));

    const built = await run("tiaScl.buildProject");
    note(`build: ${built.errors} errors, ${built.warnings} warnings, read back: conflicts ${JSON.stringify(built.pulled?.conflicts)} updated ${JSON.stringify(built.pulled?.updated)} gone ${JSON.stringify(built.pulled?.gone)}`);
    note(`errors: ${JSON.stringify(built.findings.filter(f => f.severity === "error").map(f => f.message))}`);
    assert.strictEqual(built.errors, 0);
    assert.deepStrictEqual(built.pulled.conflicts, []);
    assert.ok(setting().includes("tia-project"));
    const plc = await run("tiaScl.comparePlc");
    note(`new project against the PLC: ${plc.error || JSON.stringify(plc.differences.map(d => d.name))}`);

    const tags = "tia-source/PLC_1/tags/IO.xml";
    const xml = read(tags);
    fs.writeFileSync(path.join(root, tags), xml.replace("<Name>Sensor</Name>", "<Name>Sensor2</Name>"));
    const fresh = path.join(root, "tia-source/PLC_1/blocks/Extra.scl");
    fs.writeFileSync(fresh, 'FUNCTION "Extra" : Void\nVERSION : 0.1\nBEGIN\n\t;\nEND_FUNCTION\n');
    let pushed = await run("tiaScl.push");
    note(`push tag + new block: saved ${pushed.saved} ${JSON.stringify(pushed.findings.filter(f => f.severity === "error"))}`);
    assert.ok(pushed.saved);
    let rows = (await run("tiaScl.compare")).rows;
    note("after push: " + rows.filter(r => r.status !== "same").map(r => `${r.name}=${r.status}`).join(" "));
    assert.ok(rows.every(r => r.status === "same"));
    assert.ok(read(tags).includes("Sensor2") && rows.some(r => r.name === "Extra"));

    fs.unlinkSync(fresh);
    rows = (await run("tiaScl.compare")).rows;
    assert.strictEqual(rows.find(r => r.name === "Extra").status, "deleted");
    pushed = await run("tiaScl.push");
    assert.ok(pushed.saved);
    rows = (await run("tiaScl.compare")).rows;
    note("after delete: " + rows.map(r => r.name).join(","));
    assert.ok(!rows.some(r => r.name === "Extra"));
    await run("tiaScl.release");
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
