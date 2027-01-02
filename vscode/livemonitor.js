// Monitoring in the editor, as TIA's: the values of the variables beside each line of an SCL source, and power
// flow in the ladder view. What to watch comes from the language server (sclang/online.py), the values from the
// Monitor's helper (python/plc_watch.py). Whose values: those of the PLC the file belongs to, from its simulation or,
// at the address the project file gives it, from the PLC through the bridge. A PLC is read over OPC UA or S7. That PLC's Monitor
// page shares the choice. It only reads.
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

// a value as it is shown; a CPU's server gives a character as its number, the simulation's as text
function shown(item, values) {
  if (!(item.name in values)) return "?";
  const value = values[item.name];
  return types.show(/^W?Char$/i.test(item.type) && typeof value === "number" ? String.fromCharCode(value) : value, "Auto", item.type);
}

// why there is no value, in a few words for the end of a line; the status bar has the whole reason
function missing(error, name = "PLC") {
  if (!error) return "?";
  if (/^no S7 address/.test(error)) return /optimized/.test(error) ? "not over S7 (optimized block)" : /deploy it/.test(error) ? "not over S7 (deploy it first)" : "not over S7";
  return /BadNodeIdUnknown|is not in the PLC/.test(error) ? `not in the ${name}` : "?";
}

const DIFFERS = " ≠ ";
// the names whose value is another one in the other source, of those that both have
const differing = (plan, values, other) => [...new Set(plan.items.filter(i => i.name in values && i.name in other && shown(i, values) !== shown(i, other)).map(i => i.name))];

// {line number from 1: text} of an SCL source's plan with these values. second: {values, name} of another source:
// what differs there is written behind it, "#n = 5 ≠ PLC 7"
// errors: {name: why it has no value}, first: what the source is called
function lineTexts(plan, values, second, errors = {}, first = "PLC") {
  const lines = {}, apart = second ? new Set(differing(plan, values, second.values)) : new Set();
  for (const item of plan.items) {
    const beside = apart.has(item.name) ? `${DIFFERS}${second.name} ${shown(item, second.values)}` : "";
    (lines[item.line] ||= []).push(item.name in values || !errors[item.name] ? `${item.text} = ${shown(item, values)}${beside}` : `${item.text}: ${missing(errors[item.name], first)}`);
  }
  for (const condition of plan.conditions) {
    const result = evaluate(condition.tree, values), there = second ? evaluate(condition.tree, second.values) : null;
    const word = met => met ? "TRUE" : "FALSE", beside = result !== null && there !== null && !!result !== !!there ? `${DIFFERS}${second.name} ${word(there)}` : "";
    if (result !== null) (lines[condition.line] ||= []).unshift(`▶ ${word(result)}${beside}`);
  }
  return Object.fromEntries(Object.entries(lines).map(([line, parts]) => [line, parts.join("    ")]));
}

// Where a file's values come from: its PLC (by its subfolder, plc-project.json) and, for each PLC, the simulation or the bridge.
// deps: {memory, plcOf(file) -> {name, folder, address} | undefined, plcs() -> all of them, target() -> the online target,
//        root() -> the workspace's folder, simulation(file) -> url, bridgeUrl() -> url or "", askAddress(name) -> address,
//        bridgeState() -> what the bridge said last: {role, opcua_auto, s7_auto}}
const FREE_HOURS = 8;  // as at the bridge (AUTO_HOURS)
class Sources {
  constructor(deps) { this.deps = deps; this.heard = new Set(); this.freed = new Map(); }
  // fn(PLC's name) after its choice changed, fn() when any address may have
  onChange(fn) { this.heard.add(fn); return { dispose: () => this.heard.delete(fn) }; }
  changed(name) { for (const fn of [...this.heard]) fn(name); }
  chosen(plc) { return (this.deps.memory.get("editorSource") || {})[plc?.name || ""]; }
  async choose(plc, kind) {
    const was = this.chosen(plc) || "simulation";
    await this.deps.memory.update("editorSource", { ...this.deps.memory.get("editorSource"), [plc?.name || ""]: kind });
    if (was !== kind) this.changed(plc?.name || "");
  }
  // how a PLC is read, directly or through the bridge: "opcua" or "s7"; the simulation always over OPC UA
  protocol(plc) { return (this.deps.memory.get("sourceProtocol") || {})[plc?.name || ""] === "s7" ? "s7" : "opcua"; }
  async useProtocol(plc, protocol) {
    if (!["s7", "opcua"].includes(protocol) || this.protocol(plc) === protocol) return;
    await this.deps.memory.update("sourceProtocol", { ...this.deps.memory.get("sourceProtocol"), [plc?.name || ""]: protocol });
    this.changed(plc?.name || "");
  }
  // Who lets a value through to the PLC: {way: "bridge" | "direct", protocol, free}; undefined where there is nothing to
  // lock (the simulation) or to write (an OPC UA server read directly, a viewer, a bridge from before S7's lock).
  // Locked, a person confirms each write; free, nobody does, for 8 hours. Direct: kept in this window only, by address.
  lock(plc, kind = this.chosen(plc) || "simulation") {
    const protocol = this.protocol(plc), state = this.deps.bridgeState?.(), auto = state?.[`${protocol}_auto`];
    if (kind === "simulation") return;
    if (kind === "bridge" && this.deps.bridgeUrl())
      return auto === undefined || !["engineer", "commissioner"].includes(state.role) ? undefined : { way: "bridge", protocol, free: auto };
    const address = kind === "direct" ? this.direct(plc) : this.address(plc);
    return protocol === "s7" && address ? { way: "direct", protocol, address, free: (this.freed.get(address) || 0) > Date.now() } : undefined;
  }
  freeDirect(address, on) {
    clearTimeout(this.ends?.get(address));
    if (on) {
      this.freed.set(address, Date.now() + FREE_HOURS * 3600000);
      const end = setTimeout(() => this.changed(), FREE_HOURS * 3600000 + 100);  // the pages show it locked again
      end.unref?.();
      (this.ends ||= new Map()).set(address, end);
    } else this.freed.delete(address);
    this.changed();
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
  // what the ladder view and the status bar show, without asking: {plc, address, kind, bridge: is one set, protocol}
  // kind: "simulation" and "direct" are both Direct IP; "bridge" is Over Bridge
  about(file, plc = this.deps.plcOf(file)) {
    const bridge = !!this.deps.bridgeUrl(), chosen = this.chosen(plc) || "simulation", kind = chosen === "bridge" && !bridge ? "direct" : chosen;
    return { plc: plc?.name || "", address: chosen === "direct" ? this.direct(plc) : this.address(plc), kind, bridge,
      protocol: chosen === "simulation" ? "opcua" : this.protocol(plc), lock: this.lock(plc, chosen) };
  }
  // {plc, kind, url, label, folder: where S7 takes the addresses from} as chosen, without asking; undefined: through the bridge, and no address is known
  async current(plc, kind = this.chosen(plc) || "simulation") {
    const name = plc?.name ? `${plc.name} ` : "", s7 = this.protocol(plc) === "s7";
    const how = s7 ? " over S7" : "", folder = s7 ? plc?.folder || this.deps.root?.() : undefined;
    if (kind === "simulation") return { plc, kind, url: await this.deps.simulation(plc && require("path").join(plc.folder, "x")), label: `${name}simulation` };
    if (kind === "direct" && this.direct(plc)) {
      const { url } = (s7 ? types.s7 : endpoint)(this.direct(plc));
      return { plc, kind, url, folder, label: `${name}${this.direct(plc)} directly${how}` };
    }
    const address = this.address(plc), bridge = this.deps.bridgeUrl();
    const url = bridge ? `bridge${s7 ? "+s7" : ""}:${address}` : s7 ? types.s7(address).url : `opc.tcp://${address}:4840`;
    return address ? { plc, kind, url, folder, label: `${name}${address} ${bridge ? "through the bridge" : "directly"}${how}` } : undefined;
  }
  // the simulation and the PLC beside each other: the one that is not chosen, or undefined when this PLC has no address
  comparing(plc) { return !!(this.deps.memory.get("compareSources") || {})[plc?.name || ""]; }
  async compare(plc, on) {
    if (this.comparing(plc) === on) return;
    await this.deps.memory.update("compareSources", { ...this.deps.memory.get("compareSources"), [plc?.name || ""]: on });
    this.changed(plc?.name || "");
  }
  async second(plc) {
    const first = await this.current(plc);
    const found = await this.current(plc, first && first.kind !== "simulation" ? "simulation" : this.address(plc) ? "bridge" : this.direct(plc) ? "direct" : "simulation");
    return found && found.url !== first?.url ? found : undefined;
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
//        here(file) -> whether the file is the work folder's; of another project's it asks, and may switch to that one,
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
  const watched = new Map();  // file -> {uri, kind: "scl"|"ladder", plan, names, update, link, other: the source beside it}
  const links = new Map();  // key -> {url, label, kind, child, values, why}: files of several PLCs are watched side by side
  const keyOf = source => `${source.url} ${source.plc?.name || ""}`;
  const link = source => {
    const key = keyOf(source);
    if (!links.has(key)) links.set(key, { ...source, values: {}, errors: {}, why: "" });
    return links.get(key);
  };
  const of = one => [...watched.values()].filter(e => e.link === one || e.other === one);
  const nameOf = one => one.kind === "simulation" ? "simulation" : "PLC";
  const both = entry => entry.kind === "scl" && entry.other && !entry.link.why && !entry.other.why;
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
    const second = entry.kind === "scl" ? entry.other : undefined, silent = entry.link.why ? entry.link : second?.why ? second : entry.link;
    const { why, label } = silent, apart = both(entry) ? differing(entry.plan, entry.link.values, second.values) : [];
    // over S7 some names have no address: their lines show "?", and this says how many and why
    const gone = !why && /^(s7|bridge\+s7):/.test(entry.link.url) ? types.notOverS7(entry.names, entry.link.errors) : { count: 0, text: "" };
    status.text = why ? `$(debug-disconnect) ${label}: ${why.slice(0, 80)}`
      : second ? `$(diff) ${entry.link.label} beside ${nameOf(second)}: ${apart.length ? `${apart.length} differ` : "the same"}` : `$(eye) Monitoring ${label}`;
    if (gone.count) status.text += ` \u00b7 ${gone.count} of ${entry.names.length} not over S7`;
    const seen = second ? `${apart.length ? `${apart.slice(0, 15).join("\n")}${apart.length > 15 ? "\n…" : ""}\n` : ""}${second.label} beside it, each read at its own moment: what runs or counts differs for that alone`
      : "values at the end of a cycle, read only";
    status.tooltip = `${why || seen}\n${gone.text ? `${gone.text}\n` : ""}${require("path").basename(entry.uri.fsPath)}\nClick: simulation, PLC or both, OPC UA or S7, or stop`;
    status.backgroundColor = why ? new vscode.ThemeColor("statusBarItem.warningBackground") : undefined;
    status.show();
  }

  function paintEditor(editor) {
    const entry = watched.get(editor.document.uri.fsPath);
    if (!entry || entry.kind !== "scl") return editor.setDecorations(colour, []);
    const texts = entry.link.why ? {} : lineTexts(entry.plan, entry.link.values, both(entry) ? { values: entry.other.values, name: nameOf(entry.other) } : undefined, entry.link.errors, nameOf(entry.link));
    const column = 20;  // right behind the text, so that they are seen in a narrow editor too
    editor.setDecorations(colour, Object.entries(texts).filter(([n]) => n <= editor.document.lineCount).map(([n, text]) => {
      const line = editor.document.lineAt(n - 1), off = text.startsWith("▶ FALSE");
      return { range: new vscode.Range(line.range.end, line.range.end), renderOptions: { after: {
        contentText: ` ${text} `, margin: `0 0 0 ${Math.max(2, column - line.text.length)}ch`, color: "#1f1f1f",
        backgroundColor: text.includes(DIFFERS) ? "#ffb3c1" : text.startsWith("▶ TRUE") ? "#c8f0c8" : off ? "#cfdcf5" : "#ffd27f" } } };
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

  // S7 has no address for some of it, where OPC UA reads every name: offered once for each PLC
  const offered = new Set();
  async function offerNames(one) {
    const name = one.plc?.name || "";
    if (offered.has(name) || deps.sources.protocol(one.plc) !== "s7") return;
    const { count, text } = types.notOverS7([...new Set(of(one).flatMap(e => e.names))], Object.fromEntries(Object.entries(one.errors).filter(([, why]) => /^no S7 address/.test(why))));
    if (!count) return;
    offered.add(name);
    const button = "Read over OPC UA", off = "Turn off optimized access\u2026", names = types.optimizedIn(one.errors), uri = of(one)[0]?.uri;
    const pressed = await vscode.window.showInformationMessage(`Monitor: ${text}`, button, ...(names.length && uri ? [off] : []));
    if (pressed === button) await deps.sources.useProtocol(one.plc, "opcua");
    if (pressed === off) await vscode.commands.executeCommand("tiaScl.optimizedAccess", uri, names, false);
  }
  function startHelper(one) {
    if (one.child) return send(one);
    one.why = "connecting…";
    const run = one.child = deps.start(["watch", "--source", one.url, ...(one.folder ? ["--root", one.folder] : [])]);
    readline.createInterface({ input: run.stdout }).on("line", line => {
      if (one.child !== run) return;
      let said;
      try { said = JSON.parse(line); } catch { return deps.output.appendLine(line); }
      if (said.error) one.why = said.error;
      else if (said.values) { one.values = said.values; one.errors = said.errors || {}; one.why = ""; offerNames(one); }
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
    if (entry.other) release(entry.other);
    entry.update?.(undefined);
    paint();
  }
  function add(entry, source) {
    entry.link = link(source);
    watched.set(last = entry.uri.fsPath, entry);
    startHelper(entry.link);
    paint();
    if (entry.kind === "scl" && deps.sources.comparing(entry.link.plc)) follow();
  }

  // what is watched moves to the source its PLC has now, and to the two of them while they are compared
  async function follow() {
    for (const entry of [...watched.values()]) {
      const { plc } = entry.link, source = await deps.sources.current(plc);
      const second = source && entry.kind === "scl" && deps.sources.comparing(plc) ? await deps.sources.second(plc) : undefined;
      if (watched.get(entry.uri.fsPath) !== entry) continue;  // turned off meanwhile
      const before = [entry.link, entry.other];
      if (source) entry.link = link(source);
      entry.other = second && link(second);
      for (const one of [entry.link, entry.other]) if (one && !before.includes(one)) startHelper(one);
      for (const one of before) if (one && one !== entry.link && one !== entry.other) release(one);
    }
    paint();
  }
  context.subscriptions.push(deps.sources.onChange(follow));
  // "simulation", "direct" or "bridge", for the file's PLC and every view of it
  const setSource = (uri, kind) => deps.sources.resolve(uri.fsPath, kind, watched.get(uri.fsPath)?.link.plc);
  const setProtocol = (uri, protocol) => deps.sources.useProtocol(watched.get(uri.fsPath)?.link.plc || deps.sources.deps.plcOf(uri.fsPath), protocol);

  async function chooseSource() {
    const entry = current();
    if (!entry) return;
    const { plc } = deps.sources.about(entry.uri.fsPath, entry.link.plc);
    const picked = await vscode.window.showQuickPick([
      ...deps.sources.offers(entry.link.plc).map(o => ({ ...o, label: `${entry.link.kind === o.kind && !deps.sources.comparing(entry.link.plc) ? "$(check) " : ""}${o.label}` })),
      // the simulation has no such choice; beside a PLC it has: the PLC's values come that way
      ...(entry.link.kind !== "simulation" || deps.sources.comparing(entry.link.plc) ? [deps.sources.protocol(entry.link.plc) === "s7"
        ? { label: "$(arrow-swap) Read the PLC over OPC UA", description: "now S7; OPC UA reads every variable by its name", protocol: "opcua" }
        : { label: "$(arrow-swap) Read the PLC over S7", description: "now OPC UA; S7 (PUT/GET) reads tags and data blocks that are not optimized", protocol: "s7" }] : []),
      ...(entry.kind === "scl" ? [{ label: `${deps.sources.comparing(entry.link.plc) ? "$(check) " : ""}$(diff) Simulation and PLC`, description: "both beside the code, what differs is marked", compare: true }] : []),
      { label: "$(debug-stop) Stop monitoring" }], { title: `Monitor ${plc || "the PLC"} from` });
    if (!picked) return;
    if (picked.protocol) return deps.sources.useProtocol(entry.link.plc, picked.protocol);
    if (picked.compare) return compare(entry, !deps.sources.comparing(entry.link.plc));
    if (picked.kind) await deps.sources.compare(entry.link.plc, false);
    return picked.kind ? setSource(entry.uri, picked.kind) : stop();
  }
  const stop = () => [...watched.keys()].forEach(remove);
  async function compare(entry, on) {
    const { plc } = entry.link;
    if (on && !await deps.sources.second(plc)) {  // no address of the PLC yet
      if (!plc || !await deps.sources.deps.askAddress(plc.name))
        return vscode.window.showWarningMessage("Monitor: there is no PLC to show beside the simulation. Type its address on the Monitor page, or set up the project file (Project stage).");
    }
    await deps.sources.compare(plc, on);
  }
  // the command: the file in front with both, monitored already or not
  async function beside(uri) {
    if (!watched.has(uri.fsPath)) await toggle(uri);
    const entry = watched.get(uri.fsPath);
    if (entry?.kind === "scl") await compare(entry, true);
  }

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
    if (!await deps.here(file)) return;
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
    if (!await deps.here(uri.fsPath)) return null;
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
    // this file or what it uses changed: other values to read, on other lines, and over S7 perhaps at other addresses
    require("./sources").onChange(async batch => {
      for (const one of links.values()) if (one.folder && batch?.some(c => c.type)) one.child?.stdin.write(JSON.stringify({ names: true }) + "\n");
      for (const entry of [...watched.values()].filter(e => e.kind === "scl")) {
        const plan = await planFor(entry.uri, false);
        if (!plan || watched.get(entry.uri.fsPath) !== entry) continue;
        entry.plan = plan;
        entry.names = names(plan);
        send(entry.link);
        if (entry.other) send(entry.other);
        paint();
      }
    }),
    failures.command("tiaScl.toggleOnline", async uri => {
      const target = uri instanceof vscode.Uri ? uri : vscode.window.activeTextEditor?.document.uri;
      if (target) await toggle(target);
    }),
    failures.command("tiaScl.monitorSource", chooseSource),
    failures.command("tiaScl.compareOnline", async uri => {
      const target = uri instanceof vscode.Uri ? uri : vscode.window.activeTextEditor?.document.uri;
      if (target) await beside(target);
    }),
    failures.command("tiaScl.stopOnline", stop));

  return { toggle, ladder, remove, setSource, setProtocol, about: file => deps.sources.about(file, watched.get(file)?.link.plc), onChange: fn => deps.sources.onChange(fn), has: file => watched.has(file), stop };
}

module.exports = { register, evaluate, lineTexts, differing, Sources, leave, FREE_HOURS };
