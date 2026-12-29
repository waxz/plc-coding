"use strict";
// In a remote window the editor hands on the proxy of the computer the person sits at. When that is 127.0.0.1:port, it
// means this computer here, where usually nothing listens, and every connection is refused. Then, and only then, ours go
// without it: a proxy that answers is used, and in a local window a proxy that is switched off stays an error.
const { spawnSync } = require("child_process");

let remote = false, log = () => { };
const use = given => { ({ remote, log = () => { } } = given); };
const NAMES = /^(https?|all)_proxy$/i;
const loopback = host => /^(127\.\d+\.\d+\.\d+|localhost|::1|\[::1\])$/.test(host);

const known = new Map();  // "host port" -> {answers, at}
function answers(host, port) {
  const name = `${host} ${port}`, had = known.get(name);
  if (had && Date.now() - had.at < 30000) return had.answers;
  const script = "const s=require('net').connect(+process.argv[2],process.argv[1]);s.on('connect',()=>process.exit(0));s.on('error',()=>process.exit(3))";
  const said = spawnSync(process.execPath, ["-e", script, host.replace(/[[\]]/g, ""), String(port)], { env: { ELECTRON_RUN_AS_NODE: "1" }, timeout: 2000, windowsHide: true });
  const now = said.status !== 3;  // in doubt, it does
  if (!now) log(`The proxy ${host}:${port} is an address of the computer you sit at and does not answer here: going without it.`);
  known.set(name, { answers: now, at: Date.now() });
  return now;
}

// the environment for a program we start
function environment() {
  const env = { ...process.env };
  if (remote) for (const name of Object.keys(env).filter(n => NAMES.test(n))) {
    let to;
    try { to = new URL(env[name].includes("://") ? env[name] : `http://${env[name]}`); } catch { continue; }
    if (loopback(to.hostname) && !answers(to.hostname, to.port || 80)) delete env[name];
  }
  return env;
}

// the "host:port" on this computer that refused, although the request was for another one: a proxy
function refused(error, url) {
  if (loopback(new URL(url).hostname)) return;
  for (let e = error, n = 0; e && n < 6; e = e.cause || e.errors?.[0], n++) {
    if (e.code === "ECONNREFUSED" && loopback(e.address || "")) return `${e.address}:${e.port}`;
    const [, at] = /ECONNREFUSED (\S+:\d+)|PROXY (\S+:\d+)/.exec(e.message || "")?.filter(Boolean) || [];
    if (at && loopback(at.replace(/:\d+$/, ""))) return at;
  }
}

// fetch, once more without the editor's proxy when that refused. Nothing was sent by then.
async function reach(url, options) {
  try { return await fetch(url, options); } catch (error) {
    const at = !options?.signal?.aborted && refused(error, url), direct = globalThis.__vscodeOriginalFetch;  // the editor puts its own fetch over Node's
    if (!at) throw error;
    if (!remote || !direct) throw Object.assign(new Error(`the proxy ${at} set in the editor or the system does not answer`), { proxy: at });
    log(`${new URL(url).host}: the proxy ${at} does not answer here: going without it.`);
    return direct(url, options);
  }
}

module.exports = { use, environment, reach };
