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
  const { bridge, output, chosenProject, pickProject, targetChanged, projectChanged, plcChanged, choosePlc, device } = deps;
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

  // "what" ("changes", "all", "hardware" or "first") instead of asking which; "plc": the PLC of a project with several
  command("tiaScl.download", (what, plc) => alone(async () => {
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
    if (!await confirm(erases ? `Erase the PLC at ${to.ip} and load ${name || "the project"}?` : `Download ${name ? `${name} ` : ""}to the PLC at ${to.ip}?`,
      `${how.label} of ${name ? `${name} in ` : ""}${project}\nthrough ${to.interface}.\n\nThis sends what the TIA project holds: push changed files first (Deploy does both).\n\n` +
      (erases ? "Everything on this PLC is DELETED first: its program, its data and its hardware configuration. This is for a new or empty PLC, not for one that runs a machine.\n\nThe CPU stops, and is started again afterwards."
        : "The CPU may stop and is started again. What it runs now is replaced.") +
      ` If the project has another address than ${to.ip} for this PLC, nothing is sent.`, erases ? "Erase and load" : "Download")) return;
    const words = ["download", "--project", project, "--interface", to.interface, "--address", to.ip, ...(name ? ["--device", name] : []), ...how.words];
    return reports.run(context, `Download to the PLC at ${to.ip}`, async page => {
    // TIA reports an unknown certificate in what it says about the download, or fails with it
    const untrusted = text => /not trusted|--trust-plc/i.test(text);
    let result, said;
    try {
      result = await bridge(words, page.step);
      said = [...result.messages.map(m => m.text), ...result.notes].join("\n");
    } catch (error) {
      if (!untrusted(error.message)) throw error;
      said = error.message;
    }
    if ((!result || result.errors) && untrusted(said)) {
      if (!await confirm("Trust this PLC's certificate?", said.slice(0, 1500), "Trust and download")) return;
      result = await bridge([...words, "--trust-plc"], page.step);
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
