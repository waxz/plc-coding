// The Runners section: the two things that run a program, softplc on this machine and PLCs reached through TIA
// (directly or through the bridge), with their PLCs, live states and Start, STOP and Restart.
//
// States are read every few seconds with a state query that takes no lease on the bridge. Listing PLCSIM's
// instances and scanning the network do take it, so they happen on Scan and after a Start or Stop only.
"use strict";
const vscode = require("vscode");
const readline = require("readline");
const project = require("./project");

const OPEN = vscode.TreeItemCollapsibleState.Expanded;
const icon = (name, color) => color ? new vscode.ThemeIcon(name, new vscode.ThemeColor(color)) : new vscode.ThemeIcon(name);
const RUN = () => icon("pass-filled", "testing.iconPassed"), STOP = () => icon("debug-stop", "testing.iconFailed");

// The PLCs TIA reaches, from what is known: [{name, address, instance, state, kind: "plcsim"|"real"|"device"|"?"}].
// configured: [{name, address, instance}] of the project; target: the chosen PLC's address; instances: PLCSIM's
// last list; states: address -> the last state query; devices: the last network scan.
function bridged({ configured = [], target, instances = [], states = {}, devices = [] }) {
  const rows = [], taken = new Set();
  const named = address => configured.find(p => p.address === address)?.name;
  for (const one of instances) {
    const address = one.addresses?.[0] || "";
    const live = states[address];
    rows.push({ name: named(address) || one.name, address, instance: one.name, kind: "plcsim",
      state: String((live?.instance === one.name && live.state !== "?" ? live.state : one.state) || "?").toUpperCase() });
    (one.addresses || []).forEach(a => taken.add(a));
  }
  for (const { name, address } of [...configured, ...(target ? [{ address: target }] : [])]) {
    if (!address || taken.has(address)) continue;
    taken.add(address);
    const live = states[address];
    rows.push({ name: name || `PLC ${address}`, address, instance: live?.instance || "", error: live?.error,
      kind: !live ? "?" : live.instance ? "plcsim" : live.kind === "real" ? "real" : "?", state: live?.state || "?" });
  }
  for (const device of devices) {
    if (!device.ip || device.ip === "0.0.0.0" || taken.has(device.ip)) continue;
    taken.add(device.ip);
    rows.push({ name: device.name || device.mac, address: device.ip, kind: "device", state: "", type: device.type, device });
  }
  return rows;
}

// deps: {soft, start(args) -> child, bridge(args) -> result, bridgeUrl(), link() -> the bridge's login state,
//        memory, root() -> folder, output}
class Runners {
  constructor(deps) {
    this.deps = deps;
    this.instances = deps.memory.get("plcsimInstances") || [];
    this.devices = [];
    this.servers = [];  // OPC UA servers a scan found that are no instance of this project
    this.states = {};
    this.said = "";  // why the last scan of the TIA side found nothing
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
    deps.soft.onDidChangeTreeData(() => this.refresh());
  }

  refresh() { this.changed.fire(); }
  getTreeItem(item) { return item; }
  // the project file's runner (under git); this workspace's choice for a folder that has none
  active() {
    const chosen = project.read(this.deps.root()).runner || this.deps.memory.get("runner");
    return chosen === "bridge" ? "bridge" : "softplc";
  }
  async use(runner) {
    await this.deps.memory.update("runner", runner);
    await this.deps.setRunner?.(runner);
    this.refresh();
  }

  // the project's PLCs and where TIA reaches them (plc-project.json, else tia-project.json)
  configured() {
    return project.read(this.deps.root()).plcs;
  }

  rows() {
    return bridged({ configured: this.configured(), target: this.deps.memory.get("ip"), instances: this.instances,
      states: this.states, devices: this.devices });
  }

  async getChildren(node) {
    const row = (label, iconPath, description, more) => Object.assign(new vscode.TreeItem(label, more?.collapsibleState),
      { iconPath, description }, more);
    const active = this.active();
    const runner = (id, label, description, tooltip) => row(label, icon(active === id ? "circle-filled" : "circle-outline"),
      (active === id ? "active · " : "") + description, { id: `runner:${id}`, runner: id, collapsibleState: OPEN,
        contextValue: active === id ? "runner-active" : "runner", tooltip: `${tooltip}\nThe active runner is where monitoring reads from.` });
    if (!node) {
      let listed = [];
      try { listed = await this.deps.soft.instances(); } catch { }
      const url = this.deps.bridgeUrl(), state = this.deps.link();
      const login = !url ? "" : !state ? "checking…" : !state.connected ? "not connected" : state.token === "ok" ? "token ok" : `token ${state.token}`;
      return [runner("softplc", "softplc", `this machine · ${listed.length} PLC${listed.length === 1 ? "" : "s"}`, "The soft CPU: no TIA, no PLC."),
        runner("bridge", url ? "TIA Bridge" : "TIA Portal", url ? `${url.replace(/^https?:\/\//, "")} · ${login}` : "on this machine",
          url ? "PLCSIM and PLCs reached from the TIA PC." : "PLCSIM and PLCs reached from this machine.")];
    }
    if (node.runner === "softplc") {
      const mine = new Set(this.deps.soft.plcs.map(p => this.deps.soft.url(p)));
      const rows = this.deps.soft.plcs.map(p => this.deps.soft.instanceRow(row, p));
      for (const server of this.servers.filter(s => !mine.has(s.url))) {
        rows.push(row(server.url.replace("opc.tcp://", ""), icon("broadcast"), server.label, { tooltip: "An OPC UA server found by the scan: not an instance of this project." }));
      }
      return rows.length ? rows : [row("Open a project folder", icon("folder"), "")];
    }
    if (node.runner === "bridge") {
      const rows = this.rows().map(plc => {
        const mark = plc.state === "RUN" ? RUN() : plc.state === "STOP" ? STOP() : icon(plc.kind === "device" ? "server" : "question");
        const what = plc.kind === "plcsim" ? `PLCSIM ${plc.instance}` : plc.kind === "real" ? "real CPU: no start/stop from here"
          : plc.kind === "device" ? plc.type || "on the network" : "";
        return row(plc.name, mark, [plc.state === "?" ? "state unknown" : plc.state, plc.address, what].filter(Boolean).join(" · "),
          { contextValue: plc.kind === "plcsim" ? `plcsim-${plc.state === "RUN" ? "run" : "stop"}` : plc.kind === "device" ? "device" : "plc",
            instance: plc.instance, address: plc.address, device: plc.device, tooltip: plc.error ? `Could not read the state: ${plc.error}` : plc.address });
      });
      if (this.said) rows.push(row("Scan", icon("warning"), this.said.slice(0, 80), { tooltip: this.said }));
      return rows.length ? rows : [row("Scan for PLCs…", icon("search"), "", { command: { command: "tiaScl.runnersScan", title: "Scan" } })];
    }
    return [];
  }

  // ---- live states ----
  watch() {
    const addresses = [...new Set(this.rows().filter(r => r.kind !== "device" && r.address).map(r => r.address))].sort();
    const key = JSON.stringify([addresses, this.deps.bridgeUrl()]);
    if (key === this.key) return;
    this.key = key;
    this.halt();
    if (!addresses.length) return;
    const child = this.child = this.deps.start(["runners"]);
    readline.createInterface({ input: child.stdout }).on("line", line => {
      if (this.child !== child) return;
      let said;
      try { said = JSON.parse(line); } catch { return; }
      if (!said.states || JSON.stringify(said.states) === JSON.stringify(this.states)) return;  // the whole tree redraws
      this.states = said.states;
      this.refresh();
    });
    child.stderr.on("data", data => this.deps.output.append(String(data)));
    child.stdin.on("error", () => { });
    child.on("exit", () => { if (this.child === child) { this.child = undefined; this.key = ""; } });
    child.stdin.write(JSON.stringify({ addresses }) + "\n");
  }

  halt() {
    const old = this.child;
    this.child = undefined;
    if (old) { try { old.stdin.end(); old.kill(); } catch { } }
  }

  // PLCSIM's list again, after a Start or Stop and on a scan
  async list() {
    this.instances = (await this.deps.bridge(["plc", "list"], () => {})).instances || [];
    await this.deps.memory.update("plcsimInstances", this.instances);
    for (const address of this.instances.flatMap(i => i.addresses || [])) delete this.states[address];  // older than the list
  }

  // softplc instances, OPC UA servers on known hosts, PLCSIM instances, devices on the network
  async scan() {
    const problems = [];
    const tried = async (what, run) => { try { await run(); } catch (error) { problems.push(`${what}: ${error.message.split("\n")[0]}`); } };
    await tried("softplc", () => this.deps.soft.instances());
    await tried("PLCSIM", () => this.list());
    await tried("network", async () => {
      const { interfaces } = await this.deps.bridge(["interfaces"], () => {});
      const wanted = this.deps.memory.get("pcInterface");
      const rank = a => a.description === wanted ? 0 : a.description.includes("PLCSIM") ? 1 : a.description.includes("Loopback") ? 3 : 2;
      const best = [...interfaces].sort((a, b) => rank(a) - rank(b))[0];
      if (!best) throw new Error("no network interface to scan");
      this.devices = (await this.deps.bridge(["scan", "--interface", best.id], () => {})).devices;
    });
    await tried("OPC UA", async () => {
      const hosts = ["127.0.0.1", this.deps.memory.get("ip"), ...this.instances.flatMap(i => i.addresses || [])].filter(Boolean);
      this.servers = (await this.deps.bridge(["watch-scan", ...new Set(hosts)], () => {})).found;
    });
    this.said = problems.join("; ");
    problems.forEach(p => this.deps.output.appendLine(`scan ${p}`));
    this.refresh();
    this.watch();
    return { instances: this.instances, devices: this.devices, servers: this.servers, problems };
  }
}

function register(context, deps) {
  const runners = new Runners(deps);
  runners.onDidChangeTreeData(() => runners.watch());
  context.subscriptions.push({ dispose: () => runners.halt() },
    vscode.commands.registerCommand("tiaScl.runnersScan", () => vscode.window.withProgress(
      { location: vscode.ProgressLocation.Notification, title: "Scanning for PLCs…" }, () => runners.scan())),
    vscode.commands.registerCommand("tiaScl.useRunner", row => runners.use(row?.runner || (runners.active() === "bridge" ? "softplc" : "bridge"))));
  runners.watch();
  return runners;
}

module.exports = { register, Runners, bridged };
