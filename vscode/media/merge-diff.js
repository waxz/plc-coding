// The differences of two texts, against what both had at the last sync when that is known: which part only one side
// changed, and which part both did. For the resolve panel, and for node (test/mergediff.js).
"use strict";
(root => {
  const lines = text => String(text).replace(/\r\n?/g, "\n").split("\n");
  const equal = (a, b) => a.length === b.length && a.every((x, n) => x === b[n]);

  // for each line of a, the line of b it is the same as (-1: none), in order
  function match(a, b) {
    const to = new Array(a.length).fill(-1);
    let from = 0, enda = a.length, endb = b.length;
    while (from < enda && from < endb && a[from] === b[from]) to[from] = from++;
    while (enda > from && endb > from && a[enda - 1] === b[endb - 1]) to[--enda] = --endb;
    const n = enda - from, m = endb - from;
    if (!n || !m || n * m > 25e6) return to;  // too much to look through: one large difference
    const wide = m + 1, best = new Uint16Array((n + 1) * wide);
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
      best[i * wide + j] = a[from + i] === b[from + j] ? best[(i + 1) * wide + j + 1] + 1 : Math.max(best[(i + 1) * wide + j], best[i * wide + j + 1]);
    for (let i = 0, j = 0; i < n && j < m;) {
      if (a[from + i] === b[from + j]) to[from + i++] = from + j++;
      else if (best[(i + 1) * wide + j] >= best[i * wide + j + 1]) i++; else j++;
    }
    return to;
  }

  // [{kind, mine: [lines], theirs: [lines], pick}]. kind: same, mine or theirs (only that side changed), conflict.
  // pick: what the result takes: "mine", "theirs", "both", or null while nobody has chosen. base: null when not known
  function parts(base, mine, theirs) {
    const a = lines(mine), b = lines(theirs), o = base === null || base === undefined ? null : lines(base), found = [];
    const add = (kind, x, y) => {
      if (!x.length && !y.length) return;
      const last = found[found.length - 1];
      if (kind === "same" && last?.kind === "same") { last.mine.push(...x); last.theirs.push(...y); return; }
      found.push({ kind, mine: x, theirs: y, pick: kind === "conflict" ? null : kind === "theirs" ? "theirs" : "mine" });
    };
    const along = o || a, toA = o ? match(o, a) : a.map((_, n) => n), toB = match(along, b);
    let i = 0, x = 0, y = 0;
    const between = (k, xk, yk) => {
      const was = along.slice(i, k), m = a.slice(x, xk), t = b.slice(y, yk);
      add(equal(m, t) ? "same" : !o ? "conflict" : equal(m, was) ? "theirs" : equal(t, was) ? "mine" : "conflict", m, t);
    };
    for (let k = 0; k < along.length; k++) {
      if (toA[k] < x || toB[k] < y) continue;  // not on both sides
      between(k, toA[k], toB[k]);
      add("same", [a[toA[k]]], [b[toB[k]]]);
      i = k + 1; x = toA[k] + 1; y = toB[k] + 1;
    }
    between(along.length, a.length, b.length);
    return found;
  }

  const open = found => found.filter(p => p.pick === null).length;
  const chosen = part => part.pick === "both" ? [...part.mine, ...part.theirs] : part.pick === "theirs" ? part.theirs : part.mine;
  // the merged text; a part nobody has chosen for shows as "waiting"
  const result = (found, waiting = []) => found.flatMap(p => p.pick === null ? waiting : chosen(p)).join("\n");

  // where two versions of a line differ: [from, end in one, end in other]
  function inside(one, other) {
    let from = 0, end = 0;
    while (from < one.length && from < other.length && one[from] === other[from]) from++;
    while (end < one.length - from && end < other.length - from && one[one.length - 1 - end] === other[other.length - 1 - end]) end++;
    return [from, one.length - end, other.length - end];
  }

  const all = { parts, open, result, inside, lines };
  if (typeof module !== "undefined") module.exports = all; else root.mergeDiff = all;
})(typeof self !== "undefined" ? self : this);
