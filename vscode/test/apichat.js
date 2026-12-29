"use strict";
// The side bar with an AI provider's API, in a real editor against a stand-in provider: set-up, the person's yes and
// no, our tools, a refused key. Run like sanitizer.js.
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const vscode = require("vscode");
const { serve } = require("./fake-ai");
const providers = require("../providers");

const wait = async (ready, what, ms = 25000) => {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 40))) { const found = ready(); if (found) return found; }
  throw new Error(`timed out: ${what()}`);
};

async function check(note) {
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "apichat-"))), main = path.join(root, "src", "Main.scl");
  fs.mkdirSync(path.join(root, "src")); fs.mkdirSync(path.join(root, "tests"));
  fs.writeFileSync(main, 'ORGANIZATION_BLOCK "Main" { S7_Optimized_Access := \'TRUE\' }\r\nVAR_TEMP\r\n    n : Int;\r\nEND_VAR\r\nBEGIN\r\n    #nn := 1;\r\nEND_ORGANIZATION_BLOCK\r\n');
  fs.writeFileSync(path.join(root, "tests", "run.txt"), "wait 0.1\n");
  const edit = ["edit_file", { file: "src/Main.scl", old_text: "#nn := 1;", new_text: "#n := 1;" }];
  const api = await serve([{ text: "I'll check first.", calls: [["verify", {}]] }, { calls: [["read_file", { file: "src/Main.scl" }]] }, { calls: [edit] }, { calls: [["verify", {}]] }, { text: "Fixed." },
    { calls: [["compile_in_tia", {}], ["write_file", { file: "src/X.scl", text: "x" }]] }, { text: "Then not." }]);
  const second = await serve([{ text: "Hello from the second." }]);
  const { chat } = await vscode.extensions.getExtension("local.tia-scl").activate(), secrets = chat.deps.context.secrets, url = `${api.url}/v1`;
  const told = () => JSON.stringify([chat.state, chat.log.map(i => [i.kind, i.name || i.text, i.state, i.result?.slice(0, 150)]), api.wrong]);
  try {
    await vscode.commands.executeCommand("tiaScl.setFolder", root);
    assert.deepStrictEqual(["https://a.b/v1/chat/completions", "http://x:1/v1/", "ftp://x", "https://u:p@x/v1", "https://x/v1?k=1"].map(providers.address), ["https://a.b/v1", "http://x:1/v1", undefined, undefined, undefined]);
    await providers.save({ apiProvider: "custom", apiUrl: url, apiModel: "test-1", assistant: "api" });
    await providers.store(secrets, url, "k");
    await chat.checkLogin();
    assert.strictEqual(chat.state.setup, "ready");
    assert.ok(chat.state.who.endsWith("· test-1"));

    // several providers, added, used and removed from the settings page of the chat
    const page = [], real = chat.post.bind(chat), set = name => vscode.workspace.getConfiguration("tiaScl").get(name);
    chat.post = message => { page.push(JSON.stringify(message)); real(message); };
    const saved = async (save, form = "f") => { await chat.receive({ save: { form, id: "custom", ...save } }); return JSON.parse(page.findLast(m => m.startsWith('{"saved"'))).saved; };
    assert.deepStrictEqual(providers.list().map(p => p.url), [url], "the one from before the list");
    assert.match((await saved({ url: "nonsense" })).error, /address such as/);
    assert.match((await saved({ id: "openai", key: " " })).error, /Paste the key/);
    assert.match((await saved({ url: "http://ai.example.com/v1", key: "secret-1" })).unsafe, /not encrypted/);
    assert.match((await saved({ url: "http://127.0.0.1:9/v1" })).error, /can't be reached/);
    assert.match((await saved({ url: second.url, key: "wrong" })).error, /refused/);
    assert.deepStrictEqual([providers.list().length, await providers.key(secrets, `${second.url}/v1`)], [1, undefined], "saved although it was refused");
    assert.strictEqual((await saved({ url: second.url, key: "secret-2" })).url, `${second.url}/v1`);  // typed without /v1
    assert.deepStrictEqual(providers.list().map(p => p.url), [url, `${second.url}/v1`]);
    assert.strictEqual(set("apiUrl"), url, "adding one changed the one in use");
    await chat.receive({ settings: true });
    assert.deepStrictEqual([url, `${second.url}/v1`].map(u => chat.lists.get(u).list.map(m => m.model)), [["test-1"], ["test-1"]]);
    await chat.receive({ use: { from: `${second.url}/v1`, model: "test-1" } });
    chat.send("Hello");
    await wait(() => chat.log.length && !chat.state.busy, told);
    assert.strictEqual(second.requests.length, 1, told());
    await chat.receive({ use: { from: url, model: "test-1" } });
    assert.ok(chat.state.who.startsWith(new URL(url).host) && chat.log.length, "the conversation went away");
    assert.ok(!page.some(m => /secret-\d/.test(m)), "a key went to the page");
    await chat.receive({ remove: `${second.url}/v1` });
    assert.deepStrictEqual([providers.list().map(p => p.url), await providers.key(secrets, `${second.url}/v1`), set("apiUrl")], [[url], undefined, url]);
    chat.reset();
    chat.post = real;

    chat.files = ["src/Main.scl"];
    chat.send("Fix it");
    const asked = await wait(() => chat.log.find(i => i.kind === "ask"), told);
    assert.deepStrictEqual([asked.file, asked.before, asked.after, asked.rest], ["src/Main.scl", "#nn := 1;", "#n := 1;", true]);
    assert.ok(fs.readFileSync(main, "utf8").includes("#nn"), "changed before it was allowed");
    chat.asked.get(asked.id)("yes");
    await wait(() => !chat.state.busy, told);
    assert.ok(fs.readFileSync(main, "utf8").includes("    #n := 1;\r\n"));
    assert.deepStrictEqual(chat.log.filter(i => i.kind === "tool").map(i => [i.name, i.state]), [["verify", "failed"], ["read_file", "ok"], ["edit_file", "ok"], ["verify", "ok"]], told());
    assert.ok(api.requests[0].messages[1].content.includes("points you to: src/Main.scl"));
    assert.deepStrictEqual(chat.files, []);
    const offered = api.requests[0].tools.map(t => t.function.name);
    assert.ok(!offered.some(name => /bash|shell|push|download|web/i.test(name)), offered.join());
    note(`offered: ${offered.join(" ")}`);

    chat.send("Compile");  // no, twice
    for (const tool of ["compile_in_tia", "Write"]) {
      const card = await wait(() => chat.log.find(i => i.kind === "ask" && i.open), told);
      assert.strictEqual(card.tool.replace(/ /g, "_"), tool);
      chat.asked.get(card.id)("no");
    }
    await wait(() => !chat.state.busy, told);
    assert.ok(!fs.existsSync(path.join(root, "src", "X.scl")));
    assert.deepStrictEqual(api.wrong, []);

    await providers.store(secrets, url, "wrong");
    chat.send("Again");
    await wait(() => chat.log.some(i => i.button), told);
    await wait(() => !chat.state.busy, told);
    await chat.receive({ remove: url });
    assert.strictEqual(chat.state.setup, "choose", "removed while in use");
    const settings = JSON.stringify(vscode.workspace.getConfiguration("tiaScl"));
    assert.ok(!settings.includes('"wrong"'), "the key is in the settings");
    note("PASSED");
  } finally {
    api.close(); second.close();
    await providers.forget(secrets, url);
    await providers.save({ apiProviders: undefined, apiProvider: undefined, apiUrl: undefined, apiModel: undefined, assistant: undefined });
    fs.rmSync(root, { recursive: true, force: true });
  }
}
exports.run = async () => {
  const note = text => fs.appendFileSync(process.env.SCL_TEST_REPORT, text + "\n");
  try { await check(note); } catch (error) { note(`FAILED: ${error.stack}`); throw error; }
};
