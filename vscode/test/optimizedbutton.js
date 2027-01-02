"use strict";
// A data block's row in the side bar, whose menu switches its optimized access: which entry it has, what it asks, and what it changes.
//   code --extensionDevelopmentPath=<vscode> --extensionTestsPath=<vscode>/test/optimizedbutton.js <empty folder>
const vscode = require("vscode"), assert = require("assert"), fs = require("fs"), path = require("path");

exports.run = async function () {
  const note = text => fs.appendFileSync(process.env.SCL_TEST_REPORT, text + "\n");
  const root = vscode.workspace.workspaceFolders[0].uri.fsPath, warn = vscode.window.showWarningMessage, info = vscode.window.showInformationMessage;
  try {
    fs.cpSync(path.join(__dirname, "..", "..", "examples", "communication"), root, { recursive: true, filter: f => !path.basename(f).startsWith(".") });
    for (const name of ["Partner.db", "ActiveTcp.scl", "ActiveTcp_DB.db"].map(n => path.join(root, "src", n))) fs.writeFileSync(name, fs.readFileSync(name, "utf8").replace("'FALSE'", "'TRUE'"));
    await vscode.extensions.getExtension("local.tia-scl").activate();
    const file = name => vscode.Uri.file(path.join(root, "src", name)), text = name => fs.readFileSync(file(name).fsPath, "utf8");
    const { Files } = require("../views"), rows = new Files("source", () => root, /./);
    const row = name => { const node = { path: file(name).fsPath }; const item = rows.getTreeItem(node); return { node, value: item.contextValue, looks: `${item.description}, ${item.iconPath?.color?.id}` }; };
    const menu = require("../package.json").contributes.menus["view/item/context"];
    // the entries a row shows, as the editor picks them from package.json
    const shown = name => menu.filter(m => { const wanted = /viewItem =~ \/(.+)\/$/.exec(m.when); return wanted && new RegExp(wanted[1]).test(row(name).value); }).map(m => m.command);
    const asked = [], told = [];
    let yes = false;
    vscode.window.showWarningMessage = async (said, options, ...buttons) => { asked.push(`${said} ${options?.detail}`); return yes ? buttons[0] : undefined; };
    vscode.window.showInformationMessage = async said => { told.push(said); };
    const press = async (name, way) => {
      assert.deepStrictEqual(shown(name).filter(c => /optimized/.test(c)), [`tiaScl.optimized${way}`]);
      const done = await vscode.commands.executeCommand(`tiaScl.optimized${way}`, row(name).node);
      assert.ok(!done?.failed, done?.failed);
    };
    const before = text("Partner.db");
    assert.deepStrictEqual(["Partner.db", "SourceVersion.db", "ActiveTcp.scl"].map(name => row(name).looks),
      ["DB · optimized, charts.green", "DB · not optimized, charts.purple", "FB · SCL, undefined"]);
    await press("Partner.db", "Off");
    assert.strictEqual(text("Partner.db"), before);  // dismissed
    yes = true;
    await press("Partner.db", "Off");
    assert.strictEqual(text("Partner.db"), before.replace("'TRUE'", "'FALSE'"));
    note(`asked: ${asked[1].replace(/\n+/g, " | ")}`);
    await press("ActiveTcp_DB.db", "Off");
    assert.ok(/'FALSE'/.test(text("ActiveTcp_DB.db")) && /'FALSE'/.test(text("ActiveTcp.scl")), "both");
    note(`told: ${told[1]}`);
    assert.deepStrictEqual(shown("Main.scl").filter(c => /optimized/.test(c)), []);
    for (const name of ["Partner.db", "ActiveTcp.scl"]) for (const kept of ["renameSource", "deleteSource", "pushNow"]) assert.ok(shown(name).includes(`tiaScl.${kept}`), `${name}: ${kept}`);
    assert.ok(shown("ActiveTcp.scl").includes("tiaScl.monitorBlock"));
    // nothing in the editor itself
    await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(file("Partner.db")));
    assert.ok(!(await vscode.commands.executeCommand("vscode.executeCodeLensProvider", file("Partner.db"), 10)).some(l => /ptimized/.test(l.command?.title)));
    await press("Partner.db", "On");
    assert.strictEqual(text("Partner.db"), before);  // back as it was, byte for byte
    note("optimizedbutton: PASSED");
  } catch (error) { note(`FAILED ${error.stack}`); throw error; } finally {
    vscode.window.showWarningMessage = warn;
    vscode.window.showInformationMessage = info;
  }
};
