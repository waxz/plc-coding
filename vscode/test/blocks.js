// blocks.js: what a file's blocks are, and new ones. node vscode/test/blocks.js
"use strict";
const assert = require("assert"), fs = require("fs"), os = require("os"), path = require("path");
const blocks = require("../blocks");

const root = fs.mkdtempSync(path.join(os.tmpdir(), "blocks-"));
const example = name => path.join(__dirname, "../../examples/two-plcs", name);
(async () => {
  for (const [file, text] of [["north/Main.scl", "OB1 · SCL"], ["north/Tank.scl", "FB · SCL"], ["north/blocks/Limits.xml", "FC · LAD"],
    ["north/blocks/PumpControl.xml", "FB · LAD"], ["north/Cmd.db", "DB"]]) assert.strictEqual(blocks.about(example(file))?.text.replace(/^(F[BC])\d+/, "$1"), text, file);  // a pull adds the number
  assert.strictEqual(blocks.about(example("north/tags/IO.xml")), undefined);
  assert.deepStrictEqual(blocks.read("a.scl", '// FUNCTION "No"\n(* FUNCTION "No"\nFUNCTION "No" *)\nFUNCTION "A" : Void\nEND_FUNCTION\nFUNCTION_BLOCK "B"\n').map(b => [b.kind, b.name]), [["FC", "A"], ["FB", "B"]]);
  assert.ok(!blocks.lacksMain(blocks.under(example("north"))));

  // the questions, answered: kind, when it runs, language, name
  const asked = [];
  const vscode = answers => ({ window: { showInputBox: async o => { asked.push(o.title); return answers.shift(); },
    showQuickPick: async (items, o) => { asked.push(o.placeHolder || o.title); const a = answers.shift(); return items.find(i => i.label.includes(a)); } } });
  const where = { plcs: [], folder: root };
  const make = async (...answers) => path.relative(root, (await blocks.ask(vscode(answers), where)).file);
  assert.strictEqual(await make("(FC)", "SCL", "Calc"), path.join("blocks", "Calc.scl"));
  assert.ok(blocks.lacksMain(blocks.under(root)));
  assert.strictEqual(await make("(OB)", "Startup", "LAD"), path.join("blocks", "Startup.xml"));
  assert.ok(blocks.lacksMain(blocks.under(root)), "startup runs once");
  assert.strictEqual(await make("(OB)", "OB1)", "SCL"), path.join("blocks", "Main.scl"));
  assert.ok(!blocks.lacksMain(blocks.under(root)));
  assert.strictEqual(await make("(FB)", "LAD", "Valve & co"), path.join("blocks", "Valve & co.xml"));
  await assert.rejects(make("(OB)", "OB1)", "SCL"), /undefined|reading/);  // OB1 is there: no longer offered
  await assert.rejects(make("(FC)", "SCL", "main"), /taken by the OB/);
  for (const n of [123, 124]) {
    await make("(OB)", "Another", "LAD", `Extra${n}`);
    assert.strictEqual(blocks.about(path.join(root, "blocks", `Extra${n}.xml`)).text, `OB${n} · LAD`);
    fs.renameSync(path.join(root, "blocks", `Extra${n}.xml`), path.join(root, `Extra${n}.xml`));  // wherever it is kept
  }
  // data blocks: of its own values, and the instance DB of an FB, also of one that a library brings
  const imported = () => [{ kind: "FB", name: "Pump", file: "/lib/Pump.scl" }, { kind: "UDT", name: "State", file: "/lib/State.udt" }];
  const db = async (given, ...answers) => fs.readFileSync((await blocks.ask(vscode(answers), { ...where, imported }, given)).file, "utf8");
  assert.match(await db({}, "(DB)", "of its own", "Optimized", "Values"), /DATA_BLOCK "Values"\n\{ S7_Optimized_Access := 'TRUE'[^]*STRUCT\n +value : Int;/);
  assert.match(await db({ kind: "DB" }, "of its own", "Not optimized", "ForS7"), /DATA_BLOCK "ForS7"\n\{ S7_Optimized_Access := 'FALSE' \}/);
  assert.match(await db({ kind: "DB" }, "Pump", "Pump_DB"), /DATA_BLOCK "Pump_DB"\n[^]*\n"Pump"\n/);
  assert.match(await db({ kind: "DB", of: "Pump" }, "Pump_DB_2"), /\n"Pump"\n/);
  assert.strictEqual(blocks.about(path.join(root, "blocks", "Pump_DB.db")).text, "DB");
  // an instance DB is as its FB, and nothing is asked
  const old = path.join(root, "blocks", "Old.scl");
  fs.writeFileSync(old, `FUNCTION_BLOCK "Old"\n{ S7_Optimized_Access := 'FALSE' }\nBEGIN\nEND_FUNCTION_BLOCK\n`);
  assert.match(await db({ kind: "DB" }, "Old", "Old_DB"), /S7_Optimized_Access := 'FALSE'[^]*"Old"/);
  for (const file of [old, path.join(root, "blocks", "Old_DB.db")]) fs.unlinkSync(file);
  await assert.rejects(db({ kind: "FC" }, "SCL", "pump"), /taken by the FB in Pump.scl/);
  const lib = path.join(root, "lib");
  assert.strictEqual((await blocks.ask(vscode(["(FC)", "SCL", "Calc"]), { ...where, library: { name: "lib", path: lib } })).file, path.join(lib, "blocks", "Calc.scl"));
  fs.rmSync(lib, { recursive: true });
  for (const file of ["Values", "ForS7", "Pump_DB", "Pump_DB_2"]) fs.unlinkSync(path.join(root, "blocks", `${file}.db`));
  for (const name of ["", "a/b", "..", "nul"]) assert.ok(blocks.refuses(name, []), name);
  assert.deepStrictEqual(blocks.under(root).map(b => `${b.kind} ${b.language}`).sort(), ["FB LAD", "FC SCL", "OB LAD", "OB LAD", "OB LAD", "OB SCL"]);
  console.log("blocks: PASSED");
})().catch(error => { console.error(error); process.exitCode = 1; }).finally(() => fs.rmSync(root, { recursive: true }));
