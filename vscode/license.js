"use strict";
// Activation: a login at the login server (login-server/) gives a license that is signed there, for this user, this
// editor on this machine, and until a day. It is checked here with the public key that the package was built with, so
// it needs no connection. The file that keeps it is encrypted, with a key made from this machine, user and editor.
const { execFileSync } = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const os = require("os");
const path = require("path");

const BUILD = null;  // package.py --login-server puts {"server": "https://...", "key": "..."} here; null: no activation

const DAY = 86400000, FILE = "license.bin", HEAD = Buffer.from("plc-proof-1\n");

function machine() {  // stays the same over updates of the editor and of the system
  const run = (program, args, pattern) => pattern.exec(execFileSync(program, args, { encoding: "utf8", timeout: 5000, windowsHide: true, stdio: ["ignore", "pipe", "ignore"] }))?.[1];
  try {
    const id = process.platform === "win32" ? run(path.join(process.env.SystemRoot || "C:\\Windows", "System32", "reg.exe"), ["query", "HKLM\\SOFTWARE\\Microsoft\\Cryptography", "/v", "MachineGuid"], /MachineGuid\s+REG_SZ\s+(\S+)/)
      : process.platform === "darwin" ? run("/usr/sbin/ioreg", ["-rd1", "-c", "IOPlatformExpertDevice"], /"IOPlatformUUID" = "([^"]+)"/)
      : fs.readFileSync(fs.existsSync("/etc/machine-id") ? "/etc/machine-id" : "/var/lib/dbus/machine-id", "utf8").trim();
    if (id) return id;
  } catch { }
  return os.hostname();
}

class License {
  // folder: this editor's own one (globalStorage); place: how the login server names this editor to people
  constructor({ folder, place, build, log = () => {}, id = machine() }) {
    Object.assign(this, { file: path.join(folder, FILE), place, build, log });
    this.needed = !!build;
    this.secret = [id, os.userInfo().username, path.resolve(folder)].join("\n");
    this.device = crypto.createHash("sha256").update(`device\n${this.secret}`).digest("hex");
    this.heard = [];
    this.why = "";  // why there is no license, for a person
    if (this.needed) this.read();
    this.was = this.active();
  }

  onDidChange(run) { this.heard.push(run); }
  tell() { this.was = this.active(); for (const run of this.heard) run(); }
  // asked now and then: the license may have ended, or another window of this editor logged in or out
  look() {
    if (!this.needed) return;
    const before = JSON.stringify([this.held, this.why]);
    this.read();
    if (this.was !== this.active() || before !== JSON.stringify([this.held, this.why])) this.tell();
  }

  active() { return !this.needed || !!this.told && this.told.expires > Date.now(); }
  get user() { return this.told?.user || this.held?.user || ""; }
  get expires() { return this.told?.expires; }

  // ---- the file ----
  key(salt) { return Buffer.from(crypto.hkdfSync("sha256", this.secret, salt, "plc-proof license file", 32)); }
  read() {
    this.told = undefined;
    let data;
    try { data = fs.readFileSync(this.file); } catch { if (this.held) this.why = ""; this.held = undefined; return; }
    try {
      if (!data.subarray(0, HEAD.length).equals(HEAD)) throw new Error("not a license");
      const body = data.subarray(HEAD.length), open = crypto.createDecipheriv("aes-256-gcm", this.key(body.subarray(0, 16)), body.subarray(16, 28));
      open.setAAD(HEAD);
      open.setAuthTag(body.subarray(28, 44));
      this.held = JSON.parse(Buffer.concat([open.update(body.subarray(44)), open.final()]).toString("utf8"));
    } catch {  // changed, or brought from another machine
      this.held = undefined;
      this.why = "The license on this machine can't be read: log in again.";
      return;
    }
    this.why = this.held.why || "";
    if (!this.held.license) return;
    try { this.told = this.check(this.held.license); } catch (error) { this.why = error.message; return; }
    if (Date.now() < Math.max(this.held.seen || 0, this.told.issued) - DAY) {
      this.told = undefined;
      this.why = "The clock of this machine was set back: set it right.";
    } else if (!this.active()) this.why = `The license ended on ${new Date(this.told.expires).toISOString().slice(0, 10)}: ask the administrator, then check again.`;
    else if (Date.now() > (this.held.seen || 0) + 3600000) this.write({ ...this.held, seen: Date.now() });
  }
  write(held) {
    const salt = crypto.randomBytes(16), iv = crypto.randomBytes(12), seal = crypto.createCipheriv("aes-256-gcm", this.key(salt), iv);
    seal.setAAD(HEAD);
    const text = Buffer.concat([seal.update(JSON.stringify(held), "utf8"), seal.final()]);
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    const beside = `${this.file}.${process.pid}`;
    fs.writeFileSync(beside, Buffer.concat([HEAD, salt, iv, seal.getAuthTag(), text]), { mode: 0o600 });
    fs.renameSync(beside, this.file);
    this.held = held;
  }
  check(license) {
    const [text, sign] = String(license).split(".");
    const key = crypto.createPublicKey({ format: "jwk", key: { kty: "OKP", crv: "Ed25519", x: this.build.key } });
    if (!sign || !crypto.verify(null, Buffer.from(`plc-proof-license:${text}`), key, Buffer.from(sign, "base64url"))) throw new Error("This license was not made by the login server of this extension.");
    const told = JSON.parse(Buffer.from(text, "base64url").toString("utf8"));
    if (told.v !== 1 || told.device !== this.device) throw new Error("This license is for another editor: log in again.");
    return told;
  }

  // ---- the login server: one request each, no connection stays ----
  async ask(what, body) {
    let answer;
    try {
      answer = await fetch(`${this.build.server}/v1/${what}`, { method: "POST", redirect: "manual", signal: AbortSignal.timeout(20000),
        headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    } catch (error) { throw new Error(`The login server is not reachable: ${error.cause?.message || error.message}`); }
    const said = await answer.json().catch(() => undefined);
    if (answer.ok && said) return said;
    throw Object.assign(new Error(said?.error ? said.error[0].toUpperCase() + said.error.slice(1) : `HTTP ${answer.status}: is this the login server?`), { status: said?.error ? answer.status : 0, place: said?.place });
  }
  async login(user, password) {
    this.read();
    const before = this.held;
    const said = await this.ask("login", { user, password, device: this.device, place: this.place });
    this.check(said.license);
    this.write({ user: said.user, license: said.license, session: said.session, seen: Date.now() });
    this.read();
    this.tell();
    // another user was logged in here: that one is free to log in elsewhere
    if (before?.session && before.user !== said.user) await this.ask("logout", { session: before.session }).catch(error => this.log(`${before.user} is still logged in here for the login server: ${error.message}`));
    return this.told;
  }
  async logout() {
    this.read();
    if (this.held?.session) await this.ask("logout", { session: this.held.session });  // it fails: still logged in, or nobody could log in elsewhere
    fs.rmSync(this.file, { force: true });
    this.held = this.told = undefined;
    this.why = "";
    this.tell();
  }
  // Takes up what the administrator changed. Without a connection the license counts as it is.
  async renew() {
    this.read();
    const { session, user } = this.held || {};
    if (!session) return;
    const same = () => { this.read(); return this.held?.session === session; };  // nobody logged in or out here meanwhile
    try {
      const said = await this.ask("renew", { session, device: this.device });
      if (!same()) return;
      this.check(said.license);
      this.write({ ...this.held, license: said.license, why: "", seen: Date.now() });
    } catch (error) {
      if (![401, 403].includes(error.status)) throw error;
      if (!same()) return;
      this.write({ ...(error.status === 403 ? { ...this.held, license: undefined } : { user }), why: `${error.message}.` });  // 403: it may be allowed again
    }
    this.read();
    this.tell();
  }
}

module.exports = { License, BUILD };
