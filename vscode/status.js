// PLC status and confirmations, from one long-running helper: python vscode_bridge.py monitor.
// It reports the PLC's operating state, and (through a bridge that allows it) requests that wait for a
// person: a download or write to a real PLC. Those are answered here in a modal dialog; with the bridge's
// "totp" mode, allowing needs the code from the authenticator app on the person's phone.
const vscode = require("vscode");
const readline = require("readline");

const OPEN = vscode.TreeItemCollapsibleState.None;

function icon(name, color) {
  return color ? new vscode.ThemeIcon(name, new vscode.ThemeColor(color)) : new vscode.ThemeIcon(name);
}

class Status {
  // deps: {start, output, target: () => ip, bridgeUrl: () => url, lastDownload: () => {...}, chain: () => text}
  constructor(deps) {
    this.deps = deps;
    this.state = undefined;  // {address, kind, state, instance?, error?}
    this.approvals = "unknown";  // "off" when the bridge takes no answers from the editor, else its mode
    this.waiting = 0;  // requests shown and not answered yet
    this.open = new Map();  // id -> the request, while it may still be answered
    this.changed = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.changed.event;
  }

  refresh() { this.changed.fire(); }
  getTreeItem(item) { return item; }

  getChildren(node) {
    if (node) return [];
    const row = (label, iconPath, description, tooltip, command) =>
      Object.assign(new vscode.TreeItem(label, OPEN), { iconPath, description, tooltip, command });
    const s = this.state;
    const ip = this.deps.target();
    const rows = [];
    if (!ip) {
      rows.push(row("No PLC chosen", icon("circle-large-outline"), "set the target PLC", undefined,
        { command: "tiaScl.setTarget", title: "Set" }));
    } else {
      const running = s?.state === "RUN", stopped = s?.state === "STOP";
      rows.push(row(running ? "RUN" : stopped ? "STOP" : s ? "state unknown" : "reading…",
        running ? icon("pass-filled", "testing.iconPassed") : stopped ? icon("error", "testing.iconFailed")
          : icon("question", "problemsWarningIcon.foreground"),
        `${ip}${s?.instance ? ` · PLCSIM ${s.instance}` : s?.kind === "real" ? " · real PLC" : ""}`,
        s?.error ? `Could not read the state: ${s.error}` : "Operating state, read every few seconds (read only)."));
      if (s?.kind) rows.push(row(s.kind === "plcsim" ? "Simulator" : "Real PLC",
        icon(s.kind === "plcsim" ? "vm" : "warning", s.kind === "plcsim" ? undefined : "problemsWarningIcon.foreground"),
        s.confirm === false ? "downloads and writes go ahead" : "a person confirms every download and write",
        s.confirm === false ? "The bridge runs with --confirm real: PLCSIM goes ahead." : "The bridge asks a person for every download and write to this PLC."));
    }
    const url = this.deps.bridgeUrl();
    rows.push(row(url ? `Bridge ${url.replace(/^https?:\/\//, "")}` : "TIA Portal on this machine", icon(url ? "cloud" : "server"),
      url ? "TIA PC" : "", undefined, { command: "tiaScl.setBridge", title: "Change" }));
    if (url) {
      const how = { totp: "here, with the authenticator code", open: "here too, without a code", off: "only at the TIA PC" }[this.approvals];
      rows.push(row("Confirmations", icon(this.approvals === "open" ? "unlock" : "shield"),
        how || "at the TIA PC", this.approvals === "open"
          ? "The bridge takes approvals from the editor without a code: anyone with the bridge's tokens, an AI agent on this machine included, can allow."
          : this.approvals === "totp" ? "Allowing here needs the 6-digit code from the authenticator app on your phone; an AI agent on this machine cannot see it."
            : "Only the window on the TIA PC's screen can allow a change to a real PLC."));
      if (this.waiting) rows.push(row(`${this.waiting} waiting for you`, icon("bell-dot", "problemsWarningIcon.foreground")));
    }
    const last = this.deps.lastDownload();
    if (last) rows.push(row("Last download", icon("arrow-down"), `${last.when} · ${last.state}`, last.target));
    const chain = this.deps.chain();
    if (chain) rows.push(row("Deploy", icon(chain.startsWith("✓") ? "pass" : "rocket"), chain));
    return rows;
  }

  // ---- the helper ----
  start(context) {
    this.stop();
    const child = this.deps.start(["monitor", ...(this.deps.target() ? ["--address", this.deps.target()] : [])]);
    this.child = child;
    readline.createInterface({ input: child.stdout }).on("line", line => {
      let message;
      try { message = JSON.parse(line); } catch { return; }
      if (message.state) { this.state = message.state; this.refresh(); }
      if (message.approvals === "off") { this.approvals = "off"; this.refresh(); }
      if (message.approval) { this.open.set(message.approval.id, message.approval); this.ask(message.approval); }
      if (message.error) {
        this.deps.output.appendLine(`confirmation: ${message.error}`);
        const approval = this.open.get(message.id);
        // a wrong code: the request still waits, so it can be answered again (5 wrong codes lock for 5 minutes)
        if (approval && !/no such request|locked/.test(message.error)) {
          vscode.window.showErrorMessage(`Not allowed: ${message.error}`, "Try again", "Deny").then(choice => {
            if (choice === "Try again") this.ask(approval);
            else if (choice === "Deny") this.send({ id: approval.id, allow: false });
          });
        } else vscode.window.showErrorMessage(`Confirmation: ${message.error}`);
      }
      if (message.answered) {
        this.open.delete(message.answered.id);
        this.deps.output.appendLine(`confirmation ${message.answered.id}: ${message.answered.decided}`);
      }
    });
    child.stderr.on("data", data => this.deps.output.append(String(data)));
    child.on("exit", () => { if (this.child === child) this.child = undefined; });
    context.subscriptions.push({ dispose: () => this.stop() });
  }

  stop() {
    if (this.child) { try { this.child.stdin.end(); this.child.kill(); } catch { } }
    this.child = undefined;
  }

  watch(ip) {
    this.state = undefined;
    this.refresh();
    if (this.child) this.child.stdin.write(JSON.stringify({ address: ip || null }) + "\n");
  }

  send(answer) {
    if (this.child) this.child.stdin.write(JSON.stringify({ answer }) + "\n");
  }

  async ask(approval) {
    const request = approval.request || {};
    this.approvals = approval.needs_code ? "totp" : "open";
    this.waiting++;
    this.refresh();
    try {
      const verb = request.action === "download" ? "Download to" : "Write to";
      const buttons = ["Allow", ...(request.action === "write" ? ["Allow writes for 10 minutes"] : [])];
      const detail = (request.command || JSON.stringify(request, null, 1))
        + (approval.needs_code ? "\n\nAllowing needs the 6-digit code from the authenticator app on your phone." : "")
        + "\n\nThe same request is shown on the TIA PC's screen; the first answer decides.";
      const choice = await vscode.window.showWarningMessage(`${verb} the ${request.target || "real PLC"} at ${request.address}?`,
        { modal: true, detail }, ...buttons);
      if (!choice) return this.send({ id: approval.id, allow: false });
      const scope = choice === "Allow" ? "once" : "session";
      let code;
      if (approval.needs_code) {
        code = await vscode.window.showInputBox({ title: `Authenticator code to allow: ${verb.toLowerCase()} ${request.address}`,
          prompt: "the 6 digits your authenticator app shows for plc-coding (they change every 30 s)", ignoreFocusOut: true,
          validateInput: text => /^\d{6}$/.test(text.trim()) ? undefined : "6 digits" });
        if (!code) return this.send({ id: approval.id, allow: false });
      }
      this.send({ id: approval.id, allow: true, scope, code: code?.trim() });
    } finally {
      this.waiting = Math.max(0, this.waiting - 1);
      this.refresh();
    }
  }
}

module.exports = { Status };
