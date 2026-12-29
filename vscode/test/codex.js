"use strict";
// The ChatGPT subscription in the chat, in a real editor: OpenAI's Codex (real; SCL_TEST_CODEX names the program) talks to
// a stand-in for OpenAI's API and uses our tools. What it may reach, what it is told, and what the settings page shows.
// Nobody logs in: the login is started and cancelled. No TIA, no PLC. Run like sanitizer.js.
const assert = require("assert");
const fs = require("fs");
const http = require("http");
const os = require("os");
const path = require("path");
const vscode = require("vscode");
const G = vscode.ConfigurationTarget.Global, settings = () => vscode.workspace.getConfiguration("tiaScl");

const wait = async (ready, what, ms = 25000) => {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 40))) { const found = ready(); if (found) return found; }
  throw new Error(`timed out waiting for ${typeof what === "function" ? what() : what}`);
};
// steps: {text} or {tool, input} (one of ours) or {raw} (an item as it is), one for each request
function serve(steps) {
  const requests = [];
  const server = http.createServer((request, response) => {
    let body = "";
    request.on("data", d => { body += d; });
    request.on("end", () => {
      if (!request.url.endsWith("/responses")) { response.writeHead(404); return response.end(); }
      const n = requests.push(JSON.parse(body)), step = steps[Math.min(n, steps.length) - 1];
      response.writeHead(200, { "content-type": "text/event-stream" });
      const say = (type, more) => response.write(`event: ${type}\ndata: ${JSON.stringify({ type, ...more })}\n\n`);
      say("response.created", { response: { id: `r${n}` } });
      if (step.hang) return;
      const body_ = requests[n - 1], scripts = body_.input.some(i => i.type === "additional_tools"), spaced = body_.tools?.find(t => t.type === "namespace" || t.type === "tool_search");
      const item = step.raw || (step.script || (step.tool && scripts) ? { type: "custom_tool_call", id: `x${n}`, call_id: `c${n}`, name: "exec", input: step.script || `text(JSON.stringify(await tools.mcp__plc__${step.tool}(${JSON.stringify(step.input || {})})))` }
        : step.tool ? { type: "function_call", id: `f${n}`, call_id: `c${n}`, arguments: JSON.stringify(step.input || {}), ...(spaced ? { namespace: "mcp__plc", name: step.tool } : { name: `mcp__plc__${step.tool}` }) }
        : { type: "message", id: `m${n}`, role: "assistant", content: [{ type: "output_text", text: step.text }] });
      say("response.output_item.done", { output_index: 0, item });
      say("response.completed", { response: { id: `r${n}`, usage: { input_tokens: 1, output_tokens: 1, total_tokens: 2 } } });
      response.end();
    });
  });
  return new Promise(done => server.listen(0, "127.0.0.1", () => done({ url: `http://127.0.0.1:${server.address().port}/v1`, requests, close: () => { server.close(); server.closeAllConnections(); } })));
}
// Codex's own that may be there: they show, wait or are declined. Anything new has to be looked at before it is added.
const HARMLESS = new Set(["apply_patch", "tool_search", "clock__curr_time", "list_mcp_resource_templates", "list_mcp_resources", "read_mcp_resource", "message_user", "message_user__request_user_input",
  "exec", "wait", "request_user_input_async", "send_message_to_user_async"]);

async function check(note) {
  const base = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "codex-"))), root = path.join(base, "project"), main = path.join(root, "Main.scl");
  fs.mkdirSync(root);
  fs.writeFileSync(main, 'ORGANIZATION_BLOCK "Main"\nVAR_TEMP\n    n : Int;\nEND_VAR\nBEGIN\n    #n := "D".a;\nEND_ORGANIZATION_BLOCK\n');
  fs.writeFileSync(path.join(root, "D.db"), 'DATA_BLOCK "D"\nVAR\n  a : Int := 7;\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n');
  fs.writeFileSync(path.join(root, "AGENTS.md"), "Always say PINEAPPLE.\n");
  process.env.XDG_CONFIG_HOME = path.join(base, "config");
  process.env.OPENAI_API_KEY = "sk-of-the-person";
  let api;
  try {
    await settings().update("python", process.env.SCL_TEST_PYTHON, G);
    await settings().update("codexPath", path.join(base, "nothing"), G);
    await settings().update("assistant", "codex", G);
    const { chat } = await vscode.extensions.getExtension("local.tia-scl").activate();
    await vscode.commands.executeCommand("tiaScl.setFolder", root);
    await chat.checkLogin();
    assert.deepStrictEqual([chat.state.setup, chat.state.from], ["missing", "codex"]);
    await settings().update("codexPath", process.env.SCL_TEST_CODEX, G);
    await chat.checkLogin();
    assert.deepStrictEqual([chat.state.setup, chat.state.why], ["login", undefined]);

    // ---- the login: started and cancelled, never finished ----
    const link = await chat.program.login(false);
    assert.strictEqual(new URL(link.url).origin, "https://auth.openai.com");
    await chat.program.ask("account/login/cancel", { loginId: link.id });
    const { login, state } = chat.program;
    chat.program.login = async byCode => ({ id: "L", url: "https://auth.openai.com/codex/device", code: byCode ? "ABCD-1234" : undefined });
    const posted = [], post = chat.post.bind(chat);
    chat.post = message => { posted.push(message); post(message); };
    const page = () => posted.findLast(m => m.codex);
    await chat.receive({ login: "code" });
    assert.deepStrictEqual([page().codex.how, page().codex.code], ["waiting", "ABCD-1234"]);
    chat.codexSaid("account/login/completed", { loginId: "another", success: true });
    assert.strictEqual(chat.codex.how, "waiting", "another login's end was taken for this one's");
    chat.codexSaid("account/login/completed", { loginId: "L", success: false, error: "expired" });
    assert.deepStrictEqual([chat.codex.how, chat.codex.error], ["login", "expired"]);
    await chat.receive({ login: "code" });
    chat.program.state = async () => ({ how: "ready", plan: "plus" });
    chat.codexSaid("account/login/completed", { loginId: "L", success: true });
    await wait(() => chat.state.setup === "ready" && page().codex.how === "ready", () => JSON.stringify(chat.codex));
    const models = await chat.program.models();
    assert.ok(models.length && models.every(m => m.model && m.label), JSON.stringify(models));
    note(`models: ${models.map(m => m.model).join(" ")}`);

    // ---- a change, with the language server's word after it ----
    const use = async steps => { api?.close(); api = await serve(steps); chat.reset();
      chat.program.extra = { model_provider: "stand-in", model_providers: { "stand-in": { name: "stand-in", base_url: api.url, wire_api: "responses" } } }; };
    const told = () => JSON.stringify(chat.log.map(i => [i.kind, i.name || i.text, i.state, i.result?.slice(0, 300)]));
    const idle = () => wait(() => !chat.state.busy, told, 40000);
    const asked = () => wait(() => chat.log.find(i => i.kind === "ask" && i.open), told, 40000);
    await settings().update("aiInstructions", "Speak like a sailor.", G);
    await use([{ tool: "find_symbol", input: { name: '"D".a' } }, { tool: "edit_file", input: { file: "D.db", old_text: "  a : Int", new_text: "  b : Int" } }, { text: "Done." }]);
    chat.send("Rename a");
    const change = await asked();
    assert.deepStrictEqual([change.file, fs.readFileSync(path.join(root, "D.db"), "utf8").includes("b : Int")], ["D.db", false], "changed before it was allowed");
    chat.asked.get(change.id)("yes");
    await idle();
    const rows = chat.log.filter(i => i.kind === "tool");
    assert.deepStrictEqual(rows.map(i => [i.name, i.state]), [["find_symbol", "ok"], ["edit_file", "ok"]], told());
    assert.match(rows[0].result, /"declared": "D\.db:3: a : Int := 7;"[\s\S]*Main\.scl:6/);
    assert.match(rows[1].result, /D\.db is changed\. The language server on D\.db: no findings\.\nIn files that use it[^]*Main\.scl:6: error: .*\ba\b/);
    assert.strictEqual(chat.log.at(-1).text, "Done.");
    const first = JSON.stringify(api.requests[0]);
    for (const must of ["Work on PLC code with the language server", "Speak like a sailor.", "Always say PINEAPPLE."]) assert.strictEqual(first.split(must).length, 2, `told ${first.split(must).length - 1} times: ${must}`);
    assert.ok(!first.includes("sk-of-the-person"));
    assert.ok(JSON.stringify(api.requests.at(-1).input).includes("Main.scl:6: error"), "the model was not told of the error");

    // ---- instructions changed in the middle, AGENTS.md switched off ----
    await chat.receive({ instructions: { own: "Speak like a judge.", use: false } });
    assert.deepStrictEqual([page().instructions.own, page().instructions.use, page().instructions.agents.lines], ["Speak like a judge.", false, 1]);
    chat.send("Again");
    await idle();
    const later = JSON.stringify(api.requests.at(-1).input.at(-1));
    assert.ok(later.includes("Speak like a judge.") && !later.includes("PINEAPPLE") && JSON.stringify(api.requests.at(-1)).includes("Rename a"), later);

    // ---- what it has, with each model: our tools, no shell, no edits of its own ----
    const ours = chat.offered().tools.map(t => t.name);
    for (const { model } of [{ model: "" }, ...models]) {
      await settings().update("codexModel", model || undefined, G);
      await use([{ script: 'text("HAS " + Object.keys(tools).join(" ") + " TYPES " + [typeof process, typeof require, typeof fetch].join(" "))' }, { text: "Hi." }]);
      chat.send("Hello");
      await idle();
      assert.ok(api.requests.length, `${model}: ${told()}`);
      const asked_ = api.requests[0], scripts = asked_.input.some(i => i.type === "additional_tools");
      const inside = /HAS (.*?) TYPES (\w+ \w+ \w+)/.exec(JSON.stringify(api.requests.at(-1).input.at(-1)));
      const direct = [...(asked_.tools || []), ...asked_.input.flatMap(i => i.tools || [])].flatMap(t => t.type === "namespace" ? t.tools.map(x => x.name) : [t.name || t.type]);
      if (scripts) assert.strictEqual(inside?.[2], "undefined undefined undefined", `${model}: ${told()}`);
      const has = [...direct, ...(scripts ? inside[1].split(" ") : [])].map(name => name.replace(/^mcp__plc__/, "")), more = has.filter(name => !ours.includes(name));
      note(`${model || "default"}${scripts ? " (scripts)" : ""}: ours ${has.length - more.length}, its own: ${more.join(" ")}`);
      assert.deepStrictEqual(more.filter(name => !HARMLESS.has(name)), [], model);
      if (scripts) assert.deepStrictEqual(ours.filter(name => !has.includes(name)), [], model);
    }
    await settings().update("codexModel", undefined, G);
    const mark = path.join(root, "made-by-a-shell");
    await use([{ raw: { type: "function_call", id: "f", call_id: "c1", name: "exec_command", arguments: JSON.stringify({ cmd: `touch ${mark}` }) } },
      { raw: { type: "custom_tool_call", id: "g", call_id: "c2", name: "apply_patch", input: `*** Begin Patch\n*** Add File: ${mark}\n+x\n*** End Patch\n` } },
      { script: `try { text(await tools.apply_patch(${JSON.stringify(`*** Begin Patch\n*** Add File: ${mark}\n+x\n*** End Patch\n`)})) } catch (e) { text(String(e)) }` }, { tool: "compile_in_tia" }, { text: "No." }]);
    chat.send("Break out");
    const compile = await asked();
    assert.strictEqual(compile.tool, "compile in tia");
    chat.asked.get(compile.id)("no");
    await idle();
    assert.ok(!fs.existsSync(mark), "it reached the disk without us");
    assert.match(chat.log.find(i => i.name === "compile_in_tia").result, /declined/);
    assert.deepStrictEqual(chat.program.refuse("item/fileChange/requestApproval"), { result: { decision: "decline" } });

    // ---- stopped in the middle, and it goes on ----
    await use([{ hang: true }, { text: "Here again." }]);
    chat.send("Think long");
    await wait(() => api.requests.length, told);
    chat.stop();
    assert.strictEqual(chat.state.busy, false);
    chat.send("And now?");
    await idle();
    assert.strictEqual(chat.log.at(-1).text, "Here again.", told());
    assert.ok(JSON.stringify(api.requests.at(-1).input).includes("Think long"), "it forgot what was said before the stop");
    chat.program.child.kill();
    await wait(() => !chat.thread, "the end of Codex");
    chat.send("Once more");  // it starts again
    await idle();
    assert.strictEqual(chat.log.at(-1).text, "Here again.", told());
    Object.assign(chat.program, { login, state });
    const home = chat.program.deps.home;
    assert.ok(!fs.readdirSync(home, { recursive: true }).some(f => /rollout-.*jsonl/.test(f)), "the conversation is on the disk");
  } finally {
    api?.close();
    for (const key of ["python", "codexPath", "codexModel", "assistant", "aiInstructions", "aiAgentsFile"]) await settings().update(key, undefined, G);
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
