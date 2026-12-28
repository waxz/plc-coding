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
const SKIP = "{**/.tia-sync/**,**/node_modules/**,**/.git/**,**/bin/**,**/obj/**}";  // bin, obj: a build's .txt lists

// a LAD or FBD block exported as SimaticML: what the ladder view draws
const isLadder = text => /<SW\.Blocks\.(FB|FC|OB)[\s>]/.test(text) && /<ProgrammingLanguage>(LAD|FBD|F_LAD|F_FBD)</.test(text);

function icon(name, color) {
  return color ? new vscode.ThemeIcon(name, new vscode.ThemeColor(color)) : new vscode.ThemeIcon(name);
}

class SoftPlc {
  // deps: {start(args, env) -> child process, bridge(args, report) -> result, output, memory: the workspace's state}
  constructor(deps) {
    this.deps = deps;
    this.serving = undefined;  // the child process of "softplc serve"
    this.state = "stopped";  // stopped | starting | running | stop (the soft CPU went to STOP)
    this.reason = "";
    this.endpoint = "";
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
    this.stop();
    await this.deps.memory.update("softplcFolder", picked[0].fsPath);
    this.checked = undefined;
    this.results.clear();
    this.problems.clear();
    this.refresh();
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
    if (this.state === "running") {
      rows.push(row("RUN", icon("debug-start", "testing.iconPassed"), this.endpoint,
        { command: "tiaScl.softplcStop", title: "Stop" }, { tooltip: `${this.endpoint}\nclick: stop`, contextValue: "softplcRunning" }));
    } else if (this.state === "starting") {
      rows.push(row("Starting…", icon("loading~spin"), ""));
    } else if (this.state === "stop") {
      rows.push(row("STOP", icon("debug-stop", "testing.iconFailed"), this.reason.slice(0, 80),
        { command: "tiaScl.softplcStart", title: "Start" }, { tooltip: `${this.reason}\nclick: start again` }));
    } else {
      rows.push(row("Start softplc", icon("debug-start"), `OPC UA :${this.port()}`,
        { command: "tiaScl.softplcStart", title: "Start" }, { tooltip: "Runs the program in real time on this machine; tags over OPC UA, named as on PLCSIM" }));
    }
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

  // ---- commands ----
  async check() {
    const root = this.need();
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
    const root = this.need();
    const scripts = uri instanceof vscode.Uri ? [uri.fsPath] : await this.tests();
    if (!scripts.length) throw new Error("no test scripts: put them under tests/ (.txt), or name them *_test.txt or *.plctest");
    for (const document of vscode.workspace.textDocuments)
      if (document.isDirty && scripts.includes(document.uri.fsPath)) await document.save();
    const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "softplc: running tests" },
      progress => this.deps.bridge(["softplc", "test", "--root", root, ...scripts], message => progress.report({ message })));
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

  start() {
    const root = this.need();
    if (this.serving) return;
    this.state = "starting";
    this.reason = "";
    this.refresh();
    const child = this.deps.start(["softplc", "serve", "--root", root, "--port", String(this.port())]);
    this.serving = child;
    const out = this.deps.output;
    const line = text => {
      out.appendLine(text);
      const found = /OPC UA on (opc\.tcp:\/\/\S+?),/.exec(text);
      if (found) { this.state = "running"; this.endpoint = found[1]; this.refresh(); }
      if (text.startsWith("STOP:")) { this.state = "stop"; this.reason = text.slice(5).trim(); this.refresh(); }
    };
    readline.createInterface({ input: child.stdout }).on("line", line);
    readline.createInterface({ input: child.stderr }).on("line", text => { if (!/WARNING|policy|session timeout/.test(text)) line(text); });
    child.on("exit", code => {
      if (this.serving !== child) return;
      this.serving = undefined;
      if (this.state !== "stop") {
        this.state = code ? "stop" : "stopped";
        if (code) this.reason = this.reason || `softplc ended (${code}); see the output`;
      }
      this.refresh();
    });
  }

  stop() {
    const child = this.serving;
    this.serving = undefined;
    this.state = "stopped";
    child?.kill();
    this.refresh();
  }

  need() {
    const root = this.root();
    if (!root) throw new Error("open the project folder first");
    return root;
  }

  dispose() { this.stop(); this.problems.dispose(); }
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
  command("tiaScl.softplcStart", () => soft.start());
  command("tiaScl.softplcStop", () => soft.stop());
  context.subscriptions.push(soft, vscode.workspace.onDidCreateFiles(() => soft.refresh()),
    vscode.workspace.onDidDeleteFiles(() => soft.refresh()));
  return soft;
}

module.exports = { register, SoftPlc, isLadder };
