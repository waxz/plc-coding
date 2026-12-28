"use strict";
// The side bar: one tree of sections - online, the project, the pulled TIA source, the library, other files.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");

const SOURCE = "tia-source";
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

class Project {
  constructor(projectFile, bridgeUrl = () => "") {
    this.projectFile = projectFile;  // () => the chosen .ap21, or undefined
    this.bridgeUrl = bridgeUrl;  // () => the bridge's URL, or "" for TIA Portal on this machine
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
  }

  refresh() { this.changed.fire(); }

  getTreeItem(item) { return item; }

  getChildren(node) {
    if (node) return [];
    const file = this.projectFile();
    const row = (label, icon, command, description) => Object.assign(new vscode.TreeItem(label),
      { iconPath: new vscode.ThemeIcon(icon), command: { command, title: label }, description });
    const url = this.bridgeUrl();
    const where = url ? Object.assign(row(`Bridge ${url.replace(/^https?:\/\//, "")}`, "cloud", "tiaScl.setBridge", "TIA PC"),
      { tooltip: "TIA Portal, PLCSIM and the network are those of the bridge's Windows PC. Click to change; "
        + "'TIA SCL: Log In to Bridge…' stores the secrets, 'Check Bridge Connection' tests them." })
      : Object.assign(row("TIA Portal on this machine", "vm", "tiaScl.setBridge", "set a bridge…"),
        { tooltip: "Working from another machine (Linux, macOS, over SSH)? Set the URL of the bridge on the TIA PC." });
    const login = url ? [Object.assign(row("Log in to bridge…", "key", "tiaScl.bridgeLogin", "token"),
      { tooltip: "Opens a terminal that asks for the bridge's token (and Cloudflare Access's, if used) and keeps it on "
        + "this machine. Needed once for each bridge URL." })] : [];
    return [
      where,
      ...login,
      row(file ? (url ? path.win32.basename(file) : path.basename(file)) : "Select TIA project…", "plug", "tiaScl.selectProject",
        file ? (url ? file : "") : undefined),
      row("Import a TIA project into this folder…", "desktop-download", "tiaScl.importProject", "files + tia-project.json"),
      row("Make a TIA project from these files", "package", "tiaScl.buildProject"),
      row("Open project viewer", "window", "tiaScl.openViewer", "devices, hardware, code"),
      row("PLC tags", "symbol-variable", "tiaScl.openTags"),
      row("Watch table", "eye", "tiaScl.openWatch"),
      row("Trends", "graph-line", "tiaScl.openTrends"),
      row("Enable PUT/GET", "unlock", "tiaScl.enablePutGet", "S7 access to absolute addresses"),
      row("Enable OPC UA server", "broadcast", "tiaScl.enableOpcUa", "symbolic access"),
      row("Pull project settings", "settings-gear", "tiaScl.pullSettings", "tia-settings.json"),
      row("Push project settings", "cloud-upload", "tiaScl.pushSettings", "what you changed"),
      row("Compile project", "tools", "tiaScl.compileProject"),
      row("Check all files", "checklist", "tiaScl.audit", "offline"),
      row("Release project", "unlock", "tiaScl.release", "close TIA Portal")];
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

module.exports = { Sections, Project, BridgeProjects, Files, filesUnder, SOURCE, CODE, SKIP };
