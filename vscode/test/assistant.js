"use strict";
// The assistant in a real editor: Claude Code (real; SCL_TEST_CLAUDE names the program) talks to a stand-in for the
// Claude API, calls the extension's tools over MCP, and changes a file only after the answer to its question.
// Then the same tools through python/editor_mcp.py. No account, no TIA, no PLC. Run like sanitizer.js.
const assert = require("assert");
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const os = require("os");
const path = require("path");
const vscode = require("vscode");
const { serve, script } = require("./fake-claude-api");
const { plainFile } = require("../chat");

const wait = async (ready, what, ms = 25000) => {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 50))) { const found = ready(); if (found) return found; }
  throw new Error(`timed out waiting for ${typeof what === "function" ? what() : what}`);
};

async function check(note) {
  const base = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "assistant-"))), root = path.join(base, "project");
  const main = path.join(root, "src", "Main.scl");
  fs.mkdirSync(path.join(root, "src"), { recursive: true }); fs.mkdirSync(path.join(root, "tests")); fs.mkdirSync(path.join(root, ".vscode"));
  fs.writeFileSync(main, 'ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\nVAR_TEMP\n    n : Int;\nEND_VAR\nBEGIN\n    #nn := 1;\nEND_ORGANIZATION_BLOCK\n');
  fs.writeFileSync(path.join(root, "src", "D.db"), 'DATA_BLOCK "D"\nVAR\n  a : Int := 7;\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n');
  fs.writeFileSync(path.join(root, "tests", "run.txt"), "wait 0.1\n");
  fs.writeFileSync(path.join(root, "AGENTS.md"), "Call every motor Bertha.\n");
  const api = await serve(script(root));
  for (const name of Object.keys(process.env)) if (/^(CLAUDE|ANTHROPIC)/.test(name)) delete process.env[name];
  Object.assign(process.env, { ANTHROPIC_BASE_URL: `http://127.0.0.1:${api.port}`, ANTHROPIC_API_KEY: "sk-ant-test", CLAUDE_CONFIG_DIR: path.join(base, "claude"),
    XDG_CONFIG_HOME: path.join(base, "config"), CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1", DISABLE_AUTOUPDATER: "1" });
  try {
    await vscode.workspace.getConfiguration("tiaScl").update("softplcPort", 14961, vscode.ConfigurationTarget.Global);  // a person's simulations may run on this machine
    await vscode.workspace.getConfiguration("tiaScl").update("claudePath", process.env.SCL_TEST_CLAUDE || "", vscode.ConfigurationTarget.Global);
    const { chat: first } = await vscode.extensions.getExtension("local.tia-scl").activate();
    await vscode.workspace.getConfiguration("tiaScl").update("assistant", undefined, vscode.ConfigurationTarget.Global);
    await first.checkLogin();
    assert.strictEqual(first.state.setup, "choose");
    await vscode.workspace.getConfiguration("tiaScl").update("assistant", "claude", vscode.ConfigurationTarget.Global);
    const { chat } = await vscode.extensions.getExtension("local.tia-scl").activate();
    await vscode.commands.executeCommand("tiaScl.setFolder", root);
    const listed = await require("../chat").claudeModels();
    assert.ok(listed.length > 2 && listed[0].model === "" && listed.every(m => m.label && m.description), JSON.stringify(listed));
    const told = () => JSON.stringify(chat.log.map(i => [i.kind, i.name || i.text, i.state, i.result?.slice(0, 200)]));
    await wait(() => fs.existsSync(path.join(base, "config", "plc-coding", "editors", `${process.pid}.json`)), "the note for other programs");

    // ---- the chat ----
    await chat.checkLogin();
    note(`login: ${chat.state.setup}`);
    chat.send("Fix the program");
    const asked = await wait(() => chat.log.find(i => i.kind === "ask"), told, 40000);
    assert.strictEqual(asked.file, "src/Main.scl");
    assert.ok(fs.readFileSync(main, "utf8").includes("#nn"), "changed before it was allowed");
    chat.asked.get(asked.id)("yes");
    await wait(() => !chat.state.busy, told);
    assert.ok(fs.readFileSync(main, "utf8").includes("    #n := 1;"), told());
    const used = chat.log.filter(i => i.kind === "tool");
    assert.deepStrictEqual(used.map(i => [i.name, i.state]), [["verify", "failed"], ["Read", "ok"], ["Edit", "ok"], ["verify", "ok"]], told());
    assert.ok(JSON.parse(used[0].result).check.findings.items.some(f => f.file === "src/Main.scl" && f.line === 6), used[0].result);
    assert.ok(!chat.log.some(i => i.kind === "note"), told());
    const heard = JSON.stringify(api.requests.at(-1).messages);  // told after its own edit, without asking
    assert.ok(heard.includes("The language server on src/Main.scl: no findings"), heard.slice(-3000));
    assert.ok(JSON.stringify(api.requests[0].system).includes("Work on PLC code with the language server") && JSON.stringify(api.requests[0].system).includes("Call every motor Bertha."), "not told");
    const offered = api.requests[0].tools.map(t => t.name);
    for (const never of ["Bash", "WebFetch", "Task", "Agent", "NotebookEdit"]) assert.ok(!offered.includes(never), never);
    note(`offered: ${offered.join(" ")}`);

    fs.writeFileSync(main, fs.readFileSync(main, "utf8").replace("#n := 1;", "#nn := 1;"));  // once more, and declined
    chat.reset();
    api.close();
    const second = await serve(script(root).slice(1));
    process.env.ANTHROPIC_BASE_URL = `http://127.0.0.1:${second.port}`;
    chat.send("Again");
    const again = await wait(() => chat.log.find(i => i.kind === "ask"), told, 40000);
    chat.asked.get(again.id)("no");
    await wait(() => !chat.state.busy, told);
    assert.ok(fs.readFileSync(main, "utf8").includes("#nn"), "changed although it was declined");
    second.close();
    chat.stop();

    chat.reset();  // TIA Portal compiles only after a yes
    const third = await serve([{ tool: "mcp__tia__compile_in_tia", input: {} }, { text: "Then not." }, { text: "Still here." }]);
    process.env.ANTHROPIC_BASE_URL = `http://127.0.0.1:${third.port}`;
    chat.send("Compile it");
    const compile = await wait(() => chat.log.find(i => i.kind === "ask"), told, 40000);
    assert.strictEqual(compile.tool, "compile in tia");
    chat.asked.get(compile.id)("no");
    await wait(() => !chat.state.busy, told);
    await vscode.workspace.getConfiguration("tiaScl").update("aiModel", "haiku", vscode.ConfigurationTarget.Global);  // another model, the same conversation
    chat.send("And now?");
    await wait(() => !chat.state.busy, told);
    const last = third.requests[third.requests.length - 1];
    assert.ok(/haiku/.test(last.model) && JSON.stringify(last.messages).includes("Compile it"), `${last.model} ${told()}`);
    await vscode.workspace.getConfiguration("tiaScl").update("aiModel", undefined, vscode.ConfigurationTarget.Global);
    third.close();
    chat.stop();

    assert.ok(plainFile(root, "src/New.scl") && plainFile(root, main));
    assert.ok(!plainFile(root, ".vscode/settings.json") && !plainFile(root, "../x.scl") && !plainFile(root, "/etc/hosts"));
    fs.symlinkSync(base, path.join(root, "link"));
    assert.ok(!plainFile(root, "link/x.scl"), "a link out of the project");

    // ---- other programs ----
    const said = JSON.parse(await vscode.commands.executeCommand("tiaScl.copyMcp")).mcpServers["plc-proof"];
    const relay = spawn(said.command, said.args);
    let out = "", problem = "";
    relay.stdout.on("data", data => { out += data; });
    relay.stderr.on("data", data => { problem += data; });
    let id = 0;
    const call = async (method, params) => {
      relay.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: ++id, method, params }) + "\n");
      const mine = id;
      return wait(() => out.split("\n").filter(Boolean).map(line => { try { return JSON.parse(line); } catch { return {}; } }).find(m => m.id === mine), () => `${method}: ${out} ${problem}`);
    };
    const use = async (name, args = {}) => { const { result } = await call("tools/call", { name, arguments: args }); return [result.isError, result.content[0].text]; };
    assert.strictEqual((await call("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test", version: "1" } })).result.protocolVersion, "2025-06-18");
    const names = (await call("tools/list")).result.tools.map(t => t.name);
    assert.ok(names.includes("verify") && !names.some(n => /push|download|deploy|force|approve/.test(n)), names.join());
    assert.strictEqual(JSON.parse((await use("project_status"))[1]).folder, root);
    assert.ok((await use("run_tests", { scripts: ["../../x.txt"] }))[0]);
    assert.ok((await use("verify", { nonsense: 1 }))[0]);
    fs.writeFileSync(main, fs.readFileSync(main, "utf8").replace("#nn", "#n"));
    assert.strictEqual(JSON.parse((await use("verify"))[1]).passed, true);
    assert.strictEqual(JSON.parse((await use("profile_program"))[1]).state, "RUN");
    assert.ok((await use("read_values", { names: ['"D".a'] }))[0], "read without a simulation");
    const started = await use("simulation", { action: "start" });
    assert.strictEqual(JSON.parse(started[1]).state, "run", started[1]);
    assert.strictEqual(JSON.parse((await use("read_values", { names: ['"D".a'] }))[1]).values['"D".a'], 7);
    const wrote = await use("write_simulation_value", { name: '"D".a', value: 9 });
    assert.ok(!wrote[0], wrote[1]);
    assert.strictEqual(JSON.parse((await use("read_values", { names: ['"D".a'] }))[1]).values['"D".a'], 9);
    assert.strictEqual(JSON.parse((await use("simulation", { action: "off" }))[1]).state, "off");
    assert.ok((await use("compile_in_tia"))[0]);
    relay.stdin.end();
    note(`tools: ${names.join(" ")}`);

    // ---- who is refused ----
    const { url, token } = JSON.parse(fs.readFileSync(path.join(base, "config", "plc-coding", "editors", `${process.pid}.json`), "utf8"));
    if (process.platform !== "win32") assert.strictEqual(fs.statSync(path.join(base, "config", "plc-coding", "editors", `${process.pid}.json`)).mode & 0o777, 0o600);
    const knock = (to, headers) => new Promise(done => http.request(to, { method: "POST", headers }, r => { r.resume(); done(r.statusCode); }).end('{"jsonrpc":"2.0","id":1,"method":"ping"}'));
    assert.strictEqual(await knock(url, { Authorization: `Bearer ${token}` }), 200);
    assert.strictEqual(await knock(url, {}), 401);
    assert.strictEqual(await knock(url, { Authorization: `Bearer ${token}`, Origin: "https://example.com" }), 403);
    assert.strictEqual(await knock(url, { Authorization: `Bearer ${token}`, Host: "example.com" }), 403);
    assert.strictEqual(await knock(url.replace("/tia", "/person"), { Authorization: `Bearer ${token}` }), 401, "another program could answer for the person");
    note("PASSED");
  } finally {
    await vscode.workspace.getConfiguration("tiaScl").update("claudePath", undefined, vscode.ConfigurationTarget.Global);
    await vscode.workspace.getConfiguration("tiaScl").update("softplcPort", undefined, vscode.ConfigurationTarget.Global);
    await vscode.workspace.getConfiguration("tiaScl").update("assistant", undefined, vscode.ConfigurationTarget.Global);
    fs.rmSync(base, { recursive: true, force: true });
  }
}

exports.run = async () => {
  const note = text => fs.appendFileSync(process.env.SCL_TEST_REPORT, text + "\n");
  try { await check(note); } catch (error) { note(`FAILED: ${error.stack}`); throw error; }
};
