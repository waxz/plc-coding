// The project's PLCs as TIA's tree shows them: one node each, with its blocks, data types, tag tables and watch
// tables from the source folder. What is done to one PLC (deploy, download, compare, settings) is on its node.
"use strict";
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const project = require("./project");
const blocks = require("./blocks");
const { inOrder } = blocks;

const COLLAPSED = vscode.TreeItemCollapsibleState.Collapsed, EXPANDED = vscode.TreeItemCollapsibleState.Expanded;
const GROUPS = [["blocks", "Program blocks", "symbol-method"], ["types", "PLC data types", "symbol-structure"],
  ["tags", "PLC tags", "symbol-variable"]];
const WATCH = "watch";  // TIA's own watch tables: with the PLC's Monitor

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
        const twin = plc.address && plcs.find(p => p !== plc && p.address === plc.address);
        rows.push(row(plc.name, "chip", { id: `tia:plc:${plc.name}`, plc: plc.name, sources: plc.folder, contextValue: "tiaPlc",
          collapsibleState: only ? EXPANDED : COLLAPSED,
          description: [plc.address || "no address", twin ? `same as ${twin.name}` : "", !only && plc.name === this.deps.device() ? "current" : ""].filter(Boolean).join(" · "),
          tooltip: `${plc.name}\nsources: ${plc.folder}\n${plc.address ? `address: ${plc.address}` : "no address yet"}${twin ? `\n\u26a0 ${twin.name} has this address too: both show and load the same PLC. Change one with the pencil.` : ""}` }));
      }
      for (const stray of project.strays(root)) rows.push(row(stray.name, "warning", { id: `tia:stray:${stray.name}`, stray, contextValue: "strayPlc",
        iconPath: new vscode.ThemeIcon("warning", new vscode.ThemeColor("problemsWarningIcon.foreground")), description: "code, but not a PLC of this project: click",
        tooltip: `${stray.folder} holds blocks, and plc-project.json does not list it. Click to add it as a PLC, or to remove the folder.`,
        command: { command: "tiaScl.strayPlc", title: "Folder That Is No PLC", arguments: [{ stray }] } }));
      return rows;
    }
    if (node.plc) {
      // a block or data type is in its group wherever its file is kept: in the PLC's folder itself, or in blocks/ or types/
      const grouped = new Set([...GROUPS.map(([folder]) => folder), WATCH]);
      const loose = this.deps.files.getChildren({ path: node.sources }).filter(e => !e.folder || !grouped.has(e.name));
      const groupOf = e => !e.block ? undefined : e.block.icon === blocks.ICONS.UDT ? "types" : "blocks";
      const rows = GROUPS.map(([folder, label, icon]) => [folder, label, icon, loose.filter(e => groupOf(e) === folder)])
        .filter(([folder, , , also]) => also.length || fs.existsSync(path.join(node.sources, folder))).map(([folder, label, icon, also]) =>
          row(label, icon, { id: `tia:${node.plc}:${folder}`, ofPlc: node.plc, contextValue: { blocks: "programBlocks", types: "plcTypes" }[folder], group: path.join(node.sources, folder), also, collapsibleState: folder === "blocks" ? EXPANDED : COLLAPSED }));
      // said, not left out: after an upload it is asked where they are
      if (rows.length && !rows.some(r => r.id === `tia:${node.plc}:types`)) rows.splice(1, 0, row("PLC data types", "symbol-structure", { id: `tia:${node.plc}:types`, ofPlc: node.plc, contextValue: "plcTypes", description: "none: click to make one",
        command: { command: "tiaScl.newUDT", title: "New Data Type", arguments: [{ ofPlc: node.plc }] } }));
      rows.push(...loose.filter(e => !groupOf(e)), ...this.libraries(node.plc));
      const own = project.read(root).plcs.find(p => p.name === node.plc);
      const first = { command: { command: "tiaScl.newBlock", title: "New Block", arguments: [{ plc: node.plc }, { kind: "OB", name: "Main" }] } };
      if (blocks.lacksMain(blocks.under(node.sources))) rows.unshift(row("No OB1", "warning", { iconPath: new vscode.ThemeIcon("warning", new vscode.ThemeColor("problemsWarningIcon.foreground")),
        description: "nothing calls these blocks: make Main", ...first, tooltip: "The CPU calls only organization blocks (OBs). Without OB1 no block of this PLC runs. Click to make Main (OB1)." }));
      return [...(own ? [this.deps.monitoring.row(own)] : []), ...(rows.length ? rows : [row("Nothing here yet", "info", { description: "pull, or make its first block: OB1", ...first })])];
    }
    if (node.monitored) {
      const folder = node.monitored.folder || root, group = path.join(folder, WATCH);
      return this.deps.monitoring.children(node.monitored, folder, this.deps.files.getChildren({ path: group }).length
        ? row("TIA's watch tables", "server-environment", { id: `tia:${node.monitored.name || ""}:${WATCH}`, group, collapsibleState: COLLAPSED, tooltip: "As they are in the TIA project. Pull and push keep them in step." }) : undefined);
    }
    if (node.shared) return this.deps.shared.getChildren({ path: node.path || node.shared }).map(e => ({ ...e, shared: true }));
    if (node.group) return [...this.deps.files.getChildren({ path: node.group }), ...node.also || []].sort(inOrder);
    return node.path ? this.deps.files.getChildren(node) : [];
  }
}

module.exports = { TiaTree };
