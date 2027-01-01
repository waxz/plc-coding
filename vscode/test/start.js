"use strict";
// The packaged extension in an editor window without a folder: it starts, and the start page's buttons work.
//   python package.py --linked (start.js needs a stand-in of the repository); unpack the .vsix into <dir>, copy this file to <dir>/extension/start-test.js (from anywhere else
//   it would get an editor API of its own, and its answers to the dialogs would not reach the extension)
//   a release: build it with scripts/release.py extension --no-login-server; it has no stand-ins inside: SCL_TEST_TOOLS=<repository>/workbench
//   SCL_TEST_REPORT=<file> code --extensionDevelopmentPath=<dir>/extension --extensionTestsPath=<that copy>     (no folder)
const assert = require("assert");
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");
const vscode = require("vscode");

async function check() {
  const python = process.platform === "win32" ? "python" : "python3", w = vscode.window;
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "start-"));
  const fake = spawn(python, [path.join(process.env.SCL_TEST_TOOLS || require("./installed.json").tools, "python", "fake_bridge.py")], { stdio: ["pipe", "pipe", "ignore"] });
  const settings = () => vscode.workspace.getConfiguration("tiaScl");
  try {
    const { url, token, home } = JSON.parse(await new Promise((done, no) => { fake.stdout.once("data", d => done(String(d))); fake.on("exit", () => no(new Error("no stand-in"))); }));
    delete process.env.PLC_BRIDGE_TOKEN;
    process.env.PLC_CODING_CREDENTIALS = path.join(home, "cfg", "credentials.json");
    assert.ok(!vscode.workspace.workspaceFolders, "this test needs a window without a folder");
    const extension = vscode.extensions.all.find(e => e.packageJSON.contributes?.commands?.some(c => c.command === "tiaScl.setFolder"));
    assert.ok(fs.existsSync(path.join(extension.extensionPath, "installed.json")), "not the packaged extension");
    const said = [], inputs = [url, token];
    w.showErrorMessage = w.showWarningMessage = w.showInformationMessage = async text => { said.push(text); };
    w.showQuickPick = async items => (await items).find(i => i.id === "bridge");
    w.showInputBox = async () => inputs.shift();
    w.showOpenDialog = async () => [vscode.Uri.file(root)];
    let tree;
    const keep = w.registerWebviewViewProvider.bind(w);
    w.registerWebviewViewProvider = (id, provider, more) => { if (id === "tiaScl.main") tree = provider.tree; return keep(id, provider, more); };
    await settings().update("bridge", undefined, true);
    await extension.activate();

    const [{ contents }] = extension.packageJSON.contributes.viewsWelcome;
    const buttons = [...contents.matchAll(/\(command:([\w.]+)\)/g)].map(m => m[1]);
    assert.deepStrictEqual(buttons, ["tiaScl.setFolder", "tiaScl.bridgeLogin", "tiaScl.setBridge"]);
    const known = new Set(await vscode.commands.getCommands(true));
    for (const button of buttons) assert.ok(known.has(button), `${button} is not there`);

    assert.deepStrictEqual(await tree.getChildren(), []);  // the start page
    await vscode.commands.executeCommand("tiaScl.bridgeLogin");  // no address yet: it asks for that first
    assert.ok(said.includes(`Connected to ${url}.`), said.join("\n"));
    assert.strictEqual(await vscode.commands.executeCommand("tiaScl.setFolder"), root);
    assert.deepStrictEqual((await tree.getChildren()).map(s => s.id), ["user", "project", "verify", "tia", "plc"]);
    return "PASSED";
  } catch (error) {
    return `FAILED: ${error.stack}`;
  } finally {
    await settings().update("bridge", undefined, true);
    fake.stdin.end();
    fs.rmSync(root, { recursive: true, force: true });
  }
}

exports.run = async () => {
  const said = await check();
  if (process.env.SCL_TEST_REPORT) fs.writeFileSync(process.env.SCL_TEST_REPORT, said);
  if (said !== "PASSED") throw new Error(said);
};
