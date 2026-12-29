// PLC status and confirmations, from one long-running helper: python vscode_bridge.py monitor.
// It reports the PLC's operating state, and (through a bridge that allows it) requests that wait for a
// person: a download or write to a real PLC. Those are answered on a page here (confirm.js); with the bridge's
// "totp" mode, allowing needs the code from the authenticator app on the person's phone.
const vscode = require("vscode");
const failures = require("./failures");
const confirm = require("./confirm");
const jobs = require("./jobs");
const readline = require("readline");

const OPEN = vscode.TreeItemCollapsibleState.None;

function icon(name, color) {
  return color ? new vscode.ThemeIcon(name, new vscode.ThemeColor(color)) : new vscode.ThemeIcon(name);
}

// Who asked, from the request's last "asked by:" line: {by, id, editor}. The bridge writes it: the user, then what the
// program says about itself ("anna (engineer), with PLC Proof 0.57.0 #3fa1c2 on PC").
function askedBy(request) {
  const by = [...String(request?.command || "").matchAll(/^\s*asked by:\s*(.+)$/gm)].at(-1)?.[1].trim() || "";
  return { by, id: /#(\w+)(?= on |, | \(|$)/.exec(by)?.[1], editor: /, with PLC Proof \S+ #/.test(by) };
}

class Status {
  // deps: {start, output, target: () => ip, lastDownload: () => {...}, window: this window's id}
  constructor(deps) {
    if (!deps.window) throw new Error("Status needs the window's id");
    this.deps = deps;
    this.state = undefined;  // {address, kind, state, instance?, error?}
    this.approvals = "unknown";  // "off" when the bridge takes no answers from the editor, else its mode
    this.open = new Map();  // id -> the request, while it may still be answered
    this.last = undefined;  // how the last one ended: {allowed, by, at, what}
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
  }

  refresh() { this.changed.fire(); }
  getTreeItem(item) { return item; }

  // the target PLC and its operating state: the head of the Online section
  getChildren(node) {
    if (node) return [];
    const row = (label, iconPath, description, tooltip, command, contextValue) =>
      Object.assign(new vscode.TreeItem(label, OPEN), { iconPath, description, tooltip, command, contextValue });
    const s = this.state;
    const ip = this.deps.target();
    const set = { command: "tiaScl.setTarget", title: "Set" };
    if (!ip) return [row("Choose the PLC…", icon("target"), "its address", undefined, set)];
    const running = s?.state === "RUN", stopped = s?.state === "STOP";
    const rows = [row(running ? "RUN" : stopped ? "STOP" : s ? "state unknown" : "reading…",
      running ? icon("pass-filled", "testing.iconPassed") : stopped ? icon("error", "testing.iconFailed")
        : icon("question", "problemsWarningIcon.foreground"),
      `${ip}${s?.error ? ` · ${failures.short(s.error)}` : ""}${s?.instance ? ` · PLCSIM ${s.instance}` : s?.kind === "real" ? " · real PLC" : ""}`,
      s?.error ? `Could not read the state: ${s.error}` : "Operating state, read every few seconds (read only). Click to change the target.",
      set, s?.kind === "plcsim" ? "target-plcsim" : "target"), ...this.answerRows()];
    rows[0].job = "cpu";
    if (s?.kind) rows.push(row("Downloads and writes",
      icon(s.confirm === false ? "unlock" : "shield"),
      s.confirm === false ? "go ahead" : "a person confirms each",
      s.confirm === false ? "The bridge runs with --confirm real: PLCSIM goes ahead." : "The bridge asks a person for every download and write to this PLC."));
    const last = this.deps.lastDownload();
    if (last) rows.push(row(last.ok ? "Last download" : "Last download failed", last.ok ? icon("pass", "testing.iconPassed") : icon("error", "testing.iconFailed"),
      last.ok ? "" : "the PLC runs its old program", `${last.text}\n${last.target}`));
    if (last) rows.at(-1).at = last.at;
    return rows;
  }

  // who confirms, for the Bridge section
  confirmations() {
    const row = (label, iconPath, description, tooltip) =>
      Object.assign(new vscode.TreeItem(label, OPEN), { iconPath, description, tooltip });
    const how = { totp: "here, with the authenticator code", open: "here too, without a code", off: "only at the TIA PC" }[this.approvals];
    const rows = [row("Confirmations", icon(this.approvals === "open" ? "unlock" : "shield"),
      how || "at the TIA PC", this.approvals === "open"
        ? "The bridge takes approvals from the editor without a code: anyone with the bridge's tokens, an AI agent on this machine included, can allow."
        : this.approvals === "totp" ? "Allowing here needs the 6-digit code from the authenticator app on your phone; an AI agent on this machine cannot see it."
          : "Only the window on the TIA PC's screen can allow a change to a real PLC.")];
    if (this.open.size) rows.push(row(`${this.open.size} waiting for you`, icon("bell-dot", "problemsWarningIcon.foreground")));
    return rows;
  }

  // ---- the helper ----
  start(context) {
    this.stop();
    if (this.deps.may && !this.deps.may()) return;  // nobody is logged in here: nothing is shown, and nobody asked
    const child = this.deps.start(["monitor", ...(this.deps.target() ? ["--address", this.deps.target()] : [])]);
    this.child = child;
    readline.createInterface({ input: child.stdout }).on("line", line => {
      let message;
      try { message = JSON.parse(line); } catch { return; }
      if (message.state) { this.state = message.state; this.refresh(); }
      if (message.approvals === "off") { this.approvals = "off"; this.refresh(); }
      if (message.approval) this.told(message.approval);
      if (message.error) {
        this.deps.output.appendLine(`confirmation: ${message.error}`);
        const approval = this.open.get(message.id);
        // a wrong code: the request still waits, so it can be answered again (5 wrong codes lock for 5 minutes)
        if (/no such request/.test(message.error)) this.settle(message.id);  // answered at the TIA PC a moment ago: no error
        else if (approval) {
          confirm.show(approval, answer => this.send(answer));
          confirm.wrong(approval.id, message.error.replace(/^bridge: HTTP \d+ /, "Not allowed: "));
        } else {
          vscode.window.showErrorMessage(`Confirmation: ${message.error}`);
          failures.note("confirmation", message.error, { title: "Confirmation: failed", stage: "plc" });
        }
      }
      if (message.answered) {
        this.settle(message.answered.id, message.answered.decided === "allowed", "here");
      }
      if (message.gone) this.settle(message.gone.id, message.gone.allowed, message.gone.by);
    });
    child.stderr.on("data", data => this.deps.output.append(String(data)));
    let last = "";
    child.stderr.on("data", data => { last = String(data).trim().split("\n").pop() || last; });
    const ended = why => {
      if (this.child !== child) return;  // stopped, or started anew
      this.child = this.state = undefined;
      for (const id of [...this.open.keys()]) this.settle(id);  // nobody would tell when they are answered
      failures.note("status", why, { title: "PLC state and confirmations: stopped", stage: "plc",
        fixes: [{ label: "Start again", icon: "refresh", command: "tiaScl.restartStatus" }] });
      this.refresh();
    };
    child.on("error", error => ended(error.message));
    child.on("exit", code => ended(last || `the helper ended (${code})`));
    failures.clear("status");
    if (!this.disposes) this.disposes = context.subscriptions.push({ dispose: () => this.stop() });
  }

  stop() {
    const child = this.child;
    this.child = undefined;
    if (child) { try { child.stdin.end(); child.kill(); } catch { } }
    for (const id of [...this.open.keys()]) this.settle(id);  // their pages close; the TIA PC's window still asks
  }

  watch(ip) {
    this.state = undefined;
    this.refresh();
    if (this.child) this.child.stdin.write(JSON.stringify({ address: ip || null }) + "\n");
  }

  send(answer) {
    if (this.child) this.child.stdin.write(JSON.stringify({ answer }) + "\n");
  }

  // Every window whose user may confirm is told of every request, whoever is logged in. It comes to the front in the
  // window that asked; the others only list it. One that no editor asked for (a script) has no window: all show it.
  told(approval) {
    const asked = askedBy(approval.request);
    approval.elsewhere = asked.editor && !!this.deps.window && asked.id !== this.deps.window;
    approval.by = asked.by;
    this.open.set(approval.id, approval);
    if (!approval.elsewhere) return this.ask(approval);
    this.approvals = approval.needs_code ? "totp" : "open";
    this.refresh();
  }

  // the page closes by itself when the request is answered at the TIA PC, or no longer waits
  ask(approval) {
    this.approvals = approval.needs_code ? "totp" : "open";
    this.refresh();
    jobs.confirming("Waiting for your confirmation: here, or on the TIA PC's screen");
    confirm.show(approval, answer => this.send(answer));
  }

  // the request is decided or timed out. allowed: undefined when the bridge did not say how
  settle(id, allowed, by) {
    const approval = this.open.get(id);
    confirm.close(id);
    if (!approval) return;
    this.open.delete(id);
    if (!approval.elsewhere || by === "here") this.last = { allowed, by, at: Date.now(), what: `${confirm.verbOf(approval.request || {})} ${approval.request?.address || ""}` };
    this.deps.output.appendLine(`confirmation ${id}: ${allowed === undefined ? "no longer waiting" : allowed ? "allowed" : "denied"}${by ? ` (${by})` : ""}`);
    if (![...this.open.values()].some(a => !a.elsewhere)) jobs.confirming(undefined);
    failures.clear("confirmation");
    this.refresh();
  }

  answerRows() {
    const row = (label, iconPath, description, more) => Object.assign(new vscode.TreeItem(label, OPEN), { iconPath, description }, more);
    const elsewhere = [...this.open.values()].filter(a => a.elsewhere).map(a => row("Asked in another window", icon("bell"), `${confirm.verbOf(a.request || {})} ${a.request?.address || ""}`,
      { id: `confirm:${a.id}`, tooltip: `${a.by}\nIt is answered there, or on the TIA PC. Click to answer it here.`, command: { command: "tiaScl.openConfirmation", title: "Answer", arguments: [a.id] } }));
    const rows = [...this.open.values()].filter(a => !a.elsewhere).map(a => row("Waiting for your confirmation", icon("bell-dot", "problemsWarningIcon.foreground"), `${confirm.verbOf(a.request || {})} ${a.request?.address || ""}: click to answer`,
      { id: `confirm:${a.id}`, tooltip: "The same question is on the TIA PC's screen. The first answer counts.", command: { command: "tiaScl.openConfirmation", title: "Answer", arguments: [a.id] } }));
    if (!rows.length && this.last) {
      const { allowed, by, at, what } = this.last;
      rows.push(row(allowed === undefined ? "Confirmation: no longer waiting" : allowed ? "Confirmed" : "Not confirmed",
        allowed === undefined ? icon("info") : allowed ? icon("pass", "testing.iconPassed") : icon("error", "testing.iconFailed"), by ? by.replace(/^the editor.*/, "here") : "",
        { at, tooltip: `${what}${by ? `\nanswered: ${by}` : "\nanswered at the TIA PC, or nobody answered in time"}` }));
    }
    return [...rows, ...elsewhere];
  }
}

module.exports = { Status, askedBy };
