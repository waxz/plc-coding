"use strict";
// The Verify stage in a real editor: a good project passes, a changed file makes the result old, a wrong one fails
// before any test runs, and every stage of the side bar gives its rows. Run like sanitizer.js.
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const vscode = require("vscode");
const { stages, Results } = require("../workflow");

async function check() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "workflow-"));
  try {
    const write = (name, text) => { fs.mkdirSync(path.dirname(path.join(root, name)), { recursive: true }); fs.writeFileSync(path.join(root, name), text); };
    const main = line => `ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\nVAR_TEMP\n    n : Int;\nEND_VAR\nBEGIN\n    ${line}\nEND_ORGANIZATION_BLOCK\n`;
    write("src/Main.scl", main("#n := 1;"));
    write("tests/run.txt", "wait 0.1\n");
    await vscode.extensions.all.find(e => e.packageJSON.name && e.packageJSON.contributes?.commands?.some(c => c.command === "tiaScl.verify")).activate();
    const run = (name, ...args) => vscode.commands.executeCommand(name, ...args);
    await run("tiaScl.setFolder", root);
    const good = await run("tiaScl.verify");
    assert.ok(good.ok, JSON.stringify(good));
    assert.strictEqual(good.tests.passed, 1);
    write("src/Main.scl", main("#nn := 1;"));
    const bad = await run("tiaScl.verify");
    assert.ok(!bad.ok && bad.check.errors && !bad.tests, JSON.stringify(bad));

    const results = new Results();
    results.set("check", true, "0 errors", Date.now() - 60000);
    assert.strictEqual(results.mark("check"), "ok");
    results.touched(path.join(root, ".softplc", "files", "Main.scl"));  // a copy, not a source
    assert.strictEqual(results.mark("check"), "ok");
    results.touched(path.join(root, "src", "Main.scl"));
    assert.strictEqual(results.mark("check"), "old");

    const part = rows => ({ getChildren: () => rows || [], getTreeItem: x => x });
    const made = stages({ license: { needed: false }, results, tree: { ...part(), monitor: () => ({ label: "Monitor" }) }, files: part(), loose: part(), library: part(), projects: part(),
      soft: { ...part(), parts: async () => ({ tests: [], instances: [], exceptions: [], running: 0, profile: "" }) },
      link: { ...part(), state: { connected: false, token: "missing" } }, plcStatus: part(), connection: { ...part(), parts: () => [[], 0] },
      chain: { waiting: 2 }, bridgeUrl: () => "http://bridge", projectFile: () => "C:\\p\\p.ap21", target: () => "" });
    assert.deepStrictEqual(made.map(s => s.id), ["user", "project", "verify", "tia", "plc"]);
    for (const stage of made) for (const row of await stage.provider.getChildren()) assert.ok(row.label, stage.id);
    assert.strictEqual(made[2].provider.summary().mark, "old");
    assert.strictEqual(made[3].provider.summary().text, "enter the token");
    const names = new Set(await vscode.commands.getCommands(true));
    for (const { command } of require("../package.json").contributes.commands) assert.ok(names.has(command), `${command} is not registered`);
    return "PASSED";
  } finally { fs.rmSync(root, { recursive: true, force: true }); }
}

exports.run = async () => {
  let said;
  try { said = await check(); } catch (error) { said = `FAILED: ${error.stack}`; }
  if (process.env.SCL_TEST_REPORT) fs.writeFileSync(process.env.SCL_TEST_REPORT, said);
  if (said !== "PASSED") throw new Error(said);
};
