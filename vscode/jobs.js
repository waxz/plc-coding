"use strict";
// What each button of the side bar is doing, and how it ended: its steps, what it waits for, its result. Shown under the
// button (sidebar.js), so that nobody has to catch a message that closes by itself. failures.js runs every command in here.
const { AsyncLocalStorage } = require("async_hooks");

// the row that shows a command, for commands that do the same as another one's row
const ROW = { download: "deploy", downloadSoftware: "deploy", downloadSoftwareAll: "deploy", plcDownloadChanges: "deploy", plcDownloadAll: "deploy",
  plcDownloadHardware: "deploy", downloadHardware: "deploy", plcDownloadFirst: "first", plcDeploy: "deploy", plcCompile: "compileProject", plcCompare: "compare",
  comparePlc: "compareMerge", plcCompareOnline: "compareMerge", plcStart: "cpu", plcStop: "cpu", plcRestart: "cpu", pull: "pullSoftware" };
const SHOWN = new Set(["first", "deploy", "upload", "pullSoftware", "compareMerge", "compare", "compileProject", "compileHardware", "cpu", "buildProject", "importProject"]);
const LOAD = [["ask", "Your OK"], ["compile", "Compile"], ["load", "To the PLC"]];
const DOWNLOAD = [["compare", "Compare"], ...LOAD, ["check", "Check"]];
const PHASES = { download: DOWNLOAD, first: DOWNLOAD, deploy: [["compare", "Compare"], ["push", "To TIA"], ...LOAD, ["check", "Check"]],
  upload: [["read", "Read the PLC"], ["compare", "Compare"], ["write", "To TIA"]] };

const held = new Map();  // row -> {row, running, steps, phase, waiting, ok, text, began, ended}
const inside = new AsyncLocalStorage();
const heard = new Set();
const tell = () => { for (const run of heard) run(); };

const rowOf = (command, args = []) => {
  const row = command === "download" && args[0] === "first" ? "first" : ROW[command] || command;
  return SHOWN.has(row) ? row : undefined;
};

// Runs a command. One that another one started belongs to that one. short: an error's text -> what a person reads
async function run(command, args, work, short = text => text) {
  const row = rowOf(command, args);
  if (!row || inside.getStore() || held.get(row)?.running) return work();
  // a download has fewer steps than a deploy, on the same row
  const kind = row === "deploy" && /download/i.test(command) ? "download" : row;
  const before = held.get(row), job = { row, kind, running: true, steps: [], began: Date.now(), last: before && !before.running ? before.steps : [] };
  held.set(row, job);
  tell();
  const end = (ok, text) => { Object.assign(job, { running: false, waiting: undefined, ok, text, ended: Date.now() }); tell(); };
  try {
    const result = await inside.run(job, work);
    if (result?.failed) end(false, short(result.failed));
    else if (job.verdict) end(job.verdict.ok, job.verdict.text);
    else if (result !== undefined || job.steps.length) end(result === undefined ? undefined : true, result === undefined ? "Stopped: nothing more was done." : "Done");
    else { before ? held.set(row, before) : held.delete(row); tell(); }  // a dialog was closed: nothing happened
    return result;
  } catch (error) {
    end(false, short(error.message));
    throw error;
  }
}

const change = edit => { const job = inside.getStore(); if (job?.running) { edit(job); tell(); } };
const step = text => change(job => { job.steps.push(text); });
const verdict = (ok, text) => change(job => { job.verdict = { ok, text }; });
const phase = name => change(job => {  // forward only: a push compiles too, before the download does
  const names = (PHASES[job.kind] || []).map(p => p[0]);
  if (names.indexOf(name) > names.indexOf(job.phase)) job.phase = name;
});
// while the person is asked something
async function asking(text, work) {
  change(job => { job.waiting = text; });
  try { return await work(); } finally { change(job => { job.waiting = undefined; }); }
}
// the bridge asks for its confirmation: told by another process, so it concerns what is loading now
function confirming(text) {
  for (const job of held.values()) if (job.running && job.phase === "load") job.waiting = text;
  tell();
}

// {row, state: "run" | "wait" | "ok" | "bad" | "off", text, phases: [[label, "ok" | "now" | "bad" | "todo"]], began, ended}
function view(row) {
  const job = held.get(row);
  if (!job) return;
  const phases = PHASES[job.kind] || [], at = phases.findIndex(p => p[0] === job.phase);
  const state = job.running ? job.waiting ? "wait" : "run" : job.ok === undefined ? "off" : job.ok ? "ok" : "bad";
  return { row, state, text: job.running ? job.waiting || job.steps.at(-1) || "Starting\u2026" : job.text, began: job.began, ended: job.ended, steps: job.steps.length,
    phases: at < 0 ? [] : phases.map(([, label], n) => [label, state === "ok" || n < at ? "ok" : n > at ? "todo" : state === "bad" ? "bad" : state === "off" ? "todo" : "now"]) };
}

const ROWS = () => [...held.values()].filter(job => job.running);
// Nothing more of it is begun: its next TIA job does not start (viewer.js)
function stop(row) {
  const job = held.get(row);
  if (job?.running) { job.stopping = true; tell(); }
}

module.exports = { current: () => inside.getStore(), running: ROWS, stop, run, step, verdict, phase, asking, confirming, view, rowOf,
  dismiss: row => { if (!held.get(row)?.running) held.delete(row); tell(); }, clear: () => { held.clear(); tell(); },
  onDidChange: listener => { heard.add(listener); return { dispose: () => heard.delete(listener) }; } };
