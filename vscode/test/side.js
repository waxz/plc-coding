"use strict";
// The side bar's panels in a real editor: what is sent to the page, what a button shows while it works and when it has
// ended, the questions TIA asks before a download, and confirmations that are answered elsewhere. TIA Portal is a
// stand-in, no download leaves the extension, and no confirmation is a real one. Run like buttons.js.
const assert = require("assert");
const { spawn } = require("child_process");
const { EventEmitter } = require("events");
const { PassThrough } = require("stream");
const fs = require("fs");
const path = require("path");
const vscode = require("vscode");
const viewer = require("../viewer");
const { Status } = require("../status");
const confirm = require("../confirm");
const jobs = require("../jobs");
const failures = require("../failures");

const wait = ms => new Promise(done => setTimeout(done, ms));
const until = async (what, test) => { for (let n = 0; n < 60; n++) { const found = await test(); if (found) return found; await wait(100); } throw new Error(`not within 6 s: ${what}`); };
const tabs = () => vscode.window.tabGroups.all.flatMap(g => g.tabs).filter(t => t.label === "Confirm").length;

async function check() {
  const python = process.platform === "win32" ? "python" : "python3", w = vscode.window;
  const fake = spawn(python, [path.join(__dirname, "..", "..", "workbench", "python", "fake_bridge.py")], { stdio: ["pipe", "pipe", "ignore"] });
  const settings = () => vscode.workspace.getConfiguration("tiaScl");
  try {
    const { url, token, home } = JSON.parse(await new Promise((done, no) => { fake.stdout.once("data", d => done(String(d))); fake.on("exit", () => no(new Error("no stand-in"))); }));
    process.env.PLC_BRIDGE_TOKEN = token;
    process.env.PLC_CODING_CREDENTIALS = path.join(home, "cfg", "credentials.json");
    let side, chatSeen = false;
    const keep = w.registerWebviewViewProvider.bind(w), popups = [];
    w.registerWebviewViewProvider = (id, provider, more) => { if (id === "tiaScl.main") side = provider; if (id === "tiaScl.chat") { const shown = provider.resolveWebviewView.bind(provider); provider.resolveWebviewView = (...a) => { chatSeen = true; return shown(...a); }; } return keep(id, provider, more); };
    w.showErrorMessage = w.showWarningMessage = w.showInformationMessage = async text => { popups.push(text); };
    let answer;
    const job = viewer.job, sent = [];
    viewer.job = async (start, output, args, report) => args[0] === "compare" ? (sent.push([...args]), { rows: [], plc: { differences: 0 } })  // asked before and after every download
      : args[0] !== "download" ? job(start, output, args, report) : (sent.push([...args]), answer(args, report));
    await settings().update("bridge", url, true);
    await settings().update("project", "C:\\Projects\\Line1\\Line1.ap21", true);
    await vscode.extensions.getExtension("local.tia-scl").activate();
    const run = (name, ...args) => vscode.commands.executeCommand(`tiaScl.${name}`, ...args);
    await run("setTarget", "192.168.0.1", "PLCSIM");

    // the real page: it loads, says so, and gets its panels
    let ready = 0;
    const hear = side.heard.bind(side);
    side.heard = message => { if (message.ready) ready++; return hear(message); };
    await run("main.focus");
    await until("the real side bar", () => ready && ["user", "project", "verify", "tia", "plc"].every(id => side.rows.has(id)));
    if (process.env.SCL_TEST_LOOK) await wait(+process.env.SCL_TEST_LOOK);

    // a page that only notes what it is sent
    const stages = {}, page = { visible: true, onDidChangeVisibility: () => ({}), onDidDispose: () => ({}), webview: { cspSource: "x", asWebviewUri: u => u, onDidReceiveMessage: hear => { page.say = hear; return {}; },
      postMessage: m => { if (m.stage) stages[m.stage.id] = m.stage; if (m.jobs) page.jobs = m.jobs; if (m.welcome) page.welcome = m.welcome; if (m.ask !== undefined) page.ask = m.ask; } } };
    side.resolveWebviewView(page);
    await page.say({ ready: true });
    await until("the five panels", () => ["user", "project", "verify", "tia", "plc"].every(id => stages[id]));
    const flat = rows => rows.flatMap(r => [r, ...flat(r.rows || [])]), row = (stage, label) => flat(stages[stage].rows).find(r => r.label === label);

    // the PLC panel: what is sent and what is read are apart, each with its place for a status
    assert.deepStrictEqual(row("plc", "Send to the PLC").rows.map(r => [r.label, r.job]), [["Deploy\u2026", "deploy"]]);
    assert.deepStrictEqual(row("plc", "Read from the PLC").rows.map(r => [r.label, r.job]), [["Upload the PLC into TIA\u2026", "upload"], ["Get the code from TIA", "pullSoftware"]]);
    assert.deepStrictEqual(flat(stages.plc.rows).find(r => r.flow).flow.filter(p => p.node).map(p => p.node), ["Files", "TIA", "PLC"]);

    assert.deepStrictEqual(row("plc", "Hardware").rows.map(r => [r.label, r.job]), [["Compile the hardware", "compileHardware"], ["Deploy hardware from files\u2026", undefined]]);

    // the bar at the top opens the chat
    assert.strictEqual(page.ask, true);
    await page.say({ ask: true });
    await until("the chat", () => chatSeen);

    // folding is kept, and a stage that is closed sends no rows
    const group = row("plc", "Send to the PLC");
    await page.say({ key: group.key, toggle: false });
    assert.strictEqual(row("plc", "Send to the PLC").rows, undefined);
    await page.say({ key: group.key, toggle: true });
    await page.say({ key: "stage:verify", toggle: false });
    assert.deepStrictEqual([stages.verify.open, stages.verify.rows], [false, []]);
    await page.say({ key: "stage:verify", toggle: true });

    // a row does what it offers, and nothing else
    const download = () => row("plc", "Deploy\u2026");
    assert.ok(download().menu.some(e => e.command === "tiaScl.downloadSoftwareAll"));
    await page.say({ key: download().key, action: "tiaScl.plcStop" });
    assert.strictEqual(sent.length, 0);

    // ---- TIA wants to reset data blocks: asked once, then sent again with the answer ----
    const done = { state: "Success", errors: 0, warnings: 0, messages: [], notes: [], compiled: [], said: [] };
    const unhandled = "target: 192.168.0.1 (plcsim, confirmed)\nerror: Error when calling method 'Download' of type 'X'.\n\nDownload configuration 'Siemens.Engineering.Download.Configurations.DataBlockReinitialization' was unhandled.";
    let go;
    answer = async (args, report) => {
      report("Compiling the software\u2026");
      if (!args.includes("--reinitialize")) throw new Error(unhandled);
      report("Downloading\u2026");
      await new Promise(yes => { go = yes; });
      return done;
    };
    const running = page.say({ key: download().key, action: "tiaScl.downloadSoftware" });
    await until("it loads", () => go);
    assert.strictEqual(sent[0][0], "compare");  // no download without one
    assert.deepStrictEqual(sent.filter(a => a[0] === "download").map(a => a.includes("--reinitialize")), [false, true]);
    const now = () => page.jobs.deploy;
    assert.deepStrictEqual([now().state, now().text, now().phases], ["run", "Downloading\u2026", [["Compare", "ok"], ["Your OK", "ok"], ["Compile", "ok"], ["To the PLC", "now"], ["Check", "todo"]]]);
    jobs.confirming("Waiting for your confirmation");  // the bridge asks: the button says so
    assert.deepStrictEqual([now().state, now().text], ["wait", "Waiting for your confirmation"]);
    jobs.confirming(undefined);
    go();
    await running;
    // it ends with the comparison
    assert.deepStrictEqual([now().state, now().text], ["ok", "Downloaded to the PLC at 192.168.0.1: Success. Compared: your files = TIA project = PLC at 192.168.0.1 (0 objects)."]);
    assert.strictEqual(sent.at(-1)[0], "compare");
    assert.ok(now().phases.every(p => p[1] === "ok"));
    await until("the last download", () => row("plc", "Last download")?.icon === "pass");

    // ---- the hardware: from the panel's "More downloads", and told on the same row ----
    sent.length = 0;
    answer = async (args, report) => { report("Downloading\u2026"); return done; };
    await run("download", "hardware");
    assert.deepStrictEqual([sent.filter(a => a[0] === "download").at(-1).includes("--hardware"), page.jobs.deploy.state], [true, "ok"]);

    // ---- files that differ: it waits in the compare window; continued there it asks and loads ----
    const plain = viewer.job;
    viewer.job = async (start, output, args, report) => args[0] === "compare"
      ? { rows: [{ file: "tia-source/PLC_1/blocks/Main.scl", name: "Main", kind: "block", status: "here" }] } : plain(start, output, args, report);
    sent.length = 0;
    answer = async () => done;
    assert.deepStrictEqual(await run("download", "changes"), { waiting: true });
    assert.deepStrictEqual([sent.length, /^Waiting: 1 object/.test(now().text)], [0, true]);
    await run("download", "changes", undefined, "anyway");
    assert.strictEqual(sent.filter(a => a[0] === "download").length, 1);
    viewer.job = async (start, output, args, report) => { if (args[0] === "compare") throw new Error("TIA Portal is not there"); return plain(start, output, args, report); };
    const missed = await run("download", "changes");
    assert.deepStrictEqual([/^Not compared.*TIA Portal is not there/.test(missed.failed), failures.of("plc").at(-1).fixes[0].command], [true, "tiaScl.download"]);
    failures.clear();
    viewer.job = plain;
    sent.length = 0;
    popups.length = 0;
    await page.say({ key: row("plc", "Deploy hardware from files\u2026").key, run: true });
    assert.deepStrictEqual([sent.length, popups.length], [0, 1]);  // it only says that it is not there yet
    assert.match(popups[0], /can't be deployed from files yet/);

    // ---- it fails: the reason, at the button and only there ----
    answer = async (args, report) => { report("Compiling the software\u2026"); throw new Error("target: 192.168.0.1 (plcsim, confirmed)\nerror: The device cannot be reached."); };
    await page.say({ key: download().key, action: "tiaScl.downloadSoftware" });
    assert.deepStrictEqual([now().state, now().text, now().phases.map(p => p[1])], ["bad", "The device cannot be reached.", ["ok", "ok", "bad", "todo", "todo"]]);
    const last = await until("the failed download", () => row("plc", "Last download failed"));
    assert.deepStrictEqual([last.icon, /old program/.test(last.text)], ["error", true]);
    await until("no second telling", () => !flat(stages.plc.rows).some(r => /: failed$/.test(r.label)));
    assert.ok(failures.of("plc").length, "it is kept");
    await page.say({ dismiss: "deploy" });
    assert.deepStrictEqual([now(), failures.of("plc").length], [undefined, 0]);

    // the reasons, in words
    assert.match(failures.short(unhandled), /^Nothing was loaded: the structure of a data block changed/);
    assert.match(failures.short("Download configuration 'Siemens.Engineering.Download.Configurations.SomethingNew' was unhandled."), /no answer to \(SomethingNew\)/);

    // ---- confirmations: the helper is a stand-in ----
    const helper = Object.assign(new EventEmitter(), { stdout: new PassThrough(), stderr: new PassThrough(), stdin: new PassThrough(), kill() { } }), answers = [];
    helper.stdin.on("data", d => answers.push(...String(d).trim().split("\n").map(l => JSON.parse(l).answer)));
    const status = new Status({ window: "aaa111", start: () => helper, output: { append() { }, appendLine() { } }, target: () => "192.168.0.1", lastDownload: () => undefined });
    status.start({ subscriptions: [] });
    const tell = message => helper.stdout.write(JSON.stringify(message) + "\n");
    const request = id => ({ id, needs_code: false, request: { action: "download", target: "real PLC", address: "192.168.0.1", command: "PLC: <b>PLC_1</b>" } });
    const rows = () => status.answerRows().map(r => [r.label, r.iconPath.id]);
    popups.length = 0;

    tell({ approval: request("a") });
    await until("the page", () => confirm.isOpen("a") && tabs() === 1);
    assert.deepStrictEqual(rows(), [["Waiting for your confirmation", "bell-dot"]]);
    tell({ gone: { id: "a", allowed: true, by: "the PC" } });  // allowed on the TIA PC's screen
    await until("the page closes", () => !confirm.isOpen("a") && tabs() === 0);
    assert.deepStrictEqual(rows(), [["Confirmed", "pass"]]);
    tell({ approval: request("b") });
    await until("the second page", () => confirm.isOpen("b"));
    tell({ error: "bridge: HTTP 404 no such request (answered already, or timed out)", id: "b" });  // both answered at once
    await until("it closes too", () => !confirm.isOpen("b"));
    assert.deepStrictEqual(rows(), [["Confirmation: no longer waiting", "info"]]);
    tell({ approval: request("c") });
    await until("the third page", () => confirm.isOpen("c"));
    tell({ answered: { id: "c", decided: "denied" } });
    await until("denied", () => !confirm.isOpen("c"));
    assert.deepStrictEqual([rows(), popups, answers], [[["Not confirmed", "error"]], [], []]);  // no error message, and nothing was answered for the person

    // the same user in two editors: the page opens in the one that asked, the other one lists it
    const { askedBy } = require("../status");
    const mine = status.deps.window;
    assert.throws(() => new Status({}), /window/);  // without its id every window would show the page
    const from = (id, by) => ({ ...request(id), request: { ...request(id).request, command: `x\nasked by:   ${by}` } });
    tell({ approval: from("e", "anna (engineer), with PLC Proof 0.57.0 #bbb222 on PC (line)") });
    await until("it is listed", () => rows().some(r => r[0] === "Asked in another window"));
    assert.deepStrictEqual([confirm.isOpen("e"), tabs()], [false, 0]);
    tell({ approval: from("f", `anna (engineer), with PLC Proof 0.57.0 #${mine} on PC (line)`) });
    await until("its own", () => confirm.isOpen("f"));
    tell({ approval: from("g", "the bridge token (commissioner), with python job.py #ccc333 on PC") });  // no editor asked: somebody must see it
    await until("a script's", () => confirm.isOpen("g"));
    for (const id of ["e", "f", "g"]) tell({ gone: { id, allowed: false, by: "the PC" } });
    await until("all closed", () => tabs() === 0 && !status.open.size);
    assert.deepStrictEqual(askedBy({ command: "write\n  asked by: ben, with PLC Proof 1 #zzz on X\nasked by:  anna (engineer), with PLC Proof 0.57.0 #aaa111 on PC" }).id, "aaa111");  // the bridge's line is the last
    assert.ok(confirm.page(request("d"), "n").includes("&lt;b&gt;PLC_1"), "the request's text is text");
    status.stop();

    // no folder: the start page has its text and its buttons
    assert.deepStrictEqual(require("../sidebar").welcome().filter(p => p.command).map(p => p.command), ["tiaScl.setFolder", "tiaScl.bridgeLogin", "tiaScl.setBridge"]);
    return "PASSED";
  } catch (error) {
    return `FAILED: ${error.stack}`;
  } finally {
    await settings().update("bridge", undefined, true);
    await settings().update("project", undefined, true);
    fake.stdin.end();
  }
}

exports.run = async () => {
  const said = await check();
  if (process.env.SCL_TEST_REPORT) fs.writeFileSync(process.env.SCL_TEST_REPORT, said);
  if (said !== "PASSED") throw new Error(said);
};
