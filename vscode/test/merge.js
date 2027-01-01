"use strict";
// Compare and merge in a real editor, with a stand-in for TIA Portal (workbench/python/fake_bridge.py): the buttons for
// OB, FB and FC, the software up from TIA, a conflict merged in the merge editor, and the PLC's own code beside the files.
const assert = require("assert");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const vscode = require("vscode");
const compareView = require("../compare");
const { networks } = require("../merge");
const diff = require("../media/merge-diff.js");

const PROJECT = "C:\\Projects\\Line1\\Line1.ap21";
const wait = ms => new Promise(done => setTimeout(done, ms));

exports.run = async function () {
  const note = text => fs.appendFileSync(process.env.SCL_TEST_REPORT, text + "\n");
  const root = path.join(vscode.workspace.workspaceFolders[0].uri.fsPath, "line");
  fs.rmSync(root, { recursive: true, force: true });
  fs.mkdirSync(root, { recursive: true });
  const fake = spawn("python3", [path.join(__dirname, "..", "..", "workbench", "python", "fake_bridge.py")], { stdio: ["pipe", "pipe", "ignore"] });
  try {
    // ---- the page: what each row offers ----
    const does = (row, other, careful) => compareView.operations({ file: "a.scl", ...row }, other, careful).map(o => o[0]).join();
    assert.deepStrictEqual(["here", "tia", "both", "only-here", "only-tia", "deleted", "gone", "same", "skipped", "removed", ""].map(status => does({ status, absent: status === "deleted" })),
      ["push,tia,none", "tia,push,none", "none,tia,push", "push,delete,none", "tia,drop,none", "drop,tia,none", "none,push,delete", "none", "none", "none", "none"]);
    assert.deepStrictEqual(["here", "both", "only-here", "only-tia"].map(status => does({ status }, {})), ["none,tia,mine", "none,tia,mine", "none,delete", "tia,none"]);  // another project is never written to
    assert.deepStrictEqual([does({ status: "only-here" }, undefined, true), does({ status: "only-here", library: true }), does({ status: "both", library: true }, {})], ["none,push,delete", "push,none", "none"]);
    const project = { into: "Line1.ap21", side: "PLC" }, labels = (row, other) => compareView.operations({ file: "a.scl", ...row }, other).map(o => o[4]).filter(Boolean).join();
    assert.deepStrictEqual(["tia", "only-tia", "gone", "same", "skipped"].map(status => does({ status }, project)), ["tia,none", "tia,none", "delete,none", "none", "none"]);
    assert.deepStrictEqual([labels({ status: "both" }), labels({ status: "only-here" }), labels({ status: "only-tia" }), labels({ status: "both" }, { side: "PLC" }), labels({ status: "gone" }, project), labels({ status: "same" })],
      ["Take TIA's,Keep mine", "Add to TIA,Delete mine", "Add to mine,Delete in TIA", "Take the PLC's,Keep mine", "Delete,Keep", ""]);
    assert.ok(networks({ blocks: [{ kind: "FB", name: "Pump", language: "LAD", networks: [{ number: 1, title: "Start", text: ["#run := #start;"] }] }] }).includes("// Network 1: Start\n#run := #start;"));

    const { url, token, home } = JSON.parse(await new Promise((done, no) => { fake.stdout.once("data", d => done(String(d))); fake.on("exit", () => no(new Error("no stand-in"))); }));
    process.env.PLC_BRIDGE_TOKEN = token;
    process.env.PLC_CODING_CREDENTIALS = path.join(home, "cfg", "credentials.json");
    const w = vscode.window, said = [], answers = [], asked = [];
    w.showErrorMessage = async text => { said.push(text); };
    w.showWarningMessage = async text => { said.push(text); };
    w.showInformationMessage = async (text, ...buttons) => { said.push(text); return buttons.includes("Use Merged Text") ? "Use Merged Text" : undefined; };
    w.showQuickPick = async (items, options) => { asked.push(options?.title); const list = await items, want = answers.shift(); return list.find(i => (i.label || i).includes(want)) || list[0]; };
    w.showInputBox = async options => options.value;
    let page, on, detail;
    const create = w.createWebviewPanel.bind(w);
    w.createWebviewPanel = (type, ...rest) => {
      const panel = create(type, ...rest);
      if (type !== "tiaScl.compare") return panel;
      const listen = panel.webview.onDidReceiveMessage.bind(panel.webview);
      Object.defineProperty(panel.webview, "onDidReceiveMessage", { value: (f, ...more) => { on = f; return listen(f, ...more); } });
      const post = panel.webview.postMessage.bind(panel.webview);
      Object.defineProperty(panel.webview, "postMessage", { value: m => { if (m.detail) detail = m.detail; return post(m); } });
      page = panel;
      return panel;
    };
    const settings = () => vscode.workspace.getConfiguration("tiaScl");
    await settings().update("bridge", url, true);
    await vscode.extensions.all.find(e => e.packageJSON.contributes?.commands?.some(c => c.command === "tiaScl.compareMerge")).activate();
    const run = async (name, ...args) => { const r = await vscode.commands.executeCommand(`tiaScl.${name}`, ...args); assert.ok(!r?.failed, `${name}: ${r?.failed}`); return r; };
    await settings().update("project", PROJECT, true);
    await run("setFolder", root);
    await run("projectSetup", ["PLC_1", "PLC_2"]);
    await run("plcAddress", { plc: "PLC_1" }, "192.168.0.1");
    await run("plcAddress", { plc: "PLC_2" }, "192.168.0.2");
    await run("addPlc", "Extra", "192.168.0.3");  // a PLC with its address
    const listed = () => JSON.parse(fs.readFileSync(path.join(root, "plc-project.json"), "utf8")).plcs.map(p => [p.name, p.bridge?.address].join(" "));
    assert.deepStrictEqual(listed(), ["PLC_1 192.168.0.1", "PLC_2 192.168.0.2", "Extra 192.168.0.3"]);
    note("a new PLC with an address: ok");
    await run("setTarget", "192.168.0.1", "PLCSIM");

    // ---- TIA project -> files ----
    const pulled = await run("pullSoftware", { plc: "PLC_1" });
    assert.ok(pulled.added.includes("tia-source/PLC_1/blocks/Motor.scl"), JSON.stringify(pulled));
    note("software up from the TIA project: ok");

    // ---- OB, FB, FC ----
    for (const [kind, name] of [["OB", "Main.scl"], ["FB", undefined], ["FC", undefined]]) {
      const made = await run(`new${kind}`, { ofPlc: "PLC_1" });
      assert.strictEqual(made.block.kind, kind);
      assert.ok(made.file.includes(path.join("tia-source", "PLC_1", "blocks", name || "")), made.file);
      fs.unlinkSync(made.file);
    }
    await vscode.commands.executeCommand("workbench.action.closeAllEditors");
    w.showInputBox = async options => options.title.includes("UDT") ? "Recipe" : options.value;
    const udt = await run("newUDT", { ofPlc: "PLC_1" });
    assert.ok(udt.file.endsWith(path.join("tia-source", "PLC_1", "types", "Recipe.udt")), udt.file);
    assert.ok(/^TYPE "Recipe"[\s\S]*END_STRUCT;[\s\S]*END_TYPE/.test(fs.readFileSync(udt.file, "utf8")));
    fs.unlinkSync(udt.file);
    note("new OB, FB, FC and data type: ok");

    // ---- a conflict, resolved in the panel ----
    const file = "tia-source/PLC_1/blocks/Motor.scl", motor = path.join(root, file), base = path.join(root, ".tia-sync", "base", file);
    const theirs = fs.readFileSync(motor, "utf8"), old = theirs.replace("start : Bool", "go : Bool");
    const conflict = () => { fs.writeFileSync(base, old); fs.writeFileSync(motor, old.replace("END_FUNCTION_BLOCK", "   // mine\nEND_FUNCTION_BLOCK")); };
    conflict();
    const status = () => /data-open="[^"]*Motor\.scl" data-status="([^"]*)"/.exec(page.webview.html)?.[1];
    await run("compareMerge", "project");
    assert.strictEqual(status(), "both");
    const mine = fs.readFileSync(motor, "utf8");
    await on({ select: file, checked: [] });
    assert.deepStrictEqual([detail.file, detail.mergeable, detail.mine, detail.theirs, detail.base], [file, true, mine, theirs, old]);
    const found = diff.parts(detail.base, detail.mine, detail.theirs);
    assert.deepStrictEqual([diff.open(found), found.filter(p => p.kind !== "same").map(p => p.kind).join()], [0, "theirs,mine"]);
    fs.writeFileSync(motor, mine + "\n// typed meanwhile\n");  // the file moved on: it is not replaced
    await on({ side: "text", file, text: diff.result(found), checked: [] });
    assert.deepStrictEqual([status(), fs.readFileSync(motor, "utf8")], ["both", mine + "\n// typed meanwhile\n"]);
    assert.ok(said.pop().includes("was changed since"));
    fs.writeFileSync(motor, mine);
    await on({ select: file, checked: [] });
    await on({ side: "text", file, text: diff.result(found), checked: [] });
    assert.ok(/start : Bool[\s\S]*\/\/ mine/.test(fs.readFileSync(motor, "utf8")));
    assert.strictEqual(status(), "here", said.join(" | "));
    assert.ok(page.webview.html.includes("All conflicts are resolved"));
    note("a conflict resolved in the panel: ok");

    // ---- the same in the merge editor ----
    conflict();
    await run("compareMerge", "project");
    await on({ side: "merge", file, checked: [] });
    const result = vscode.Uri.file(path.join(root, ".tia-sync", "merge", "result", file));
    let merged;
    for (let n = 0; n < 50; n++) {  // the editor merges by itself what does not collide
      merged = vscode.workspace.textDocuments.find(d => d.uri.fsPath === result.fsPath);
      if (merged && !merged.getText().includes("<<<<<<<")) break;
      await wait(100);
    }
    assert.ok(merged, "the merge editor did not open");
    note(`merged by itself: ${JSON.stringify(merged.getText())}`);
    assert.ok(merged.getText().includes("start : Bool") && merged.getText().includes("// mine"), merged.getText());
    assert.strictEqual(fs.readFileSync(motor, "utf8"), mine, "the source changed before it was asked");
    assert.ok(await merged.save());
    for (let n = 0; n < 50 && status() === "both"; n++) await wait(100);
    assert.strictEqual(status(), "here", said.join(" | "));
    assert.ok(/start : Bool[\s\S]*\/\/ mine/.test(fs.readFileSync(motor, "utf8")));
    await vscode.commands.executeCommand("workbench.action.closeAllEditors");
    note("a conflict merged in the merge editor: ok");

    // ---- take a side ----
    conflict();
    await run("compareMerge", "project");
    await on({ side: "tia", file, checked: [] });
    assert.deepStrictEqual([status(), fs.readFileSync(motor, "utf8")], ["same", theirs]);
    note("TIA's version taken: ok");

    // ---- the PLC's own code: uploaded, shown beside the files; the project stays ----
    conflict();
    const got = await run("compareMerge", "plc");
    assert.ok(got.compared?.rows.some(r => r.file === file && r.status === "both"), JSON.stringify(got).slice(0, 600));
    assert.strictEqual(settings().get("project"), PROJECT);
    assert.ok(page.webview.html.includes("PLC 192.168.0.1") && !page.webview.html.includes('id="deploy"'));
    await on({ side: "tia", file, checked: [] });
    assert.deepStrictEqual([status(), fs.readFileSync(motor, "utf8"), fs.readFileSync(base, "utf8")], ["same", theirs, old]);
    note("the PLC's code beside the files: ok");
    await on({ diff: file, status: "same" });

    // ---- the column between the sides: applied to several at once, and undone ----
    conflict();
    const own = "tia-source/PLC_1/blocks/Mine.scl", mineOnly = path.join(root, own), before = fs.readFileSync(motor, "utf8");
    fs.writeFileSync(mineOnly, 'FUNCTION "Mine" : Void\nBEGIN\n   "Gone".x := TRUE;\nEND_FUNCTION\n');
    await run("compareMerge", "last");
    for (const id of ["allmine", "alltheirs", "apply"]) assert.ok(page.webview.html.includes(`id="${id}"`), id);
    assert.ok(new RegExp(`data-open="${own}"[^>]*delete`).test(page.webview.html));
    await on({ apply: [{ file, side: "mine" }, { file: own, side: "mine" }], checked: [] });
    assert.ok(fs.existsSync(mineOnly) && !page.webview.html.includes('id="undo"'), "nothing changed, so nothing to undo");
    await run("compareMerge", "last");
    await on({ apply: [{ file, side: "tia" }, { file: own, side: "delete" }], checked: [] });
    assert.deepStrictEqual([fs.readFileSync(motor, "utf8"), fs.existsSync(mineOnly)], [theirs, false]);
    assert.ok(page.webview.html.includes("Undo (2 files)") && page.webview.html.includes("checked offline"), page.webview.html.slice(-3000));
    await on({ undo: true, checked: [] });
    assert.deepStrictEqual([fs.readFileSync(motor, "utf8"), fs.existsSync(mineOnly)], [before, true]);
    assert.ok(/With these choices PLC_1 has \d+ error/.test(page.webview.html), "the offline check's findings are shown");
    note("several objects at once, checked and undone: ok");

    // ---- both ways at once: one file from TIA, one into it ----
    conflict();
    await run("compareMerge", "project");
    const sync = await on({ apply: [{ file, side: "push" }, { file: own, side: "delete" }] });
    assert.deepStrictEqual([sync?.saved, sync?.conflicts, fs.existsSync(mineOnly)], [true, [], false], JSON.stringify(sync).slice(0, 700) + said.join(" | "));
    assert.ok(/here|same/.test(status()), status());
    note("synchronized both ways: ok");

    // ---- the PLC's program into a TIA project that exists ----
    answers.push("Into Line1.ap21");
    let into = await run("upload");
    assert.deepStrictEqual([into.device, into.same, asked.at(-1)], ["PLC_1", true, "Upload the software of the PLC at 192.168.0.1"]);
    await run("setTarget", "192.168.0.77", "PLCSIM");
    answers.push("Into Line1.ap21", "PLC_2");
    into = await run("upload");
    assert.ok(/no PLC has the address 192.168.0.77 in Line1.ap21/.test(asked.at(-1)), asked.at(-1));
    assert.strictEqual(into.device, "PLC_2");
    // the PLC runs something else: chosen in the compare window, object by object
    await run("setTarget", "192.168.0.1", "PLCSIM");
    fs.writeFileSync(path.join(home, "windows", "plc-differs"), "");
    const kept = fs.readFileSync(motor, "utf8");
    answers.push("Into Line1.ap21");
    into = await run("upload");
    assert.deepStrictEqual([into.saved, into.plan.replace, into.plan.add, into.plan.delete], [false, ["Motor"], ["Extra"], ["Conveyor"]]);
    const cells = name => { const [, state, ops, rest] = new RegExp(`<tr[^>]*data-status="([^"]*)"[^>]*data-name="${name}"[^>]*data-ops="([^"]*)"([\\s\\S]*?)</tr>`).exec(page.webview.html); return [state, JSON.parse(ops.replace(/&quot;/g, '"'))[0][0], /class="type">([^<]*)/.exec(rest)[1]]; };
    assert.deepStrictEqual(["Motor", "Extra", "Conveyor"].map(cells), [["tia", "tia", "FB"], ["only-tia", "tia", "FC"], ["gone", "delete", ""]]);  // the stand-in's Conveyor is an empty XML
    assert.ok(page.webview.html.includes("PLC_1 in Line1.ap21") && page.webview.html.includes('data-word="Write"') && !page.webview.html.includes('id="none"'));
    const theirMotor = "PLC_1/blocks/Motor.scl";
    await on({ select: theirMotor });
    assert.deepStrictEqual([detail.mergeable, /start : Bool/.test(detail.mine), /go : Bool/.test(detail.theirs)], [false, true, true]);
    const wrote = await on({ apply: [{ file: theirMotor, side: "tia" }] });
    assert.deepStrictEqual([wrote.saved, wrote.written], [true, [theirMotor]]);
    assert.ok(page.webview.html.includes("1 object written, compiled and saved") && /"\u2713|\u2713/.test(page.webview.html));
    assert.deepStrictEqual((await on({ apply: [{ file: theirMotor, side: "tia" }, { file: "PLC_1/blocks/Extra.scl", side: "tia" }] })).written, ["PLC_1/blocks/Extra.scl"]);
    assert.strictEqual(fs.readFileSync(motor, "utf8"), kept, "the person's own files play no part");
    fs.rmSync(path.join(home, "windows", "plc-differs"));
    note("an upload compared, and written object by object: ok");
    await run("setTarget", "192.168.0.77", "PLCSIM");
    answers.push("Into another", "Line1", "As a new station");
    assert.strictEqual((await run("upload")).saved, true);
    assert.strictEqual(settings().get("project"), PROJECT);
    await run("setTarget", "192.168.0.1", "PLCSIM");
    note("uploaded into an existing project: ok");

    // ---- PLCs that TIA calls something else: found by the address, and the PLC is not asked for twice ----
    const named = path.join(path.dirname(root), "named");
    fs.rmSync(named, { recursive: true, force: true });
    for (const plc of ["north", "south"]) fs.mkdirSync(path.join(named, plc), { recursive: true });
    fs.writeFileSync(path.join(named, "plc-project.json"), JSON.stringify({ version: 1, sourceFolder: ".", plcs: [
      { name: "north", bridge: { address: "192.168.0.1" } }, { name: "south", bridge: { address: "192.168.0.9" } }] }));
    fs.writeFileSync(path.join(named, "south", "Other.scl"), 'FUNCTION "Other" : Void\nBEGIN\nEND_FUNCTION\n');
    await run("setFolder", named);
    await run("setTarget", "192.168.0.1", "PLCSIM");
    await settings().update("device", "PLC_1", vscode.ConfigurationTarget.Workspace);  // as the question of before left it
    asked.length = 0;
    const north = await run("pullSoftware");
    assert.deepStrictEqual([asked, north.added.includes("north/blocks/Motor.scl"), fs.existsSync(path.join(named, "PLC_1"))], [[], true, false]);
    answers.push("PLC_2");
    await run("pullSoftware", { plc: "south" });  // code of its own: compared, and nothing is copied
    assert.deepStrictEqual(asked, ["Which PLC of the TIA project is south?"]);
    assert.deepStrictEqual(fs.readdirSync(path.join(named, "south"), { recursive: true }).map(f => path.basename(String(f))).sort(), ["Default tag table.xml", "Other.scl", "tags"]);  // the table every PLC has
    assert.ok(page.webview.html.includes("south/Other.scl"));
    asked.length = 0;
    await run("compareMerge", "project");
    assert.deepStrictEqual(asked, []);
    assert.deepStrictEqual(JSON.parse(fs.readFileSync(path.join(named, "plc-project.json"), "utf8")).plcs.map(p => p.tia), ["PLC_1", "PLC_2"]);
    fs.mkdirSync(path.join(named, "PLC_1", "blocks"), { recursive: true });
    const { strays, read } = require("../project"), names = () => [read(named).plcs.map(p => p.name).join(), strays(named).map(s => s.name).join()];
    assert.deepStrictEqual(names(), ["north,south", "PLC_1"]);
    await run("strayPlc", { stray: { name: "PLC_1" } }, "add");
    assert.deepStrictEqual(names(), ["north,south,PLC_1", ""]);
    note("PLCs with other names in TIA, and a folder that is no PLC: ok");
    assert.deepStrictEqual(said.filter(t => /fail|error|refused/i.test(t)), []);
    note("PASSED");
  } catch (error) {
    note(`FAILED: ${error.stack}`);
    throw error;
  } finally {
    fake.stdin.end();
  }
};
