"use strict";
// The extension's tools as another AI program meets them: through python/editor_mcp.py, on a project of two PLCs, with
// the calls an agent gets right and the ones it gets wrong. What it is told has to lead on. No AI, TIA or PLC. Run like sanitizer.js.
const assert = require("assert");
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");
const vscode = require("vscode");

const EXAMPLE = path.join(__dirname, "..", "..", "examples", "two-plcs"), GUIDE = path.join(__dirname, "..", "guide");
const settings = () => vscode.workspace.getConfiguration("tiaScl");

async function check(note) {
  const base = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "mcp-"))), root = path.join(base, "line"), made = path.join(base, "made");
  for (const name of ["north", "south", "shared", "tests"]) fs.cpSync(path.join(EXAMPLE, name), path.join(root, name), { recursive: true });
  fs.writeFileSync(path.join(root, "plc-project.json"), JSON.stringify({ version: 1, sourceFolder: ".", libraries: ["shared/scale"],
    plcs: [{ name: "north", folder: "north" }, { name: "south", folder: "south", libraries: ["library:tcpstd"] }] }));
  process.env.XDG_CONFIG_HOME = path.join(base, "config");
  const G = vscode.ConfigurationTarget.Global;
  let relay;
  try {
    await settings().update("python", process.env.SCL_TEST_PYTHON, G);
    await settings().update("softplcPort", 14971, G);  // a person's simulations may run on this machine
    await vscode.extensions.getExtension("local.tia-scl").activate();
    await vscode.commands.executeCommand("tiaScl.setFolder", root);
    const connect = async () => {
      const said = JSON.parse(await vscode.commands.executeCommand("tiaScl.copyMcp")).mcpServers["plc-proof"];
      relay?.stdin.end();
      relay = spawn(said.command, said.args);
      let out = "", id = 0;
      relay.stdout.on("data", data => { out += data; });
      return async (method, params) => {
        const mine = ++id;
        relay.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: mine, method, params }) + "\n");
        for (let n = 0; n < 800; n++) {
          const found = out.split("\n").slice(0, -1).map(l => JSON.parse(l)).find(m => m.id === mine);
          if (found) return found;
          await new Promise(done => setTimeout(done, 50));
        }
        throw new Error(`no answer to ${method} ${JSON.stringify(params)}`);
      };
    };
    let rpc = await connect();
    const text = async (name, args = {}) => { const { result } = await rpc("tools/call", { name, arguments: args }); return [!!result.isError, result.content[0].text]; };
    const good = async (name, args) => { const [bad, said] = await text(name, args); assert.ok(!bad, `${name} ${JSON.stringify(args)}: ${said}`); return said.startsWith("{") ? JSON.parse(said) : said; };
    const refused = async (name, args, why) => { const [bad, said] = await text(name, args); assert.ok(bad, `${name} ${JSON.stringify(args)} was not refused: ${said}`); assert.match(said, why); };

    // ---- what an agent reads before its first call ----
    const { result: hello } = await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {} }), { result: { tools } } = await rpc("tools/list");
    const tool = name => tools.find(t => t.name === name);
    assert.strictEqual(hello.serverInfo.name, "plc-proof");
    for (const must of ["project_status", "guide", "verify", "PLCSIM counts as a PLC", "Never answer a confirmation", "not when nothing would ask"]) assert.ok(hello.instructions.includes(must), must);
    assert.ok(tools.every(t => t.description && t.inputSchema.additionalProperties === false));
    assert.deepStrictEqual(tools.filter(t => !t.annotations.readOnlyHint).map(t => t.name).sort(), ["compile_in_tia", "deploy", "simulation", "write_simulation_value"]);
    for (const must of ["within", "+-", "tests/<PLC>/", "=="]) assert.ok(tool("run_tests").description.includes(must), must);
    for (const named of hello.instructions.match(/\b[a-z]+_[a-z_]+\b/g)) assert.ok(tool(named), `the instructions name ${named}`);
    for (const [topic] of [["tests"], ["blocks"], ["fixes"], ["tia"]]) assert.strictEqual(await good("guide", { topic }), fs.readFileSync(path.join(GUIDE, `${topic}.md`), "utf8"));

    // ---- the way it is meant ----
    const status = await good("project_status");
    assert.deepStrictEqual(status.plcs.map(p => [p.name, p.sources]), [["north", "north"], ["south", "south"]]);
    assert.strictEqual((await good("verify")).passed, true);
    const listed = await good("list_variables", { plc: "north", contains: "level.r" });
    assert.deepStrictEqual(listed.items, [{ name: '"Level"."raw"', type: "Int" }]);
    assert.ok((await good("list_variables", { plc: "north", contains: "PumpRun" })).items[0].address.startsWith("%Q"));

    // ---- the language server ----
    for (const must of ["find_symbol", "check_file after each change", "read_ladder"]) assert.ok(hello.instructions.includes(must), must);
    const value = await good("find_symbol", { name: '"Level".value', file: "north/Main.scl" });
    assert.ok(value.declared.startsWith("north/Level.db:") && value.used.some(u => u.startsWith("north/blocks/Limits.xml:")) && !value.used.some(u => u.startsWith("south/")), JSON.stringify(value));
    assert.deepStrictEqual((await good("find_symbol", { name: "Tank" })).called_by, ["Main"]);
    await refused("find_symbol", { name: '"Level".value' }, /several PLCs have.*north\/Level\.db, south\/Level\.db/);
    await refused("find_symbol", { name: "Tnk" }, /not declared in the project/);
    await refused("find_symbol", { name: "#raw" }, /give file and a line/);
    assert.match(await good("read_ladder", { file: "north/blocks/Limits.xml" }), /"Status"\.high := \("Level"\.value >= 80\.0\)/);
    assert.ok((await good("code_outline", { contains: "pump" })).tags.some(t => t.startsWith('"PumpRun" : Bool %Q')));
    assert.ok((await good("code_outline", { file: "north/Tank.scl" })).blocks[0].declares.some(d => d.startsWith("average: Real")));
    const level = path.join(root, "north", "Level.db"), kept = fs.readFileSync(level, "utf8");
    fs.writeFileSync(level, kept.replace("value", "worth"));
    assert.ok((await good("check_file", { file: "north/Level.db" })).findings_there.some(f => f.startsWith("north/blocks/Limits.xml:")));
    fs.writeFileSync(level, kept);
    assert.deepStrictEqual((await good("check_file", { file: "north/Level.db" })).findings_there, []);
    await refused("check_file", { file: "../x.scl" }, /not a file of the project/);

    // ---- wrong arguments ----
    await refused("run_tests", { scripts: "tests/north/level.txt" }, /scripts: a list, such as/);
    await refused("run_tests", { scripts: [1] }, /scripts\[0\]: a text is wanted/);
    await refused("read_values", { names: ['"Level".value'], plc: "north", source: "real" }, /source: simulation, plc; not "real"/);  // not the simulation's values as if they were the PLC's
    await refused("read_values", { names: [], plc: "north" }, /1 to 200 entries/);
    await refused("read_values", { names: ['"Level".value'], plc: "north", source: "plc" }, /north has no address/);
    await refused("read_values", { names: ['"Level".value'], plc: "north" }, /call simulation with action start/);
    await refused("simulation", { action: "run", plc: "north" }, /action: start, stop/);
    await refused("profile_program", {}, /say which PLC: north, south/);
    await refused("show_in_editor", { what: "file", file: "north/Tank.scl", line: 0 }, /line: 1 or more/);
    await refused("show_in_editor", { what: "ladder", file: "north/Tank.scl" }, /not a LAD\/FBD block/);  // it said "is open"
    await refused("show_in_editor", { what: "monitor" }, /say which PLC/);  // it asked on the screen
    await refused("list_variables", { plc: "west" }, /there is no PLC "west": north, south/);
    assert.match(await good("show_in_editor", { what: "ladder", file: "north/blocks/Limits.xml" }), /is open in the editor/);
    assert.ok(vscode.window.tabGroups.all.some(g => g.tabs.some(t => t.label.includes("Limits"))), "the ladder view is not there");

    // ---- test scripts ----
    const script = (name, steps) => { fs.writeFileSync(path.join(root, "tests", name), steps); return { scripts: [`tests/${name}`] }; };
    await refused("run_tests", script("mine.txt", "wait 0.1\n"), /tests\/<PLC>\/ \(north, south\)/);
    fs.unlinkSync(path.join(root, "tests", "mine.txt"));
    const run = async steps => (await good("run_tests", script("north/mine.txt", steps))).scripts[0];
    assert.match((await run('set "Cmd".start := true\n')).error, /line 1: expected set NAME = VALUE/);
    assert.strictEqual((await run('set "Cmd".start = true\nexpect "Level".value > 1\n')).passed, true);  // it waits up to a second
    assert.strictEqual((await run('set "Cmd".start = true\nexpect "Level".value > 1 within 0\n')).passed, false);
    fs.unlinkSync(path.join(root, "tests", "north", "mine.txt"));

    // ---- the simulation ----
    assert.match((await good("simulation", { action: "load_changes", plc: "north" })).next, /call start/);
    assert.strictEqual((await good("simulation", { action: "start", plc: "north" })).state, "run");
    const read = await good("read_values", { names: ['"Level".value', '"Level"', "%Q0.0"], plc: "north" });
    assert.strictEqual(read.read_from, "the simulation on this machine");
    assert.deepStrictEqual(Object.keys(read.values), ['"Level".value']);
    for (const why of Object.values(read.errors)) assert.match(why, /list_variables gives the names/);
    await refused("write_simulation_value", { name: '"Nope".x', value: 1, plc: "north" }, /list_variables gives the names/);
    await refused("write_simulation_value", { name: '"Level".raw', value: 99999, plc: "north" }, /does not fit the variable's type/);
    await good("write_simulation_value", { name: listed.items[0].name, value: 5, plc: "north" });  // a listed name works as it is

    // ---- what the person has not saved stays so, and is said ----
    const file = path.join(root, "north", "Tank.scl"), document = await vscode.workspace.openTextDocument(file), was = fs.readFileSync(file, "utf8");
    const edit = new vscode.WorkspaceEdit(); edit.insert(document.uri, new vscode.Position(0, 0), "nonsense\n");
    await vscode.workspace.applyEdit(edit);
    for (const [name, args] of [["check_program"], ["verify"], ["run_tests"], ["simulation", { action: "load_changes", plc: "north" }]])
      assert.deepStrictEqual((await good(name, args)).unsaved_in_editor, ["north/Tank.scl"], name);
    assert.deepStrictEqual([document.isDirty, fs.readFileSync(file, "utf8")], [true, was]);
    await vscode.window.showTextDocument(document);
    await vscode.commands.executeCommand("workbench.action.files.revert");
    fs.writeFileSync(file, was.replace(/#\w+ :=/, "#nixda :="));
    const broken = await good("verify");
    assert.deepStrictEqual([broken.passed, broken.check.findings.items[0].file, broken.tests], [false, "north/Tank.scl", "not run: the check failed"]);
    assert.match((await good("simulation", { action: "stop", plc: "north" })).next, /older program than the files/);
    fs.writeFileSync(file, was);
    assert.ok((await good("profile_program", { plc: "north" })).blocks.every(b => !b.file || !path.isAbsolute(b.file)));
    await good("simulation", { action: "off", plc: "north" });
    // ---- does the PLC run these files: without TIA Portal, and honest when nobody answers ----
    assert.strictEqual((await good("check_source_version", { plc: "north" })).result, "no source version");
    await refused("check_source_version", {}, /say which PLC/);
    const added = require("child_process").spawnSync(process.env.SCL_TEST_PYTHON || (process.platform === "win32" ? "python" : "python3"),
      [path.join(__dirname, "..", "..", "workbench", "python", "vscode_bridge.py"), "source-version", "--root", root, "--device", "north", "--add"], { encoding: "utf8" });
    assert.strictEqual(added.status, 0, added.stderr);
    const version = await good("check_source_version", { plc: "north" });
    assert.ok(version.result === "the PLC was not read" && version.files === version.last_pushed && !("plc_says" in version), JSON.stringify(version));
    for (const [name, args] of [["compile_in_tia", {}], ["compare_with_tia", { plc: "north" }], ["deploy", { plc: "north" }]]) await refused(name, args, /no TIA project is chosen/);
    assert.strictEqual((await good("deploy_status")).state, "none");

    // ---- the guides are right: their blocks compile, their script's steps are steps ----
    fs.mkdirSync(path.join(made, "tests"), { recursive: true });
    for (const [, name, code] of fs.readFileSync(path.join(GUIDE, "blocks.md"), "utf8").replaceAll("\r\n", "\n").matchAll(/```scl (\S+)\n([\s\S]*?)```/g)) fs.writeFileSync(path.join(made, name), code);
    assert.strictEqual(fs.readdirSync(made).length, 7);
    fs.writeFileSync(path.join(made, "tests", "motor.txt"), 'set "Cmd".start = true\nexpect "Motor_DB".running == false within 0\nexpect "Motor_DB".running == true\nset "Cmd".wanted.speed = 2000.0\nwait 0.1\nexpect "Cmd".wanted.speed ~ 1500 +- 0.1 within 0\n');
    await vscode.commands.executeCommand("tiaScl.setFolder", made);
    rpc = await connect();
    const own = await good("verify");
    assert.deepStrictEqual([own.passed, own.check.findings.items, own.tests.summary], [true, [], "1/1 scripts passed"], JSON.stringify(own));
    const steps = /```\n([\s\S]*?)```/.exec(fs.readFileSync(path.join(GUIDE, "tests.md"), "utf8").replaceAll("\r\n", "\n"))[1];
    fs.writeFileSync(path.join(made, "tests", "motor.txt"), steps);
    assert.ok(!(await good("run_tests")).scripts[0].error);  // it may fail here, but every line is understood
    // ---- the rules for a folder ----
    assert.strictEqual((await vscode.commands.executeCommand("tiaScl.addAgents")).made, true);
    fs.writeFileSync(path.join(made, "AGENTS.md"), "mine");
    assert.strictEqual((await vscode.commands.executeCommand("tiaScl.addAgents")).made, false);
    assert.strictEqual(fs.readFileSync(path.join(made, "AGENTS.md"), "utf8"), "mine");
    for (const named of fs.readFileSync(path.join(GUIDE, "AGENTS.md"), "utf8").match(/`[a-z]+_[a-z]+`/g)) assert.ok(tool(named.slice(1, -1)), `AGENTS.md names ${named}`);
    note(`${tools.length} tools, ${JSON.stringify(tools).length + hello.instructions.length} characters`);
  } finally {
    relay?.stdin.end();
    for (const key of ["python", "softplcPort"]) await settings().update(key, undefined, G);
    await vscode.commands.executeCommand("workbench.action.closeAllEditors");
    fs.rmSync(base, { recursive: true, force: true });
  }
}

exports.run = async () => {
  const notes = [];
  let failed;
  try { await check(text => notes.push(text)); notes.push("PASSED"); } catch (error) { failed = error; notes.push(`FAILED: ${error.stack}`); }
  if (process.env.SCL_TEST_REPORT) fs.writeFileSync(process.env.SCL_TEST_REPORT, notes.join("\n"));
  if (failed) throw failed;
};
