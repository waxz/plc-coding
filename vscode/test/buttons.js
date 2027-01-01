"use strict";
// Every button of the side bar, pressed in a real editor: each row's click and each entry of its menus, with the real
// rows. TIA Portal is a stand-in (workbench/python/fake_bridge.py) and a download never leaves the extension.
// Dialogs are answered with what they offer first; a warning is declined. Whatever reports an error is a failure.
//   SCL_TEST_PYTHON=<a Python with asyncua> SCL_TEST_REPORT=<file> code --extensionDevelopmentPath=<repo>/vscode --extensionTestsPath=<this file> <an empty folder>
const assert = require("assert");
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");
const vscode = require("vscode");
const viewer = require("../viewer");
const manifest = require("../package.json");

const PROJECT = "C:\\Projects\\Line1\\Line1.ap21";
const menus = manifest.contributes.menus;
const title = name => manifest.contributes.commands.find(c => c.command === name)?.title || name;
const wait = ms => new Promise(done => setTimeout(done, ms));

// the "when" of a menu entry, for a row with this context value
function applies(when, viewItem) {
  return (when || "true").split("||").some(any => any.split("&&").every(one => {
    const [, key, sign, value] = /^\s*(\S+)\s*(==|=~)\s*(.+?)\s*$/.exec(one) || [];
    const actual = { view: "tiaScl.main", viewItem }[key];
    return sign === "==" ? actual === value : sign === "=~" ? new RegExp(value.slice(1, -1)).test(actual ?? "") : false;
  }));
}

async function check() {
  const real = fs.mkdtempSync(path.join(os.tmpdir(), "buttons-")), link = `${real}-link`;
  fs.symlinkSync(real, link, "junction");  // opened through a link: the tools answer with the real names
  const root = path.join(link, "line"), log = [], said = [], downloads = [];
  const write = (name, text) => { const to = path.join(link, name); fs.mkdirSync(path.dirname(to), { recursive: true }); fs.writeFileSync(to, text); };
  const main = call => `ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\nVAR_TEMP\n    n : Int;\nEND_VAR\nBEGIN\n    #n := "${call}"(x := 1);\nEND_ORGANIZATION_BLOCK\n`;
  const fc = name => `FUNCTION "${name}" : Int\nVAR_INPUT\n    x : Int;\nEND_VAR\nBEGIN\n    #${name} := #x + 1;\nEND_FUNCTION\n`;
  const python = process.platform === "win32" ? "python" : "python3";
  const fake = spawn(python, [path.join(__dirname, "..", "..", "workbench", "python", "fake_bridge.py")], { stdio: ["pipe", "pipe", "ignore"] });
  const settings = () => vscode.workspace.getConfiguration("tiaScl");
  try {
    const { url, token, home } = JSON.parse(await new Promise((done, no) => { fake.stdout.once("data", d => done(String(d))); fake.on("exit", () => no(new Error("no stand-in"))); }));
    process.env.PLC_BRIDGE_TOKEN = token;
    process.env.PLC_CODING_CREDENTIALS = path.join(home, "cfg", "credentials.json");
    write("shared/pumps/AddOne.scl", fc("AddOne"));
    write("shared/valves/OpenIt.scl", fc("OpenIt"));
    for (const plc of ["PLC_1", "PLC_2"]) {
      write(`line/tia-source/${plc}/blocks/Main.scl`, main("AddOne"));
      write(`line/tests/${plc}/first.txt`, "wait 0.1\n");
      write(`line/tests/${plc}/second.txt`, "wait 0.1\n");
    }

    // what the person would see and answer
    const w = vscode.window;
    let tree;
    const keep = w.registerWebviewViewProvider.bind(w);
    w.registerWebviewViewProvider = (id, provider, more) => { if (id === "tiaScl.main") tree = provider.tree; return keep(id, provider, more); };
    w.showErrorMessage = async text => { said.push(`error: ${text}`); };
    w.showWarningMessage = async text => { said.push(`warning: ${text}`); };
    w.showInformationMessage = async text => { said.push(`says: ${text}`); };
    w.showQuickPick = async (items, options) => { const list = await items; said.push(`asks: ${options?.title}`); return options?.canPickMany ? list : list[0]; };
    w.showInputBox = async options => { said.push(`asks: ${options?.title}`); return options?.value; };
    w.showOpenDialog = async options => { said.push(`asks: ${options?.title}`); };
    const job = viewer.job;
    let loading = false;  // a download button is being pressed
    viewer.job = async (start, output, args, report) => {
      // the compare before a download finds nothing to resolve: the waiting download is side.js's to try
      if (args[0] === "compare" && loading) return { ...await job(start, output, args, report), rows: [] };
      if (args[0] !== "download") return job(start, output, args, report);
      downloads.push(args);
      return { state: "Success", errors: 0, warnings: 0, messages: [], notes: [], compiled: [], said: [] };
    };

    // before the extension starts: its helpers get the bridge when they start
    await settings().update("bridge", url, true);
    await settings().update("softplcPort", 14941, true);  // a person's simulations may run on this machine
    if (process.env.SCL_TEST_PYTHON) await settings().update("python", process.env.SCL_TEST_PYTHON, true);  // one with asyncua: the simulation serves OPC UA
    await vscode.extensions.all.find(e => e.packageJSON.contributes?.commands?.some(c => c.command === "tiaScl.verify")).activate();
    const run = (name, ...args) => vscode.commands.executeCommand(name, ...args);
    const good = async (name, ...args) => { const r = await run(name, ...args); assert.ok(!r?.failed, `${name}: ${r?.failed}`); return r; };
    await settings().update("project", PROJECT, true);
    await run("tiaScl.setFolder", root);

    // ---- the project file: two PLCs, one library for both, one for PLC_2 ----
    const made = await good("tiaScl.projectSetup", true);
    assert.deepStrictEqual(made.plcs.map(p => p.name), ["PLC_1", "PLC_2"]);
    const added = await good("tiaScl.addLibrary", path.join(link, "shared", "pumps"));
    assert.deepStrictEqual(added.libraries.map(l => l.blocks), [[]], "known, and imported by nobody");
    for (let n = 0; n < 40 && w.tabGroups.activeTabGroup.activeTab?.label !== "Shared Libraries"; n++) await wait(100);
    assert.strictEqual(w.tabGroups.activeTabGroup.activeTab?.label, "Shared Libraries");
    await good("tiaScl.addLibrary", path.join(link, "shared", "valves"));
    const shared = (await good("tiaScl.libraries", { plc: "PLC_2" })).libraries, called = name => shared.find(l => l.name === name).reference;
    assert.deepStrictEqual(shared.map(l => [l.name, l.blocks.map(b => b.name)]), [["pumps", ["AddOne"]], ["valves", ["OpenIt"]]]);
    const ours = path.join(path.dirname(path.dirname(__dirname)), "workbench", "library", "tcp", "TcpClient.scl");
    assert.match((await run("tiaScl.deleteSource", { path: ours })).failed, /comes with PLC Proof/);
    said.splice(0);
    await good("tiaScl.importBlocks", called("pumps"), { PLC_1: ["AddOne"], PLC_2: ["AddOne"] });
    await good("tiaScl.importBlocks", called("valves"), { PLC_1: [], PLC_2: ["OpenIt"] });
    await good("tiaScl.plcAddress", { plc: "PLC_1" }, "192.168.0.1");
    const imported = await good("tiaScl.importProject", PROJECT);  // pulls both PLCs, and their hardware and commissioning files
    assert.ok(imported.pulled.added.some(f => f.includes("PLC_2/")), JSON.stringify(imported));
    const one = await good("tiaScl.plcVerify", { plc: "PLC_1" });
    assert.ok(one.ok && one.plc === "PLC_1" && one.tests.scripts.length === 2, JSON.stringify(one).slice(0, 900));
    assert.ok(one.check.blocks.includes("AddOne") && !one.check.blocks.includes("OpenIt"), one.check.blocks.join());
    assert.ok((await good("tiaScl.plcVerify", { plc: "PLC_2" })).check.blocks.includes("OpenIt"));

    // ---- the rows find their results, also when the folder was opened through a link ----
    const rows = async () => {
      const found = [];
      const down = async (nodes, trail) => {
        for (const node of nodes) {
          const item = await tree.getTreeItem(node), label = typeof item.label === "object" ? item.label.label : item.label || path.basename(item.resourceUri?.fsPath || "?");
          const row = { node, item, label, trail: [...trail, label] };
          found.push(row);
          if (item.collapsibleState) await down(await tree.getChildren(node), row.trail);
        }
      };
      await down(await tree.getChildren(), []);
      return found;
    };
    const verified = await good("tiaScl.verify");
    assert.ok(verified.ok && verified.tests.passed === 4, JSON.stringify(verified).slice(0, 900));
    let all = await rows();
    assert.strictEqual(all.find(r => r.label === "Tests").item.description, "4/4 passed");
    assert.deepStrictEqual(all.filter(r => r.label === "first.txt").map(r => r.item.iconPath.id), ["pass", "pass"]);
    await good("tiaScl.softplcTest", vscode.Uri.file(path.join(root, "tests", "PLC_1", "first.txt")));
    assert.strictEqual((await rows()).find(r => r.label === "Tests").item.description, "4/4 passed");
    assert.ok(all.some(r => r.trail.join("/") === "Project/Shared libraries/pumps/AddOne.scl"), "the shared library's file");

    // ---- tests, under their PLC: run one, run a PLC's, edit one ----
    assert.deepStrictEqual(all.filter(r => r.trail[1] === "Tests" && r.trail.length > 2).map(r => [r.trail.slice(2).join("/"), r.item.description]),
      [["PLC_1", "2/2 passed"], ["PLC_1/first.txt", "1/1"], ["PLC_1/second.txt", "1/1"], ["PLC_2", "2/2 passed"], ["PLC_2/first.txt", "1/1"], ["PLC_2/second.txt", "1/1"]]);
    const testRow = trail => all.find(r => r.trail.slice(1).join("/") === `Tests/${trail}`).node;
    assert.strictEqual((await good("tiaScl.softplcTest", testRow("PLC_2/first.txt"))).scripts.length, 1);
    assert.strictEqual((await good("tiaScl.softplcTest", testRow("PLC_2"))).scripts.length, 2);
    await good("tiaScl.editTest", testRow("PLC_2/second.txt"));
    assert.ok(w.activeTextEditor.document.uri.fsPath.endsWith(path.join("tests", "PLC_2", "second.txt")));

    // ---- make, rename and delete: tests, sources, watch tables; a warning is answered with yes here only ----
    {
      const declines = w.showWarningMessage, yes = [];
      w.showWarningMessage = async (text, options, button) => { yes.push(`${text}\n${options?.detail}`); return button; };
      const look = async trail => (await rows()).find(r => r.trail.join("/") === trail), there = (...parts) => fs.existsSync(path.join(root, ...parts));
      const text = (...parts) => fs.readFileSync(path.join(root, ...parts), "utf8");
      const V = "Verify with PLC Proof/Tests/";
      await good("tiaScl.addPlc", "PLC_9", "192.168.0.9");
      let nine = await look(V + "PLC_9");
      assert.strictEqual(nine.item.contextValue, "softplcTestsNone-folder");
      await good("tiaScl.newTestFolder", nine.node);
      nine = await look(V + "PLC_9");
      assert.ok(there("tests", "PLC_9") && nine.item.contextValue === "softplcTestsNone");
      await good("tiaScl.newTest", nine.node, "start");
      const start = await look(V + "PLC_9/start.txt");
      assert.ok(start && w.activeTextEditor.document.uri.fsPath.endsWith("start.txt"));
      await good("tiaScl.renameTest", start.node, "begin");
      assert.ok(there("tests", "PLC_9", "begin.txt") && !there("tests", "PLC_9", "start.txt") && w.activeTextEditor.document.uri.fsPath.endsWith("begin.txt"));
      await good("tiaScl.deleteTest", (await look(V + "PLC_9/begin.txt")).node);
      assert.ok(!there("tests", "PLC_9", "begin.txt"), "deleted: " + yes.join(" | "));
      assert.match(yes.at(-1), /Delete the test begin.txt/);
      assert.ok(!vscode.window.tabGroups.all.flatMap(g => g.tabs).some(t => t.label === "begin.txt"), "its tab");

      const P = "Project/PLC_9/", nineAt = path.join(root, "tia-source", "PLC_9");
      write("line/tia-source/PLC_9/blocks/Twice.scl", fc("Twice"));
      write("line/tia-source/PLC_9/blocks/User.scl", fc("User").replace("#x + 1", '"Twice"(x := #x)'));
      write("line/tia-source/PLC_9/monitor/watch.monitor.json", JSON.stringify({ version: 1, span: 60, tables: [{ name: "A", rows: [{ name: '"Twice".x' }] }, { name: "B", rows: [] }], trends: [{ name: "T", variables: [] }] }));
      const twice = await good("tiaScl.renameSource", (await look(P + "Program blocks/Twice.scl")).node, "Double");
      assert.strictEqual(twice.uses, 2);
      assert.ok(!there("tia-source", "PLC_9", "blocks", "Twice.scl") && /^FUNCTION "Double"[^]*#Double := /.test(text("tia-source", "PLC_9", "blocks", "Double.scl")));
      assert.ok(text("tia-source", "PLC_9", "blocks", "User.scl").includes('"Double"(x := #x)'));
      assert.match((await run("tiaScl.renameSource", (await look(P + "Program blocks/Double.scl")).node, "User")).failed, /taken by the FC in User.scl/);
      await good("tiaScl.deleteSource", (await look(P + "Program blocks/Double.scl")).node);
      assert.ok(!there("tia-source", "PLC_9", "blocks", "Double.scl") && /STILL USED in .*User.scl/.test(yes.at(-1)), yes.at(-1));
      const table = await look(P + "PLC tags/Default tag table.xml");
      if (table) assert.ok(/-default$/.test(table.item.contextValue) && /nobody rename or delete/.test((await run("tiaScl.deleteSource", table.node)).failed));

      // the source version: two blocks after a yes, with the files' checksum in them; a change of a file shows
      const info = w.showInformationMessage;
      w.showInformationMessage = async (text, options, button) => options?.modal ? button : undefined;
      const device = { plc: "PLC_9" };
      assert.deepStrictEqual((await good("tiaScl.plcSourceVersion", device)).added.map(f => path.basename(f)), ["SourceVersion.db", "WriteSourceVersion.scl"]);
      const before = await good("tiaScl.plcSourceVersion", device);
      assert.match((await look("Project/Source version\u2026")).item.description, /^PLC_9 different at \d\d:\d\d$/);
      assert.ok(before.there && before.files === before.pushed && before.plc === 0 && before.ok === false, JSON.stringify(before));
      assert.match(yes.at(-1), new RegExp(`^Different: .*your files are ${before.files}`));  // the stand-in answers 0 for everything
      write("line/tia-source/PLC_9/blocks/User.scl", fc("User"));
      const after = await good("tiaScl.plcSourceVersion", device);
      assert.ok(after.files !== before.files && after.pushed === before.files, JSON.stringify(after));
      w.showInformationMessage = info;

      await good("tiaScl.openMonitor", "PLC_9");
      await wait(1500);
      await good("tiaScl.renameWatch", (await look(P + "Monitor/B")).node, "Pumps");
      assert.match((await run("tiaScl.renameWatch", (await look(P + "Monitor/A")).node, "pumps")).failed, /with this name/);
      await good("tiaScl.deleteWatch", (await look(P + "Monitor/A")).node);
      await wait(1000);  // an open page doesn't bring it back
      assert.deepStrictEqual(JSON.parse(fs.readFileSync(path.join(nineAt, "monitor", "watch.monitor.json"), "utf8")).tables.map(t => t.name), ["Pumps"]);
      assert.ok(await look(P + "Monitor/Pumps") && !await look(P + "Monitor/A"));
      await run("workbench.action.closeAllEditors");
      w.showWarningMessage = declines;
      // the rest of this file knows two PLCs
      const project = JSON.parse(text("plc-project.json"));
      project.plcs = project.plcs.filter(p => p.name !== "PLC_9");
      write("line/plc-project.json", JSON.stringify(project, null, 2));
      fs.rmSync(nineAt, { recursive: true });
      fs.rmSync(path.join(root, "tests", "PLC_9"), { recursive: true });
      await wait(1500);
      for (let n = said.length - 1; n >= 0; n--) if (/^error: .*(taken by the FC in User|nobody rename or delete|with this name)/.test(said[n])) said.splice(n, 1);
      all = await rows();
    }

    // ---- to the AI chat: files and folders of the project, nothing else ----
    const rowOf = trail => all.find(r => r.trail.join("/") === trail).node;
    await good("tiaScl.chatAdd", rowOf("Project/PLC_1/Program blocks/Motor.scl"));
    assert.deepStrictEqual((await good("tiaScl.chatAdd", rowOf("Project/PLC_2"))).files, ["tia-source/PLC_1/blocks/Motor.scl", "tia-source/PLC_2/"]);
    assert.strictEqual(await good("tiaScl.chatAdd", vscode.Uri.file(path.join(os.tmpdir()))), undefined);

    const expected = said.length;
    // ---- a port that another program has: said, with a way out; another port is kept in the project file ----
    const other = await new Promise(done => { const s = require("net").createServer().listen(14942, "127.0.0.1", () => done(s)); });
    const refused = (await run("tiaScl.softplcStart", { plc: "PLC_2" })).failed;
    assert.match(refused, /simulation of PLC_2 can't start: port 14942 is used by another program/);
    assert.deepStrictEqual(require("../failures").explain(refused).fixes[0].args, [{ plc: "PLC_2", start: true }]);
    assert.match((await run("tiaScl.softplcPort", { plc: "PLC_2" }, 14942)).failed, /another program uses this port/);
    assert.match((await run("tiaScl.softplcPort", { plc: "PLC_2" }, 14941)).failed, /PLC_1 uses this port/);
    assert.match((await run("tiaScl.softplcPort", { plc: "PLC_2" }, 80)).failed, /1024/);
    assert.deepStrictEqual(await good("tiaScl.softplcPort", { plc: "PLC_2", start: true }), { plc: "PLC_2", port: 14943 });  // the free one it proposes
    assert.strictEqual(JSON.parse(fs.readFileSync(path.join(root, "plc-project.json"), "utf8")).plcs[1].softplc.port, 14943);
    const simulated = async name => (await rows()).find(r => r.trail[1] === "Simulation" && r.label === name).item.description;
    for (let n = 0; n < 80 && !/^RUN :14943/.test(await simulated("PLC_2")); n++) await wait(250);
    assert.match(await simulated("PLC_2"), /^RUN :14943/);
    other.close();
    await good("tiaScl.softplcPort", { plc: "PLC_2" }, 14942);  // while it runs: it starts again there
    for (let n = 0; n < 80 && !/^RUN :14942/.test(await simulated("PLC_2")); n++) await wait(250);
    assert.match(await simulated("PLC_2"), /^RUN :14942/);
    await good("tiaScl.softplcOff", { plc: "PLC_2" });
    assert.match(await simulated("PLC_2"), /^off :14942/);
    said.splice(expected);  // the four refusals above are what was wanted
    assert.ok(all.some(r => r.trail.join("/") === "Project/PLC_2/Libraries/valves/OpenIt.scl"), "the library of one PLC");
    assert.ok(!all.some(r => r.trail.join("/") === "Project/PLC_1/Libraries/valves"), "not imported there");

    // the Monitor has its watch tables and trends, and TIA's own; a block has the ladder view and its values
    const under = async () => (await rows()).filter(r => r.trail.join("/").startsWith("Project/PLC_1/Monitor/")).map(r => r.label);
    assert.deepStrictEqual((await under()).slice(0, 2), ["Watch tables", "Trends"]);
    const monitorFile = path.join(root, "tia-source", "PLC_1", "monitor", "watch.monitor.json");
    fs.mkdirSync(path.dirname(monitorFile), { recursive: true });
    fs.writeFileSync(monitorFile, JSON.stringify({ version: 1, span: 60, tables: [{ name: "Pump", rows: [{ name: "#a" }] }], trends: [{ name: "Level", variables: ["#a", "#b"] }] }));
    assert.deepStrictEqual((await under()).slice(0, 3), ["Pump", "Level", "TIA's watch tables"]);
    const lad = path.join(root, "tia-source", "PLC_1", "blocks", "Lad.xml");
    fs.writeFileSync(lad, require("../blocks").source({ kind: "FC", name: "Lad", language: "LAD" }));
    const drawn = (await rows()).find(r => r.trail[1] === "PLC_1" && r.label === "Lad.xml");
    assert.deepStrictEqual([drawn.item.contextValue, drawn.item.command.command, drawn.item.command.arguments[1]], ["source-lad", "tiaScl.showLadder", true]);
    await good("tiaScl.showLadder", ...drawn.item.command.arguments);
    assert.strictEqual(w.tabGroups.activeTabGroup.activeTab.label, "Ladder: Lad");
    await good("tiaScl.monitorBlock", drawn.node);
    await good("tiaScl.openXml", drawn.node);
    assert.ok(w.activeTextEditor.document.fileName.endsWith("Lad.xml"));
    const block = (await rows()).find(r => r.trail[1] === "PLC_1" && r.label === "Motor.scl");
    assert.strictEqual(block.item.contextValue, "source-scl");
    await good("tiaScl.monitorBlock", block.node);
    assert.ok(w.activeTextEditor.document.fileName.endsWith("Motor.scl"));

    // several PLCs and none chosen: the job asks which one, and does it
    for (const job of ["compare", "compileProject", "pullSettings"]) {
      await settings().update("device", undefined, vscode.ConfigurationTarget.Workspace);
      const from = said.length;
      await good(`tiaScl.${job}`);
      assert.ok(said.slice(from).includes("asks: Which PLC?"), `${job}: ${said.slice(from).join(" | ")}`);
      assert.strictEqual(settings().get("device"), "PLC_1");
    }

    // the state of the (stand-in) simulator comes from a helper: its Start, STOP and restart show then
    await good("tiaScl.plcTarget", { plc: "PLC_1" });
    for (let n = 0; n < 40 && !(await rows()).some(r => r.item.contextValue === "target-plcsim"); n++) await wait(300);

    // ---- every button ----
    const LAST = ["softplcStop", "softplcRestart", "softplcOff", "removeLibrary", "release", "setFolder"];  // these take something away
    const order = name => LAST.findIndex(l => name === `tiaScl.${l}`);
    const pressed = new Set(), wrong = [];
    // what a button rightly refuses in this project
    const EXPECTED = [/Push to TIA: .*shared library|Send to TIA Source: .*shared library/,
      /"AddOne" is not (a block of the project|imported)/,  // its library was taken away by a button: TIA would refuse it too
      /denied: this needs a person to confirm at the PC/];  // freeing OPC UA writes: the stand-in has nobody to ask
    const sources = () => fs.readdirSync(path.join(root, "tia-source"), { recursive: true }).map(f => path.join(root, "tia-source", f)).filter(f => fs.statSync(f).isFile());
    const press = async (name, args, where) => {
      loading = /download|deploy/i.test(name);
      const from = said.length, at = Date.now(), before = new Set(sources());
      let result, why;
      try { result = await Promise.race([run(name, ...args), wait(25000).then(() => { throw new Error("no answer in 25 s"); })]); }
      catch (error) { why = error.message; }
      const heard = said.slice(from);
      why ||= result?.failed || heard.find(t => t.startsWith("error"));
      const line = `${why ? "✗" : "✓"} ${where}  →  ${title(name)}${why ? `: ${why}` : ""}${heard.length && !why ? `   [${heard.join(" | ").slice(0, 150)}]` : ""}`;
      log.push(Date.now() - at > 1500 ? `${line}   (${((Date.now() - at) / 1000).toFixed(1)} s)` : line);
      if (/\.(stage|pushNow)$/.test(name)) for (const file of sources()) if (!before.has(file)) fs.unlinkSync(file);  // a copy beside the shared library
      if (why && !EXPECTED.some(e => e.test(line))) wrong.push(line);
    };
    // rows change as buttons are pressed: look again until nothing new is there
    for (let round = 0; round < 6; round++) {
      const todo = new Map();
      for (const { node, item, trail } of await rows()) {
        const at = trail.join(" / "), kind = item.contextValue || "";
        if (item.command) todo.set(`${item.command.command} ${kind || trail.slice(0, 2).join("/")}`, [item.command.command, item.command.arguments || [], `${at} (click)`]);
        for (const entry of [...menus["view/item/context"], ...menus["view/item/context"].some(e => e.submenu && applies(e.when, kind)) ? menus["tiaScl.downloadMenu"].map(e => ({ ...e, when: `viewItem == ${kind}` })) : []])
          if (entry.command && kind && applies(entry.when, kind)) todo.set(`${entry.command} ${kind}`, [entry.command, [node], at]);
      }
      if (!round) for (const entry of menus["view/title"]) if (applies(entry.when.replace(/ && tiaScl\.active/g, ""), "")) todo.set(`${entry.command} title`, [entry.command, [], "title bar"]);
      const next = [...todo].filter(([key]) => !pressed.has(key)).sort((a, b) => order(a[1][0]) - order(b[1][0]));
      log.push(`-- round ${round}: ${[...new Set((await rows()).map(r => r.item.contextValue).filter(Boolean))].join(" ")}`);
      if (!next.length) break;
      for (const [key, [name, args, where]] of next) {
        pressed.add(key);
        await press(name, args, where);
        if (/softplcStart|softplcRestart|softplcUpdate/.test(name)) for (let n = 0; n < 60 && !(await rows()).some(r => /^softplc-(run|stop)/.test(r.item.contextValue || "")); n++) await wait(250);
        await vscode.commands.executeCommand("workbench.action.closeAllEditors");
      }
    }
    const late = said.filter(t => t.startsWith("error") && !log.some(l => l.includes(t.slice(7, 90))) && !EXPECTED.some(e => e.test(t)));  // said after the press had ended
    wrong.push(...late.map(t => `✗ later: ${t}`));
    for (const terminal of w.terminals) terminal.dispose();
    // what was sent to a PLC names the one PLC whose button it was
    assert.ok(downloads.length && downloads.every(args => args.includes("--device") && args.includes("--address")), JSON.stringify(downloads));
    assert.ok(downloads.some(args => args.includes("--first-load")), "First load was not pressed");
    // the menu entries no row of this project shows
    const missed = [...menus["view/item/context"]].filter(e => e.command && ![...pressed].some(p => p.startsWith(`${e.command} `))).map(e => e.command);
    log.push(`${pressed.size} buttons pressed, ${wrong.length} wrong; not shown here: ${[...new Set(missed)].join(", ") || "none"}`);
    for (const name of ["softplcStart", "softplcStop", "softplcRestart", "softplcOff", "plcStart", "plcStop", "plcRestart"])
      if (![...pressed].some(p => p.startsWith(`tiaScl.${name} `))) wrong.push(`✗ no row had ${title(`tiaScl.${name}`)}`);
    assert.ok(!wrong.length, wrong.join("\n"));
    return `${log.join("\n")}\nPASSED`;
  } catch (error) {
    return `${log.join("\n")}\nFAILED: ${error.stack}`;
  } finally {
    await vscode.commands.executeCommand("tiaScl.release").then(() => { }, () => { });
    for (const key of ["bridge", "project", "python", "softplcPort"]) await settings().update(key, undefined, true);
    fake.stdin.end();
    fs.unlinkSync(link);
    fs.rmSync(real, { recursive: true, force: true });
  }
}

exports.run = async () => {
  const said = await check();
  if (process.env.SCL_TEST_REPORT) fs.writeFileSync(process.env.SCL_TEST_REPORT, said);
  if (!said.endsWith("PASSED")) throw new Error(said);
};
