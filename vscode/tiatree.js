// The TIA Project section: the project as TIA's tree shows it. The project, then one node per PLC with its
// blocks, data types, tag tables and watch tables from the source folder; what is done to a PLC (deploy,
// download, compare, settings) is done on its node, so it is always said which PLC's sources go where.
"use strict";
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const project = require("./project");

const COLLAPSED = vscode.TreeItemCollapsibleState.Collapsed, EXPANDED = vscode.TreeItemCollapsibleState.Expanded;
const GROUPS = [["blocks", "Program blocks", "symbol-method"], ["types", "PLC data types", "symbol-structure"],
  ["tags", "PLC tags", "symbol-variable"], ["watch", "Watch tables", "eye"]];

class TiaTree {
  // deps: {projectFile() -> the chosen .ap2x, bridgeUrl(), projects: BridgeProjects, files: Files of the
  //        source folder, device() -> tiaScl.device}
  constructor(deps) {
    this.deps = deps;
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
    deps.files.onDidChangeTreeData(() => this.changed.fire());
    deps.projects.onDidChangeTreeData(() => this.changed.fire());
  }

  refresh() { this.changed.fire(); }

  getTreeItem(node) {
    if (node instanceof vscode.TreeItem) return node;
    return this.deps.files.getTreeItem(node);  // a file or folder of the source
  }

  async getChildren(node) {
    const row = (label, icon, more) => Object.assign(new vscode.TreeItem(label, more?.collapsibleState),
      { iconPath: new vscode.ThemeIcon(icon) }, more);
    const action = (label, icon, command, description) => row(label, icon, { description, command: { command, title: label } });
    const root = project.folder();
    if (!node) {
      const file = this.deps.projectFile(), url = this.deps.bridgeUrl();
      const plcs = root ? project.read(root).plcs : [];
      const rows = [row(file ? (url ? path.win32.basename(file) : path.basename(file)) : "Select TIA project…", "server-environment",
        { description: this.deps.status?.() || (file ? "change…" : ""), tooltip: file, contextValue: file ? "tiaProject" : undefined,
          command: { command: "tiaScl.selectProject", title: "Select" } })];
      if (url) rows.push(row("Projects on TIA PC", "cloud", { id: "tia:projects", part: "projects", collapsibleState: COLLAPSED,
        contextValue: "projectsSection" }));
      const only = plcs.length === 1;
      for (const plc of plcs) {
        const source = path.relative(root, plc.folder).split(path.sep).join("/");
        rows.push(row(plc.name, "chip", { id: `tia:plc:${plc.name}`, plc: plc.name, sources: plc.folder, contextValue: "tiaPlc",
          collapsibleState: only ? EXPANDED : COLLAPSED,
          description: [source, plc.address, !only && plc.name === this.deps.device() ? "current" : ""].filter(Boolean).join(" · "),
          tooltip: `${plc.name}\nsources: ${plc.folder}\n${plc.address ? `address: ${plc.address}` : "no address yet"}` }));
      }
      rows.push(action("Import a TIA project…", "desktop-download", "tiaScl.importProject", plcs.length ? "" : "into the working folder"),
        action("Make a TIA project from the sources", "package", "tiaScl.buildProject"),
        action("Open project viewer", "window", "tiaScl.openViewer", "devices, hardware, code"));
      return rows;
    }
    if (node.part === "projects") return this.deps.projects.getChildren();
    if (node.plc) {
      const rows = GROUPS.filter(([folder]) => fs.existsSync(path.join(node.sources, folder))).map(([folder, label, icon]) =>
        row(label, icon, { id: `tia:${node.plc}:${folder}`, group: path.join(node.sources, folder), collapsibleState: COLLAPSED }));
      return rows.length ? rows : [row("Nothing here yet", "info", { description: "Pull, or add files to its folder" })];
    }
    if (node.group) return this.deps.files.getChildren({ path: node.group });
    return node.path ? this.deps.files.getChildren(node) : [];
  }
}

module.exports = { TiaTree };
