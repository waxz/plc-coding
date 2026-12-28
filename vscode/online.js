"use strict";
// Online functions: devices on the network, download, upload, run state.
const vscode = require("vscode");
const scanPage = require("./scan");
const reports = require("./report");
const path = require("path");
const commissioning = require("./commissioning");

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

// deps: {bridge, output, chosenProject, pickProject}
function register(context, deps) {
  const { bridge, output, chosenProject, pickProject, targetChanged, projectChanged, status, plcChanged } = deps;
  const testing = context.extensionMode === vscode.ExtensionMode.Test;
  const state = context.workspaceState;
  const folder = () => vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
  // the target lives in commissioning/<PLC>.json (under git) and, as a cache, in the workspace state
  const keep = async (key, value) => { await state.update(key, value); commissioning.remember(folder(), key, value); };
  for (const [key, value] of Object.entries(commissioning.target(folder())))
    if (!state.get(key) && value) state.update(key, value);
  const target = () => ({ ip: state.get("ip"), interface: state.get("pcInterface") });
  let devices = [], instance, busy = false;

  const report = error => {
    output.appendLine(error.message);
    output.show(true);
    vscode.window.showErrorMessage(error.message.split("\n")[0].slice(0, 300));
    return { failed: error.message };
  };
  const command = (name, run) => context.subscriptions.push(vscode.commands.registerCommand(name,
    async (...args) => { try { return await run(...args); } catch (error) { return report(error); } }));
  const long = (title, args) => vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title },
    progress => bridge(args, message => progress.report({ message })));
  const confirm = async (message, detail, button) =>
    testing || await vscode.window.showWarningMessage(message, { modal: true, detail }, button) === button;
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
    if (node) return [];
    const { ip, interface: pc } = target();
    const run = (label, icon, name) => item(label, icon, { command: { command: name, title: label } });
    const chain = status();
    return [
      item("Deploy to PLC", chain.startsWith("\u2713") ? "pass-filled" : "rocket", { description: chain,
        tooltip: "Your files -> TIA project -> PLC: push, download, check", command: { command: "tiaScl.deploy", title: "Deploy" } }),
      run("Compare PLC \u2194 project", "git-compare", "tiaScl.comparePlc"),
      item(`PLC ${ip || "not set"}`, instance?.state === "Run" ? "pass-filled" : "circle-large-outline", {
        description: instance ? `${instance.state} (PLCSIM ${instance.name})` : "", tooltip: pc,
        contextValue: "target", command: { command: "tiaScl.setTarget", title: "Change" } }),
      run("Scan accessible devices…", "search", "tiaScl.scan"),
      ...(devices.length ? [item("Accessible devices", "list-tree", { id: "devices", collapsibleState: OPEN })] : []),
      run("Download to PLC…", "arrow-down", "tiaScl.download"),
      run("Upload from PLC…", "arrow-up", "tiaScl.upload"),
      run("Start CPU", "debug-start", "tiaScl.plcStart"),
      run("Stop CPU", "debug-stop", "tiaScl.plcStop"),
      run("Restart CPU", "debug-restart", "tiaScl.plcRestart")];
  }, x => x);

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
  const paint = () => scanPage.show(context, { ...view, target: state.get("ip") }, message => answered(message).catch(report));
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

  // "row": a PLC of the Runners view ({instance, address}); without one, the target PLC
  const control = (name, action, verb) => command(name, async row => {
    let of = row?.instance ? { name: row.instance, address: row.address } : undefined;
    if (!of) {
      if (!state.get("ip") && !await askIp()) return;
      await runState();
      if (!instance) {
        throw new Error(`No PLCSIM Advanced instance has ${state.get("ip")}. Only simulators can be started and stopped from here.`);
      }
      of = { name: instance.name, address: state.get("ip") };
    }
    if (!await confirm(`${verb} the CPU of ${of.name} (${of.address})?`,
      action === "start" ? "Its outputs are driven again." : "The program stops running and outputs go to their substitute values.", verb)) return;
    await long(`${verb} CPU`, ["plc", action, "--name", of.name]);
    await runState();
    deps.controlled?.();
    online.refresh();
    return instance;
  });
  control("tiaScl.plcStart", "start", "Start");
  control("tiaScl.plcStop", "stop", "Stop");
  control("tiaScl.plcRestart", "restart", "Restart");

  // "what" ("changes", "all" or "hardware") instead of asking which
  command("tiaScl.download", what => alone(async () => {
    const project = chosenProject() || await pickProject();
    const to = project && await need();
    if (!to) return;
    const kinds = [
      { id: "changes", label: "Software changes", words: ["--changes"], detail: "only the changed blocks" },
      { id: "all", label: "All software", words: [], detail: "every block" },
      { id: "hardware", label: "Hardware and software", words: ["--hardware"], detail: "the device configuration too" }];
    const how = kinds.find(k => k.id === what) || await vscode.window.showQuickPick(kinds, { title: "Download what?" });
    if (!how) return;
    if (!await confirm(`Download to the PLC at ${to.ip}?`,
      `${how.label} of ${project}\nthrough ${to.interface}.\n\nThe CPU may stop and is started again. What it runs now is replaced. ` +
      `The address is the one configured in the project: check that it is ${to.ip}.`, "Download")) return;
    const words = ["download", "--project", project, "--interface", to.interface, ...how.words];
    return reports.run(context, `Download to the PLC at ${to.ip}`, async page => {
    let result = await bridge(words, page.step);
    // an unknown certificate does not raise: TIA reports it in what it says about the download
    const said = [...result.messages.map(m => m.text), ...result.notes].join("\n");
    if (result.errors && /not trusted|--trust-plc/i.test(said) && !testing) {
      if (!await confirm("Trust this PLC's certificate?", said.slice(0, 1500), "Trust and download")) return;
      result = await bridge([...words, "--trust-plc"], page.step);
    }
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
    await state.update("lastDownload", { when: new Date().toLocaleString(), state: result.errors ? `failed: ${result.state}` : result.state,
      target: `${to.ip} through ${to.interface}` });
    deps.downloaded?.();
    await runState().catch(() => {});
    online.refresh();
    return result;
    });
  }));

  command("tiaScl.upload", (folder, take) => alone(async () => {
    const from = await need();
    if (!from) return;
    const remote = (vscode.workspace.getConfiguration("tiaScl").get("bridge") || "").trim();
    // through the bridge, the project is made on the TIA PC, in the bridge's work folder
    const into = remote ? { fsPath: "uploads" } : folder instanceof vscode.Uri ? folder : (await vscode.window.showOpenDialog({
      title: "Folder for the uploaded project", canSelectFolders: true, canSelectFiles: false,
      // beside the current project's folder, not wherever a file was opened last
      defaultUri: chosenProject() ? vscode.Uri.file(path.dirname(path.dirname(chosenProject()))) : undefined }))?.[0];
    if (!into) return;
    const result = await reports.run(context, `Upload from the PLC at ${from.ip}`, async page => {
      const got = await bridge(["upload", "--address", from.ip, "--interface", from.interface, "--into", into.fsPath,
        ...(testing ? ["--trust-plc"] : [])], page.step);
      got.messages.forEach(m => output.appendLine(`${m.state}: ${m.text}`));
      page.section({ title: "Upload", summary: got.state, messages: got.messages,
        rows: got.messages.filter(m => /^(error|warning)$/i.test(m.state)).map(m => ({ severity: m.state.toLowerCase(), message: m.text })) });
      page.verdict(!got.errors, got.errors ? `Upload failed: ${got.state}` : `Uploaded into ${got.project}`);
      return got;
    });
    if (result.errors) throw new Error(`Upload: ${result.state}, ${result.errors} error(s).`);
    if (take || !testing && await vscode.window.showInformationMessage(`Uploaded into ${result.project}`, "Use this project") === "Use this project") {
      await projectChanged(result.project);
      await vscode.commands.executeCommand("tiaScl.refresh");
    }
    return result;
  }));

  online.setIp = setIp;
  return online;
}

module.exports = { register };
