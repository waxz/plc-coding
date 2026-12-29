// The login server of PLC Proof. It knows users and their licenses, and nothing about bridges or PLCs.
//   POST /v1/login   {user, password, device, place} -> {user, expires, license, session}
//                    409 when the user is logged in in another editor: it says where. Nothing is sent to that one
//   POST /v1/renew   {session, device} -> {user, expires, license}   a changed end of the license; 401: that login has ended
//   POST /v1/logout  {session}
//   /api/...         for the pages in public/: a user's own page, and the administrator's
// It runs as a Worker (index.js) or on Pages (pages/), with the same storage.
// Who is logged in where is decided by one Durable Object (users.js), so of two logins at the same moment one wins.
// A license is signed here, for one device. The editor checks it with the public key it was packed with, so it needs no
// connection, and a changed or copied one is worth nothing.

// Few rounds, for the 10 ms of processor time of Workers' free plan. What makes up for it: a password is mixed with a
// secret that is not in the storage, so who has the storage alone can try nothing.
const LARGEST = 4096, ITERATIONS = 5000;
const ADMIN = "admin", COOKIE = "__Host-plc-proof", HOURS = { admin: 8, user: 0.5 }, SHORTEST = 12;
const NAME = /^[a-z0-9][a-z0-9._@-]{0,59}$/, DEVICE = /^[0-9a-f]{64}$/;

class Refused extends Error { constructor(status, text, more) { super(text); Object.assign(this, { status, more }); } }

const HEADERS = { "cache-control": "no-store", "x-content-type-options": "nosniff", "referrer-policy": "no-referrer", "x-frame-options": "DENY",
  "strict-transport-security": "max-age=31536000" };
const say = (status, body, more) => new Response(JSON.stringify(body), { status, headers: { ...HEADERS, "content-type": "application/json", ...more } });
// ---- bytes ----
const bytes = text => new TextEncoder().encode(text);
const base64 = data => btoa(String.fromCharCode(...new Uint8Array(data))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unbase64 = text => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
const random = size => base64(crypto.getRandomValues(new Uint8Array(size)));
const digest = async text => base64(await crypto.subtle.digest("SHA-256", bytes(text)));
function same(a, b) { let odd = a.length ^ b.length; for (let n = 0; n < a.length; n++) odd |= a.charCodeAt(n) ^ b.charCodeAt(n % (b.length || 1)); return odd === 0; }
async function mac(key, text) {
  const made = await crypto.subtle.importKey("raw", bytes(key), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return base64(await crypto.subtle.sign("HMAC", made, bytes(text)));
}

// ---- passwords ----
async function hash(env, password, salt = random(16), iterations = ITERATIONS, mixed = "mixed") {
  const secret = mixed === "mixed" ? await mac(env.LICENSE_KEY.trim(), `password:${password}`) : password;  // the first ones were not mixed
  const key = await crypto.subtle.importKey("raw", bytes(secret), "PBKDF2", false, ["deriveBits"]);
  return `${mixed}$${iterations}$${salt}$${base64(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: bytes(salt), iterations }, key, 256))}`;
}
async function fits(env, password, kept) {
  const [mixed, iterations, salt] = kept.split("$");
  return same(await hash(env, password, salt, +iterations, mixed), kept);
}
const NOBODY = `mixed$${ITERATIONS}$nobody$x`;  // an unknown name takes as long as a known one
const LETTERS = "abcdefghjkmnpqrstuvwxyz23456789";  // none that look alike
function newPassword() {
  const picked = [];
  while (picked.length < 20) for (const b of crypto.getRandomValues(new Uint8Array(32))) if (b < 248 && picked.length < 20) picked.push(LETTERS[b % 31]);
  return picked.join("").replace(/(.{5})(?=.)/g, "$1-");
}

// ---- requests ----
async function read(request) {
  if (!/^application\/json\b/i.test(request.headers.get("content-type") || "")) throw new Refused(415, "send JSON");
  if (+(request.headers.get("content-length") || 0) > LARGEST) throw new Refused(413, "too large");
  const text = await request.text();
  if (text.length > LARGEST) throw new Refused(413, "too large");
  try { const said = JSON.parse(text); if (said && typeof said === "object" && !Array.isArray(said)) return said; } catch { }
  throw new Refused(400, "send a JSON object");
}
async function limit(env, ...keys) {
  if (!await users(env, "allow", keys)) throw new Refused(429, "too many attempts: wait a minute");
}
const from = request => `ip:${request.headers.get("cf-connecting-ip") || "unknown"}`;
// the user whose name and password these are
async function known(request, env, said) {
  const name = String(said.user ?? "").trim().toLowerCase(), { password } = said;
  if (typeof password !== "string" || !password || password.length > 200 || !name) throw new Refused(400, "user and password");
  await limit(env, from(request), `name:${name.slice(0, 60)}`);
  if (name === ADMIN) {
    if (!same(await mac(env.ADMIN_PASSWORD, "password"), await mac(password, "password"))) throw new Refused(401, "wrong user name or password");
    return { name };
  }
  const user = NAME.test(name) ? await users(env, "find", name) : null;
  if (!await fits(env, password, user?.password || NOBODY) || !user) throw new Refused(401, "wrong user name or password");
  return { name, user };
}
const nameOf = value => { const name = String(value ?? "").trim().toLowerCase(); if (!NAME.test(name)) throw new Refused(400, "a user name: letters, digits and . _ - @"); return name; };
const day = ms => new Date(ms).toISOString().slice(0, 10);
const users = (env, what, ...given) => env.USERS.get(env.USERS.idFromName("users")).act(what, ...given);

// ---- the editor's requests ----
async function license(env, name, user, device) {
  const key = await crypto.subtle.importKey("pkcs8", unbase64(env.LICENSE_KEY.trim()), { name: "Ed25519" }, false, ["sign"]);
  const text = base64(bytes(JSON.stringify({ v: 1, user: name, device, expires: user.expires, issued: Date.now() })));
  return { user: name, expires: user.expires, license: `${text}.${base64(await crypto.subtle.sign({ name: "Ed25519" }, key, bytes(`plc-proof-license:${text}`)))}` };
}
function valid(user) {
  if (user.disabled) throw new Refused(403, "this user is blocked: ask the administrator");
  if (user.expires <= Date.now()) throw new Refused(403, `the license ended on ${day(user.expires)}: ask the administrator`);
}
const elsewhere = (name, { place, since }) => new Refused(409, `${name} is logged in in ${place}, since ${new Date(since).toISOString().slice(0, 16).replace("T", " ")} UTC. Log out there first, then log in here`,
  { place, since });

async function login(request, env) {
  const said = await read(request);
  if (!DEVICE.test(said.device)) throw new Refused(400, "device");
  const place = String(said.place ?? "").replace(/[^\p{L}\p{N}\p{P}\p{S} ]/gu, "").slice(0, 80) || "another editor";
  const { name, user } = await known(request, env, said);
  if (!user) throw new Refused(403, "admin is for the login server's page only: log in in the editor as a user");
  valid(user);
  const session = `${name}:${random(32)}`;
  const { since, there } = await users(env, "login", name, { password: user.password, device: said.device, place, session: await digest(session) });
  if (there) throw elsewhere(name, there);
  if (!since) throw new Refused(409, "this user was changed just now: try again");
  return say(200, { ...await license(env, name, user, said.device), session });
}
async function sessionOf(session) {  // [name, hash]
  const name = typeof session === "string" && session.length < 200 ? session.slice(0, Math.max(0, session.lastIndexOf(":"))) : "";
  return NAME.test(name) ? [name, await digest(session)] : undefined;
}
async function renew(request, env) {
  const { session, device } = await read(request);
  await limit(env, `${from(request)}:renew`);
  const asked = await sessionOf(session), user = asked && await users(env, "holder", ...asked);
  if (user?.login.device !== device) throw new Refused(401, "this login has ended: log in again");
  valid(user);
  return say(200, await license(env, asked[0], user, device));
}
async function logout(request, env) {
  const { session } = await read(request);
  const asked = await sessionOf(session);
  if (asked) await users(env, "logout", ...asked);
  return say(200, { ended: true });  // one that had ended already is no error
}

// ---- the pages ----
// Who is logged in on the page: nothing is stored, the cookie is signed. A user's ends with the password it was made with
const signed = (env, name, until, user) => user ? mac(env.LICENSE_KEY.trim(), `page:${name}:${until}:${user.password}`) : mac(env.ADMIN_PASSWORD, `page:${ADMIN}:${until}`);
const cookie = (value, age) => ({ "set-cookie": `${COOKIE}=${value}; Path=/; Max-Age=${age}; HttpOnly; Secure; SameSite=Strict` });
async function enter(env, name, user) {
  const age = HOURS[user ? "user" : "admin"] * 3600, until = Date.now() + age * 1000;
  return cookie(`${until}.${await signed(env, name, until, user)}.${name}`, age);
}
async function visitor(request, env) {  // {name, user}; {name} for the administrator; {} for nobody
  const [, until, sign, name] = new RegExp(`(?:^|;\\s*)${COOKIE}=(\\d+)\\.([\\w-]+)\\.([a-z0-9._@-]+)(?:;|$)`).exec(request.headers.get("cookie") || "") || [];
  if (!until || +until < Date.now()) return {};
  const user = name === ADMIN ? undefined : await users(env, "find", name);
  return (name === ADMIN || user && !user.disabled) && same(sign, await signed(env, name, until, user)) ? { name, user } : {};
}
const about = (name, user) => user ? { user: name, expires: user.expires, place: user.login?.place, since: user.login?.since } : { user: name, admin: true };
async function pageLogin(request, env) {
  const { name, user } = await known(request, env, await read(request));
  if (user?.disabled) throw new Refused(403, "this user is blocked: ask the administrator");
  return say(200, about(name, user), await enter(env, name, user));
}
async function me(request, env) {
  const { name, user } = await visitor(request, env);
  return say(200, name ? about(name, user) : {});
}
async function ownPassword(request, env) {
  const { password } = await read(request), { name, user } = await visitor(request, env);
  if (!user) throw new Refused(401, "log in again");
  await limit(env, `${from(request)}:password`);
  if (typeof password !== "string" || password.length < SHORTEST || password.length > 200) throw new Refused(400, `a password has at least ${SHORTEST} characters`);
  if (password.toLowerCase().includes(name) || new Set(password).size < 5) throw new Refused(400, "this password is easy to guess: choose another");
  const kept = await hash(env, password);
  if (!await users(env, "renew", name, user.password, kept)) throw new Refused(409, "the password was changed just now: log in again");
  return say(200, {}, await enter(env, name, { password: kept }));
}

// ---- the administrator ----
const endOf = value => {
  const end = /^\d{4}-\d\d-\d\d$/.test(value) ? Date.parse(`${value}T23:59:59.999Z`) : NaN;
  if (Number.isNaN(end) || day(end) !== value) throw new Refused(400, "the license's last day: YYYY-MM-DD");
  return end;
};
const ACTIONS = ["add", "edit", "password", "block", "unblock", "release", "delete"];
async function change(request, env) {
  const { action, ...said } = await read(request), name = nameOf(said.name);
  if (action === "add" && name === ADMIN) throw new Refused(400, "admin is the administrator's own name");
  if (!ACTIONS.includes(action)) throw new Refused(400, "action");
  const password = ["add", "password"].includes(action) ? newPassword() : undefined;
  const refused = await users(env, "change", action, name, { note: String(said.note ?? "").trim().slice(0, 200),
    ...(["add", "edit"].includes(action) ? { expires: endOf(said.expires) } : {}), ...(password ? { password: await hash(env, password) } : {}) });
  if (refused) throw refused === "there" ? new Refused(409, `${name} is there already`) : new Refused(404, `there is no user ${name}`);
  return say(200, { users: await users(env, "list"), ...(password ? { password } : {}) });
}

const ROUTES = { "POST /v1/login": login, "POST /v1/renew": renew, "POST /v1/logout": logout,
  "POST /api/login": pageLogin, "GET /api/me": me, "POST /api/password": ownPassword, "POST /api/logout": () => say(200, {}, cookie("", 0)),
  "GET /api/users": async (_, env) => say(200, { users: await users(env, "list") }), "POST /api/users": change };

export async function app(request, env) {
  const { protocol, hostname, origin, pathname } = new URL(request.url), route = `${request.method} ${pathname}`;
  try {
    if (protocol !== "https:" && !["localhost", "127.0.0.1"].includes(hostname)) throw new Refused(403, "use https");
    if (!Object.hasOwn(ROUTES, route)) throw new Refused(404, "not found");
    const missing = [!env.USERS && "the storage USERS is not connected", !/^[\w+/=-]{60,}$/.test((env.LICENSE_KEY || "").trim()) && "the secret LICENSE_KEY is not a key", (env.ADMIN_PASSWORD || "").length < 16 && "the secret ADMIN_PASSWORD needs 16 characters"].filter(Boolean);
    if (missing.length) throw new Refused(503, `the login server is not set up: ${missing.join(", ")} (login-server/README.md)`);
    if (pathname.startsWith("/api/") && request.method === "POST" && request.headers.get("origin") !== origin) throw new Refused(403, "only from the server's own pages");
    if (pathname === "/api/users") {
      const { name, user } = await visitor(request, env);
      if (name !== ADMIN || user) throw new Refused(name ? 403 : 401, "log in as the administrator");
    }
    return await ROUTES[route](request, env);
  } catch (error) {
    if (error instanceof Refused) return say(error.status, { error: error.message, ...error.more });
    console.error(error.stack || String(error));  // the server's log; nothing of it is told outside
    return say(500, { error: "the login server failed: see its log" });
  }
}
