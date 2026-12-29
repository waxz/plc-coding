"use strict";
// The parts of a merge (media/merge-diff.js), without VS Code: node vscode/test/mergediff.js
const assert = require("assert");
const { parts, open, result } = require("../media/merge-diff.js");
const kinds = found => found.filter(p => p.kind !== "same").map(p => p.kind).join();
const T = (...l) => l.join("\n");

let found = parts(T("a", "b", "c", "d", "e"), T("a", "B", "c", "d", "e"), T("a", "b", "c", "d", "E"));
assert.strictEqual(kinds(found), "mine,theirs");  // each side changed another line: nothing to ask
assert.deepStrictEqual([open(found), result(found)], [0, T("a", "B", "c", "d", "E")]);

found = parts(T("a", "b", "c"), T("a", "mine", "c"), T("a", "theirs", "c"));
assert.deepStrictEqual([kinds(found), open(found), result(found, ["?"])], ["conflict", 1, T("a", "?", "c")]);
const conflict = found.find(p => p.kind === "conflict");
for (const [pick, text] of [["mine", T("a", "mine", "c")], ["theirs", T("a", "theirs", "c")], ["both", T("a", "mine", "theirs", "c")]]) { conflict.pick = pick; assert.strictEqual(result(found), text); }

assert.strictEqual(kinds(parts(T("a", "b"), T("a", "x"), T("a", "x"))), "");  // both made the same change
assert.strictEqual(kinds(parts(null, T("a", "b"), T("a", "c"))), "conflict");  // no last sync: each difference is asked for
assert.strictEqual(result(parts(T("a", "b", "c"), T("a", "c"), T("a", "b", "c", "d"))), T("a", "c", "d"));  // deleted here, added there
assert.strictEqual(result(parts("a\r\nb\r\n", "a\nb\n", "a\r\nb\r\nc\r\n")), "a\nb\nc\n");
// whatever the texts: all mine gives mine, all theirs gives theirs
let seed = 7;
const random = n => (seed = seed * 1103515245 + 12345 & 0x7fffffff) % n;
for (let round = 0; round < 400; round++) {
  const text = () => T(...Array.from({ length: random(9) }, () => "abcd"[random(4)]));
  const base = random(4) ? text() : null, mine = text(), theirs = text();
  for (const [pick, want] of [["mine", mine], ["theirs", theirs]]) {
    const all = parts(base, mine, theirs);
    all.forEach(p => { p.pick = pick; });
    assert.strictEqual(result(all), want, JSON.stringify([base, mine, theirs]));
  }
}
const long = Array.from({ length: 3000 }, (_, n) => `line ${n}`), changed = [...long]; changed[10] = "x"; changed[2900] = "y";
assert.strictEqual(kinds(parts(T(...long), T(...changed), T(...long))), "mine,mine");
console.log("PASSED");
