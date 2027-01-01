"use strict";
// The Exceptions page as it is written, and what it says of each kind. Needs no editor: node test/exceptions.js
const assert = require("assert"), fs = require("fs"), os = require("os"), path = require("path"), Module = require("module");
const ran = [], copied = [];
const vscode = { commands: { executeCommand: async (...args) => { ran.push(args); } }, env: { clipboard: { writeText: async text => copied.push(text) } } };
const any = new Proxy(function () {}, { get: (_, k) => k === Symbol.toPrimitive ? () => "" : k in vscode ? vscode[k] : any, apply: () => any, construct: () => any });
const load = Module._load;
Module._load = (name, ...rest) => name === "vscode" ? any : load(name, ...rest);
const { page, content, explain, where, excerpt, edited, plain, act, bare } = require("../exceptions");

(async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "exceptions-")), file = path.join(folder, "Main.scl");
  fs.writeFileSync(file, "\ufeff" + Array.from({ length: 9 }, (_, n) => `line${n + 1} <b>`).join("\r\n"));
  const found = more => ({ key: 'k"<1>', plc: "north", kind: "fault", severity: "error", message: '"Nowhere" is not a DB, a tag or a block', block: "Main", file, line: 5, column: 3, cycle: 7, count: 1, at: 0, stop: true,
    source: excerpt(file, 5), calls: ['"Out" line 2'], stack: [{ block: "Out", file, line: 2 }], ...more });

  // ---- a short name and a way out for what a person meets ----
  const title = (kind, message) => explain({ kind, message }).title;
  assert.strictEqual(title("fault", '"Tag__639343998384033017" is a tag that TIA made'), "a name that only TIA knows");
  assert.deepStrictEqual(explain({ kind: "fault", message: '"Tag__639343998384033017" is not a DB, a tag or a block' }).fixes.map(f => f.command), ["tiaScl.compare"]);
  assert.strictEqual(title("fault", '"Nowhere" is not a DB, a tag or a block'), '"Nowhere" is not in the program');
  assert.strictEqual(title("fault", "a FOR loop ran more than a million times"), "endless loop");
  assert.strictEqual(title("STOP", "whatever"), "the program stopped");
  for (const kind of ["index", "division", "overflow", "conversion", "string", "unset", "buffer", "not supported", "recursion", "I/O"]) assert.ok(explain({ kind, message: "x" }).hint, kind);
  assert.deepStrictEqual([where(found()), where({ plc: "north" }), where({ file, line: 2 })], ["Main line 5", "north", "Main.scl line 2"]);
  // what Problems adds to a message is no part of it
  assert.strictEqual(bare('index 10 (#i) is outside #v [0..9] [index; cycle 0, 3 times; called from "Main" line 3]'), "index 10 (#i) is outside #v [0..9]");
  assert.strictEqual(bare("Pump, line 7 of its SCL form (softplc scl): by zero [division; cycle 4]"), "by zero");
  assert.strictEqual(bare("a [0..9]"), "a [0..9]");

  // ---- the page: everything is there, and nothing of a program is taken for HTML ----
  const html = content([found()]);
  for (const part of ["Main line 5", "STOP", "cycle 7", "Open line 5", "Out line 2", "What to do", "Load changes and restart", "line5 &lt;b&gt;", 'class="hit"><i>5</i>']) assert.ok(html.includes(part), part);
  assert.ok(!html.includes("<b>\n") && !html.includes("line5 <b>") && html.includes('data-key="k&quot;&lt;1&gt;"'));
  assert.ok(!page([found()], "N", "</script><i>").includes("</script><i>"));
  assert.ok(/No exceptions/.test(content([])));
  assert.ok(content([found(), found({ severity: "warning" })]).includes("Errors only") && !html.includes("Errors only"));
  const test = content([found({ scripts: ["C:/a/go.txt"] })]);
  assert.ok(test.includes("test go.txt") && test.includes("Run the test again") && !test.includes("Load changes"));
  new Function(/<script nonce="N">([\s\S]*?)<\/script>/.exec(page([found()], "N"))[1]);  // it parses

  // ---- the source is the one that ran ----
  const held = found();
  assert.ok(!edited(held));
  fs.writeFileSync(file, fs.readFileSync(file, "utf8").replace("line5", "other"));
  assert.ok(edited(held) && content([held]).includes("You changed this line since") && content([held]).includes("line5"));
  assert.strictEqual(excerpt(path.join(folder, "gone.scl"), 1), undefined);
  assert.strictEqual(excerpt(file, 99), undefined);
  assert.ok(/called from "Out" line 2\n[\s\S]*>\s+5 {2}line5/.test(plain(held)));

  // ---- the buttons ----
  const cleared = [], soft = { exceptions: new Map([["a", found()], ["b", found({ scripts: ["go.txt"] })]]), runs: new Map(), clearExceptions: () => cleared.push("all"), clearException: key => cleared.push(key) };
  for (const message of [{ act: "open", key: "a" }, { act: "call", key: "a", n: 0 }, { act: "call", key: "a", n: 5 }, { act: "reload", key: "a" }, { act: "test", key: "b" }, { act: "fix0", key: "a" }, { act: "fix9", key: "a" }, { act: "copy", key: "a" },
    { act: "clear", key: "a" }, { act: "clearall" }, { act: "open", key: "gone" }]) await act(soft, message);
  assert.deepStrictEqual(ran, [["tiaScl.softplcShowException", file, 5, 3], ["tiaScl.softplcShowException", file, 2], ["tiaScl.softplcUpdate", "north"], ["tiaScl.softplcStart", "north"], ["tiaScl.softplcTest", { scripts: ["go.txt"] }], ["tiaScl.check"]]);
  assert.deepStrictEqual([cleared, copied.length], [["a", "all"], 1]);
  fs.rmSync(folder, { recursive: true });
  console.log("PASSED");
})().catch(error => { console.error(error); process.exit(1); });
