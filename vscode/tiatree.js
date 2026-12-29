// The project's PLCs as TIA's tree shows them: one node each, with its blocks, data types, tag tables and watch
// tables from the source folder. What is done to one PLC (deploy, download, compare, settings) is on its node.
"use strict";
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const project = require("./project");

const COLLAPSED = vscode.TreeItemCollapsibleState.Collapsed, EXPANDED = vscode.TreeItemCollapsibleState.Expanded;
const GROUPS = [["blocks", "Program blocks", "symbol-method"], ["types", "PLC data types", "symbol-structure"],
  ["tags", "PLC tags", "symbol-variable"], ["watch", "Watch tables", "eye"]];

class TiaTree {
  // deps: {files: Files of the source folder, device() -> tiaScl.device, monitoring: the PLCs' Monitor rows}
  constructor(deps) {
    this.deps = deps;
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
    deps.files.onDidChangeTreeData(() => this.changed.fire());
  }

  // the rows of shared libraries: those of one PLC, or (undefined) those that every PLC has
  libraries(plc) {
    return project.libraries(project.folder()).filter(l => l.plc === plc).map(l => Object.assign(
      new vscode.TreeItem(l.name, l.there ? COLLAPSED : undefined), { id: `library:${plc || ""}:${l.reference}`, reference: l.reference, forPlc: plc,
        shared: l.there ? l.path : undefined, contextValue: "projectLibrary", iconPath: l.there ? new vscode.ThemeIcon("library")
          : new vscode.ThemeIcon("error", new vscode.ThemeColor("testing.iconFailed")),
        description: l.there ? l.reference : `not found: ${l.reference}`,
        tooltip: `${l.path}\n${plc ? `part of ${plc}` : "part of every PLC"}: checked, simulated and pushed with it. Pulls never change these files.` }));
  }

  monitor() { return this.deps.monitoring.row(); }  // of a folder that names no PLC
  refresh() { this.changed.fire(); }

  getTreeItem(node) {
    if (node instanceof vscode.TreeItem) return node;
    if (node.shared) return this.deps.shared.getTreeItem(node);
    return this.deps.files.getTreeItem(node);  // a file or folder of the source
  }

  async getChildren(node) {
    const row = (label, icon, more) => Object.assign(new vscode.TreeItem(label, more?.collapsibleState),
      { iconPath: new vscode.ThemeIcon(icon) }, more);
    const root = project.folder();
    if (!node) {
      const plcs = root ? project.read(root).plcs : [];
      const rows = [];
      const only = plcs.length === 1;
      for (const plc of plcs) {
        rows.push(row(plc.name, "chip", { id: `tia:plc:${plc.name}`, plc: plc.name, sources: plc.folder, contextValue: "tiaPlc",
          collapsibleState: only ? EXPANDED : COLLAPSED,
          description: [plc.address, !only && plc.name === this.deps.device() ? "current" : ""].filter(Boolean).join(" · "),
          tooltip: `${plc.name}\nsources: ${plc.folder}\n${plc.address ? `address: ${plc.address}` : "no address yet"}` }));
      }
      return rows;
    }
    if (node.plc) {
      const rows = GROUPS.filter(([folder]) => fs.existsSync(path.join(node.sources, folder))).map(([folder, label, icon]) =>
        row(label, icon, { id: `tia:${node.plc}:${folder}`, group: path.join(node.sources, folder), collapsibleState: COLLAPSED }));
      const grouped = new Set(GROUPS.map(([folder]) => folder));
      rows.push(...this.deps.files.getChildren({ path: node.sources }).filter(e => !e.folder || !grouped.has(e.name)), ...this.libraries(node.plc));
      const own = project.read(root).plcs.find(p => p.name === node.plc);
      return [...(own ? [this.deps.monitoring.row(own)] : []), ...(rows.length ? rows : [row("Nothing here yet", "info", { description: "pull, or add files to its folder" })])];
    }
    if (node.monitored) return this.deps.monitoring.ladders(node.monitored);
    if (node.shared) return this.deps.shared.getChildren({ path: node.path || node.shared }).map(e => ({ ...e, shared: true }));
    if (node.group) return this.deps.files.getChildren({ path: node.group });
    return node.path ? this.deps.files.getChildren(node) : [];
  }
}

module.exports = { TiaTree };
