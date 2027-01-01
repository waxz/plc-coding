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
  const { SoftPlc } = require("../softplc"), refresh = SoftPlc.prototype.refresh;
  let soft;  // the extension's own
  SoftPlc.prototype.refresh = function () { soft = this; return refresh.call(this); };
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
    // a fault: the row, the page and the line of the simulation and of a test
    fs.writeFileSync(main, 'ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\nBEGIN\n  "D".i := 11;\n  IF "D".go THEN\n    "D".i := "Nowhere";\n  END_IF;\nEND_ORGANIZATION_BLOCK\n');
    const all = () => [...soft.exceptions.values()].filter(e => /Nowhere/.test(e.message));
    await run("tiaScl.softplcTest", vscode.Uri.file(script));
    assert.deepStrictEqual(all().map(e => [e.block, e.line, e.stop, e.scripts.length, path.basename(e.file)]), [["Main", 5, true, 1, "Main.scl"]], JSON.stringify(all()));
    await run("tiaScl.softplcRestart");  // what is loaded is still the old program
    await wait(() => [...soft.runs.values()][0]?.state === "run", "the old program runs");
    assert.strictEqual(all().length, 1);
    await run("tiaScl.softplcUpdate");
    await wait(() => all().length === 2, () => `the simulation's fault; now: ${JSON.stringify([...soft.exceptions.values()])}`);
    const live = all().find(e => !e.scripts);
    assert.deepStrictEqual([live.line, live.stop, live.file.toLowerCase(), live.source.lines[live.line - live.source.first].trim()], [5, true, main.toLowerCase(), '"D".i := "Nowhere";']);
    await wait(() => [...soft.runs.values()][0]?.state === "stop", "STOP");
    const { exceptions, instances } = await soft.parts();
    assert.ok(/^STOP in Main line 5: "Nowhere" is not in the program$|Python.*STOP in Main line 5/.test(instances[0].description), instances[0].description);
    assert.strictEqual(exceptions[0].label, "Main line 5");
    await run("tiaScl.softplcExceptions", exceptions[0].command.arguments[0]);
    await wait(() => vscode.window.tabGroups.all.some(g => g.tabs.some(t => t.label === "Exceptions")), "the page");
    await run("tiaScl.softplcShowException", exceptions[0]);
    assert.strictEqual(vscode.window.activeTextEditor.selection.active.line, 4);
    await run("tiaScl.softplcClearExceptions");
    assert.strictEqual(soft.exceptions.size, 0);
    note("exceptions: listed, shown, opened");
    await vscode.workspace.getConfiguration("tiaScl").update("softplcPort", undefined, vscode.ConfigurationTarget.Global);
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
