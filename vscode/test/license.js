"use strict";
// The license file and its checks, with the real login server's code: node vscode/test/license.js
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { License } = require("../license");

(async () => {
  const { server } = await import(require("url").pathToFileURL(path.join(__dirname, "..", "..", "login-server", "test", "fake.js")).href);
  const s = server(), home = fs.mkdtempSync(path.join(os.tmpdir(), "license-")), build = { server: "https://login.example", key: s.publicKey };
  let away = false;
  globalThis.fetch = async (url, { headers, body }) => { if (away) throw new TypeError("no network"); return s.fetch(new URL(url).pathname, body, headers); };
  const editor = (name, more) => new License({ folder: path.join(home, name), place: name, build, id: "pc-1", ...more });
  const day = ms => new Date(Date.now() + ms * 86400000).toISOString().slice(0, 10);
  const now = Date.now;
  try {
    const [, { password }] = await s.admin({ action: "add", name: "anna", expires: day(100) });
    const [, { password: bens }] = await s.admin({ action: "add", name: "ben", expires: day(100) });
    assert.ok(new License({ folder: home, build: null }).active(), "a build without activation");
    const one = editor("one"), two = editor("two");
    assert.ok(!one.active());
    await assert.rejects(one.login("anna", "no"), /^Error: Wrong user name or password$/);
    await one.login("anna", password);
    assert.ok(one.active() && editor("one").active() && one.user === "anna");

    // the second editor is told where, and nothing changes for the first
    await assert.rejects(two.login("anna", password), error => error.place === "one" && /^Anna is logged in in one, since .*Log out there first/.test(error.message));
    assert.ok(!two.active() && one.active());
    away = true;
    await assert.rejects(one.logout(), /not reachable/);
    assert.ok(one.active(), "logged out here, and nowhere else can log in");
    await assert.rejects(one.renew(), /not reachable/);
    assert.ok(editor("one").active(), "no connection is needed");
    away = false;
    await one.logout();
    await two.login("anna", password);
    assert.ok(!one.active() && !editor("one").active() && two.active());

    // the file: not readable as text, no use elsewhere, and noticed when changed
    const file = path.join(home, "two", "license.bin"), data = fs.readFileSync(file);
    assert.ok(!/anna|session|eyJ/.test(data.toString("latin1")));
    if (process.platform !== "win32") assert.strictEqual(fs.statSync(file).mode & 0o777, 0o600);
    fs.mkdirSync(path.join(home, "three"));
    fs.writeFileSync(path.join(home, "three", "license.bin"), data);
    assert.ok(!editor("three").active() && !editor("two", { id: "pc-2" }).active());
    for (const at of [0, 20, 40, data.length - 1]) {
      const changed = Buffer.from(data); changed[at] ^= 1; fs.writeFileSync(file, changed);
      const found = editor("two");
      assert.ok(!found.active() && /can't be read/.test(found.why));
    }
    fs.writeFileSync(file, data);
    // even who can write the file can't make a license: another end, another server's signature
    const held = editor("two").held, [text, sign] = held.license.split(".");
    const longer = Buffer.from(JSON.stringify({ ...JSON.parse(Buffer.from(text, "base64url")), expires: 9e15 })).toString("base64url");
    two.write({ ...held, license: `${longer}.${sign}` });
    assert.match(editor("two").why, /was not made by the login server/);
    two.write(held);
    const other = editor("two", { build: { ...build, key: server().publicKey } });
    assert.ok(!other.active() && /was not made/.test(other.why));
    // brought over with the right encryption: still for the other editor
    const four = editor("four"); four.write(held); four.read();
    assert.match(four.why, /for another editor/);

    // time
    Date.now = () => now() + 101 * 86400000;
    two.look();
    assert.ok(!two.active() && /^The license ended on/.test(two.why));
    Date.now = () => now() - 3 * 86400000;
    assert.match(editor("two").why, /clock of this machine was set back/);
    Date.now = now;
    two.look();
    assert.ok(two.active());

    // what the administrator changes counts from the next start
    await s.admin({ action: "edit", name: "anna", expires: day(300) });
    await two.renew();
    assert.strictEqual(new Date(two.expires).toISOString().slice(0, 10), day(300));
    await s.admin({ action: "edit", name: "anna", expires: day(-5) });
    await two.renew();
    assert.ok(!two.active() && /license ended on/.test(two.why) && two.held.session);
    await s.admin({ action: "edit", name: "anna", expires: day(5) });
    await two.renew();
    assert.ok(two.active());
    await s.admin({ action: "release", name: "anna" });
    await two.renew();
    assert.ok(!two.active() && /login has ended/.test(two.why) && two.user === "anna");
    await one.login("anna", password);

    // another user in the same editor: the one before is free again; another window of that editor follows
    const window = editor("one"); let told = 0; window.onDidChange(() => told++);
    await one.login("ben", bens);
    window.look();
    assert.deepStrictEqual([window.user, told], ["ben", 1]);
    await two.login("anna", password);
    console.log("PASSED");
  } finally { Date.now = now; fs.rmSync(home, { recursive: true, force: true }); }
})().catch(error => { console.error(error); process.exit(1); });
