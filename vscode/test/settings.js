"use strict";
// The settings page: what it shows, what it asks for, and that nothing is saved without a yes. Needs no editor:
// node test/settings.js   (with a file name: also writes the page there, with a stand-in for the editor, to look at)
const assert = require("assert"), fs = require("fs"), Module = require("module");
let receive, posted = [], answer, asked = [], errors = [];
const webview = { set html(text) { this.now = text; }, onDidReceiveMessage: f => { receive = f; }, postMessage: m => posted.push(m) };
const vscode = { ViewColumn: {}, window: { createWebviewPanel: () => ({ webview, reveal() {}, onDidDispose() {} }),
  showWarningMessage: async (text, options) => { asked.push(`${text}\n${options.detail || ""}`); return answer; }, showErrorMessage: text => { errors.push(text); } } };
const load = Module._load;
const any = new Proxy(function () {}, { get: (_, k) => k === Symbol.toPrimitive ? () => "" : any, apply: () => any, construct: () => any });
Module._load = (name, ...rest) => name === "vscode" ? { ...vscode, __proto__: any } : load(name, ...rest);
const { show, page, requested } = require("../settings");

const set = (item, name, value, boolean = /^(True|False)$/.test(value), writable = true) => ({ item, name, value, boolean, writable });
const read = () => ({ plc: "PLC1", connections: [{ plc: "PLC1", id: "100", partner: "192.168.0.9", name: "S7_Connection_1", valid: true }], note: null, settings: [
  set("PLC1", "ProtectionEnablePutGetCommunication", "False"), set("PLC1", "OpcUaPurchasedLicense", "0"), set("OPC UA", "OpcUaServer", "False"),
  set("PLC1", "ClockMemoryByte", "0"), set("PLC1", "Comment", '<b>"x"</b>'), set("PLC1", "Serial", "7", false, false)] });
const putget = { item: "PLC1", name: "ProtectionEnablePutGetCommunication", value: "True" }, opcua = { item: "OPC UA", name: "OpcUaServer", value: "True" };

// ---- what is asked for ----
let wanted = requested(read(), { changes: [putget], links: [{ partner: " 192.168.0.7 ", id: "W#16#1a0" }] });
assert.deepStrictEqual([wanted.changes, wanted.links], [[["PLC1", "ProtectionEnablePutGetCommunication", "True"]], [["192.168.0.7", "1A0"]]]);
assert.deepStrictEqual(requested(read(), { changes: [opcua] }).changes, [["OPC UA", "OpcUaServer", "True"], ["PLC1", "OpcUaPurchasedLicense", "1"]], "its licence goes with it");
assert.strictEqual(requested(read(), { changes: [opcua, { item: "PLC1", name: "OpcUaPurchasedLicense", value: "2" }] }).changes.length, 2, "a chosen licence stays");
assert.deepStrictEqual(requested(read(), { changes: [{ ...putget, value: "False" }] }).lines, [], "as it was: no change");
for (const bad of [{ changes: [{ item: "PLC1", name: "Serial", value: "8" }] }, { changes: [{ item: "PLC1", name: "Nothing", value: "8" }] },
  { links: [{ partner: "1.2.3", id: "100" }] }, { links: [{ partner: "1.2.3.4", id: "0" }] }]) assert.throws(() => requested(read(), bad));

const link = { links: [{ partner: "1.2.3.4", id: "101" }] };
assert.match(requested({ ...read(), subnet: null }, link).lines.at(-1), /subnet.*PN\/IE_PLC1/, "said before it is done");
for (const subnet of ["PN/IE_1", "?"]) assert.strictEqual(requested({ ...read(), subnet }, link).lines.length, 1);

// ---- the page ----
const text = page({ project: "Line1.ap21", read: read() }, "n");
assert.ok(text.includes("&lt;b&gt;") && !text.includes('<b>"x"'), "escaped");
assert.ok(!text.includes('data-name="Serial"') && text.includes("W#16#100") && /Common[^]*Clock Memory Byte[^]*All other/.test(text));
assert.ok(/update it/.test(page({ read: { ...read(), connections: null, note: "S7 connections: update it" } }, "n")));
new Function(/<script nonce="n">([^]*?)<\/script>/.exec(text)[1]);
if (process.argv[2]) fs.writeFileSync(process.argv[2], text.replace(/<meta http-equiv[^>]*>/, "").replace('<script nonce="n">', '<script>window.sent = []; const acquireVsCodeApi = () => ({ postMessage: m => sent.push(m) });</script><script>'));

// ---- save: only after a yes, and a failure keeps the page ----
(async () => {
  const saves = [], downloads = [];
  let result = { saved: false, errors: 1, findings: [{ severity: "error", message: "bad value" }] };
  const deps = { project: async () => "C:\\P\\Line1.ap21", own: () => "main", read: async () => read(), save: async (...args) => { saves.push(args); return result; }, download: plc => downloads.push(plc) };
  await show({ subscriptions: [] }, deps);
  await receive({ act: "save", changes: [], links: [] });
  await receive({ act: "save", changes: [putget], links: [] });
  assert.ok(!saves.length && /PLC1 in Line1\.ap21\?[^]*without a login/.test(asked.at(-1)), "declined: nothing is saved");
  answer = "Save to the TIA project";
  const before = webview.now;
  assert.match((await receive({ act: "save", changes: [putget], links: [] })).failed, /does not compile.*bad value/);
  assert.ok(webview.now === before && posted.at(-1).busy === false && errors.length === 1, "what was typed stays");
  result = { saved: true, errors: 0, findings: [], now: { ...read(), settings: [{ ...read().settings[0], value: "True" }] } };
  await receive({ act: "save", changes: [putget], links: [{ partner: "192.168.0.7", id: "101" }] });
  assert.deepStrictEqual(saves.at(-1).slice(1), ["PLC1", [["PLC1", "ProtectionEnablePutGetCommunication", "True"]], [["192.168.0.7", "101"]]]);
  assert.ok(/Saved in the TIA project/.test(webview.now) && / checked>/.test(webview.now));
  await receive({ act: "download" });
  assert.deepStrictEqual(downloads, ["main"]);
  console.log("settings: PASSED");
})().catch(error => { console.error(error); process.exit(1); });
