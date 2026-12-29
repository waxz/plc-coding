"use strict";
// SCL in VS Code: live findings from sclang (offline), and check and compile with TIA Portal.
// Plain JavaScript without dependencies, so there is nothing to install or build.
const vscode = require("vscode");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const readline = require("readline");
const { stages, Results } = require("./workflow");
const verify = require("./verify");
const mcp = require("./mcp");
const mcptools = require("./mcptools");
const { Chat, PROMPT } = require("./chat");
const kilo = require("./kilo");
const providers = require("./providers");
const { Sections, Bridge, turnOf, Monitoring, BridgeProjects, Files, filesUnder, CODE, SKIP } = require("./views");
const projectFiles = require("./project");
const sourceFolder = root => projectFiles.read(root).sourceFolder;
const { Status } = require("./status");
const activity = require("./activity");
const viewer = require("./viewer");
const compareView = require("./compare");
const reports = require("./report");
const online = require("./online");
const ladder = require("./ladder");
const monitor = require("./monitor");
const liveMonitor = require("./livemonitor");
const { TiaTree } = require("./tiatree");
const proxy = require("./proxy");
const softplc = require("./softplc");
const tagtable = require("./tagtable");

let audited, output, live, tiaProblems, server, refresh = () => {}, busy = false;
let editorMonitor;  // livemonitor.js
let shareTools = () => { };  // set with the assistant
let selectPlc;  // set with the views: the PLC a TIA job is for

function tools() {
  const settings = vscode.workspace.getConfiguration("tiaScl");
  const packed = path.join(__dirname, "installed.json");  // written by package.py
  const folder = settings.get("toolsPath") ||
    (fs.existsSync(packed) ? JSON.parse(fs.readFileSync(packed, "utf8")).tools : path.join(path.dirname(__dirname), "workbench"));
  const bridge = path.join(folder, "python", "vscode_bridge.py");
  const venv = process.platform === "win32"
    ? path.join(folder, ".venv", "Scripts", "python.exe") : path.join(folder, ".venv", "bin", "python");
  const python = settings.get("python") || (fs.existsSync(venv) ? venv : (process.platform === "win32" ? "python" : "python3"));
  if (!fs.existsSync(bridge)) throw new Error(`${bridge} not found: set tiaScl.toolsPath`);
  return { folder, bridge, python };
}

// What this window tells the bridge about itself, through the Python it starts: others then see who has the turn.
const WINDOW = require("crypto").randomBytes(3).toString("hex");
const client = () => JSON.stringify({ id: WINDOW, program: `PLC Proof ${require("./package.json").version}`,
  folder: path.basename(projectFiles.folder() || "") });

// The workspace is never the working directory: Python must not pick up code from it.
function start(args, env) {
  const { folder, bridge, python } = tools();
  const url = vscode.workspace.getConfiguration("tiaScl").get("bridge") || "";
  return spawn(python, ["-I", bridge, ...args], { cwd: folder, windowsHide: true,
    env: { ...proxy.environment(), PLC_BRIDGE_URL: url, PLC_CLIENT: client(), PLC_LIBRARY: libraryFolder(), ...env } });
}

// ---- the language server: only what sclang offers ----
class LanguageServer {
  constructor() {
    this.buffer = Buffer.alloc(0);
    this.waiting = new Map();  // request id -> resolve
    this.lastId = 10;
    this.process = start(["lsp"]);
    this.process.stdout.on("data", data => this.receive(data));
    this.process.stderr.on("data", data => output.append(String(data)));
    this.process.on("error", error => this.lost(error.message));
    this.process.on("exit", code => this.lost(`exit code ${code}`));
    this.process.stdin.on("error", () => {});  // it has gone; "exit" says why
    const folders = (vscode.workspace.workspaceFolders || []).map(f => ({ uri: f.uri.toString(), name: f.name }));
    this.send({ id: 1, method: "initialize", params: { workspaceFolders: folders, rootUri: folders[0]?.uri ?? null, capabilities: {} } });
    this.send({ method: "initialized", params: {} });
  }

  lost(why) {
    if (this.stopped) return;
    this.stopped = true;
    this.waiting.forEach(resolve => resolve(null));
    live.clear();
    output.appendLine(`The SCL language server stopped: ${why}`);
    vscode.window.showErrorMessage("The SCL language server stopped. See the PLC Proof output.");
  }

  send(message) {
    if (this.stopped) return;
    const body = Buffer.from(JSON.stringify({ jsonrpc: "2.0", ...message }), "utf8");
    this.process.stdin.write(`Content-Length: ${body.length}\r\n\r\n`);
    this.process.stdin.write(body);
  }

  // Resolves with the result, or null when the server cannot answer.
  request(method, params) {
    if (this.stopped) return Promise.resolve(null);
    const id = ++this.lastId;
    return new Promise(resolve => {
      this.waiting.set(id, resolve);
      this.send({ id, method, params });
    });
  }

  receive(data) {
    this.buffer = Buffer.concat([this.buffer, data]);
    for (;;) {
      const end = this.buffer.indexOf("\r\n\r\n");
      if (end < 0) return;
      const length = Number(/content-length:\s*(\d+)/i.exec(this.buffer.subarray(0, end).toString())?.[1] ?? 0);
      if (this.buffer.length < end + 4 + length) return;
      const message = projectFiles.respell(JSON.parse(this.buffer.subarray(end + 4, end + 4 + length).toString("utf8")));
      this.buffer = this.buffer.subarray(end + 4 + length);
      if (this.waiting.has(message.id)) {
        this.waiting.get(message.id)(message.result ?? null);
        this.waiting.delete(message.id);
      } else if (message.method === "textDocument/publishDiagnostics") {
        const { uri, diagnostics } = message.params;
        live.set(vscode.Uri.parse(uri), diagnostics.map(d => {
          const range = new vscode.Range(d.range.start.line, d.range.start.character, d.range.end.line, d.range.end.character);
          const severity = d.severity === 1 ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning;
          return Object.assign(new vscode.Diagnostic(range, d.message, severity), { source: d.source });
        }));
      }
    }
  }

  stop() {
    this.send({ id: 2, method: "shutdown" });
    this.send({ method: "exit" });
    this.stopped = true;
    this.process.stdin.end();
  }
}

const isScl = document => document.languageId === "scl" && document.uri.scheme === "file";
// LAD/FBD blocks and tag tables exported as SimaticML: checked offline too (sclang/ladder.py, addresses.py)
const isSimatic = document => document.uri.scheme === "file" && document.uri.fsPath.toLowerCase().endsWith(".xml") &&
  /SW\.Blocks\.|SW\.Tags\.PlcTagTable/.test(document.getText(new vscode.Range(0, 0, 200, 0)));
const isChecked = document => isScl(document) || isSimatic(document);
const open = document => isChecked(document) && server?.send({ method: "textDocument/didOpen",
  params: { textDocument: { uri: document.uri.toString(), languageId: isScl(document) ? "scl" : "xml", version: document.version, text: document.getText() } } });

// ---- navigation and completion, answered by the language server ----
const ask = (method, document, position) => server?.request(method, {
  textDocument: { uri: document.uri.toString() },
  position: position && { line: position.line, character: position.character } });
const toRange = r => new vscode.Range(r.start.line, r.start.character, r.end.line, r.end.character);
// LSP counts symbol kinds from 1, VS Code from 0
const toSymbol = s => Object.assign(new vscode.DocumentSymbol(s.name, s.detail || "", s.kind - 1, toRange(s.range), toRange(s.selectionRange)),
  { children: (s.children || []).map(toSymbol) });

// LSP counts completion kinds from 1, VS Code from 0 (in the same order)
function toCompletion(made) {
  const item = new vscode.CompletionItem(made.label, made.kind - 1);
  const text = made.textEdit.newText;
  item.insertText = made.insertTextFormat === 2 ? new vscode.SnippetString(text) : text;
  item.range = toRange(made.textEdit.range);
  item.filterText = made.filterText;
  item.sortText = made.sortText;
  item.detail = made.detail;
  if (made.documentation) item.documentation = new vscode.MarkdownString(made.documentation.value);
  return item;
}

const navigation = [
  vscode.languages.registerDefinitionProvider.bind(null, "scl", { async provideDefinition(document, position) {
    const found = await ask("textDocument/definition", document, position);
    return found && new vscode.Location(vscode.Uri.parse(found.uri), toRange(found.range));
  } }),
  vscode.languages.registerHoverProvider.bind(null, "scl", { async provideHover(document, position) {
    const found = await ask("textDocument/hover", document, position);
    return found && new vscode.Hover(new vscode.MarkdownString(found.contents.value));
  } }),
  vscode.languages.registerDocumentSymbolProvider.bind(null, "scl", { async provideDocumentSymbols(document) {
    return (await ask("textDocument/documentSymbol", document) || []).map(toSymbol);
  } }),
  vscode.languages.registerCompletionItemProvider.bind(null, "scl", { async provideCompletionItems(document, position) {
    const found = await ask("textDocument/completion", document, position);
    return (found?.items || []).map(toCompletion);
  } }, ".", "#", '"', "(", ","),
  vscode.languages.registerSignatureHelpProvider.bind(null, "scl", { async provideSignatureHelp(document, position) {
    const found = await ask("textDocument/signatureHelp", document, position);
    if (!found) return undefined;
    const help = new vscode.SignatureHelp();
    help.signatures = found.signatures.map(s => Object.assign(new vscode.SignatureInformation(s.label, new vscode.MarkdownString(s.documentation.value)),
      { parameters: s.parameters.map(p => new vscode.ParameterInformation(p.label, p.documentation)) }));
    help.activeSignature = found.activeSignature;
    help.activeParameter = found.activeParameter;
    return help;
  } }, "(", ",")];

// ---- TIA Portal ----
// The project worked on. A "tiaScl.project" setting wins over what was picked, so it is changed where it was set.
async function useProject(context, file) {
  const settings = vscode.workspace.getConfiguration("tiaScl");
  const set = settings.inspect("project");
  if (set?.workspaceValue) await settings.update("project", file, vscode.ConfigurationTarget.Workspace);
  else if (set?.globalValue) await settings.update("project", file, vscode.ConfigurationTarget.Global);
  await context.workspaceState.update("project", file);
  refresh();
  viewer.reload(file);
}

// The plc-coding bridge on the Windows PC with TIA Portal, or "" for TIA Portal on this machine.
const bridgeUrl = () => (vscode.workspace.getConfiguration("tiaScl").get("bridge") || "").trim();

async function setBridge() {
  const value = await vscode.window.showInputBox({
    title: "plc-coding bridge",
    prompt: "URL of the bridge on the Windows PC with TIA Portal. Empty: TIA Portal on this machine (Windows only).",
    placeHolder: "https://tia-pc.example.com   or   http://127.0.0.1:8765 on the PC itself",
    value: bridgeUrl(),
    validateInput: text => !text.trim() || /^https?:\/\/[^\s/]+(:\d+)?\/?$/.test(text.trim()) ? undefined
      : "a URL such as https://tia-pc.example.com, without a path" });
  if (value === undefined) return;
  // machine scope: in a remote window this is the remote machine's setting, where the tools run
  await vscode.workspace.getConfiguration("tiaScl").update("bridge", value.trim().replace(/\/$/, ""), vscode.ConfigurationTarget.Global);
}

// A user name and its password, or the bridge's own token. The password goes to Python on its standard input, and
// from there to the bridge: it is on no command line, in no log and in no file.
async function bridgeLogin() {
  const url = bridgeUrl();
  if (!url) return vscode.window.showWarningMessage("Set the bridge URL first (PLC Proof: Set Bridge URL…).");
  const now = await bridge(["bridge-status"], () => {}).catch(() => ({}));
  const ways = [{ id: "user", label: "$(account) User name and password", detail: "a user added on the TIA PC: .\\scripts\\bridge-user.ps1 add <name>" },
    { id: "token", label: "$(key) Bridge token…", detail: "in a terminal; also for the Cloudflare Access secrets, needed once behind Cloudflare" },
    ...(now.user ? [{ id: "out", label: `$(sign-out) Log out ${now.user}`, detail: "this machine then needs a new login" }] : [])];
  const way = await vscode.window.showQuickPick(ways, { title: `Log in to ${url}`, placeHolder: now.user ? `logged in as ${now.user}` : undefined });
  if (!way) return;
  if (way.id === "token") return tokenLogin(url);
  if (way.id === "out") {
    await bridge(["bridge-logout"], () => {});
    vscode.window.showInformationMessage(`${now.user} is logged out of ${url}.`);
  } else if (!await passwordLogin(url, now.user)) return;
  vscode.commands.executeCommand("tiaScl.refreshBridge");
  vscode.commands.executeCommand("tiaScl.refreshProjects");
}

async function passwordLogin(url, before) {
  const plain = /^http:/i.test(url) && !/^http:\/\/(localhost|127\.0\.0\.1|\[::1\])(:|\/|$)/i.test(url);
  if (plain && await vscode.window.showWarningMessage("Send the password unencrypted?", { modal: true,
    detail: `${url} is not HTTPS: whoever can listen on the network between here and the bridge can read the password.` }, "Send anyway") !== "Send anyway") return false;
  let user = await vscode.window.showInputBox({ title: `Log in to ${url}`, prompt: "User name", value: before || "", ignoreFocusOut: true });
  user = user?.trim();
  if (!user) return false;
  for (let wrong = ""; ;) {
    const password = await vscode.window.showInputBox({ title: `Log in to ${url}`, password: true, ignoreFocusOut: true,
      prompt: `${wrong ? `${wrong}. ` : ""}Password of ${user}. It is not stored; this machine keeps a login that ends after 30 days without use.` });
    if (!password) return false;
    try {
      const found = await bridge(["bridge-login", "--user", user], () => {}, password);
      vscode.window.showInformationMessage(`Logged in to ${url} as ${found.user}.`);
      return true;
    } catch (error) {
      if (!/^wrong user name or password/.test(error.message)) throw error;
      wrong = "Wrong user name or password";
    }
  }
}

// One terminal for the token, however often it is asked for. The one before is closed, not typed into: it may
// still wait at a hidden prompt, which would take the new command for the token.
function tokenLogin(url) {
  const { folder, python } = tools();
  for (const old of vscode.window.terminals) if (old.name.startsWith("plc-coding bridge")) old.dispose();
  // PowerShell runs a quoted program only after "&" (cmd does not know "&" there): on Windows, ask for PowerShell
  const windows = process.platform === "win32";
  const terminal = vscode.window.createTerminal(
    { name: "plc-coding bridge login", cwd: path.join(folder, "python"), shellPath: windows ? "powershell.exe" : undefined });
  terminal.show();
  // typed in a terminal: the secrets go from the person to the credentials file, not through the editor
  terminal.sendText(`${windows ? "& " : ""}"${python}" -m bridge login ${url}`);
}

// the answer as a message: no terminal for a question with a short answer
async function bridgeCheck() {
  const url = bridgeUrl();
  if (!url) return vscode.window.showWarningMessage("Set the bridge URL first (PLC Proof: Set Bridge URL…).");
  let found;
  try { found = await bridge(["bridge-status"], () => {}); }
  catch (error) { return vscode.window.showErrorMessage(`Bridge check: ${error.message}`); }
  vscode.commands.executeCommand("tiaScl.refreshBridge");
  const token = { ok: found.user ? `logged in as ${found.user}${found.role ? ` (${found.role})` : ""}` : "the token is accepted", missing: "not logged in",
    wrong: "the bridge refuses the login: it has ended, or the token was changed", untested: "the login is not tested" }[found.token];
  if (found.connected && found.token === "ok") {
    const { holder } = found;
    const turn = holder === undefined ? "" : !holder ? " TIA Portal's turn is free." : ` TIA Portal's turn: ${turnOf(holder, WINDOW)[1]}` +
      (holder.free_in ? `, last used ${holder.idle} s ago; it ends after ${holder.free_in} s without use.` : ".");
    return vscode.window.showInformationMessage(`Bridge ${url}: connected, ${token}.${turn}`);
  }
  const what = found.connected ? `connected, but ${token}` : `not connected (${found.detail}); ${token}`;
  const action = found.connected ? "Log In to Bridge…" : undefined;
  const choice = await vscode.window.showWarningMessage(`Bridge ${url}: ${what}.`, ...(action ? [action] : []));
  if (choice) bridgeLogin();
}

// ---- the PLC's settings in the project: two switches, or all of them as a file ----
// --device for the PLC the settings are about, when one is named (needed with several PLCs)
function deviceArgs() {
  const device = vscode.workspace.getConfiguration("tiaScl").get("device");
  return device ? ["--device", device] : [];
}

async function settingsJob(context, title, args, after) {
  const projectFile = await chooseProject(context);
  if (!projectFile) return;
  const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title, cancellable: false },
    progress => bridge([...args, ...deviceArgs(), "--project", projectFile], message => progress.report({ message })));
  for (const found of result.findings || []) output.appendLine(`${found.severity}: ${found.message}`);
  if (result.unchanged) return vscode.window.showInformationMessage("Nothing changed in the hardware file since the pull.");
  if (!result.saved) {
    output.show(true);
    const why = (result.findings || []).filter(f => f.severity === "error").map(f => f.message).join("; ").slice(0, 400);
    return vscode.window.showErrorMessage(`Not saved: the hardware does not compile (${result.errors} error(s)). ${why}`);
  }
  after?.(result);
  const choice = await vscode.window.showInformationMessage(
    `${title}: saved in the project${result.changed ? ` (${result.changed.length} setting(s))` : ""}. The PLC uses it after a hardware download.`,
    "Download hardware now…");
  if (choice) vscode.commands.executeCommand("tiaScl.download", "hardware");
}

async function enableSetting(context, what) {
  const putget = what === "putget";
  const detail = putget
    ? "PUT/GET lets anyone who reaches the PLC on the network read and write its data over S7, without a login. "
      + "Needed for S7 monitoring of absolute addresses; OPC UA does not need it."
    : "Switches on the PLC's OPC UA server (symbolic access for the watch table and test scripts) and chooses the "
      + "runtime licence the hardware compile asks for (SIMATIC OPC UA S7-1500 small). Guest access, unsecured.";
  const go = putget ? "Enable PUT/GET" : "Enable OPC UA server";
  if (await vscode.window.showWarningMessage(`${go} in the TIA project?`, { modal: true, detail: detail
    + "\n\nThe project is changed and saved (after a backup) only if the hardware then compiles; nothing is downloaded." }, go) !== go) return;
  return settingsJob(context, go, ["enable", what]);
}

async function pullSettings(context) {
  const root = projectFiles.folder();
  if (!root) return vscode.window.showWarningMessage("Open the folder for the project's files first.");
  const projectFile = await chooseProject(context);
  if (!projectFile) return;
  const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Pull project settings" },
    progress => bridge(["settings-pull", ...deviceArgs(), "--project", projectFile, "--root", root], message => progress.report({ message })));
  await vscode.window.showTextDocument(vscode.Uri.file(result.file));
  vscode.window.showInformationMessage(`${result.settings} settings of ${result.plc} in ${path.relative(root, result.file)}: edit values, then Push Project Settings.`);
}

async function pushSettings(context) {
  const root = projectFiles.folder();
  if (!root || !fs.existsSync(path.join(root, "hardware")))
    return vscode.window.showWarningMessage("Pull the project settings first (PLC Proof: Pull Project Settings).");
  for (const document of vscode.workspace.textDocuments)
    if (document.uri.fsPath.startsWith(path.join(root, "hardware") + path.sep) && document.isDirty) await document.save();
  return settingsJob(context, "Push project settings", ["settings-push", "--root", root],
    result => result.changed?.forEach(line => output.appendLine(`set ${line}`)));
}

// A project on the bridge's PC: those under its folders, newest first, or a path typed in.
async function pickBridgeProject(title, remembered) {
  let listed = [];
  try { listed = (await bridge(["projects"], () => {})).projects; }
  catch (error) { vscode.window.showWarningMessage(`Projects on the TIA PC could not be listed: ${error.message}`); }
  const typed = "$(edit) Enter a path on the TIA PC…";
  const picked = await vscode.window.showQuickPick([...listed.map(p => ({ label: path.win32.basename(p), description: p })), { label: typed }],
    { title, placeHolder: "projects under the bridge's folders, newest first" });
  if (!picked) return undefined;
  return picked.label === typed
    ? await vscode.window.showInputBox({ title: "TIA project on the TIA PC", value: remembered || "C:\\Projects\\",
        prompt: "for example C:\\Projects\\Line1\\Line1.ap21" })
    : picked.description;
}

async function chooseProject(context, ask = false) {
  const configured = vscode.workspace.getConfiguration("tiaScl").get("project");
  const remembered = configured || context.workspaceState.get("project");
  if (bridgeUrl()) {  // the project is a path on the TIA PC
    if (!ask && remembered) return remembered;
    const file = await pickBridgeProject(`TIA project on ${bridgeUrl()}`, remembered);
    if (!file) return undefined;
    await useProject(context, file);
    return file;
  }
  if (!ask && remembered && fs.existsSync(remembered)) return remembered;  // TIA Portal on this machine
  const picked = await vscode.window.showOpenDialog({ title: "TIA Portal project", canSelectMany: false,
    // without this Windows opens wherever a file was opened last, such as among the sources
    defaultUri: remembered && fs.existsSync(path.dirname(remembered)) ? vscode.Uri.file(path.dirname(remembered)) : undefined,
    filters: { "TIA Portal project": ["ap21", "ap20", "ap19", "ap18"] } });
  if (!picked) return undefined;
  await useProject(context, picked[0].fsPath);
  return picked[0].fsPath;
}

// Runs check or compile and returns what the bridge found.
// these start TIA Portal: the server runs them, on one session with the viewer
const TIA_JOBS = new Set(["settings-pull", "settings-push", "enable", "check", "compile", "compare", "pull", "push", "download", "upload", "plcdiff", "config", "build"]);
function bridge(args, report, input) {  // input: one line for its standard input
  if (TIA_JOBS.has(args[0])) return viewer.job(start, output, args, report).then(projectFiles.respell);
  return new Promise((resolve, reject) => {
    const child = start(args);
    let outcome;
    if (input !== undefined) {
      child.stdin.on("error", () => {});  // it has gone; "close" says why
      child.stdin.end(`${input}\n`, "utf8");
    }
    readline.createInterface({ input: child.stdout }).on("line", line => {
      let message;
      try { message = JSON.parse(line); } catch { output.appendLine(line); return; }
      if (message.log) { output.appendLine(message.log); report(message.log); } else outcome = message;
    });
    child.stderr.on("data", data => output.append(String(data)));
    child.on("error", reject);
    child.on("close", code => {
      if (outcome?.result) resolve(projectFiles.respell(outcome.result));
      else reject(new Error(outcome?.error || `the bridge stopped with code ${code}`));
    });
  });
}

function show(page, result, projectFile, ending = "Nothing was saved.", title = "Compile") {
  const byFile = new Map();
  for (const found of result.findings) {
    const file = found.file || projectFile;  // without a place: on the project
    const range = new vscode.Range(Math.max(0, (found.line || 1) - 1), 0, Math.max(0, (found.line || 1) - 1), 1000);
    const severity = found.severity === "error" ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning;
    if (!byFile.has(file)) byFile.set(file, []);
    byFile.get(file).push(Object.assign(new vscode.Diagnostic(range, found.message, severity), { source: "TIA" }));
    output.appendLine(`${found.severity}: ${found.file ? `${found.file}:${found.line}: ` : ""}${found.message}`);
  }
  tiaProblems.clear();
  for (const [file, list] of byFile) tiaProblems.set(vscode.Uri.file(file), list);
  const summary = `TIA: ${result.errors} errors, ${result.warnings} warnings. ${ending}`;
  output.appendLine(summary);
  const counted = reports.tally(result.errors, result.warnings);
  page.section({ title, summary: counted, rows: result.findings, messages: result.messages });
  page.verdict(!result.errors, `${counted}. ${ending}`);
}

async function tia(context, command, document) {
  if (busy) return vscode.window.showWarningMessage("TIA Portal is still working on the last request.");
  busy = true;
  try {
    const projectFile = await chooseProject(context);
    if (!projectFile) return;
    const args = [command, "--project", projectFile];
    const device = vscode.workspace.getConfiguration("tiaScl").get("device");
    if (device) args.push("--device", device);
    const folder = projectFiles.folder();
    if (folder) args.push("--root", folder);
    if (document) args.push(document.uri.fsPath);
    const title = document ? `Check ${path.basename(document.uri.fsPath)} with TIA` : command === "compile" ? "Compile the project" : "Check with TIA";
    const result = await reports.run(context, title, async page => {
      const found = await bridge(args, page.step);
      show(page, found, projectFile, "Nothing was saved.", "Compiler");
      return found;
    });
    return result;
  } catch (error) {
    output.appendLine(error.message);
    vscode.window.showErrorMessage(`TIA: ${error.message.split("\n")[0]}`);
    return { failed: error.message };
  } finally {
    busy = false;
  }
}

// ---- the project as files: pull and push ----
const under = (root, relative) => vscode.Uri.file(path.join(root, ...relative.split("/")));
const shown = (root, relative) => vscode.Uri.file(projectFiles.real(root, relative));  // to open: a library's file where it is
const diff = (left, right, title) => vscode.commands.executeCommand("vscode.diff", left, right, title, { preview: false });

// Runs one bridge command that needs the project and the open folder, one at a time.
// "step": told of the progress instead of a notification (a result page is open).
async function sync(context, title, command, extra = [], step) {
  const projectFile = await chooseProject(context);
  if (!projectFile) return;
  const args = [command, "--project", projectFile, "--root", projectFiles.folder()];
  const device = vscode.workspace.getConfiguration("tiaScl").get("device");
  if (device && command !== "push") args.push("--device", device);
  const ip = command === "compare" && context.workspaceState.get("ip");
  if (ip) args.push("--address", ip);
  const result = step ? await bridge([...args, ...extra], step)
    : await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title },
      progress => bridge([...args, ...extra], message => progress.report({ message })));
  return { result, projectFile };
}

async function guarded(work) {
  if (!projectFiles.folder()) return vscode.window.showWarningMessage("Open the folder for the project's files first.");
  if (busy) return vscode.window.showWarningMessage("TIA Portal is still working on the last request.");
  busy = true;
  try {
    return await work(projectFiles.folder());
  } catch (error) {
    output.appendLine(error.message);
    vscode.window.showErrorMessage(`TIA: ${error.message.split("\n")[0]}`);
    return { failed: error.message };
  } finally {
    busy = false;
    refresh();
  }
}

const pull = context => guarded(async root => {
  if (!await vscode.workspace.saveAll(false)) return;  // pull must see what you typed
  const done = await sync(context, "Pulling from TIA Portal", "pull");
  if (!done) return;
  compared = new Map();
  const report = done.result;
  const words = { added: "added", updated: "updated", kept: "changed here, kept", conflicts: "changed on both sides",
    gone: "no longer in TIA, file kept", skipped: "not exported" };
  for (const [key, label] of Object.entries(words)) for (const line of report[key]) output.appendLine(`${label}: ${line}`);
  const summary = Object.entries(words).filter(([key]) => report[key].length).map(([key, label]) => `${report[key].length} ${label}`).join(", ");
  vscode.window.showInformationMessage(`Pull: ${summary || "nothing changed"}.`);
  for (const file of report.conflicts.slice(0, 5)) {
    await diff(under(root, `.tia-sync/theirs/${file}`), shown(root, file), `${path.basename(file)}: TIA ↔ yours`);
  }
  return report;
});

// "files": push just these (they must be under tia-source and changed); otherwise ask which.
// "agreed": whoever calls has the person's consent already (Deploy).
const push = (context, files, seen, agreed) => guarded(async root => {
  for (const document of vscode.workspace.textDocuments) if (isScl(document) && document.isDirty && !await document.save()) return;
  const status = await bridge(["status", "--root", root], () => {});
  const deleted = status.deleted || [];
  const changed = [...status.changed, ...deleted];
  if (!changed.length) return void vscode.window.showInformationMessage("Nothing to push: no file differs from TIA's version.");
  const testing = context.extensionMode === vscode.ExtensionMode.Test;  // no one to click in a test
  const wanted = files?.map(file => path.relative(root, file).split(path.sep).join("/").toLowerCase());
  const picked = wanted ? changed.filter(file => wanted.includes(file.toLowerCase()))
    : testing ? changed : await vscode.window.showQuickPick(changed.map(label => ({ label, picked: true })),
      { canPickMany: true, title: "Push to TIA Portal: which files?" }).then(list => list?.map(item => item.label));
  if (!picked?.length) return void (wanted && vscode.window.showInformationMessage("Nothing to push: TIA already has this."));
  for (const file of seen ? [] : picked.slice(0, 5)) {
    const base = under(root, `.tia-sync/base/${file}`);
    if (fs.existsSync(base.fsPath) && !deleted.includes(file)) await diff(base, shown(root, file), `${path.basename(file)}: TIA ↔ yours`);
  }
  const doomed = picked.filter(file => deleted.includes(file));
  if (!testing && (!agreed || doomed.length) && await vscode.window.showWarningMessage(
    `Push ${picked.length} file${picked.length > 1 ? "s" : ""} into the TIA project and save it?`,
    { modal: true, detail: `${doomed.length ? `DELETED from the TIA project, because the file is gone:\n${doomed.join("\n")}\n\n` : ""}A backup covers the project, which is saved only if it compiles. Nothing is downloaded to a PLC.` },
    "Push and save") !== "Push and save") return;
  const paths = picked.map(file => under(root, file).fsPath);
  return reports.run(context, "Push into the TIA project", async page => {
  let done = await sync(context, "Pushing to TIA Portal", "push", paths, page.step);
  if (!done) return;
  let result = done.result;
  if (result.saved) compared = new Map(), chain.plc = undefined;  // what was compared is history now
  if (result.conflicts.length) {
    result.conflicts.forEach(file => output.appendLine(`conflict: ${file}`));
    const overwrite = !testing && await vscode.window.showWarningMessage(
      `Not pushed: ${result.conflicts.length} file(s) also changed in TIA.`,
      { modal: true, detail: `${result.conflicts.join("\n")}\n\nPull to compare and merge them, or overwrite what TIA has (the project is backed up first).` },
      "Overwrite TIA") === "Overwrite TIA";
    if (!overwrite) {
      page.verdict(false, `Not pushed: ${result.conflicts.join(", ")} also changed in TIA.`, true);
      return result;
    }
    done = await sync(context, "Pushing to TIA Portal", "push", ["--overwrite", ...paths], page.step);
    result = done.result;
  }
  show(page, result, done.projectFile, result.saved ? `Project saved.${result.edited?.length
    ? ` Edited during the push, so not in TIA yet: ${result.edited.join(", ")}` : ""}` : "Nothing was saved.", "Push: compile");
  if (result.saved) viewer.reload(done.projectFile);  // or the viewer would still show the old project
  return result;
  });
});

const resolve = () => guarded(async root => {
  const conflicts = (await bridge(["status", "--root", root], () => {})).conflicts;
  if (!conflicts.length) return void vscode.window.showInformationMessage("No file is in conflict.");
  const file = await vscode.window.showQuickPick(conflicts, { title: "Which conflict?" });
  if (!file) return;
  await diff(under(root, `.tia-sync/theirs/${file}`), shown(root, file), `${path.basename(file)}: TIA ↔ yours`);
  const choice = await vscode.window.showQuickPick([
    { label: "Keep my file", detail: "As it is now, with whatever you copied over. The next push replaces TIA's version.", take: "mine" },
    { label: "Take TIA's version", detail: "Overwrites your file.", take: "tia" }], { title: file, ignoreFocusOut: true });
  if (!choice) return;
  if (!await vscode.workspace.saveAll(false)) return;
  return bridge(["resolve", "--root", root, "--take", choice.take, under(root, file).fsPath], () => {});
});

// ---- compare: what differs between the files and the project, before anything is moved ----
// "chosen": the files to mark for a push; all that differ when not given.
// "quiet": only look, without opening the table.
const compare = (context, chosen, quiet) => guarded(async root => {
  if (!await vscode.workspace.saveAll(false)) return;
  const done = await sync(context, "Comparing with the TIA project", "compare");
  if (!done) return;
  const rows = done.result.rows;
  const word = { tia: "T", "only-tia": "T", both: "C" };
  compared = new Map(rows.filter(r => r.file && word[r.status]).map(r => [under(root, r.file).fsPath.toLowerCase(), word[r.status]]));
  const relative = chosen?.map(file => path.relative(root, file).split(path.sep).join("/"));
  const plc = done.result.plc;
  chain.plc = plc && !plc.error ? plc.differences === 0 : undefined;
  if (!quiet) compareView.show(context, rows, relative, message => answer(context, root, message), plc);
  return done.result;
});

async function answer(context, root, message) {
  if (message.diff) {
    const theirs = under(root, `.tia-sync/compare/${message.diff}`), mine = shown(root, message.diff);
    if (!fs.existsSync(mine.fsPath)) return vscode.window.showTextDocument(theirs, { preview: true });
    if (!fs.existsSync(theirs.fsPath)) return vscode.window.showTextDocument(mine, { preview: true });
    return diff(theirs, mine, `${path.basename(mine.fsPath)}: TIA project ↔ your file`);
  }
  if (message.again) return compare(context);
  if (message.plc) return comparePlc(context);
  if (message.deploy) return deploy(context);
  if (message.pull) await pull(context);
  else if (message.push?.length) {
    const result = await push(context, message.push.map(file => under(root, file).fsPath), true);
    if (!result) return;
  } else return;
  return compare(context);  // show what is left
}

// ---- the PLC against the project: resolve by download or upload, then go on to the files ----
const comparePlc = context => guarded(async () => {
  if (!context.workspaceState.get("ip")) await vscode.commands.executeCommand("tiaScl.setTarget");
  const ip = context.workspaceState.get("ip");
  if (!ip) return;
  const projectFile = await chooseProject(context);
  if (!projectFile) return;
  const report = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Comparing the PLC with the project" },
    progress => bridge(["plcdiff", ...deviceArgs(), "--project", projectFile, "--address", ip], message => progress.report({ message })));
  chain.plc = report.error ? undefined : !report.differences.length;
  compareView.showOnline(context, report, message => answerPlc(context, report, message));
  return report;
});

async function answerPlc(context, report, message) {
  const again = () => compareView.showOnline(context, report, m => answerPlc(context, report, m));
  if (message.again) return comparePlc(context);
  if (message.files) return compare(context);
  let done;
  if (message.download) done = await vscode.commands.executeCommand("tiaScl.download", "changes");  // asks first
  else if (message.upload) done = await uploadFromPlc(context, report.address);
  if (!done || done.failed || done.errors) return again();  // declined or failed: the page as it was
  const now = await comparePlc(context);
  if (now && !now.error && !now.differences?.length) await compare(context);  // resolved: on to the files
}

// The PLC's version into a project of its own, beside the current one, which stays as it is.
async function uploadFromPlc(context, ip) {
  const current = await chooseProject(context);
  if (!current) return;
  const folder = `${path.dirname(current)}_from_plc`;
  if (context.extensionMode !== vscode.ExtensionMode.Test && await vscode.window.showWarningMessage(
    `Upload the PLC at ${ip} and work on that version?`,
    { modal: true, detail: `A new project is made in ${folder} and becomes the project you work on. ${path.basename(current)} is not changed, and nothing is written to the PLC.` },
    "Upload") !== "Upload") return;
  return vscode.commands.executeCommand("tiaScl.upload", vscode.Uri.file(folder), true);
}

// ---- the folder is the source: import a project into it once, and make projects from it ----
function ignore(root) {
  const file = path.join(root, ".gitignore");
  const text = fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "";
  const missing = [".tia-sync/", "tia-project/"].filter(line => !text.split(/\r?\n/).includes(line));
  if (missing.length) fs.writeFileSync(file, `${text}${text && !text.endsWith("\n") ? "\n" : ""}${missing.join("\n")}\n`);
}

// "source": the .ap2x to read; asked for when not given
const importProject = (context, source) => guarded(async root => {
  const picked = typeof source === "string" ? source
    : bridgeUrl() ? await pickBridgeProject("TIA project on the TIA PC to import into this folder")
    : (await vscode.window.showOpenDialog({
      title: "TIA project to import into this folder", canSelectMany: false,
      filters: { "TIA Portal project": ["ap21", "ap20", "ap19", "ap18"] } }))?.[0].fsPath;
  if (!picked) return;
  return reports.run(context, `Import ${bridgeUrl() ? path.win32.basename(picked) : path.basename(picked)} into this folder`, async page => {
    const config = await bridge(["config", "--project", picked, "--root", root], page.step);
    const pulled = await bridge(["pull", "--project", picked, "--root", root], page.step);
    ignore(root);
    const clash = pulled.conflicts.map(file => ({ severity: "warning", message: `${file} differs from the project: merge it (Resolve conflicts).` }));
    const skipped = pulled.skipped.map(message => ({ severity: "warning", message: `Not in your files: ${message}` }));
    page.section({ title: "Imported", rows: [...clash, ...skipped],
      summary: `${config.plcs?.length > 1 ? `${config.plcs.length} PLCs (${config.plcs.join(", ")}), one folder each; ` : ""}` +
        `${pulled.added.length} added, ${pulled.updated.length} updated; hardware in tia-project.json (${config.settings} changed setting(s))` });
    page.verdict(!clash.length, clash.length ? "Imported, with files to merge." : "Imported. Work on the files; keep them in git.");
    await useProject(context, picked);
    return { config, pulled };
  });
});

const buildProject = context => guarded(async root => {
  if (!await vscode.workspace.saveAll(false)) return;
  let names = [];
  try { names = (JSON.parse(fs.readFileSync(path.join(root, "tia-project.json"), "utf8")).plcs ?? []).map(p => p.name); } catch { /* build says what is wrong */ }
  const all = { label: "All PLCs", description: `${names.length}` };
  const picked = names.length > 1 ? await vscode.window.showQuickPick([all, ...names.map(label => ({ label }))],
    { title: "Make a TIA project of", placeHolder: "One PLC is quicker: a trial project beside yours" }) : all;
  if (!picked) return;
  const one = picked === all ? undefined : picked.label;
  return reports.run(context, `Make a TIA project from ${one ?? "these files"}`, async page => {
    const built = await bridge(["build", "--root", root, "--into", path.join(root, "tia-project"), ...(one ? ["--device", one] : [])], page.step);
    ignore(root);
    page.section({ title: "Compile", summary: reports.tally(built.errors, built.warnings), rows: built.findings, messages: built.messages });
    if (built.errors) {
      page.verdict(false, `The project does not compile: ${built.project}`);
      return built;
    }
    if (one) {  // a trial: the project in use stays the one with every PLC
      page.verdict(true, `${one} compiles. Made ${built.project}`);
      return built;
    }
    await useProject(context, built.project);
    page.step("Reading it back, so the files and the new project are in step…");
    const pulled = await bridge(["pull", "--project", built.project, "--root", root], page.step);
    compared = new Map(), chain.plc = undefined;
    page.verdict(!pulled.conflicts.length, pulled.conflicts.length
      ? `Made ${built.project}, but these read back differently: ${pulled.conflicts.join(", ")}` : `Made ${built.project}`);
    return { ...built, pulled };
  });
});

// ---- deploy: files -> TIA project -> PLC, in one go ----
const chain = { plc: undefined };  // whether the PLC ran what the project holds when last looked
let deploying = false;
async function deploy(context, plc) {
  if (deploying) return vscode.window.showWarningMessage("A deploy is running already.");
  deploying = true;
  try {
    const root = projectFiles.folder();
    if (!root) return vscode.window.showWarningMessage("Open the folder for the project's files first.");
    const chosen = await selectPlc(plc);
    if (!chosen) return;
    if (!context.workspaceState.get("ip")) await vscode.commands.executeCommand("tiaScl.setTarget");
    const ip = context.workspaceState.get("ip");
    if (!ip) return;
    const look = async open => {
      const found = await compare(context, undefined, !open);
      if (found?.failed) throw new Error(found.failed);
      return found;
    };
    return await reports.run(context, `Deploy to the PLC at ${ip}`, async page => {
    const stopped = why => (page.verdict(false, `Not deployed: ${why}`, true), { deployed: false, why });
    page.step("Comparing files, project and PLC…");
    let found = await look(false);
    if (!found) return;
    const names = status => found.rows.filter(r => status.includes(r.status)).map(r => r.name);
    if (names(["tia", "only-tia", "both"]).length) return stopped(`the TIA project was changed (${names(["tia", "only-tia", "both"]).join(", ")}). Pull or merge first.`);
    const mine = found.rows.filter(r => ["here", "only-here", "deleted"].includes(r.status));
    const stuck = mine.filter(r => !compareView.sendable(r));
    if (stuck.length) return stopped(`${stuck.map(r => r.name).join(", ")} cannot be pushed from a file.`);
    if (found.plc?.error) return stopped(found.plc.error);
    if (mine.length) {
      const pushed = await push(context, mine.map(r => under(root, r.file).fsPath), true, true);
      if (!pushed?.saved) {
        page.verdict(false, "Not deployed: the push did not save the project. Nothing was sent to the PLC.");
        return { deployed: false, why: "the push did not save" };
      }
      found = await look(false);
      if (!found) return;
      if (found.plc?.error) return stopped(found.plc.error);
    }
    // the PLC is only written to when TIA says it differs
    if (!(found.plc?.differences > 0)) {
      if (found.plc?.differences !== 0) return stopped("the PLC could not be compared");
      page.verdict(true, `Nothing to download: the PLC at ${ip} runs this version.`);
      return { deployed: true, downloaded: false };
    }
    const sent = await vscode.commands.executeCommand("tiaScl.download", "changes", chosen.name);  // asks first
    chain.plc = undefined;
    if (!sent || sent.failed || sent.errors) {
      refresh();
      const why = !sent ? "the download was not confirmed; the project is saved, the PLC unchanged" : "the download failed";
      page.verdict(false, `Not deployed: ${why}.`);
      return { deployed: false, why };
    }
    page.step("Checking the PLC against the project…");
    found = await look(false);
    if (chain.plc) page.verdict(true, `Deployed: the PLC at ${ip} runs this version.`);
    else return stopped("after the download the PLC still differs from the project");
    return { deployed: true };
    });
  } catch (error) {
    output.appendLine(error.message);
    vscode.window.showErrorMessage(`TIA: ${error.message.split("\n")[0]}`);
    return { failed: error.message };
  } finally {
    deploying = false;
    refresh();
  }
}

// ---- code from elsewhere goes through the TIA source: the only place that is pushed ----
const uriOf = target => target instanceof vscode.Uri ? target : target?.path ? vscode.Uri.file(target.path)
  : vscode.window.activeTextEditor?.document.uri;

// Copies the blocks of a file (or of every file of a folder) into tia-source. Returns the files there.
const stage = (context, target, answer) => guarded(async root => {
  const source = uriOf(target)?.fsPath;
  if (!source) return void vscode.window.showWarningMessage("Open or select a source file first.");
  if (!await vscode.workspace.saveAll(false)) return;
  const staged = [];
  const device = vscode.workspace.getConfiguration("tiaScl").get("device");
  const into = ["stage", "--root", root, ...(device ? ["--device", device] : [])];
  for (const file of filesUnder(source)) {
    let result = await bridge([...into, file], () => {});
    while (result.differing.length) {
      const names = result.differing.map(name => path.basename(name)).join(", ");
      const choice = context.extensionMode === vscode.ExtensionMode.Test ? answer : await vscode.window.showWarningMessage(
        `The TIA source already has a different ${names}.`,
        { modal: true, detail: `From ${path.basename(file)}. Compare to merge by hand, or overwrite the TIA source copy.` },
        "Overwrite", "Compare");
      if (choice !== "Overwrite") {
        if (choice === "Compare") {
          await diff(vscode.Uri.file(file), under(root, result.differing[0]), `${path.basename(file)} ↔ TIA source`);
        }
        return { staged, differing: result.differing };
      }
      result = await bridge([...into, "--overwrite", file], () => {});
    }
    staged.push(...result.staged.map(name => under(root, name).fsPath));
  }
  vscode.window.showInformationMessage(`${staged.length} file(s) are in the TIA source. Push to put them into the project.`);
  return { staged, differing: [] };
});

// a person sees the comparison before anything is pushed; a test has no one to press its button
const compareFirst = (context, files) => context.extensionMode === vscode.ExtensionMode.Test ? push(context, files) : compare(context, files);

// "Push to TIA" on a library entry or a TIA source file.
async function pushNow(context, target) {
  const file = uriOf(target)?.fsPath;
  const root = projectFiles.folder();
  if (!file || !root) return vscode.window.showWarningMessage("Open a folder and select a file first.");
  const inSource = !path.relative(path.join(root, sourceFolder(root)), file).startsWith("..");
  const inLibrary = !path.relative(libraryFolder(), file).startsWith("..");
  if (!inSource && !inLibrary) {
    return vscode.window.showWarningMessage("Only the TIA source and the library are pushed. Send this file to the TIA source first.");
  }
  if (inSource) return compareFirst(context, filesUnder(file));
  const done = await stage(context, target);
  if (done?.staged?.length && !done.differing.length) return compareFirst(context, done.staged);
  return done;
}

const libraryFolder = () => vscode.workspace.getConfiguration("tiaScl").get("libraryPath") || path.join(tools().folder, "library");

// What the project viewer tells us: open a block's file, or a setting was saved into the project.
async function fromViewer(message) {
  const root = projectFiles.folder();
  if (!root) return vscode.window.showWarningMessage("Open a folder: the project's source files are kept there.");
  if (message.selectProject) return vscode.commands.executeCommand("tiaScl.selectProject");
  if (message.setTarget) return vscode.commands.executeCommand("tiaScl.setTarget");
  if (message.deploy) return deploy(viewerContext);
  if (message.saved) chain.plc = undefined;
  if (message.saved) return pull(viewerContext);  // the files follow the project
  if (!message.edit) return;
  const find = () => {
    let objects = {};
    try { objects = JSON.parse(fs.readFileSync(path.join(root, ".tia-sync", "manifest.json"), "utf8")).objects; } catch {}
    return Object.keys(objects).find(file => file.startsWith(`${sourceFolder(root)}/`) && objects[file].kind === (message.edit.type ? "type" : "block")
      && objects[file].name.toLowerCase() === String(message.edit.name).toLowerCase() && fs.existsSync(shown(root, file).fsPath));
  };
  if (!find()) await pull(viewerContext);
  const file = find();
  if (!file) return vscode.window.showWarningMessage(`${message.edit.name} has no source file: LAD, FBD, GRAPH and protected blocks are not pulled.`);
  await vscode.window.showTextDocument(shown(root, file), { viewColumn: vscode.ViewColumn.Beside });
  return file;
}

let viewerContext, compared = new Map();  // compared: what the last comparison found changed in TIA

function views(context) {
  viewerContext = context;
  projectFiles.setLibrary(() => { try { return libraryFolder(); } catch { return undefined; } });
  const root = () => projectFiles.folder();
  const source = new Files("source", () => root() && path.join(root(), sourceFolder(root())), /\.(scl|udt|db|awl|xml)$/i);
  const library = new Files("library", () => { try { return libraryFolder(); } catch { return undefined; } }, CODE);
  const shared = new Files("shared", () => undefined, /\.(scl|udt|db|awl|xml)$/i);  // the project's shared libraries
  const loose = new Files("loose", root, /\.(scl|udt|db|awl|xml)$/i, SKIP);  // a folder that names no PLC
  const results = new Results();

  let tree, soft, sources;
  const changed = () => { loose.refresh(); tree?.refresh(); source.refresh(); };
  const needRoot = () => { if (!root()) throw new Error("open a folder, or choose the working folder, first"); return root(); };
  const command = (name, run) => context.subscriptions.push(vscode.commands.registerCommand(name, async (...args) => {
    try { return await run(...args); } catch (error) {
      output.appendLine(error.message);
      vscode.window.showErrorMessage(error.message.split("\n")[0].slice(0, 300));
      return { failed: error.message };
    }
  }));
  command("tiaScl.setFolder", async wanted => {
    const picked = typeof wanted === "string" ? [vscode.Uri.file(wanted)] : await vscode.window.showOpenDialog({
      title: "Working folder: a project's sources and tag tables", canSelectFiles: false, canSelectFolders: true,
      canSelectMany: false, defaultUri: root() ? vscode.Uri.file(root()) : undefined });
    if (!picked) return;
    editorMonitor.stop();
    monitor.closeAll();
    viewer.stop();  // it was started for the old folder
    await context.workspaceState.update("workFolder", picked[0].fsPath);
    await context.workspaceState.update("softplcFolder", undefined);
    compared = new Map(), chain.plc = undefined;
    results.clear();
    soft.reset();
    changed();
    shareTools();
    return root();
  });
  command("tiaScl.openSource", async () => {
    const folder = vscode.Uri.file(path.join(needRoot(), sourceFolder(root())));
    if (!fs.existsSync(folder.fsPath)) return vscode.window.showWarningMessage(`${sourceFolder(root())} is not there yet: import a TIA project, or create it.`);
    await vscode.commands.executeCommand("revealInExplorer", folder);
    return folder.fsPath;
  });
  command("tiaScl.setSourceFolder", async wanted => {
    const was = sourceFolder(needRoot());
    const name = typeof wanted === "string" ? wanted : await vscode.window.showInputBox({ title: "Source folder", value: was,
      prompt: "A folder inside the working folder. An existing source folder is moved there; a folder that exists is used as it is." });
    if (!name || name === was) return;
    if (!await vscode.workspace.saveAll(false)) return;
    editorMonitor.stop();
    monitor.closeAll();  // their files move
    const done = await bridge(["project", "--root", root(), "--source", name], () => {});
    changed();
    output.appendLine(`source folder: ${done.was} -> ${done.sourceFolder}${done.moved ? " (moved)" : ""}`);
    return done;
  });

  // ---- what is done to one PLC of the project: its node in the TIA tree, or a choice ----
  // The PLC named, or the only one; with several it is asked for. It becomes the current one (tiaScl.device and
  // the target address). {} for a folder that names no PLC; undefined when the person picks none.
  selectPlc = async (wanted, online = true) => {
    const { plcs } = projectFiles.read(needRoot());
    let name = typeof wanted === "string" ? wanted : wanted?.plc;
    if (!name && plcs.length > 1) {
      const current = vscode.workspace.getConfiguration("tiaScl").get("device");
      name = (await vscode.window.showQuickPick(plcs.map(p => ({ label: p.name, plc: p.name,
        description: [p.address, p.name === current ? "current" : ""].filter(Boolean).join(" \u00b7 ") })),
        { title: "Which PLC?" }))?.plc;
      if (!name) return;
    }
    const plc = plcs.find(p => p.name === name) || (plcs.length === 1 ? plcs[0] : undefined);
    if (!plc) {
      if (name) throw new Error(`${name} is not a PLC of this folder`);
      return {};
    }
    if (plcs.length < 2) {  // nothing to tell apart: the chosen target stays
      if (plc.address && !context.workspaceState.get("ip")) await connection.setIp(plc.address);
      return {};
    }
    if (online && !plc.address) plc.address = await askAddress(plc.name);
    if (online && !plc.address) return;
    await vscode.workspace.getConfiguration("tiaScl").update("device", plc.name, vscode.ConfigurationTarget.Workspace);
    if (plc.address) await connection.setIp(plc.address);
    else {  // the address of the PLC chosen before is not this one's
      await context.workspaceState.update("ip", undefined);
      chain.plc = undefined;
      plcStatus.watch("");
    }
    tree.refresh();
    return { name: plc.name };
  };
  for (const [name, run] of Object.entries({
    plcDeploy: chosen => deploy(context, chosen),
    plcDownloadChanges: chosen => vscode.commands.executeCommand("tiaScl.download", "changes", chosen),
    plcDownloadAll: chosen => vscode.commands.executeCommand("tiaScl.download", "all", chosen),
    plcDownloadHardware: chosen => vscode.commands.executeCommand("tiaScl.download", "hardware", chosen),
    plcDownloadFirst: chosen => vscode.commands.executeCommand("tiaScl.download", "first", chosen)
  })) command(`tiaScl.${name}`, async node => run(node?.plc));  // download and deploy choose for themselves
  const OFFLINE = new Set(["plcCompare", "plcPull", "plcCompile", "plcPullSettings", "plcPushSettings", "plcPutGet", "plcOpcUa"]);  // the project only
  for (const [name, target] of Object.entries({ plcCompare: "compare", plcCompareOnline: "comparePlc", plcPull: "pull",
    plcCompile: "compileProject", plcPullSettings: "pullSettings", plcPushSettings: "pushSettings",
    plcPutGet: "enablePutGet", plcOpcUa: "enableOpcUa", plcTarget: "" })) {
    command(`tiaScl.${name}`, async node => {
      if (await selectPlc(node, !OFFLINE.has(name)) && target) return vscode.commands.executeCommand(`tiaScl.${target}`);
    });
  }

  // ---- the project file: its PLCs, their addresses, the shared libraries ----
  const edit = async (...words) => {
    const done = await bridge(["project", "--root", needRoot(), ...words], () => {});
    projectChanged();
    return done;
  };
  const projectChanged = () => {
    changed();
    soft?.refresh();
    sources?.changed();
    results.outdate();
    if (server) vscode.workspace.textDocuments.forEach(open);  // names of a library are known now, or no longer
  };
  const NAME = text => /^[^<>:"/\\|?*]+$/.test(text.trim()) && !/^[ .]|[ .]$/.test(text) ? undefined : "a name that can be a folder's too";
  const projectFile = () => path.join(needRoot(), "plc-project.json");
  async function askAddress(name, value) {
    const address = await vscode.window.showInputBox({ title: `Address of ${name}`, value: value || "192.168.0.1", prompt: "Kept in plc-project.json",
      validateInput: v => /^(\d{1,3}\.){3}\d{1,3}$/.test(v) ? undefined : "an IPv4 address" });
    if (!address) return;
    if (!fs.existsSync(projectFile())) await edit("--create");
    await edit("--plc", name, "--address", address);
    return address;
  }
  // names: the PLCs to make, or true to take what the folders say
  command("tiaScl.projectSetup", async names => {
    if (fs.existsSync(projectFile())) {
      await vscode.window.showTextDocument(vscode.Uri.file(projectFile()));
      return projectFiles.read(root());
    }
    let words = Array.isArray(names) ? names.flatMap(n => ["--name", n]) : names === true ? [] : undefined;
    if (!words) {
      const found = await bridge(["project", "--root", needRoot(), "--propose"], () => {});
      const listed = found.plcs.map(p => p.name).join(", ");
      const own = { label: "Name the PLCs\u2026", detail: "Each gets a folder of its own for its source files" };
      const picks = [...(found.why === "new" ? [] : [{ label: found.plcs.length > 1 ? `${found.plcs.length} PLCs: ${listed}` : `One PLC: ${listed}`,
        detail: { "each subfolder is a PLC": "Each of these subfolders holds the source code of one PLC", "the folder is one PLC": "All source files of this folder are one PLC's program",
          "as imported": "As the TIA project was imported" }[found.why] }]), own];
      const picked = await vscode.window.showQuickPick(picks, { title: "Set up the project file (plc-project.json)", placeHolder: "No file is moved" });
      if (!picked) return;
      words = [];
      if (picked === own) {
        const said = await vscode.window.showInputBox({ title: "The PLCs, separated by commas", value: "PLC_1, PLC_2",
          validateInput: t => t.split(",").map(NAME).find(Boolean) });
        if (!said) return;
        words = said.split(",").flatMap(n => ["--name", n.trim()]);
      }
    }
    const done = await edit("--create", ...words);
    if (!Array.isArray(names) && names !== true) await vscode.window.showTextDocument(vscode.Uri.file(projectFile()));
    return done;
  });
  command("tiaScl.addPlc", async wanted => {
    if (!fs.existsSync(projectFile())) return vscode.commands.executeCommand("tiaScl.projectSetup");
    const taken = new Set(projectFiles.read(root()).plcs.map(p => p.name.toLowerCase()));
    let free = taken.size + 1;
    while (taken.has(`plc_${free}`)) free++;
    const name = typeof wanted === "string" ? wanted : await vscode.window.showInputBox({ title: "Name of the new PLC, and of its folder", value: `PLC_${free}`,
      validateInput: t => NAME(t) || (taken.has(t.trim().toLowerCase()) ? "there is a PLC with this name" : undefined) });
    return name && edit("--add-plc", name.trim());
  });
  command("tiaScl.plcAddress", async (node, address) => {
    const plc = projectFiles.read(needRoot()).plcs.find(p => p.name === node?.plc);
    if (!plc) throw new Error("choose a PLC of the Project stage");
    if (typeof address === "string") return edit("--plc", plc.name, "--address", address);
    return askAddress(plc.name, plc.address);
  });
  // target: a PLC's row (only that PLC gets it), a folder of the library, a path, or nothing: asked for
  command("tiaScl.addLibrary", async (target, only) => {
    if (!fs.existsSync(projectFile()) && !await vscode.commands.executeCommand("tiaScl.projectSetup")) return;
    const plc = target?.plc || only;
    let folder = typeof target === "string" ? target : target?.path;
    if (!folder) {
      const have = new Set(projectFiles.libraries(root()).map(l => l.path));
      const ours = library.getChildren().filter(f => f.folder && !have.has(f.path));
      const browse = { label: "$(folder-opened) Another folder\u2026", detail: "A folder of SCL files that several projects share" };
      const picked = await vscode.window.showQuickPick([...ours.map(f => ({ label: f.name, description: "comes with PLC Proof", path: f.path })), browse],
        { title: plc ? `Library for ${plc}` : "Library for every PLC of the project", placeHolder: "The files stay where they are" });
      if (!picked) return;
      folder = picked.path || (await vscode.window.showOpenDialog({ title: "Library folder", canSelectFiles: false, canSelectFolders: true,
        defaultUri: vscode.Uri.file(path.dirname(root())) }))?.[0].fsPath;
      if (!folder) return;
    }
    return edit("--add-library", folder, ...(plc ? ["--plc", plc] : []));
  });
  command("tiaScl.removeLibrary", async node => {
    if (!node?.reference) throw new Error("choose a library of the project");
    if (context.extensionMode !== vscode.ExtensionMode.Test && await vscode.window.showWarningMessage(`Stop using ${node.reference} in ${node.forPlc || "this project"}?`,
      { modal: true, detail: "Its files are not deleted. Blocks of it that were pushed are deleted from the TIA project with the next push, which asks first." }, "Remove") !== "Remove") return;
    return edit("--remove-library", node.reference, ...(node.forPlc ? ["--plc", node.forPlc] : []));
  });

  context.subscriptions.push(vscode.workspace.onDidSaveTextDocument(d => projectFiles.libraries(root()).some(l => projectFiles.inside(l.path, d.uri.fsPath)) && results.touched(d.uri.fsPath)));
  context.subscriptions.push(...["plc-project.json", "tia-project.json"].map(name => {
    const watcher = vscode.workspace.createFileSystemWatcher(`**/${name}`);
    watcher.onDidChange(projectChanged); watcher.onDidCreate(projectChanged); watcher.onDidDelete(projectChanged);
    return watcher;
  }));

  let connection;
  refresh = async () => {
    loose.refresh(); library.refresh(); tree?.refresh();
    source.marks = new Map(compared);
    chain.waiting = 0;
    if (root() && fs.existsSync(path.join(root(), ".tia-sync"))) {
      try {
        const status = await bridge(["status", "--root", root()], () => {});
        chain.waiting = status.changed.length + (status.deleted?.length || 0);
        for (const [list, mark] of [[status.changed, "M"], [status.conflicts, "C"]]) {
          for (const file of list) source.marks.set(under(root(), file).fsPath.toLowerCase(), mark);
        }
      } catch (error) { output.appendLine(error.message); }
    }
    source.refresh();
    connection?.refresh();
  };
  refresh();

  const watcher = vscode.workspace.createFileSystemWatcher("**/*.{scl,udt,db,awl,xml}");
  let timer;
  const later = () => { clearTimeout(timer); timer = setTimeout(() => refresh(), 500); };
  const touched = uri => results.touched(uri.fsPath);
  context.subscriptions.push(watcher, watcher.onDidChange(later), watcher.onDidCreate(later), watcher.onDidDelete(later),
    watcher.onDidChange(touched), watcher.onDidCreate(touched), watcher.onDidDelete(touched),
    vscode.commands.registerCommand("tiaScl.refresh", () => { vscode.commands.executeCommand("tiaScl.refreshBridge"); return refresh(); }),
    vscode.commands.registerCommand("tiaScl.audit", async quiet => {
      if (!projectFiles.folder()) return vscode.window.showWarningMessage("Open the folder to check first.");
      try {
        await vscode.workspace.saveAll(false);
        const result = await bridge(["audit", "--root", projectFiles.folder()], () => {});
        // files that are open are checked as you type: theirs are not listed twice
        const open = new Set(vscode.workspace.textDocuments.filter(isScl).map(d => d.uri.fsPath.toLowerCase()));
        const byFile = new Map();
        for (const f of result.findings) {
          if (open.has(f.file.toLowerCase())) continue;
          const at = new vscode.Position(f.line - 1, Math.max(0, f.column - 1));
          const found = new vscode.Diagnostic(new vscode.Range(at, at.translate(0, 1)), f.message,
            f.severity === "error" ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning);
          found.source = "sclang audit";
          (byFile.get(f.file) || byFile.set(f.file, []).get(f.file)).push(found);
        }
        audited.clear();
        for (const [file, list] of byFile) audited.set(vscode.Uri.file(file), list);
        const errors = result.findings.filter(f => f.severity === "error").length;
        if (quiet !== true) vscode.window.showInformationMessage(`Checked ${result.files} files offline: ${errors} error(s), ${result.findings.length - errors} warning(s).`);
        return result;
      } catch (error) {
        vscode.window.showErrorMessage(error.message);
        return { failed: error.message };
      }
    }),
    vscode.commands.registerCommand("tiaScl.release", async () => {
      try {
        await viewer.release();
        vscode.window.showInformationMessage("TIA Portal is closed; the project can be opened elsewhere.");
        return { released: true };
      } catch (error) {
        vscode.window.showErrorMessage(error.message);
        return { failed: error.message };
      }
    }),
    vscode.commands.registerCommand("tiaScl.editBlock", (name, type) => fromViewer({ edit: { name, type } })),
    vscode.commands.registerCommand("tiaScl.stage", (target, answer) => stage(context, target, answer)),
    vscode.commands.registerCommand("tiaScl.pushNow", target => pushNow(context, target)),
    ...[["openViewer"], ["openTags", "tags"], ["openWatch", "watch"], ["openTrends", "trends"]].map(([name, to]) =>
      vscode.commands.registerCommand(`tiaScl.${name}`, async () => {
        try {
          const chosen = vscode.workspace.getConfiguration("tiaScl").get("project") || context.workspaceState.get("project");
          return await viewer.open(context, start, chosen, output, to, fromViewer, context.workspaceState.get("ip"));
        } catch (error) {
          vscode.window.showErrorMessage(`TIA project viewer: ${error.message}`);
          return { failed: error.message };
        }
      })),
    { dispose: viewer.stop });

  const chosenProject = () => vscode.workspace.getConfiguration("tiaScl").get("project") || context.workspaceState.get("project");
  // "project" above is the tree section; chooseProject is the command's file dialog
  connection = online.register(context, { bridge, output, chosenProject, pickProject: () => chooseProject(context),
    plcChanged: () => { chain.plc = undefined; },
    choosePlc: plc => selectPlc(plc), device: () => vscode.workspace.getConfiguration("tiaScl").get("device"),
    targetChanged: ip => { viewer.tell({ ip }); plcStatus.watch(ip); sources?.changed(); },
    downloaded: () => plcStatus.refresh(),
    projectChanged: file => useProject(context, file) });
  const plcStatus = new Status({ start, output, bridgeUrl,
    target: () => context.workspaceState.get("ip"), lastDownload: () => context.workspaceState.get("lastDownload") });
  plcStatus.start(context);
  const projects = new BridgeProjects(async () => (await bridge(["projects"], () => {})).projects, chosenProject, bridgeUrl);
  context.subscriptions.push(
    vscode.commands.registerCommand("tiaScl.openProject", async file => { await useProject(context, file); projects.refresh(); }),
    vscode.commands.registerCommand("tiaScl.refreshProjects", () => projects.refresh()),
    vscode.commands.registerCommand("tiaScl.refreshStatus", () => plcStatus.refresh()));
  soft = softplc.register(context, { start, bridge, output, memory: context.workspaceState,
    tested: (ok, text, at) => results.set("tests", ok, text, at) });
  const verifying = verify.register(context, { results, soft, output, root, project: chosenProject, compile: () => tia(context, "compile") });
  tagtable.register(context, { bridge, output });
  // monitoring, in the editors and on the Monitor pages: each PLC from its simulation or through the bridge
  sources = new liveMonitor.Sources({ memory: context.workspaceState, bridgeUrl, askAddress,
    plcOf: file => projectFiles.plcOf(root(), file), plcs: () => projectFiles.read(root()).plcs,
    target: () => context.workspaceState.get("ip"), simulation: file => soft.urlFor(file) });
  sources.onChange(() => tree?.refresh());
  context.subscriptions.push(vscode.workspace.onDidChangeConfiguration(event => {
    if (event.affectsConfiguration("tiaScl.bridge") || event.affectsConfiguration("tiaScl.softplcPort")) sources.changed();
  }));
  editorMonitor = liveMonitor.register(context, { start, output, memory: context.workspaceState, sources,
    request: (method, params) => server ? server.request(method, params) : Promise.resolve(null) });
  // wanted: a PLC's name or node; else the PLC of the file in front, the only one, or the one picked
  command("tiaScl.openMonitor", async wanted => {
    const { plcs } = projectFiles.read(needRoot()), name = typeof wanted === "string" ? wanted : wanted?.plc;
    const front = vscode.window.activeTextEditor?.document.uri.fsPath;
    const plc = name ? plcs.find(p => p.name === name) : plcs.length < 2 ? plcs[0] : front && projectFiles.plcOf(root(), front)
      || (await vscode.window.showQuickPick(plcs.map(p => ({ label: p.name, description: p.address, plc: p })), { title: "Monitor which PLC?" }))?.plc;
    if (!plc && (name || plcs.length)) { if (name) throw new Error(`${name} is not a PLC of this folder`); return; }
    monitor.open(context, plc || { name: "", folder: root() }, { start, output, memory: context.workspaceState, sources, plc,
      setAddress: async address => {
        if (!plc) return connection.setIp(address);  // nothing names a PLC: the online target
        if (!fs.existsSync(projectFile())) await edit("--create");
        await edit("--plc", plc.name, "--address", address);
      },
      instances: async () => {  // PLCSIM's addresses; none without PLCSIM or a bridge
        if (!bridgeUrl() && process.platform !== "win32") return [];
        try { return (await bridge(["plc", "list"], () => {})).instances?.flatMap(i => i.addresses || []) || []; }
        catch { return []; }
      } });
  });
  const link = new Bridge(bridgeUrl, () => bridge(["bridge-status"], () => {}), () => plcStatus.confirmations(), WINDOW);
  const asked = setInterval(() => link.refresh(), 10000);  // the login and the bridge's start happen elsewhere
  link.refresh();
  context.subscriptions.push({ dispose: () => clearInterval(asked) },
    plcStatus.onDidChangeTreeData(() => link.changed.fire()),  // who confirms is told by the same helper
    vscode.commands.registerCommand("tiaScl.bridgeActivity", () => activity.open(() => bridge(["bridge-activity"], () => {}))
      .catch(error => { vscode.window.showErrorMessage(`Bridge activity: ${error.message}`); return { failed: error.message }; })),
    vscode.commands.registerCommand("tiaScl.refreshBridge", () => link.refresh()));
  tree = new TiaTree({ files: source, shared, monitoring: new Monitoring(() => soft.ladderBlocks(), plc => sources.about(undefined, plc)), device: () => vscode.workspace.getConfiguration("tiaScl").get("device") });
  context.subscriptions.push(vscode.window.registerTreeDataProvider("tiaScl.main", new Sections(stages({
    results, soft, tree, loose, library, shared, link, projects, plcStatus, connection, chain, bridgeUrl,
    projectFile: chosenProject, target: () => context.workspaceState.get("ip") }))));
  return assistant(context, mcptools.tools({ root, soft, results, verify: verifying, chain, link, bridgeUrl, start, output,
    project: chosenProject, target: () => context.workspaceState.get("ip"), compile: () => vscode.commands.executeCommand("tiaScl.compileProject") }));
}

// ---- AI: the chat in the side bar, and the same tools for other programs over MCP ----
function assistant(context, toolset) {
  const tokens = { tia: mcp.newToken(), person: mcp.newToken() };
  let served;
  const root = () => projectFiles.folder() || "";
  const chat = new Chat({ context, root, output, tokens, toolset, url: name => {
    if (!served) throw new Error("The extension's tools are not ready yet: try again in a moment.");
    return `http://127.0.0.1:${served.port}/${name}`;
  } });
  const relay = () => {  // how another program starts the way to these tools
    const { folder, python } = tools();
    return [python, path.join(folder, "python", "editor_mcp.py"), ...(root() ? ["--folder", root()] : [])];
  };
  const share = () => {  // where editor_mcp.py finds this window
    try {
      if (served && vscode.workspace.getConfiguration("tiaScl").get("mcpServer") !== false)
        mcp.note({ url: `http://127.0.0.1:${served.port}/tia`, token: tokens.tia, folder: root() });
      else mcp.forget();
    } catch (error) { output.appendLine(`MCP: other programs can't find this window: ${error.message}`); }
  };
  mcp.serve({ "/tia": { token: tokens.tia, toolset }, "/person": { token: tokens.person, toolset: chat.person() } })
    .then(found => { served = found; share(); }, error => output.appendLine(`MCP: ${error.message}`));
  shareTools = share;
  const command = (name, run) => vscode.commands.registerCommand(name, run);
  context.subscriptions.push(chat, { dispose: () => { served?.close(); mcp.forget(); } },
    vscode.window.registerWebviewViewProvider("tiaScl.chat", chat, { webviewOptions: { retainContextWhenHidden: true } }),
    vscode.window.onDidChangeActiveTextEditor(() => chat.showContext()), vscode.window.onDidChangeTextEditorSelection(() => chat.showContext()),
    vscode.workspace.onDidChangeConfiguration(event => { if (event.affectsConfiguration("tiaScl.mcpServer")) share(); if (["assistant", "apiProvider", "apiModel", "apiUrl", "aiModel"].some(name => event.affectsConfiguration(`tiaScl.${name}`))) chat.checkLogin(); if (event.affectsConfiguration("tiaScl.aiModel")) chat.stale = true; if (event.affectsConfiguration("tiaScl.apiProviders")) chat.showSettings(); }),
    command("tiaScl.chatNew", () => chat.reset()),
    command("tiaScl.chatOpen", () => {
      if (vscode.workspace.getConfiguration("tiaScl").get("assistant") !== "kilo") return vscode.commands.executeCommand("tiaScl.chat.focus");
      return kilo.installed() ? kilo.open() : vscode.commands.executeCommand("tiaScl.chatChoose", "kilo");
    }),
    command("tiaScl.chatChoose", async wanted => {  // the settings page in the chat; "kilo" sets that one up
      if (wanted !== "kilo") return chat.page({ settings: true });
      if (!await kilo.use({ root: root(), command: relay(), prompt: PROMPT })) return;
      await providers.save({ assistant: "kilo" });
      return "kilo";
    }),
    command("tiaScl.chatModel", () => chat.page({ menu: true })),
    command("tiaScl.chatKey", () => chat.page({ settings: providers.chosen()?.url || true })),
    command("tiaScl.copyMcp", async () => {
      const [command, ...args] = relay();
      const text = JSON.stringify({ mcpServers: { "tia-scl": { command, args } } }, null, 2);
      await vscode.env.clipboard.writeText(text);
      vscode.window.showInformationMessage("The MCP configuration is on the clipboard: paste it into the other program's MCP settings. This editor window has to stay open.");
      return text;
    }));
  return chat;
}

function activate(context) {
  projectFiles.use(context.workspaceState);
  output = vscode.window.createOutputChannel("PLC Proof");
  proxy.use({ remote: !!vscode.env.remoteName, log: text => output.appendLine(text) });
  live = vscode.languages.createDiagnosticCollection("sclang");
  tiaProblems = vscode.languages.createDiagnosticCollection("tia");
  audited = vscode.languages.createDiagnosticCollection("sclang audit");
  context.subscriptions.push(audited, vscode.workspace.onDidOpenTextDocument(document => audited.delete(document.uri)));
  try {
    server = new LanguageServer();
  } catch (error) {
    vscode.window.showErrorMessage(`PLC Proof: ${error.message}`);
  }
  vscode.workspace.textDocuments.forEach(open);
  // the ladder button follows what the file is, not where it lies
  const ladderButton = editor => vscode.commands.executeCommand("setContext", "tiaScl.isLadder",
    !!editor && editor.document.uri.fsPath.toLowerCase().endsWith(".xml") && softplc.isLadder(editor.document.getText()));
  ladderButton(vscode.window.activeTextEditor);
  context.subscriptions.push(vscode.window.onDidChangeActiveTextEditor(ladderButton));
  const chat = views(context);
  context.subscriptions.push(
    ...navigation.map(register => register()));
  context.subscriptions.push(output, live, tiaProblems, { dispose: () => server?.stop() },
    vscode.workspace.onDidOpenTextDocument(open),
    vscode.workspace.onDidChangeTextDocument(({ document, contentChanges }) => {
      if (!isChecked(document) || !contentChanges.length) return;
      tiaProblems.delete(document.uri);  // TIA saw the text before this change
      server?.send({ method: "textDocument/didChange", params: {
        textDocument: { uri: document.uri.toString(), version: document.version }, contentChanges: [{ text: document.getText() }] } });
    }),
    vscode.workspace.onDidCloseTextDocument(document => isChecked(document) &&
      server?.send({ method: "textDocument/didClose", params: { textDocument: { uri: document.uri.toString() } } })),
    vscode.commands.registerCommand("tiaScl.checkFile", async uri => {
      const document = uri instanceof vscode.Uri ? await vscode.workspace.openTextDocument(uri) : vscode.window.activeTextEditor?.document;
      if (!document || !isScl(document)) return vscode.window.showWarningMessage("Open an SCL file first.");
      if (document.isDirty && !await document.save()) return;  // TIA reads the file
      return tia(context, "check", document);
    }),
    vscode.commands.registerCommand("tiaScl.pull", () => context.extensionMode === vscode.ExtensionMode.Test ? pull(context) : compare(context)),
    vscode.commands.registerCommand("tiaScl.compare", () => compare(context)),
    vscode.commands.registerCommand("tiaScl.deploy", () => deploy(context)),
    vscode.commands.registerCommand("tiaScl.importProject", source => importProject(context, source)),
    vscode.commands.registerCommand("tiaScl.buildProject", () => buildProject(context)),
    vscode.commands.registerCommand("tiaScl.comparePlc", () => comparePlc(context)),
    vscode.commands.registerCommand("tiaScl.resolvePlc", async (report, side) => {  // the page's buttons, for tests
      await answerPlc(context, report, { [side]: true });
    }),
    vscode.commands.registerCommand("tiaScl.push", () => compareFirst(context)),
    vscode.commands.registerCommand("tiaScl.resolve", resolve),
    vscode.commands.registerCommand("tiaScl.selectProject", () => chooseProject(context, true)),
    vscode.commands.registerCommand("tiaScl.setBridge", setBridge),
    vscode.commands.registerCommand("tiaScl.enablePutGet", () => enableSetting(context, "putget")),
    vscode.commands.registerCommand("tiaScl.enableOpcUa", () => enableSetting(context, "opcua")),
    vscode.commands.registerCommand("tiaScl.pullSettings", () => pullSettings(context)),
    vscode.commands.registerCommand("tiaScl.showLadder", async uri => {
      const target = uri instanceof vscode.Uri ? uri : vscode.window.activeTextEditor?.document.uri;
      if (!target || !target.fsPath.toLowerCase().endsWith(".xml")) throw new Error("open a LAD/FBD block's .xml first");
      return ladder.show(target, args => bridge(args, () => {}), output, editorMonitor);
    }),
    vscode.commands.registerCommand("tiaScl.pushSettings", () => pushSettings(context)),
    vscode.commands.registerCommand("tiaScl.bridgeLogin", () => bridgeLogin()),
    vscode.commands.registerCommand("tiaScl.bridgeCheck", () => bridgeCheck()),
    vscode.workspace.onDidChangeConfiguration(async event => {
      if (!event.affectsConfiguration("tiaScl.bridge")) return;
      refresh();
      // the helper processes got the bridge URL when they started
      const choice = await vscode.window.showInformationMessage(
        bridgeUrl() ? `PLC Proof now works through the bridge at ${bridgeUrl()}.` : "PLC Proof now uses TIA Portal on this machine.",
        "Reload Window", bridgeUrl() ? "Log In to Bridge…" : undefined);
      if (choice === "Reload Window") vscode.commands.executeCommand("workbench.action.reloadWindow");
      else if (choice) vscode.commands.executeCommand("tiaScl.bridgeLogin");
    }));
  return context.extensionMode === vscode.ExtensionMode.Test ? { chat } : undefined;  // for test/assistant.js
}

function deactivate() {}

module.exports = { activate, deactivate };
