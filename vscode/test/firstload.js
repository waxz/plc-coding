// firstload.js: the steps of the first hardware download. node vscode/test/firstload.js
"use strict";
const assert = require("assert");
const { firstLoad } = require("../firstload");
const marks = given => firstLoad(given).steps.map(s => s.mark).join(" ");
assert.strictEqual(marks({}), "next todo todo todo todo info");
const empty = { target: "192.168.0.1", state: { kind: "plcsim", state: "STOP" }, project: "C:\\a.ap21" };
assert.strictEqual(marks(empty), "ok ok ok next todo info");
assert.ok(firstLoad(empty).open);
assert.strictEqual(marks({ ...empty, compiled: "ok" }), "ok ok ok ok next info");
assert.strictEqual(marks({ ...empty, compiled: "bad" }), "ok ok ok next todo info");
assert.strictEqual(marks({ target: "192.168.0.1", state: { error: "no answer" }, project: "a" }), "ok next ok todo todo info");
const runs = firstLoad({ ...empty, state: { kind: "plcsim", state: "RUN" } });
assert.ok(!runs.open && runs.steps.slice(0, 5).every(s => s.mark === "ok") && /runs/.test(runs.description));
const load = runs.steps[4];
assert.deepStrictEqual([load.command, load.args], ["tiaScl.download", ["first"]]);
console.log("firstload: PASSED");
