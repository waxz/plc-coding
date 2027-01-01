"use strict";
// The side bar's stages, in the order the work goes: the project, verify it here, put it into TIA Portal, load the
// PLC. Each PLC is watched from its own node (Monitor). Each stage is made of the parts' own rows (views.js, softplc.js, tiatree.js, online.js, status.js);
// its header says where it stands, so that a closed one still tells.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const projectFiles = require("./project");
const { firstLoad } = require("./firstload");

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
    for (const [name, result] of this.held) if (name !== "compileHardware" && !result.old && when > result.at) any = result.old = true;
    if (any) this.changed.fire();
  }
  mark(name) { const r = this.get(name); return !r ? undefined : r.old ? "old" : r.ok ? "ok" : "bad"; }
  text(name, otherwise) { const r = this.get(name); return !r ? otherwise : r.old ? `${r.text} · files changed since` : r.text; }
}

// Where a change stands on its way: your files, the TIA project, the PLC. "flow" is how the side bar draws it.
function flow(deps) {
  const { waiting, plc } = deps.chain, last = deps.loads?.()[deps.target()];
  const push = waiting ? { mark: "wait", text: `${waiting} to push` } : { text: "nothing to push" };
  const load = plc === true ? { mark: "good", text: "same" } : plc === false ? { mark: "wait", text: "differs" } : last && !last.ok ? { mark: "bad", text: "download failed" }
    : last ? { text: "loaded, not compared" } : { text: "not compared" };
  const said = `Your files: ${push.text}. TIA project and PLC: ${load.text}.`;
  return row("Files \u2192 TIA project \u2192 PLC", undefined, said, undefined, { id: "plc:flow", iconPath: undefined, tooltip: said, flow: [{ node: "Files" }, push, { node: "TIA" }, load, { node: "PLC" }] });
}

// deps: {license, results, soft, tree, files, loose, library, link, projects, plcStatus, connection, projectFile, bridgeUrl, chain}
function stages(deps) {
  const { turnOf } = require("./views");  // here: views.js needs this file while it loads
  const { results, soft, tree, loose, library, link, projects, plcStatus, connection } = deps;
  const root = () => projectFiles.folder();

  const lic = deps.license, day = () => new Date(lic.expires).toISOString().slice(0, 10), left = () => Math.ceil((lic.expires - Date.now()) / 86400000);
  const soon = () => left() <= 30;
  const user = new Stage(async () => {
    if (!lic.needed) return [row("No login needed", "unlock", "this build has no activation", undefined,
      { tooltip: "This extension was packed without a login server (login-server/README.md): everything works, for everybody who has it." })];
    const out = row("Log out", "sign-out", "to log in in another editor", "tiaScl.logout", { tooltip: "You can be logged in in one editor at a time. The extension stops working here until you log in again." });
    if (lic.active()) return [row(lic.user, soon() ? "warn" : "ok", `license until ${day()}${soon() ? ` \u00b7 ${left()} day${left() === 1 ? "" : "s"} left` : ""}`), out];
    return [Object.assign(new vscode.TreeItem("Log in"), { form: { id: "login", button: "Log in", note: lic.why, fields: [
      { name: "user", label: "User name", value: lic.user, required: true, fill: "username" }, { name: "password", label: "Password", secret: true, required: true, fill: "current-password" }] } }),
    ...(lic.held?.session ? [row("Check again", "refresh", "after the administrator changed something", "tiaScl.renewLicense"), out] : [])];
  }, () => !lic.needed ? { text: "" } : lic.active() ? { mark: soon() ? "warn" : "ok", text: lic.user } : { mark: "bad", text: "log in" }, []);
  lic.onDidChange?.(() => user.refresh());

  const setUp = () => fs.existsSync(path.join(root(), "plc-project.json"));
  const project = new Stage(async () => {
    const plcs = of(tree, await tree.getChildren());
    const rows = [row(path.basename(root()), "root-folder", plcs.length ? projectFiles.read(root()).sourceFolder : "", "tiaScl.setFolder",
      { contextValue: "workFolder", tooltip: `${root()}\nEverything here works on this folder. Click to choose another.` })];
    const asked = deps.chain.version;  // the last answer, with its time: files may have changed since
    if (plcs.length || loose.getChildren().length) rows.push(row("Source version\u2026", asked?.ok === false ? "warn" : "versions",
      asked ? `${asked.name ? `${asked.name} ` : ""}${asked.ok ? "same" : asked.ok === false ? "different" : "PLC not read"} at ${asked.at}` : "does the PLC run your files?", "tiaScl.sourceVersion",
      { tooltip: `${asked ? `At ${asked.at}: ${asked.text}.\n\n` : ""}Compares the checksum of your source files with the one the PLC's program says it was made from. A program without one gets two small blocks for it, if you want. Reads only.` }));
    rows.push(...plcs);
    if (!setUp()) rows.push(row("Set up the project file\u2026", "settings-gear", "its PLCs and shared libraries", "tiaScl.projectSetup",
      { tooltip: "plc-project.json says which subfolder holds the source code of which PLC, and which library folders they share. No file is moved." }));
    if (!plcs.length) {
      rows.push(...of(tree, [tree.monitor()]));
      const files = of(loose, loose.getChildren());
      if (files.length) rows.push(row("Sources", "files", "blocks, types, tags", undefined, { id: "project:files", collapsibleState: CLOSED, children: async () => files }));
      rows.push(row("Import a TIA project…", "desktop-download", files.length ? "" : "into this folder", "tiaScl.importProject", { job: "importProject" }));
    }
    if (setUp()) {
      const shared = tree.libraries?.() || [];
      rows.push(row("Shared libraries", "references", shared.length ? shared.map(l => l.label).join(", ") : "none: import one\u2026", shared.length ? undefined : "tiaScl.libraries",
        { id: "project:shared", contextValue: "projectLibraries", collapsibleState: shared.length ? OPEN : NONE, children: async () => of(tree, shared),
          tooltip: "Folders of source files that PLCs share. They stay where they are, and each PLC imports only the blocks chosen for it." }));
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
      row("Tests", results.mark("tests") || "beaker", results.text("tests", found.scripts ? `${found.scripts} script${found.scripts > 1 ? "s" : ""}` : found.several ? "none yet" : "none yet: click to make one"),
        found.scripts || found.several ? undefined : "tiaScl.newTest", { id: "verify:tests", contextValue: found.scripts ? "softplcTests" : found.several ? "softplcTestsAll" : found.folder ? "softplcTestsNone" : "softplcTestsNone-folder",
          collapsibleState: found.scripts || found.several ? found.scripts < 13 ? OPEN : CLOSED : NONE, children: async () => of(soft, found.tests),
          tooltip: "Test scripts run in simulated time, with the sanitizer: index errors, overflows, values nothing wrote." }),
      row("Backend", "server-process", "", undefined, { id: "verify:backend",
        select: { command: "tiaScl.softplcBackend", value: found.backend, options: [{ value: "python", label: "Python (sanitizer)" }, { value: "c++", label: "C++ (fast)" }] },
        tooltip: "What runs the program in the simulations and tests: Python (all of it, with the sanitizer) or C++ (compiled, much faster; only the checks that stop the CPU). The check, the profile and Verify use Python." }),
      row("Exceptions", found.errors ? "bad" : found.warnings ? "warn" : "debug-alt",
        found.errors || found.warnings ? [found.errors && `${found.errors} error${found.errors > 1 ? "s" : ""}`, found.warnings && `${found.warnings} warning${found.warnings > 1 ? "s" : ""}`].filter(Boolean).join(", ") : "none", found.exceptions.length ? "tiaScl.softplcExceptions" : undefined,
        { id: "verify:exceptions", contextValue: found.exceptions.length ? "softplcExceptions" : undefined, collapsibleState: found.exceptions.length ? OPEN : NONE,
          children: async () => of(soft, found.exceptions), tooltip: "What went wrong while the program ran, in a simulation or a test: array indices, divisions, overflows, STOP, missing I/O partners. A click shows what each one means, its source and what to do." }),
      row("Simulation", found.running ? "run" : "vm", found.running ? `${found.running} running` : "on this machine, no TIA or PLC", undefined,
        { id: "verify:simulation", collapsibleState: OPEN, children: async () => of(soft, found.instances),
          tooltip: "One simulated PLC per PLC of the project, in real time. Watch it with Monitor on the PLC's node." }),
      ...(found.several ? [row("I/O exchange", "arrow-swap", found.transfers ? `${found.transfers} transfer area${found.transfers > 1 ? "s" : ""}` : "none: click to add", "tiaScl.softplcTransfers",
        { id: "verify:io", tooltip: "Outputs of one simulated PLC as inputs of another, as PROFINET IO exchanges them (softplc-io.json). A simulation takes it over when it starts." })] : []),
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
      !state ? "checking…" : login ? "enter the token below" : !state.connected ? "not connected" : blocked ? `in use by ${turn}` : "connected",
      login ? undefined : "tiaScl.bridgeCheck",
      { id: "tia:pc", collapsibleState: state && (login || link.switching || !state.connected) ? OPEN : CLOSED,
        tooltip: blocked ? `Connected; TIA Portal is in use by ${turn}` : "Where TIA Portal runs, and who has the turn",
        children: async () => of(link, link.getChildren()) })
      : row(process.platform === "win32" ? "On this machine" : "Connect to the TIA PC…", "vm", process.platform === "win32" ? "or set a bridge…" : "needs a bridge", undefined,
        { id: "tia:pc", collapsibleState: process.platform === "win32" ? CLOSED : OPEN, children: async () => of(link, link.getChildren()),
          tooltip: "TIA Portal on another PC? Fill in the address of the bridge that runs there, and its token." })];
    rows.push(row(file ? path.win32.basename(file) : "Select a TIA project…", "server-environment", file ? "" : "to sync with", "tiaScl.selectProject",
      { tooltip: file, contextValue: file ? "tiaProject" : undefined }));
    if (url) rows.push(row("Projects on the TIA PC", "list-tree", "", undefined, { id: "tia:projects", contextValue: "projectsSection",
      collapsibleState: CLOSED, children: async () => of(projects, await projects.getChildren()) }));
    if (!file) return [...rows, row("Make a TIA project…", "package", "from the sources", "tiaScl.buildProject", { job: "buildProject" })];
    const waiting = deps.chain.waiting;
    return [...rows,
      row("PLC Settings", "settings-gear", "PUT/GET, OPC UA, S7 connections", "tiaScl.plcSettings", { id: "tia:settings", button: true,
        tooltip: "Opens the settings a PLC has in the TIA project: PUT/GET, OPC UA server, S7 connections and all others. Nothing is changed before you save." }),
      row("Compare and sync", waiting ? "warn" : "git-compare", waiting ? `${waiting} file${waiting > 1 ? "s" : ""} to push` : "files and project",
        "tiaScl.compare", { job: "compare", tooltip: "Shows what differs between your files and the TIA project; you choose what to push or pull." }),
      row("Compile", results.mark("compile") || "tools", results.text("compile", "in TIA Portal"), "tiaScl.compileProject",
        { job: "compileProject", tooltip: "TIA Portal compiles the program of the project as it is. Nothing is saved, nothing is downloaded. The hardware has its own button in the PLC stage." }),
      row("Project viewer", "window", "devices, hardware, code", "tiaScl.openViewer")];
  }, () => {
    const login = ["missing", "wrong"].includes(link.state?.token);
    if (deps.bridgeUrl() && link.state && (login || !link.state.connected)) return { mark: "bad", text: login ? "enter the token" : "not connected" };
    if (!deps.bridgeUrl() && process.platform !== "win32") return { text: "not connected" };
    if (!deps.projectFile()) return { text: "no project selected" };
    return deps.chain.waiting ? { mark: "warn", text: `${deps.chain.waiting} to push` } : { mark: results.mark("compile"), text: "" };
  }, [link, projects, results, tree]);

  const plc = new Stage(async () => {
    const target = plcStatus.getChildren(), [found, devices] = connection.parts();
    const rows = of(plcStatus, target);
    const here = projectFiles.read(root()).plcs.filter(p => deps.target() && p.address === deps.target()), from = here.length === 1 ? here[0] : undefined;
    const first = firstLoad({ target: deps.target(), state: plcStatus.state, project: deps.projectFile(), compiled: results.mark("compile"),
      many: projectFiles.read(root()).plcs.length > 1 });
    // the id says how it stands: the editor keeps a row open or closed by its id, and it opens when the PLC is in STOP
    const help = row("First hardware download", "question", first.description, undefined, { id: `plc:first:${first.open}`, tooltip: first.tooltip,
      collapsibleState: first.open ? OPEN : CLOSED, children: async () => first.steps.map((step, n) => row(n < 5 ? `${n + 1}. ${step.label}` : step.label,
        { next: "arrow-right", todo: "circle-large-outline" }[step.mark] || step.mark, step.description, undefined,
        { tooltip: step.tooltip, command: step.command && { command: step.command, title: step.label, arguments: step.args || [] } })) });
    help.job = "first";
    if (deps.target() && first.open) rows.push(help);
    // a heading and what belongs to it. "head": the side bar draws it as one
    const group = (id, label, mark, description, inside) => row(label, mark, description, undefined, { id: `plc:${id}`, head: true, collapsibleState: OPEN, children: async () => inside, jobs: inside.map(r => r.job) });
    const job = (key, made) => Object.assign(made, { job: key });
    if (deps.target() || deps.projectFile()) {
      rows.push(flow(deps));
      rows.push(group("send", "Send to the PLC", "arrow-down", "the PLC's program is replaced", [
        job("deploy", row("Deploy\u2026", "rocket", "compare, deploy, download", "tiaScl.deployPanel", { contextValue: "plcSoftware",
          tooltip: `Opens the one panel for everything that goes to the PLC: what differs between your files, the TIA project and the PLC, and the buttons to deploy or download. Nothing is written before you say so.${deps.chain.waiting ? ` ${deps.chain.waiting} changed file(s) of yours are not in the TIA project yet.` : ""}` }))]));
      rows.push(group("hardware", "Hardware", "circuit-board", "the device configuration, made in TIA Portal", [
        job("compileHardware", row("Compile the hardware", results.mark("compileHardware") || "tools", results.text("compileHardware", "in TIA Portal"), "tiaScl.compileHardware",
          { tooltip: "TIA Portal compiles the PLC's device configuration. It does so only when something in it changed: \"not compiled, up to date\" means that it is ready to be downloaded." })),
        row("Deploy hardware from files\u2026", "circle-slash", "not available yet", "tiaScl.deployHardware",
          { tooltip: "Files \u2192 TIA project \u2192 PLC, for the device configuration. Planned: for now it only says what to do instead." })]));
      rows.push(group("read", "Read from the PLC", "arrow-up", "the PLC is not changed", [
        job("upload", row("Upload the PLC into TIA\u2026", "arrow-up", "PLC \u2192 TIA project", "tiaScl.upload",
          { tooltip: "Reads the PLC into the TIA project you work on, into another one, or into a new one. In a project that exists you see what changes before it is written, and a backup is made." })),
        job("pullSoftware", row("Get the code from TIA", "cloud-download", from ? `TIA ${from.station || from.name} \u2192 ${from.name}` : "TIA project \u2192 files", "tiaScl.pullSoftware",
          { tooltip: "The second half: brings what changed in the TIA project into your files. The PLC is not asked. A file you changed is kept; one changed on both sides is shown for a merge." }))]));
    }
    if (deps.target()) rows.push(job("compareMerge", row("Compare and merge\u2026", deps.chain.plc === true ? "ok" : deps.chain.plc === false ? "warn" : "git-compare",
      deps.chain.plc === true ? "the PLC runs this version" : deps.chain.plc === false ? "the PLC differs" : "files, TIA project, PLC", "tiaScl.compareMerge",
      { tooltip: "Object by object and line by line: your files, the TIA project, the PLC's own code, or another project." })));
    if (!first.open || !deps.target()) rows.push(help);
    return [...rows, row("Scan the network…", "search", devices ? `${devices} found` : "", "tiaScl.scan"), ...of(connection, found)];
  }, () => {
    const state = plcStatus.state?.state;
    return !deps.target() ? { text: "none chosen" } : { mark: { RUN: "run", STOP: "bad" }[state], text: [state, deps.target()].filter(Boolean).join(" · ") };
  }, [plcStatus, connection, tree, results]);

  return [
    { id: "user", label: "User", icon: "account", open: true, provider: user },
    { id: "project", label: "Project", icon: "folder-opened", open: true, provider: project },
    { id: "verify", label: "Verify with PLC Proof", icon: "checklist", open: true, provider: verify, context: "stageVerify" },
    { id: "tia", label: "TIA Portal", icon: "server-environment", open: true, provider: tia, context: "stageTia" },
    { id: "plc", label: "PLC", icon: "circuit-board", open: true, provider: plc, context: "stagePlc" }];
}

module.exports = { stages, Stage, Results, icon };
