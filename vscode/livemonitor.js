// Monitoring in the editor, as TIA's: the values of the variables beside each line of an SCL source, and power
// flow in the ladder view. What to watch comes from the language server (sclang/online.py), the values from the
// Monitor's helper (python/plc_watch.py) and its data source. It only reads.
"use strict";
const vscode = require("vscode");
const readline = require("readline");
const types = require("./media/monitor-types");

// a condition's tree with these values: true, false, a number, or null when something is not known
function evaluate(tree, values) {
  const [op, a, b] = tree;
  if (op === "LIT") return a;
  if (op === "VAR") return a in values ? values[a] : null;
  const x = evaluate(a, values);
  if (op === "NOT") return x === null ? null : typeof x === "number" ? null : !x;
  if (op === "NEG") return x === null ? null : -x;
  const y = evaluate(b, values);
  if (op === "AND") return x === false || y === false ? false : x === null || y === null ? null : x && y;
  if (op === "OR") return x === true || y === true ? true : x === null || y === null ? null : x || y;
  if (x === null || y === null) return null;
  switch (op) {
    case "XOR": return !!x !== !!y;
    case "=": return x === y;
    case "<>": return x !== y;
    case "<": return x < y;
    case ">": return x > y;
    case "<=": return x <= y;
    case ">=": return x >= y;
    case "+": return x + y;
    case "-": return x - y;
    case "*": return x * y;
    case "/": return y ? x / y : null;
    case "MOD": return y ? x % y : null;
    default: return null;
  }
}

// {line number from 1: text} of an SCL source's plan with these values
function lineTexts(plan, values) {
  const lines = {};
  for (const item of plan.items) {
    const value = item.name in values ? types.show(values[item.name], "Auto", item.type) : "?";
    (lines[item.line] ||= []).push(`${item.text} = ${value}`);
  }
  for (const condition of plan.conditions) {
    const result = evaluate(condition.tree, values);
    if (result !== null) (lines[condition.line] ||= []).unshift(`▶ ${result ? "TRUE" : "FALSE"}`);
  }
  return Object.fromEntries(Object.entries(lines).map(([line, parts]) => [line, parts.join("    ")]));
}

// deps: {start(args) -> child, request(method, params) -> the language server's answer, url() -> data source,
//        url(uri) -> the data source for that file (a promise), memory: the workspace's state, output}
function register(context, deps) {
  const watched = new Map();  // file -> {uri, kind: "scl"|"ladder", plan, names, update}
  let child, values = {}, why = "", source = "";
  // one data source at a time: a file of another PLC ends what was watched, or it would show that PLC's values
  async function sourceFor(uri) {
    const url = await deps.url(uri);
    if (watched.size && url !== source) stop();
    source = url;
  }
  const colour = vscode.window.createTextEditorDecorationType({});
  const status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 50);
  status.command = "tiaScl.stopOnline";
  context.subscriptions.push(colour, status, { dispose: () => stop() });

  function showStatus() {
    if (!watched.size) return status.hide();
    status.text = why ? `$(debug-disconnect) Monitor: ${why.slice(0, 80)}` : `$(eye) Monitoring ${source}`;
    status.tooltip = `${why || "values at the end of a cycle, from the Monitor's data source"}\nClick to stop monitoring`;
    status.backgroundColor = why ? new vscode.ThemeColor("statusBarItem.warningBackground") : undefined;
    status.show();
  }

  function paintEditor(editor) {
    const entry = watched.get(editor.document.uri.fsPath);
    if (!entry || entry.kind !== "scl") return editor.setDecorations(colour, []);
    const texts = why ? {} : lineTexts(entry.plan, values);
    const widths = Object.keys(texts).map(n => n <= editor.document.lineCount ? editor.document.lineAt(n - 1).text.length : 0);
    const column = Math.min(100, Math.max(40, ...widths) + 3);
    editor.setDecorations(colour, Object.entries(texts).filter(([n]) => n <= editor.document.lineCount).map(([n, text]) => {
      const line = editor.document.lineAt(n - 1), off = text.startsWith("▶ FALSE");
      return { range: new vscode.Range(line.range.end, line.range.end), renderOptions: { after: {
        contentText: ` ${text} `, margin: `0 0 0 ${Math.max(2, column - line.text.length)}ch`, color: "#1f1f1f",
        backgroundColor: text.startsWith("▶ TRUE") ? "#c8f0c8" : off ? "#cfdcf5" : "#ffd27f" } } };
    }));
  }

  function paint() {
    vscode.window.visibleTextEditors.forEach(paintEditor);
    for (const entry of watched.values()) entry.update?.(why ? null : values);
    showStatus();
  }

  function send() {
    const names = [...new Set([...watched.values()].flatMap(e => e.names))];
    child?.stdin.write(JSON.stringify({ watch: names }) + "\n");
  }

  function stopHelper() {
    const old = child;
    child = undefined;
    if (old) { try { old.stdin.end(); old.kill(); } catch { } }
  }

  function startHelper() {
    if (child) return send();
    why = "connecting…";
    const run = child = deps.start(["watch", "--source", source]);
    readline.createInterface({ input: run.stdout }).on("line", line => {
      if (child !== run) return;
      let said;
      try { said = JSON.parse(line); } catch { return deps.output.appendLine(line); }
      if (said.error) why = said.error;
      else if (said.values) { values = said.values; why = ""; }
      else return;
      paint();
    });
    run.stderr.on("data", data => deps.output.append(String(data)));
    run.on("error", error => { why = error.message; paint(); });
    run.on("exit", code => { if (child === run && code) { why = `the helper ended (${code}): see the TIA SCL output`; paint(); } });
    run.stdin.on("error", () => { });
    send();
  }

  function remove(file) {
    const entry = watched.get(file);
    if (!watched.delete(file)) return;
    entry.update?.(undefined);
    if (!watched.size) { stopHelper(); values = {}; why = ""; } else send();
    paint();
  }
  const stop = () => [...watched.keys()].forEach(remove);

  // asks the server what to watch in the file; for a block with several instances, which one
  async function planFor(uri, ask) {
    const key = `onlineInstance:${uri.fsPath}`;
    let plan = await deps.request("sclang/monitor", { textDocument: { uri: uri.toString() }, instance: deps.memory.get(key) });
    if (!plan) return null;
    if (ask && plan.instances.length > 1) {
      const chosen = await vscode.window.showQuickPick(plan.instances, { title: "Monitor which instance?" });
      if (!chosen) return null;
      await deps.memory.update(key, chosen);
      plan = await deps.request("sclang/monitor", { textDocument: { uri: uri.toString() }, instance: chosen });
    }
    return plan;
  }

  async function toggle(uri) {
    const file = uri.fsPath;
    if (watched.has(file)) return remove(file);
    const plan = await planFor(uri, true);
    if (!plan) return;
    if (!plan.items.length && !plan.conditions.length)
      return vscode.window.showInformationMessage("Monitor: nothing here has a value in the PLC to show (temporary variables, or a function block with no instance).");
    await sourceFor(uri);
    watched.set(file, { uri, kind: "scl", plan, names: names(plan) });
    startHelper();
    paint();
  }
  const names = plan => [...new Set([...plan.items.map(i => i.name)])];

  // the ladder view's side: names(plan) -> what it reads, update(values | null: no values | undefined: off)
  async function ladder(uri, wanted, update) {
    const plan = await planFor(uri, true);
    if (!plan) return null;
    await sourceFor(uri);
    watched.set(uri.fsPath, { uri, kind: "ladder", plan, names: wanted(plan), update });
    startHelper();
    paint();
    return plan;
  }

  let timer;
  context.subscriptions.push(
    vscode.window.onDidChangeVisibleTextEditors(() => vscode.window.visibleTextEditors.forEach(paintEditor)),
    vscode.workspace.onDidChangeTextDocument(event => {
      const entry = watched.get(event.document.uri.fsPath);
      if (!entry || entry.kind !== "scl" || !event.contentChanges.length) return;
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const plan = await planFor(entry.uri, false);
        if (!plan || watched.get(entry.uri.fsPath) !== entry) return;
        entry.plan = plan;
        entry.names = names(plan);
        send();
        paint();
      }, 500);
    }),
    vscode.commands.registerCommand("tiaScl.toggleOnline", async uri => {
      const target = uri instanceof vscode.Uri ? uri : vscode.window.activeTextEditor?.document.uri;
      if (target) await toggle(target);
    }),
    vscode.commands.registerCommand("tiaScl.stopOnline", stop));

  return { toggle, ladder, remove, has: file => watched.has(file), stop, restart: () => { if (child) { stopHelper(); startHelper(); } } };
}

module.exports = { register, evaluate, lineTexts };
