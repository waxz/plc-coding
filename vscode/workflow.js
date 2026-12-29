"use strict";
// The side bar's stages, in the order the work goes: the project, verify it here, put it into TIA Portal, load the
// PLC. Each PLC is watched from its own node (Monitor). Each stage is made of the parts' own rows (views.js, softplc.js, tiatree.js, online.js, status.js);
// its header says where it stands, so that a closed one still tells.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const projectFiles = require("./project");

const NONE = vscode.TreeItemCollapsibleState.None, OPEN = vscode.TreeItemCollapsibleState.Expanded,
  CLOSED = vscode.TreeItemCollapsibleState.Collapsed;
const MARKS = { ok: ["pass", "testing.iconPassed"], bad: ["error", "testing.iconFailed"], warn: ["warning", "problemsWarningIcon.foreground"],
  old: ["history", "problemsWarningIcon.foreground"], run: ["debug-start", "testing.iconPassed"] };

const icon = name => MARKS[name] ? new vscode.ThemeIcon(MARKS[name][0], new vscode.ThemeColor(MARKS[name][1])) : new vscode.ThemeIcon(name);
const row = (label, mark, description, command, more) => Object.assign(new vscode.TreeItem(label, more?.collapsibleState ?? NONE),
  { iconPath: icon(mark), description, command: command && { command, title: label } }, more);
// rows of another part keep their part, which makes their children
const of = (part, rows) => (rows || []).map(r => Object.assign(r, { part_: part }));

class Stage {
  // rows: async () => [rows]; a row may have "children": async () => [rows]. summary: () => {text, mark} for the header
  constructor(rows, summary, parts) {
    this.rows = rows;
    this.summary = summary;
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
    for (const part of parts) part.onDidChangeTreeData?.(() => this.changed.fire());
  }
  refresh() { this.changed.fire(); }
  getTreeItem(node) { return node.part_ ? node.part_.getTreeItem(node) : node; }
  async getChildren(node) {
    if (!node) return this.rows();
    if (node.children) return node.children();
    return node.part_ ? of(node.part_, await node.part_.getChildren(node)) : [];
  }
}

// What a check found, and whether the sources have changed since: {ok, text, at}.
class Results {
  constructor() {
    this.held = new Map();  // "check" | "tests" | "compile" -> {ok, text, at, old}
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
  }
  set(name, ok, text, at) { this.held.set(name, { ok, text, at, old: false }); this.changed.fire(); }
  get(name) { return this.held.get(name); }
  clear() { this.held.clear(); this.changed.fire(); }
  outdate() {  // the project file says something else now
    let any = false;
    for (const result of this.held.values()) if (!result.old) any = result.old = true;
    if (any) this.changed.fire();
  }
  touched(file) {  // a source was written: what was found before that is no longer about these files
    if (/[\\/]\.(softplc|tia-sync|git)[\\/]/.test(file)) return;
    let when = Date.now();
    try { when = fs.statSync(file).mtimeMs; } catch { }  // deleted: now
    let any = false;
    for (const result of this.held.values()) if (!result.old && when > result.at) any = result.old = true;
    if (any) this.changed.fire();
  }
  mark(name) { const r = this.get(name); return !r ? undefined : r.old ? "old" : r.ok ? "ok" : "bad"; }
  text(name, otherwise) { const r = this.get(name); return !r ? otherwise : r.old ? `${r.text} · files changed since` : r.text; }
}

// deps: {results, soft, tree, files, loose, library, link, projects, plcStatus, connection, projectFile, bridgeUrl, chain}
function stages(deps) {
  const { turnOf } = require("./views");  // here: views.js needs this file while it loads
  const { results, soft, tree, loose, library, link, projects, plcStatus, connection } = deps;
  const root = () => projectFiles.folder();

  const setUp = () => fs.existsSync(path.join(root(), "plc-project.json"));
  const project = new Stage(async () => {
    const plcs = of(tree, await tree.getChildren());
    const rows = [row(path.basename(root()), "root-folder", plcs.length ? projectFiles.read(root()).sourceFolder : "", "tiaScl.setFolder",
      { contextValue: "workFolder", tooltip: `${root()}\nEverything here works on this folder. Click to choose another.` }), ...plcs];
    if (!setUp()) rows.push(row("Set up the project file\u2026", "settings-gear", "its PLCs and shared libraries", "tiaScl.projectSetup",
      { tooltip: "plc-project.json says which subfolder holds the source code of which PLC, and which library folders they share. No file is moved." }));
    if (!plcs.length) {
      rows.push(...of(tree, [tree.monitor()]));
      const files = of(loose, loose.getChildren());
      if (files.length) rows.push(row("Sources", "files", "blocks, types, tags", undefined, { id: "project:files", collapsibleState: CLOSED, children: async () => files }));
      rows.push(row("Import a TIA project…", "desktop-download", files.length ? "" : "into this folder", "tiaScl.importProject"));
    }
    if (setUp()) {
      const shared = tree.libraries?.() || [];
      rows.push(row("Shared libraries", "references", shared.length ? `${shared.length} for every PLC` : "none: add one\u2026", shared.length ? undefined : "tiaScl.addLibrary",
        { id: "project:shared", contextValue: "projectLibraries", collapsibleState: shared.length ? OPEN : NONE, children: async () => of(tree, shared),
          tooltip: "Folders of source files that every PLC of the project uses. They stay where they are. A library for one PLC only is on that PLC's node." }));
    }
    if (library.getChildren().length) rows.push(row("PLC Proof library", "library", "blocks to reuse", undefined,
      { id: "project:library", collapsibleState: CLOSED, children: async () => of(library, library.getChildren()) }));
    return rows;
  }, () => {
    const count = projectFiles.read(root()).plcs.length;
    return { text: count > 1 ? `${count} PLCs` : "" };
  }, [tree, loose, library]);

  const verify = new Stage(async () => {
    const found = await soft.parts();
    return [
      row("Check the program", results.mark("check") || "checklist", results.text("check", "names, types, one cycle"), "tiaScl.check",
        { tooltip: "Every source file is checked without TIA Portal, then each PLC's program is loaded and runs one cycle. Findings are in Problems." }),
      row("Tests", results.mark("tests") || "beaker", results.text("tests", found.tests.length ? `${found.tests.length} script${found.tests.length > 1 ? "s" : ""}` : "none yet: tests/*.txt"),
        undefined, { id: "verify:tests", contextValue: found.tests.length ? "softplcTests" : undefined,
          collapsibleState: found.tests.length ? found.tests.length < 9 ? OPEN : CLOSED : NONE, children: async () => of(soft, found.tests),
          tooltip: "Test scripts run in simulated time, with the sanitizer: index errors, overflows, values nothing wrote." }),
      row("Simulation", found.running ? "run" : "vm", found.running ? `${found.running} running` : "on this machine, no TIA or PLC", undefined,
        { id: "verify:simulation", collapsibleState: OPEN, children: async () => of(soft, found.instances),
          tooltip: "One simulated PLC per PLC of the project, in real time. Watch it with Monitor on the PLC's node." }),
      row("Performance", "flame", found.profile, "tiaScl.softplcProfile", { tooltip: "Runs the program and colours each line by its share of the cycle." })];
  }, () => {
    const marks = ["check", "tests"].map(name => results.mark(name)).filter(Boolean);
    const worst = ["bad", "old", "ok"].find(mark => marks.includes(mark));
    return { mark: worst, text: { bad: "failed", old: "files changed since", ok: marks.length > 1 ? "passed" : "partly run" }[worst] || "not run" };
  }, [soft, results]);

  const tia = new Stage(async () => {
    const file = deps.projectFile(), url = deps.bridgeUrl();
    const state = link.state, login = state && ["missing", "wrong"].includes(state.token);
    const [blocked, turn] = turnOf(state?.holder, link.mine);
    const rows = [url ? row("TIA PC", !state ? "sync" : login || !state.connected ? "bad" : blocked ? "warn" : "ok",
      !state ? "checking…" : login ? "log in" : !state.connected ? "not connected" : blocked ? `in use by ${turn}` : "connected",
      login ? "tiaScl.bridgeLogin" : "tiaScl.bridgeCheck",
      { id: "tia:pc", collapsibleState: state && (login || !state.connected) ? OPEN : CLOSED,
        tooltip: blocked ? `Connected; TIA Portal is in use by ${turn}` : "Where TIA Portal runs, who is logged in, who has the turn, and who confirms downloads",
        children: async () => of(link, link.getChildren()) })
      : row(process.platform === "win32" ? "On this machine" : "Connect to the TIA PC…", "vm", process.platform === "win32" ? "or set a bridge…" : "needs a bridge", "tiaScl.setBridge",
        { tooltip: "TIA Portal on another PC? Set the URL of the bridge that runs there." })];
    rows.push(row(file ? path.win32.basename(file) : "Select a TIA project…", "server-environment", file ? "" : "to sync with", "tiaScl.selectProject",
      { tooltip: file, contextValue: file ? "tiaProject" : undefined }));
    if (url) rows.push(row("Projects on the TIA PC", "list-tree", "", undefined, { id: "tia:projects", contextValue: "projectsSection",
      collapsibleState: CLOSED, children: async () => of(projects, await projects.getChildren()) }));
    if (!file) return [...rows, row("Make a TIA project…", "package", "from the sources", "tiaScl.buildProject")];
    const waiting = deps.chain.waiting;
    return [...rows,
      row("Compare and sync", waiting ? "warn" : "git-compare", waiting ? `${waiting} file${waiting > 1 ? "s" : ""} to push` : "files and project",
        "tiaScl.compare", { tooltip: "Shows what differs between your files and the TIA project; you choose what to push or pull." }),
      row("Compile", results.mark("compile") || "tools", results.text("compile", "in TIA Portal"), "tiaScl.compileProject",
        { tooltip: "TIA Portal compiles the project as it is. Nothing is saved, nothing is downloaded." }),
      row("Project viewer", "window", "devices, hardware, code", "tiaScl.openViewer")];
  }, () => {
    const login = ["missing", "wrong"].includes(link.state?.token);
    if (deps.bridgeUrl() && link.state && (login || !link.state.connected)) return { mark: "bad", text: login ? "log in" : "not connected" };
    if (!deps.bridgeUrl() && process.platform !== "win32") return { text: "not connected" };
    if (!deps.projectFile()) return { text: "no project selected" };
    return deps.chain.waiting ? { mark: "warn", text: `${deps.chain.waiting} to push` } : { mark: results.mark("compile"), text: "" };
  }, [link, projects, results, tree]);

  const plc = new Stage(async () => {
    const target = plcStatus.getChildren(), [found, devices] = connection.parts();
    const rows = of(plcStatus, target);
    if (deps.target()) rows.push(
      row("Deploy…", "rocket", "compare, push, download", "tiaScl.deploy", { tooltip: "Your files into the TIA project, then into the PLC. You see what changes and confirm before the download." }),
      row("Compare with the project", deps.chain.plc === true ? "ok" : deps.chain.plc === false ? "warn" : "git-compare",
        deps.chain.plc === true ? "the PLC runs this version" : deps.chain.plc === false ? "differs" : "", "tiaScl.comparePlc"),
      row("Upload from the PLC…", "arrow-up", "", "tiaScl.upload"));
    return [...rows, row("Scan the network…", "search", devices ? `${devices} found` : "", "tiaScl.scan"), ...of(connection, found)];
  }, () => {
    const state = plcStatus.state?.state;
    return !deps.target() ? { text: "none chosen" } : { mark: { RUN: "run", STOP: "bad" }[state], text: [state, deps.target()].filter(Boolean).join(" · ") };
  }, [plcStatus, connection, tree]);

  return [
    { id: "project", label: "Project", icon: "folder-opened", open: true, provider: project },
    { id: "verify", label: "Verify with PLC Proof", icon: "checklist", open: true, provider: verify, context: "stageVerify" },
    { id: "tia", label: "TIA Portal", icon: "server-environment", open: true, provider: tia, context: "stageTia" },
    { id: "plc", label: "PLC", icon: "circuit-board", open: true, provider: plc, context: "stagePlc" }];
}

module.exports = { stages, Stage, Results, icon };
