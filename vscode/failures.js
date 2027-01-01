"use strict";
// What went wrong, kept in the side bar until it works or is dismissed: a message that closes by itself, or a line in
// the output, is missed. Every command of the extension is registered here, so that none fails unseen.
const vscode = require("vscode");
const manifest = require("./package.json");
const jobs = require("./jobs");

const held = new Map();  // key -> {key, stage, title, text, detail, fixes: [{label, icon, command, args}], at}
const changed = new vscode.EventEmitter();
let log;  // () => shows the output

const TITLES = new Map(manifest.contributes.commands.map(c => [c.command, c.title.replace(/\s*(…|\(.*\))\s*$/, "")]));
const STAGES = [
  [/^(login|logout|renewLicense)$/, "user"],
  [/^(softplc|check|audit|verify|plcVerify)/, "verify"],
  [/^(plc(Start|Stop|Restart|State|Download|Deploy|CompareOnline|Target)|compileHardware|deployHardware|download|deploy|upload|scan|useDevice|setTarget|comparePlc|refreshStatus|restartStatus)/, "plc"],
  [/^(bridge|setBridge|compare|compile|pull|push|open(Viewer|Tags|Watch|Trends|Project)|enable|addS7|settingsPanel|selectProject|refreshProjects|release|buildProject|stage|resolve|fromViewer|plc(Compare|Compile|Pull|Push|PutGet|S7Connection|OpcUa|Settings))/, "tia"]];
const stageOf = name => STAGES.find(([names]) => names.test(name))?.[1] || "project";

const LOGIN = { label: "Enter the bridge's token…", icon: "key", command: "tiaScl.bridgeLogin" };
const CHECK = { label: "Check the bridge", icon: "plug", command: "tiaScl.bridgeCheck" };
// known errors: [what they look like, what to say, what helps]
const KNOWN = [
  [/^the simulation of (.+) can't start: port (\d+) is used by another program/, m => `The simulation of ${m[1]} can't start: port ${m[2]} is used by another program, or by another editor window. Give it another port, or end that program.`,
    m => ({ label: "Choose another port\u2026", icon: "plug", command: "tiaScl.softplcPort", args: [{ plc: m[1], start: true }] })],
  [/\bIsEmpty\b/, () => "The simulator is empty: it holds no hardware and no program, so it cannot go to RUN. It needs a first load: the steps are under First hardware download, in the PLC stage.",
    { label: "First load…", icon: "rocket", command: "tiaScl.download", args: ["first"] }],
  [/holds the lease: (.*?)(?:; last used|$)/, m => `TIA Portal is in use by ${m[1]}. Try again when that is done.`, CHECK],
  [/needs a token|HTTP 401|login has ended/, () => "The bridge needs its token.", LOGIN],
  [/bridge: HTTP 403 (.*)/, m => `Not allowed: ${m[1]}`, LOGIN],
  [/^no (tia-project\.json) in .*Import the TIA project/, () => "This folder does not hold the TIA project's settings yet: import the project into it first.",
    { label: "Import a TIA project…", icon: "repo-clone", command: "tiaScl.importProject" }],
  [/^pull the project into this folder first/, () => "This folder was not imported from a TIA project yet, so nothing can be sent to one: import the project first.",
    { label: "Import a TIA project…", icon: "repo-clone", command: "tiaScl.importProject" }],
  [/DataBlockReinitialization/, () => "Nothing was loaded: the structure of a data block changed, so TIA must set its values back to their start values, and that was not allowed. Download again and allow it.",
    { label: "Download again\u2026", icon: "arrow-down", command: "tiaScl.downloadSoftware" }],
  [/Download configuration '(?:[\w.]*\.)?(\w+)' was unhandled/, m => `Nothing was loaded: TIA asked a question that this download has no answer to (${m[1]}). Load it once from TIA Portal itself, where the question is shown.`],
  [/not confirmed|decided elsewhere/, () => "Nothing was loaded: the confirmation was denied, or nobody answered it in time."],
  [/bridge: HTTP 50[234]\b/, () => "The bridge's address answers, but the bridge itself does not. Is it running on the TIA PC? There: Start in install.exe, or .\\scripts\\start-bridge.ps1", CHECK],
  [/^(bridge )?not reachable/, () => "The bridge on the TIA PC does not answer. Is it running? There: Start in install.exe, or .\\scripts\\start-bridge.ps1", CHECK]];

// {text, fixes}: the error for a person. The rest of a PowerShell or Python error says where, not what.
function explain(message) {
  const whole = String(message || "it failed without saying why").trim();
  for (const [pattern, say, fix] of KNOWN) {
    const found = pattern.exec(whole);
    if (found) return { text: say(found), fixes: fix ? [typeof fix === "function" ? fix(found) : fix] : [] };
  }
  // the bridge first repeats where it sent it, tia.exe what it answered to TIA: neither is what went wrong. TIA's first
  // line only names the call that failed; the reason comes after it
  const lines = whole.split("\n").map(l => l.trim()).filter(Boolean), told = lines.filter(l => !/^(error: )?Error when calling method '|^target: \S+ \(|^answered \w+=|^left at TIA's default: |^note: --answer /.test(l));
  return { text: (told[0] || lines[0]).replace(/^error: /, "").slice(0, 300), fixes: [] };
}
const short = message => explain(message).text;

function note(key, message, { title, stage, fixes } = {}) {
  const detail = String(message || "");
  // a command that runs another one fails with it: told once
  if ([...held.values()].some(f => f.key !== key && f.detail === detail && Date.now() - f.at < 2000)) return;
  const said = explain(detail);
  held.delete(key);  // the newest comes first
  held.set(key, { key, detail, at: Date.now(), text: said.text, fixes: fixes || said.fixes, stage: stage || stageOf(key),
    title: title || `${TITLES.get(`tiaScl.${key}`) || key}: failed` });
  changed.fire();
}
const fixesOf = test => [...held.values()].filter(f => test(f.key)).flatMap(f => f.fixes);
const clearWhere = test => { for (const key of [...held.keys()]) if (test(key)) clear(key); };
function clear(key) {
  if (key === undefined ? held.size : held.has(key)) { key === undefined ? held.clear() : held.delete(key); changed.fire(); }
}

// Without a license only these work: to log in, to look for a folder, to read what went wrong.
const FREE = /^(login|logout|renewLicense|setFolder|refresh\w*|showResult)$/;
let locked = () => false, ask = () => {};
const lock = (when, then) => { locked = when; ask = then; };

// Registers a command. When it throws or answers {failed}, that stays in the side bar; when it works, it goes.
const command = (id, run) => vscode.commands.registerCommand(id, guarded(id.replace(/^tiaScl\./, ""), run));
// the same for a button of a page: its failures are those of the command that opened the page
const guard = (key, run) => guarded(key, run)();

function guarded(key, run) {
  return async (...args) => {
    if (locked() && !FREE.test(key)) { ask(); return { locked: true }; }
    try {
      const result = await jobs.run(key, args, () => run(...args), short);
      if (result?.failed) {
        const fixes = result.fixes && [...result.fixes, ...explain(result.failed).fixes.filter(f => !result.fixes.some(mine => mine.command === f.command))];
        note(key, result.failed, { fixes });
      } else clear(key);
      return result;
    } catch (error) {
      note(key, error.message);
      vscode.window.showErrorMessage(`PLC Proof: ${short(error.message)}`);  // VS Code would say "Error running command" around it
      return { failed: error.message };
    }
  };
}

// ---- the rows ----
const NONE = vscode.TreeItemCollapsibleState.None;
const item = (label, icon, more) => Object.assign(new vscode.TreeItem(label, NONE), { iconPath: icon && new vscode.ThemeIcon(icon) }, more);

// stage: only that stage's; undefined: all, for a window without a folder
const of = stage => [...held.values()].filter(f => !stage || f.stage === stage).reverse();
const rows = stage => of(stage).map(f => item(f.title, undefined, {
  id: `failure:${f.key}:${f.at}`, collapsibleState: vscode.TreeItemCollapsibleState.Expanded, contextValue: "failure",
  iconPath: new vscode.ThemeIcon("error", new vscode.ThemeColor("testing.iconFailed")),
  description: new Date(f.at).toLocaleTimeString(), tooltip: `${f.text}\n\n${f.detail.slice(0, 2000)}`,
  children: async () => [item(f.text, "comment", { tooltip: f.detail.slice(0, 2000) }),
    ...f.fixes.map(x => item(x.label, x.icon, { command: { command: x.command, title: x.label, arguments: x.args || [] } })),
    item("Show the log", "output", { command: { command: "tiaScl.showLog", title: "Show the log" } }),
    item("Dismiss", "close", { command: { command: "tiaScl.dismissFailure", title: "Dismiss", arguments: [f.key] } })] }));

function register(context, showLog) {
  log = showLog;
  context.subscriptions.push(vscode.commands.registerCommand("tiaScl.showLog", () => log()),
    vscode.commands.registerCommand("tiaScl.dismissFailure", key => clear(key)), { dispose: () => held.clear() });
}

module.exports = { command, guard, lock, note, clear, clearWhere, fixesOf, rows, of, short, explain, stageOf, register, onDidChange: changed.event };
