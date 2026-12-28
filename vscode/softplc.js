"use strict";
// softplc in the side bar: the open folder's program run on this machine (plc-coding/softplc), before it
// goes to TIA Portal. Check, test scripts in simulated time (failing lines marked in the script), and a
// real-time run whose tags are served over OPC UA as PLCSIM names them. No TIA, no PLC, nothing is written
// anywhere but in the soft CPU.
const vscode = require("vscode");
const path = require("path");
const readline = require("readline");

const NONE = vscode.TreeItemCollapsibleState.None;
const OPEN = vscode.TreeItemCollapsibleState.Expanded;
const TESTS = "{**/tests/**/*.txt,**/*_test.txt,**/*.plctest}";
const SKIP = "{**/.tia-sync/**,**/.softplc/**,**/node_modules/**,**/.git/**,**/bin/**,**/obj/**}";  // bin, obj: a build's .txt lists

// a LAD or FBD block exported as SimaticML: what the ladder view draws
const isLadder = text => /<SW\.Blocks\.(FB|FC|OB)[\s>]/.test(text) && /<ProgrammingLanguage>(LAD|FBD|F_LAD|F_FBD)</.test(text);

function icon(name, color) {
  return color ? new vscode.ThemeIcon(name, new vscode.ThemeColor(color)) : new vscode.ThemeIcon(name);
}

class SoftPlc {
  // deps: {start(args, env) -> child process, bridge(args, report) -> result, output, memory: the workspace's state}
  constructor(deps) {
    this.deps = deps;
    // one instance per PLC of the folder: its "softplc serve" process while it is powered
    this.runs = new Map();  // PLC name -> {child, state: "starting" | "run" | "stop" | "off", reason, endpoint, port}
    this.plcs = [];  // [{name, folder, port, path, deployed, loaded, pending, changed}] (softplc/instance.py)
    this.checked = undefined;  // the last check's result
    this.results = new Map();  // script path -> {passed, failed, total}
    this.scripts = [];
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
    this.problems = vscode.languages.createDiagnosticCollection("softplc");
  }

  // the folder softplc runs: one project. The one chosen, else the folder that is open.
  root() { return this.deps.memory.get("softplcFolder") || vscode.workspace.workspaceFolders?.[0]?.uri.fsPath; }
  tests() { return vscode.workspace.findFiles(new vscode.RelativePattern(this.root(), TESTS), SKIP, 200).then(found => found.map(u => u.fsPath).sort()); }

  async ladderBlocks() {
    const found = await vscode.workspace.findFiles(new vscode.RelativePattern(this.root(), "**/*.xml"), SKIP, 500);
    const blocks = [];
    for (const uri of found) {
      try { if (isLadder(Buffer.from(await vscode.workspace.fs.readFile(uri)).toString("utf8"))) blocks.push(uri.fsPath); }
      catch { }
    }
    return blocks.sort();
  }

  async choose() {
    const picked = await vscode.window.showOpenDialog({ title: "Folder softplc runs: one project's sources and tag tables",
      canSelectFiles: false, canSelectFolders: true, canSelectMany: false,
      defaultUri: this.root() ? vscode.Uri.file(this.root()) : undefined });
    if (!picked) return;
    this.shutdownAll();
    await this.deps.memory.update("softplcFolder", picked[0].fsPath);
    this.checked = undefined;
    this.results.clear();
    this.problems.clear();
    this.refresh();
  }
  // what the instances are and hold; asked again when the side bar is drawn and before every action
  async instances() {
    const root = this.root();
    this.plcs = root ? (await this.deps.bridge(["softplc", "instances", "--root", root, "--port", String(this.port())], () => {})).plcs : [];
    return this.plcs;
  }
  url(plc) { return `opc.tcp://127.0.0.1:${plc?.port || this.port()}`; }
  // the instance that runs the PLC a file belongs to; the first one for no file
  async urlFor(file) {
    const listed = await this.instances().catch(() => this.plcs);
    const inside = p => file && !path.relative(p.folder, file).startsWith("..") && !path.isAbsolute(path.relative(p.folder, file));
    return this.url(listed.find(inside) || listed[0]);
  }
  // the PLC an action is for: the row it was chosen on, the only one, or the one picked
  async plc(wanted) {
    const listed = await this.instances();
    const name = typeof wanted === "string" ? wanted : wanted?.plc;
    if (name) return listed.find(p => p.name === name);
    if (listed.length < 2) return listed[0];
    const picked = await vscode.window.showQuickPick(listed.map(p => ({ label: p.name, description: `:${p.port}`, plc: p })),
      { title: "Which PLC?" });
    return picked?.plc;
  }
  port() { return vscode.workspace.getConfiguration("tiaScl").get("softplcPort") || 4841; }
  refresh() { this.changed.fire(); }
  getTreeItem(item) { return item; }

  async getChildren(node) {
    const row = (label, iconPath, description, command, more) =>
      Object.assign(new vscode.TreeItem(label, more?.collapsibleState ?? NONE), { iconPath, description, command }, more);
    if (node?.id === "softplc:tests") {
      return this.scripts.map(file => {
        const result = this.results.get(file);
        const mark = !result ? icon("beaker") : result.passed ? icon("pass", "testing.iconPassed") : icon("error", "testing.iconFailed");
        return row(path.basename(file), mark, result ? `${result.ok}/${result.total}` : path.relative(this.root() || "", path.dirname(file)),
          { command: "tiaScl.softplcTest", title: "Run", arguments: [vscode.Uri.file(file)] },
          { tooltip: `${file}\nclick: run it on softplc`, contextValue: "softplcScript", resourceUri: vscode.Uri.file(file) });
      });
    }
    if (node?.id === "softplc:ladder") {
      return this.ladders.map(file => row(path.basename(file, ".xml"), icon("type-hierarchy"),
        path.relative(this.root() || "", path.dirname(file)),
        { command: "tiaScl.showLadder", title: "Show Ladder", arguments: [vscode.Uri.file(file)] },
        { tooltip: `${file}\nclick: the ladder view`, resourceUri: vscode.Uri.file(file) }));
    }
    if (node) return [];
    if (!this.root()) return [row("Open a project folder", icon("folder"), "")];
    this.scripts = await this.tests();
    const rows = [row(`Folder ${path.basename(this.root())}`, icon("folder-opened"), "change…",
      { command: "tiaScl.softplcFolder", title: "Choose" }, { tooltip: `${this.root()}\nsoftplc loads every source and tag table under it. Click to choose another.` })];
    const checked = this.checked;
    rows.push(row("Check program", icon(checked && (checked.problems.length || checked.state !== "RUN") ? "warning" : "checklist"),
      checked ? `${checked.blocks.length} blocks, ${checked.problems.length} refused` : "what loads, one cycle",
      { command: "tiaScl.softplcCheck", title: "Check" }));
    const done = [...this.results.values()];
    rows.push(row("Run all tests", icon("run-all"),
      done.length ? `${done.filter(r => r.passed).length}/${done.length} scripts passed` : `${this.scripts.length} scripts, simulated time`,
      { command: "tiaScl.softplcTest", title: "Run all" }));
    rows.push(row("Monitor", icon("graph-line"), "watch table, trends",
      { command: "tiaScl.openMonitor", title: "Open" }, { tooltip: "Values from softplc, or from a PLC: the data source is a URL" }));
    this.ladders = await this.ladderBlocks();
    if (this.ladders.length) rows.push(row("LAD blocks", icon("type-hierarchy"), "ladder view", undefined,
      { id: "softplc:ladder", collapsibleState: OPEN }));
    if (this.scripts.length) rows.push(row("Tests", icon("beaker"), "", undefined, { id: "softplc:tests", collapsibleState: OPEN }));
    return rows;
  }

  instanceRow(row, plc) {
    const run = this.runs.get(plc.name);
    const state = run?.state || "off";
    const mark = { run: icon("debug-start", "testing.iconPassed"), stop: icon("debug-stop", "testing.iconFailed"),
      starting: icon("loading~spin"), off: icon("circle-outline") }[state];
    const note = plc.pending ? "deployed, not downloaded" : plc.changed ? "files changed" : !plc.loaded ? "nothing downloaded" : "";
    const said = [{ run: `RUN :${run?.port}`, stop: `STOP ${run?.reason || ""}`, starting: "starting…", off: "off" }[state], note]
      .filter(Boolean).join(" · ");
    return row(plc.name, mark, said, { contextValue: `softplc-${state}`, plc: plc.name, tooltip:
      `${plc.folder}\n${state === "run" ? this.url(run) : `OPC UA :${plc.port} when it runs`}\n${run?.reason || ""}\n` +
      "It runs what was downloaded: Deploy (compile the files), then Download." });
  }

  // ---- commands ----
  async check(wanted) {
    this.need();
    const plc = await this.plc(wanted);
    if (!plc) return;
    const root = plc.folder;
    const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "softplc: checking" },
      () => this.deps.bridge(["softplc", "check", "--root", root], () => {}));
    this.checked = result;
    const out = this.deps.output;
    this.report(result.findings || []);
    if (result.state === "not compiled") {
      this.refresh();
      const errors = result.findings.filter(f => f.severity === "error").length;
      const pick = await vscode.window.showErrorMessage(`softplc: not compiled, ${errors} error(s): see Problems`, "Show");
      if (pick === "Show") vscode.commands.executeCommand("workbench.actions.view.problems");
      return result;
    }
    out.appendLine(`softplc: ${result.blocks.length} blocks (${result.blocks.join(", ")}), ${result.tags} tags, ` +
      `cycle ${result.cycle_ms} ms; OBs: cycle ${result.obs.cycle.join(", ") || "-"}, startup ${result.obs.startup.join(", ") || "-"}`);
    for (const problem of result.problems) out.appendLine(`softplc refused: ${problem}`);
    out.appendLine(`softplc after one cycle: ${result.state}${result.reason ? " - " + result.reason : ""}`);
    this.refresh();
    const bad = result.problems.length || result.state !== "RUN";
    const say = bad ? vscode.window.showWarningMessage : vscode.window.showInformationMessage;
    const pick = await say(bad ? `softplc: ${result.state !== "RUN" ? "STOP - " + result.reason : result.problems.length + " things refused"}`
      : `softplc: ${result.blocks.length} blocks load and run`, ...(bad ? ["Show"] : []));
    if (pick === "Show") out.show(true);
    return result;
  }

  // the compile's findings in Problems; a file that is open is checked as you type, so not listed twice
  report(findings) {
    this.problems.clear();
    const open = new Set(vscode.workspace.textDocuments.map(d => d.uri.fsPath.toLowerCase()));
    const byFile = new Map();
    for (const f of findings) {
      this.deps.output.appendLine(`softplc ${f.severity}: ${f.file}:${f.line}: ${f.message}`);
      if (open.has(String(f.file).toLowerCase())) continue;
      const at = new vscode.Position(f.line - 1, Math.max(0, f.column - 1));
      const found = new vscode.Diagnostic(new vscode.Range(at, at.translate(0, 1)), f.message,
        f.severity === "error" ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning);
      found.source = "softplc compile";
      byFile.set(f.file, [...(byFile.get(f.file) || []), found]);
    }
    for (const [file, list] of byFile) this.problems.set(vscode.Uri.file(file), list);
  }

  async test(uri) {
    this.need();
    const listed = await this.instances();
    const scripts = uri instanceof vscode.Uri ? [uri.fsPath] : await this.tests();
    if (!scripts.length) throw new Error("no test scripts: put them under tests/ (.txt), or name them *_test.txt or *.plctest");
    for (const document of vscode.workspace.textDocuments)
      if (document.isDirty && scripts.includes(document.uri.fsPath)) await document.save();
    // every script runs against the PLC whose folder holds it
    const inside = (p, file) => !path.relative(p.folder, file).startsWith("..");
    const groups = new Map();
    for (const script of scripts) {
      const plc = listed.length === 1 ? listed[0] : listed.find(p => inside(p, script));
      if (!plc) throw new Error(`${path.basename(script)} is in no PLC's folder: put it under one (${listed.map(p => p.name).join(", ")})`);
      groups.set(plc.folder, [...(groups.get(plc.folder) || []), script]);
    }
    const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "softplc: running tests" },
      async progress => {
        const all = [];
        for (const [root, files] of groups)
          all.push(...(await this.deps.bridge(["softplc", "test", "--root", root, ...files], message => progress.report({ message }))).scripts);
        return { scripts: all };
      });
    const out = this.deps.output;
    let passed = 0;
    for (const found of result.scripts) {
      const steps = found.results || [];
      const ok = steps.filter(s => s.ok).length;
      this.results.set(found.script, { passed: found.passed, ok, total: steps.length });
      passed += found.passed ? 1 : 0;
      out.appendLine(`softplc ${found.passed ? "passed" : "FAILED"}: ${found.script} (${ok}/${steps.length}` +
        (found.simulated_s !== undefined ? `, ${found.simulated_s.toFixed(2)} s simulated in ${found.wall_s} s` : "") + ")");
      const marks = [];
      for (const step of steps.filter(s => !s.ok)) {
        const text = step.error || `read ${JSON.stringify(step.read)}`;
        out.appendLine(`  line ${step.line}: ${step.text}  ->  ${text}`);
        marks.push(Object.assign(new vscode.Diagnostic(new vscode.Range(step.line - 1, 0, step.line - 1, 1000),
          `softplc: ${text}`, vscode.DiagnosticSeverity.Error), { source: "softplc" }));
      }
      if (found.error) {
        out.appendLine(`  ${found.error}`);
        marks.push(new vscode.Diagnostic(new vscode.Range(0, 0, 0, 1000), `softplc: ${found.error}`, vscode.DiagnosticSeverity.Error));
      }
      this.problems.set(vscode.Uri.file(found.script), marks);
    }
    this.refresh();
    const total = result.scripts.length;
    const say = passed === total ? vscode.window.showInformationMessage : vscode.window.showErrorMessage;
    const pick = await say(`softplc: ${passed}/${total} test script${total === 1 ? "" : "s"} passed (simulated time)`,
      ...(passed === total ? [] : ["Show"]));
    if (pick === "Show") out.show(true);
    return result;
  }

  // powers the instance with what was downloaded to it, or takes it from STOP to RUN
  async start(wanted) {
    const plc = await this.plc(wanted);
    if (!plc) return;
    const run = this.runs.get(plc.name);
    if (run) return void run.child.stdin.write("start\n");
    if (!plc.loaded) {  // the first time: there is nothing in it yet
      await this.deploy(plc.name, true);
      await this.download(plc.name, true);
    }
    this.power((await this.plc(plc.name)));
    return this.runs.get(plc.name);
  }

  power(plc) {
    const child = this.deps.start(["softplc", "serve", "--root", plc.path, "--port", String(plc.port), "--control"]);
    const run = { child, state: "starting", reason: "", endpoint: "", port: plc.port };
    this.runs.set(plc.name, run);
    this.refresh();
    const out = this.deps.output;
    const line = text => {
      out.appendLine(`${plc.name}: ${text}`);
      const found = /OPC UA on (opc\.tcp:\/\/\S+?),/.exec(text);
      if (found) run.endpoint = found[1];
      const state = /^STATE (RUN|STOP) ?(.*)$/.exec(text);
      if (state) { run.state = state[1].toLowerCase(); run.reason = state[2]; this.refresh(); }
      else if (/^(STOP|not compiled):/.test(text)) run.reason = text.replace(/^[^:]*:\s*/, "");
    };
    readline.createInterface({ input: child.stdout }).on("line", line);
    readline.createInterface({ input: child.stderr }).on("line", text => { if (!/WARNING|policy|session timeout/.test(text)) line(text); });
    child.stdin.on("error", () => { });
    child.on("exit", code => {
      if (this.runs.get(plc.name) !== run) return;
      this.runs.delete(plc.name);
      if (code) vscode.window.showErrorMessage(`softplc ${plc.name}: ${run.reason || `ended (${code}); see the output`}`);
      this.refresh();
    });
  }

  // STOP: the program no longer runs, its outputs are off, its values can still be read
  async stop(wanted) {
    const plc = await this.plc(wanted);
    this.runs.get(plc?.name)?.child.stdin.write("stop\n");
  }

  shutdown(name) {
    const run = this.runs.get(name);
    this.runs.delete(name);
    run?.child.kill();
    return !!run;
  }

  // off and on again with the downloaded program: every value starts afresh
  async restart(wanted) {
    const plc = await this.plc(wanted);
    if (!plc) return;
    if (!plc.loaded) return this.start(plc.name);
    const was = this.runs.get(plc.name);
    if (was) await new Promise(done => { was.child.once?.("exit", done); this.shutdown(plc.name); setTimeout(done, 3000); });
    this.power(plc);
    return this.runs.get(plc.name);
  }

  async off(wanted) {
    const plc = await this.plc(wanted);
    if (plc) this.shutdown(plc.name);
    this.refresh();
  }

  async deploy(wanted, quiet) {
    const plc = await this.plc(wanted);
    if (!plc) return;
    await vscode.workspace.saveAll(false);
    const done = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: `softplc: deploying ${plc.name}` },
      () => this.deps.bridge(["softplc", "deploy", "--root", this.need(), "--plc", plc.name], () => {}));
    this.deps.output.appendLine(`softplc ${plc.name}: deployed ${done.files} files (${done.hash})`);
    this.refresh();
    if (!quiet) vscode.window.showInformationMessage(`softplc: ${plc.name} compiled and deployed. Download to run it.`, "Download")
      .then(pick => pick && vscode.commands.executeCommand("tiaScl.softplcDownload", plc.name));
    return done;
  }

  async download(wanted, quiet) {
    const plc = await this.plc(wanted);
    if (!plc) return;
    const running = this.runs.has(plc.name);
    if (!plc.deployed) throw new Error(`nothing is deployed to ${plc.name}: deploy first`);
    if (running && !quiet && await vscode.window.showWarningMessage(`Download to ${plc.name}?`,
      { modal: true, detail: "The instance restarts with the deployed program. The values in its memory are lost." }, "Download") !== "Download") return;
    const done = await this.deps.bridge(["softplc", "load", "--root", this.need(), "--plc", plc.name], () => {});
    this.deps.output.appendLine(`softplc ${plc.name}: downloaded ${done.hash}`);
    if (running) await this.restart(plc.name);
    else this.refresh();
    return done;
  }

  need() {
    const root = this.root();
    if (!root) throw new Error("open the project folder first");
    return root;
  }

  shutdownAll() { [...this.runs.keys()].forEach(name => this.shutdown(name)); }
  dispose() { this.shutdownAll(); this.problems.dispose(); }
}

function register(context, deps) {
  const soft = new SoftPlc(deps);
  const command = (name, run) => context.subscriptions.push(vscode.commands.registerCommand(name, async (...args) => {
    try { return await run(...args); } catch (error) {
      deps.output.appendLine(error.message);
      const elsewhere = /declared twice|no blocks found/.test(error.message);  // the wrong folder
      vscode.window.showErrorMessage(`softplc: ${error.message.split("\n")[0].slice(0, 300)}`,
        ...(elsewhere ? ["Choose folder…"] : [])).then(pick => { if (pick) soft.choose(); });
    }
  }));
  command("tiaScl.softplcFolder", () => soft.choose());
  command("tiaScl.softplcCheck", () => soft.check());
  command("tiaScl.softplcTest", uri => soft.test(uri));
  for (const [name, method] of [["Start", "start"], ["Stop", "stop"], ["Restart", "restart"], ["Off", "off"],
    ["Deploy", "deploy"], ["Download", "download"]])
    command(`tiaScl.softplc${name}`, wanted => soft[method](wanted));
  context.subscriptions.push(soft, vscode.workspace.onDidCreateFiles(() => soft.refresh()),
    vscode.workspace.onDidSaveTextDocument(() => soft.refresh()),  // "files changed"
    vscode.workspace.onDidDeleteFiles(() => soft.refresh()));
  return soft;
}

module.exports = { register, SoftPlc, isLadder };
