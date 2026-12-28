"use strict";
// The editor monitor's evaluation and the ladder's power flow. Plain node: node vscode/test/livemonitor.js
const assert = require("assert");
const Module = require("module");
const load = Module._load;
Module._load = function (name, ...rest) { return name === "vscode" ? {} : load.call(this, name, ...rest); };
const { evaluate, lineTexts } = require("../livemonitor");
const { power } = require("../ladder");

assert.strictEqual(evaluate(["AND", ["NOT", ["VAR", "a"]], [">", ["VAR", "n"], ["LIT", 10]]], { a: false, n: 11 }), true);
assert.strictEqual(evaluate(["AND", ["VAR", "a"], ["VAR", "gone"]], { a: false }), false);
assert.strictEqual(evaluate(["OR", ["VAR", "a"], ["VAR", "gone"]], { a: false }), null);
assert.deepStrictEqual(lineTexts({ items: [{ line: 3, text: "#a", name: "a", type: "Bool" }],
  conditions: [{ line: 3, tree: ["VAR", "a"] }] }, { a: true }), { 3: "▶ TRUE    #a = TRUE" });

const contact = (operand, kind = "NO") => ({ t: "contact", kind, operand });
const coil = { t: "coil", kind: "=", operand: "q" };
const net = { t: "series", items: [{ t: "parallel", branches: [{ t: "series", items: [contact("a")] },
  { t: "series", items: [contact("b")] }] }, contact("c", "NC"), coil] };
const values = { a: false, b: true, c: false };
assert.strictEqual(power(net, true, text => values[text]), true);
assert.strictEqual(net.items[0].branches[0].pout, false);
values.c = true;
assert.strictEqual(power(net, true, text => values[text]), false);
assert.strictEqual(coil.pin, false);
console.log("livemonitor: PASSED");
