"use strict";
// The ChatGPT subscription in our chat: OpenAI's own Codex program does the login and talks to OpenAI, as Claude Code does
// for Claude. It runs as `codex app-server`, OpenAI's interface for editors (JSON lines on its standard input and output;
// checked with 0.180.0). It gets a home folder of its own, so that nothing of another Codex on this computer comes in (its
// servers, plug-ins, permissions), and settings that leave the model our tools: no shell, no web. Its
// own way to edit (apply_patch) can't be switched off for every model: it is declined here, and the sandbox is read-only.
// Newer models call the tools from small scripts (Codex's "code mode"), in an engine without files, network or imports.
const vscode = require("vscode");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const readline = require("readline");
const proxy = require("./proxy");

const OFF = ["shell_tool", "unified_exec", "shell_snapshot", "apps", "browser_use", "computer_use", "in_app_browser", "in_app_chat", "plugins",
  "remote_plugin", "hooks", "goals", "image_generation", "view_image", "tool_suggest", "sleep_tool", "skill_mcp_dependency_install", "workspace_dependencies", "daemon_auto_start",
  "daemon_updates", "external_agent_memory_import", "apply_patch_freeform"];
// a name that a version does not know is ignored in this file; on the command line it would stop the program
const SETTINGS = `# Written by PLC Proof each time it starts Codex. Your own Codex has its settings elsewhere (~/.codex).
approval_policy = "on-request"
sandbox_mode = "read-only"
web_search = "disabled"
project_doc_max_bytes = 0
check_for_update_on_startup = false
cli_auth_credentials_store = "auto"
[history]
persistence = "none"
[analytics]
enabled = false
[feedback]
enabled = false
[skills]
include_instructions = false
bundled.enabled = false
[agents]
enabled = false
[features]
${OFF.map(name => `${name} = false`).join("\n")}
`;

const isFile = file => { try { return fs.statSync(file).isFile(); } catch { return false; } };
// the program: the setting, PATH, or the one inside OpenAI's own extension
function find() {
  const set = vscode.workspace.getConfiguration("tiaScl").get("codexPath");
  if (set) return isFile(set) ? set : undefined;
  const windows = process.platform === "win32", name = windows ? "codex.exe" : "codex";
  const folders = (process.env.PATH || "").split(path.delimiter).filter(path.isAbsolute), found = folders.map(f => path.join(f, name)).find(isFile);
  if (found) return found;
  if (windows) for (const folder of folders.filter(f => isFile(path.join(f, "codex.cmd")))) {  // npm's: a .cmd can't be started without a shell
    const cpu = process.arch === "arm64" ? ["arm64", "aarch64"] : ["x64", "x86_64"], own = path.join(folder, "node_modules", "@openai");
    const inner = path.join(`codex-win32-${cpu[0]}`, "vendor", `${cpu[1]}-pc-windows-msvc`, "bin", name);
    const at = [path.join(own, "codex", "node_modules", "@openai", inner), path.join(own, inner)].find(isFile);
    if (at) return at;
  }
  const bin = path.join(vscode.extensions.getExtension("openai.chatgpt")?.extensionPath || "", "bin");
  try { return fs.readdirSync(bin).map(f => path.join(bin, f, name)).find(isFile); } catch { return undefined; }
}

class Codex {
  // {home, log(text), env: () -> more of the environment, heard(method, params)}
  constructor(deps) { this.deps = deps; this.waiting = new Map(); this.count = 0; this.extra = {}; }

  start() {
    if (this.child) return this.up;
    const program = find();
    if (!program) return Promise.reject(new Error("Codex was not found"));
    fs.mkdirSync(this.deps.home, { recursive: true, mode: 0o700 });
    fs.writeFileSync(path.join(this.deps.home, "config.toml"), SETTINGS, { mode: 0o600 });
    const env = { ...proxy.environment(), ...this.deps.env(), CODEX_HOME: this.deps.home };
    for (const name of ["OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN"]) delete env[name];  // the subscription, not a key that lies about
    const child = this.child = spawn(program, ["app-server"], { cwd: this.deps.home, env, windowsHide: true });
    let trouble = "";
    readline.createInterface({ input: child.stdout }).on("line", line => {
      let said;
      try { said = JSON.parse(line); } catch { return; }
      if (this.child === child) this.receive(said);
    });
    child.stderr.on("data", data => { trouble = (trouble + data).slice(-2000); });
    child.stdin.on("error", () => { });
    const gone = why => {
      if (this.child !== child) return;
      this.child = this.up = undefined;
      const error = new Error(why);
      for (const { reject } of this.waiting.values()) reject(error);
      this.waiting.clear();
      this.deps.log(`Codex: ${why} ${trouble}`);
      this.deps.heard("gone", { why });
    };
    child.on("error", error => gone(error.message));
    child.on("close", code => gone(`Codex ended${code ? ` (${code})` : ""}`));
    this.up = this.request("initialize", { clientInfo: { name: "plc_proof", title: "PLC Proof", version: require("./package.json").version },
      capabilities: { experimentalApi: false, requestAttestation: false } }).then(() => this.write({ method: "initialized" }));
    return this.up;
  }

  write(message) { this.child?.stdin.write(JSON.stringify(message) + "\n"); }
  request(method, params, late = 60000) {
    const id = ++this.count;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { this.waiting.delete(id); reject(new Error(`Codex did not answer (${method})`)); }, late);
      const end = run => value => { clearTimeout(timer); run(value); };
      this.waiting.set(id, { resolve: end(resolve), reject: end(reject) });
      this.write({ id, method, params });
    });
  }
  async ask(method, params = {}) { await this.start(); return this.request(method, params); }

  receive(said) {
    if (said.method && said.id !== undefined) return this.write({ id: said.id, ...this.refuse(said.method) });
    if (said.method) return this.deps.heard(said.method, said.params || {});
    const waits = this.waiting.get(said.id);
    this.waiting.delete(said.id);
    if (said.error) waits?.reject(Object.assign(new Error(said.error.message), { code: said.error.code })); else waits?.resolve(said.result);
  }
  // It asks before a command, a change of its own or more rights. None of them is on offer here: our tools ask the person.
  refuse(method) {
    if (/^item\/(commandExecution|fileChange)\/requestApproval$/.test(method)) return { result: { decision: "decline" } };
    if (/^(applyPatch|execCommand)Approval$/.test(method)) return { result: { decision: "denied" } };
    if (method === "mcpServer/elicitation/request") return { result: { action: "decline", content: null, _meta: null } };
    return { error: { code: -32601, message: "not available in PLC Proof" } };
  }

  // ---- the account ----
  async state() {  // {how: "missing" | "login" | "ready", plan}
    if (!find()) return { how: "missing" };
    const { account } = await this.ask("account/read", {});
    return account ? { how: "ready", plan: account.planType } : { how: "login" };
  }
  async login(byCode) {  // {id, url, code}; "account/login/completed" says how it went
    const said = await this.ask("account/login/start", { type: byCode ? "chatgptDeviceCode" : "chatgpt" });
    const url = said.authUrl || said.verificationUrl;
    if (!/^https:\/\/([\w-]+\.)*(openai|chatgpt)\.com\//.test(url || "")) throw new Error("Codex gave no OpenAI address to log in at");
    return { id: said.loginId, url, code: said.userCode };
  }
  async models() {
    const { data } = await this.ask("model/list", { limit: 100 });
    return data.filter(m => !m.hidden).map(m => ({ model: m.model, label: m.displayName || m.model, description: m.description }));
  }

  // ---- the conversation: kept in the program while it runs, not on the disk ----
  async open({ folder, model, instructions, url, tokenName }) {
    const said = await this.ask("thread/start", { cwd: folder, model: model || null, sandbox: "read-only", approvalPolicy: "on-request", ephemeral: true, developerInstructions: instructions,
      config: { mcp_servers: { plc: { url, bearer_token_env_var: tokenName, required: true, tool_timeout_sec: 3600, default_tools_approval_mode: "approve" } }, ...this.extra } });
    return said.thread.id;
  }
  async say(thread, text, model) {  // the turn's id
    const said = await this.ask("turn/start", { threadId: thread, model: model || null, input: [{ type: "text", text, text_elements: [] }] });
    return said.turn.id;
  }
  interrupt(threadId, turnId) { if (this.child) this.request("turn/interrupt", { threadId, turnId }).catch(() => { }); }

  dispose() {
    const child = this.child;
    this.child = this.up = undefined;
    for (const { reject } of this.waiting.values()) reject(new Error("Codex was stopped"));
    this.waiting.clear();
    child?.kill();
  }
}

module.exports = { Codex, find, OFF, SETTINGS };
