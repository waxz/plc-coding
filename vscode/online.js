"use strict";
// Online functions: devices on the network, download, upload, run state.
const vscode = require("vscode");
const scanPage = require("./scan");
const reports = require("./report");
const compareView = require("./compare");
const path = require("path");
const commissioning = require("./commissioning");
const failures = require("./failures");
const jobs = require("./jobs");

const item = (label, icon, more) => Object.assign(new vscode.TreeItem(label, more?.collapsibleState),
  icon ? { iconPath: new vscode.ThemeIcon(icon) } : {}, more);
const OPEN = vscode.TreeItemCollapsibleState.Expanded;

class Tree {
  constructor(children, toItem) {
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
    this.getChildren = children;
    this.getTreeItem = toItem;
  }
  refresh() { this.changed.fire(); }
}

// deps: {bridge, output, chosenProject, pickProject, askProject(title): any project, which does not become the current one}
function register(context, deps) {
  const { bridge, output, chosenProject, pickProject, askProject, targetChanged, projectChanged, plcChanged, choosePlc, beforeDownload, afterDownload, agreed, device } = deps;
  const testing = context.extensionMode === vscode.ExtensionMode.Test;
  const state = context.workspaceState;
  const folder = () => require("./project").folder();
  // the target lives in commissioning/<PLC>.json (under git) and, as a cache, in the workspace state
  const keep = async (key, value) => { await state.update(key, value); commissioning.remember(folder(), key, value); };
  for (const [key, value] of Object.entries(commissioning.target(folder())))
    if (!state.get(key) && value) state.update(key, value);
  const target = () => ({ ip: state.get("ip"), interface: state.get("pcInterface") });
  let devices = [], instance, busy = false;

  const report = error => {
    output.appendLine(error.message);
    vscode.window.showErrorMessage(failures.short(error.message));  // and the side bar keeps it, with what helps
    return { failed: error.message };
  };
  const command = (name, run) => context.subscriptions.push(failures.command(name,
    async (...args) => { try { return await run(...args); } catch (error) { return report(error); } }));
  const long = (title, args) => vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title },
    progress => bridge(args, message => { jobs.step(message); progress.report({ message }); }));
  const confirm = async (message, detail, button) =>
    testing || await jobs.asking("Waiting for your answer in the dialog", () => vscode.window.showWarningMessage(message, { modal: true, detail }, button)) === button;
  // how the last download to each address ended: the Monitor says it when the PLC lacks a variable
  const loaded = async (to, ok, text) => {
    await state.update("loads", { ...state.get("loads"), [to.ip]: { ok, text, at: Date.now(), when: new Date().toLocaleString(), target: `${to.ip} through ${to.interface}` } });
    deps.downloaded?.();
  };
  // one TIA job at a time
  const alone = async run => {
    if (busy) throw new Error("another TIA Portal job is still running");
    busy = true;
    try { return await run(); } finally { busy = false; }
  };

  // ---- the target ----
  const setIp = async ip => { await keep("ip", ip); targetChanged(ip); online?.refresh(); };
  async function askIp() {
    const ip = await vscode.window.showInputBox({ title: "IP address of the PLC", value: state.get("ip") || "192.168.0.1",
      validateInput: v => /^(\d{1,3}\.){3}\d{1,3}$/.test(v) ? undefined : "an IPv4 address" });
    if (ip) await setIp(ip);
    return ip;
  }
  // "wanted": part of an adapter's description, instead of asking
  async function askInterface(wanted) {
    const { interfaces } = await bridge(["interfaces"], () => {});
    const choices = interfaces.map(a => ({ label: a.name, description: a.description, detail: a.addresses.join(", "), adapter: a }));
    const picked = typeof wanted === "string" ? choices.find(c => c.description.includes(wanted))
      // the one used last comes first, so Enter takes it
      : await vscode.window.showQuickPick(choices.sort((a, b) => rank(a.adapter) - rank(b.adapter)),
        { title: "Network interface of this PC", placeHolder: "PLCSIM Advanced: the Siemens PLCSIM Virtual Ethernet Adapter" });
    if (picked) await keep("pcInterface", picked.adapter.description);
    return picked?.adapter;
  }
  const need = async () => {
    const ip = state.get("ip") || await askIp();
    const pc = ip && (state.get("pcInterface") || (await askInterface())?.description);
    return pc ? { ip, interface: pc } : undefined;
  };

  async function runState() {
    const { instances } = await bridge(["plc", "list"], () => {});
    instance = instances.find(i => i.addresses.includes(state.get("ip")));
    return instances;
  }

  const online = new Tree(node => {
    if (node?.id === "devices") return devices.map(d => item(d.name || d.mac, "server", {
      description: `${d.ip || "no IP"}  ${d.type}`, tooltip: `${d.mac}\n${d.role}`, contextValue: "device", device: d,
      command: { command: "tiaScl.useDevice", title: "Use", arguments: [d] } }));
    return [];
  }, x => x);
  // [the rows of the last scan, how many it found]: the PLC stage adds what is done to the chosen one
  online.parts = () => [devices.length ? [item("Accessible devices", "list-tree", { id: "devices", collapsibleState: OPEN })] : [], devices.length];

  command("tiaScl.setTarget", async (ip, pc) => {
    if (typeof ip === "string") await setIp(ip);
    else if (!await askIp()) return;
    await askInterface(pc);
    online.refresh();
    return target();
  });
  command("tiaScl.useDevice", async chosen => {
    const device = chosen.device || chosen;  // the button beside a row passes the row, a click the device
    if (!device.ip || device.ip === "0.0.0.0") throw new Error(`${device.name || device.mac} has no IP address`);
    await setIp(device.ip);
    await runState();
    online.refresh();
  });
  // the one asked for, the one used last, the simulator's; a loopback adapter last
  const rank = (adapter, wanted) => wanted && adapter.description.includes(wanted) ? 0 : adapter.description === state.get("pcInterface") ? 1
    : adapter.description.includes("PLCSIM") ? 2 : adapter.description.includes("Loopback") ? 4 : 3;
  let view;
  const paint = () => scanPage.show(context, { ...view, target: state.get("ip") }, message => answered(message).then(() => failures.clear("scan"), error => failures.note("scan", report(error).failed)));
  async function scan(index) {
    const adapter = view.interfaces[index];
    await keep("pcInterface", adapter.description);
    view = { ...view, selected: index, devices: undefined, error: undefined, busy: true };
    paint();
    try {
      const found = await bridge(["scan", "--interface", adapter.id], () => {});
      devices = found.devices;
      view = { ...view, devices, busy: false };
      return found;
    } catch (error) {
      view = { ...view, busy: false, error: error.message.split("\n")[0] };
      throw error;
    } finally {
      paint();
      online.refresh();
    }
  }
  async function answered(message) {
    if (message.scan !== undefined && !view.busy) return scan(message.scan);
    if (message.connect !== undefined) {
      await vscode.commands.executeCommand("tiaScl.useDevice", view.devices[message.connect]);
      paint();
    }
  }
  command("tiaScl.scan", async wanted => {
    const { interfaces } = await bridge(["interfaces"], () => {});
    if (!interfaces.length) throw new Error("this PC has no network interface to scan");
    const best = [...interfaces].sort((a, b) => rank(a, typeof wanted === "string" ? wanted : undefined) - rank(b, typeof wanted === "string" ? wanted : undefined))[0];
    view = { interfaces };
    return scan(interfaces.indexOf(best));
  });
  command("tiaScl.plcState", async () => { const all = await runState(); online.refresh(); return all; });

  // Start, STOP and restart of the target PLC: PLCSIM instances only
  const control = (name, action, verb) => command(name, async () => {
    if (!state.get("ip") && !await askIp()) return;
    await runState();
    if (!instance) {
      throw new Error(`No PLCSIM Advanced instance has ${state.get("ip")}. Only simulators can be started and stopped from here.`);
    }
    if (!await confirm(`${verb} the CPU of ${instance.name} (${state.get("ip")})?`,
      action === "start" ? "Its outputs are driven again." : "The program stops running and outputs go to their substitute values.", verb)) return;
    await long(`${verb} CPU`, ["plc", action, "--name", instance.name]);
    await runState();
    online.refresh();
    deps.downloaded?.();  // the state shown is out of date
    return instance;
  });
  control("tiaScl.plcStart", "start", "Start");
  control("tiaScl.plcStop", "stop", "Stop");
  control("tiaScl.plcRestart", "restart", "Restart");

  // "what" ("changes", "all", "hardware" or "first") instead of asking which; "plc": the PLC of a project with several.
  // "compared": true from Deploy, which has just compared the files with the project; "anyway" from the compare window,
  // where the person saw what differs. Everyone else gets the comparison done here, and with differences waits in it.
  command("tiaScl.download", (what, plc, compared) => alone(async () => {
    const project = chosenProject() || await pickProject();
    if (!project) return;
    const chosen = await choosePlc(plc);  // with several PLCs: named or asked for, never the first
    if (!chosen) return;
    const name = chosen.name || device();
    const to = await need();
    if (!to) return;
    const kinds = [
      { id: "changes", label: "Software changes", words: ["--changes"], detail: "only the changed blocks" },
      { id: "all", label: "All software", words: [], detail: "every block" },
      { id: "hardware", label: "Hardware and software", words: ["--hardware"], detail: "the device configuration too" },
      { id: "first", label: "First load (erases the PLC)", words: ["--first-load"], detail: "for a new or empty PLC: clears it, then hardware and software" }];
    const how = kinds.find(k => k.id === what) || await vscode.window.showQuickPick(kinds, { title: "Download what?" });
    if (!how) return;
    const erases = how.id === "first";
    let differ = [], lacking = 0;
    const again = { label: "Try the download again", icon: "refresh", command: "tiaScl.download", args: [how.id, chosen.name] };
    if (compared !== true && folder()) {  // without a folder there are no files to compare
      jobs.phase("compare");
      const found = await beforeDownload({ what: how.id, plc: chosen.name, name, ip: to.ip, anyway: compared === "anyway" });
      if (found?.failed) {  // no comparison, no download
        const failed = `Not compared, so nothing was downloaded: ${found.failed}`;
        return { failed, fixes: [again] };
      }
      if (!found) return;
      differ = found.differ;
      lacking = found.lacking || 0;
      if (found.waits) {
        jobs.verdict(undefined, `Waiting: ${differ.length} object(s) differ. Resolve them in the compare window, then continue there.`);
        return { waiting: true };
      }
    }
    const ahead = (lacking ? `THE TIA PROJECT LACKS ${lacking} of your objects: the PLC will not have them after this download.\n\n` : "") + (differ.length ? `YOUR FILES DIFFER from the TIA project in ${differ.length} object(s): ${differ.slice(0, 10).join(", ")}${differ.length > 10 ? ", \u2026" : ""}.\n` +
      "They are NOT downloaded as they are in your files. Cancel to push or pull first: the comparison is open.\n\n" : "");
    jobs.phase("ask");
    const allowed = compared === true && how.id === "changes" && agreed?.(to.ip, project);  // the same, in an AI's deploy
    if (!allowed && !await confirm(erases ? `Erase the PLC at ${to.ip} and load ${name || "the project"}?` : `Download ${name ? `${name} ` : ""}to the PLC at ${to.ip}?`,
      `${ahead}${how.label} of ${name ? `${name} in ` : ""}${project}\nthrough ${to.interface}.\n\nThis sends what the TIA project holds: push changed files first (Deploy does both).\n\n` +
      (erases ? "Everything on this PLC is DELETED first: its program, its data and its hardware configuration. This is for a new or empty PLC, not for one that runs a machine.\n\nThe CPU stops, and is started again afterwards."
        : how.id === "hardware" ? "The CPU STOPS for this, and is started again. Its device configuration (modules, addresses, CPU settings) and its program are replaced by those of the project."
        : "The CPU may stop and is started again. What it runs now is replaced.") +
      ` If the project has another address than ${to.ip} for this PLC, nothing is sent.`, erases ? (differ.length ? "Erase and load anyway" : "Erase and load") : differ.length ? "Download anyway" : "Download")) return;
    const words = ["download", "--project", project, "--interface", to.interface, "--address", to.ip, ...(name ? ["--device", name] : []), ...(folder() ? ["--root", folder()] : []), ...how.words];
    const loading = reports.run(context, `Download to the PLC at ${to.ip}`, async page => {
    const step = text => { jobs.phase(/^Compiling/.test(text) ? "compile" : /^Downloading/.test(text) ? "load" : ""); page.step(text); };
    // Two things TIA wants to know first. It says so in its messages about the download, or fails with it: then the
    // person is asked, and it is sent again with the answer.
    const questions = [
      { option: "--trust-plc", when: /not trusted|--trust-plc/i, title: "Trust this PLC's certificate?", detail: said => said.slice(0, 1500), button: "Trust and Download", no: "the PLC's certificate was not trusted" },
      { option: "--reinitialize", when: /DataBlockReinitialization/, title: "Reset the values of the changed data blocks?", button: "Reset and Download", no: "the changed data blocks were not to be reset",
        detail: () => `The structure of one or more data blocks changed since the last download to ${to.ip}. TIA can only load them by setting ALL their values back to the start values: what they hold now (counters, setpoints, recipes) is lost.\n\nThe CPU stops for this and is started again.\n\nNothing has been loaded so far.` }];
    let result;
    for (;;) {
      let said, failed;
      result = undefined;
      try {
        result = await bridge(words, step);
        said = [...result.messages.map(m => m.text), ...result.notes].join("\n");
      } catch (error) { failed = error; said = error.message; }
      const asks = (failed || result.errors) && questions.find(q => q.when.test(said) && !words.includes(q.option));
      if (!asks) {
        if (failed) { await loaded(to, false, failures.short(failed.message)); throw failed; }
        break;
      }
      if (!await confirm(asks.title, asks.detail(said), asks.button)) {
        page.verdict(false, `Nothing was loaded: ${asks.no}.`);
        await loaded(to, false, `nothing was loaded: ${asks.no}`);
        return;
      }
      words.push(asks.option);
    }
    if (result.errors && !erases && /left at TIA's default: (ResetModule|OverwriteSystemData)/.test(result.notes.join("\n")))
      result.notes.push("TIA wants to clear this PLC first. If it is a new or empty one, use Download to device > First load (erases the PLC).");
    result.messages.forEach(m => output.appendLine(`${m.state}: ${m.text}`));
    result.notes.forEach(n => output.appendLine(n));
    plcChanged();  // what was compared is history
    const compiled = result.compiled || [];
    if (compiled.length) {
      page.section({ title: "Compile before the download", summary: reports.tally(reports.count(compiled, "error"), reports.count(compiled, "warning")),
        rows: compiled, messages: result.said });
    }
    const said_ = result.messages.filter(m => /^(error|warning)$/i.test(m.state)).map(m => ({ severity: m.state.toLowerCase(), message: m.text }));
    page.section({ title: "Download", summary: `${result.state}: ${reports.tally(result.errors, result.warnings)}`, rows: said_,
      messages: [...result.messages, ...result.notes.map(text => ({ text }))] });
    page.verdict(!result.errors, result.errors ? `Download failed: ${result.state}` : `Downloaded to the PLC at ${to.ip}: ${result.state}`);
    await loaded(to, !result.errors, result.errors ? said_.find(r => r.severity === "error")?.message || result.state : result.state);
    if (!result.errors && compared !== true && folder()) {  // Deploy compares for itself
      jobs.phase("check");
      page.step("Comparing files, project and PLC…");
      result.checked = await afterDownload(to.ip);
      const { ok, loaded: runs, text } = result.checked;  // a file that differs does not make the download a failure
      page.verdict(ok || !!runs, `Downloaded to the PLC at ${to.ip}: ${result.state}. ${ok ? `Compared: ${text}` : runs ? `The PLC runs what the TIA project holds. Still open: ${text}. Compare and Synchronize them` : `But: ${text}`}.`);
    }
    await runState().catch(() => {});
    online.refresh();
    return result;
    });
    return loading.catch(error => ({ ...report(error), fixes: [again] }));
  }));

  // The PLC's program into a TIA project that exists: first what would change, then, after one question, the change.
  async function uploadInto(from, project) {
    const name = path.win32.basename(String(project)), base = ["upload-into", "--root", folder(), "--project", project, "--address", from.ip];
    const finish = (page, result, done) => {
      const messages = result.messages || [];
      page.section({ title: "TIA project", summary: result.saved ? "saved" : "not saved", messages,
        rows: result.findings || messages.filter(m => /^(error|warning)$/i.test(m.state)).map(m => ({ severity: m.state.toLowerCase(), message: m.text })) });
      const why = result.conflicts?.length ? `changed in TIA meanwhile, or not readable there: ${result.conflicts.map(f => path.basename(f)).join(", ")}` : `${result.errors} error(s)`;
      page.verdict(result.saved, result.saved ? done : `Not saved, ${name} is as it was: ${why}`);
      return result;
    };
    return reports.run(context, `Upload from the PLC at ${from.ip} into ${name}`, async page => {
      const asStation = async () => {
        if (!await confirm(`Add the PLC at ${from.ip} to ${name} as a new station?`, "Its hardware and its program are read from the PLC. The project is backed up first, then saved. The PLC is only read.", "Upload")) return;
        jobs.phase("write");
        const result = await bridge([...base, "--station", "--interface", from.interface, ...(testing ? ["--trust-plc"] : [])], page.step);
        return finish(page, result, `${name} has a new station: ${result.added.join(", ") || from.ip}`);
      };
      jobs.phase("read");
      const got = await bridge(["upload", "--address", from.ip, "--interface", from.interface, "--into", remoteUrl() ? "uploads" : path.join(folder(), ".tia-sync", "uploads"), ...(testing ? ["--trust-plc"] : [])], page.step);
      if (got.errors) {
        page.section({ title: "Upload", summary: got.state, messages: got.messages, rows: got.messages.map(m => ({ severity: m.state.toLowerCase(), message: m.text })) });
        page.verdict(false, `Upload failed: ${got.state}. ${name} is as it was.`);
        return got;
      }
      await state.update("lastUpload", { project: got.project, ip: from.ip, when: new Date().toLocaleString() });
      jobs.phase("compare");
      const look = device => bridge([...base, "--look", "--uploaded", got.project, ...(device ? ["--device", device] : [])], page.step);
      let found;
      try { found = await look(); }
      catch (error) {  // no PLC of the project is at this address, or several are
        const names = /address .* in the project; it has: (.+)$/m.exec(error.message)?.[1].split(", ").filter(n => n !== "none");
        if (!names) throw error;
        const pick = await vscode.window.showQuickPick([{ label: "$(add) As a new station", detail: "Hardware and program, beside what the project has", station: true },
          ...names.map(label => ({ label, detail: "Its program is replaced; its hardware stays" }))], { title: `${error.message.split("\n")[0].split(" in the project")[0]} in ${name}. Where does the upload go?`, ignoreFocusOut: true });
        if (!pick) return void page.verdict(false, `Nothing was changed in ${name}.`, true);
        if (pick.station) return await asStation() || void page.verdict(false, `Nothing was changed in ${name}.`, true);
        found = await look(pick.label);
      }
      const { device, plan } = found, count = plan.replace.length + plan.add.length + plan.delete.length;
      const left = plan.left.length ? ` Not readable in the upload, so left as they are: ${plan.left.slice(0, 5).join("; ")}` : "";
      if (!count) { page.verdict(true, `${device} in ${name} already has what the PLC runs.${left}`); return { ...found, saved: false, same: true }; }
      page.verdict(true, `Uploaded. ${count} object${count > 1 ? "s" : ""} of ${device} in ${name} differ${count > 1 ? "" : "s"}: choose in the compare window what is written. Nothing is written yet.${left}`);
      choose({ rows: plan.rows, device, name, base, from, finish, project, decided: new Set() });
      return { ...found, saved: false };
    });
  }

  // The upload against the PLC of the TIA project, in the compare window: object by object what is written into it.
  // Left the project, right the PLC. view: {rows, device, name, base: the job's arguments, from, finish, project, decided, said}
  function choose(view) {
    const { rows, device, name, from } = view, root = path.join(folder(), ".tia-sync", "transfer");
    const other = { into: name, side: "PLC", label: `PLC ${from.ip}` }, at = file => vscode.Uri.file(path.join(root, file)), theirs = file => at(`.tia-sync/compare-other/${file}`);
    deps.typed(rows, root, file => at(file).fsPath, other);
    compareView.show(context, rows, undefined, async message => {
      const row = file => rows.find(r => r.file === file);
      if (message.select && row(message.select)) {
        const { file } = row(message.select);
        const detail = await deps.versions(row(file), { mine: at(file), theirs: theirs(file), base: at(`.tia-sync/base/${file}`) }, { mine: "TIA project", theirs: other.label, short: "the PLC's" });
        return compareView.post({ detail: { ...detail, mergeable: false } });
      }
      if (message.diff && row(message.diff)) return deps.diff(theirs(message.diff), at(message.diff), `${row(message.diff).name}: ${other.label} \u2194 ${name}`, message.diff);
      if (message.again) return vscode.commands.executeCommand("tiaScl.upload", undefined, undefined, view.project);
      if (!message.apply) return;
      const items = message.apply.filter(i => row(i.file) && !view.decided.has(i.file) && compareView.operations(row(i.file), other).some(o => o[0] === i.side && o[0] !== "none"));
      const list = (word, test) => { const names = items.filter(i => test(i, row(i.file))).map(i => row(i.file).name); return names.length ? `${word} (${names.length}): ${names.slice(0, 15).join(", ")}${names.length > 15 ? ", \u2026" : ""}` : ""; };
      if (!items.length || !await confirm(`Write to ${device} of ${name}?`, `${[list("Replace", (i, r) => i.side === "tia" && r.status !== "only-tia"), list("Add", (i, r) => r.status === "only-tia"),
        list("DELETE, because the PLC does not have it", i => i.side === "delete")].filter(Boolean).join("\n\n")}\n\nThe project is backed up first, and saved only if it compiles. The PLC and your files are not changed.`, "Write to the Project")) return choose(view);
      let result;
      try {
        result = await jobs.run("upload", [], () => alone(() => reports.run(context, `Write the upload from ${from.ip} into ${name}`, async page => {
          jobs.phase("write");
          return view.finish(page, await bridge([...view.base, "--device", device, "--only", ...items.map(i => i.file)], page.step), `${items.length} object${items.length > 1 ? "s" : ""} of the PLC at ${from.ip} written into ${device} of ${name}`);
        })), failures.short);
      } catch (error) { failures.note("upload", report(error).failed); compareView.post({ idle: true }); return { failed: error.message }; }
      if (!result.saved) { compareView.post({ idle: true }); return result; }  // the report says why
      failures.clear("upload");
      for (const i of items) view.decided.add(i.file);
      view.said = `${view.decided.size} object${view.decided.size > 1 ? "s" : ""} written, compiled and saved.`;
      choose(view);
      if (view.project === chosenProject()) {
        await vscode.commands.executeCommand("tiaScl.refresh");
        offer(name);
      }
      return result;
    }, undefined, other, view.decided, { own: `${device} in ${name}`, said: view.said });
  }
  // not waited for: a message nobody answers must not keep the job open
  const offer = name => testing || vscode.window.showInformationMessage(`${name} has the PLC's program now. Bring it into your files too?`, "Get Code from TIA")
    .then(answer => answer && vscode.commands.executeCommand("tiaScl.pullSoftware"));
  const remoteUrl = () => (vscode.workspace.getConfiguration("tiaScl").get("bridge") || "").trim();

  // where: "current", "new", or a TIA project's file; asked when not given
  command("tiaScl.upload", (folder, take, where) => alone(async () => {
    const from = await need();
    if (!from) return;
    const now = chosenProject();
    if (!where && !take && !(folder instanceof vscode.Uri)) {
      where = (await vscode.window.showQuickPick([
        ...(now ? [{ label: `$(server-environment) Into ${path.win32.basename(String(now))}`, description: "the project you work on", detail: "Replaces that PLC's program in it. You compare, and choose object by object what is written; a backup is made.", id: "current" }] : []),
        { label: "$(folder-opened) Into another TIA project\u2026", detail: "The same, in a project you choose", id: "other" },
        { label: "$(new-folder) Into a new TIA project", detail: "Hardware and program, on their own. To compare and merge into your files.", id: "new" }],
      { title: `Upload the software of the PLC at ${from.ip}`, placeHolder: "The PLC is only read" }))?.id;
      if (!where) return;
    }
    if (where === "other") where = await askProject("TIA project to upload into");
    if (where === "current") where = now;
    if (where === undefined && !take && !(folder instanceof vscode.Uri)) return;
    if (where && where !== "new") {
      const result = await uploadInto(from, where);
      if (result?.saved && where === now) {
        await vscode.commands.executeCommand("tiaScl.refresh");
        offer(path.win32.basename(String(where)));
      }
      return result;
    }
    const remote = (vscode.workspace.getConfiguration("tiaScl").get("bridge") || "").trim();
    // through the bridge, the project is made on the TIA PC, in the bridge's work folder
    const into = remote ? { fsPath: "uploads" } : folder instanceof vscode.Uri ? folder : (await vscode.window.showOpenDialog({
      title: "Folder for the uploaded project", canSelectFolders: true, canSelectFiles: false,
      // beside the current project's folder, not wherever a file was opened last
      defaultUri: chosenProject() ? vscode.Uri.file(path.dirname(path.dirname(chosenProject()))) : undefined }))?.[0];
    if (!into) return;
    const result = await reports.run(context, `Upload from the PLC at ${from.ip}`, async page => {
      jobs.phase("read");
      const got = await bridge(["upload", "--address", from.ip, "--interface", from.interface, "--into", into.fsPath,
        ...(testing ? ["--trust-plc"] : [])], page.step);
      got.messages.forEach(m => output.appendLine(`${m.state}: ${m.text}`));
      page.section({ title: "Upload", summary: got.state, messages: got.messages,
        rows: got.messages.filter(m => /^(error|warning)$/i.test(m.state)).map(m => ({ severity: m.state.toLowerCase(), message: m.text })) });
      page.verdict(!got.errors, got.errors ? `Upload failed: ${got.state}` : `Uploaded into ${got.project}`);
      return got;
    });
    if (result.errors) throw new Error(`Upload: ${result.state}, ${result.errors} error(s).`);
    const when = new Date().toLocaleString();
    await state.update("lastUpload", { project: result.project, ip: from.ip, when });
    const go = async next => {
      if (next === "compare" || next === "Compare and Merge")
        return { ...result, compared: await vscode.commands.executeCommand("tiaScl.compareOther", result.project, `PLC ${from.ip} (${when})`, "PLC") };
      if (next) {
        await projectChanged(result.project);
        await vscode.commands.executeCommand("tiaScl.refresh");
      }
      return result;
    };
    if (take) return go(take);
    // not waited for: it may stay open for good, and no other TIA job could start until then
    if (!testing) vscode.window.showInformationMessage(`The software of ${from.ip} is in the new TIA project ${path.win32.basename(String(result.project))}. The project you work on is as it was.`,
      "Compare and Merge", "Work on the New Project").then(go).catch(report);
    return result;
  }));

  online.setIp = setIp;
  return online;
}

module.exports = { register };
