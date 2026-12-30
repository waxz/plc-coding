"use strict";
// What fails is shown in the side bar, in words and with what helps, until it works or is dismissed.
//   SCL_TEST_REPORT=<file> code --extensionDevelopmentPath=<repo>/vscode --extensionTestsPath=<this file> <a folder>
const assert = require("assert");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const vscode = require("vscode");
const failures = require("../failures");

async function check() {
  // TIA's first line only names the call; the reason comes after it
  assert.strictEqual(failures.short("error: Error when calling method 'GenerateSource' of type 'Siemens.X'.\r\n\r\nSelect a block that only includes SCL."), "Select a block that only includes SCL.");
  const python = process.platform === "win32" ? "python" : "python3", w = vscode.window;
  const fake = spawn(python, [path.join(__dirname, "..", "..", "workbench", "python", "fake_bridge.py")],
    { stdio: ["pipe", "pipe", "ignore"], env: { ...process.env, FAKE_EMPTY: "1" } });
  const settings = () => vscode.workspace.getConfiguration("tiaScl");
  try {
    const { url, token, home } = JSON.parse(await new Promise((done, no) => { fake.stdout.once("data", d => done(String(d))); fake.on("exit", () => no(new Error("no stand-in"))); }));
    process.env.PLC_BRIDGE_TOKEN = token;
    process.env.PLC_CODING_CREDENTIALS = path.join(home, "cfg", "credentials.json");
    let tree;
    const popups = [], keep = w.registerWebviewViewProvider.bind(w);
    w.registerWebviewViewProvider = (id, provider, more) => { if (id === "tiaScl.main") tree = provider.tree; return keep(id, provider, more); };
    w.showErrorMessage = w.showWarningMessage = w.showInformationMessage = async text => { popups.push(text); };
    await settings().update("bridge", url, true);
    await vscode.extensions.getExtension("local.tia-scl").activate();
    const run = (name, ...args) => vscode.commands.executeCommand(`tiaScl.${name}`, ...args);
    const stage = async id => (await tree.getChildren()).find(s => s.id === id);
    const failed = async id => (await tree.getChildren(await stage(id))).filter(r => r.contextValue === "failure");

    // starting a simulator that is empty: the reason, and the first load one click away
    await run("setTarget", "192.168.0.1", "PLCSIM");
    assert.deepStrictEqual(await failed("plc"), []);
    await run("plcStart");
    const [row, ...more] = await failed("plc");
    assert.deepStrictEqual([row.label, more], ["Start CPU: failed", []]);
    assert.strictEqual(tree.getTreeItem(await stage("plc")).iconPath.id, "error");
    const lines = await tree.getChildren(row);
    assert.deepStrictEqual(lines.map(l => tree.getTreeItem(l).label), ["The simulator is empty: it holds no hardware and no program, so it cannot go to RUN. It needs a first load: the steps are under First hardware download, in the PLC stage.",
      "First load…", "Show the log", "Dismiss"]);
    assert.deepStrictEqual([lines[1].command.command, lines[1].command.arguments], ["tiaScl.download", ["first"]]);
    assert.match(lines[0].tooltip, /IsEmpty[\s\S]*plcsim\.ps1:22/);  // the whole error is kept
    assert.match(popups.pop(), /^The simulator is empty/);
    await run("plcStart");
    assert.strictEqual((await failed("plc")).length, 1);  // the same again is no second row
    await vscode.commands.executeCommand(lines[3].command.command, ...lines[3].command.arguments);
    assert.deepStrictEqual(await failed("plc"), []);

    // a bridge that is away: at the stage it is about, and gone once it works
    await settings().update("bridge", "http://127.0.0.1:9", true);
    await run("bridgeActivity");
    const [away] = await failed("tia");
    assert.match((await tree.getChildren(away))[0].label, /^The bridge on the TIA PC does not answer/);
    await settings().update("bridge", url, true);
    await run("bridgeActivity");
    assert.deepStrictEqual(await failed("tia"), []);

    // a command that runs another one fails with it: one row. One that throws is not lost either
    const made = [failures.command("tiaScl.testInner", async () => ({ failed: "both" })), failures.command("tiaScl.testOuter", () => run("testInner")),
      failures.command("tiaScl.testThrows", async () => { throw new Error("thrown"); })];
    await run("testOuter");
    assert.deepStrictEqual(await run("testThrows"), { failed: "thrown" });
    assert.deepStrictEqual((await failed("project")).map(r => r.tooltip.split("\n")[0]), ["thrown", "both"]);
    failures.clear();
    for (const one of made) one.dispose();

    // a row's button whose row is not known does not take the file in the editor instead
    assert.deepStrictEqual([await run("pushNow", undefined), await run("stage", undefined, undefined)], [{ again: true }, { again: true }]);
    assert.match(popups.pop(), /Nothing was done: click again/);

    // no folder: the start page would hide them, so its buttons come as rows
    const project = require("../project"), folder = project.folder;
    assert.deepStrictEqual(await tree.noFolder(), []);
    failures.note("bridgeLogin", "bridge: HTTP 401 no");
    assert.deepStrictEqual((await tree.noFolder()).map(r => r.label), ["Enter the Bridge's Token: failed", "Choose a project folder…", "Enter the bridge's token…", "Set the bridge's address…"]);
    assert.strictEqual(project.folder, folder);

    // no command of the extension goes past this
    for (const file of fs.readdirSync(path.join(__dirname, "..")).filter(f => f.endsWith(".js") && f !== "failures.js"))
      assert.ok(!fs.readFileSync(path.join(__dirname, "..", file), "utf8").includes("commands.registerCommand("), `${file} registers a command by itself`);
    return "PASSED";
  } catch (error) {
    return `FAILED: ${error.stack}`;
  } finally {
    await settings().update("bridge", undefined, true);
    fake.stdin.end();
  }
}

exports.run = async () => {
  const said = await check();
  if (process.env.SCL_TEST_REPORT) fs.writeFileSync(process.env.SCL_TEST_REPORT, said);
  if (said !== "PASSED") throw new Error(said);
};
