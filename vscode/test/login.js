"use strict";
// Logging in to the bridge with a user name and password in a real editor, and who has the turn at TIA Portal.
// The bridge is a stand-in (workbench/python/fake_bridge.py). Run like buttons.js.
const assert = require("assert");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const vscode = require("vscode");

async function check() {
  const python = process.platform === "win32" ? "python" : "python3", w = vscode.window;
  const fake = spawn(python, [path.join(__dirname, "..", "..", "workbench", "python", "fake_bridge.py")], { stdio: ["pipe", "pipe", "ignore"] });
  const settings = () => vscode.workspace.getConfiguration("tiaScl");
  try {
    const { url, token, home } = JSON.parse(await new Promise((done, no) => { fake.stdout.once("data", d => done(String(d))); fake.on("exit", () => no(new Error("no stand-in"))); }));
    delete process.env.PLC_BRIDGE_TOKEN;  // it would win over the login
    const kept = process.env.PLC_CODING_CREDENTIALS = path.join(home, "cfg", "credentials.json");

    const said = [], answers = { pick: "", inputs: [] };
    let tree, provider;
    const keep = w.registerWebviewViewProvider.bind(w);
    w.registerWebviewViewProvider = (id, made, more) => { if (id === "tiaScl.main") { provider = made; tree = made.tree; } return keep(id, made, more); };
    w.showErrorMessage = w.showWarningMessage = w.showInformationMessage = async text => { said.push(text); };
    w.showQuickPick = async items => (await items).find(i => i.id === answers.pick);
    w.showInputBox = async options => { said.push(`${options.password ? "hidden" : "open"}: ${options.prompt}`); return answers.inputs.shift(); };
    await settings().update("bridge", url, true);
    await vscode.extensions.all.find(e => e.packageJSON.contributes?.commands?.some(c => c.command === "tiaScl.bridgeLogin")).activate();
    const run = name => vscode.commands.executeCommand(`tiaScl.${name}`);
    const row = async label => {
      for (let n = 0; n < 3; n++) { await run("refreshBridge"); await new Promise(done => setTimeout(done, 400)); }
      const tia = (await tree.getChildren()).find(s => s.id === "tia");
      const pc = (await tree.getChildren(tia)).find(r => r.label === "TIA PC");
      return label === "TIA PC" ? pc : (await tree.getChildren(pc)).find(r => r.label === label);
    };
    const rows = async () => tree.getChildren(await row("TIA PC"));

    assert.strictEqual((await row("Bridge login")).description, "not logged in");
    assert.strictEqual((await row("TIA PC")).description, "log in below");
    assert.strictEqual((await rows()).filter(r => r.form).length, 1);
    // this build has no activation: nobody logs in for the extension itself
    assert.deepStrictEqual((await tree.getChildren((await tree.getChildren()).find(s => s.id === "user"))).map(r => r.label), ["No login needed"]);

    // a wrong password is asked for again; the right one is stored nowhere
    Object.assign(answers, { pick: "user", inputs: ["anna", "wrong one", "only for the test"] });
    await run("bridgeLogin");
    assert.ok(said.some(t => t.startsWith("hidden: Wrong user name or password. ")), said.join("\n"));
    assert.ok(said.includes(`Logged in to ${url} as anna.`), said.join("\n"));
    assert.ok(!fs.readFileSync(kept, "utf8").includes("only for"), "the password was stored");
    assert.strictEqual((await row("Bridge login")).description, "anna \u00b7 engineer");
    assert.strictEqual((await row("TIA turn")).description, "free");
    assert.deepStrictEqual((await rows()).map(r => r.label).slice(3, 7), ["Bridge login", "Change the login or the keys\u2026", "Log out of the bridge", "Activity"]);

    // another program has the turn: it is named, and the projects are still listed
    const other = { id: "abc123", program: "python tia_job.py", host: "OTHER-PC", pid: 7 };
    const lease = (method, more) => fetch(`${url}/v1/lease`, { method, headers: { authorization: `Bearer ${token}`, "x-client": JSON.stringify(other), ...more } });
    const { lease: held } = await (await lease("POST")).json();
    const turn = await row("TIA turn");
    assert.deepStrictEqual([turn.description, turn.iconPath.id], ["python tia_job.py #abc123 on OTHER-PC", "lock"]);
    assert.ok((await row("TIA PC")).description.startsWith("in use by python tia_job.py #abc123"));
    const projects = (await tree.getChildren((await tree.getChildren()).find(s => s.id === "tia"))).find(r => r.label === "Projects on the TIA PC");
    assert.deepStrictEqual((await tree.getChildren(projects)).map(r => r.label), ["Line1.ap21"]);
    said.length = 0;
    await run("bridgeCheck");
    assert.match(said[0], /logged in as anna \(engineer\)\. TIA Portal's turn: python tia_job\.py #abc123 on OTHER-PC, last used \d+ s ago; it ends after \d+ s without use\./);
    assert.ok((await lease("DELETE", { "x-lease": held })).ok);
    assert.strictEqual((await row("TIA turn")).description, "free");

    // the log: what happened here, and that somebody changed it on the PC afterwards
    assert.strictEqual((await row("Activity")).command.command, "tiaScl.bridgeActivity");
    const log = await run("bridgeActivity");
    assert.deepStrictEqual(log.problems, []);
    const { rows: told, page } = require("../activity");
    assert.ok(told(log.entries).some(r => r.who === "anna" && r.event === "logged in" && r.program.startsWith("PLC Proof ")), JSON.stringify(log));
    assert.ok(told(log.entries).some(r => r.event === "login refused" && r.bad));
    assert.ok(!page({ entries: [{ n: 1, time: "2026-01-01T00:00:00Z", event: "x", user: "<b>", what: "<script>" }], problems: [], since: 1 }, "k").includes("<script>\n"));
    const folder = path.join(home, "users", "activity"), file = path.join(folder, fs.readdirSync(folder).find(f => f.endsWith(".jsonl")));
    fs.writeFileSync(file, fs.readFileSync(file, "utf8").replace("wrong password for anna", "wrong password for vera"));
    assert.ok((await run("bridgeActivity")).problems.length, "a changed log was not noticed");

    // a viewer: no log, and the bridge refuses a change whatever the editor sends
    Object.assign(answers, { pick: "user", inputs: ["vera", "only for the test"] });
    await run("bridgeLogin");
    assert.strictEqual((await row("Bridge login")).description, "vera \u00b7 viewer");
    assert.strictEqual(await row("Activity"), undefined);
    assert.match((await run("bridgeActivity")).failed, /vera has the role viewer: the activity log needs the role engineer/);

    // the form: another user, a wrong password, the right one
    await run("bridgeSwitchUser");
    const form = async () => (await rows()).find(r => r.form)?.form, value = (f, name) => f.fields.find(x => x.name === name);
    const shown = await form();
    assert.deepStrictEqual([value(shown, "address").value, value(shown, "user").value, shown.fields.length], [url, "vera", 5]);
    const seen = [], connect = async more => { await provider.heard({ form: "bridge", values: { address: url, user: "", secret: "", access_id: "", access_secret: "", ...more } }); return seen.filter(m => m.form).pop(); };
    provider.post = message => seen.push(message);
    assert.deepStrictEqual(await connect({ user: "anna", secret: "wrong one" }), { form: "bridge", failed: "Wrong user name or password." });
    assert.strictEqual((await row("Bridge login")).description, "vera \u00b7 viewer");
    assert.match((await connect({ address: "ftp://x" })).failed, /starts with https/);
    assert.match((await connect({ secret: "not the token" })).failed, /refuses this token/);
    assert.strictEqual((await connect({ user: "anna", secret: "only for the test" })).failed, "");
    assert.strictEqual((await row("Bridge login")).description, "anna \u00b7 engineer");
    assert.strictEqual(await form(), undefined, "the form stays");
    // only the keys: the login stays
    // the name is filled in with the login of now: with no password it stays, and another name needs one
    assert.strictEqual((await connect({ user: "anna", access_id: "id.access", access_secret: "for the test" })).failed, "");
    assert.match((await connect({ user: "bob" })).failed, /password of bob/);
    const stored = () => Object.values(JSON.parse(fs.readFileSync(kept, "utf8")));
    assert.deepStrictEqual(stored().map(e => [e.user, e.cf_access_client_id, e.cf_access_client_secret]), [["anna", "id.access", "for the test"]]);
    await run("bridgeLogout");
    assert.strictEqual((await row("Bridge login")).description, "not logged in");

    // from nothing: the address, the token and the keys, all here and nowhere else
    fs.rmSync(kept);
    await settings().update("bridge", undefined, true);
    said.length = 0;
    assert.strictEqual((await row("TIA PC")), undefined);
    assert.strictEqual((await connect({ user: "anna", secret: token, access_id: "id.access", access_secret: "for the test" })).failed, "");
    assert.deepStrictEqual([settings().get("bridge"), said], [url, []]);
    assert.match((await row("Bridge login")).description, /^with the bridge's token/);
    assert.deepStrictEqual(stored().map(e => [e.user, e.bridge_token === token, e.cf_access_client_secret]), [[undefined, true, "for the test"]]);
    return "PASSED";
  } catch (error) {
    return `FAILED: ${error.stack}`;
  } finally {
    await settings().update("bridge", undefined, true);
    fake.stdin.end();
  }
}

exports.run = async () => {
  const said = await check();
  if (process.env.SCL_TEST_REPORT) fs.writeFileSync(process.env.SCL_TEST_REPORT, said);
  if (said !== "PASSED") throw new Error(said);
};
