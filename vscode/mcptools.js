"use strict";
// The tools an AI may use on the open project (mcp.js serves them, to the chat and to other programs). They check,
// run and read; none saves a file for the person. One, deploy, changes the TIA project and loads a PLC: it starts the
// extension's own Deploy, which asks the person in the editor first, and the bridge asks at its PC. None changes a PLC's
// values: those are written to PLC Proof's simulation only.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const readline = require("readline");
const codetools = require("./codetools");
const projectFiles = require("./project");

const INSTRUCTIONS = `Tools of the PLC Proof extension for the Siemens S7 project that is open in the editor. The sources are SCL (.scl), data types (.udt), data blocks (.db), and LAD/FBD blocks and tag tables (.xml).

How to work:
1. project_status: the PLCs, their folders, the last results.
2. guide: "blocks" before adding a block, "tests" before writing a test script, "fixes" when a finding is not clear.
3. Work on the code with the language server, not by guessing from text: code_outline to find your way; find_symbol for where something is declared and used, always before you rename, remove or change a declaration; read_ladder for LAD/FBD blocks instead of their XML.
4. Change the files with your own file tools, and call check_file after each change: it gives the findings there and in the files that use it. Deal with errors before you go on.
5. verify, until it passes. It checks every file, runs one cycle of each PLC's program in PLC Proof (a simulator on this machine; no TIA Portal) and runs the test scripts.
6. When the person asks what the PLC runs: check_source_version, which takes a second; compare_with_tia when that can't say, or when TIA Portal may hold other changes. guide "tia" has the whole way to the PLC, what stops it and what we learned.
7. When the person wants it on the PLC: deploy. It does all the rest in one go (check, tests, compare, push, compile, download, compare again) and asks the person once in the editor. While it answers "running" or "waiting", call deploy_status.
7. Report what each check said and what was not checked. Passing is a first check, not proof for a real PLC; TIA Portal's compile has the last word.

Limits: a person decides what reaches TIA Portal and a PLC. deploy is the only way there, and only when the person asked for it. Don't do it another way (shell, scripts, the bridge's client), also not when nothing would ask; PLCSIM counts as a PLC. Never answer a confirmation, and don't ask again after a no. No tool writes values to a PLC. What differs on both sides is merged by the person: open the comparison with show_in_editor. Only the simulation of these tools is yours to control; the person may be using it too.`;

const GUIDES = { tests: "how to write a test script, and where it goes", blocks: "files, templates for each kind of block, what to look at before a change",
  fixes: "what the findings mean and how to fix them, LAD/FBD XML, TIA's behaviour",
  tia: "the workflow from the files to TIA Portal and the PLC, what to do when it stops, lessons learned" };

const SHOWN = 100;
const cut = (list, most = SHOWN) => list.length > most ? { items: list.slice(0, most), left_out: list.length - most } : { items: list };
const text = description => ({ type: "string", description });
const PLC = text("The PLC's name, from project_status. Needed when the project has several.");
const schema = (properties = {}, required = []) => ({ type: "object", properties, required, additionalProperties: false });

// deps: {server(root) -> the language server for that folder, root(), soft, results, verify, chain, link, bridge, bridgeUrl(), start, output, project(), target(), compile(),
// compare(plc), deploy(plc), deploying() -> jobs.js's view of the running deploy}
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
  function exchange(url, commands, done, folder) {
    return new Promise((resolve, reject) => {
      const child = deps.start(["watch", "--source", url, ...(folder ? ["--root", folder] : [])]);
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
  // what the person has typed and not saved: these tools read the saved files, and save nothing for the person
  const unsaved = () => {
    const files = vscode.workspace.textDocuments.filter(d => d.isDirty && d.uri.scheme === "file" && projectFiles.inside(root(), d.uri.fsPath)).map(d => short(d.uri.fsPath));
    return files.length ? { unsaved_in_editor: files, note: "The person has unsaved changes in these files. The saved versions were used: ask the person to save." } : {};
  };
  // an OPC UA status in words
  const plain = why => /BadNodeIdUnknown/.test(why) ? "there is no single variable of this name. list_variables gives the names. Of a data block, structure or array only the members can be used, and no %address"
    : /Cannot pack|format requires/.test(why) ? `the value does not fit the variable's type: ${why.replace(/^.*?: /, "")}` : why;
  const running = async name => {
    const plc = await plcOf(name), run = soft.runs.get(plc.name);
    if (!run || run.state === "starting") throw new Error(`the simulation of ${plc.name} is not running: call simulation with action start`);
    return soft.url(run);
  };

  // what both need: a project, its PLC by name, and no text that only the editor has (comparing would save it)
  const ready = async plc => {
    if (!deps.project()) throw new Error("no TIA project is chosen: the person chooses it under TIA Portal in the side bar");
    if (!deps.bridgeUrl() && process.platform !== "win32") throw new Error("TIA Portal can't be reached: no bridge is set");
    const { unsaved_in_editor: open } = unsaved();
    if (open) throw new Error(`the person has unsaved changes in ${open.join(", ")}: ask the person to save them first`);
    const { plcs } = projectFiles.read(root());
    if (plc && !plcs.some(p => p.name === plc) || !plc && plcs.length > 1) await plcOf(plc);  // says which there are
    return plcs.length > 1 ? plc : undefined;
  };
  const MEANS = { same: "same", here: "changed in the file", "only-here": "only in the files", deleted: "deleted from the files", tia: "changed in TIA", "only-tia": "only in TIA",
    both: "changed on both sides", gone: "deleted in TIA", skipped: "not comparable" };
  let job;  // the deploy that runs, or the last one: {plc, began, done, result}
  const told = async seconds => {
    if (!job) return { state: "none", note: "no deploy was started by these tools" };
    await Promise.race([job.promise, new Promise(done => setTimeout(done, seconds * 1000))]);
    if (job.done) return { state: "ended", ...job.result };
    const now = deps.deploying();
    return { state: now?.state === "wait" ? "waiting" : "running", step: now?.text || job.step, phases: now?.phases?.length ? Object.fromEntries(now.phases) : undefined, seconds: Math.round((Date.now() - job.began) / 1000),
      next: now?.state === "wait" ? "A person has to answer, in the editor or at the TIA PC. Tell the person, then call deploy_status." : "call deploy_status" };
  };
  const work = async plc => {
    job.step = "checking the files and running the tests";
    const found = await verify.verify(undefined, { save: false });
    if (!found.ok) return { deployed: false, why: "the check or a test failed: nothing was changed", check: checked(found.check), ...(found.tests ? { tests: tested(found.tests) } : {}) };
    job.step = "comparing with TIA Portal";
    const before = chain.version;
    const sent = await deps.deploy(plc);
    if (!sent || sent.failed) return { deployed: false, why: sent?.failed || "TIA Portal is busy with another job, or it was cancelled" };
    return { deployed: !!sent.deployed, ...(sent.deployed ? { compared: "the files, the TIA project and the PLC agree", downloaded: sent.downloaded !== false,
      ...(chain.version && chain.version !== before ? { source_version: chain.version.text } : {}) } : { why: sent.why || "it was cancelled" }),
      tests: found.tests ? `${found.tests.passed}/${found.tests.total} scripts passed` : "there are no test scripts" };
  };

  const code = codetools.make({ root: () => deps.root(), server: deps.server, unsaved });

  const list = [
    { name: "project_status", description: "What is open and where it stands: folder, PLCs, what the last check and tests said and whether files " +
      "changed since, running simulations, the TIA project, files not yet pushed to it. Start here. files_changed_since: that result is out of date. " +
      "behind_the_files: the simulation runs an older program than the files.", inputSchema: schema(), readOnly: true,
      run: async () => {
        const { sourceFolder, plcs } = projectFiles.read(root());
        const instances = await soft.instances();
        const last = name => { const r = results.get(name); return r ? { passed: r.ok, summary: r.text, files_changed_since: r.old } : "not run"; };
        return { folder: root(), source_folder: sourceFolder, plcs: (plcs.length ? plcs : instances).map(p => ({ name: p.name, sources: short(p.folder) || ".", address: p.address })),
          check: last("check"), tests: last("tests"), tia_compile: last("compile"), test_scripts: (await soft.tests()).map(short),
          ...unsaved(), simulations: instances.map(p => ({ plc: p.name, state: soft.runs.get(p.name)?.state || "off", behind_the_files: !!(p.changed || p.pending) })),
          tia_project: deps.project() || "none chosen", files_not_pushed: chain.waiting || 0, target_plc: deps.target() || "none chosen",
          tia_connection: deps.bridgeUrl() ? deps.link.state?.connected ? "connected" : "not connected" : process.platform === "win32" ? "this machine" : "none" };
      } },
    { name: "check_program", description: "Check every source file (names, types, tags, addresses), then load each PLC's program in PLC Proof and run " +
      "one cycle. No TIA Portal. Reads the saved files. verify does this and the tests.", inputSchema: schema(), readOnly: true,
      run: async () => ({ ...checked(await verify.check({ save: false })), ...unsaved() }) },
    { name: "run_tests", description: "Run test scripts in simulated time, with the sanitizer (index errors, overflows, values nothing wrote). A script is a .txt file " +
      "in tests/, or with several PLCs in tests/<PLC>/. One step on each line: set \"DB\".start = true | wait 0.5 (seconds) | expect \"DB\".speed > 10 | expect \"DB\".speed ~ 600 +- 5 within 10 | " +
      "# comment. Operators: == != > >= < <=. An expect without \"within\" waits up to 1 s for it to become true; \"within 0\" checks at once. guide \"tests\" has more.",
      inputSchema: schema({ scripts: { type: "array", items: { type: "string" }, description: "Paths in the project folder, such as [\"tests/start.txt\"]; all scripts when left out" } }), readOnly: true,
      run: async ({ scripts }) => ({ ...tested(await soft.test(scripts?.length ? scripts.map(s => vscode.Uri.file(inside(s))) : undefined, true)), ...unsaved() }) },
    { name: "verify", description: "check_program, then run_tests when it passed. Call it after each change of the sources. Reads the saved files. " +
      "passed is true with warnings too: read them. No test scripts means that the behaviour was not tested.", inputSchema: schema(), readOnly: true,
      run: async () => {
        const found = await verify.verify(undefined, { save: false });
        return { passed: found.ok, check: checked(found.check), tests: found.tests ? tested(found.tests) : found.check.ok ? "there are no test scripts" : "not run: the check failed", ...unsaved() };
      } },
    { name: "profile_program", description: "Where the cycle time goes: the share of each block and line, the most used variables, TCP traffic. The editor colours the " +
      "lines. Shares count, not milliseconds: they are this PC's.", inputSchema: schema({ plc: PLC }), readOnly: true,
      run: async ({ plc }) => {
        const found = await soft.profile({ plc: (await plcOf(plc)).name }, true);
        return { state: found.state, cycles: found.cycles, cycle_ms: found.cycleMs, problems: found.problems, blocks: found.blocks.slice(0, 15).map(b => ({ ...b, ...(b.file ? { file: short(b.file) } : {}) })),
          lines: found.lines.slice(0, 20).map(l => ({ ...l, file: short(l.file) })), variables: found.memory.slice(0, 15), network: found.network };
      } },
    { name: "simulation", description: "Control the simulated PLC on this machine (PLC Proof), in real time. Never a real PLC or PLCSIM. " +
      "start: switches it on; the first time it loads the files. It then keeps that program: after you changed files, call load_changes, which loads them and resets all values, but does not switch it on. " +
      "stop: STOP, values stay; restart: values start afresh; off: ends it. run_tests and verify don't need it. The person may be using it: look at project_status first.",
      inputSchema: schema({ action: { type: "string", enum: ["start", "stop", "restart", "load_changes", "off"] }, plc: PLC }, ["action"]),
      run: async ({ action, plc }) => {
        const { name } = await plcOf(plc);
        await soft[{ load_changes: "update" }[action] || action](name, false);
        const settled = () => { const s = soft.runs.get(name)?.state || "off"; return action === "stop" ? s !== "run" : s !== "starting"; };
        for (let n = 0; n < 150 && !settled(); n++) await new Promise(done => setTimeout(done, 100));
        const run = soft.runs.get(name), now = (await soft.instances()).find(p => p.name === name), state = run?.state || "off", behind = !!(now?.changed || now?.pending);
        const next = action === "load_changes" && state === "off" ? "the files are loaded; call start to run them" : behind && state !== "off" ? "it runs an older program than the files: load_changes brings it up to date" : undefined;
        return { plc: name, state, reason: run?.reason || undefined, behind_the_files: behind, next, ...unsaved() };
      } },
    { name: "list_variables", description: "The names of the variables, as read_values, write_simulation_value and the test scripts take them: members of data blocks and tags, with type and address. From the saved files; " +
      "nothing has to run. Array elements count from 0 here, whatever bounds the array declares.",
      inputSchema: schema({ plc: PLC, contains: text("Only names that contain this text, such as Motor") }), readOnly: true,
      run: async ({ plc, contains = "" }) => {
        const { name, folder } = await plcOf(plc);
        const { names } = await exchange("opc.tcp://127.0.0.1:1", [], said => said.names && said, folder);  // the names come before it connects
        if (!names.length) throw new Error(`${name}: no variables were found. Either it has none, or its program does not load: check_program says why`);
        const small = contains.toLowerCase(), found = names.filter(v => v.name.toLowerCase().includes(small) || v.name.replaceAll('"', "").toLowerCase().includes(small));
        return { plc: name, ...cut(found.map(v => ({ name: v.name, type: v.type || undefined, address: v.address || undefined })), 200), ...(found.length > 200 ? { note: "narrow it with contains" } : {}) };
      } },
    { name: "read_values", description: "Read single variables now, from the running simulation or from a PLC (reading only, over OPC UA). Names as list_variables gives them: \"DB\".member, \"Tag\". " +
      "The answer's read_from says where the values come from: name it when you report them.",
      inputSchema: schema({ names: { type: "array", items: { type: "string" }, minItems: 1, maxItems: 200 }, plc: PLC,
        source: { type: "string", enum: ["simulation", "plc"], description: "simulation (when left out): PLC Proof on this machine. plc: the real PLC or PLCSIM at the PLC's address" } }, ["names"]), readOnly: true,
      run: async ({ names, plc, source = "simulation" }) => {
        let url;
        if (source === "plc") {
          const { plcs } = projectFiles.read(root());
          const ip = plcs.length > 1 ? plcs.find(p => p.name === plc)?.address : deps.target() || plcs[0]?.address;
          if (!ip) throw new Error(plcs.length > 1 ? plcs.some(p => p.name === plc) ? `${plc} has no address: the person sets it in the side bar` : `say which PLC: ${plcs.map(p => p.name).join(", ")}` : "no target PLC is chosen in the side bar");
          url = deps.bridgeUrl() ? `bridge:${ip}` : `opc.tcp://${ip}:4840`;
        } else url = await running(plc);
        const found = await exchange(url, [{ watch: names }], said => said.values && names.every(n => n in said.values || n in (said.errors || {})) && said);
        const wrong = Object.entries(found.errors || {}).map(([name, why]) => [name, plain(why)]);
        return { read_from: source === "plc" ? "the real PLC or PLCSIM" : "the simulation on this machine", source: url, values: found.values, ...(wrong.length ? { errors: Object.fromEntries(wrong) } : {}) };
      } },
    { name: "write_simulation_value", description: "Write one variable of the running simulation, e.g. to press a button. Simulation only: a real PLC's values can't be written from here. A variable that the program writes each cycle does not keep the value.",
      inputSchema: schema({ name: text("One variable, as list_variables gives it: \"DB\".member or \"Tag\""), value: { type: ["number", "boolean", "string"] }, plc: PLC }, ["name", "value"]),
      run: async ({ name, value, plc }) => {
        const { written } = await exchange(await running(plc), [{ write: { name, value } }], said => said.written && said);
        if (written.error) throw new Error(plain(written.error));
        return { written: name, value };
      } },
    { name: "compile_in_tia", description: "Let TIA Portal compile the TIA project as it is, and give its messages. It does NOT compile the files you edited here: they are only in it after the person pushed them. " +
      "It changes the project that is open in TIA Portal (not saved, nothing loaded), keeps TIA Portal from others and takes minutes: call it only when the person wants it.", inputSchema: schema(),
      run: async () => {
        if (!deps.project()) throw new Error("no TIA project is chosen: the person chooses it under TIA Portal in the side bar");
        if (!deps.bridgeUrl() && process.platform !== "win32") throw new Error("TIA Portal can't be reached: no bridge is set");
        const found = await deps.compile();
        if (!found?.findings) throw new Error(found?.failed || "TIA Portal is busy with another job, or it was cancelled");
        const errors = found.findings.filter(f => f.severity === "error").length;
        return { passed: !errors, errors, findings: cut(found.findings.map(f => ({ ...f, file: f.file ? short(f.file) : undefined }))) };
      } },
    { name: "compare_with_tia", description: "Compare the saved files with the TIA project, and the TIA project with the PLC. Changes nothing. Names the objects that differ, and where they changed. Takes minutes with a large project.",
      inputSchema: schema({ plc: PLC }), readOnly: true,
      run: async ({ plc }) => {
        const found = await deps.compare(await ready(plc));
        if (!found?.rows) throw new Error(found?.failed || "TIA Portal is busy with another job, or it was cancelled");
        const differ = found.rows.filter(r => !["same", "skipped"].includes(r.status));
        return { files_and_tia_agree: !differ.length, objects: found.rows.length, differing: cut(differ.map(r => ({ name: r.name, state: MEANS[r.status] || r.status }))),
          plc: !found.plc ? "not compared" : found.plc.error ? { error: found.plc.error } : { differs_from_tia_in: found.plc.differences } };
      } },
    { name: "check_source_version", description: "Does the PLC run these files? Compares the checksum of the saved sources with the one the PLC's own program holds. Reads one value and changes nothing; takes seconds, without TIA Portal. " +
      "It does not see blocks that somebody changed in TIA Portal and downloaded there: compare_with_tia does.",
      inputSchema: schema({ plc: PLC }), readOnly: true,
      run: async ({ plc }) => {
        const several = projectFiles.read(root()).plcs.length > 1, name = plc || several ? (await plcOf(plc)).name : projectFiles.current(root());
        const said = await deps.sourceVersion(name);
        if (!said.there) return { plc: name || undefined, result: "no source version", files: said.files, note: "The program has none yet. The person adds it with \"Source version\u2026\" at the top of Project in the side bar; compare_with_tia answers without it.", ...unsaved() };
        return { plc: name || undefined, result: said.ok ? "same" : said.ok === false ? "different" : "the PLC was not read", files: said.files, last_pushed: said.pushed, plc_says: said.plc ?? undefined, summary: said.text, ...unsaved() };
      } },
    { name: "deploy", description: "Bring the saved files to the PLC, in one go: check and tests, compare with TIA Portal, then the person is asked once in the editor, push, compile, save, download the software changes, and compare files, TIA project and PLC again. " +
      "Call it only when the person asked for a deploy. It stops by itself, with the reason, when a check or test fails, when the TIA project was changed too, or when the person says no. TIA Portal or the bridge may ask the person more (a certificate, data blocks whose values are reset). " +
      "Takes minutes: answers after at most 45 s, then follow it with deploy_status.", inputSchema: schema({ plc: PLC }), destructive: true,
      run: async ({ plc }) => {
        if (job && !job.done) throw new Error("a deploy is running already: call deploy_status");
        const name = await ready(plc);
        if (job && !job.done) throw new Error("a deploy is running already: call deploy_status");  // another call came first
        if (!projectFiles.read(root()).plcs.find(p => p.name === name)?.address && !deps.target()) throw new Error("no target PLC is chosen: the person sets its address in the side bar");
        const mine = job = { plc: name, began: Date.now(), done: false };
        mine.promise = work(name).catch(error => ({ deployed: false, why: error.message })).then(result => { Object.assign(mine, { done: true, result }); });
        return told(45);
      } },
    { name: "deploy_status", description: "How the deploy that was started with deploy stands: running, waiting (for a person), or ended with its result. Waits up to 45 s for its end, so call it again without a pause of your own.",
      inputSchema: schema(), readOnly: true, run: () => told(45) },
    { name: "show_in_editor", description: "Open something for the person: file (a source file at a line), ladder (the drawing of a LAD/FBD .xml), problems, monitor (values of a PLC), or compare_with_tia (the page where the person " +
      "compares the files with the TIA project and decides what to push; comparing may take minutes).",
      inputSchema: schema({ what: { type: "string", enum: ["file", "ladder", "problems", "monitor", "compare_with_tia"] }, file: text("For file and ladder: path in the project folder, such as north/Main.scl"),
        line: { type: "integer", minimum: 1 }, plc: PLC }, ["what"]), readOnly: true,
      run: async ({ what, file, line, plc }) => {
        if ((what === "file" || what === "ladder") && !file) throw new Error("file: which one?");
        // waits for it, but not for as long as the person looks at it or TIA Portal works
        const run = async (name, ...args) => {
          const said = await Promise.race([vscode.commands.executeCommand(name, ...args).then(r => ({ r }), error => ({ r: { failed: error.message } })), new Promise(done => setTimeout(done, 8000))]);
          if (said?.r?.failed) throw new Error(said.r.failed);
          return said ? "is open in the editor" : "is being opened in the editor; it is not there yet";
        };
        let how = "is open in the editor";
        if (what === "file") {
          const document = await vscode.workspace.openTextDocument(inside(file));
          const at = new vscode.Position(Math.min(line || 1, document.lineCount) - 1, 0);
          await vscode.window.showTextDocument(document, { viewColumn: vscode.ViewColumn.One, selection: new vscode.Range(at, at) });
        } else if (what === "ladder") {
          if (!/\.xml$/i.test(inside(file))) throw new Error(`${file} is not a LAD/FBD block (.xml): open it with what: file`);
          how = await run("tiaScl.showLadder", vscode.Uri.file(inside(file)));
        } else if (what === "problems") how = await run("workbench.actions.view.problems");
        else if (what === "monitor") how = await run("tiaScl.openMonitor", projectFiles.read(root()).plcs.length ? (await plcOf(plc)).name : undefined);
        else if (!deps.project()) throw new Error("no TIA project is chosen: the person chooses it under TIA Portal in the side bar");
        else how = await run("tiaScl.compare");
        return `${file || what} ${how}`;
      } },
    { name: "guide", description: `How things are done here. ${Object.entries(GUIDES).map(([k, v]) => `${k}: ${v}`).join(". ")}.`,
      inputSchema: schema({ topic: { type: "string", enum: Object.keys(GUIDES) } }, ["topic"]), readOnly: true,
      run: async ({ topic }) => fs.readFileSync(path.join(__dirname, "guide", `${topic}.md`), "utf8") }, ...code.tools];
  return { code, name: "plc-proof", version: require("./package.json").version, instructions: INSTRUCTIONS,
    tools: list.map(({ readOnly, destructive, ...tool }) => ({ ...tool, annotations: { readOnlyHint: !!readOnly, destructiveHint: !!destructive, openWorldHint: false } })) };
}

module.exports = { tools };
