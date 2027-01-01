"use strict";
// The compare page as it is written: for each state of files, TIA project and PLC, what it says to do next and which
// buttons can be pressed. Needs no editor: node test/comparepage.js
const assert = require("assert"), Module = require("module");
const any = new Proxy(function () {}, { get: (_, k) => k === Symbol.toPrimitive ? () => "" : any, apply: () => any, construct: () => any });
const load = Module._load;
Module._load = (name, ...rest) => name === "vscode" ? any : load(name, ...rest);
const { page, operations } = require("../compare");

const row = (name, status, plc = "same") => ({ name, status, plc, type: "FB", language: "SCL", kind: "block", file: `north/${name}.scl`, absent: status === "deleted" });
const html = (rows, more = {}, other, decided) => page(rows, undefined, "n", other || more.plc === null ? undefined : { differences: 0 }, other, decided, { own: "north", there: "TIA project A.ap21", station: "PLC1", ip: "1.2.3.4", ...more }).replace(/<style>[\s\S]*?<\/style>/g, "").replace(/<script[\s\S]*?<\/script>/g, "");
const step = text => /class="card step ([^"]*)"><span><b>([\s\S]*?)<\/b>([\s\S]*?)<\/span>(?:<button id="(\w+)">([^<]*))?/.exec(text)?.slice(1);
const says = (rows, ...more) => { const [tone, title, hint, id, label] = step(html(rows, ...more)); return [tone, `${title}. ${hint}`.replace(/<[^>]*>/g, ""), id, label]; };
const can = (text, id) => !new RegExp(`id="${id}"[^>]* disabled`).test(text);
const now = text => [...text.matchAll(/<button id="(\w+)" class="now"/g)].map(m => m[1]);

// ---- each state of files, TIA project and PLC has one next step ----
let [tone, text, id, label] = says([row("A", "same"), row("B", "gone"), row("C", "gone")]);
assert.deepStrictEqual([tone, id, label], ["wrong", "writeback", "Write all 2 back to TIA"]);
assert.ok(/no longer has 2 objects of yours\. B, C\. Do not download/.test(text), text);
[tone, text, id] = says([row("A", "both"), row("B", "here")]);
assert.deepStrictEqual([tone, id], ["ask", "nextconflict"]);
assert.ok(/1 conflict to resolve\. Both sides changed A/.test(text), text);
assert.ok(/TIA has 1 change you don't have/.test(says([row("A", "only-tia"), row("B", "same")])[1]));
assert.ok(/1 object of yours is not in TIA yet/.test(says([row("A", "here")])[1]));
assert.ok(/The PLC differs in 1 object\..*: A/.test(says([row("A", "same", "differs")])[1]));
assert.ok(/was not compared/.test(says([row("A", "same")], { plc: null })[1]));
assert.deepStrictEqual(says([row("A", "same")]).slice(0, 2), ["fine", "✓ Everything is the same. Your files, the TIA project and the PLC agree. Nothing to do."]);
assert.ok(/All conflicts are resolved/.test(says([row("A", "here")], {}, undefined, new Set(["north/A.scl"]))[1]));

// ---- one of the three buttons is the one to press now; none when the sentence has a button of its own, or nothing is to do ----
assert.deepStrictEqual([["only-tia"], ["here"], ["same", "differs"], ["same"], ["both"], ["gone"]].map(s => now(html([row("A", ...s)]))), [["apply"], ["deploy"], ["deploy"], [], [], []]);
assert.ok(!html([row("A", "here")], {}, { label: "PLC", side: "PLC" }).includes('id="deploy"'));

// ---- only what needs a decision is listed at first ----
const group = (...s) => /data-show="(\w+)"/.exec(html([row("A", ...s)]))[1];
assert.deepStrictEqual([group("only-tia"), group("both"), group("gone"), group("same", "differs"), group("same")], ["work", "work", "work", "plc", "equal"]);

// ---- Deploy can be pressed only when it would work, and says why not ----
assert.ok(can(html([row("A", "here")]), "deploy") && can(html([row("A", "same", "differs")]), "deploy"));
for (const status of ["tia", "both", "gone", "only-tia"]) assert.ok(!can(html([row("A", status)]), "deploy"), status);
assert.ok(/id="deploy"[^>]*Synchronize first/.test(html([row("A", "tia")])));

// ---- a waiting download has its own bar, and no second sentence beside it ----
const gate = html([row("A", "here")], { gate: { name: "north", ip: "1.2.3.4" } });
assert.ok(gate.includes('id="gate-go"') && !step(gate));

// ---- what one button writes back is what the row offers ----
assert.ok(operations(row("B", "gone")).some(o => o[0] === "push"));
// names are text
assert.ok(!html([row("<i>x", "gone")]).includes("<i>x"));
console.log("PASSED");
