"use strict";
// The side bar's parts, and the one tree that shows the stages made of them (workflow.js).
const vscode = require("vscode");
const version = require("./version");
const fs = require("fs");
const path = require("path");

const projectFiles = require("./project");
const { icon } = require("./workflow");
const failures = require("./failures");
const blocks = require("./blocks");
const optimized = require("./optimized");
const monitorConfig = folder => require("./monitor").kept(folder);
const SOURCE = projectFiles.SOURCE;
const CODE = /\.(scl|udt|db|awl)$/i;
const SKIP = new Set(["node_modules", "backups", "__pycache__", SOURCE]);

// Folders first; "keep" says which files belong. Folders without any are left out.
function list(folder, keep, skip) {
  let entries;
  try { entries = fs.readdirSync(folder, { withFileTypes: true }); } catch { return []; }
  return entries.filter(e => !e.name.startsWith(".") && !(e.isDirectory() && skip?.has(e.name)))
    .map(e => ({ path: path.join(folder, e.name), folder: e.isDirectory(), name: e.name }))
    .filter(e => e.folder ? list(e.path, keep, skip).length : keep.test(e.name))
    .map(e => e.folder ? e : { ...e, block: blocks.about(e.path) })
    .sort(blocks.inOrder);
}

// Every source file at or below a node of one of the trees.
function filesUnder(target) {
  if (!fs.statSync(target).isDirectory()) return [target];
  return list(target, CODE).flatMap(e => e.folder ? filesUnder(e.path) : [e.path]);
}

class Files {
  constructor(context, root, keep, skip) {
    this.context = context;  // the viewItem of the rows, which picks their buttons
    this.root = root;        // () => folder or undefined
    this.keep = keep;
    this.skip = skip;
    this.marks = new Map();  // path -> "M" changed | "C" conflict
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
  }

  refresh() { this.changed.fire(); }

  getChildren(node) {
    const folder = node ? node.path : this.root();
    return folder ? list(folder, this.keep, this.skip) : [];
  }

  getTreeItem(node) {
    const item = new vscode.TreeItem(vscode.Uri.file(node.path), node.folder
      ? vscode.TreeItemCollapsibleState.Expanded : vscode.TreeItemCollapsibleState.None);
    item.contextValue = this.context === "library" && node.folder ? "library-folder" : this.context;
    // an own icon and a highlighted name: git's colours would otherwise hide the change
    const mark = this.marks.get(node.path.toLowerCase());
    const block = node.folder ? undefined : node.block || blocks.about(node.path);
    // a data block says whether it is optimized: in words, and by the colour of its icon
    const access = node.folder ? undefined : optimized.state(node.path), says = { on: "optimized", off: "not optimized" }[access];
    const text = [block?.text, says].filter(Boolean).join(" · ");
    if (block) Object.assign(item, { description: text,
      iconPath: new vscode.ThemeIcon(block.icon, access && block.icon === blocks.ICONS.DB ? new vscode.ThemeColor(access === "on" ? "charts.green" : "charts.purple") : undefined) });
    if (access) item.tooltip = `${node.path}\n${access === "on" ? "Optimized access: reached by name, not over S7" : "Not optimized: its members have addresses, S7 (PUT/GET) can read and write them"}`;
    if (mark) {
      const [icon, color, word] = { M: ["diff-modified", "charts.orange", "changed here"], T: ["cloud-download", "charts.blue", "changed in TIA"],
        C: ["warning", "charts.red", "conflict"] }[mark];
      const name = path.basename(node.path);
      item.label = { label: name, highlights: [[0, name.length]] };
      item.iconPath = new vscode.ThemeIcon(icon, new vscode.ThemeColor(color));
      item.description = [word, text].filter(Boolean).join(" · ");
    } else if (node.folder) {
      const inside = [...this.marks.keys()].filter(file => file.startsWith(node.path.toLowerCase() + path.sep)).length;
      if (inside) item.description = `${inside} changed`;
    }
    if (blocks.isDefault(node.path)) item.contextValue += "-default";  // TIA lets nobody rename or delete it
    if (node.folder) return item;
    // a ladder block opens as its drawing; its XML is one right-click away
    const ladder = /\.xml$/i.test(node.path) && !!block;
    if (this.context !== "library" && (ladder || /\.scl$/i.test(node.path))) item.contextValue += ladder ? "-lad" : "-scl";
    if (access && this.context !== "library" && !projectFiles.isOwn(node.path)) item.contextValue += `-db${access}`;
    item.command = ladder ? { command: "tiaScl.showLadder", title: "Ladder View", arguments: [item.resourceUri, true] } : { command: "vscode.open", title: "Open", arguments: [item.resourceUri] };
    return item;
  }
}

// what the bridge lets each role do (workbench/python/bridge/roles.py decides it, not this list)
const ROLES = { viewer: "looks at projects and PLCs, changes nothing", engineer: "changes TIA projects and simulators, no real PLC",
  commissioner: "also changes real PLCs, each after its confirmation" };

// Whose turn at TIA Portal it is, seen from this window: [does it block us, in words]. holder: what the bridge says.
function turnOf(holder, mine) {
  if (!holder) return [false, "free"];
  if (holder.id && holder.id === mine) return [false, "this window"];
  // the programs of one user on one machine use one lease (bridge/client.py)
  const shares = holder.host && holder.host === require("os").hostname();
  return [!shares, holder.text + (shares ? "; same machine, shares it with this window" : "")];
}

// Where TIA Portal is, and through a bridge who is logged in, whether it answers, and who has the turn.
class Bridge {
  // url: () => the bridge's URL or ""; probe: async () => {token, connected, detail, user, holder}; mine: this window's id
  constructor(url, probe, confirmations = () => [], mine = "") {
    this.switching = false;  // the form is shown though somebody is logged in
    this.mine = mine;
    this.confirmations = confirmations;  // () => rows: who confirms a download or write
    this.url = url;
    this.probe = probe;
    this.state = undefined;  // the last answer, undefined while the first is awaited
    this.installed = "";  // a later version that is installed, and not run by this window
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
  }

  async refresh() {
    if (this.asking) return this.next ||= this.asking.then(() => { this.next = undefined; return this.refresh(); });  // what is asked now may be from before a login
    let answered;
    this.asking = new Promise(done => { answered = done; });
    let state;
    try { state = this.url() ? await this.probe() : undefined; }
    catch (error) { state = { token: "untested", connected: false, detail: error.message.split("\n")[0] }; }
    finally { this.asking = undefined; answered(); }
    // no flicker while nothing changes: the seconds, and which of one window's programs it was, are no change
    const steady = s => JSON.stringify(s, (key, value) => ["idle", "free_in", "pid"].includes(key) ? undefined : value);
    const same = steady(state) === steady(this.state), who = s => s && s.token !== "untested" ? `${s.token} ${s.user || ""} ${s.role || ""}` : undefined;
    const other = who(state) && who(this.state) && who(state) !== who(this.state);
    this.state = state;
    if (other) this.userChanged?.();  // here, or in another editor of this machine
    if (same) return;
    this.changed.fire();
  }

  getTreeItem(item) { return item; }

  getChildren(node) {
    if (node) return [];
    const row = (label, iconName, color, description, command, tooltip) => Object.assign(new vscode.TreeItem(label), {
      iconPath: new vscode.ThemeIcon(iconName, color && new vscode.ThemeColor(color)), description,
      command: command && { command, title: label }, tooltip });
    const url = this.url();
    const { ok, text } = version.verdict(this.state, this.installed), build = row("Version", ok ? "versions" : "warning", ok ? undefined : "problemsWarningIcon.foreground", text, "tiaScl.version",
      "Every build has a version of its own. The bridge's code is compared by a fingerprint, so a bridge from another build with the same code is fine. Click to check now.");
    if (!url) return [this.form(), build];
    const good = ["pass-filled", "testing.iconPassed"], bad = ["error", "testing.iconFailed"],
      unknown = ["question", "problemsWarningIcon.foreground"];
    const s = this.state;
    const [loginIcon, loginSays] = !s ? [unknown, "checking\u2026"] : { ok: [good, `accepted${s.role ? ` \u00b7 ${s.role}` : ""}`], missing: [bad, "missing"],
      wrong: [bad, "refused: enter it again"], untested: [unknown, "not tested"] }[s.token];
    const inside = s && ["ok", "untested"].includes(s.token);
    const login = [row("Bridge token", ...loginIcon, loginSays, undefined, `${ROLES[s?.role] ? `${s.role}: ${ROLES[s.role]}\n` : ""}Every editor and program of yours on this machine uses this token: another one here changes it for all of them.`),
      ...(inside && !this.switching ? [
        row("Change the token or the keys\u2026", "key", undefined, "", "tiaScl.bridgeSwitchUser", "Another token, or other Cloudflare Access keys. The ones of now stay until the bridge takes the new ones."),
        row("Forget the token", "sign-out", undefined, "", "tiaScl.bridgeLogout", "Removes it from this machine, for every editor of yours here. The Cloudflare Access keys stay.")] : s ? [this.form(s),
        ...(this.switching && inside ? [row("Keep them as they are", "close", undefined, "", "tiaScl.bridgeSwitchUser")] : [])] : []),
      ...(inside ? [row("Jobs", "checklist", undefined, "progress, log, stop", "tiaScl.jobs", "What this window and the bridge are doing and have waiting, with the log of each job, and a button to stop it.")] : []),
      ...(["engineer", "commissioner"].includes(s?.role) ? [row("Activity", "history", undefined, "who did what", "tiaScl.bridgeActivity",
        "The bridge's log of logins, changes, confirmations and refusals, checked for later changes.")] : []),
      ...(inside ? this.confirmations() : []),
      ...(inside && s.connected && ["engineer", "commissioner"].includes(s.role) ? [["opcua", "OPC UA"], ["s7", "S7"]].filter(([key]) => `${key}_auto` in s).map(([key, name]) => {
        const free = s[`${key}_auto`];
        return row(`${name} writes`, ...(free ? ["unlock", "problemsWarningIcon.foreground"] : ["lock", undefined]), free ? "free: no confirmation" : "a person confirms each", `tiaScl.${key}Auto`, free
          ? `Every ${name} write with the bridge's token is done at once, whoever has it, scripts and AI agents too. Click to have each one confirmed again.`
          : `Click to free ${name} writes: after one confirmation nobody confirms them any more, for everybody who uses the bridge's token, for 8 hours, or until you click again or the bridge ends. Reading never asks.`);
      }) : [])];
    const [blocked, turn] = turnOf(s?.holder, this.mine);
    const [linkIcon, linkSays] = !s ? [unknown, "checking…"] : s.connected ? [good, "connected"] : [bad, `not connected${s.detail ? `: ${failures.short(s.detail)}` : ""}`];
    return [
      row(`Bridge ${url.replace(/^https?:\/\//, "")}`, "cloud", undefined, "TIA PC", "tiaScl.setBridge",
        "TIA Portal, PLCSIM and the network are those of the bridge's Windows PC. Click to change."),
      row("Connection", ...linkIcon, linkSays, "tiaScl.bridgeCheck", s && !s.connected
        ? `${s.detail}\nIs the bridge running? On the TIA PC: Start in install.exe, or .\\scripts\\start-bridge.ps1. Click to check.`
        : "Asked every few seconds. Click to check now."),
      ...(s?.holder === undefined ? [] : [row("TIA turn", blocked ? "lock" : s.holder ? "account" : "unlock", blocked ? "problemsWarningIcon.foreground" : undefined,
        turn, "tiaScl.bridgeCheck", `TIA Portal serves one program at a time. Now: ${turn}.\n` + (blocked
          ? "It is free again when that program is done with it, or after a time without use. Click to see how long."
          : "Click to check now."))]), ...login, build];
  }

  // where the bridge is, and what it and Cloudflare Access want to see. All of it stays on this machine
  form(s) {
    const had = s && s.token !== "missing";
    return Object.assign(new vscode.TreeItem("Connect to the bridge"), { form: { id: "bridge", button: "Connect", fields: [
      { name: "address", label: "Bridge address", hint: "https://\u2026", value: this.url(), required: true },
      { name: "secret", label: "Bridge token", secret: true, hint: had && s.token === "ok" ? "stored; empty keeps it" : "install.exe on the TIA PC shows it" },
      { name: "access_id", label: "Cloudflare Access client ID", hint: s?.access ? "stored; empty keeps it" : "only behind Cloudflare Access" },
      { name: "access_secret", label: "Cloudflare Access client secret", secret: true, hint: s?.access ? "stored; empty keeps it" : "" }] } });
  }
}

// The TIA projects on the bridge's PC (under its folders), newest first; a click opens one.
class BridgeProjects {
  constructor(list, current, bridgeUrl) {
    this.list = list;  // async () => [paths]
    this.current = current;  // () => the chosen project
    this.bridgeUrl = bridgeUrl;
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
  }

  refresh() { this.changed.fire(); }
  getTreeItem(item) { return item; }

  async getChildren(node) {
    if (node) return [];
    if (!this.bridgeUrl()) {
      return [Object.assign(new vscode.TreeItem("Only through a bridge"), { iconPath: new vscode.ThemeIcon("info"),
        description: "set the bridge URL", command: { command: "tiaScl.setBridge", title: "Set" } })];
    }
    let found;
    try { found = await this.list(); }
    catch (error) {
      const row = (label, icon, command, description) => Object.assign(new vscode.TreeItem(label),
        { iconPath: new vscode.ThemeIcon(icon), description, command: { command, title: label } });
      const said = error.message.split("\n")[0];
      const rows = [Object.assign(row("Could not list the projects", "warning", "tiaScl.refreshProjects", said.slice(0, 80)), { tooltip: said })];
      // no token stored, or a wrong one: the way out is the login
      if (/needs a token|\b401\b/.test(said)) rows.unshift(row("Enter the bridge's token…", "key", "tiaScl.bridgeLogin", "then refresh"));
      return rows;
    }
    const chosen = (this.current() || "").toLowerCase();
    if (!found.length) return [new vscode.TreeItem("No projects under the bridge's folders")];
    return found.map(file => Object.assign(new vscode.TreeItem(path.win32.basename(file)), {
      description: path.win32.dirname(file), tooltip: file,
      iconPath: new vscode.ThemeIcon(file.toLowerCase() === chosen ? "pass-filled" : "file"),
      command: { command: "tiaScl.openProject", title: "Open", arguments: [file] } }));
  }
}

// The Monitor row of each PLC: its watch tables and trends, and under it its LAD/FBD blocks as ladder.
class Monitoring {
  // about(plc) -> {kind, address, bridge, protocol}
  constructor(about) { this.about = about; }

  // plc: undefined for a folder that names no PLC
  row(plc) {
    const { kind, address, protocol } = this.about(plc);
    return Object.assign(new vscode.TreeItem("Monitor", vscode.TreeItemCollapsibleState.Collapsed), { id: `monitor:${plc?.name || ""}`, monitored: plc || {}, contextValue: "plcMonitor",
      iconPath: new vscode.ThemeIcon("pulse"), description: kind === "simulation" ? "simulation" : `${kind === "bridge" ? "over bridge" : "direct"} · ${address || "no address yet"}${protocol === "s7" ? " · S7" : ""}`,
      tooltip: `Watch tables and trends${plc ? ` of ${plc.name}` : ""}, kept in its folder (monitor/). The SCL editors and the ladder view read the same source.`,
      command: { command: "tiaScl.openMonitor", title: "Open", arguments: [plc?.name || ""] } });
  }

  // its watch tables and trends, each opened by a click; tables: TIA's own watch tables, a row or undefined
  children(plc, folder, tables) {
    const kept = monitorConfig(folder), name = plc.name || "";
    const one = (what, icon) => (entry, n) => Object.assign(new vscode.TreeItem(entry.name || `${what} ${n + 1}`), { id: `monitor:${name}:${what}:${n}`, contextValue: "monitorKept", kept: { folder, what, n }, iconPath: new vscode.ThemeIcon(icon),
      description: String((entry.rows || entry.variables || []).length || "empty"), tooltip: `${(entry.rows?.map(r => r.name) || entry.variables || []).filter(Boolean).slice(0, 20).join("\n") || "no variables yet"}`,
      command: { command: "tiaScl.openMonitor", title: "Open", arguments: [name, { [what]: n }] } });
    const add = (what, label, icon) => Object.assign(new vscode.TreeItem(label), { id: `monitor:${name}:add:${what}`, iconPath: new vscode.ThemeIcon(icon), description: "none: click to make one",
      command: { command: "tiaScl.openMonitor", title: "New", arguments: [name, { add: what }] } });
    const watched = kept.tables.map(one("table", "eye")), trends = kept.trends.map(one("trend", "graph-line"));
    return [...(watched.length ? watched : [add("table", "Watch tables", "eye")]), ...(trends.length ? trends : [add("trend", "Trends", "graph-line")]), ...(tables ? [tables] : [])];
  }
}

// The sections in one tree: separate views would leave their closed headers at the bottom of the side bar.
class Sections {
  // sections: [{id, label, icon, open, provider, context}]; locked: () => whether only the first, the login, may be shown
  constructor(sections, locked = () => false) {
    this.sections = sections;
    this.locked = locked;
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
    let timer;  // one change is often told by several parts: the tree is drawn once
    const due = new Set();
    // only what changed: a row that is drawn anew does not know what it stands for until that is done, and a click
    // in between is lost. The project's files and PLCs concern every stage, as an error may.
    const later = some => {
      some.forEach(section => due.add(section));
      clearTimeout(timer);
      timer = setTimeout(() => { this.changed.fire(projectFiles.folder() && due.size < sections.length ? [...due] : undefined); due.clear(); }, 80);
    };
    for (const section of sections) section.provider.onDidChangeTreeData?.(() => later(["project", "user"].includes(section.id) ? sections : [section]));
    failures.onDidChange(() => later(sections));
  }

  getTreeItem(element) {
    if (!element.provider) return element.tree ? element.tree.getTreeItem(element) : element;
    const said = { ...projectFiles.folder() || this.locked() ? element.provider.summary?.() : undefined };  // where the stage stands
    if (failures.of(element.id).length) Object.assign(said, { mark: "bad", text: said.text || "failed" });
    return Object.assign(new vscode.TreeItem(element.label,
      element.open ? vscode.TreeItemCollapsibleState.Expanded : vscode.TreeItemCollapsibleState.Collapsed),
      { id: `section:${element.id}`, iconPath: icon(said?.mark || element.icon),
        description: said?.text, contextValue: element.context });
  }

  // the rows stay what their provider made, so that a row's buttons get what the provider expects
  async getChildren(element) {
    if (!element && this.locked()) return this.sections.slice(0, 1);
    if (!element) return projectFiles.folder() ? this.sections : this.noFolder();
    if (element.contextValue === "failure") return element.children();
    if (!element.provider && !element.tree) return [];
    const provider = element.provider || element.tree;
    const rows = await provider.getChildren(element.provider ? undefined : element) || [];
    return [...element.provider ? failures.rows(element.id) : [], ...rows.map(row => Object.assign(row, { tree: provider }))];
  }

  // nothing: the start page (package.json's viewsWelcome). A failure there needs rows, which take the page's place
  noFolder() {
    const failed = failures.rows();
    const row = (label, image, command) => Object.assign(new vscode.TreeItem(label), { iconPath: new vscode.ThemeIcon(image), command: { command, title: label } });
    return failed.length ? [...failed, row("Choose a project folder…", "folder-opened", "tiaScl.setFolder"), row("Enter the bridge's token…", "key", "tiaScl.bridgeLogin"),
      row("Set the bridge's address…", "cloud", "tiaScl.setBridge")] : [];
  }
}

module.exports = { Sections, Bridge, turnOf, Monitoring, BridgeProjects, Files, filesUnder, SOURCE, CODE, SKIP };
