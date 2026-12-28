"use strict";
// The side bar: one tree of sections - the folder, softplc, the TIA project, online, the bridge, monitor, library.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");

const projectFiles = require("./project");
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
    .sort((a, b) => (b.folder - a.folder) || a.name.localeCompare(b.name));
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
    item.contextValue = this.context;
    // an own icon and a highlighted name: git's colours would otherwise hide the change
    const mark = this.marks.get(node.path.toLowerCase());
    if (mark) {
      const [icon, color, word] = { M: ["diff-modified", "charts.orange", "changed here"], T: ["cloud-download", "charts.blue", "changed in TIA"],
        C: ["warning", "charts.red", "conflict"] }[mark];
      const name = path.basename(node.path);
      item.label = { label: name, highlights: [[0, name.length]] };
      item.iconPath = new vscode.ThemeIcon(icon, new vscode.ThemeColor(color));
      item.description = word;
    } else if (node.folder) {
      const inside = [...this.marks.keys()].filter(file => file.startsWith(node.path.toLowerCase() + path.sep)).length;
      if (inside) item.description = `${inside} changed`;
    }
    if (!node.folder) item.command = { command: "vscode.open", title: "Open", arguments: [item.resourceUri] };
    return item;
  }
}

// The working folder: the one everything else works on, and where in it the PLC sources are.
class Workspace {
  constructor() {
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
  }

  refresh() { this.changed.fire(); }
  getTreeItem(item) { return item; }

  getChildren(node) {
    if (node) return [];
    const root = projectFiles.folder();
    const row = (label, icon, command, description, more) => Object.assign(new vscode.TreeItem(label),
      { iconPath: new vscode.ThemeIcon(icon), command: { command, title: label }, description }, more);
    if (!root) return [row("Choose the working folder…", "folder", "tiaScl.setFolder")];
    return [
      row("Folder", "root-folder", "tiaScl.setFolder", path.basename(root),
        { contextValue: "workFolder", tooltip: `${root}\nsoftplc, TIA, the checks and monitoring work on this folder. Click to choose another.` }),
      row("Source folder", "folder", "tiaScl.setSourceFolder", projectFiles.read(root).sourceFolder,
        { contextValue: "sourceFolder", tooltip: "Where the PLC sources are inside the folder. Click to change." }),
      row("Check all files", "checklist", "tiaScl.audit", "offline")];
  }
}

// Where TIA Portal is, and through a bridge whether its token is stored and whether it answers.
class Bridge {
  // url: () => the bridge's URL or ""; probe: async () => {token, connected, detail}
  constructor(url, probe, confirmations = () => []) {
    this.confirmations = confirmations;  // () => rows: who confirms a download or write
    this.url = url;
    this.probe = probe;
    this.state = undefined;  // the last answer, undefined while the first is awaited
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
  }

  async refresh() {
    if (this.asking) return;
    this.asking = true;
    let state;
    try { state = this.url() ? await this.probe() : undefined; }
    catch (error) { state = { token: "untested", connected: false, detail: error.message.split("\n")[0] }; }
    finally { this.asking = false; }
    if (JSON.stringify(state) === JSON.stringify(this.state)) return;  // no flicker while nothing changes
    this.state = state;
    this.changed.fire();
  }

  getTreeItem(item) { return item; }

  getChildren(node) {
    if (node) return [];
    const row = (label, iconName, color, description, command, tooltip) => Object.assign(new vscode.TreeItem(label), {
      iconPath: new vscode.ThemeIcon(iconName, color && new vscode.ThemeColor(color)), description,
      command: { command, title: label }, tooltip });
    const url = this.url();
    if (!url) {
      return [row("TIA Portal on this machine", "vm", undefined, "set a bridge…", "tiaScl.setBridge",
        "Working from another machine (Linux, macOS, over SSH)? Set the URL of the bridge on the TIA PC.")];
    }
    const good = ["pass-filled", "testing.iconPassed"], bad = ["error", "testing.iconFailed"],
      unknown = ["question", "problemsWarningIcon.foreground"];
    const s = this.state;
    const [tokenIcon, tokenSays] = !s ? [unknown, "checking…"] : { ok: [good, "set, accepted"], missing: [bad, "not set: log in"],
      wrong: [bad, "set, but the bridge refuses it"], untested: [unknown, "set, not tested"] }[s.token];
    const [linkIcon, linkSays] = !s ? [unknown, "checking…"] : s.connected ? [good, "connected"] : [bad, "not connected"];
    return [
      row(`Bridge ${url.replace(/^https?:\/\//, "")}`, "cloud", undefined, "TIA PC", "tiaScl.setBridge",
        "TIA Portal, PLCSIM and the network are those of the bridge's Windows PC. Click to change."),
      row("Token", ...tokenIcon, tokenSays, "tiaScl.bridgeLogin", "Click to log in: the bridge's token is kept on this machine."),
      row("Connection", ...linkIcon, linkSays, "tiaScl.bridgeCheck", s && !s.connected
        ? `${s.detail}\nIs the bridge running? On the TIA PC: .\\scripts\\start-bridge.ps1. Click to check.`
        : "Asked every few seconds. Click to check now."),
      ...this.confirmations()];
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
      const rows = [row("Could not list the projects", "warning", "tiaScl.refreshProjects", said.slice(0, 80))];
      // no token stored, or a wrong one: the way out is the login
      if (/needs a token|\b401\b/.test(said)) rows.unshift(row("Log in to bridge…", "key", "tiaScl.bridgeLogin", "then refresh"));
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

// Values and logic of whatever runs: the watch table and trends, and LAD/FBD blocks as ladder.
class Monitoring {
  // blocks: async () => [.xml files of LAD/FBD blocks in the working folder]; source: () => what is read
  constructor(blocks, source) {
    this.blocks = blocks;
    this.source = source;
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
  }

  refresh() { this.changed.fire(); }
  getTreeItem(item) { return item; }

  async getChildren(node) {
    if (node?.id === "monitor:ladder") {
      return node.files.map(file => Object.assign(new vscode.TreeItem(path.basename(file, ".xml")), {
        iconPath: new vscode.ThemeIcon("type-hierarchy"), resourceUri: vscode.Uri.file(file), tooltip: `${file}\nclick: the ladder view`,
        description: path.relative(projectFiles.folder() || "", path.dirname(file)),
        command: { command: "tiaScl.showLadder", title: "Show Ladder", arguments: [vscode.Uri.file(file)] } }));
    }
    if (node) return [];
    const rows = [Object.assign(new vscode.TreeItem("Watch table and trends"), {
      iconPath: new vscode.ThemeIcon("graph-line"), description: `from ${this.source()}`,
      tooltip: "Values from softplc or a PLC: the data source is chosen on the page. The editors' monitoring reads from it too.",
      command: { command: "tiaScl.openMonitor", title: "Open" } })];
    const files = projectFiles.folder() ? await this.blocks().catch(() => []) : [];
    if (files.length) rows.push(Object.assign(new vscode.TreeItem("LAD blocks", vscode.TreeItemCollapsibleState.Collapsed),
      { id: "monitor:ladder", files, iconPath: new vscode.ThemeIcon("type-hierarchy"), description: "ladder view" }));
    return rows;
  }
}

// The sections in one tree: separate views would leave their closed headers at the bottom of the side bar.
class Sections {
  // sections: [{id, label, icon, open, provider, context}]
  constructor(sections) {
    this.sections = sections;
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
    for (const section of sections) section.provider.onDidChangeTreeData?.(() => this.changed.fire());
  }

  getTreeItem(element) {
    if (!element.provider) return element.tree.getTreeItem(element);
    return Object.assign(new vscode.TreeItem(element.label,
      element.open ? vscode.TreeItemCollapsibleState.Expanded : vscode.TreeItemCollapsibleState.Collapsed),
      { id: `section:${element.id}`, iconPath: new vscode.ThemeIcon(element.icon), contextValue: element.context });
  }

  // the rows stay what their provider made, so that a row's buttons get what the provider expects
  async getChildren(element) {
    if (!element) return this.sections;
    const provider = element.provider || element.tree;
    const rows = await provider.getChildren(element.provider ? undefined : element) || [];
    return rows.map(row => Object.assign(row, { tree: provider }));
  }
}

module.exports = { Sections, Bridge, Workspace, Monitoring, BridgeProjects, Files, filesUnder, SOURCE, CODE, SKIP };
