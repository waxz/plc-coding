// Monitoring in the editor, as TIA's: the values of the variables beside each line of an SCL source, and power
// flow in the ladder view. What to watch comes from the language server (sclang/online.py), the values from the
// Monitor's helper (python/plc_watch.py). Whose values: those of the PLC the file belongs to, from its simulation or,
// at the address the project file gives it, from the PLC through the bridge. That PLC's Monitor page shares the choice. It only reads.
"use strict";
const vscode = require("vscode");
const { endpoint } = require("./media/monitor-types");
const failures = require("./failures");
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

// Where a file's values come from: its PLC (by its subfolder, plc-project.json) and, for each PLC, the simulation or the bridge.
// deps: {memory, plcOf(file) -> {name, folder, address} | undefined, plcs() -> all of them, target() -> the online target,
//        simulation(file) -> url, bridgeUrl() -> url or "", askAddress(name) -> address}
class Sources {
  constructor(deps) { this.deps = deps; this.heard = new Set(); }
  // fn(PLC's name) after its choice changed, fn() when any address may have
  onChange(fn) { this.heard.add(fn); return { dispose: () => this.heard.delete(fn) }; }
  changed(name) { for (const fn of [...this.heard]) fn(name); }
  chosen(plc) { return (this.deps.memory.get("editorSource") || {})[plc?.name || ""]; }
  async choose(plc, kind) {
    const was = this.chosen(plc) || "simulation";
    await this.deps.memory.update("editorSource", { ...this.deps.memory.get("editorSource"), [plc?.name || ""]: kind });
    if (was !== kind) this.changed(plc?.name || "");
  }
  // the address that is read directly, without the bridge; "": this PLC's simulation
  direct(plc) { return (this.deps.memory.get("directAddress") || {})[plc?.name || ""] || ""; }
  // Direct IP with what was typed or picked: the simulation's own address, or nothing, is the simulation
  async useDirect(plc, typed) {
    const { text, url, error } = endpoint(typed), simulation = endpoint((await this.current(plc, "simulation")).url).url;
    if (error && String(typed || "").trim()) throw new Error(error);
    const address = error || url === simulation ? "" : text, was = this.direct(plc), kind = address ? "direct" : "simulation";
    await this.deps.memory.update("directAddress", { ...this.deps.memory.get("directAddress"), [plc?.name || ""]: address });
    if ((this.chosen(plc) || "simulation") !== kind) await this.choose(plc, kind); else if (was !== address) this.changed(plc?.name || "");
  }
  // one PLC without an address of its own: the online target chosen in the side bar
  address(plc) {
    const now = this.deps.plcs().find(p => p.name === plc?.name) || plc;  // the project file may say another one since
    return now?.address || (this.deps.plcs().length < 2 ? this.deps.target() : "") || "";
  }
  // what the ladder view and the status bar show, without asking: {plc, address, kind, bridge: is one set}
  // kind: "simulation" and "direct" are both Direct IP; "bridge" is Over Bridge
  about(file, plc = this.deps.plcOf(file)) {
    const bridge = !!this.deps.bridgeUrl(), chosen = this.chosen(plc) || "simulation", kind = chosen === "bridge" && !bridge ? "direct" : chosen;
    return { plc: plc?.name || "", address: chosen === "direct" ? this.direct(plc) : this.address(plc), kind, bridge };
  }
  // {plc, kind, url, label} as chosen, without asking; undefined: through the bridge, and no address is known
  async current(plc, kind = this.chosen(plc) || "simulation") {
    const name = plc?.name ? `${plc.name} ` : "";
    if (kind === "simulation") return { plc, kind, url: await this.deps.simulation(plc && require("path").join(plc.folder, "x")), label: `${name}simulation` };
    if (kind === "direct" && this.direct(plc)) {
      const { url } = endpoint(this.direct(plc));
      return { plc, kind, url, label: `${name}${this.direct(plc)} directly` };
    }
    const address = this.address(plc), bridge = this.deps.bridgeUrl();
    return address ? { plc, kind, url: bridge ? `bridge:${address}` : `opc.tcp://${address}:4840`, label: `${name}${address} ${bridge ? "through the bridge" : "directly"}` } : undefined;
  }
  // for a list to pick from
  offers(plc) {
    const address = this.address(plc), direct = this.direct(plc);
    return [{ label: "Direct IP", description: "the simulation on this machine", kind: "simulation" },
      ...(direct ? [{ label: "Direct IP", description: `${direct}, read from this machine`, kind: "direct" }] : []),
      ...(this.deps.bridgeUrl() ? [{ label: "Over Bridge", description: `${address || "asks for the address"}: the PLC or PLCSIM at the TIA PC`, kind: "bridge" }]
        : address && address !== direct ? [{ label: "Direct IP", description: `${address}, the PLC's address`, kind: "bridge" }] : [])];
  }
  // the same for a file; asks for what is not known (once for each PLC), undefined when that is cancelled
  async resolve(file, wanted, plc = this.deps.plcOf(file)) {
    if (!plc && this.deps.plcs().length > 1) {  // a shared library's file
      plc = (await vscode.window.showQuickPick(this.deps.plcs().map(p => ({ label: p.name, description: p.address, plc: p })),
        { title: "Several PLCs share this file. Monitor it in which one?" }))?.plc;
      if (!plc) return;
    }
    const name = plc?.name || "the PLC";
    let kind = wanted === "direct" && !this.direct(plc) ? "simulation" : wanted || this.chosen(plc);  // the button Direct IP
    if (!kind && this.address(plc)) {
      kind = (await vscode.window.showQuickPick(this.offers(plc),
        { title: `Monitor ${name} from`, placeHolder: "Remembered for this PLC; the status bar changes it" }))?.kind;
      if (!kind) return;
    }
    if (kind === "bridge" && !this.address(plc) && !(plc && await this.deps.askAddress(plc.name))) {
      if (!plc) vscode.window.showWarningMessage("Monitor: no PLC address yet. Type it on the Monitor page, or set up the project file (Project stage).");
      return;
    }
    if (kind) await this.choose(plc, kind);
    return this.current(plc, kind);
  }
}

// deps: {start(args) -> child, request(method, params) -> the language server's answer, memory: the workspace's state,
//        output, sources: a Sources}
// Ends a helper. When its input closes it leaves by itself and ends its session with the PLC, which has only a few;
// killed at once, the session would stay open there.
function leave(helper) {
  if (!helper) return;
  try { helper.stdin.end(); } catch { }
  const late = setTimeout(() => { try { helper.kill(); } catch { } }, 6000);
  helper.on("exit", () => clearTimeout(late));
}

function register(context, deps) {
  const watched = new Map();  // file -> {uri, kind: "scl"|"ladder", plan, names, update, link}
  const links = new Map();  // key -> {url, label, kind, child, values, why}: files of several PLCs are watched side by side
  const keyOf = source => `${source.url} ${source.plc?.name || ""}`;
  const link = source => {
    const key = keyOf(source);
    if (!links.has(key)) links.set(key, { ...source, values: {}, why: "" });
    return links.get(key);
  };
  const of = one => [...watched.values()].filter(e => e.link === one);
  let last;  // the file monitoring was last turned on for
  const colour = vscode.window.createTextEditorDecorationType({});
  const status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 50);
  status.command = "tiaScl.monitorSource";
  context.subscriptions.push(colour, status, { dispose: () => stop() });

  // the file a click on the status bar is about: the one in front, else the last one
  function current() {
    const front = vscode.window.activeTextEditor?.document.uri.fsPath;
    return watched.get(front) || watched.get(last) || [...watched.values()][0];
  }
  function showStatus() {
    const entry = current();
    if (!entry) return status.hide();
    const { why, label } = entry.link;
    status.text = why ? `$(debug-disconnect) ${label}: ${why.slice(0, 80)}` : `$(eye) Monitoring ${label}`;
    status.tooltip = `${why || "values at the end of a cycle, read only"}\n${require("path").basename(entry.uri.fsPath)}\nClick: simulation or bridge, or stop`;
    status.backgroundColor = why ? new vscode.ThemeColor("statusBarItem.warningBackground") : undefined;
    status.show();
  }

  function paintEditor(editor) {
    const entry = watched.get(editor.document.uri.fsPath);
    if (!entry || entry.kind !== "scl") return editor.setDecorations(colour, []);
    const texts = entry.link.why ? {} : lineTexts(entry.plan, entry.link.values);
    const column = 20;  // right behind the text, so that they are seen in a narrow editor too
    editor.setDecorations(colour, Object.entries(texts).filter(([n]) => n <= editor.document.lineCount).map(([n, text]) => {
      const line = editor.document.lineAt(n - 1), off = text.startsWith("▶ FALSE");
      return { range: new vscode.Range(line.range.end, line.range.end), renderOptions: { after: {
        contentText: ` ${text} `, margin: `0 0 0 ${Math.max(2, column - line.text.length)}ch`, color: "#1f1f1f",
        backgroundColor: text.startsWith("▶ TRUE") ? "#c8f0c8" : off ? "#cfdcf5" : "#ffd27f" } } };
    }));
  }

  function paint() {
    vscode.window.visibleTextEditors.forEach(paintEditor);
    for (const entry of watched.values()) entry.update?.(entry.link.why ? null : entry.link.values, entry.link);
    showStatus();
  }

  function send(one) {
    const names = [...new Set(of(one).flatMap(e => e.names))];
    one.child?.stdin.write(JSON.stringify({ watch: names }) + "\n");
  }

  function startHelper(one) {
    if (one.child) return send(one);
    one.why = "connecting…";
    const run = one.child = deps.start(["watch", "--source", one.url]);
    readline.createInterface({ input: run.stdout }).on("line", line => {
      if (one.child !== run) return;
      let said;
      try { said = JSON.parse(line); } catch { return deps.output.appendLine(line); }
      if (said.error) one.why = said.error;
      else if (said.values) { one.values = said.values; one.why = ""; }
      else return;
      paint();
    });
    run.stderr.on("data", data => deps.output.append(String(data)));
    run.on("error", error => { one.why = error.message; paint(); });
    run.on("exit", code => { if (one.child === run && code) { one.why = `the helper ended (${code}): see the PLC Proof output`; paint(); } });
    run.stdin.on("error", () => { });
    send(one);
  }

  // a source nobody watches any more is closed
  function release(one) {
    if (of(one).length) return send(one);
    const old = one.child;
    one.child = undefined;
    links.delete(keyOf(one));
    leave(old);
  }

  function remove(file) {
    const entry = watched.get(file);
    if (!watched.delete(file)) return;
    release(entry.link);
    entry.update?.(undefined);
    paint();
  }
  function add(entry, source) {
    entry.link = link(source);
    watched.set(last = entry.uri.fsPath, entry);
    startHelper(entry.link);
    paint();
  }

  // what is watched moves to the source its PLC has now
  async function follow() {
    for (const old of [...links.values()]) {
      const source = await deps.sources.current(old.plc);
      if (!source || keyOf(source) === keyOf(old) || !of(old).length) continue;
      const next = link(source);
      for (const moved of of(old)) moved.link = next;
      release(old);
      startHelper(next);
    }
    paint();
  }
  context.subscriptions.push(deps.sources.onChange(follow));
  // "simulation", "direct" or "bridge", for the file's PLC and every view of it
  const setSource = (uri, kind) => deps.sources.resolve(uri.fsPath, kind, watched.get(uri.fsPath)?.link.plc);

  async function chooseSource() {
    const entry = current();
    if (!entry) return;
    const { plc } = deps.sources.about(entry.uri.fsPath, entry.link.plc);
    const picked = await vscode.window.showQuickPick([
      ...deps.sources.offers(entry.link.plc).map(o => ({ ...o, label: `${entry.link.kind === o.kind ? "$(check) " : ""}${o.label}` })),
      { label: "$(debug-stop) Stop monitoring" }], { title: `Monitor ${plc || "the PLC"} from` });
    if (!picked) return;
    return picked.kind ? setSource(entry.uri, picked.kind) : stop();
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
    const source = await deps.sources.resolve(file);
    if (source) add({ uri, kind: "scl", plan, names: names(plan) }, source);
  }
  const names = plan => [...new Set([...plan.items.map(i => i.name)])];

  // the ladder view's side: names(plan) -> what it reads, update(values | null: no values | undefined: off, link)
  async function ladder(uri, wanted, update) {
    const plan = await planFor(uri, true);
    if (!plan) return null;
    const source = await deps.sources.resolve(uri.fsPath);
    if (!source) return null;
    add({ uri, kind: "ladder", plan, names: wanted(plan), update }, source);
    return plan;
  }

  context.subscriptions.push(
    vscode.window.onDidChangeActiveTextEditor(showStatus),
    vscode.window.onDidChangeVisibleTextEditors(() => vscode.window.visibleTextEditors.forEach(paintEditor)),
    vscode.window.tabGroups.onDidChangeTabs(({ closed }) => {  // a file no tab shows any more is not read any more
      const shown = new Set(vscode.window.tabGroups.all.flatMap(g => g.tabs).flatMap(t => [t.input?.uri, t.input?.modified]).map(u => u?.fsPath));
      if (closed.length) for (const [file, entry] of [...watched]) if (entry.kind === "scl" && !shown.has(file)) remove(file);
    }),
    // this file or what it uses changed: other values to read, on other lines
    require("./sources").onChange(async () => {
      for (const entry of [...watched.values()].filter(e => e.kind === "scl")) {
        const plan = await planFor(entry.uri, false);
        if (!plan || watched.get(entry.uri.fsPath) !== entry) continue;
        entry.plan = plan;
        entry.names = names(plan);
        send(entry.link);
        paint();
      }
    }),
    failures.command("tiaScl.toggleOnline", async uri => {
      const target = uri instanceof vscode.Uri ? uri : vscode.window.activeTextEditor?.document.uri;
      if (target) await toggle(target);
    }),
    failures.command("tiaScl.monitorSource", chooseSource),
    failures.command("tiaScl.stopOnline", stop));

  return { toggle, ladder, remove, setSource, about: file => deps.sources.about(file, watched.get(file)?.link.plc), onChange: fn => deps.sources.onChange(fn), has: file => watched.has(file), stop };
}

module.exports = { register, evaluate, lineTexts, Sources, leave };
