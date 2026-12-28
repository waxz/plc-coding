"use strict";
// Runs inside VS Code:
//   code --extensionDevelopmentPath=<vscode> --extensionTestsPath=<vscode>/test/run.js <workspace with probe.scl>
// SCL_TEST_PROJECT=<a TIA project> adds the two TIA commands. SCL_TEST_REPORT=<file> gets the result.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const wait = async (ready, what, ms = 20000) => {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 100))) if (ready()) return;
  throw new Error(`timed out waiting for ${what}`);
};

exports.run = async function () {
  const report = [], note = text => report.push(text);
  try {
    const uri = vscode.Uri.file(path.join(vscode.workspace.workspaceFolders[0].uri.fsPath, "probe.scl"));
    const document = await vscode.workspace.openTextDocument(uri);
    await vscode.window.showTextDocument(document);
    assert.strictEqual(document.languageId, "scl");
    const of = source => vscode.languages.getDiagnostics(uri).filter(d => d.source === source);
    await wait(() => of("sclang").length, "live findings");
    note(`live: ${of("sclang").map(d => `${d.range.start.line + 1} ${d.message}`).join(" | ")}`);

    const at = (word, nth = 0) => {
      const lines = document.getText().split("\n"), line = lines.map((l, i) => l.includes(word) ? i : -1).filter(i => i >= 0)[nth];
      return new vscode.Position(line, lines[line].indexOf(word) + 1);
    };
    const [definition] = await vscode.commands.executeCommand("vscode.executeDefinitionProvider", uri, at("#value"));
    assert.strictEqual(definition.range.start.line, at("value : Real").line);
    const hovers = await vscode.commands.executeCommand("vscode.executeHoverProvider", uri, at("#value"));
    assert.ok(hovers.some(h => h.contents.some(c => c.value.includes("value : Real"))));
    const symbols = await vscode.commands.executeCommand("vscode.executeDocumentSymbolProvider", uri);
    assert.deepStrictEqual(symbols[0].children.map(s => s.name), ["flag", "value"]);
    await vscode.commands.executeCommand("workbench.view.extension.tiaScl");
    await vscode.commands.executeCommand("tiaScl.refresh");
    note("definition, hover, outline and side bar view work");

    const project = process.env.SCL_TEST_PROJECT;
    if (project) {
      await vscode.workspace.getConfiguration("tiaScl").update("project", project, vscode.ConfigurationTarget.Global);
      const checked = await vscode.commands.executeCommand("tiaScl.checkFile", uri);
      note(`check: ${JSON.stringify(checked)}`);
      note(`TIA problems: ${of("TIA").map(d => `${d.range.start.line + 1} ${d.message}`).join(" | ")}`);
      const compiled = await vscode.commands.executeCommand("tiaScl.compileProject");
      note(`compile: ${JSON.stringify(compiled)}`);
    }

    const edit = new vscode.WorkspaceEdit();
    const line = document.getText().split("\n").findIndex(l => l.includes("#nothing"));
    edit.delete(uri, new vscode.Range(line, 0, line + 1, 0));
    await vscode.workspace.applyEdit(edit);
    await wait(() => !of("sclang").some(d => d.message.includes("#nothing")), "the finding to go");
    note("live findings follow the edit");
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  } finally {
    if (process.env.SCL_TEST_REPORT) fs.writeFileSync(process.env.SCL_TEST_REPORT, report.join("\n"));
  }
};
