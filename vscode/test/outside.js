"use strict";
// A file of another project, open in a tab beside the folder's own: go to definition finds that project's blocks, and
// monitoring it asks to switch the side bar to that project before anything is read.
//   code --extensionDevelopmentPath=<vscode> --extensionTestsPath=<vscode>/test/outside.js <empty folder>
const vscode = require("vscode");
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");

const wait = async (ready, what, ms = 60000) => {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 100))) { const got = await ready(); if (got) return got; }
  throw new Error(`timed out waiting for ${what()}`);
};

exports.run = async function () {
  const note = text => fs.appendFileSync(process.env.SCL_TEST_REPORT, text + "\n");
  const root = vscode.workspace.workspaceFolders[0].uri.fsPath, other = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "outside-")), "other");
  const items = [], make = vscode.window.createStatusBarItem, warn = vscode.window.showWarningMessage;
  vscode.window.createStatusBarItem = (...args) => { const item = make.apply(vscode.window, args); items.push(item); return item; };
  const bar = () => items.find(i => i.command === "tiaScl.monitorSource")?.text || "";
  try {
    for (const [where, block] of [[root, "Mine"], [other, "Theirs"]]) {  // both have a PLC_1
      fs.mkdirSync(path.join(where, "src"), { recursive: true });
      fs.writeFileSync(path.join(where, "plc-project.json"), JSON.stringify({ version: 1, sourceFolder: ".", plcs: [{ name: "PLC_1", folder: "src" }] }));
      fs.writeFileSync(path.join(where, "src", `${block}.db`), `DATA_BLOCK "${block}"\nVAR\n  run : Bool := TRUE;\n  n : Int;\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n`);
      fs.writeFileSync(path.join(where, "src", "Main.scl"), `ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := 'TRUE' }\nBEGIN\n  IF "${block}".run THEN\n    "${block}".n := 7;\n  END_IF;\nEND_ORGANIZATION_BLOCK\n`);
    }
    await vscode.workspace.getConfiguration("tiaScl").update("softplcPort", 14971, vscode.ConfigurationTarget.Global);
    await vscode.extensions.getExtension("local.tia-scl").activate();
    const main = vscode.Uri.file(path.join(other, "src", "Main.scl"));
    await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(main));
    const found = await wait(async () => (await vscode.commands.executeCommand("vscode.executeDefinitionProvider", main, new vscode.Position(2, 8)))?.[0], () => "the definition");
    assert.strictEqual(path.basename((found.uri || found.targetUri).fsPath), "Theirs.db");
    note("definition: found in its own project");

    const asked = [];
    let answer;
    vscode.window.showWarningMessage = async (text, ...buttons) => { asked.push(text); return answer && buttons.find(b => b === answer); };
    await vscode.commands.executeCommand("tiaScl.toggleOnline", main);
    assert.match(asked.join(), /Main\.scl belongs to the project "other"/);
    assert.ok(!/Monitoring|disconnect/.test(bar()), bar());  // dismissed: nothing is read
    note(`asked: ${asked[0]}`);
    answer = 'Work on "other"';
    await vscode.commands.executeCommand("tiaScl.toggleOnline", main);
    const started = await vscode.commands.executeCommand("tiaScl.softplcStart");
    assert.ok(!started?.failed, started?.failed);
    await wait(async () => {
      if (/Monitoring .*simulation/.test(bar())) return true;
      if (!bar()) await vscode.commands.executeCommand("tiaScl.toggleOnline", main);
    }, () => `its simulation: ${bar()}; asked ${asked.length} times`);
    assert.strictEqual(asked.length, 2);  // once it is switched, no more
    note(`monitor: ${bar()}`);
    note("outside: PASSED");
  } catch (error) { note(`FAILED ${error.stack}`); throw error; } finally {
    vscode.window.showWarningMessage = warn;
    await vscode.commands.executeCommand("tiaScl.softplcOff", { plc: "PLC_1" });
    vscode.window.createStatusBarItem = make;
  }
};
