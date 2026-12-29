"use strict";
// The sanitizer and the profiler in the editor. The workspace is made by this test: no TIA, no PLC.
//   code --extensionDevelopmentPath=<vscode> --extensionTestsPath=<vscode>/test/sanitizer.js <empty folder>
const vscode = require("vscode");
const assert = require("assert");
const fs = require("fs");
const path = require("path");

const wait = async (ready, what, ms = 25000) => {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 100))) if (ready()) return;
  throw new Error(`timed out waiting for ${typeof what === "function" ? what() : what}`);
};

exports.run = async function () {
  const note = text => fs.appendFileSync(process.env.SCL_TEST_REPORT, text + "\n");
  const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
  const run = async (...args) => {
    const result = await vscode.commands.executeCommand(...args);
    assert.ok(!result?.failed, result?.failed);
    return result;
  };
  try {
    fs.rmSync(path.join(root, ".softplc"), { recursive: true, force: true });  // what an earlier run loaded
    fs.mkdirSync(path.join(root, "tests"), { recursive: true });
    fs.writeFileSync(path.join(root, "D.db"), 'DATA_BLOCK "D"\nVAR\n  n : Int := 300;\n  u : USInt;\n  i : Int;\n  go : Bool;\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n');
    const main = path.join(root, "Main.scl");
    fs.writeFileSync(main, 'ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\nBEGIN\n  "D".i := "D".i MOD 100 + 1;\n  IF "D".go THEN\n    "D".u := "D".n;\n  END_IF;\nEND_ORGANIZATION_BLOCK\n');
    const script = path.join(root, "tests", "go.txt");
    fs.writeFileSync(script, 'set "D".go = TRUE\nwait 0.1\nexpect "D".u == 44\n');
    await vscode.workspace.getConfiguration("tiaScl").update("softplcPort", 14951, vscode.ConfigurationTarget.Global);  // a person's simulations may run on this machine
    await vscode.extensions.getExtension("local.tia-scl").activate();
    await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(main));
    const found = () => vscode.languages.getDiagnostics(vscode.Uri.file(main)).filter(d => d.source === "PLC Proof sanitizer");

    await run("tiaScl.softplcCheck");
    assert.strictEqual(found().length, 0);
    await run("tiaScl.softplcTest", vscode.Uri.file(script));
    assert.strictEqual(found().length, 1);
    assert.strictEqual(found()[0].range.start.line, 4);
    note(`test: ${found()[0].message}`);

    const profiled = await run("tiaScl.softplcProfile", vscode.Uri.file(script));
    assert.strictEqual(profiled.blocks[0].block, "Main");
    assert.ok(profiled.lines.some(l => l.line === 5 && l.count === profiled.cycles));
    note(`profile: ${profiled.cycles} cycles, ${profiled.lines.map(l => `${l.line}:${l.count}`).join(" ")}`);

    await run("tiaScl.softplcTest", vscode.Uri.file(script));  // said by a test and by the running PLC: listed once
    fs.writeFileSync(path.join(root, "D.db"), fs.readFileSync(path.join(root, "D.db"), "utf8").replace("go : Bool;", "go : Bool := TRUE;"));
    await run("tiaScl.softplcStart");
    await wait(() => found().length === 1 && !/ times/.test(found()[0].message), () => `the running PLC's report; now: ${JSON.stringify(vscode.languages.getDiagnostics().flatMap(([file, all]) => all.map(d => `${path.basename(file.fsPath)}: ${d.source}: ${d.message}`)))}`);
    note(`live: ${found()[0].message}`);
    await vscode.workspace.getConfiguration("tiaScl").update("softplcPort", undefined, vscode.ConfigurationTarget.Global);
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
