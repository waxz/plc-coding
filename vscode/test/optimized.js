// optimized.js: where a source says a block's optimized access, and what switching it changes. node vscode/test/optimized.js
"use strict";
const assert = require("assert"), fs = require("fs"), os = require("os"), path = require("path"), { spawnSync } = require("child_process");
const { found, plan } = require("../optimized");
const apply = (text, places) => [...places].sort((a, b) => b[0] - a[0]).reduce((t, [from, to, put]) => t.slice(0, from) + put + t.slice(to), text);
const one = (text, on) => apply(text, [found("a.db", text)[0].put(on)]);

const db = 'DATA_BLOCK "D"\r\n{ S7_Optimized_Access := \'TRUE\' }\r\nVERSION : 0.1\r\nNON_RETAIN\r\n   VAR\r\n      a : Int;\r\n   END_VAR\r\nBEGIN\r\nEND_DATA_BLOCK\r\n';
assert.deepStrictEqual(found("a.db", db).map(({ put, ...b }) => b), [{ kind: "DB", name: "D", line: 0, type: undefined, on: true }]);
assert.strictEqual(one(db, false), db.replace("TRUE", "FALSE"));
assert.strictEqual(one("DATA_BLOCK D\n  VAR\n  END_VAR\nBEGIN\nEND_DATA_BLOCK\n", false), "DATA_BLOCK D\n{ S7_Optimized_Access := 'FALSE' }\n  VAR\n  END_VAR\nBEGIN\nEND_DATA_BLOCK\n");
assert.strictEqual(one('DATA_BLOCK "D"\n{ DB_Accessible := \'TRUE\' }\n"Motor"\nBEGIN\nEND_DATA_BLOCK\n', false), 'DATA_BLOCK "D"\n{ S7_Optimized_Access := \'FALSE\'; DB_Accessible := \'TRUE\' }\n"Motor"\nBEGIN\nEND_DATA_BLOCK\n');
const two = '// DATA_BLOCK "No"\nDATA_BLOCK "A"\n"Motor"\nBEGIN\nEND_DATA_BLOCK\nDATA_BLOCK "B"\n{ S7_Optimized_Access := \'FALSE\' }\nSTRUCT\n x : Int; { S7_X := \'1\' }\nEND_STRUCT;\nBEGIN\nEND_DATA_BLOCK\n';
assert.deepStrictEqual(found("a.db", two).map(b => [b.name, b.line, b.type, b.on]), [["A", 1, "Motor", undefined], ["B", 5, undefined, false]]);  // not the next block's
const xml = "<Document><SW.Blocks.FB ID=\"0\"><AttributeList><MemoryLayout>Optimized</MemoryLayout><Name>Lad</Name></AttributeList></SW.Blocks.FB></Document>";
assert.strictEqual(apply(xml, [found("a.xml", xml)[0].put(false)]), xml.replace("Optimized", "Standard"));

// a project: a data block by itself, and an instance's with its function block and its other instances
const repo = path.join(__dirname, "../.."), root = path.join(fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "optimized-"))), "communication");
try {
  fs.cpSync(path.join(repo, "examples/communication"), root, { recursive: true, filter: f => !path.basename(f).startsWith(".") });
  const at = name => path.join(root, "src", name), write = ({ changes }) => { for (const [file, places] of changes) fs.writeFileSync(file, apply(fs.readFileSync(file, "utf8"), places)); };
  for (const name of fs.readdirSync(path.join(root, "src")).filter(f => /\.(db|scl)$/.test(f))) fs.writeFileSync(at(name), fs.readFileSync(at(name), "utf8").replace("'FALSE'", "'TRUE'"));  // whatever the example has now
  const partner = plan(root, at("Main.scl"), ["partner"], false);
  assert.deepStrictEqual([partner.blocks, [...partner.changes.keys()]], [['DB "Partner"'], [at("Partner.db")]]);
  write(partner);
  assert.strictEqual(plan(root, at("Partner.db"), ["Partner"], false).changes.size, 0);
  fs.writeFileSync(at("Second_DB.db"), fs.readFileSync(at("ActiveTcp_DB.db"), "utf8").replace("ActiveTcp_DB", "Second_DB"));
  const active = plan(root, at("ActiveTcp_DB.db"), ["ActiveTcp_DB"], false);
  assert.deepStrictEqual(active.blocks.sort(), ['DB "ActiveTcp_DB"', 'DB "Second_DB"', 'FB "ActiveTcp"']);
  write(active);
  assert.throws(() => plan(root, at("Main.scl"), ["Gone"], false), /no data block "Gone"/);
  // the tools read it so, and the program still checks
  const python = process.env.SCL_TEST_PYTHON || (process.platform === "win32" ? "python" : "python3"), tools = path.join(repo, "workbench/python");
  const asked = spawnSync(python, ["-c", "import sys, json; from pathlib import Path; from sclang.project import Workspace; s = Workspace([sys.argv[1]]).symbols(Path(sys.argv[1]) / 'src/Main.scl'); print(json.dumps([s.blocks[n].optimized for n in ('PARTNER', 'ACTIVETCP', 'ACTIVETCP_DB', 'SECOND_DB', 'PASSIVETCP_DB')]))", root], { encoding: "utf8", cwd: tools });
  assert.deepStrictEqual(JSON.parse(asked.stdout || `"${asked.stderr}"`), [false, false, false, false, true]);
  const audit = spawnSync(python, ["-I", path.join(tools, "vscode_bridge.py"), "audit", "--root", root], { encoding: "utf8" });
  assert.deepStrictEqual(JSON.parse(audit.stdout.trim().split("\n").pop()).result.findings.filter(f => f.severity === "error"), []);
} finally { fs.rmSync(path.dirname(root), { recursive: true }); }
console.log("optimized: PASSED");
