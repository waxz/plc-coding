"use strict";
// The conversation with a provider's API (apichat.js) and the file tools (filetools.js), against stand-ins for the
// providers. No editor, no account. `node test/api.js`
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { serve } = require("./fake-ai");
const { ApiChat, models } = require("../apichat");
const { tools } = require("../filetools");

const talk = (way, server, more = {}) => {
  const heard = { text: "", calls: [], results: [] };
  return Object.assign(new ApiChat({ way, url: `${server.url}/v1`, key: "k", model: "m", system: "s", tools: [{ name: "add", description: "", inputSchema: { type: "object", properties: {} } }],
    call: async (name, input) => ({ text: `${name} ${JSON.stringify(input)}`, bad: false }),
    on: { text: t => { heard.text += t; }, call: c => heard.calls.push(c), result: r => heard.results.push(r) }, ...more }), { heard });
};
// a proxy meant for another computer: passed by in a remote window, named in a local one, used when it answers
async function proxies() {
  const proxy = require("../proxy"), real = globalThis.fetch, before = process.env.HTTPS_PROXY, said = [];
  const refusal = Object.assign(new TypeError("fetch failed"), { cause: Object.assign(new Error("connect ECONNREFUSED 127.0.0.1:9"), { code: "ECONNREFUSED", address: "127.0.0.1", port: 9 }) });
  const server = await serve([{ text: "x" }]), port = new URL(server.url).port, ask = url => models({ way: "chat", url, key: "k" });
  try {
    globalThis.fetch = async () => { throw refusal; };
    globalThis.__vscodeOriginalFetch = async () => new Response('{"data":[{"id":"direct"}]}');
    await assert.rejects(ask("https://ai.example.com/v1"), /the proxy 127\.0\.0\.1:9 set in the editor/);
    process.env.HTTPS_PROXY = "http://127.0.0.1:9";
    assert.strictEqual(proxy.environment().HTTPS_PROXY, "http://127.0.0.1:9");
    proxy.use({ remote: true, log: text => said.push(text) });
    assert.deepStrictEqual(await ask("https://ai.example.com/v1"), ["direct"]);
    await assert.rejects(ask("http://127.0.0.1:9/v1"), /ECONNREFUSED/);  // the server itself is off
    assert.strictEqual(proxy.environment().HTTPS_PROXY, undefined);
    assert.strictEqual(said.length, 2);
    for (const other of [`http://127.0.0.1:${port}`, "http://proxy.example.com:8080"]) { process.env.HTTPS_PROXY = other; assert.strictEqual(proxy.environment().HTTPS_PROXY, other); }
  } finally {
    globalThis.fetch = real; delete globalThis.__vscodeOriginalFetch; proxy.use({ remote: false }); server.close();
    if (before === undefined) delete process.env.HTTPS_PROXY; else process.env.HTTPS_PROXY = before;
  }
}
const go = chat => chat.send("Hello", new AbortController().signal);

async function ways() {
  for (const way of ["chat", "responses", "messages"]) {
    const server = await serve([{ status: 429 }, { text: "Ich prüfe – ✓", calls: [["add", { a: "ü" }], ["add", {}]] }, { calls: [["add", { b: 2 }]] }, { text: "Fertig." }, { text: "Again." }]);
    const chat = talk(way, server);
    assert.strictEqual(await go(chat), "", way);
    assert.strictEqual(chat.heard.text, "Ich prüfe – ✓Fertig.");
    assert.deepStrictEqual(chat.heard.calls.map(c => c.input), [{ a: "ü" }, {}, { b: 2 }]);
    assert.strictEqual(chat.heard.results[0].text, 'add {"a":"ü"}');
    assert.strictEqual(await go(chat), "");
    assert.deepStrictEqual(server.wrong, []);
    server.close();

    // an answer that breaks off, then a stop during a tool: the next request is one the provider takes
    const second = await serve([{ text: "Half", broken: true }, { calls: [["add", {}], ["add", {}]] }, { text: "Fine." }]);
    const other = talk(way, second), stop = new AbortController();
    await assert.rejects(go(other), /ended before/);
    assert.strictEqual(other.history.length, 0);
    let ran = 0;
    other.call = async () => { ran++; stop.abort(); return { text: "x", bad: false }; };
    assert.strictEqual(await other.send("Hello", stop.signal), "Stopped.");
    assert.strictEqual(ran, 1, "a tool ran after the stop");
    assert.strictEqual(await go(other), "");
    assert.deepStrictEqual(second.wrong, [], way);
    second.close();

    const third = await serve([{ text: "x" }]);
    await assert.rejects(go(talk(way, third, { key: "wrong" })), e => e.status === 401 && /Incorrect API key/.test(e.message));
    assert.deepStrictEqual(await models({ way, url: `${third.url}/v1`, key: "k" }), ["test-1"]);
    await assert.rejects(models({ way, url: `${third.url}/moved`, key: "k" }), /can't be reached/);  // the key does not follow
    third.close();
    await assert.rejects(go(talk(way, third)), /can't be reached \(ECONNREFUSED\)/);
  }
  const server = await serve([{ calls: [["add", { a: 1 }], ["add", { a: 2 }]], whole: true }, { calls: [["add", {}]], cut: true }, { text: "ok" }]);
  const chat = talk("chat", server);
  assert.strictEqual(await go(chat), "");
  assert.deepStrictEqual(chat.heard.calls.map(c => c.input), [{ a: 1 }, { a: 2 }, {}]);
  assert.ok(chat.heard.results[2].bad && /not complete JSON/.test(chat.heard.results[2].text));
  assert.deepStrictEqual(server.wrong, []);
  server.close();
  const refusing = await serve([{ text: "No", refused: true }]), refused = talk("messages", refusing);
  assert.match(await go(refused), /declined/);
  assert.strictEqual(refused.history.length, 0);
  refusing.close();
  const endless = await serve([{ calls: [["add", {}]] }]), long = talk("messages", endless);
  assert.match(await go(long), /Paused after 40/);
  assert.strictEqual(endless.requests.length, 40);
  endless.close();
}

async function files() {
  const base = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "files-"))), root = path.join(base, "p");
  try {
    for (const folder of ["src", ".vscode"]) fs.mkdirSync(path.join(root, folder), { recursive: true });
    const put = (name, text) => fs.writeFileSync(path.join(root, name), text), get = name => fs.readFileSync(path.join(root, name), "utf8");
    put("src/A.scl", "\uFEFFone\r\ntwo $& x\r\none more\r\n"); put("src/latin.scl", Buffer.from([0x66, 0xfc, 0x72])); put(".env", "KEY=1"); put(".vscode/s.json", "{}"); fs.writeFileSync(path.join(base, "out.txt"), "secret");
    fs.symlinkSync(base, path.join(root, "link"));
    let say = "allow", asked = [], unsaved = false, during = () => { };
    const list = tools({ root: () => root, unsaved: () => unsaved, approve: async a => { asked.push(a); during(); return JSON.stringify({ behavior: say, message: "no" }); } });
    const use = async (name, input) => list.find(t => t.name === name).run(input);
    assert.strictEqual(await use("list_files", {}), "src/A.scl\nsrc/latin.scl");
    assert.strictEqual(await use("list_files", { pattern: "src/**/*.scl" }), "src/A.scl\nsrc/latin.scl");
    assert.strictEqual(await use("list_files", { pattern: "a.*" }), "src/A.scl");
    assert.strictEqual(await use("search_files", { text: "TWO $&" }), "src/A.scl:2: two $& x");
    assert.strictEqual(await use("read_file", { file: "src/A.scl", from: 2, to: 2 }), "2\ttwo $& x");
    for (const file of [".env", ".vscode/s.json", "../out.txt", "link/out.txt", path.join(base, "out.txt"), "/etc/hosts"]) {
      await assert.rejects(use("read_file", { file }), /not a file you may use/, file);
      await assert.rejects(use("write_file", { file, text: "x" }), /not a file you may use/, file);
    }
    assert.strictEqual(asked.length, 0);
    await use("edit_file", { file: "src/A.scl", old_text: "one\ntwo $& x\n", new_text: "1\n$& $1\n" });
    assert.strictEqual(get("src/A.scl"), "\uFEFF1\r\n$& $1\r\none more\r\n");
    await assert.rejects(use("edit_file", { file: "src/A.scl", old_text: "e", new_text: "" }), /occurs 3 times|occurs 2 times/);
    await assert.rejects(use("edit_file", { file: "src/latin.scl", old_text: "f", new_text: "g" }), /not UTF-8/);
    say = "deny";
    await assert.rejects(use("write_file", { file: "src/new/B.scl", text: "x" }), /^Error: no$/);
    assert.ok(!fs.existsSync(path.join(root, "src/new")));
    say = "allow";
    await use("write_file", { file: "src/new/B.scl", text: "x\n" });
    assert.strictEqual(get("src/new/B.scl"), "x\n");
    during = () => put("src/new/B.scl", "mine");
    await assert.rejects(use("edit_file", { file: "src/new/B.scl", old_text: "x", new_text: "y" }), /changed in the meantime/);
    assert.strictEqual(get("src/new/B.scl"), "mine");
    unsaved = true;
    await assert.rejects(use("write_file", { file: "src/A.scl", text: "" }), /unsaved/);
  } finally { fs.rmSync(base, { recursive: true, force: true }); }
}
ways().then(files).then(proxies).then(() => console.log("PASSED"), error => { console.error(error); process.exitCode = 1; });
