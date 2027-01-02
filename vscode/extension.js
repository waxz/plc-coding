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
const { Chat } = require("./chat");
const instructions = require("./instructions");
const kilo = require("./kilo");
const providers = require("./providers");
const { Sections, Bridge, turnOf, Monitoring, BridgeProjects, Files, filesUnder, CODE, SKIP } = require("./views");
const projectFiles = require("./project");
const sourceFolder = root => projectFiles.read(root).sourceFolder;
const { Status } = require("./status");
const activity = require("./activity");
const jobsPanel = require("./jobspanel");
const failures = require("./failures");
const version = require("./version");
const { License, BUILD } = require("./license");
const jobs = require("./jobs");
const { SideBar } = require("./sidebar");
const blocks = require("./blocks");
const viewer = require("./viewer");
const compareView = require("./compare");
const mergeView = require("./merge");
let merging;  // the diffs and merges of the comparison, once the extension runs
const reports = require("./report");
const settingsPage = require("./settings");
const online = require("./online");
const ladder = require("./ladder");
const monitor = require("./monitor");
const liveMonitor = require("./livemonitor");
const { TiaTree } = require("./tiatree");
const proxy = require("./proxy");
const softplc = require("./softplc");
const tagtable = require("./tagtable");
const sourceChanges = require("./sources");

let audited, output, live, tiaProblems, server, refresh = () => {}, busy = false;
let editorMonitor;  // livemonitor.js
let shareTools = () => { };  // set with the assistant
let selectPlc;  // set with the views: the PLC a TIA job is for

function tools() {
  const settings = vscode.workspace.getConfiguration("tiaScl");
  const packed = path.join(__dirname, "installed.json");  // written by package.py; a release has the tools inside the package
  const folder = settings.get("toolsPath") ||
    (fs.existsSync(packed) ? path.resolve(__dirname, JSON.parse(fs.readFileSync(packed, "utf8")).tools) : path.join(path.dirname(__dirname), "workbench"));
  const bridge = path.join(folder, "python", "vscode_bridge.py");
  const venv = process.platform === "win32"
    ? path.join(folder, ".venv", "Scripts", "python.exe") : path.join(folder, ".venv", "bin", "python");
  // the environment install.py makes for a package with the tools inside (asyncua, python-snap7)
  const own = path.join(require("os").homedir(), ".plc-proof", "venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  const python = settings.get("python") || [venv, own].find(file => fs.existsSync(file)) || (process.platform === "win32" ? "python" : "python3");
  if (!fs.existsSync(bridge)) throw new Error(`${bridge} not found: set tiaScl.toolsPath`);
  return { folder, bridge, python };
}

// What this window tells the bridge about itself, through the Python it starts: others then see who has the turn.
const WINDOW = require("crypto").randomBytes(3).toString("hex");
const client = () => JSON.stringify({ id: WINDOW, program: `PLC Proof ${require("./package.json").version}`,
  folder: path.basename(projectFiles.folder() || ""), account: license?.active() && license.user || undefined });

// The workspace is never the working directory: Python must not pick up code from it.
function start(args, env) {
  const { folder, bridge, python } = tools();
  const url = vscode.workspace.getConfiguration("tiaScl").get("bridge") || "";
  // not inside the extension: a running process keeps its working folder locked on Windows, and an update waits for it
  const cwd = folder.startsWith(__dirname) ? require("os").homedir() : folder;
  return spawn(python, ["-I", bridge, ...args], { cwd, windowsHide: true,
    env: { ...proxy.environment(), PLC_BRIDGE_URL: url, PLC_CLIENT: client(), PLC_LIBRARY: libraryFolder(), ...env } });
}

// ---- the language server: only what sclang offers ----
class LanguageServer {
  // folder: a second one for the AI's tools (codetools.js). It knows that folder and the saved files, and shows nothing.
  constructor(folder) {
    this.folder = folder;
    this.buffer = Buffer.alloc(0);
    this.waiting = new Map();  // request id -> resolve
    this.lastId = 10;
    this.process = start(["lsp"]);
    this.process.stdout.on("data", data => this.receive(data));
    this.process.stderr.on("data", data => output.append(String(data)));
    this.process.on("error", error => this.lost(error.message));
    this.process.on("exit", code => this.lost(`exit code ${code}`));
    this.process.stdin.on("error", () => {});  // it has gone; "exit" says why
    const folders = folder ? [{ uri: vscode.Uri.file(folder).toString(), name: path.basename(folder) }]
      : (vscode.workspace.workspaceFolders || []).map(f => ({ uri: f.uri.toString(), name: f.name }));
    this.send({ id: 1, method: "initialize", params: { workspaceFolders: folders, rootUri: folders[0]?.uri ?? null, capabilities: {}, initializationOptions: { settles: true } } });
    this.send({ method: "initialized", params: {} });
  }

  lost(why) {
    if (this.stopped) return;
    this.stopped = true;
    this.waiting.forEach(resolve => resolve(null));
    if (this.folder) return output.appendLine(`The language server for the AI's tools stopped: ${why}`);
    live.clear();
    output.appendLine(`The SCL language server stopped: ${why}`);
    vscode.window.showErrorMessage("The SCL language server stopped. See the PLC Proof output.");
    failures.note("languageServer", `The checks while you type have stopped: ${why}`, { title: "SCL language server: stopped", stage: "verify",
      fixes: [{ label: "Reload the window", icon: "refresh", command: "workbench.action.reloadWindow" }] });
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
      } else if (message.method === "textDocument/publishDiagnostics" && !this.folder) {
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

let looker;
function codeServer(folder) {  // started when an AI first asks
  if (looker?.stopped || looker?.folder !== folder) { looker?.stop(); looker = new LanguageServer(folder); }
  return looker;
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

// The bridge's token is all it takes: who asks is told by the name of the PLC Proof account, which goes with every request.
async function bridgeLogin() {
  if (!bridgeUrl()) await setBridge();
  const url = bridgeUrl();
  if (!url || !await mayGoPlain(url)) return;
  for (let wrong = ""; ;) {
    const token = (await vscode.window.showInputBox({ title: `Connect to ${url}`, password: true, ignoreFocusOut: true,
      prompt: `${wrong}Paste the bridge's token. On the TIA PC, install.exe shows it. Every editor of yours on this machine then uses it.` }))?.trim();
    if (!token) return;
    try { await signIn(url, token); break; } catch (error) {
      if (!/refuses this token|copy it again/.test(error.message)) throw error;
      wrong = "The bridge refuses this token. ";
    }
  }
  vscode.window.showInformationMessage(`Connected to ${url}.`);
  vscode.commands.executeCommand("tiaScl.refreshBridge");
  vscode.commands.executeCommand("tiaScl.refreshProjects");
}

// The bridge's token and the Cloudflare Access keys, those that change. They go to Python on its standard input, and are
// kept when the bridge takes them: they are on no command line and in no log.
const signIn = (url, secret, access = {}) => bridge(["bridge-login", "--url", url], () => {}, JSON.stringify({ secret, ...access }));
let userChanged = () => {}, connecting = false;  // what to start anew with another token; the form is setting the address
async function mayGoPlain(url) {
  const plain = /^http:/i.test(url) && !/^http:\/\/(localhost|127\.0\.0\.1|\[::1\])(:|\/|$)/i.test(url);
  return !plain || await vscode.window.showWarningMessage("Send the token unencrypted?", { modal: true,
    detail: `${url} is not HTTPS: whoever can listen on the network between here and the bridge can read the token.` }, "Send anyway") === "Send anyway";
}
// the form in the side bar's TIA stage
async function bridgeForm(link, { address, secret, access_id, access_secret }) {
  const url = (/^https?:\/\/[^\s/]+(?=\/?$)/i.exec(address) || [])[0];
  if (!url) return { failed: "The bridge's address starts with https:// (or http://) and has no path." };
  if (!await mayGoPlain(url)) return { failed: "Not connected: nothing was sent." };
  try { await signIn(url, secret, { access_id, access_secret }); }
  catch (error) { return { failed: error.message }; }
  connecting = true;
  try { if (url !== bridgeUrl()) await vscode.workspace.getConfiguration("tiaScl").update("bridge", url, vscode.ConfigurationTarget.Global); }
  finally { connecting = false; }
  link.switching = false;
  failures.clear("bridgeLogin");
  await vscode.commands.executeCommand("tiaScl.refreshBridge");
  link.changed.fire();
  vscode.commands.executeCommand("tiaScl.refreshProjects");
  return {};
}

// the answer as a message: no terminal for a question with a short answer
async function bridgeCheck() {
  const url = bridgeUrl();
  if (!url) return void vscode.window.showWarningMessage("Set the bridge URL first (PLC Proof: Set Bridge URL…).");
  let found;
  try { found = await bridge(["bridge-status"], () => {}); }
  catch (error) {
    vscode.window.showErrorMessage(`Bridge check: ${failures.short(error.message)}`);
    return { failed: error.message };
  }
  vscode.commands.executeCommand("tiaScl.refreshBridge");
  const token = { ok: `the token is accepted${found.role ? ` (${found.role})` : ""}`, missing: "its token is missing here",
    wrong: "the bridge refuses the token: it was changed on the TIA PC", untested: "the token is not tested" }[found.token];
  if (found.connected && found.token === "ok") {
    const { holder } = found;
    const turn = holder === undefined ? "" : !holder ? " TIA Portal's turn is free." : ` TIA Portal's turn: ${turnOf(holder, WINDOW)[1]}` +
      (holder.free_in ? `, last used ${holder.idle} s ago; it ends after ${holder.free_in} s without use.` : ".");
    return void vscode.window.showInformationMessage(`Bridge ${url}: connected, ${token}.${turn}`);
  }
  const what = found.connected ? `connected, but ${token}` : `not connected (${found.detail}); ${token}`;
  const action = found.connected ? "Enter the Token…" : undefined;
  vscode.window.showWarningMessage(`Bridge ${url}: ${what}.`, ...(action ? [action] : [])).then(choice => choice && bridgeLogin());
}

// ---- the PLC's settings in the project: two switches, or all of them as a file ----
// --device for the PLC the settings are about, when one is named (needed with several PLCs)
const currentPlc = () => projectFiles.current(projectFiles.folder(), vscode.workspace.getConfiguration("tiaScl").get("device"));
function deviceArgs() {
  const device = currentPlc();
  return device ? ["--device", device] : [];
}

async function settingsJob(context, title, args, after) {
  const projectFile = await chooseProject(context);
  if (!projectFile) return;
  const root = args.includes("--root") || !projectFiles.folder() ? [] : ["--root", projectFiles.folder()];
  const result = await forPlc(device => vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title, cancellable: false },
    progress => bridge([...args, ...root, ...device, "--project", projectFile], message => progress.report({ message }))));
  if (!result) return;
  for (const found of result.findings || []) output.appendLine(`${found.severity}: ${found.message}`);
  if (result.unchanged) return void vscode.window.showInformationMessage(result.partner
    ? `${result.plc} has the S7 connection ${result.id} to ${result.partner} already. PUT and GET use it after a hardware download.`
    : "Nothing changed in the hardware file since the pull.");
  if (!result.saved) {
    const why = (result.findings || []).filter(f => f.severity === "error").map(f => f.message).join("; ").slice(0, 400);
    const failed = `Not saved: the hardware does not compile (${result.errors} error(s)). ${why}`;
    vscode.window.showErrorMessage(failed);
    return { failed };
  }
  after?.(result);
  vscode.window.showInformationMessage(
    `${title}: saved in the project${result.changed ? ` (${result.changed.length} setting(s))` : ""}. The PLC uses it after a hardware download.`,
    "Download hardware now…").then(choice => choice && vscode.commands.executeCommand("tiaScl.download", "hardware"));
}

async function enableSetting(context, what) {
  const putget = what === "putget";
  const detail = putget
    ? "PUT/GET lets anyone who reaches the PLC on the network read and write its data over S7, without a login. "
      + "Needed for S7 monitoring of absolute addresses; OPC UA does not need it.\n\n"
      + "For PUT and GET instructions in this PLC's own program it is not enough: use Add S7 Connection for PUT/GET."
    : "Switches on the PLC's OPC UA server (symbolic access for the watch table and test scripts) and chooses the "
      + "runtime licence the hardware compile asks for (SIMATIC OPC UA S7-1500 small). Guest access, unsecured.";
  const go = putget ? "Enable PUT/GET" : "Enable OPC UA server";
  if (await vscode.window.showWarningMessage(`${go} in the TIA project?`, { modal: true, detail: detail
    + "\n\nThe project is changed and saved (after a backup) only if the hardware then compiles; nothing is downloaded." }, go) !== go) return;
  return settingsJob(context, go, ["enable", what]);
}

// What PUT and GET in the PLC's own program need; enableSetting("putget") is for others that access this PLC.
async function addConnection(context) {
  const ip = text => /^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$/.test(text.trim());
  const partner = await vscode.window.showInputBox({ title: "S7 connection for PUT/GET (1/2): the partner's IP address",
    prompt: "The PLC or PC that this PLC reads from and writes to", placeHolder: "192.168.0.10", ignoreFocusOut: true,
    validateInput: text => ip(text) ? undefined : "an IPv4 address, such as 192.168.0.10" });
  if (!partner) return;
  const id = await vscode.window.showInputBox({ title: "S7 connection for PUT/GET (2/2): the connection's ID",
    prompt: "The same as at ID of PUT and GET: 100 is W#16#100", value: "100", ignoreFocusOut: true,
    validateInput: text => /^((W#)?16#)?(?!0+$)[0-9A-F]{1,3}$/i.test(text.trim()) ? undefined : "hexadecimal, 1 to FFF" });
  if (!id) return;
  const go = "Add S7 connection";
  if (await vscode.window.showWarningMessage(`Add an S7 connection to ${partner.trim()} in the TIA project?`, { modal: true, detail:
    `PUT and GET in the PLC's program use it with the ID W#16#${id.trim().replace(/^.*#/, "").toUpperCase()}. This PLC opens the connection; `
    + "it has no login and is not encrypted. If the partner is an S7-1200 or S7-1500, PUT/GET must be enabled there."
    + "\n\nThe project is changed and saved (after a backup) only if the hardware then compiles; nothing is downloaded." }, go) !== go) return;
  return settingsJob(context, go, ["connection", partner.trim(), "--id", id.trim()]);
}

// The page with the switches, the S7 connections and all other settings (settings.js)
function settingsPanel(context) {
  const root = () => projectFiles.folder() ? ["--root", projectFiles.folder()] : [];
  const job = (title, args) => vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title },
    progress => bridge(args, message => progress.report({ message })));
  return settingsPage.show(context, {
    project: () => chooseProject(context),
    read: async file => {
      const read = await forPlc(device => job("Read the PLC's settings", ["settings-read", ...device, ...root(), "--project", file]));
      if (read) return read;
      throw new Error("no PLC was chosen");
    },
    // --device is the PLC as it was read, named as TIA does: the chosen one may be another by now
    save: async (file, plc, changes, links) => {
      const result = await job("Save the PLC's settings", ["settings-save", "--device", plc, "--project", file, "--changes", JSON.stringify({ changes, links })]);
      for (const found of result.findings || []) output.appendLine(`${found.severity}: ${found.message}`);
      return result;
    },
    own: currentPlc,
    download: plc => vscode.commands.executeCommand("tiaScl.download", "hardware", ...plc ? [plc] : [])
  }, run => failures.guard("settingsPanel", run));
}

async function pullSettings(context) {
  const root = projectFiles.folder();
  if (!root) return void vscode.window.showWarningMessage("Open the folder for the project's files first.");
  const projectFile = await chooseProject(context);
  if (!projectFile) return;
  const result = await forPlc(device => vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Pull project settings" },
    progress => bridge(["settings-pull", ...device, "--project", projectFile, "--root", root], message => progress.report({ message }))));
  if (!result) return;
  await vscode.window.showTextDocument(vscode.Uri.file(result.file));
  vscode.window.showInformationMessage(`${result.settings} settings of ${result.plc} in ${path.relative(root, result.file)}: edit values, then Push Project Settings.`);
}

async function pushSettings(context) {
  const root = projectFiles.folder();
  if (!root || !fs.existsSync(path.join(root, "hardware")))
    return void vscode.window.showWarningMessage("Pull the project settings first (PLC Proof: Pull Project Settings).");
  for (const document of vscode.workspace.textDocuments)
    if (document.uri.fsPath.startsWith(path.join(root, "hardware") + path.sep) && document.isDirty) await document.save();
  return settingsJob(context, "Push project settings", ["settings-push", "--root", root],
    result => result.changed?.forEach(line => output.appendLine(`set ${line}`)));
}

// A project on the bridge's PC: those under its folders, newest first, or a path typed in.
async function pickBridgeProject(title, remembered) {
  let listed = [];
  try { listed = (await bridge(["projects"], () => {})).projects; }
  catch (error) {
    vscode.window.showWarningMessage(`Projects on the TIA PC could not be listed: ${failures.short(error.message)}`);
    failures.note("listProjects", error.message, { title: "List the TIA projects: failed", stage: "tia" });
  }
  const typed = "$(edit) Enter a path on the TIA PC…";
  const picked = await vscode.window.showQuickPick([...listed.map(p => ({ label: path.win32.basename(p), description: p })), { label: typed }],
    { title, placeHolder: "projects under the bridge's folders, newest first" });
  if (!picked) return undefined;
  return picked.label === typed
    ? await vscode.window.showInputBox({ title: "TIA project on the TIA PC", value: remembered || "C:\\Projects\\",
        prompt: "for example C:\\Projects\\Line1\\Line1.ap21" })
    : picked.description;
}

const askProject = async title => bridgeUrl() ? pickBridgeProject(title)
  : (await vscode.window.showOpenDialog({ title, canSelectMany: false, filters: { "TIA Portal project": ["ap21", "ap20", "ap19", "ap18"] } }))?.[0].fsPath;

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
const TIA_JOBS = new Set(["settings-pull", "settings-push", "settings-read", "settings-save", "enable", "connection", "check", "compile", "compare", "pull", "push", "download", "upload", "plcdiff", "config", "build"]);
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

// A message in the corner is only "answered" when somebody closes it, which may be never: it is shown, and not waited for.
// What waited for one kept its job, and with it every later one ("A deploy is running already"). A question is a modal.
const BUSY = "TIA Portal is still working on the last request. Try again when that is done.";
const stillBusy = () => (void vscode.window.showWarningMessage(BUSY), { failed: BUSY });

async function tia(context, command, document, hardware) {
  if (busy) return stillBusy();
  busy = true;
  try {
    const projectFile = await chooseProject(context);
    if (!projectFile) return;
    const args = [command, "--project", projectFile];
    const folder = projectFiles.folder();
    if (folder) args.push("--root", folder);
    if (document) args.push(document.uri.fsPath);
    if (hardware) args.push("--hardware");
    const title = document ? `Check ${path.basename(document.uri.fsPath)} with TIA` : command === "compile" ? hardware ? "Compile the hardware" : "Compile the project" : "Check with TIA";
    const result = await reports.run(context, title, async page => {
      const own = document && folder && projectFiles.read(folder).plcs.length > 1 && projectFiles.plcOf(folder, document.uri.fsPath);  // the file says whose it is
      const run = device => bridge([...args, ...device], page.step);
      const found = own?.name ? await run(["--device", own.name]) : await forPlc(run);
      if (!found) return page.verdict(false, "Not done: no PLC was chosen.");
      const same = hardware && !found.errors && found.messages.some(m => /hardware was not compiled/i.test(m.text));  // TIA compiles it only after a change
      show(page, found, projectFile, same ? "The hardware did not change since it was compiled, so there was nothing to do: it is ready to be downloaded." : "Nothing was saved.", "Compiler");
      return found;
    });
    return result;
  } catch (error) {
    output.appendLine(error.message);
    vscode.window.showErrorMessage(`TIA: ${failures.short(error.message)}`);
    return { failed: error.message };
  } finally {
    busy = false;
  }
}

// ---- the project as files: pull and push ----
const under = (root, relative) => vscode.Uri.file(path.join(root, ...relative.split("/")));
const shown = (root, relative) => vscode.Uri.file(projectFiles.real(root, relative));  // to open: a library's file where it is
const diff = (left, right, title) => vscode.commands.executeCommand("vscode.diff", left, right, title, { preview: false });

// A job for one PLC: run(["--device", name]). Which one is asked for when the folder or the TIA project has several and
// none is chosen, or the chosen one is not among them. undefined when the person picks none.
async function forPlc(run) {
  const { plcs } = projectFiles.read(projectFiles.folder());
  if (plcs.length > 1 && !deviceArgs().length && !await selectPlc(undefined, false)) return;
  try { return await run(deviceArgs()); }
  catch (error) {
    const names = /(?:several PLCs \(|has these PLCs: |(?:in the project|into this folder); it has: )([^);]+)/.exec(error.message)?.[1].split(", ");
    if (!names || names[0] === "none") throw error;
    // a PLC of the folder that has another name in TIA: asked once, then the project file knows it
    const root = projectFiles.folder(), own = fs.existsSync(path.join(root, "plc-project.json")) && (deviceArgs()[1] || plcs.length === 1 && plcs[0].name);
    const link = own && plcs.some(p => p.name === own) && !names.includes(own);
    const name = await vscode.window.showQuickPick(names, link ? { title: `Which PLC of the TIA project is ${own}?`, placeHolder: "Asked once: it is kept in plc-project.json" }
      : { title: "Which PLC of the TIA project?", placeHolder: "there are several, and this is done to one" });
    if (!name) return;
    if (link) {
      await bridge(["project", "--root", root, "--plc", own, "--tia", name], () => {});
      return run(["--device", own]);
    }
    if (plcs.length > 1 && plcs.some(p => p.name === name)) await selectPlc(name, false);
    else await vscode.workspace.getConfiguration("tiaScl").update("device", name, vscode.ConfigurationTarget.Workspace);
    return run(deviceArgs());
  }
}

// Runs one bridge command that needs the project and the open folder, one at a time.
// "step": told of the progress instead of a notification (a result page is open).
// "filesOnly": a compare that leaves the PLC out, also when its address is known
async function sync(context, title, command, extra = [], step, filesOnly) {
  const projectFile = await chooseProject(context);
  if (!projectFile) return;
  const args = [command, "--project", projectFile, "--root", projectFiles.folder()];
  const job = device => {
    const ip = command === "compare" && !filesOnly && context.workspaceState.get("ip");
    const words = [...args, ...device, ...(ip ? ["--address", ip] : []), ...extra];
    return step ? bridge(words, step) : vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title },
      progress => bridge(words, message => progress.report({ message })));
  };
  const result = command === "push" ? await job([]) : await forPlc(job);
  return result && { result, projectFile };
}

async function guarded(work) {
  if (!projectFiles.folder()) return void vscode.window.showWarningMessage("Open the folder for the project's files first.");
  if (busy) return stillBusy();
  busy = true;
  try {
    return await work(projectFiles.folder());
  } catch (error) {
    output.appendLine(error.message);
    vscode.window.showErrorMessage(`TIA: ${failures.short(error.message)}`);
    return { failed: error.message };
  } finally {
    busy = false;
    refresh();
  }
}

// "quiet": the caller shows the conflicts
const pull = (context, quiet) => guarded(async root => {
  if (!await vscode.workspace.saveAll(false)) return;  // pull must see what you typed
  const done = await sync(context, "Pulling from TIA Portal", "pull");
  if (!done) return;
  compared = new Map();
  const report = done.result;
  const words = { added: "added", updated: "updated", kept: "changed here, kept", conflicts: "changed on both sides",
    gone: "no longer in TIA, file kept", skipped: "not exported" };
  for (const [key, label] of Object.entries(words)) for (const line of report[key]) output.appendLine(`${label}: ${line}`);
  const summary = Object.entries(words).filter(([key]) => report[key].length).map(([key, label]) => `${report[key].length} ${label}`).join(", ");
  const own = deviceArgs()[1], left = report.skipped.slice(0, 3).join(" \u00b7 ");
  vscode.window.showInformationMessage(`TIA project \u2192 ${own || "your files"}: ${summary || "nothing changed"}.${left ? ` Not exported: ${left}` : ""}`);
  for (const file of quiet ? [] : report.conflicts.slice(0, 5)) {
    await diff(under(root, `.tia-sync/theirs/${file}`), shown(root, file), `${path.basename(file)}: TIA ↔ yours`);
  }
  return report;
});

// "files": push just these (they must be under tia-source and changed); otherwise ask which.
// "agreed": whoever calls has the person's consent already (Deploy); "all": to what is deleted in TIA too.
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
  if (!testing && agreed !== "all" && (!agreed || doomed.length) && await vscode.window.showWarningMessage(
    `Push ${picked.length} file${picked.length > 1 ? "s" : ""} into the TIA project and save it?`,
    { modal: true, detail: `${doomed.length ? `DELETED from the TIA project, because the file is gone:\n${doomed.join("\n")}\n\n` : ""}A backup covers the project, which is saved only if it compiles. Nothing is downloaded to a PLC.` },
    "Push and save") !== "Push and save") return;
  const paths = picked.map(file => under(root, file).fsPath);
  return reports.run(context, "Push into the TIA project", async page => {
  let done = await sync(context, "Pushing to TIA Portal", "push", paths, page.step);
  if (!done) return;
  let result = done.result;
  if (result.refused) {  // found offline: TIA was not opened
    const first = result.findings.slice(0, 6).map(f => `${path.basename(f.file)}:${f.line}: ${f.message}`).join("\n");
    if (testing || await vscode.window.showWarningMessage(`Not sent: the offline check found ${result.errors} error${result.errors > 1 ? "s" : ""}.`,
      { modal: true, detail: `${first}${result.errors > 6 ? `\n\u2026 and ${result.errors - 6} more` : ""}\n\nTIA would refuse this or not compile it. Nothing was changed in the project.` }, "Send Anyway") !== "Send Anyway") {
      show(page, result, done.projectFile, "Not sent to TIA. Nothing was changed.", "Offline check before the push");
      return result;
    }
    paths.unshift("--unchecked");
    done = await sync(context, "Pushing to TIA Portal", "push", paths, page.step);
    result = done.result;
  }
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
const compare = (context, chosen, quiet, filesOnly) => guarded(async root => {
  if (!await vscode.workspace.saveAll(false)) return;
  const done = await sync(context, "Comparing with the TIA project", "compare", [], undefined, filesOnly);
  if (!done) return;
  const rows = done.result.rows;
  const word = { tia: "T", "only-tia": "T", both: "C" };
  compared = new Map(rows.filter(r => r.file && word[r.status]).map(r => [under(root, r.file).fsPath.toLowerCase(), word[r.status]]));
  const relative = chosen?.map(file => path.relative(root, file).split(path.sep).join("/"));
  const plc = done.result.plc;
  chain.plc = plc && !plc.error ? plc.differences === 0 : undefined;
  if (!quiet) paintCompare(context, { root, rows, chosen: relative, plc, station: done.result.station });
  return done.result;
});

// After something was sent: do the files, the TIA project and the PLC agree? The PLC is held against the TIA project
// (TIA cannot hold it against files), so both comparisons together say what it runs.
function agreement(found, ip) {
  if (!found || found.failed) return { ok: false, text: `the comparison afterwards did not happen${found?.failed ? `: ${failures.short(found.failed)}` : ""}` };
  const differ = found.rows.filter(r => !["same", "skipped"].includes(r.status)).map(r => r.name), skipped = found.rows.filter(r => r.status === "skipped").length;
  const wrong = [];
  if (differ.length) wrong.push(`your files and the TIA project differ in ${differ.length} object(s): ${differ.slice(0, 10).join(", ")}${differ.length > 10 ? ", \u2026" : ""}`);
  if (!found.plc || found.plc.error) wrong.push(`the PLC could not be compared${found.plc?.error ? `: ${found.plc.error}` : ""}`);
  else if (found.plc.differences) wrong.push(`the PLC at ${ip} differs from the TIA project in ${found.plc.differences} object(s)`);
  if (wrong.length) return { ok: false, loaded: !!found.plc && !found.plc.error && !found.plc.differences, text: wrong.join("; ") };
  return { ok: true, text: `your files = TIA project = PLC at ${ip} (${found.rows.length - skipped} objects${skipped ? `, ${skipped} not comparable` : ""})` };
}

// The checksum of the sources that the program itself holds (python/source_version.py): what the PLC says it runs, against
// the files. Nothing when the program has none; {ok: undefined} when the PLC was not read.
let valuesOf;  // (PLC's name) -> where the PLC's values are read, as the Monitor does it: set in views()
async function sourceVersion(name, wait = 0) {
  const root = projectFiles.folder(), device = name ? ["--device", name] : [], from = await valuesOf?.(name);
  const said = await bridge(["source-version", "--root", root, ...device, ...(from ? ["--source", from.url, "--wait", String(wait)] : [])], () => {});
  if (!said.there) return { ...said, text: "" };
  const text = said.same ? `the PLC says it runs the source version ${said.plc}, that of your files`
    : said.same === false ? `the PLC says it runs the source version ${said.plc || "(empty)"}, your files are ${said.files}${said.plc ? "" : ": is it in RUN?"}`
      : `the source version of your files is ${said.files}; the PLC's was not read${said.why ? `: ${failures.short(said.why)}` : from ? "" : ": it has no address yet"}`;
  chain.version = { name, ok: said.same ?? undefined, text, at: new Date().toTimeString().slice(0, 5) };  // the Project section shows it
  return { ...said, ok: said.same ?? undefined, text };
}
// after a download: with what was compared, what the PLC itself says. It never turns a good comparison into a failure
// unless the PLC answers with another version
async function withVersion(checked, name) {
  if (!checked.ok) return checked;
  try {
    const said = await sourceVersion(name, 20);
    return said.there ? { ...checked, ok: said.ok !== false, text: `${checked.text}; ${said.text}` } : checked;
  } catch (error) { return { ...checked, text: `${checked.text}; the source version was not read: ${failures.short(error.message)}` }; }
}

// Before every download: it sends what the TIA project holds, so the files are compared with it first. With differences
// the download waits in the compare window, where they are resolved and it is continued or given up.
// gate: {what, plc, name, ip, anyway}. Returns {differ: names, waits}, or nothing when the comparison did not happen.
let waiting;  // the download that waits: gate and the PLC it was compared for
async function beforeDownload(context, gate) {
  waiting = undefined;
  const found = await compare(context, undefined, true, true);
  if (!found || found.failed) return found;
  const differ = found.rows.filter(r => !["same", "skipped"].includes(r.status));
  const waits = !!differ.length && !gate.anyway;
  if (waits) {
    waiting = { ...gate, device: deviceArgs()[1] };
    paintCompare(context, { root: projectFiles.folder(), rows: found.rows, station: found.station });
  }
  return { differ: differ.map(r => r.name), lacking: differ.filter(r => r.status === "gone").length, waits };
}

// "Continue" and "Cancel" of the waiting download. It compares once more before it asks.
function passGate(context, view, go) {
  const gate = waiting, differs = view.rows.some(r => !["same", "skipped", "removed"].includes(r.status));
  waiting = undefined;
  paintCompare(context, view);
  if (go && gate) return vscode.commands.executeCommand("tiaScl.download", gate.what, gate.plc, differs ? "anyway" : undefined);
}

// The files against a project that is not theirs: an upload from the PLC, a colleague's copy. Only the files can change.
const compareOther = (context, projectFile, label, side) => guarded(async root => {
  if (!await vscode.workspace.saveAll(false)) return;
  const result = await forPlc(device => vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: `Comparing your files with ${label}` },
    progress => bridge(["compare", "--other", "--project", projectFile, "--root", root, ...device], message => progress.report({ message }))));
  if (!result) return;
  paintCompare(context, { root, rows: result.rows, other: { projectFile, label, side: side || "Other project" } });
  return result;
});

// view: {root, rows, chosen, plc, other}: the comparison on screen, drawn anew after each choice
const paintCompare = (context, view) => (typed(view.rows, view.root, file => shown(view.root, file).fsPath, view.other), compareView.show(context, view.rows, view.chosen, message => answer(context, view, message), view.plc, view.other, view.decided,
  { there: `TIA project ${path.win32.basename(vscode.workspace.getConfiguration("tiaScl").get("project") || context.workspaceState.get("project") || "")}`, station: view.station, ip: view.other ? undefined : context.workspaceState.get("ip"), own: projectFiles.plcOf(view.root, shown(view.root, view.rows.find(r => r.file && !r.library)?.file || "").fsPath)?.name, check: view.check, undo: view.undo?.files, gate: !view.other && waiting?.device === deviceArgs()[1] ? waiting : undefined }));
// what each object is, from its versions; one that is gone since stays what it was
const typed = (rows, root, mine, other) => {
  for (const row of rows) {
    const now = row.file ? compareView.kindOf(row, [mine(row.file), under(root, `.tia-sync/${other ? "compare-other" : "compare"}/${row.file}`).fsPath]) : {};
    row.type = now.type || row.type || "";
    row.language = now.language || row.language || "";
  }
};

// objects decided: [{file, side}], side "tia", "mine", "merged" or "delete". What was there can be put back (view.undo).
async function carry(context, view, items, merged) {
  const { root, other } = view, rowOf = file => view.rows.find(r => r.file === file);
  view.decided ||= new Set();
  const text = file => { try { return fs.readFileSync(file, "utf8"); } catch { return null; } };
  const kept = [...new Set([`.tia-sync/manifest.json`, ...items.flatMap(({ file }) => [`.tia-sync/base/${file}`, `.tia-sync/theirs/${file}`])])].map(f => under(root, f).fsPath)
    .concat(items.map(({ file }) => shown(root, file).fsPath));
  const undo = { was: new Map(kept.map(f => [f, text(f)])), rows: view.rows.map(r => ({ ...r })), decided: new Set(view.decided), files: 0 };
  // your file stays: nothing to note down against another project, nor for what TIA does not have
  const idle = ({ file, side }) => side === "mine" && (other || ["only-here", "gone"].includes(rowOf(file)?.status));
  const settled = items.filter(idle).map(({ file }) => ({ file, status: rowOf(file).status }));
  const failed = await guarded(async () => {
    for (const side of ["tia", "mine", "merged", "delete"]) {
      const files = items.filter(i => i.side === side && !idle(i)).map(i => i.file);
      if (files.length) settled.push(...(await bridge(["settle", "--root", root, "--take", side, ...(other ? ["--other"] : []), ...(merged ? ["--merged", merged] : []), ...files], () => {})).settled);
    }
  });
  for (const { file, status, now, error } of settled) {
    if (error) { output.appendLine(`${file}: ${error}`); continue; }
    const row = rowOf(file);
    view.decided.add(file);
    if (now) undo.was.set(under(root, now).fsPath, null);
    Object.assign(row, { status, absent: !fs.existsSync(shown(root, now || file).fsPath) });
    if (!other) {
      if (!["both", "tia", "only-tia"].includes(status)) compared.delete(under(root, file).fsPath.toLowerCase());
      if (view.chosen && compareView.sendable(row)) view.chosen = [...view.chosen, file];
    }
  }
  undo.now = new Map([...undo.was.keys()].map(f => [f, text(f)]));
  undo.files = [...undo.was].filter(([f, was]) => !f.includes(`${path.sep}.tia-sync${path.sep}`) && was !== undo.now.get(f)).length;
  if (undo.files) { view.undo = undo; view.check = await checkOwn(root, view); }
  const wrong = settled.filter(s => s.error);
  if (wrong.length) vscode.window.showWarningMessage(`${wrong.length} not done: ${wrong.slice(0, 3).map(s => `${path.basename(s.file)}: ${s.error}`).join("; ")}`);
  paintCompare(context, view);
  refresh();
  return failed?.failed ? failed : { ...settled[0], settled };
}
const settle = (context, view, file, side, merged) => carry(context, view, [{ file, side }], merged);

// the offline check of the PLC that is compared: blocks taken from one side may need others from it
async function checkOwn(root, view) {
  try {
    const plc = projectFiles.plcOf(root, shown(root, view.rows.find(r => r.file && !r.library)?.file || "").fsPath);
    const { findings } = await bridge(["audit", "--root", root], () => {});
    return { errors: findings.filter(f => (f.severity === "error" || / is not (in the project|a DB of this folder)/.test(f.message)) && (!plc || projectFiles.inside(plc.folder, f.file)))
      .map(f => ({ file: path.basename(f.file), line: f.line, message: f.message })) };
  } catch (error) { output.appendLine(`offline check: ${error.message}`); }
}

// the last choices taken back, unless a file was edited since
async function undoLast(context, view) {
  const { was, now, rows, decided } = view.undo, text = file => { try { return fs.readFileSync(file, "utf8"); } catch { return null; } };
  if (!await vscode.workspace.saveAll(false)) return;
  const edited = [...now].filter(([file, then]) => text(file) !== then).map(([file]) => path.basename(file));
  if (edited.length) vscode.window.showWarningMessage(`Not undone: ${edited.slice(0, 3).join(", ")} changed since. The files as they were are in .tia-sync/replaced.`);
  else {
    for (const [file, old] of was) {
      if (old === null) fs.rmSync(file, { force: true });
      else if (old !== now.get(file)) { fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, old); }
    }
    Object.assign(view, { rows, decided });
    view.check = await checkOwn(view.root, view);
  }
  view.undo = undefined;
  paintCompare(context, view);
  refresh();
  return { undone: !edited.length };
}

// "Synchronize": every object with something to do, after one question. Your files first, then the TIA project.
async function applyAll(context, view, items) {
  if (!await vscode.workspace.saveAll(false)) return;
  const { root, other } = view, rowOf = i => view.rows.find(r => r.file === i.file);
  const known = items.filter(i => rowOf(i) && compareView.operations(rowOf(i), other).some(o => o[0] === i.side && o[0] !== "none"));
  const of = (word, side, test = () => true) => { const list = known.filter(i => i.side === side && test(i)); return list.length ? `${word} (${list.length}): ${list.slice(0, 12).map(i => rowOf(i).name).join(", ")}${list.length > 12 ? ", \u2026" : ""}` : ""; };
  const there = i => fs.existsSync(shown(root, i.file).fsPath);
  const mine = [of("Replace", "tia", there), of("Add", "tia", i => !there(i)), of("Delete", "delete"), of("Keep as it is", "mine")].filter(Boolean), tia = [of("Write", "push"), of("DELETE", "drop")].filter(Boolean);
  if (!known.length) return paintCompare(context, view);
  if (known.every(i => i.side === "mine")) return carry(context, view, known);  // nothing changes
  // allowed, as the person may well mean it, but said in so many words: nothing of the program would be left
  const drops = known.filter(i => i.side === "drop"), there_ = view.rows.filter(r => r.file && !["only-here", "gone", "removed", "skipped"].includes(r.status));
  const empties = drops.length > 1 && drops.length >= there_.length && !known.some(i => i.side === "push")
    && `THIS DELETES EVERY OBJECT of the program in the TIA project (${drops.length}) and writes none of your files into it. A download after it empties the PLC too.`;
  const detail = [empties, mine.length && `YOUR FILES\n${mine.join("\n")}\nWhat is replaced or deleted is kept in .tia-sync/replaced, and Undo puts it back.`,
    tia.length && `TIA PROJECT\n${tia.join("\n")}\nIt is backed up first, and saved only if it compiles.`, "Nothing is downloaded to a PLC."].filter(Boolean).join("\n\n");
  if (context.extensionMode !== vscode.ExtensionMode.Test && await vscode.window.showWarningMessage("Synchronize?", { modal: true, detail }, "Synchronize") !== "Synchronize") return paintCompare(context, view);
  const sends = known.filter(i => ["push", "drop"].includes(i.side));
  // sent although TIA's version is another one: noted as decided, or the push would refuse it
  const local = [...known.filter(i => !sends.includes(i)), ...sends.filter(i => ["both", "tia", "only-tia"].includes(rowOf(i).status)).map(i => ({ file: i.file, side: "mine" }))];
  const done = local.length ? await carry(context, view, local) : undefined;
  if (!sends.length || done?.failed) return done;
  const wrong = new Set(done?.settled.filter(s => s.error).map(s => s.file));
  const result = await push(context, sends.filter(i => !wrong.has(i.file)).map(i => under(root, i.file).fsPath), true, "all");
  if (!result?.saved) return paintCompare(context, view), result && { ...result, settled: done?.settled };
  await compare(context);
  return { ...result, settled: done?.settled };
}

async function decide(context, view, { side, file, text }) {
  const { root, other } = view, mine = shown(root, file), name = path.basename(mine.fsPath);
  if (!await vscode.workspace.saveAll(false)) return;
  if (side === "text") {  // put together in the panel, from the file as it was shown
    if (view.loaded?.get(file) !== fs.readFileSync(mine.fsPath, "utf8")) {
      vscode.window.showWarningMessage(`${name} was changed since it was shown, so it was not replaced. It is shown anew.`);
      return paintCompare(context, view);
    }
    const result = under(root, `.tia-sync/merge/result/${file}`).fsPath;
    fs.mkdirSync(path.dirname(result), { recursive: true });
    fs.writeFileSync(result, text);
    return settle(context, view, file, "merged", result);
  }
  if (side === "merge") {
    const ready = merging.waiting(mine.fsPath);
    if (ready) {
      const choice = await vscode.window.showInformationMessage(`${name} was merged already, and not used yet.`, "Use Merged Text", "Merge Again");
      if (choice === "Use Merged Text") return merging.use(ready);
      if (!choice) return;
    }
    const files = await guarded(() => bridge(["merge", "--root", root, ...(other ? ["--other"] : []), file], () => {}));
    if (!files || files.failed) return files;
    return merging.merge(files, { mine: "Your file", theirs: other ? other.label : "TIA project" }, result => settle(context, view, file, "merged", result));
  }
  const row = view.rows.find(r => r.file === file);
  if (side === "tia" && ["here", "both"].includes(row?.status) && !row.absent && context.extensionMode !== vscode.ExtensionMode.Test && await vscode.window.showWarningMessage(
    `Replace your ${name}?`, { modal: true, detail: `What you changed in it goes away. The file as it is now is kept in .tia-sync/replaced/${file}.` }, "Replace") !== "Replace") return paintCompare(context, view);
  return settle(context, view, file, side);
}

async function answer(context, view, message) {
  const { root, other } = view;
  if (message.select) {
    const row = view.rows.find(r => r.file === message.select), mine = shown(root, row.file);
    try { (view.loaded ||= new Map()).set(row.file, fs.readFileSync(mine.fsPath, "utf8")); } catch { /* not here */ }
    const detail = await merging.detail(row, { mine, theirs: under(root, `.tia-sync/${other ? "compare-other" : "compare"}/${row.file}`), base: under(root, `.tia-sync/base/${row.file}`) },
      { mine: "Your file", theirs: other ? other.label : "TIA project", short: other ? other.side === "PLC" ? "the PLC's" : "theirs" : "TIA's" });
    return compareView.post({ detail });
  }
  if (message.gate) return passGate(context, view, message.gate === "go");
  if (message.apply) return applyAll(context, view, message.apply);
  if (message.undo) return view.undo && undoLast(context, view);
  if (message.side) return decide(context, view, message);
  if (message.diff) {
    const theirs = under(root, `.tia-sync/${other ? "compare-other" : "compare"}/${message.diff}`), mine = shown(root, message.diff);
    if (!fs.existsSync(mine.fsPath)) return vscode.window.showTextDocument(theirs, { preview: true });
    if (!fs.existsSync(theirs.fsPath)) return vscode.window.showTextDocument(mine, { preview: true });
    return merging.show(theirs, mine, `${path.basename(mine.fsPath)}: ${other ? other.label : "TIA project"} ↔ your file`, message.diff);
  }
  if (message.files) return compare(context);
  if (message.again) return other ? compareOther(context, other.projectFile, other.label, other.side) : compare(context);
  if (message.more) return compareMerge(context);
  if (message.plc) return comparePlc(context);
  if (message.deploy) return deploy(context);
  if (message.other) return vscode.commands.executeCommand("tiaScl.download");  // which one is asked; compared first
  if (message.load) {  // the download asks before it touches the PLC
    const several = projectFiles.read(root).plcs.length > 1;
    const sent = await vscode.commands.executeCommand("tiaScl.download", "changes", several ? deviceArgs()[1] : undefined);
    if (!sent || sent.failed) return compareView.post({ idle: true });  // not confirmed, or failed: the side bar says why
    if (sent.waiting) return;
    const found = sent.checked?.found;  // compared at the end of the download: shown, not asked again
    return found?.rows ? paintCompare(context, { root, rows: found.rows, plc: found.plc, station: found.station }) : compare(context);
  }
  if (message.pull) await pull(context);
  else if (message.push?.length) {
    const result = await push(context, message.push.map(file => under(root, file).fsPath), true);
    if (!result) return;
  } else return;
  return compare(context);  // show what is left
}

// ---- one place to compare and merge the software: files, TIA project, PLC ----
async function compareMerge(context, wanted) {
  const ip = context.workspaceState.get("ip"), last = context.workspaceState.get("lastUpload");
  const ways = [
    { id: "project", label: "Your files \u2194 TIA project", detail: "Every block, type and tag table. Merge, take a side, pull or push." },
    { id: "plc", label: `Your files \u2194 PLC${ip ? ` ${ip}` : ""}`, detail: "Uploads the PLC's code into a new TIA project, then shows it line by line. The PLC is only read." },
    ...(last ? [{ id: "last", label: `Your files \u2194 last upload from ${last.ip}`, detail: `${last.when}: no new upload` }] : []),
    { id: "online", label: "TIA project \u2194 PLC", detail: "Which objects differ. TIA does not say how." },
    { id: "other", label: "Your files \u2194 another TIA project\u2026", detail: "A colleague's copy, or a backup. That project is not changed." }];
  const way = typeof wanted === "string" ? wanted : (await vscode.window.showQuickPick(ways, { title: "Compare and merge software", placeHolder: "Nothing changes until you decide" }))?.id;
  if (way === "project") return compare(context);
  if (way === "online") return comparePlc(context);
  if (way === "plc") return vscode.commands.executeCommand("tiaScl.upload", undefined, "compare");
  if (way === "last") return compareOther(context, last.project, `PLC ${last.ip} (${last.when})`, "PLC");
  if (way !== "other") return;
  const file = await askProject("TIA project to compare your files with");
  return file && compareOther(context, file, path.win32.basename(file));
}

// ---- the PLC against the project: resolve by download or upload, then go on to the files ----
const comparePlc = context => guarded(async () => {
  if (!context.workspaceState.get("ip")) await vscode.commands.executeCommand("tiaScl.setTarget");
  const ip = context.workspaceState.get("ip");
  if (!ip) return;
  const projectFile = await chooseProject(context);
  if (!projectFile) return;
  const report = await forPlc(device => vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Comparing the PLC with the project" },
    progress => bridge(["plcdiff", "--root", projectFiles.folder(), ...device, "--project", projectFile, "--address", ip], message => progress.report({ message }))));
  if (!report) return;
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
  if (done?.waiting) return;  // it goes on in the compare window of the files
  if (!done || done.failed || done.errors) return again();  // declined or failed: the page as it was
  const now = await comparePlc(context);
  if (now && !now.failed && !now.error && !now.differences?.length) await compare(context);  // resolved: on to the files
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
// TIA's own sentence out of a failed import: the rows that name the cause, without the wrapper's words around them
const tiaSays = message => { const text = String(message).replace(/\s+/g, " "), rows = text.match(/(Row \d+: .*?|Interface: .*?|Data type .*?)(?= {1,}(?:Interface:|Row \d|\d+ errors?,|Import of)|$)/gi); return (rows ? rows.join("; ") : text).slice(0, 300); };
// What a person just allowed for one download, in the question that an AI's deploy asks before it changes anything: the
// download that follows does not ask the same again. For that target only, and only once.
let agreed;
const agreedTo = (ip, project) => {
  const held = agreed;
  agreed = undefined;
  return !!held && held.ip === ip && held.project === project;
};
// Deploy, asked for by an AI's tool (mcptools.js). One question, with everything that will be done; only a person can answer it.
async function askDeploy(context, { root, ip, mine, lost, project, plc }) {
  const list = rows => rows.slice(0, 20).map(r => r.name).join(", ") + (rows.length > 20 ? ` and ${rows.length - 20} more` : "");
  const sent = mine.filter(r => !lost.includes(r));
  const held = () => JSON.stringify(mine.map(r => { try { return fs.readFileSync(under(root, r.file).fsPath, "base64"); } catch { return null; } }));
  const before = held();
  const yes = await jobs.asking("An AI asks to deploy: answer in the dialog", () => vscode.window.showWarningMessage(
    `An AI assistant asks to deploy${plc ? ` ${plc}` : ""} to the PLC at ${ip}`, { modal: true, detail:
      (sent.length ? `Into the TIA project, which is compiled and saved: ${list(sent)}\n\n` : "") +
      (lost.length ? `DELETED from the TIA project, because the file is gone: ${list(lost)}\n\n` : "") +
      `Then the software changes are downloaded to the PLC at ${ip}. The CPU may stop and is started again. What it runs now is replaced.\n\n` +
      `TIA project: ${project}\nThrough: ${context.workspaceState.get("pcInterface") || "asked next"}\n\nThe files passed PLC Proof's check and the project's test scripts, if it has any, just before.` }, "Deploy"));
  if (yes !== "Deploy") return "the person did not allow it. Nothing was changed";
  if (held() !== before) return "a file changed while the question was open, so the answer was for something else. Nothing was changed";
  agreed = { ip, project };
}
// ai: an AI's tool asked for it, no person pressed a button
async function deploy(context, plc, ai) {
  if (deploying) {
    const now = jobs.view("deploy");
    vscode.window.showWarningMessage(`A deploy is running already${now?.text ? `: ${now.text}` : "."}`, "Show Jobs").then(show => show && vscode.commands.executeCommand("tiaScl.jobs"));
    return ai ? { deployed: false, why: "a deploy is running already" } : undefined;
  }
  if (busy) return stillBusy();  // a compare or a push runs: not begun, so nothing is left half done
  deploying = true;
  try {
    const root = projectFiles.folder();
    if (!root) return void vscode.window.showWarningMessage("Open the folder for the project's files first.");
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
    jobs.phase("compare");
    page.step("Comparing files, project and PLC…");
    let found = await look(false);
    if (!found) return;
    const names = status => found.rows.filter(r => status.includes(r.status)).map(r => r.name);
    if (names(["tia", "only-tia", "both"]).length) return stopped(`the TIA project was changed (${names(["tia", "only-tia", "both"]).join(", ")}). Pull or merge first.`);
    // deleted there: not sent again unasked, and a download without them is not "this version"
    const lacking = names(["gone"]);
    if (lacking.length) {
      await compare(context);
      return stopped(`the TIA project no longer has ${lacking.length} of your objects (${lacking.slice(0, 10).join(", ")}${lacking.length > 10 ? ", \u2026" : ""}). ` +
        `In the compare window press "Write ${lacking.length > 1 ? `all ${lacking.length}` : "it"} back to TIA", then Deploy again.`);
    }
    let mine = found.rows.filter(r => ["here", "only-here", "deleted"].includes(r.status));
    // nothing of yours to push, but what TIA changed was pulled since: the version in the program is that of before
    if (!mine.length && (await bridge(["source-version", "--root", root, ...(chosen.name ? ["--device", chosen.name] : []), "--refresh"], () => {})).changed) {
      found = await look(false);
      if (!found) return;
      mine = found.rows.filter(r => ["here", "only-here", "deleted"].includes(r.status));
    }
    const stuck = mine.filter(r => !compareView.sendable(r));
    if (stuck.length) return stopped(`${stuck.map(r => r.name).join(", ")} cannot be pushed from a file.`);
    if (found.plc?.error) return stopped(found.plc.error);
    if (ai && (mine.length || found.plc?.differences > 0)) {
      const no = await askDeploy(context, { root, ip, mine, lost: mine.filter(r => r.status === "deleted"), plc: chosen.name || deviceArgs()[1],
        project: vscode.workspace.getConfiguration("tiaScl").get("project") || context.workspaceState.get("project") });
      if (no) return stopped(no);
    }
    if (mine.length) {
      jobs.phase("push");
      const pushed = await push(context, mine.map(r => under(root, r.file).fsPath), true, ai ? "all" : true);  // "all": the deleted ones were in the question
      if (!pushed?.saved) {
        page.verdict(false, "Not deployed: the push did not save the project. Nothing was sent to the PLC.");
        const wrong = (pushed?.findings || []).filter(f => f.severity === "error"), at = f => f.file ? `${path.basename(f.file)}:${f.line}: ` : "";
        return { deployed: false, why: pushed?.failed ? `the push failed: ${failures.short(pushed.failed)}` : `the push did not save the project, and the PLC is unchanged${wrong.length ? `. TIA refused ${wrong.length}: ${wrong.slice(0, 8).map(f => at(f) + tiaSays(f.message)).join(" | ")}` : ""}` };
      }
      found = await look(false);
      if (!found) return;
      if (found.plc?.error) return stopped(found.plc.error);
    }
    // the PLC is only written to when TIA says it differs
    if (!(found.plc?.differences > 0)) {
      if (found.plc?.differences !== 0) return stopped("the PLC could not be compared");
      const held = await withVersion(agreement(found, ip), chosen.name);
      if (!held.ok) return stopped(held.text);
      page.verdict(true, `Nothing to download. Compared: ${held.text}.`);
      return { deployed: true, downloaded: false };
    }
    const sent = await vscode.commands.executeCommand("tiaScl.download", "changes", chosen.name, true);  // asks first; compared above
    chain.plc = undefined;
    if (!sent || sent.failed || sent.errors) {
      refresh();
      const why = !sent ? "the download was not confirmed. Your files are in the TIA project; the PLC is unchanged" : sent.failed ? failures.short(sent.failed) : "the download failed: see what TIA says";
      page.verdict(false, `Not deployed: ${why.replace(/\.$/, "")}.`);
      return { deployed: false, why };
    }
    jobs.phase("check");
    page.step("Comparing files, project and PLC again…");
    const checked = await withVersion(agreement(await look(false), ip), chosen.name);
    if (!checked.ok) {
      page.verdict(false, `Downloaded, but ${checked.text}.`, true);
      return { deployed: false, why: checked.text };
    }
    page.verdict(true, `Deployed and compared: ${checked.text}.`);
    return { deployed: true };
    });
  } catch (error) {
    output.appendLine(error.message);
    vscode.window.showErrorMessage(`TIA: ${failures.short(error.message)}`);
    return { failed: error.message };
  } finally {
    deploying = false;
    agreed = undefined;
    refresh();
  }
}

// ---- code from elsewhere goes through the TIA source: the only place that is pushed ----
// A click on a row that was just being drawn anew comes without its file. The file in the editor is another one: not taken.
const lost = args => args.length && !args[0]
  && (vscode.window.showWarningMessage("The list was just being updated, so the file you clicked is not known. Nothing was done: click again."), { again: true });
const uriOf = target => target instanceof vscode.Uri ? target : target?.path ? vscode.Uri.file(target.path)
  : vscode.window.activeTextEditor?.document.uri;

// Copies the blocks of a file (or of every file of a folder) into tia-source. Returns the files there.
const stage = (context, target, answer) => guarded(async root => {
  const source = uriOf(target)?.fsPath;
  if (!source) return void vscode.window.showWarningMessage("Open or select a source file first.");
  if (!await vscode.workspace.saveAll(false)) return;
  const staged = [];
  for (const file of filesUnder(source)) {
    let result = await forPlc(device => bridge(["stage", "--root", root, ...device, file], () => {}));
    if (!result) return;
    const into = ["stage", "--root", root, ...deviceArgs()];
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
  if (!file || !root) return void vscode.window.showWarningMessage("Open a folder and select a file first.");
  const inSource = !path.relative(path.join(root, sourceFolder(root)), file).startsWith("..");
  const inLibrary = !path.relative(libraryFolder(), file).startsWith("..");
  if (!inSource && !inLibrary) {
    return void vscode.window.showWarningMessage("Only the TIA source and the library are pushed. Send this file to the TIA source first.");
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
  if (!root) return void vscode.window.showWarningMessage("Open a folder: the project's source files are kept there.");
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
  if (!file) return void vscode.window.showWarningMessage(`${message.edit.name} has no source file: LAD, FBD, GRAPH and protected blocks are not pulled.`);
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
  const command = (name, run) => context.subscriptions.push(failures.command(name, async (...args) => {
    try { return await run(...args); } catch (error) {
      output.appendLine(error.message);
      vscode.window.showErrorMessage(failures.short(error.message));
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
    if (!fs.existsSync(folder.fsPath)) return void vscode.window.showWarningMessage(`${sourceFolder(root())} is not there yet: import a TIA project, or create it.`);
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
  // the PLC a row of the PLC stage is about: the current one, when the chosen address is its own; otherwise it is asked for
  const current = () => {
    const name = vscode.workspace.getConfiguration("tiaScl").get("device"), ip = context.workspaceState.get("ip");
    const there = projectFiles.read(needRoot()).plcs.filter(p => ip && p.address === ip);
    return (there.find(p => p.name === name) || (there.length === 1 ? there[0] : undefined))?.name;
  };
  command("tiaScl.downloadSoftware", async node => vscode.commands.executeCommand("tiaScl.download", "changes", node?.plc || current()));
  command("tiaScl.downloadSoftwareAll", async node => vscode.commands.executeCommand("tiaScl.download", "all", node?.plc || current()));
  command("tiaScl.pullSoftware", async node => {
    const chosen = await selectPlc(node?.plc || current(), false);
    if (!chosen) return;
    const { plcs } = projectFiles.read(root()), plc = plcs.find(p => p.name === chosen.name) || (plcs.length === 1 ? plcs[0] : undefined);
    if (plc && blocks.under(plc.folder).length) {
      const { pulled } = await bridge(["status", "--root", root()], () => {});
      if (!pulled.includes(plc.name)) {  // code of its own that was never this project's: nothing is mixed into it unasked
        vscode.window.showInformationMessage(`${plc.name} has code that never came from this TIA project, so nothing was copied yet. Choose for each object, or for all, and press Apply.`);
        return compare(context);
      }
    }
    const report = await pull(context, true);
    if (report?.conflicts?.length) await compare(context);  // to merge them
    return report;
  });
  valuesOf = name => {
    const plc = projectFiles.read(root()).plcs.find(p => p.name === name) || (projectFiles.read(root()).plcs.length === 1 ? projectFiles.read(root()).plcs[0] : undefined);
    return sources.address(plc) ? sources.current(plc, "bridge") : undefined;
  };
  command("tiaScl.sourceVersion", async () => {
    if (projectFiles.read(needRoot()).plcs.length > 1 && !deviceArgs().length && !await selectPlc(undefined, false)) return;
    const name = deviceArgs()[1], title = name ? ` of ${name}` : "", device = name ? ["--device", name] : [];
    const said = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: `Source version${title}\u2026` }, () => sourceVersion(name));
    if (said.there) {
      changed();
      (said.ok === false ? vscode.window.showWarningMessage(`Different: ${said.text}.`, "Compare") : vscode.window.showInformationMessage(`${said.ok ? "Same: " : ""}${said.text}.`))
        .then(go => go && vscode.commands.executeCommand("tiaScl.compare"));
      return said;
    }
    const add = await vscode.window.showInformationMessage(`Add a source version to the program${title}?`, { modal: true,
      detail: 'Two blocks are added to its files: the data block "SourceVersion" with a checksum, and "WriteSourceVersion", one more cyclic OB that writes it. Your own blocks are not changed. ' +
        "Each push puts the checksum of the sources into it, so the PLC can be checked against your files. Nothing reaches TIA or the PLC before you deploy." }, "Add");
    if (add !== "Add") return said;
    const { added } = await bridge(["source-version", "--root", needRoot(), ...device, "--add"], () => {});
    changed();
    vscode.window.showInformationMessage(`Added ${added.map(f => path.basename(f)).join(" and ")}. Deploy brings them into the PLC.`);
    return { added };
  });
  command("tiaScl.compareMerge", async way => compareMerge(context, way));
  command("tiaScl.compareOther", async (file, label, side) => compareOther(context, file, label, side));
  for (const [name, run] of Object.entries({
    plcDeploy: async chosen => await selectPlc(chosen) && compare(context),
    plcDownloadChanges: chosen => vscode.commands.executeCommand("tiaScl.download", "changes", chosen),
    plcDownloadAll: chosen => vscode.commands.executeCommand("tiaScl.download", "all", chosen),
    plcDownloadHardware: chosen => vscode.commands.executeCommand("tiaScl.download", "hardware", chosen),
    plcDownloadFirst: chosen => vscode.commands.executeCommand("tiaScl.download", "first", chosen)
  })) command(`tiaScl.${name}`, async node => run(node?.plc));  // download and deploy choose for themselves
  const OFFLINE = new Set(["plcSourceVersion", "plcSettings", "plcCompare", "plcCompile", "plcPullSettings", "plcPushSettings", "plcPutGet", "plcS7Connection", "plcOpcUa"]);  // the project only
  for (const [name, target] of Object.entries({ plcSourceVersion: "sourceVersion", plcSettings: "settingsPanel", plcCompare: "compare", plcCompareOnline: "comparePlc",
    plcCompile: "compileProject", plcPullSettings: "pullSettings", plcPushSettings: "pushSettings",
    plcPutGet: "enablePutGet", plcS7Connection: "addS7Connection", plcOpcUa: "enableOpcUa", plcTarget: "" })) {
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
  // the other PLC of the project that has this address: then both are read from, and loaded into, one PLC
  const sameAddress = (name, address) => projectFiles.read(root()).plcs.find(p => p.name !== name && p.address === address)?.name;
  // the one after the last in the project
  const freeAddress = () => {
    const used = projectFiles.read(root()).plcs.map(p => p.address).filter(Boolean);
    const [, net, host] = /^(.*\.)(\d+)$/.exec(used[used.length - 1] || "192.168.0.0");
    for (let n = Number(host) + 1; n < 255; n++) if (!used.includes(net + n)) return net + n;
    return "192.168.0.1";
  };
  // the box for an address. optional: may be left empty
  const typeAddress = (name, value, optional) => vscode.window.showInputBox({ title: `Address of ${name}`, value: value || freeAddress(), ignoreFocusOut: true,
    prompt: `The PLC's or PLCSIM's IP address. Kept in plc-project.json; it does not change the PLC or the TIA project.${optional ? " Leave it empty to set it later." : ""}`,
    validateInput: v => {
      if (!v && optional) return;
      if (!/^(\d{1,3}\.){3}\d{1,3}$/.test(v) || v.split(".").some(n => n > 255)) return "an IPv4 address, such as 192.168.0.1";
      const other = sameAddress(name, v);
      if (other) return { message: `${other} has this address too: both would show and load the same PLC`, severity: vscode.InputBoxValidationSeverity.Warning };
    } });
  async function setAddress(name, address) {
    if (!fs.existsSync(projectFile())) await edit("--create");
    const done = await edit("--plc", name, "--address", address);
    if (vscode.workspace.getConfiguration("tiaScl").get("device") === name) await connection.setIp(address);  // the PLC stage follows
    return done;
  }
  async function askAddress(name, value) {
    const address = await typeAddress(name, value);
    if (address) await setAddress(name, address);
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
  // wanted, address: instead of asking, for whoever calls it
  command("tiaScl.addPlc", async (wanted, address) => {
    if (!fs.existsSync(projectFile())) return vscode.commands.executeCommand("tiaScl.projectSetup");
    const taken = new Set(projectFiles.read(root()).plcs.map(p => p.name.toLowerCase()));
    let free = taken.size + 1;
    while (taken.has(`plc_${free}`)) free++;
    const name = typeof wanted === "string" ? wanted : await vscode.window.showInputBox({ title: "Name of the new PLC, and of its folder", value: `PLC_${free}`,
      validateInput: t => NAME(t) || (taken.has(t.trim().toLowerCase()) ? "there is a PLC with this name" : undefined) });
    if (!name) return;
    const asked = typeof wanted !== "string", at = asked ? await typeAddress(name.trim(), undefined, true) : address;
    if (asked && at === undefined) return;
    const done = await edit("--add-plc", name.trim());
    return at ? setAddress(name.trim(), at) : done;
  });
  for (const kind of ["OB", "FB", "FC", "DB", "UDT"]) command(`tiaScl.new${kind}`, async node => vscode.commands.executeCommand("tiaScl.newBlock", node, { kind }));
  command("tiaScl.newBlock", async (node, given) => {
    const project = projectFiles.read(needRoot());
    const library = node?.reference && !node.forPlc && node.shared ? { name: path.basename(node.shared), path: node.shared } : undefined;
    const made = await blocks.ask(vscode, { plcs: project.plcs, folder: root(), plc: node?.plc || node?.ofPlc || node?.forPlc, library,
      imported: plc => projectFiles.librariesOf(root(), plc).flatMap(l => l.blocks ? projectFiles.filesOf(l).flatMap(f => blocks.of(f.path).map(b => ({ ...b, file: f.path }))) : blocks.under(l.path)) }, given);
    if (!made) return;
    tree.refresh();
    if (library) sharing.refresh();
    source.refresh();
    if (made.block.language === "LAD") await vscode.commands.executeCommand("tiaScl.showLadder", vscode.Uri.file(made.file));
    else await vscode.window.showTextDocument(vscode.Uri.file(made.file));
    return made;
  });
  // a folder with code that the project file does not list: such as one that an earlier pull made
  command("tiaScl.strayPlc", async (node, way) => {
    const stray = projectFiles.strays(needRoot()).find(s => s.name === node?.stray?.name);
    if (!stray) return;
    way ||= (await vscode.window.showQuickPick([
      { id: "add", label: `Add ${stray.name} as a PLC of this project`, detail: "Its code stays where it is" },
      { id: "show", label: "Show it in the Explorer", detail: stray.folder },
      { id: "remove", label: "Move the folder to the trash", detail: "What came from the TIA project is still there" }], { title: `${stray.name}: code that is no PLC of this project` }))?.id;
    if (way === "show") return vscode.commands.executeCommand("revealInExplorer", vscode.Uri.file(stray.folder));
    if (way === "add") return edit("--add-plc", stray.name);
    if (way !== "remove") return;
    const changed = (await bridge(["status", "--root", root()], () => {})).changed.filter(f => projectFiles.inside(stray.folder, under(root(), f).fsPath));
    if (context.extensionMode !== vscode.ExtensionMode.Test && await vscode.window.showWarningMessage(`Move ${stray.name} to the trash?`, { modal: true,
      detail: changed.length ? `${changed.length} file(s) in it differ from the TIA project or were never in it:\n${changed.slice(0, 10).join("\n")}` : "Every file in it is as the TIA project had it at the last sync." }, "Move to Trash") !== "Move to Trash") return;
    await bridge(["project", "--root", root(), "--forget", stray.name], () => {});  // or the next push would delete its blocks in TIA
    try { await vscode.workspace.fs.delete(vscode.Uri.file(stray.folder), { recursive: true, useTrash: true }); }
    finally { projectChanged(); refresh(); }
    return { removed: stray.name };
  });
  command("tiaScl.plcAddress", async (node, address) => {
    const plc = projectFiles.read(needRoot()).plcs.find(p => p.name === node?.plc);
    if (!plc) throw new Error("choose a PLC of the Project stage");
    if (typeof address === "string") return setAddress(plc.name, address);
    return askAddress(plc.name, plc.address);
  });
  const run = (name, ...args) => vscode.commands.executeCommand(name, ...args);
  // The page where each PLC's blocks are chosen. node: a PLC's row, or a library's, to begin with
  const sharing = require("./libraries").panel({ overview: () => bridge(["project", "--root", needRoot(), "--libraries"], () => {}),
    choose: (reference, picks) => run("tiaScl.importBlocks", reference, picks), add: () => run("tiaScl.addLibrary"), make: (library, given) => run("tiaScl.newBlock", library, given),
    remove: reference => run("tiaScl.removeLibrary", { reference }), open: file => run("vscode.open", vscode.Uri.file(file)) });

  command("tiaScl.libraries", async node => {
    if (!fs.existsSync(projectFile()) && !await run("tiaScl.projectSetup")) return;
    return sharing.show({ plc: node?.plc || node?.ofPlc || node?.forPlc, reference: node?.reference });
  });
  // picks: {PLC: [block names]}
  command("tiaScl.importBlocks", async (reference, picks) => {
    const done = await edit("--library", reference, "--picks", JSON.stringify(picks));
    await sharing.refresh();
    return done;
  });
  // Makes a library known to the project; its blocks are then chosen for each PLC.
  // target: a PLC's row, a folder of the library, a path, or nothing: asked for
  command("tiaScl.addLibrary", async target => {
    if (!fs.existsSync(projectFile()) && !await vscode.commands.executeCommand("tiaScl.projectSetup")) return;
    const plc = target?.plc || target?.ofPlc;
    let folder = typeof target === "string" ? target : target?.path;
    if (!folder) {
      const have = new Set(projectFiles.libraries(root()).map(l => l.path));
      const ours = library.getChildren().filter(f => f.folder && !have.has(f.path));
      const browse = { label: "$(folder-opened) Another folder\u2026", detail: "A folder of SCL files that several projects share" };
      const picked = await vscode.window.showQuickPick([...ours.map(f => ({ label: f.name, description: "comes with PLC Proof", path: f.path })), browse],
        { title: "Import from which library?", placeHolder: "The files stay where they are. Which blocks are imported is asked next" });
      if (!picked) return;
      folder = picked.path || (await vscode.window.showOpenDialog({ title: "Library folder", canSelectFiles: false, canSelectFolders: true,
        defaultUri: vscode.Uri.file(path.dirname(root())) }))?.[0].fsPath;
      if (!folder) return;
    }
    let done;
    try { done = await edit("--add-library", folder, "--known"); }
    catch (error) { if (!/ is listed already/.test(error.message)) throw error; }
    await sharing.show({ plc, path: fs.realpathSync(folder) });
    return done;
  });
  command("tiaScl.removeLibrary", async node => {
    if (!node?.reference) throw new Error("choose a library of the project");
    if (context.extensionMode !== vscode.ExtensionMode.Test && await vscode.window.showWarningMessage(`${node.forPlc ? `Import nothing of ${node.reference} into ${node.forPlc}` : `Take ${node.reference} out of this project, for every PLC`}?`,
      { modal: true, detail: "Its files are not deleted. Blocks of it that were pushed are deleted from the TIA project with the next push, which asks first." }, "Remove") !== "Remove") return;
    const done = await edit("--remove-library", node.reference, ...(node.forPlc ? ["--plc", node.forPlc] : ["--everywhere"]));
    await sharing.refresh();
    return done;
  });

  context.subscriptions.push(vscode.workspace.onDidSaveTextDocument(d => projectFiles.libraries(root()).some(l => projectFiles.inside(l.path, d.uri.fsPath)) && results.touched(d.uri.fsPath)));
  context.subscriptions.push(...["plc-project.json", "tia-project.json"].map(name => {
    const watcher = vscode.workspace.createFileSystemWatcher(`**/${name}`);
    watcher.onDidChange(projectChanged); watcher.onDidCreate(projectChanged); watcher.onDidDelete(projectChanged);
    watcher.onDidChange(uri => sourceChanges.changed(uri, 2)); watcher.onDidCreate(uri => sourceChanges.changed(uri, 1)); watcher.onDidDelete(uri => sourceChanges.changed(uri, 3));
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
        // before the first pull there is nothing that the files could have changed from
        const fresh = new Set(status.fresh);
        status.changed = status.changed.filter(f => !fresh.has(f));
        chain.waiting = status.synced ? status.changed.length + (status.deleted?.length || 0) : 0;
        for (const [list, mark] of status.synced ? [[status.changed, "M"], [status.conflicts, "C"]] : []) {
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
  const kept = uri => /[\\/](\.tia-sync|\.softplc|\.git|node_modules|backups)([\\/]|$)/.test(uri.fsPath);  // copies, no sources
  // a folder that is made or deleted with files in it is told as the folder alone
  const folders = vscode.workspace.createFileSystemWatcher("**/*", false, true, false);
  const named = uri => /\.[^\\/.]+$/.test(uri.fsPath);
  context.subscriptions.push(folders, folders.onDidDelete(uri => { if (!named(uri) && !kept(uri)) { sourceChanges.changed(uri, 3); later(); } }),
    folders.onDidCreate(async uri => {
      if (named(uri) || kept(uri) || !fs.statSync(uri.fsPath, { throwIfNoEntry: false })?.isDirectory()) return;
      const inside = await vscode.workspace.findFiles(new vscode.RelativePattern(uri, "**/*.{scl,udt,db,awl,xml}"), "**/{.tia-sync,.softplc,node_modules,backups}/**", 3000);
      for (const file of inside) sourceChanges.changed(file, 1);
      if (inside.length) later();
    }));
  context.subscriptions.push(vscode.workspace.onDidSaveTextDocument(d => /\.(scl|udt|db|awl|xml)$/i.test(d.uri.fsPath) && !kept(d.uri) && sourceChanges.changed(d.uri, 2)),
    ...[["onDidCreate", 1], ["onDidChange", 2], ["onDidDelete", 3]].map(([when, type]) => watcher[when](uri => kept(uri) || sourceChanges.changed(uri, type))));
  context.subscriptions.push(watcher, watcher.onDidChange(later), watcher.onDidCreate(later), watcher.onDidDelete(later),
    watcher.onDidChange(touched), watcher.onDidCreate(touched), watcher.onDidDelete(touched),
    failures.command("tiaScl.refresh", () => { vscode.commands.executeCommand("tiaScl.refreshBridge"); return refresh(); }),
    failures.command("tiaScl.audit", async (quiet, save = true) => {
      if (!projectFiles.folder()) return void vscode.window.showWarningMessage("Open the folder to check first.");
      try {
        if (save !== false) await vscode.workspace.saveAll(false);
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
    failures.command("tiaScl.release", async () => {
      try {
        await viewer.release();
        vscode.window.showInformationMessage("TIA Portal is closed; the project can be opened elsewhere.");
        return { released: true };
      } catch (error) {
        vscode.window.showErrorMessage(error.message);
        return { failed: error.message };
      }
    }),
    failures.command("tiaScl.editBlock", (name, type) => fromViewer({ edit: { name, type } })),
    failures.command("tiaScl.stage", (...args) => lost(args) || stage(context, ...args)),
    failures.command("tiaScl.pushNow", (...args) => lost(args) || pushNow(context, args[0])),
    ...[["openViewer"], ["openTags", "tags"], ["openWatch", "watch"], ["openTrends", "trends"]].map(([name, to]) =>
      failures.command(`tiaScl.${name}`, async () => {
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
  connection = online.register(context, { bridge, output, typed, versions: (...given) => merging.detail(...given), diff: (...given) => merging.show(...given), chosenProject, pickProject: () => chooseProject(context), askProject,
    plcChanged: () => { chain.plc = undefined; },
    choosePlc: plc => selectPlc(plc), beforeDownload: gate => beforeDownload(context, gate), agreed: agreedTo,
    afterDownload: async ip => { const found = await compare(context, undefined, true); return { ...await withVersion(agreement(found, ip), deviceArgs()[1]), found }; }, device: currentPlc,
    targetChanged: ip => { viewer.tell({ ip }); plcStatus.watch(ip); sources?.changed(); },
    downloaded: () => { plcStatus.refresh(); monitor.loaded(); },
    projectChanged: file => useProject(context, file) });
  const plcStatus = new Status({ start, output, bridgeUrl, may: () => license.active(),
    window: WINDOW, target: () => context.workspaceState.get("ip"), lastDownload: () => context.workspaceState.get("loads")?.[context.workspaceState.get("ip")] });
  const projects = new BridgeProjects(async () => (await bridge(["projects"], () => {})).projects, chosenProject, bridgeUrl);
  context.subscriptions.push(
    failures.command("tiaScl.openProject", async file => { await useProject(context, file); projects.refresh(); }),
    failures.command("tiaScl.refreshProjects", () => projects.refresh()),
    failures.command("tiaScl.openConfirmation", id => { const waits = plcStatus.open.get(id) || [...plcStatus.open.values()][0]; if (waits) plcStatus.ask(waits); else vscode.window.showInformationMessage("Nothing waits for your confirmation."); }),
    failures.command("tiaScl.showResult", () => { if (!reports.again(context)) vscode.window.showInformationMessage("Nothing has run in this window yet."); }),
    failures.command("tiaScl.restartStatus", () => plcStatus.start(context)),
    failures.command("tiaScl.refreshStatus", () => plcStatus.refresh()));
  soft = softplc.register(context, { start, bridge, output, memory: context.workspaceState,
    tested: (ok, text, at) => results.set("tests", ok, text, at), moved: () => sources?.changed() });
  const verifying = verify.register(context, { results, soft, output, root, project: chosenProject, compile: hardware => tia(context, "compile", undefined, hardware) });
  tagtable.register(context, { bridge, output });
  // monitoring, in the editors and on the Monitor pages: each PLC from its simulation or through the bridge
  sources = new liveMonitor.Sources({ memory: context.workspaceState, bridgeUrl, askAddress,
    plcOf: file => projectFiles.plcOf(root(), file), plcs: () => projectFiles.read(root()).plcs,
    root, target: () => context.workspaceState.get("ip"), simulation: file => soft.urlFor(file) });
  let bridgeState = () => undefined;  // set with the side bar's bridge
  sources.deps.bridgeState = () => bridgeState();
  sources.onChange(() => tree?.refresh());
  context.subscriptions.push(vscode.workspace.onDidChangeConfiguration(event => {
    if (event.affectsConfiguration("tiaScl.bridge") || event.affectsConfiguration("tiaScl.softplcPort")) sources.changed();
  }));
  editorMonitor = liveMonitor.register(context, { start, output, memory: context.workspaceState, sources,
    here: async file => {
      const other = projectFiles.elsewhere(root(), file);
      if (!other) return true;
      const name = path.basename(other), now = root() ? `the side bar works on "${path.basename(root())}"` : "no folder is chosen yet";
      const button = `Work on "${name}"`;
      if (await vscode.window.showWarningMessage(`Monitor: ${path.basename(file)} belongs to the project "${name}", but ${now}. Switch to it, to read its own PLC? Simulations that run here are stopped.`, button) !== button) return false;
      return !(await vscode.commands.executeCommand("tiaScl.setFolder", other))?.failed;
    },
    request: (method, params) => server ? server.request(method, params) : Promise.resolve(null) });
  // wanted: a PLC's name or node; else the PLC of the file in front, the only one, or the one picked
  // show: which of its watch tables or trends, or a new one (monitor.js)
  command("tiaScl.openMonitor", async (wanted, show) => {
    const { plcs } = projectFiles.read(needRoot()), name = typeof wanted === "string" ? wanted : wanted?.plc || wanted?.monitored?.name;
    const front = vscode.window.activeTextEditor?.document.uri.fsPath;
    const plc = name ? plcs.find(p => p.name === name) : plcs.length < 2 ? plcs[0] : front && projectFiles.plcOf(root(), front)
      || (await vscode.window.showQuickPick(plcs.map(p => ({ label: p.name, description: p.address, plc: p })), { title: "Monitor which PLC?" }))?.plc;
    if (!plc && (name || plcs.length)) { if (name) throw new Error(`${name} is not a PLC of this folder`); return; }
    monitor.open(context, plc || { name: "", folder: root() }, { loads: () => context.workspaceState.get("loads") || {}, saved: () => tree?.refresh(), start, output, memory: context.workspaceState, sources, plc,
      setAddress: async address => {
        if (!plc) return connection.setIp(address);  // nothing names a PLC: the online target
        await setAddress(plc.name, address);
        const other = sameAddress(plc.name, address);
        if (other) vscode.window.showWarningMessage(`${plc.name} and ${other} have the same address now, ${address}: both show the same PLC.`);
      },
      bridgeUrl,
      scan: async (way, protocol) => {
        if (way === "bridge") return bridge(["find-plcs"], () => {});
        const own = await Promise.all(projectFiles.read(root()).plcs.map(async p => ({ address: (await sources.current(p, "simulation")).url, label: `simulation of ${p.name}` })));
        return require("./directscan").servers(own, { protocol });
      } }, show && ("table" in show || "trend" in show || show.add) ? show : undefined);
  });
  command("tiaScl.newWatchTable", node => vscode.commands.executeCommand("tiaScl.openMonitor", node?.monitored?.name || "", { add: "table" }));
  command("tiaScl.newTrend", node => vscode.commands.executeCommand("tiaScl.openMonitor", node?.monitored?.name || "", { add: "trend" }));
  require("./manage").register(context, { root, soft, monitor, tree: { refresh: () => tree?.refresh() }, source,
    edited: files => { for (const file of files) { results.touched(file); if (/\.(scl|udt|db|awl|xml)$/i.test(file)) sourceChanges.changed(vscode.Uri.file(file), fs.existsSync(file) ? 2 : 3); } } });
  require("./optimized").register(context, { root, edited: files => { for (const file of files) { results.touched(file); sourceChanges.changed(vscode.Uri.file(file), 2); } } });
  const link = new Bridge(bridgeUrl, () => bridge(["bridge-status"], () => {}), () => plcStatus.confirmations(), WINDOW);
  bridgeState = () => link.state;
  let locks;
  context.subscriptions.push(link.onDidChangeTreeData(() => {  // freed or locked, here or by another editor: the Monitor pages show it
    const { role, opcua_auto, s7_auto } = link.state || {}, seen = JSON.stringify([role, opcua_auto, s7_auto]);
    if (locks !== (locks = seen)) sources.changed();
  }));
  // a build that was installed meanwhile runs only after a reload: said once for each
  const lookForNewer = () => {
    const found = version.newer(context.extensionPath);
    if (found === link.installed) return;
    link.installed = found;
    link.changed.fire();
    if (found) vscode.window.showInformationMessage(`PLC Proof ${found} is installed. This window still runs ${version.MINE}.`, "Reload Window")
      .then(go => go && vscode.commands.executeCommand("workbench.action.reloadWindow"));
  };
  const looking = setInterval(lookForNewer, 10000);
  context.subscriptions.push({ dispose: () => clearInterval(looking) });
  userChanged = link.userChanged = () => { plcStatus.start(context); monitor.again(); };  // what runs with the old login begins anew with the new one
  const asked = setInterval(() => license.active() && link.refresh(), 10000);  // the login and the bridge's start happen elsewhere
  // without a login nothing runs and nothing else is shown: no confirmation, no monitor, no assistant
  let active, account;
  const unlock = () => {
    const other = active && license.active() && account !== license.user;  // what runs would go on under the account before
    account = license.user;
    if (other) { plcStatus.start(context); monitor.again(); }
    if (active === license.active()) return;
    active = license.active();
    vscode.commands.executeCommand("setContext", "tiaScl.active", active);
    if (active) { link.refresh(); plcStatus.start(context); } else { plcStatus.stop(); monitor.closeAll(); }
  };
  unlock();
  license.onDidChange(unlock);
  context.subscriptions.push({ dispose: () => clearInterval(asked) },
    plcStatus.onDidChangeTreeData(() => link.changed.fire()),  // who confirms is told by the same helper
    failures.command("tiaScl.bridgeActivity", () => activity.open(() => bridge(["bridge-activity"], () => {}))
      .catch(error => { vscode.window.showErrorMessage(`Bridge activity: ${failures.short(error.message)}`); return { failed: error.message }; })),
    jobsPanel.register(context, { bridgeUrl, list: () => bridge(["bridge-jobs"], () => {}), cancel: n => bridge(["bridge-jobs", "--cancel", String(n)], () => {}),
      window: WINDOW, showLog: () => output.show(true) }),
    failures.command("tiaScl.refreshBridge", () => link.refresh()),
    ...[["opcua", "OPC UA", "-OpcUaWrites"], ["s7", "S7", "-S7Writes"]].map(([key, name, option]) => failures.command(`tiaScl.${key}Auto`, async () => {  // the bridge has a person confirm switching it on
      if (!bridgeUrl()) throw new Error(`No bridge is set: this frees the ${name} writes that go through it.`);
      const on = !link.state?.[`${key}_auto`], result = await bridge([`${key}-auto`, on ? "on" : "off"], () => {});
      await link.refresh();
      if (result.for_all && !on) vscode.window.showWarningMessage(`The bridge was started with ${option} auto: nobody's ${name} writes are confirmed until it is started without that, at the TIA PC.`);
      return result;
    })),
    failures.command("tiaScl.version", async () => {
      await link.refresh();
      lookForNewer();
      const { ok, reload, text } = version.verdict(link.state, link.installed), said = `PLC Proof ${text}`;
      (ok ? vscode.window.showInformationMessage(said) : vscode.window.showWarningMessage(said, ...(reload ? ["Reload Window"] : [])))
        .then(go => go && vscode.commands.executeCommand("workbench.action.reloadWindow"));
      return { ok, text };
    }),
    failures.command("tiaScl.bridgeSwitchUser", () => { link.switching = !link.switching; link.changed.fire(); }),
    failures.command("tiaScl.bridgeLogout", async () => {
      await bridge(["bridge-logout"], () => {});
      link.switching = false;
      await link.refresh();
      vscode.commands.executeCommand("tiaScl.refreshProjects");
    }),
    failures.command("tiaScl.deployHardware", async () => {
      const load = "Download the Hardware\u2026";
      if (await vscode.window.showWarningMessage("Hardware can't be deployed from files yet: nothing was changed. Change the device configuration in TIA Portal and save it, then download it from there.", load) === load)
        await vscode.commands.executeCommand("tiaScl.plcDownloadHardware");
    }));
  tree = new TiaTree({ files: source, shared, monitoring: new Monitoring(plc => sources.about(undefined, plc)), device: () => vscode.workspace.getConfiguration("tiaScl").get("device") });
  context.subscriptions.push(vscode.window.registerWebviewViewProvider("tiaScl.main", new SideBar(context, new Sections(stages({ license,
    results, soft, tree, loose, library, shared, link, projects, plcStatus, connection, chain, bridgeUrl,
    projectFile: chosenProject, target: () => context.workspaceState.get("ip"), loads: () => context.workspaceState.get("loads") || {} }), () => !license.active()), { login: given => logIn(given), bridge: given => bridgeForm(link, given) }), { webviewOptions: { retainContextWhenHidden: true } }));
  return assistant(context, mcptools.tools({ server: codeServer, root, soft, results, verify: verifying, chain, link, bridgeUrl, start, output,
    project: chosenProject, target: () => context.workspaceState.get("ip"), compile: () => vscode.commands.executeCommand("tiaScl.compileProject"),
    sourceVersion: async plc => { const said = await sourceVersion(plc); tree?.refresh(); return said; },
    compare: async plc => { if (await selectPlc(plc)) return compare(context, undefined, true); },
    deploy: plc => jobs.run("deploy", [], () => deploy(context, plc, true), failures.short), deploying: () => jobs.view("deploy") }));
}

// ---- AI: the chat in the side bar, and the same tools for other programs over MCP ----
function assistant(context, toolset) {
  const need = () => { if (!license.active()) throw new Error("PLC Proof is not activated: a person has to log in, in the User panel of its side bar."); };
  toolset.tools = toolset.tools.map(tool => ({ ...tool, run: (...given) => { need(); return tool.run(...given); } }));
  const tokens = { tia: mcp.newToken(), person: mcp.newToken(), codex: mcp.newToken() };
  let served;
  const root = () => projectFiles.folder() || "";
  const chat = new Chat({ need, context, root, output, tokens, toolset, url: name => {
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
      failures.clear("mcp");
    } catch (error) {
      output.appendLine(`MCP: other programs can't find this window: ${error.message}`);
      failures.note("mcp", error.message, { title: "Tools for other AI programs: not shared" });
    }
  };
  mcp.serve({ "/tia": { token: tokens.tia, toolset }, "/person": { token: tokens.person, toolset: chat.person() },
    "/codex": { token: tokens.codex, toolset: chat.offered() }, "/edited": { token: tokens.person, hook: said => chat.edited(said) } })
    .then(found => { served = found; share(); }, error => {
      output.appendLine(`MCP: ${error.message}`);
      failures.note("mcp", error.message, { title: "Tools for the AI chat: not started" });
    });
  shareTools = share;
  const command = (name, run) => failures.command(name, run);
  context.subscriptions.push(chat, { dispose: () => { served?.close(); mcp.forget(); } },
    vscode.window.registerWebviewViewProvider("tiaScl.chat", chat, { webviewOptions: { retainContextWhenHidden: true } }),
    vscode.window.onDidChangeActiveTextEditor(() => chat.showContext()), vscode.window.onDidChangeTextEditorSelection(() => chat.showContext()),
    vscode.workspace.onDidChangeConfiguration(event => { if (event.affectsConfiguration("tiaScl.mcpServer")) share(); if (["assistant", "apiProvider", "apiModel", "apiUrl", "aiModel", "codexModel"].some(name => event.affectsConfiguration(`tiaScl.${name}`))) chat.checkLogin(); if (event.affectsConfiguration("tiaScl.aiModel")) chat.stale = true; if (["apiProviders", "aiInstructions", "aiAgentsFile"].some(name => event.affectsConfiguration(`tiaScl.${name}`))) chat.showSettings(); }),
    command("tiaScl.chatNew", () => chat.reset()),
    command("tiaScl.chatAdd", (target, all) => {  // a row of the side bar; the Explorer gives all that are selected
      const of = one => one instanceof vscode.Uri ? one.fsPath : one?.path || one?.sources || one?.group || one?.resourceUri?.fsPath;
      const paths = (Array.isArray(all) && all.length ? all : [target || vscode.window.activeTextEditor?.document.uri]).map(of).filter(Boolean);
      if (!paths.length) throw new Error("choose a file first");
      return chat.point(paths);
    }),
    command("tiaScl.chatOpen", () => {
      if (vscode.workspace.getConfiguration("tiaScl").get("assistant") !== "kilo") return vscode.commands.executeCommand("tiaScl.chat.focus");
      return kilo.installed() ? kilo.open() : vscode.commands.executeCommand("tiaScl.chatChoose", "kilo");
    }),
    command("tiaScl.chatChoose", async wanted => {  // the settings page in the chat; "kilo" sets that one up
      if (wanted !== "kilo") return chat.page({ settings: true });
      if (!await kilo.use({ root: root(), command: relay(), prompt: instructions.PROMPT + (instructions.own() ? `\n\nWhat the person wants in all projects:\n${instructions.own()}` : "") })) return;
      await providers.save({ assistant: "kilo" });
      return "kilo";
    }),
    command("tiaScl.chatModel", () => chat.page({ menu: true })),
    command("tiaScl.chatKey", () => chat.page({ settings: providers.chosen()?.url || true })),
    command("tiaScl.copyMcp", async () => {
      const [command, ...args] = relay();
      const text = JSON.stringify({ mcpServers: { "plc-proof": { command, args } } }, null, 2);
      await vscode.env.clipboard.writeText(text);
      vscode.window.showInformationMessage("The MCP configuration is on the clipboard: paste it into the other program's MCP settings. This editor window has to stay open.",
        ...(root() && !fs.existsSync(path.join(root(), "AGENTS.md")) ? ["Add AGENTS.md"] : [])).then(pick => pick && vscode.commands.executeCommand("tiaScl.addAgents"));
      return text;
    }),
    command("tiaScl.addAgents", async () => {  // what an AI program reads first in a folder
      if (!root()) throw new Error("open the project folder first");
      const file = path.join(root(), "AGENTS.md"), there = fs.existsSync(file);
      if (!there) fs.copyFileSync(path.join(__dirname, "guide", "AGENTS.md"), file, fs.constants.COPYFILE_EXCL);
      await vscode.window.showTextDocument(vscode.Uri.file(file));
      if (there) vscode.window.showInformationMessage("This project has an AGENTS.md already. It was left as it is.");
      return { file, made: !there };
    }));
  return chat;
}

// ---- activation (license.js) ----
let license;
const testing = context => context.extensionMode === vscode.ExtensionMode.Test && process.env.SCL_TEST_LICENSE;
function activation(context) {
  license = new License({ folder: context.globalStorageUri.fsPath, place: `${vscode.env.appName} on ${require("os").hostname()}`, log: text => output.appendLine(text),
    build: BUILD || (testing(context) ? JSON.parse(process.env.SCL_TEST_LICENSE) : null) });
  let told = 0;  // several commands may be refused at once
  failures.lock(() => !license.active(), async () => {
    if (Date.now() - told < 1000) return;
    told = Date.now();
    if (await vscode.window.showWarningMessage(`PLC Proof: ${license.why || "log in first."}`, "Log in\u2026") === "Log in\u2026") vscode.commands.executeCommand("tiaScl.login");
  });
  context.subscriptions.push(
    failures.command("tiaScl.login", logInAsked),
    failures.command("tiaScl.logout", () => license.logout()),
    failures.command("tiaScl.renewLicense", () => license.renew()));
  if (!license.needed) return;
  // once when the editor starts, and once a day in one that is left open: what the administrator changed
  const renew = () => license.renew().catch(error => output.appendLine(`license: ${error.message}`));
  renew();
  const timers = [setInterval(() => license.look(), 10000), setInterval(renew, 86400000)];
  context.subscriptions.push({ dispose: () => timers.forEach(clearInterval) });
}
async function logIn({ user, password }) {
  try { await license.login(user, password); }
  catch (error) {
    if (error.place) vscode.window.showWarningMessage(`PLC Proof: ${error.message}`);
    return { failed: error.message };
  }
  failures.clear("login");
  return {};
}
async function logInAsked() {  // without the side bar's form
  if (!license.needed) return void vscode.window.showInformationMessage("PLC Proof: this build has no activation, so no login is needed.");
  const user = (await vscode.window.showInputBox({ title: "Log in to PLC Proof", prompt: "User name", value: license.user, ignoreFocusOut: true }))?.trim();
  const password = user && await vscode.window.showInputBox({ title: "Log in to PLC Proof", prompt: `Password of ${user}. It is not stored.`, password: true, ignoreFocusOut: true });
  if (!password) return;
  await license.login(user, password);
  vscode.window.showInformationMessage(`PLC Proof: logged in as ${license.user}, license until ${new Date(license.expires).toISOString().slice(0, 10)}.`);
}

function activate(context) {
  projectFiles.use(context.workspaceState);
  output = vscode.window.createOutputChannel("PLC Proof");
  merging = mergeView.register(context, { bridge: args => bridge(args, () => {}), output });
  failures.register(context, () => output.show(true));
  proxy.use({ remote: !!vscode.env.remoteName, log: text => output.appendLine(text) });
  activation(context);
  live = vscode.languages.createDiagnosticCollection("sclang");
  tiaProblems = vscode.languages.createDiagnosticCollection("tia");
  audited = vscode.languages.createDiagnosticCollection("sclang audit");
  context.subscriptions.push(audited, vscode.workspace.onDidOpenTextDocument(document => audited.delete(document.uri)));
  const serve = () => {  // the checks while you type, while there is a license
    if (!license.active()) { server?.stop(); server = undefined; live.clear(); editorMonitor?.stop(); return; }
    if (server) return;
    try {
      server = new LanguageServer();
    } catch (error) {
      vscode.window.showErrorMessage(`PLC Proof: ${error.message}`);
      failures.note("languageServer", error.message, { title: "SCL language server: not started", stage: "verify" });
    }
    vscode.workspace.textDocuments.forEach(open);
  };
  serve();
  license.onDidChange(serve);
  // the ladder button follows what the file is, not where it lies
  const ladderButton = editor => vscode.commands.executeCommand("setContext", "tiaScl.isLadder",
    !!editor && editor.document.uri.fsPath.toLowerCase().endsWith(".xml") && softplc.isLadder(editor.document.getText()));
  ladderButton(vscode.window.activeTextEditor);
  context.subscriptions.push(vscode.window.onDidChangeActiveTextEditor(ladderButton));
  const chat = views(context);
  context.subscriptions.push(
    ...navigation.map(register => register()));
  context.subscriptions.push(output, live, tiaProblems, { dispose: () => { server?.stop(); looker?.stop(); } },
    vscode.workspace.onDidOpenTextDocument(open),
    vscode.workspace.onDidChangeTextDocument(({ document, contentChanges }) => {
      if (!isChecked(document) || !contentChanges.length) return;
      tiaProblems.delete(document.uri);  // TIA saw the text before this change
      server?.send({ method: "textDocument/didChange", params: {
        textDocument: { uri: document.uri.toString(), version: document.version }, contentChanges: [{ text: document.getText() }] } });
      sourceChanges.changed(document.uri);
    }),
    // what a change means for the other files: typed (the server has the text), or on the disk
    sourceChanges.onChange(batch => {
      server?.send({ method: "sclang/settled" });
      const changes = batch.filter(c => c.type).map(c => ({ uri: c.uri.toString(), type: c.type }));
      if (changes.length) server?.send({ method: "workspace/didChangeWatchedFiles", params: { changes } });
    }),
    vscode.workspace.onDidCloseTextDocument(document => isChecked(document) &&
      server?.send({ method: "textDocument/didClose", params: { textDocument: { uri: document.uri.toString() } } })),
    failures.command("tiaScl.checkFile", async uri => {
      const document = uri instanceof vscode.Uri ? await vscode.workspace.openTextDocument(uri) : vscode.window.activeTextEditor?.document;
      if (!document || !isScl(document)) return void vscode.window.showWarningMessage("Open an SCL file first.");
      if (document.isDirty && !await document.save()) return;  // TIA reads the file
      return tia(context, "check", document);
    }),
    failures.command("tiaScl.pull", () => context.extensionMode === vscode.ExtensionMode.Test ? pull(context) : compare(context)),
    failures.command("tiaScl.compare", () => compare(context)),
    failures.command("tiaScl.deploy", () => deploy(context)),
    // the one panel: every "Deploy\u2026" button opens it, and what is done is pressed there
    failures.command("tiaScl.deployPanel", async () => await selectPlc() && compare(context)),  // which PLC, when there are several
    failures.command("tiaScl.importProject", source => importProject(context, source)),
    failures.command("tiaScl.buildProject", () => buildProject(context)),
    failures.command("tiaScl.comparePlc", () => comparePlc(context)),
    failures.command("tiaScl.resolvePlc", async (report, side) => {  // the page's buttons, for tests
      await answerPlc(context, report, { [side]: true });
    }),
    failures.command("tiaScl.push", () => compareFirst(context)),
    failures.command("tiaScl.resolve", resolve),
    failures.command("tiaScl.selectProject", () => chooseProject(context, true)),
    failures.command("tiaScl.setBridge", setBridge),
    failures.command("tiaScl.enablePutGet", () => enableSetting(context, "putget")),
    failures.command("tiaScl.settingsPanel", () => settingsPanel(context)),
    failures.command("tiaScl.addS7Connection", () => addConnection(context)),
    failures.command("tiaScl.enableOpcUa", () => enableSetting(context, "opcua")),
    failures.command("tiaScl.pullSettings", () => pullSettings(context)),
    // from the Explorer, the side bar or an editor: a ladder block's drawing or an SCL source, with its values on or off
    failures.command("tiaScl.monitorBlock", async uri => {
      const target = uriOf(uri) || vscode.window.activeTextEditor?.document.uri;
      if (!target) throw new Error("choose an SCL source or a ladder block first");
      if (/\.xml$/i.test(target.fsPath)) return ladder.show(target, args => bridge(args, () => {}), output, editorMonitor, { here: true, monitor: true });
      const on = editorMonitor.has(target.fsPath), seen = vscode.window.visibleTextEditors.some(e => e.document.uri.fsPath === target.fsPath);
      await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(target), { preview: false });
      if (!on || seen) await editorMonitor.toggle(target);  // on, but in a tab behind: only shown
      return editorMonitor.has(target.fsPath);
    }),
    failures.command("tiaScl.openXml", node => vscode.window.showTextDocument(uriOf(node), { preview: true })),
    failures.command("tiaScl.showLadder", async (uri, here) => {
      const target = uriOf(uri) || vscode.window.activeTextEditor?.document.uri;
      if (!target || !target.fsPath.toLowerCase().endsWith(".xml")) throw new Error("open a LAD/FBD block's .xml first");
      return ladder.show(target, args => bridge(args, () => {}), output, editorMonitor, { here: here === true || Array.isArray(here) || !(uri instanceof vscode.Uri) && !!uri });
    }),
    failures.command("tiaScl.pushSettings", () => pushSettings(context)),
    failures.command("tiaScl.bridgeLogin", () => bridgeLogin()),
    failures.command("tiaScl.bridgeCheck", () => bridgeCheck()),
    vscode.workspace.onDidChangeConfiguration(async event => {
      if (!event.affectsConfiguration("tiaScl.bridge")) return;
      refresh();
      userChanged();
      if (connecting) return;
      // the helper processes got the bridge URL when they started
      const choice = await vscode.window.showInformationMessage(
        bridgeUrl() ? `PLC Proof now works through the bridge at ${bridgeUrl()}.` : "PLC Proof now uses TIA Portal on this machine.",
        "Reload Window", bridgeUrl() ? "Enter the Token…" : undefined);
      if (choice === "Reload Window") vscode.commands.executeCommand("workbench.action.reloadWindow");
      else if (choice) vscode.commands.executeCommand("tiaScl.bridgeLogin");
    }));
  return context.extensionMode === vscode.ExtensionMode.Test ? { chat } : undefined;  // for test/assistant.js
}

function deactivate() {}

module.exports = { activate, deactivate };
