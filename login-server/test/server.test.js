import assert from "node:assert/strict";
import { createPublicKey, verify } from "node:crypto";
import { test } from "node:test";
import { server } from "./fake.js";

const A = "a".repeat(64), B = "b".repeat(64), LATER = "2099-12-31";
async function withAnna() {
  const s = server(), [status, { password }] = await s.admin({ action: "add", name: "Anna", expires: LATER, note: "Line 1" });
  assert.equal(status, 200);
  return { ...s, password, login: (device, place, word = password) => s.ask("/v1/login", { user: "anna", password: word, device, place }) };
}

test("a login gives a license that the public key proves, for that device", async () => {
  const s = await withAnna(), [status, said] = await s.login(A, "Code on PC-1"), [text, sign] = said.license.split(".");
  assert.equal(status, 200);
  const key = createPublicKey({ format: "jwk", key: { kty: "OKP", crv: "Ed25519", x: s.publicKey } });
  assert.ok(verify(null, Buffer.from(`plc-proof-license:${text}`), key, Buffer.from(sign, "base64url")));
  const told = JSON.parse(Buffer.from(text, "base64url"));
  assert.deepEqual([told.user, told.device, told.expires], ["anna", A, Date.parse("2099-12-31T23:59:59.999Z")]);
  assert.deepEqual(Object.keys(said).sort(), ["expires", "license", "session", "user"]);
  const kept = JSON.stringify([...s.store]);
  assert.ok(!kept.includes(s.password) && !kept.includes(said.session), "a secret is stored as it is");
  assert.ok(!JSON.stringify((await s.admin())[1]).includes("$"), "the page gets the hash");
});

test("one editor at a time: the second is told where to log out", async () => {
  const s = await withAnna(), [, first] = await s.login(A, "Code on PC-1");
  const [status, said] = await s.login(B, "Antigravity on PC-2");
  assert.equal(status, 409);
  assert.match(said.error, /^anna is logged in in Code on PC-1, since .* UTC\. Log out there first/);
  assert.equal((await s.ask("/v1/renew", { session: first.session, device: A }))[0], 200);  // the first one is not touched
  const [again, second] = await s.login(A, "Code on PC-1");  // the same editor, whose answer was lost
  assert.equal(again, 200);
  assert.equal((await s.ask("/v1/logout", { session: first.session }))[0], 200);  // an old session ends nothing
  assert.equal((await s.login(B))[0], 409);
  assert.equal((await s.ask("/v1/renew", { session: second.session, device: B }))[0], 401);  // copied to another editor
  await s.ask("/v1/logout", { session: second.session });
  assert.equal((await s.login(B))[0], 200);
});

test("two that ask at the same moment: one gets it", async () => {
  const s = await withAnna();
  for (let n = 0; n < 5; n++) {
    const both = await Promise.all([s.login(A), s.login(B), s.login(B)]), won = both.filter(([status]) => status === 200);
    assert.ok(won.length === 1 || won.length === 2 && both[0][0] === 409, JSON.stringify(both.map(([status]) => status)));
    await s.admin({ action: "release", name: "anna" });
  }
});

test("a change while a password is checked: the login does not undo it", async () => {
  const s = await withAnna(), get = s.env.USERS.get;
  for (const action of ["block", "password"]) {
    s.env.USERS.get = () => ({ act: async (what, ...given) => {
      const found = await get().act(what, ...given);
      if (what === "find") { s.env.USERS.get = get; await s.admin({ action, name: "anna" }); }
      return found;
    } });
    assert.deepEqual(await s.login(A), [409, { error: "this user was changed just now: try again" }]);
    await s.admin({ action: "unblock", name: "anna" });
  }
});

test("the list, sorted, with who is logged in", async () => {
  const s = await withAnna();
  for (const name of ["carl", "ben", "dora", "emil"]) await s.admin({ action: "add", name, expires: LATER, note: "\u{1F600}".repeat(120) });
  await s.login(A, "Code on PC-1");
  const [, { users }] = await s.admin();
  assert.deepEqual(users.map(u => [u.name, u.place]), [["anna", "Code on PC-1"], ["ben", undefined], ["carl", undefined], ["dora", undefined], ["emil", undefined]]);
});

test("who may not log in", async () => {
  const s = await withAnna();
  for (const [name, word] of [["anna", "wrong"], ["nobody", s.password], ["x' OR 1=1", "x"]])
    assert.deepEqual(await s.ask("/v1/login", { user: name, password: word, device: A }), [401, { error: "wrong user name or password" }]);
  await s.admin({ action: "edit", name: "anna", expires: "2020-01-01" });
  assert.match((await s.login(A))[1].error, /license ended on 2020-01-01/);
  await s.admin({ action: "edit", name: "anna", expires: LATER });
  const [, { session }] = await s.login(A);
  await s.admin({ action: "block", name: "anna" });
  assert.equal((await s.ask("/v1/renew", { session, device: A }))[0], 401);
  assert.equal((await s.login(A))[0], 403);
  await s.admin({ action: "unblock", name: "anna" });
  const [, { password }] = await s.admin({ action: "password", name: "anna" });
  assert.equal((await s.login(A))[0], 401);
  assert.equal((await s.login(A, "x", password))[0], 200);
  await s.admin({ action: "release", name: "anna" });
  assert.equal((await s.login(B, "x", password))[0], 200);
  s.book.most = s.book.tries.get("name:anna").count;
  assert.equal((await s.login(B, "x", password))[0], 429);
  assert.deepEqual(s.seen.slice(-2), ["ip:1.2.3.4", "name:anna"]);
});

test("ten attempts a minute", () => {
  const { book } = server();
  book.most = 10;
  for (let n = 0; n < 10; n++) assert.ok(book.allow(["a"], n));
  assert.ok(!book.allow(["b", "a"], 20) && book.allow(["b"], 20) && !book.allow(["a"], 59999) && book.allow(["a"], 60001));
});

test("the administrator's part is the administrator's", async () => {
  const s = await withAnna(), own = { origin: "https://login.example" };
  assert.equal((await s.ask("/api/users"))[0], 401);
  assert.equal((await s.ask("/api/users", { action: "delete", name: "anna" }, own))[0], 401);
  assert.equal((await s.ask("/api/users", { action: "delete", name: "anna" }, { ...own, cookie: "__Host-plc-proof=9999999999999.x.admin" }))[0], 401);
  assert.equal((await s.ask("/api/login", { user: "admin", password: "no" }, own))[0], 401);
  assert.equal((await s.ask("/api/login", { user: "admin", password: s.env.ADMIN_PASSWORD }))[0], 403);  // from another page
  const cookie = (await s.fetch("/api/login", { user: "admin", password: s.env.ADMIN_PASSWORD }, own)).headers.get("set-cookie");
  assert.match(cookie, /HttpOnly; Secure; SameSite=Strict/);
  for (const wrong of [{ action: "add", name: "a b", expires: LATER }, { action: "add", name: "ben", expires: "2026-02-31" }, { action: "x", name: "anna" }, { action: "add", name: "admin", expires: LATER }]) assert.equal((await s.admin(wrong))[0], 400);
  assert.equal((await s.admin({ action: "add", name: "anna", expires: LATER }))[0], 409);
  assert.equal((await s.admin({ action: "edit", name: "ben", expires: LATER }))[0], 404);
  assert.deepEqual((await s.admin({ action: "delete", name: "anna" }))[1], { users: [] });
});

test("requests that are none, and a server without its secrets", async () => {
  const s = await withAnna();
  assert.equal((await s.ask("/v1/login", "{"))[0], 400);
  assert.equal((await s.ask("/v1/login", { user: "anna", password: s.password, device: "x" }))[0], 400);
  assert.equal((await s.ask("/v1/login", "x".repeat(5000)))[0], 413);
  assert.equal((await s.ask("/v1/login", {}, { "content-type": "text/plain" }))[0], 415);
  assert.equal((await s.ask("/v1/login", {}, {}, "http://login.example"))[0], 403);
  assert.equal((await s.ask("/v1/users"))[0], 404);
  s.env.ADMIN_PASSWORD = "short";
  assert.equal((await s.login(A))[0], 503);
});

test("a user's own page: what it tells, and a new password", async () => {
  const s = await withAnna(), own = { origin: "https://login.example" };
  const enter = async (user, password) => { const r = await s.fetch("/api/login", { user, password }, own); return [r.status, await r.json(), { ...own, cookie: r.headers.get("set-cookie")?.split(";")[0] }]; };
  await s.login(A, "Code on PC-1");
  const [status, told, anna] = await enter("Anna", s.password);
  assert.deepEqual([status, told.user, told.place, told.admin, JSON.stringify(told).includes("$")], [200, "anna", "Code on PC-1", undefined, false]);
  assert.deepEqual(await s.ask("/api/me", undefined, anna), [200, told]);
  assert.deepEqual(await s.ask("/api/me"), [200, {}]);
  // it is no administrator's cookie, whatever name is put in it
  assert.equal((await s.ask("/api/users", undefined, anna))[0], 403);
  assert.equal((await s.ask("/api/users", undefined, { ...own, cookie: anna.cookie.replace(/anna$/, "admin") }))[0], 401);
  for (const bad of ["short", "a".repeat(20), "my-anna-is-here"]) assert.equal((await s.ask("/api/password", { password: bad }, anna))[0], 400);
  assert.equal((await s.ask("/api/password", { password: "horse battery staple" }, own))[0], 401);
  assert.equal((await s.ask("/api/password", { password: "horse battery staple" }, { cookie: anna.cookie, origin: "https://elsewhere.example" }))[0], 403);
  const changed = await s.fetch("/api/password", { password: "horse battery staple" }, anna);
  assert.equal(changed.status, 200);
  assert.equal((await s.login(A))[0], 401);  // the old one
  assert.equal((await s.login(A, "Code on PC-1", "horse battery staple"))[0], 200);
  assert.deepEqual((await s.ask("/api/me", undefined, anna))[1], {});  // other pages are logged out, this one is not
  assert.equal((await s.ask("/api/me", undefined, { cookie: changed.headers.get("set-cookie").split(";")[0] }))[1].user, "anna");
  // the administrator sets another one, or blocks
  const [, , again] = await enter("anna", "horse battery staple");
  await s.admin({ action: "block", name: "anna" });
  assert.equal((await s.ask("/api/password", { password: "another long one" }, again))[0], 401);
  assert.equal((await enter("anna", "horse battery staple"))[0], 403);
  assert.deepEqual((await enter("admin", s.env.ADMIN_PASSWORD)).slice(0, 2), [200, { user: "admin", admin: true }]);
  assert.equal((await s.ask("/v1/login", { user: "admin", password: s.env.ADMIN_PASSWORD, device: A }))[0], 403);
});

test("a password that was stored before they were mixed with the secret still fits", async () => {
  const s = await withAnna(), { pbkdf2Sync } = await import("node:crypto");
  s.store.set("user:anna", { ...s.store.get("user:anna"), password: `pbkdf2$5000$salt$${pbkdf2Sync("old one", "salt", 5000, 32, "sha256").toString("base64url")}` });
  assert.equal((await s.login(A, "x", "old one"))[0], 200);
  assert.equal((await s.login(A, "x", "wrong"))[0], 401);
});
