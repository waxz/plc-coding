"use strict";
// The tools an AI may use on the open project (mcp.js serves them, to the chat and to other programs). They check,
// run and read. None saves the TIA project, loads a PLC or changes a PLC's values: for those the AI opens the page
// where the person looks and presses the button. Values are written to PLC Proof's simulation only.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const readline = require("readline");
const projectFiles = require("./project");

const INSTRUCTIONS = "Tools of the PLC Proof extension for the Siemens S7 project open in the editor. The sources are SCL (.scl), " +
  "data types (.udt), data blocks (.db), tag tables and LAD/FBD blocks (.xml) in its folder. After a change call verify: it checks every " +
  "file, runs one cycle of each PLC's program in PLC Proof (a simulator on this machine, no TIA Portal) and runs the test " +
  "scripts, with runtime errors reported on their line. Passing is a first check, not proof for a real PLC. Saving into the TIA project and " +
  "loading a PLC are done by the person: open the page for it with show_in_editor.";

const SHOWN = 100;
const cut = (list, most = SHOWN) => list.length > most ? { items: list.slice(0, most), left_out: list.length - most } : { items: list };
const text = description => ({ type: "string", description });
const PLC = text("The PLC's name (project_status lists them). Needed when the project has several.");
const schema = (properties = {}, required = []) => ({ type: "object", properties, required, additionalProperties: false });

// deps: {root(), soft, results, verify, chain, link, bridge, bridgeUrl(), start, output, project(), target(), compile()}
function tools(deps) {
  const { soft, results, verify, chain } = deps;
  const root = () => { const at = deps.root(); if (!at) throw new Error("no project folder is open in the editor"); return at; };
  const short = file => { const to = path.relative(root(), file); return to.startsWith("..") ? file : to.split(path.sep).join("/"); };
  const inside = file => {
    const at = path.resolve(root(), file);
    if (!projectFiles.inside(root(), at)) throw new Error(`${file} is outside the project folder`);
    if (!fs.existsSync(at)) throw new Error(`there is no file ${file} in the project folder`);
    return at;
  };
  const finding = f => ({ file: short(f.file), line: f.line, severity: f.severity, message: f.message, ...(f.kind ? { seen: `while running: ${f.kind}` } : {}) });
  const findings = list => cut([...list].sort((a, b) => (a.severity === "error" ? 0 : 1) - (b.severity === "error" ? 0 : 1)).map(finding));
  // the PLC meant; never a question on the screen, which the caller could not see
  const plcOf = async name => {
    root();
    const listed = await soft.instances();
    const found = name ? listed.find(p => p.name === name) : listed.length === 1 ? listed[0] : undefined;
    if (!found) throw new Error(`${name ? `there is no PLC "${name}"` : "say which PLC"}: ${listed.map(p => p.name).join(", ") || "the project has none"}`);
    return found;
  };
  const checked = found => ({ passed: found.ok, summary: found.text, findings: findings(found.findings) });
  const tested = found => ({ passed: found.passed === found.total, summary: `${found.passed}/${found.total} scripts passed`,
    scripts: found.scripts.map(s => ({ script: short(s.script), passed: s.passed, ...(s.error ? { error: s.error } : {}),
      failed_steps: (s.results || []).filter(r => !r.ok).map(r => ({ line: r.line, step: r.text, read: r.read, error: r.error })) })),
    sanitizer: findings(found.scripts.flatMap(s => s.reports || [])) });

  // one exchange with the monitor's helper (python/plc_watch.py)
  function exchange(url, commands, done) {
    return new Promise((resolve, reject) => {
      const child = deps.start(["watch", "--source", url]);
      const end = (settle, value) => { clearTimeout(timer); try { child.stdin.end(); child.kill(); } catch { } settle(value); };
      const timer = setTimeout(() => end(reject, new Error(`no answer from ${url}`)), 20000);
      readline.createInterface({ input: child.stdout }).on("line", line => {
        let said;
        try { said = JSON.parse(line); } catch { return; }
        if (said.error) return end(reject, new Error(said.error));
        const found = done(said);
        if (found) end(resolve, found);
      });
      child.stderr.on("data", data => deps.output.append(String(data)));
      child.stdin.on("error", () => { });
      child.on("error", error => end(reject, error));
      child.on("exit", () => end(reject, new Error("the helper that reads values ended: see the PLC Proof output")));
      for (const command of commands) child.stdin.write(JSON.stringify(command) + "\n");
    });
  }
  const running = async name => {
    const plc = await plcOf(name), run = soft.runs.get(plc.name);
    if (!run || run.state === "starting") throw new Error(`the simulation of ${plc.name} is not running: start it with simulation`);
    return soft.url(run);
  };

  const list = [
    { name: "project_status", description: "What is open and where it stands: folder, PLCs, what the last check and tests said and whether files " +
      "changed since, running simulations, the TIA project, files not yet pushed to it. Start here.", inputSchema: schema(), readOnly: true,
      run: async () => {
        const { sourceFolder, plcs } = projectFiles.read(root());
        const instances = await soft.instances();
        const last = name => { const r = results.get(name); return r ? { passed: r.ok, summary: r.text, files_changed_since: r.old } : "not run"; };
        return { folder: root(), source_folder: sourceFolder, plcs: (plcs.length ? plcs : instances).map(p => ({ name: p.name, sources: short(p.folder) || ".", address: p.address })),
          check: last("check"), tests: last("tests"), tia_compile: last("compile"), test_scripts: (await soft.tests()).map(short),
          simulations: instances.map(p => ({ plc: p.name, state: soft.runs.get(p.name)?.state || "off", behind_the_files: !!(p.changed || p.pending) })),
          tia_project: deps.project() || "none chosen", files_not_pushed: chain.waiting || 0, target_plc: deps.target() || "none chosen",
          tia_connection: deps.bridgeUrl() ? deps.link.state?.connected ? "connected" : "not connected" : process.platform === "win32" ? "this machine" : "none" };
      } },
    { name: "check_program", description: "Check every source file (names, types, tags, addresses), then load each PLC's program in PLC Proof and run " +
      "one cycle. Works on the saved files. No TIA Portal.", inputSchema: schema(), readOnly: true, run: async () => checked(await verify.check()) },
    { name: "run_tests", description: "Run test scripts in simulated time, with the sanitizer (index errors, overflows, values nothing wrote). A script is a " +
      ".txt file under a tests/ folder with lines like: set \"DB\".start = TRUE / wait 0.5 / expect \"DB\".speed > 10",
      inputSchema: schema({ scripts: { type: "array", items: { type: "string" }, description: "Paths in the project folder; all scripts when left out" } }), readOnly: true,
      run: async ({ scripts }) => tested(await soft.test(scripts?.length ? scripts.map(s => vscode.Uri.file(inside(s))) : undefined, true)) },
    { name: "verify", description: "check_program, then run_tests when it passed. Call it after changing sources.", inputSchema: schema(), readOnly: true,
      run: async () => {
        const found = await verify.verify();
        return { passed: found.ok, check: checked(found.check), tests: found.tests ? tested(found.tests) : found.check.ok ? "there are no test scripts" : "not run: the check failed" };
      } },
    { name: "profile_program", description: "Where the cycle time goes: the share of each block and line, the most used variables, TCP traffic. The editor colours the " +
      "lines. Shares count, not milliseconds: they are this PC's.", inputSchema: schema({ plc: PLC }), readOnly: true,
      run: async ({ plc }) => {
        const found = await soft.profile({ plc: (await plcOf(plc)).name }, true);
        return { state: found.state, cycles: found.cycles, cycle_ms: found.cycleMs, problems: found.problems, blocks: found.blocks.slice(0, 15),
          lines: found.lines.slice(0, 20).map(l => ({ ...l, file: short(l.file) })), variables: found.memory.slice(0, 15), network: found.network };
      } },
    { name: "simulation", description: "Control the simulated PLC on this machine (PLC Proof), in real time. It runs what was loaded, not the files being edited: " +
      "load_changes brings it up to date and resets its values. It is never a real PLC.",
      inputSchema: schema({ action: { type: "string", enum: ["start", "stop", "restart", "load_changes", "off"] }, plc: PLC }, ["action"]),
      run: async ({ action, plc }) => {
        const method = { start: "start", stop: "stop", restart: "restart", load_changes: "update", off: "off" }[action];
        if (!method) throw new Error("action: start, stop, restart, load_changes or off");
        const { name } = await plcOf(plc);
        await soft[method](name);
        const settled = () => { const s = soft.runs.get(name)?.state || "off"; return action === "stop" ? s !== "run" : s !== "starting"; };
        for (let n = 0; n < 150 && !settled(); n++) await new Promise(done => setTimeout(done, 100));
        const run = soft.runs.get(name);
        return { plc: name, state: run?.state || "off", reason: run?.reason || undefined };
      } },
    { name: "read_values", description: "Read variables now, from the running simulation or from the chosen real PLC (reading only, over OPC UA). Names as in SCL: \"DB\".member, \"Tag\".",
      inputSchema: schema({ names: { type: "array", items: { type: "string" }, minItems: 1, maxItems: 200 }, plc: PLC,
        source: { type: "string", enum: ["simulation", "plc"], description: "simulation unless said otherwise" } }, ["names"]), readOnly: true,
      run: async ({ names, plc, source = "simulation" }) => {
        if (!Array.isArray(names) || !names.length || names.length > 200) throw new Error("names: a list of 1 to 200 names");
        let url;
        if (source === "plc") {
          const { plcs } = projectFiles.read(root());
          const ip = plcs.length > 1 ? plcs.find(p => p.name === plc)?.address : deps.target() || plcs[0]?.address;
          if (!ip) throw new Error(plcs.length > 1 ? `say which PLC, one with an address: ${plcs.map(p => p.name).join(", ")}` : "no target PLC is chosen in the side bar");
          url = deps.bridgeUrl() ? `bridge:${ip}` : `opc.tcp://${ip}:4840`;
        } else url = await running(plc);
        const found = await exchange(url, [{ watch: names }], said => said.values && names.every(n => n in said.values || n in (said.errors || {})) && said);
        return { source: url, values: found.values, ...(Object.keys(found.errors || {}).length ? { errors: found.errors } : {}) };
      } },
    { name: "write_simulation_value", description: "Write one variable of the running simulation, e.g. to press a button. Simulation only: a real PLC's values can't be written from here.",
      inputSchema: schema({ name: text("\"DB\".member or \"Tag\""), value: { type: ["number", "boolean", "string"] }, plc: PLC }, ["name", "value"]),
      run: async ({ name, value, plc }) => {
        const { written } = await exchange(await running(plc), [{ write: { name, value } }], said => said.written && said);
        if (written.error) throw new Error(written.error);
        return { written: name, value };
      } },
    { name: "compile_in_tia", description: "Let TIA Portal compile the TIA project as it is, and give its messages. Nothing is saved or loaded. The files edited here are only in it after " +
      "the person pushed them. Takes minutes.", inputSchema: schema(), readOnly: true,
      run: async () => {
        if (!deps.project()) throw new Error("no TIA project is chosen: the person chooses it under TIA Portal in the side bar");
        if (!deps.bridgeUrl() && process.platform !== "win32") throw new Error("TIA Portal can't be reached: no bridge is set");
        const found = await deps.compile();
        if (!found?.findings) throw new Error(found?.failed || "TIA Portal is busy with another job, or it was cancelled");
        const errors = found.findings.filter(f => f.severity === "error").length;
        return { passed: !errors, errors, findings: cut(found.findings.map(f => ({ ...f, file: f.file ? short(f.file) : undefined }))) };
      } },
    { name: "show_in_editor", description: "Open something for the person: a source file at a line, the ladder view of a LAD block, Problems, the monitor, or the page where the person " +
      "compares the files with the TIA project and decides what to push.",
      inputSchema: schema({ what: { type: "string", enum: ["file", "ladder", "problems", "monitor", "compare_with_tia"] }, file: text("For file and ladder: path in the project folder"),
        line: { type: "integer", minimum: 1 }, plc: PLC }, ["what"]), readOnly: true,
      run: async ({ what, file, line, plc }) => {
        if ((what === "file" || what === "ladder") && !file) throw new Error("file: which one?");
        const run = (name, ...args) => { vscode.commands.executeCommand(name, ...args).then(undefined, error => deps.output.appendLine(error.message)); };
        if (what === "file") {
          const document = await vscode.workspace.openTextDocument(inside(file));
          const at = new vscode.Position(Math.min(line || 1, document.lineCount) - 1, 0);
          await vscode.window.showTextDocument(document, { viewColumn: vscode.ViewColumn.One, selection: new vscode.Range(at, at) });
        } else if (what === "ladder") run("tiaScl.showLadder", vscode.Uri.file(inside(file)));
        else if (what === "problems") run("workbench.actions.view.problems");
        else if (what === "monitor") run("tiaScl.openMonitor", plc);
        else if (what !== "compare_with_tia") throw new Error("what: file, ladder, problems, monitor or compare_with_tia");
        else if (!deps.project()) throw new Error("no TIA project is chosen: the person chooses it under TIA Portal in the side bar");
        else run("tiaScl.compare");
        return `${file || what} is open in the editor`;
      } }];
  return { name: "tia-scl", version: require("./package.json").version, instructions: INSTRUCTIONS,
    tools: list.map(({ readOnly, ...tool }) => ({ ...tool, annotations: { readOnlyHint: !!readOnly, destructiveHint: false, openWorldHint: false } })) };
}

module.exports = { tools };
