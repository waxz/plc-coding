"use strict";
// Monitoring an SCL source with the simulation and the PLC beside each other. The PLC here is a second simulation with
// another value in its data block.
//   code --extensionDevelopmentPath=<vscode> --extensionTestsPath=<vscode>/test/sidebyside.js <empty folder>
// With SIDE_BY_SIDE=<a project's folder>;<PLC's OPC UA address>;<source>,<source>: that project, copied, beside that
// PLC; it only reads it, and reports what it sees.
const vscode = require("vscode");
const assert = require("assert");
const cp = require("child_process");
const fs = require("fs");
const path = require("path");

const wait = async (ready, what, ms = 60000) => {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 100))) { const got = await ready(); if (got) return got; }
  throw new Error(`timed out waiting for ${what()}`);
};

exports.run = async function () {
  const note = text => fs.appendFileSync(process.env.SCL_TEST_REPORT, text + "\n");
  const root = vscode.workspace.workspaceFolders[0].uri.fsPath, engine = path.join(__dirname, "..", "..", "softplc");
  const items = [], make = vscode.window.createStatusBarItem;
  vscode.window.createStatusBarItem = (...args) => { const item = make.apply(vscode.window, args); items.push(item); return item; };
  const { Sources } = require("../livemonitor"), current = Sources.prototype.current;
  let sources;
  Sources.prototype.current = function (...args) { sources = this; return current.apply(this, args); };
  const bar = () => items.find(i => i.command === "tiaScl.monitorSource");
  const [folder, plcAddress, names] = (process.env.SIDE_BY_SIDE || "").split(";");
  let plc;
  try {
    let address = plcAddress;
    if (folder) fs.cpSync(folder, root, { recursive: true, filter: from => !/[\\/]\.softplc$/.test(from) });
    else {
      const db = n => `DATA_BLOCK "D"\nVAR\n  n : Int := ${n};\n  m : Int := 3;\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n`;
      const main = 'ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\nBEGIN\n  IF "D".n > 6 THEN\n    "D".m := "D".m;\n  END_IF;\nEND_ORGANIZATION_BLOCK\n';
      const other = fs.mkdtempSync(path.join(require("os").tmpdir(), "side-"));
      for (const [where, n] of [[root, 5], [other, 7]]) { fs.writeFileSync(path.join(where, "D.db"), db(n)); fs.writeFileSync(path.join(where, "Main.scl"), main); }
      const own = path.join(engine, "build", "windows", "venv", "Scripts", "python.exe");
      plc = cp.spawn(fs.existsSync(own) ? own : process.env.SCL_TEST_PYTHON || "python", ["-m", "softplc", "serve", other, "--port", "14961", "--control"], { cwd: engine });
      let said = "";
      for (const stream of [plc.stdout, plc.stderr]) stream.on("data", data => { said += data; });
      await wait(() => /STATE RUN/.test(said), () => `the other simulation: ${said}`);
      address = "127.0.0.1:14961";
    }
    await vscode.workspace.getConfiguration("tiaScl").update("softplcPort", 14951, vscode.ConfigurationTarget.Global);  // a person's simulations may run on this machine
    await vscode.extensions.getExtension("local.tia-scl").activate();
    const started = await vscode.commands.executeCommand("tiaScl.softplcStart");
    assert.ok(!started?.failed, started?.failed);
    const sources_ = folder ? names.split(",") : ["Main.scl"];
    for (const name of sources_) {
      const uri = vscode.Uri.file(path.join(root, name));
      await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(uri));
      if (!sources) {  // nothing was asked yet: once alone, which makes them
        const pick = vscode.window.showQuickPick;
        vscode.window.showQuickPick = async list => list.find(i => i.kind === "simulation");
        await wait(async () => { if (!sources) await vscode.commands.executeCommand("tiaScl.toggleOnline", uri); return sources; }, () => "the first monitoring");
        vscode.window.showQuickPick = pick;
        await wait(() => /Monitoring .*simulation/.test(bar().text), () => `the simulation alone: ${bar()?.text}`);
        if (!folder) {
          const about = sources.deps.plcOf(uri.fsPath);
          await sources.useDirect(about, address);
          await wait(() => /Monitoring .*directly/.test(bar().text), () => `the PLC alone: ${bar().text}`);
          await sources.choose(about, "simulation");
        }
      }
      await vscode.commands.executeCommand("tiaScl.compareOnline", uri);
      await wait(() => /beside PLC: (\d+ differ|the same)/.test(bar().text), () => `both: ${bar().text}`);
      await new Promise(r => setTimeout(r, 1500));
      note(`${name}: ${bar().text} | ${bar().tooltip.split("\n").slice(0, 3).join(" | ")}`);
      if (folder) continue;
      assert.match(bar().text, /beside PLC: 1 differ/);
      assert.match(bar().tooltip, /^"D"\."n"\n/);
      plc.kill();
      await wait(() => /debug-disconnect/.test(bar().text), () => `the lost PLC is said: ${bar().text}`);
      note(`lost: ${bar().text}`);
      await sources.compare(sources.deps.plcOf(uri.fsPath), false);
      await wait(() => /Monitoring .*simulation/.test(bar().text), () => `the simulation alone again: ${bar().text}`);
      await vscode.commands.executeCommand("tiaScl.stopOnline");
    }
    note("PASSED");
  } catch (error) { note(`failed: ${error.stack}`); throw error; }
  finally { plc?.kill(); await vscode.commands.executeCommand("tiaScl.softplcStop").then(undefined, () => { }); }
};
