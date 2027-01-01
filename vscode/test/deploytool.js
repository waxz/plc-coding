"use strict";
// The AI's deploy tool, without an editor, TIA or a PLC: node test/deploytool.js. What it refuses, that nothing is deployed
// when the check fails, that a second one has to wait, and what it says while a person is asked.
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const Module = require("module");

const load = Module._load;
const editor = { workspace: { textDocuments: [], workspaceFolders: [], getConfiguration: () => ({ get: () => undefined }) }, Uri: { file: fsPath => ({ fsPath }) } };
Module._load = (name, ...rest) => name === "vscode" ? editor : load(name, ...rest);
const mcptools = require("../mcptools");

(async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "deploytool-"));
  try {
    fs.mkdirSync(path.join(root, "src"));
    fs.writeFileSync(path.join(root, "plc-project.json"), JSON.stringify({ version: 1, sourceFolder: ".", plcs: [{ name: "north", folder: "src", address: "192.0.2.1" }] }));
    let project, ok = true, asked = 0, answer, view;
    const found = () => ({ ok, check: { ok, text: ok ? "0 errors" : "1 error", findings: [] }, tests: ok ? { passed: 1, total: 1, scripts: [] } : undefined });
    const { tools } = mcptools.tools({ server: () => undefined, root: () => root, soft: { instances: async () => [{ name: "north" }], runs: new Map() }, results: new Map(), chain: {}, link: {},
      bridgeUrl: () => "http://bridge", project: () => project, target: () => "192.0.2.1", verify: { verify: async (_, options) => { assert.strictEqual(options.save, false); return found(); } },
      compare: async () => ({ rows: [{ name: "A", status: "same" }, { name: "B", status: "both" }], plc: { differences: 2 } }),
      deploy: () => { asked++; return new Promise(done => { answer = done; }); }, deploying: () => view });
    const tool = name => tools.find(t => t.name === name), use = (name, args = {}) => tool(name).run(args);
    const until = async test => { for (let n = 0; n < 200 && !test(); n++) await new Promise(done => setTimeout(done, 10)); assert.ok(test()); };

    assert.strictEqual(tool("deploy").annotations.readOnlyHint, false);
    assert.strictEqual(tool("deploy").annotations.destructiveHint, true);
    await assert.rejects(use("deploy"), /no TIA project/);
    project = "C:\\p.ap21";
    await assert.rejects(use("deploy", { plc: "south" }), /no PLC "south"/);
    editor.workspace.textDocuments = [{ isDirty: true, uri: { scheme: "file", fsPath: path.join(root, "src", "A.scl") } }];
    await assert.rejects(use("deploy"), /unsaved changes in src\/A\.scl/);  // not saved for the person
    editor.workspace.textDocuments = [];
    assert.deepStrictEqual(await use("compare_with_tia"), { files_and_tia_agree: false, objects: 2, differing: { items: [{ name: "B", state: "changed on both sides" }] }, plc: { differs_from_tia_in: 2 } });

    ok = false;
    const failed = await use("deploy");
    assert.deepStrictEqual([failed.state, failed.deployed, asked], ["ended", false, 0]);
    assert.match(failed.why, /nothing was changed/);

    ok = true;
    const first = use("deploy");
    await until(() => asked === 1);
    await assert.rejects(use("deploy"), /running already/);
    answer({ deployed: false, why: "the person did not allow it. Nothing was changed" });
    assert.match((await first).why, /did not allow/);
    assert.match((await use("deploy_status")).why, /did not allow/);

    const second = use("deploy");
    await until(() => asked === 2);
    answer({ deployed: true });
    assert.deepStrictEqual([(await second).deployed, (await second).downloaded], [true, true]);
    console.log("PASSED");
  } finally { fs.rmSync(root, { recursive: true, force: true }); }
  process.exit(0);
})().catch(error => { console.error(error); process.exit(1); });
