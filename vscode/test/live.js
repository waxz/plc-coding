"use strict";
// Changes take effect at once: a data type, a block and a tag made, typed or deleted show in the other open editors,
// in completion and in an open tag table, with nothing saved again or opened anew.
//   SCL_TEST_REPORT=<file> code --extensionDevelopmentPath=<repo>/vscode --extensionTestsPath=<this file> <an empty folder>
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vscode = require("vscode");

const until = async (what, ready, ms = 15000) => {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 50))) { const got = await ready(); if (got) return got; }
  throw new Error(`timed out: ${what}${until.said ? `: ${until.said()}` : ""}`);
};

exports.run = async function () {
  const report = [];
  try {
    const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
    for (const name of fs.readdirSync(root)) if (/^(blocks|types|tags)$/.test(name)) fs.rmSync(path.join(root, name), { recursive: true });
    const file = name => path.join(root, name);
    const write = (name, text) => { fs.mkdirSync(path.dirname(file(name)), { recursive: true }); fs.writeFileSync(file(name), text); };
    const tags = type => `<?xml version="1.0" encoding="utf-8"?>\n<Document>\n<SW.Tags.PlcTagTable ID="0"><AttributeList><Name>IO</Name></AttributeList><ObjectList>` +
      `<SW.Tags.PlcTag ID="1" CompositionName="Tags"><AttributeList><DataTypeName>${type}</DataTypeName><LogicalAddress>%M100.0</LogicalAddress><Name>Drive</Name></AttributeList></SW.Tags.PlcTag></ObjectList></SW.Tags.PlcTagTable></Document>`;
    const udt = `TYPE "States"\nVERSION : 0.1\n   STRUCT\n      enable : Bool;\n      speed : Real;\n   END_STRUCT;\nEND_TYPE\n`;
    write("tags/IO.xml", tags("States"));
    write("blocks/Use.scl", `FUNCTION "Use" : Bool\nVAR_TEMP\n    s : "States";\nEND_VAR\nBEGIN\n    #s := "Drive";\n    #Use := #s.enable;\n    "Later"();\nEND_FUNCTION\n`);

    let hear;
    const posted = [], make = vscode.window.createWebviewPanel;
    vscode.window.createWebviewPanel = (...args) => {
      const panel = make.apply(vscode.window, args), web = panel.webview, post = web.postMessage.bind(web);
      if (args[0] === "tiaScl.tagTable") web.postMessage = m => { posted.push(m); return post(m); };
      if (args[0] === "tiaScl.tagTable") { const on = web.onDidReceiveMessage.bind(web); web.onDidReceiveMessage = fn => { hear = fn; return on(fn); }; }
      return panel;
    };
    const use = await vscode.workspace.openTextDocument(file("blocks/Use.scl"));
    await vscode.window.showTextDocument(use);
    const said = () => vscode.languages.getDiagnostics(use.uri).map(d => d.message);
    until.said = () => said().join("; ");
    await until("the missing type and block are said", () => said().some(m => /States/.test(m)) && said().some(m => /Later/.test(m)));
    await vscode.commands.executeCommand("tiaScl.editTagTable", vscode.Uri.file(file("tags/IO.xml")));
    const timed = async (what, ready) => { const from = Date.now(); await until(what, ready); report.push(`${what}: ${Date.now() - from} ms`); };
    const offered = () => [...posted].reverse().find(m => m.udts)?.udts.map(u => `${u.name} ${u.members.map(m => m.name)}`).join() || "";

    write("types/States.udt", udt);  // by another program
    await timed("a new data type reaches the block", () => !said().some(m => /States|member/.test(m)));
    await timed("and the open tag table", () => offered() === "States enable,speed");
    write("blocks/Later.scl", `FUNCTION "Later" : Void\nBEGIN\nEND_FUNCTION\n`);
    await timed("a new block reaches its caller", () => !said().length);

    const type = await vscode.workspace.openTextDocument(file("types/States.udt"));  // typed, never saved
    const edit = async (from, to) => {
      const at = type.getText().indexOf(from), change = new vscode.WorkspaceEdit();
      change.replace(type.uri, new vscode.Range(type.positionAt(at), type.positionAt(at + from.length)), to);
      assert.ok(await vscode.workspace.applyEdit(change));
    };
    await edit("enable", "running");
    await timed("a member renamed and not saved reaches the block", () => said().some(m => /no member enable/.test(m)));
    await timed("and the tag table", () => offered() === "States running,speed");
    assert.ok(type.isDirty);
    const at = use.positionAt(use.getText().indexOf("#s.enable") + 3);
    const list = await vscode.commands.executeCommand("vscode.executeCompletionItemProvider", use.uri, at, ".");
    assert.ok(list.items.some(i => (i.label.label || i.label) === "running"), "completion has the new member");
    await edit("running", "enable");
    await timed("and back", () => !said().length);

    fs.rmSync(file("blocks/Later.scl"));
    await timed("a deleted block is missed", () => said().some(m => /Later/.test(m)));
    write("tags/IO.xml", tags("Bool").replace("Drive", "Other"));
    await timed("a tag table written by a pull reaches the block", () => said().some(m => /Drive/.test(m)));
    await timed("and its open page", () => posted.some(m => m.disk?.rows[0].name === "Other"));
    fs.rmSync(file("types"), { recursive: true });
    await timed("a deleted folder takes its data type away", () => said().some(m => /States/.test(m)));

    // the default tag table can be neither deleted nor renamed
    const standard = vscode.Uri.file(file("tags/Default tag table.xml")), text = tags("Bool").replace("<Name>IO<", "<Name>Default tag table<").replace("Drive", "Kept");
    write("tags/Default tag table.xml", text);
    const change = async how => { const e = new vscode.WorkspaceEdit(); how(e); await vscode.workspace.applyEdit(e); };
    const there = () => fs.existsSync(standard.fsPath) && fs.readFileSync(standard.fsPath, "utf8") === text;
    await change(e => e.deleteFile(standard));
    await timed("the default tag table is back after a delete", there);
    await change(e => e.renameFile(standard, vscode.Uri.file(file("tags/Mine.xml"))));
    await timed("and has its name back after a rename", () => there() && !fs.existsSync(file("tags/Mine.xml")));
    await change(e => e.deleteFile(vscode.Uri.file(file("tags")), { recursive: true }));
    await timed("and is back when the tags folder is deleted", there);

    // a tag of a PLC data type in %M becomes a data block
    write("types/States.udt", udt);
    write("tags/IO.xml", tags("&quot;States&quot;"));
    await hear({ toBlock: "Drive", name: "IO", rows: [{ name: "Drive", type: '"States"', address: "%M100.0" }] });
    await timed("a tag becomes a data block", () => fs.existsSync(file("blocks/Drive.db")) && !/Drive/.test(fs.readFileSync(file("tags/IO.xml"), "utf8")));
    write("blocks/Later.scl", `FUNCTION "Later" : Void\nBEGIN\nEND_FUNCTION\n`);
    await timed("and the code that uses it is still right", () => !said().length);
    report.push("all good");
  } catch (error) { report.push(`failed: ${error.stack}`); throw error; }
  finally { fs.writeFileSync(process.env.SCL_TEST_REPORT, report.join("\n")); }
};
