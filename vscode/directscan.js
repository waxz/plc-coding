"use strict";
// Direct IP: which addresses that this machine reaches by itself have an OPC UA server, or answer on S7's port. One TCP
// connect to each address of the networks this machine is in, on that port only, closed at once. Runs only when a person chooses Scan.
const net = require("net");
const os = require("os");

const PORT = 4840, S7 = 102, TOGETHER = 64, WAIT = 500, LARGEST = 4;  // networks
const VIRTUAL = /^(docker|br-|veth|virbr|cni|flannel|tun|tap|tailscale|zt|wg)/i;

const open = (host, port) => new Promise(done => {
  const socket = net.connect({ host, port });
  const end = found => { socket.destroy(); done(found); };
  socket.setTimeout(WAIT, () => end(false));
  socket.on("connect", () => end(true));
  socket.on("error", () => end(false));
});

// the private networks this machine is in, as their first three numbers: of a larger one only the part around this machine
function networks(interfaces = os.networkInterfaces()) {
  const found = new Set();
  for (const [name, addresses] of Object.entries(interfaces)) for (const a of addresses || [])
    if (!a.internal && [4, "IPv4"].includes(a.family) && !VIRTUAL.test(name) && /^(10|192\.168|172\.(1[6-9]|2\d|3[01]))\./.test(a.address)) found.add(a.address.replace(/\.\d+$/, ""));
  return [...found].slice(0, LARGEST);
}

// own: [{address: opc.tcp://..., label}], this machine's simulations: listed when they run
async function servers(own, { near = networks(), probe = open, protocol = "opcua" } = {}) {
  const [wanted, label] = protocol === "s7" ? [S7, "S7 communication"] : [PORT, "OPC UA server"];
  const found = (await Promise.all(own.map(async one => { const { hostname, port } = new URL(one.address.replace(/^opc\.tcp/, "http")); return await probe(hostname, +port || PORT) ? one : undefined; }))).filter(Boolean);
  const all = near.flatMap(n => Array.from({ length: 254 }, (_, i) => `${n}.${i + 1}`)), there = [];
  await Promise.all(Array.from({ length: TOGETHER }, async () => { for (let host; (host = all.shift());) if (await probe(host, wanted)) there.push(host); }));
  const last = host => host.split(".").reduce((sum, part) => sum * 256 + +part, 0);
  return { found: [...found, ...there.sort((a, b) => last(a) - last(b)).map(address => ({ address, label }))],
    note: found.length || there.length ? "" : `no simulation runs, and ${protocol === "s7" ? "nothing answers over S7" : "no OPC UA server"} in ${near.map(n => `${n}.*`).join(", ") || "a network of this machine"}` };
}

module.exports = { servers, networks };
