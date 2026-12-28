"use strict";
// "Check all files" in the real editor, on a folder with one clash. Needs no TIA.
const assert = require("assert");
const fs = require("fs");
const vscode = require("vscode");

exports.run = async () => {
  const note = line => fs.appendFileSync(process.env.SCL_TEST_REPORT, line + "\n");
  try {
    const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
    for (const [file, name] of [["a.scl", "Motor"], ["b.scl", "MOTOR"]])
      fs.writeFileSync(`${root}/${file}`, `FUNCTION_BLOCK "${name}"\nBEGIN\nEND_FUNCTION_BLOCK\n`);
    await vscode.extensions.all.find(e => e.id.endsWith("tia-scl")).activate();
    const result = await vscode.commands.executeCommand("tiaScl.audit");
    assert.strictEqual(result.files, 2, JSON.stringify(result));
    const shown = vscode.languages.getDiagnostics().flatMap(([, list]) => list).filter(d => d.source === "sclang audit");
    assert.strictEqual(shown.length, 1);
    note(shown[0].message);
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  }
};
