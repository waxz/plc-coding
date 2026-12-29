"use strict";
// Activation in a real editor: nothing works before the login, one editor at a time, and what logging out does.
// The login server is the real code with a stand-in for its storage (login-server/test/fake.js). Run like buttons.js.
const assert = require("assert");
const fs = require("fs");
const http = require("http");
const path = require("path");
const vscode = require("vscode");

async function check() {
  const w = vscode.window, { server } = await import(require("url").pathToFileURL(path.join(__dirname, "..", "..", "login-server", "test", "fake.js")).href);
  const s = server(), listening = http.createServer(async (req, res) => {
    const parts = [];
    for await (const part of req) parts.push(part);
    const answer = await s.fetch(req.url, Buffer.concat(parts).toString(), {});
    res.writeHead(answer.status, { "content-type": "application/json" }).end(await answer.text());
  });
  try {
    const at = await new Promise(done => listening.listen(0, "127.0.0.1", () => done(`http://127.0.0.1:${listening.address().port}`)));
    const [, { password }] = await s.admin({ action: "add", name: "anna", expires: "2099-12-31" });
    process.env.SCL_TEST_LICENSE = JSON.stringify({ server: at, key: s.publicKey });
    const said = [];
    let provider;
    const keep = w.registerWebviewViewProvider.bind(w);
    w.registerWebviewViewProvider = (id, made, more) => { if (id === "tiaScl.main") provider = made; return keep(id, made, more); };
    w.showErrorMessage = w.showWarningMessage = w.showInformationMessage = async text => { said.push(text); };
    const own = vscode.extensions.all.find(e => e.packageJSON.contributes?.commands?.some(c => c.command === "tiaScl.login"));
    assert.ok(!own.isActive, "it started before the test could say where the login server is");
    await own.activate();
    const tree = provider.tree, stages = async () => (await tree.getChildren()).map(x => x.id), user = async () => tree.getChildren((await tree.getChildren())[0]);
    const seen = [], login = async word => { await provider.heard({ form: "login", values: { user: "anna", password: word } }); return seen.filter(m => m.form).pop().failed; };
    provider.post = message => seen.push(message);
    const until = async (what, test) => { for (let n = 0; n < 100; n++) { if (await test()) return; await new Promise(done => setTimeout(done, 100)); } throw new Error(`waited for: ${what}`); };
    const uri = vscode.Uri.file(path.join(vscode.workspace.workspaceFolders[0].uri.fsPath, "Activation.scl"));
    fs.writeFileSync(uri.fsPath, 'FUNCTION_BLOCK "Activation"\nBEGIN\n  #none := 1;\nEND_FUNCTION_BLOCK\n');
    await w.showTextDocument(uri);

    // before the login: one panel, no checks, no command, no tool
    if ((await user()).some(r => r.label === "Log out")) await vscode.commands.executeCommand("tiaScl.logout");
    assert.deepStrictEqual([await stages(), (await user()).map(r => r.form?.id)], [["user"], ["login"]]);
    said.length = 0;
    assert.deepStrictEqual(await vscode.commands.executeCommand("tiaScl.checkFile", uri), { locked: true });
    assert.deepStrictEqual(said.splice(0), ["PLC Proof: log in first."]);
    await new Promise(done => setTimeout(done, 1500));
    assert.deepStrictEqual(vscode.languages.getDiagnostics(uri), []);

    // what changes in a hidden panel does not bring it back, and no confirmation is asked here
    const drawn = [];
    const post = provider.post, view = provider.view;
    provider.post = message => drawn.push(message); provider.view = { visible: true };
    for (const hidden of tree.sections.slice(1)) await provider.draw([hidden]);
    await provider.draw();
    assert.deepStrictEqual([[...new Set(drawn.flatMap(m => m.stages || []))], [...new Set(drawn.filter(m => m.stage).map(m => m.stage.id))]], [["user"], ["user"]]);
    provider.post = post; provider.view = view;

    // logged in in another editor: a warning, and nothing else happens
    const [, { session }] = await s.ask("/v1/login", { user: "anna", password, device: "b".repeat(64), place: "Antigravity on PC-2" });
    assert.match(await login(password), /^Anna is logged in in Antigravity on PC-2, since .* Log out there first/);
    assert.match(said.splice(0).join(), /Antigravity on PC-2/);
    assert.deepStrictEqual(await stages(), ["user"]);
    await s.ask("/v1/logout", { session });
    assert.strictEqual(await login("wrong"), "Wrong user name or password");
    assert.strictEqual(await login(password), "");

    // logged in: everything is there
    assert.deepStrictEqual(await stages(), ["user", "project", "verify", "tia", "plc"]);
    assert.deepStrictEqual((await user()).map(r => [r.label, r.description]), [["anna", "license until 2099-12-31"], ["Log out", "to log in in another editor"]]);
    await until("the checks while typing", () => vscode.languages.getDiagnostics(uri).length);
    assert.match(s.store.get("user:anna").login.place, / on /);

    await vscode.commands.executeCommand("tiaScl.logout");
    assert.deepStrictEqual([await stages(), vscode.languages.getDiagnostics(uri).length], [["user"], 0]);
    assert.strictEqual((await s.ask("/v1/login", { user: "anna", password, device: "b".repeat(64) }))[0], 200);
    fs.rmSync(uri.fsPath);
    return "PASSED";
  } catch (error) {
    return `FAILED: ${error.stack}`;
  } finally { listening.close(); }
}

exports.run = async () => {
  const said = await check();
  if (process.env.SCL_TEST_REPORT) fs.writeFileSync(process.env.SCL_TEST_REPORT, said);
  if (said !== "PASSED") throw new Error(said);
};
