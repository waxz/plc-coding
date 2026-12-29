"use strict";
// PLC Proof (softplc in the code and on the command line) in the side bar: the open folder's program run on this machine (plc-coding/softplc), before it
// goes to TIA Portal. Check, test scripts in simulated time (failing lines marked in the script), and a
// real-time run whose tags are served over OPC UA as PLCSIM names them. No TIA, no PLC, nothing is written
// anywhere but in the soft CPU.
const vscode = require("vscode");
const fs = require("fs");
const net = require("net");
const failures = require("./failures");
const path = require("path");
const readline = require("readline");
const projectFiles = require("./project");
const blocks = require("./blocks");

const NONE = vscode.TreeItemCollapsibleState.None;
const OPEN = vscode.TreeItemCollapsibleState.Expanded;
const TESTS = "{**/tests/**/*.txt,**/*_test.txt,**/*.plctest}";
const SKIP = "{**/.tia-sync/**,**/.softplc/**,**/node_modules/**,**/.git/**,**/bin/**,**/obj/**}";  // bin, obj: a build's .txt lists

// a LAD or FBD block exported as SimaticML: what the ladder view draws
const isLadder = text => /<SW\.Blocks\.(FB|FC|OB)[\s>]/.test(text) && /<ProgrammingLanguage>(LAD|FBD|F_LAD|F_FBD)</.test(text);

function icon(name, color) {
  return color ? new vscode.ThemeIcon(name, new vscode.ThemeColor(color)) : new vscode.ThemeIcon(name);
}

// can a server be started at this port of this computer now?
const portFree = port => new Promise(done => {
  const probe = net.createServer();
  probe.once("error", () => done(false));
  probe.listen({ port, host: "127.0.0.1", exclusive: true }, () => probe.close(() => done(true)));
});
const portTaken = (name, port) => `the simulation of ${name} can't start: port ${port} is used by another program`;  // failures.js knows it
// the file of a test's row, or what the Explorer and the editor give
const fileOf = target => target instanceof vscode.Uri ? target : target?.resourceUri;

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
  root() { return this.deps.memory.get("workFolder") || this.deps.memory.get("softplcFolder") || vscode.workspace.workspaceFolders?.[0]?.uri.fsPath; }
  tests() { return vscode.workspace.findFiles(new vscode.RelativePattern(this.root(), TESTS), SKIP, 200).then(found => found.map(u => u.fsPath).sort()); }

  // the working folder changed: what ran and what was found belong to the old one
  reset() {
    this.shutdownAll();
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

  getChildren() { return []; }  // parts() gives the rows

  // the scripts, under the PLC each one is for when there are several
  testRows(row, listed) {
    if (listed.length < 2) return this.scriptRows(row, this.scripts);
    const groups = listed.map(plc => [plc.name, []]), rest = [];
    for (const file of this.scripts) (groups[listed.indexOf(this.owner(listed, file))]?.[1] || rest).push(file);
    return [...groups, ["No PLC", rest]].filter(([name, scripts]) => scripts.length || name !== "No PLC").map(([name, scripts]) => {
      if (!scripts.length) {  // its row has the way to the first one
        const made = fs.existsSync(path.join(this.root(), "tests", name));
        return row(name, icon("chip"), made ? "no test yet: click to make one" : "no test folder: click to make a test", { command: "tiaScl.newTest", title: "New Test", arguments: [{ testsOf: name }] },
          { id: `verify:tests:${name}`, testsOf: name, contextValue: made ? "softplcTestsNone" : "softplcTestsNone-folder", tooltip: `The test scripts of ${name} go into tests/${name}/` });
      }
      const results = scripts.map(file => this.results.get(file)).filter(Boolean), good = results.filter(r => r.passed).length;
      const mark = good < results.length ? icon("error", "testing.iconFailed") : results.length === scripts.length ? icon("pass", "testing.iconPassed") : icon("chip");
      return row(name, mark, results.length ? `${good}/${results.length} passed${results.length < scripts.length ? `, ${scripts.length - results.length} not run` : ""}`
        : `${scripts.length} script${scripts.length === 1 ? "" : "s"}`, undefined,
      { id: `verify:tests:${name}`, collapsibleState: OPEN, children: async () => this.scriptRows(row, scripts), scripts, testsOf: name === "No PLC" ? undefined : name, contextValue: name === "No PLC" ? undefined : "softplcTestsPlc",
        tooltip: name === "No PLC" ? `They belong to no PLC and can't run: put them into the folder of one, or into tests/<PLC>/ (${listed.map(p => p.name).join(", ")})`
          : `The test scripts of ${name}: those in its folder and in tests/${name}/` });
    });
  }
  scriptRows(row, scripts) {
    return scripts.map(file => {
      const result = this.results.get(file);
      const mark = !result ? icon("beaker") : result.passed ? icon("pass", "testing.iconPassed") : icon("error", "testing.iconFailed");
      return row(path.basename(file), mark, result ? `${result.ok}/${result.total}` : "not run",
        { command: "tiaScl.softplcTest", title: "Run", arguments: [vscode.Uri.file(file)] },
        { tooltip: `${file}\nclick: run it with PLC Proof`, contextValue: "softplcScript", resourceUri: vscode.Uri.file(file) });
    });
  }

  // test scripts that are gone: so are their results, and their marks
  forget(files) {
    for (const file of files) { this.results.delete(file); this.problems.delete(vscode.Uri.file(file)); }
    this.refresh();
  }

  // what the Verify stage shows: {tests, instances: rows; running: how many; profile: text}
  async parts() {
    const row = (label, iconPath, description, command, more) =>
      Object.assign(new vscode.TreeItem(label, more?.collapsibleState ?? NONE), { iconPath, description, command }, more);
    this.scripts = await this.tests();
    const listed = await this.instances().catch(() => this.plcs);
    const lead = this.profiled?.blocks[0];
    return { tests: this.testRows(row, listed), scripts: this.scripts.length, several: listed.length > 1, folder: fs.existsSync(path.join(this.root() || "", "tests")), instances: listed.map(plc => this.instanceRow(row, plc)),
      running: [...this.runs.values()].filter(run => run.state === "run").length,
      profile: !this.profiled ? "heat map of the cycle" : lead ? `${lead.block} takes ${Math.round(lead.self * 100)}%` : "nothing ran" };
  }

  instanceRow(row, plc) {
    const run = this.runs.get(plc.name);
    const state = run?.state || "off";
    const mark = { run: icon("debug-start", "testing.iconPassed"), stop: icon("debug-stop", "testing.iconFailed"),
      starting: icon("loading~spin"), off: icon("circle-outline") }[state];
    const note = plc.pending ? "deployed, not downloaded" : plc.changed ? "files changed" : !plc.loaded ? "nothing downloaded" : "";
    const said = [{ run: `RUN :${run?.port}`, stop: `STOP ${run?.reason || ""}`, starting: "starting…", off: `off :${plc.port}` }[state], note]
      .filter(Boolean).join(" · ");
    return row(plc.name, mark, said, undefined, { contextValue: `softplc-${state}${plc.changed || plc.pending ? "-changed" : ""}`, plc: plc.name, tooltip:
      `${plc.folder}\n${state === "run" ? this.url(run) : `OPC UA :${plc.port} when it runs`}\n${run?.reason || ""}\n` +
      "It runs what was downloaded to it, not the files as you edit them: Load Changes brings it up to date." });
  }

  // ---- commands ----
  // every PLC's program: {ok, text}. What the check of the files said already is not said again
  async checkAll() {
    const listed = await this.instances(), found = [], bad = [], root = this.need();
    let idle = false;
    // a PLC that was just added has nothing to load yet, which is no mistake beside others that have
    const empty = listed.filter(p => !blocks.under(p.folder).length && !projectFiles.librariesOf(root, p.name).length);
    for (const plc of listed.length > empty.length ? listed.filter(p => !empty.includes(p)) : listed) {
      const result = await this.deps.bridge(["softplc", "check", "--root", plc.folder], () => {});
      found.push(...(result.findings || []).filter(f => f.kind));
      const problems = result.problems.filter(p => !p.startsWith("no program cycle"));
      idle ||= problems.length < result.problems.length;  // a folder of blocks alone is no mistake
      for (const problem of result.problems) this.deps.output.appendLine(`${plc.name}: ${problem}`);
      const why = result.state !== "RUN" ? `${result.state === "not compiled" ? "not compiled" : "STOP"}: ${result.reason}` : problems[0];
      if (why) bad.push(listed.length > 1 ? `${plc.name}: ${why}` : why);
      this.checked = result;
    }
    this.report(found);
    for (const line of bad) this.deps.output.appendLine(`check: ${line}`);
    const stops = bad.map(line => ({ file: this.need(), line: 1, severity: "error", message: line }));  // said by no file
    return { ok: !bad.length, text: bad[0] || (idle ? "loads, but nothing runs each cycle" : empty.length ? `${empty.map(p => p.name).join(", ")}: no blocks yet` : ""), findings: [...stops, ...found] };
  }

  // brings an instance up to the files: compiled, loaded, and restarted if it runs
  async update(wanted, save = true) {
    const plc = await this.plc(wanted);
    if (plc && await this.deploy(plc.name, true, save)) return this.download(plc.name, true);
  }

  async check(wanted) {
    this.need();
    const plc = await this.plc(wanted);
    if (!plc) return;
    const root = plc.folder;
    const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "PLC Proof: checking" },
      () => this.deps.bridge(["softplc", "check", "--root", root], () => {}));
    this.checked = result;
    const out = this.deps.output;
    this.report(result.findings || []);
    if (result.state === "not compiled") {
      this.refresh();
      const errors = result.findings.filter(f => f.severity === "error").length;
      vscode.window.showErrorMessage(`PLC Proof: not compiled, ${errors} error(s): see Problems`, "Show")  // not awaited: it stays until it is closed
        .then(pick => pick === "Show" && vscode.commands.executeCommand("workbench.actions.view.problems"));
      return result;
    }
    out.appendLine(`PLC Proof: ${result.blocks.length} blocks (${result.blocks.join(", ")}), ${result.tags} tags, ` +
      `cycle ${result.cycle_ms} ms; OBs: cycle ${result.obs.cycle.join(", ") || "-"}, startup ${result.obs.startup.join(", ") || "-"}`);
    for (const problem of result.problems) out.appendLine(`PLC Proof refused: ${problem}`);
    out.appendLine(`PLC Proof after one cycle: ${result.state}${result.reason ? " - " + result.reason : ""}`);
    this.refresh();
    const bad = result.problems.length || result.state !== "RUN";
    const say = bad ? vscode.window.showWarningMessage : vscode.window.showInformationMessage;
    say(bad ? `PLC Proof: ${result.state !== "RUN" ? "STOP - " + result.reason : result.problems.length + " things refused"}`
      : `PLC Proof: ${result.blocks.length} blocks load and run`, ...(bad ? ["Show"] : [])).then(pick => pick === "Show" && out.show(true));
    return result;
  }

  // the compile's findings in Problems; a file that is open is checked as you type, so not listed twice
  report(findings) {
    this.problems.clear();
    const open = new Set(vscode.workspace.textDocuments.map(d => d.uri.fsPath.toLowerCase()));
    const byFile = new Map();
    for (const f of findings) {
      this.deps.output.appendLine(`PLC Proof ${f.severity}: ${f.file}:${f.line}: ${f.message}`);
      if (!f.kind && open.has(String(f.file).toLowerCase())) continue;  // kind: seen by the sanitizer while it ran
      const at = new vscode.Position(f.line - 1, Math.max(0, f.column - 1));
      const found = new vscode.Diagnostic(new vscode.Range(at, at.translate(0, 1)), f.message,
        f.severity === "error" ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning);
      found.source = f.kind ? "PLC Proof sanitizer" : "PLC Proof compile";
      byFile.set(f.file, [...(byFile.get(f.file) || []), found]);
    }
    for (const [file, list] of byFile) this.problems.set(vscode.Uri.file(file), list);
  }

  // the file that a file of the running snapshot was copied from: the PLC's own, or a library's
  origin(plc, copy) {
    const inner = path.relative(path.join(plc.path, "files"), copy).split(path.sep).join("/");
    const from = Object.keys(plc.origins || {}).find(name => inner.startsWith(`${name}/`));
    return from ? path.join(plc.origins[from], inner.slice(from.length + 1)) : path.resolve(plc.folder, inner);
  }

  // what the sanitizer of a running PLC says, one line each, put on the files it was downloaded from
  live(plc, report) {
    const file = this.origin(plc, projectFiles.respell(report.file));
    const calls = report.calls.length ? `; called from ${report.calls.slice(0, 4).join(", from ")}` : "";
    if (/\.xml$/i.test(file)) report = { ...report, message: `${report.block}, line ${report.line} of its SCL form: ${report.message}`, line: 1, column: 1 };
    const at = new vscode.Position(Math.max(0, report.line - 1), Math.max(0, report.column - 1));
    const found = new vscode.Diagnostic(new vscode.Range(at, at.translate(0, 1)),
      `${report.message} [${report.kind}; ${plc.name}, cycle ${report.cycle}${calls}]`,
      report.severity === "error" ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning);
    found.source = "PLC Proof sanitizer";
    const uri = vscode.Uri.file(file);
    const same = d => d.source === found.source && d.range.start.line === found.range.start.line && d.message.startsWith(report.message);
    this.problems.set(uri, [...(this.problems.get(uri) || []).filter(d => !same(d)), found]);  // a test may have said it already
  }

  // where the cycle goes: every line's share as a colour behind it, blocks, variables and connections in the output
  async profile(uri, quiet) {
    this.need();
    const file = fileOf(uri)?.fsPath;
    const listed = await this.instances();
    const plc = file ? this.owner(listed, file) : await this.plc(uri);
    if (!plc) return;
    const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "PLC Proof: profiling" },
      () => this.deps.bridge(["softplc", "profile", "--root", plc.folder, ...(file ? [file] : [])], () => {}));
    if (result.state === "not compiled") throw new Error(`not compiled: ${result.reason}`);
    this.profiled = result;
    const out = this.deps.output, percent = share => `${(share * 100).toFixed(1)}%`.padStart(6);
    out.appendLine(`PLC Proof profile of ${plc.name}: ${result.cycles} cycles` + (result.cycleMs ? `, average ${result.cycleMs.average.toFixed(2)} ms, ` +
      `longest ${result.cycleMs.longest.toFixed(2)} ms on this PC (compare the shares, not the times, with a CPU)` : ""));
    for (const problem of result.problems) out.appendLine(`  ${problem}`);
    out.appendLine("  own    with calls   calls  block");
    for (const b of result.blocks.slice(0, 15)) out.appendLine(`${percent(b.self)}  ${percent(b.total)}  ${String(b.calls).padStart(8)}  ${b.block}`);
    out.appendLine("     own     times  line");
    for (const l of result.lines.slice(0, 15)) out.appendLine(`  ${percent(l.self)}  ${String(l.count).padStart(8)}  ${l.file}:${l.line}`);
    out.appendLine("   reads    writes    values  variable");
    for (const m of result.memory.slice(0, 15)) out.appendLine([m.reads, m.writes, m.values].map(n => String(n).padStart(8)).join("  ") + `  ${m.name}`);
    for (const n of result.network) out.appendLine(`  TCP ID ${n.id}: sent ${n.sentBytes} bytes in ${n.sends} sends, received ${n.receivedBytes} bytes in ` +
      `${n.receives} of ${n.polls} TRCV calls, longest gap ${Math.round(n.longestGapMs)} ms, at most ${n.waitingBytes} bytes waiting, ${n.errors} errors`);
    this.heat();
    this.refresh();
    if (quiet) return result;
    out.show(true);
    if (result.state !== "RUN") vscode.window.showWarningMessage(`PLC Proof: STOP while profiling - ${result.reason}`);
    return result;
  }

  heat() {
    this.heats ||= [0.08, 0.2, 0.35, 0.55].map(alpha => vscode.window.createTextEditorDecorationType(
      { isWholeLine: true, backgroundColor: `rgba(240, 90, 30, ${alpha})`, overviewRulerColor: `rgba(240, 90, 30, ${alpha + 0.2})` }));
    const lines = this.profiled?.lines || [], most = lines[0]?.self || 1;
    for (const editor of vscode.window.visibleTextEditors) {
      const own = lines.filter(l => !l.ladder && String(l.file).toLowerCase() === editor.document.uri.fsPath.toLowerCase() && l.line <= editor.document.lineCount);
      const steps = this.heats.map(() => []);
      for (const l of own) {
        const text = `${(l.self * 100).toFixed(1)}%${l.count ? ` · ${l.count}×` : ""}`;  // a block's first line: what its call costs
        steps[Math.min(3, Math.floor(Math.sqrt(l.self / most) * 4))].push({ range: editor.document.lineAt(l.line - 1).range,
          renderOptions: { after: { contentText: `   ${text}`, color: new vscode.ThemeColor("editorCodeLens.foreground") } } });
      }
      this.heats.forEach((type, n) => editor.setDecorations(type, steps[n]));
    }
  }

  clearHeat() { this.profiled = undefined; if (this.heats) this.heat(); }

  // the PLC a test script is for: the only one, the one whose folder holds it, or that of tests/<PLC>/
  owner(listed, script) {
    return listed.length === 1 ? listed[0] : listed.find(p => projectFiles.inside(p.folder, script)) ||
      listed.find(p => projectFiles.inside(path.join(this.root(), "tests", p.name), script));
  }

  // one PLC of several: its check, then its tests
  async verifyPlc(wanted) {
    const plc = await this.plc(wanted);
    if (!plc) return;
    const checked = await this.check(plc.name);
    if (checked.state !== "RUN" || checked.problems.some(p => !p.startsWith("no program cycle"))) return { ok: false, plc: plc.name, check: checked };
    const listed = await this.instances(), scripts = (await this.tests()).filter(file => this.owner(listed, file)?.name === plc.name);
    const tests = scripts.length ? await this.test(scripts.map(file => vscode.Uri.file(file))) : undefined;
    return { ok: !tests || tests.scripts.every(s => s.passed), plc: plc.name, check: checked, tests };
  }

  // quiet: the caller says what came out
  async test(uri, quiet) {
    this.need();
    const at = Date.now();
    const listed = await this.instances();
    const scripts = Array.isArray(uri) ? uri.map(u => u.fsPath) : uri?.scripts || (fileOf(uri) ? [fileOf(uri).fsPath] : await this.tests());
    if (!scripts.length) throw new Error("no test scripts: put them under tests/ (.txt), or name them *_test.txt or *.plctest");
    for (const document of vscode.workspace.textDocuments)
      if (!quiet && document.isDirty && scripts.includes(document.uri.fsPath)) await document.save();
    // every script runs against the PLC whose folder holds it
    const groups = new Map();
    for (const script of scripts) {
      const plc = this.owner(listed, script);
      if (!plc) throw new Error(`${path.basename(script)} belongs to no PLC: put it into the folder of one, or into tests/<PLC>/ (${listed.map(p => p.name).join(", ")})`);
      groups.set(plc.folder, [...(groups.get(plc.folder) || []), script]);
    }
    const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "PLC Proof: running tests" },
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
      out.appendLine(`PLC Proof ${found.passed ? "passed" : "FAILED"}: ${found.script} (${ok}/${steps.length}` +
        (found.simulated_s !== undefined ? `, ${found.simulated_s.toFixed(2)} s simulated in ${found.wall_s} s` : "") + ")");
      const marks = [];
      for (const step of steps.filter(s => !s.ok)) {
        const text = step.error || `${step.text}: read ${JSON.stringify(step.read)}`;
        out.appendLine(`  line ${step.line}: ${step.error ? `${step.text}  ->  ` : ""}${text}`);
        marks.push(Object.assign(new vscode.Diagnostic(new vscode.Range(step.line - 1, 0, step.line - 1, 1000),
          `PLC Proof: ${text}`, vscode.DiagnosticSeverity.Error), { source: "PLC Proof" }));
      }
      if (found.error) {
        out.appendLine(`  ${found.error}`);
        marks.push(new vscode.Diagnostic(new vscode.Range(0, 0, 0, 1000), `PLC Proof: ${found.error}`, vscode.DiagnosticSeverity.Error));
      }
      this.problems.set(vscode.Uri.file(found.script), marks);
    }
    const reports = new Map();  // the same place may be reached by several scripts
    for (const r of result.scripts.flatMap(s => s.reports || [])) reports.set([r.file, r.line, r.kind, r.block].join("|"), r);
    if (reports.size) {
      const kept = [];
      this.problems.forEach((file, list) => { if (list.some(d => d.source === "PLC Proof" || !d.source)) kept.push([file, list]); });
      this.report([...reports.values()]);
      for (const [file, list] of kept) this.problems.set(file, [...(this.problems.get(file) || []), ...list]);
    }
    this.refresh();
    const total = result.scripts.length;
    const all = await this.tests(), held = all.map(file => this.results.get(file)).filter(Boolean);
    const good = held.filter(r => r.passed).length;
    if (held.length) this.deps.tested?.(good === held.length, held.length === all.length ? `${good}/${all.length} passed`
      : `${good}/${held.length} passed, ${all.length - held.length} not run`, at);
    if (quiet) return { ...result, passed, total, reports: reports.size };
    const say = passed === total ? vscode.window.showInformationMessage : vscode.window.showErrorMessage;
    say(`PLC Proof: ${passed}/${total} test script${total === 1 ? "" : "s"} passed (simulated time)` +
      (reports.size ? `; the sanitizer found ${reports.size}: see Problems` : ""), ...(passed === total && !reports.size ? [] : ["Show"])).then(pick => pick === "Show" && out.show(true));
    return result;
  }

  // powers the instance with what was downloaded to it, or takes it from STOP to RUN
  async start(wanted, save = true) {
    const plc = await this.plc(wanted);
    if (!plc) return;
    const run = this.runs.get(plc.name);
    if (run) return void run.child.stdin.write("start\n");
    if (!plc.loaded) {  // the first time: there is nothing in it yet
      await this.deploy(plc.name, true, save);
      await this.download(plc.name, true);
    }
    await this.power((await this.plc(plc.name)));
    return this.runs.get(plc.name);
  }

  // the port of a PLC's simulation: asked for, or given. It is kept in plc-project.json, without one in this workspace's settings
  async setPort(wanted, given) {
    const plc = await this.plc(wanted);
    if (!plc) return;
    const others = this.plcs.filter(p => p.name !== plc.name), running = this.runs.has(plc.name);
    const wrong = async port => {
      if (!/^\d+$/.test(String(port).trim()) || +port < 1024 || +port > 65535) return "a number from 1024 to 65535";
      const other = others.find(p => p.port === +port);
      if (other) return `${other.name} uses this port`;
      if (!(running && +port === plc.port) && !await portFree(+port)) return "another program uses this port";
    };
    let port = given;
    if (port === undefined) {
      let free = plc.port;
      while (free < 65535 && await wrong(free)) free++;
      port = await vscode.window.showInputBox({ title: `OPC UA port of the simulation of ${plc.name}`, value: String(free), validateInput: wrong, ignoreFocusOut: true,
        prompt: `${free === plc.port ? "" : `Port ${plc.port} is taken; ${free} is free. `}${running ? "The simulation restarts, and its values start afresh." : "On this computer only."}` });
      if (port === undefined) return;
    }
    const why = await wrong(port);
    if (why) throw new Error(`port ${port}: ${why}`);
    if (+port !== plc.port) {
      if (fs.existsSync(path.join(this.need(), "plc-project.json"))) await this.deps.bridge(["project", "--root", this.need(), "--plc", plc.name, "--port", String(+port)], () => {});
      else await vscode.workspace.getConfiguration("tiaScl").update("softplcPort", +port - this.plcs.indexOf(plc), vscode.ConfigurationTarget.Workspace);
      this.deps.moved?.();  // the monitors read the simulation there
    }
    if (running && +port !== plc.port) await this.restart(plc.name);
    else if (wanted?.start && !running) await this.start(plc.name);
    this.refresh();
    return { plc: plc.name, port: +port };
  }

  async power(plc) {
    if (!await portFree(plc.port)) throw new Error(portTaken(plc.name, plc.port));
    const child = this.deps.start(["softplc", "serve", "--root", plc.path, "--port", String(plc.port), "--control",
      ...(vscode.workspace.getConfiguration("tiaScl").get("softplcSanitizer") === false ? [] : ["--sanitize"])]);
    const run = { child, state: "starting", reason: "", endpoint: "", port: plc.port };
    this.runs.set(plc.name, run);
    this.refresh();
    const out = this.deps.output;
    const line = text => {
      if (text.startsWith("REPORT ")) {
        const report = JSON.parse(text.slice(7));
        out.appendLine(`${plc.name}: ${report.severity}: ${report.block} line ${report.line}: ${report.message}`);
        return this.live(plc, report);
      }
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
      if (code) {
        const why = /address already in use|\b10048\b/i.test(run.reason) ? portTaken(plc.name, plc.port) : run.reason || `it ended (${code}); the log says more`;
        offer(`PLC Proof ${plc.name}: ${failures.short(why)}`, failures.explain(why).fixes);
        failures.note("softplcStart", why, { title: `Simulation of ${plc.name}: ended` });
      }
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
  async restart(wanted, save = true) {
    const plc = await this.plc(wanted);
    if (!plc) return;
    if (!plc.loaded) return this.start(plc.name, save);
    const was = this.runs.get(plc.name);
    if (was) await new Promise(done => { was.child.once?.("exit", done); this.shutdown(plc.name); setTimeout(done, 3000); });
    await this.power(plc);
    return this.runs.get(plc.name);
  }

  async off(wanted) {
    const plc = await this.plc(wanted);
    if (plc) this.shutdown(plc.name);
    this.refresh();
  }

  async deploy(wanted, quiet, save = true) {
    const plc = await this.plc(wanted);
    if (!plc) return;
    if (save) await vscode.workspace.saveAll(false);
    const done = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: `PLC Proof: deploying ${plc.name}` },
      () => this.deps.bridge(["softplc", "deploy", "--root", this.need(), "--plc", plc.name], () => {}));
    this.deps.output.appendLine(`PLC Proof ${plc.name}: deployed ${done.files} files (${done.hash})`);
    this.refresh();
    if (!quiet) vscode.window.showInformationMessage(`PLC Proof: ${plc.name} compiled and deployed. Download to run it.`, "Download")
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
    this.deps.output.appendLine(`PLC Proof ${plc.name}: downloaded ${done.hash}`);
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

// an error, with what helps as its buttons
const offer = (text, fixes) => vscode.window.showErrorMessage(text, ...fixes.map(f => f.label)).then(pick => {
  const fix = fixes.find(f => f.label === pick);
  if (fix) vscode.commands.executeCommand(fix.command, ...(fix.args || []));
});

function register(context, deps) {
  const soft = new SoftPlc(deps);
  const command = (name, run) => context.subscriptions.push(failures.command(name, async (...args) => {
    try { return await run(...args); } catch (error) {
      deps.output.appendLine(error.message);
      const { text, fixes } = failures.explain(error.message), elsewhere = /declared twice|no blocks found/.test(error.message);  // the wrong folder
      offer(`PLC Proof: ${text}`, elsewhere ? [{ label: "Choose folder…", command: "tiaScl.setFolder" }] : fixes);
      return { failed: error.message };
    }
  }));
  command("tiaScl.softplcFolder", () => vscode.commands.executeCommand("tiaScl.setFolder"));
  command("tiaScl.softplcCheck", () => soft.check());
  command("tiaScl.plcVerify", node => soft.verifyPlc(node));
  command("tiaScl.softplcTest", uri => soft.test(uri));
  command("tiaScl.editTest", node => vscode.window.showTextDocument(fileOf(node)));
  command("tiaScl.softplcPort", (node, port) => soft.setPort(node, port));
  command("tiaScl.softplcProfile", uri => soft.profile(uri));
  command("tiaScl.softplcProfileClear", () => soft.clearHeat());
  for (const [name, method] of [["Start", "start"], ["Stop", "stop"], ["Restart", "restart"], ["Off", "off"],
    ["Deploy", "deploy"], ["Download", "download"], ["Update", "update"]])
    command(`tiaScl.softplc${name}`, wanted => soft[method](wanted));
  context.subscriptions.push(soft, vscode.workspace.onDidCreateFiles(() => soft.refresh()),
    vscode.workspace.onDidSaveTextDocument(() => soft.refresh()),  // "files changed"
    vscode.workspace.onDidDeleteFiles(() => soft.refresh()),
    vscode.window.onDidChangeVisibleTextEditors(() => soft.profiled && soft.heat()),
    vscode.workspace.onDidChangeTextDocument(({ document, contentChanges }) => {  // its lines have moved
      if (soft.profiled && contentChanges.length && soft.profiled.lines.some(l => l.file === document.uri.fsPath)) soft.clearHeat();
    }));
  return soft;
}

module.exports = { register, SoftPlc, isLadder };
