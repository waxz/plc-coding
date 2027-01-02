"use strict";
// What the Jobs panel shows, without an editor: node test/jobspanel.js
const assert = require("assert");
const Module = require("module");
const load = Module._load;
Module._load = (name, ...rest) => name === "vscode" ? { EventEmitter: class { event() {} fire() {} }, TreeItemCollapsibleState: {}, commands: {} } : load(name, ...rest);
const { body, local, remote, page } = require("../jobspanel");

const now = 1e12, args = ["push", "--project", "C:\\p.ap21", "--device", "north"];
const ran = [{ n: 2, args, row: "deploy", state: "run", began: now - 65000, log: [{ at: now, text: "Importing <A>\u2026" }] },
  { n: 1, args: ["compare"], row: "compare", state: "bad", error: "no PLC", began: now - 90000, ended: now - 80000, log: [] }];
const running = [{ row: "deploy", began: now - 70000, steps: ["Importing <A>\u2026"], waiting: undefined }];
const mine = local(ran, running);
assert.deepStrictEqual(mine.map(j => [j.id, j.title, j.part, j.state, j.stop]), [["row:deploy", "Deploy", "", "run", "can"],
  ["job:2", "Push into the TIA project: north", "Deploy", "run", "can"], ["job:1", "Compare with the TIA project", "Compare", "bad", undefined]]);
// a compare on its own is one row, not two; one that waits for an answer says so
assert.strictEqual(local([{ ...ran[1], state: "run" }], [{ row: "compare", began: now, steps: [] }]).length, 1);
assert.strictEqual(local([], [{ row: "deploy", began: now, steps: [], waiting: "Your OK" }])[0].state, "wait");
assert.deepStrictEqual(["stopping", "late"].map(key => local([{ ...ran[0], [key]: true }], [])[0].stop), ["asked", "late"]);

const bridge = { now: 1000, jobs: [{ n: 9, what: "compile", who: "PLC Proof #abc", window: "abc", mine: true, state: "running", can: false, created: 900, started: 940 },
  { n: 10, what: "project info", who: "x", window: "", mine: false, state: "queued", can: true, created: 990 },
  { n: 8, what: "export", who: "x", window: "", mine: false, state: "done", code: 4, result: "failed: cancelled", created: 1, started: 2, finished: 3 }] };
assert.deepStrictEqual(remote(bridge, "abc").map(j => [j.state, j.stop, j.seconds, !!j.other]), [["run", "late", 60, false], ["queue", "can", 10, true], ["stopped", undefined, 1, true]]);
const html = body({ ran, running, bridge, window: "abc" }, now);
assert.match(html, /1 min 5 s/);
assert.match(html, /data-stop="bridge:10">Cancel/);
assert.ok(html.includes("Importing &lt;A&gt;") && !html.includes("<A>"));
assert.match(body({ ran: [], running: [], bridge: { old: true, jobs: [] } }), /older than this list/);
assert.ok(!body({ ran: [], running: [] }).includes("On the bridge"));
assert.match(page({ ran, running }, "k"), /nonce="k"/);
console.log("PASSED");
