"use strict";
// Kilo Code's project settings: what they allow, by the way Kilo reads them (the last matching rule wins; the person's
// own rules come before the agent's). Kilo itself is not run. `node test/kilo.js`
const assert = require("assert");
const fs = require("fs");
const Module = require("module");
const os = require("os");
const path = require("path");
const load = Module._load;
Module._load = (name, ...rest) => name === "vscode" ? { workspace: {}, extensions: {}, commands: {} } : load(name, ...rest);
const kilo = require("../kilo");

const matches = (text, pattern) => new RegExp("^" + pattern.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".") + "$", "s").test(text);
const flat = rules => Object.entries(rules).flatMap(([tool, value]) => typeof value === "string" ? [[tool, "*", value]] : Object.entries(value).map(([what, effect]) => [tool, what, effect]));
const says = (tool, what, ...sets) => sets.flatMap(flat).findLast(([t, w]) => matches(tool, t) && matches(what, w))[2];

const folder = fs.mkdtempSync(path.join(os.tmpdir(), "kilo-")), file = path.join(folder, ".kilo", "kilo.jsonc");
try {
  // whatever the person allows for all agents, this agent keeps its limits
  const loose = { bash: { "*": "allow", "git *": "allow" }, edit: "allow", "*": "allow", webfetch: "allow" };
  for (const own of [{}, loose]) {
    const ask = (tool, what = "*") => says(tool, what, own, kilo.rules());
    for (const [tool, what] of [["bash", "git status"], ["bash", "python x.py"], ["webfetch", "https://example.com"], ["websearch", "x"], ["external_directory", "/etc/*"], ["task", "general"],
      ["read", ".env"], ["read", "a/.env.local"], ["edit", ".vscode/settings.json"], ["edit", "src/.git/config"], ["edit", ".kilo/kilo.jsonc"], ["edit", ".env"]]) assert.strictEqual(ask(tool, what), "deny", `${tool} ${what}`);
    for (const [tool, what] of [["edit", "src/Main.scl"], ["edit", "tests/run.txt"], ["tia-scl_compile_in_tia"], ["tia-scl_something_new"], ["other_server_tool"]]) assert.strictEqual(ask(tool, what), "ask", `${tool} ${what}`);
    for (const [tool, what] of [["read", "src/Main.scl"], ["grep", "x"], ["tia-scl_verify"], ["tia-scl_write_simulation_value"]]) assert.strictEqual(ask(tool, what), "allow", `${tool} ${what}`);
  }
  const tools = fs.readFileSync(path.join(__dirname, "..", "mcptools.js"), "utf8") + fs.readFileSync(path.join(__dirname, "..", "codetools.js"), "utf8");
  for (const name of kilo.FREE) assert.ok(tools.includes(`name: "${name}"`), `${name} is not a tool`);

  // what is there stays; writing twice changes nothing; comments are never lost
  const go = () => kilo.write(folder, ["python3", "/x/editor_mcp.py", "--folder", folder], "prompt");
  assert.ok(go().changed && !go().changed);
  fs.writeFileSync(file, JSON.stringify({ model: "a/b", permission: { bash: "ask" }, mcp: { mine: { type: "remote", url: "http://x" } }, agent: { mine: {} } }));
  go();
  const now = JSON.parse(fs.readFileSync(file, "utf8"));
  assert.deepStrictEqual([now.model, now.permission, Object.keys(now.mcp), Object.keys(now.agent)], ["a/b", { bash: "ask" }, ["mine", "tia-scl"], ["mine", "plc"]]);
  assert.strictEqual(now.agent.plc.permission.bash, "deny");
  assert.ok(!JSON.stringify(now).toLowerCase().includes("bearer"), "a token in a project file");
  fs.writeFileSync(file, "{ // mine\n}");
  assert.throws(go, /left as it is/);
  assert.strictEqual(fs.readFileSync(file, "utf8"), "{ // mine\n}");
  console.log("PASSED");
} finally { fs.rmSync(folder, { recursive: true, force: true }); }
