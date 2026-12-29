// manage.js: what a new name of a block changes, and what it leaves. node vscode/test/manage.js
"use strict";
const assert = require("assert"), fs = require("fs"), os = require("os"), path = require("path");
const { renamed, plan, refuses, uses, testFile, testFolder } = require("../manage");
const { spawnSync } = require("child_process");

const scl = `FUNCTION "Add" : Int
VAR_INPUT x : Int; END_VAR
BEGIN
  // calls "Add" in a comment, it's fine
  (* "Add" *)
  #Add := #x + "Add"(x := 1) + "DB"."Add" + #"Add";
  #s := 'say "Add"'; #Adder := "Adder".x;
END_FUNCTION
`;
const said = renamed("a.scl", scl, "add", "Sum up", true).text;
assert.ok(said.startsWith('FUNCTION "Sum up" : Int') && said.includes('#"Sum up" := #x + "Sum up"(x := 1) + "DB"."Add" + #"Sum up";'), said);
assert.ok(said.includes('// calls "Add" in a comment') && said.includes('(* "Add" *)') && said.includes(`'say "Add"'`) && said.includes('#Adder := "Adder".x'), said);
assert.strictEqual(renamed("b.scl", "FUNCTION_BLOCK Motor\nEND_FUNCTION_BLOCK\n", "Motor", "Pump", true).text, 'FUNCTION_BLOCK "Pump"\nEND_FUNCTION_BLOCK\n');
const xml = '<Access Scope="GlobalVariable" UId="1"><Symbol><Component Name="M" /><Component Name="M" /></Symbol></Access><Access Scope="LocalVariable"><Symbol><Component Name="M" /></Symbol></Access>'
  + '<CallInfo Name="M" BlockType="FB"><Instance Scope="GlobalVariable" UId="2"><Component Name="M" /></Instance></CallInfo><Member Name="M" Datatype="&quot;M&quot;" /><InstanceOfName>M</InstanceOfName>';
assert.strictEqual(renamed("a.xml", xml, "M", "A&B").text, xml.replace('"GlobalVariable" UId="1"><Symbol><Component Name="M"', '"GlobalVariable" UId="1"><Symbol><Component Name="A&amp;B"')
  .replace('CallInfo Name="M"', 'CallInfo Name="A&amp;B"').replace('UId="2"><Component Name="M"', 'UId="2"><Component Name="A&amp;B"').replace("&quot;M&quot;", "&quot;A&amp;B&quot;").replace(">M<", ">A&amp;B<"));
assert.strictEqual(renamed("t.txt", `# it's "DB"\nset "DB".a = 1\nexpect "X"."DB" == 1\n`, "DB", "Data").text, `# it's "DB"\nset "Data".a = 1\nexpect "X"."DB" == 1\n`);
const watch = renamed("watch.monitor.json", JSON.stringify({ tables: [{ rows: [{ name: '"DB"."a"' }, { name: '"DB2"."a"' }] }], trends: [{ variables: ['"DB".b'] }] }), "DB", "Data");
assert.ok(watch.count === 2 && /\\"Data\\".b/.test(watch.text) && /\\"DB2\\"/.test(watch.text), watch.text);

// a whole project: every block of the example gets a new name, and it still checks and passes its tests
const root = path.join(fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "manage-"))), "two-plcs"), repo = path.join(__dirname, "../..");
fs.cpSync(path.join(repo, "examples/motor"), root, { recursive: true, filter: f => !path.basename(f).startsWith(".") });
const python = process.env.SCL_TEST_PYTHON || (process.platform === "win32" ? "python" : "python3");
const tool = (...args) => { const r = spawnSync(python, ["-I", path.join(repo, "workbench/python/vscode_bridge.py"), ...args], { encoding: "utf8" }); return JSON.parse(r.stdout.trim().split("\n").pop()).result; };
const walk = folder => fs.readdirSync(folder, { withFileTypes: true }).flatMap(e => e.isDirectory() ? walk(path.join(folder, e.name)) : [path.join(folder, e.name)]);
const blocks = require("../blocks");
let count = 0;
for (const file of walk(root).filter(f => blocks.of(f).length === 1 && blocks.of(f)[0].kind !== "OB")) {
  const name = `${blocks.of(file)[0].name} new`;
  assert.strictEqual(refuses(root, file, name), undefined);
  const { to, changes } = plan(root, file, name);
  for (const [f, text] of changes) fs.writeFileSync(f, text);
  fs.renameSync(file, to);
  assert.strictEqual(blocks.of(to)[0].name, name);
  count++;
}
assert.ok(count > 3, `${count} blocks`);
assert.deepStrictEqual(tool("audit", "--root", root).findings.filter(f => f.severity === "error").map(f => f.message), []);
const tests = tool("softplc", "test", "--root", root, ...walk(path.join(root, "tests")).filter(f => f.endsWith(".txt")));
assert.ok(tests.scripts.length && tests.scripts.every(s => s.passed), JSON.stringify(tests).slice(0, 900));
const motor = walk(root).find(f => blocks.of(f)[0]?.name === "Motor new" && blocks.of(f)[0].kind === "FB");
assert.ok(uses(root, motor).size, "Motor is used");
assert.match(refuses(root, motor, "Cmd new"), /taken by the DB/);
assert.match(refuses(root, motor, "a/b"), /no </);

assert.strictEqual(testFile(path.join("a", "tests"), "one"), path.join("a", "tests", "one.txt"));
assert.strictEqual(testFile(path.join("a", "PLC"), "one.txt"), path.join("a", "PLC", "one_test.txt"));
assert.strictEqual(testFolder(root, { name: "P" }, true), path.join(root, "tests", "P"));
fs.rmSync(path.dirname(root), { recursive: true });
console.log(`manage: PASSED (${count} blocks renamed)`);
