"use strict";
// Kilo Code (open source, MIT, github.com/Kilo-Org/kilocode) as the assistant: many AI providers, files and selections
// as context, rules for each tool. This writes its project settings, .kilo/kilo.jsonc: the extension's tools over MCP
// and an agent "plc" with the same limits as our own chat. Checked against the source of Kilo Code 7.11.3.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const { inside } = require("./project");

const ID = "kilocode.kilo-code", AGENT = "plc", SERVER = "tia-scl";

// The tools that need no question. Any other one, a later one too, asks first.
const FREE = ["project_status", "check_program", "run_tests", "verify", "profile_program", "simulation", "read_values",
  "write_simulation_value", "show_in_editor", "list_variables", "guide", "code_outline", "find_symbol", "check_file", "read_ladder", "compare_with_tia",
  "deploy", "deploy_status"];  // deploy asks the person itself, with what it will do: one question, not two

// Kilo takes the last rule that matches, so the general ones come first. The rules sit on the agent, which comes after
// the person's own rules for all agents: in a merged object, those would keep their earlier places.
function rules() {
  return {
    "*": "ask",
    read: { "*": "allow", "*.env": "deny", "*.env.*": "deny" },
    glob: "allow", grep: "allow", list: "allow", todowrite: "allow", question: "allow",
    edit: { "*": "ask", ".*": "deny", "*/.*": "deny" },  // dot folders hold settings that can start programs
    bash: "deny", webfetch: "deny", websearch: "deny", external_directory: "deny", task: "deny",
    browser_open: "deny", notebook_execute: "deny", agent_manager: "deny",
    [`${SERVER}_*`]: "ask",
    ...Object.fromEntries(FREE.map(name => [`${SERVER}_${name}`, "allow"])),
  };
}

// what is there stays, but our server and our agent
function settings(had, command, prompt) {
  return {
    $schema: "https://app.kilo.ai/config.json", share: "disabled", default_agent: AGENT, permission: rules(), ...had,
    mcp: { ...had.mcp, [SERVER]: { type: "local", command, enabled: true, timeout: 3600 * 1000 } },
    agent: { ...had.agent, [AGENT]: { description: "Siemens S7 programs: check, test, simulate, change", mode: "primary", prompt, permission: rules() } },
  };
}

// {file, changed}; throws when a settings file is there that can't be changed without losing its comments
function write(folder, command, prompt) {
  const file = path.join(folder, ".kilo", "kilo.jsonc");
  let was, had = {};
  try { was = fs.readFileSync(file, "utf8"); } catch (error) { if (error.code !== "ENOENT") throw error; }
  if (was !== undefined) {
    try { had = JSON.parse(was); } catch { throw new Error(`${file} has comments or an error in it, so it was left as it is.`); }
    if (!had || typeof had !== "object" || Array.isArray(had)) throw new Error(`${file} holds no settings object, so it was left as it is.`);
  }
  const text = JSON.stringify(settings(had, command, prompt), null, 2) + "\n";
  if (text === was) return { file, changed: false };
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, text);
  return { file, changed: true };
}

const installed = () => !!vscode.extensions.getExtension(ID);
const open = () => vscode.commands.executeCommand("kilo-code.new.focusChatInput");

// the person chose Kilo Code: install it when they say so, write the settings, show them, open the chat
async function use({ root, command, prompt }) {
  const folder = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath).find(f => root && inside(f, root));
  if (!folder) throw new Error("Open the project's folder first (File > Open Folder): Kilo Code reads its settings from there.");
  if (!installed()) {
    const go = await vscode.window.showInformationMessage("Install Kilo Code?", { modal: true,
      detail: "An open-source AI chat (MIT) by another publisher. It is a large download, and it sends what you ask, with the files it reads, to the AI provider you choose in it." }, "Install");
    if (go !== "Install") return false;
    await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Installing Kilo Code…" },
      () => vscode.commands.executeCommand("workbench.extensions.installExtension", ID));
  }
  const { file, changed } = write(folder, command, prompt);
  await vscode.window.showTextDocument(vscode.Uri.file(file), { preview: true });
  if (changed) vscode.window.showInformationMessage(`Kilo Code's rules for this project are in .kilo/kilo.jsonc. In its chat, choose a provider and the agent "${AGENT}". ` +
    "The file names paths of this computer: keep it out of version control.");
  if (installed()) await open();
  return true;
}

module.exports = { use, open, installed, write, rules, settings, FREE, ID };
