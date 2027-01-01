"use strict";
// The Workflow side bar as a page: the stages of workflow.js as panels, each with a colour of its own, and under a button
// what it is doing or how it ended (jobs.js). VS Code's own tree has neither. The rows are the same tree items, and their
// buttons and menus come from package.json as in a tree. The page only draws: media/side-page.js.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const jobs = require("./jobs");
const failures = require("./failures");
const manifest = require("./package.json");

const VIEW = "tiaScl.main";
const { menus, commands, submenus, viewsWelcome } = manifest.contributes;
const COMMANDS = new Map(commands.map(c => [c.command, c]));
const { None, Expanded } = vscode.TreeItemCollapsibleState;

// the "when" of a menu entry, for a row with this context value
function applies(when, viewItem) {
  return (when || "true").split("||").some(any => any.split("&&").every(one => {
    const [, key, sign, value] = /^\s*(\S+)\s*(==|=~)\s*(.+?)\s*$/.exec(one) || [];
    const actual = { view: VIEW, viewItem }[key];
    return sign === "==" ? actual === value : sign === "=~" ? new RegExp(value.slice(1, -1)).test(actual ?? "") : one.trim() === "true";
  }));
}
const iconName = icon => /^\$\((.+)\)$/.exec(icon || "")?.[1];
const order = entry => { const [group, at] = (entry.group || "").split("@"); return [group, +at || 0]; };
const sorted = entries => [...entries].sort((a, b) => { const [g, n] = order(a), [h, m] = order(b); return g < h ? -1 : g > h ? 1 : n - m; });
const entry = e => e.submenu ? { label: submenus.find(s => s.id === e.submenu)?.label || "", entries: sorted(menus[e.submenu] || []).map(entry) }
  : { command: e.command, label: COMMANDS.get(e.command)?.title || e.command, icon: iconName(COMMANDS.get(e.command)?.icon), group: order(e)[0] };

const known = new Map();  // context value -> {inline, menu}: asked for every row at every change
function menuOf(contextValue) {
  if (!contextValue) return { inline: [], menu: [] };
  if (!known.has(contextValue)) {
    const all = sorted(menus["view/item/context"].filter(e => applies(e.when, contextValue)));
    const inline = all.filter(e => /^inline/.test(e.group || ""));
    known.set(contextValue, { inline: inline.map(entry), menu: all.filter(e => !inline.includes(e)).map(entry) });
  }
  return known.get(contextValue);
}

// The start page's text: lines, and [Button](command:x)
const welcome = () => viewsWelcome.find(w => w.view === VIEW).contents.split("\n").filter(Boolean).map(line => {
  const [, label, command] = /^\[(.+)\]\(command:([\w.]+)\)$/.exec(line) || [];
  return command ? { label, command } : { text: line };
});

const words = value => typeof value === "string" ? value : value?.value || "";
const color = theme => theme && `var(--vscode-${theme.id.replace(/\./g, "-")})`;

class SideBar {
  // forms: {name: async values => {failed?}}; a password goes from the form to there, and is not kept
  constructor(context, tree, forms = {}) {
    this.forms = forms;
    this.context = context;
    this.tree = tree;  // a TreeDataProvider: views.js Sections
    this.open = new Map();  // key -> whether the person opened or closed it
    this.rows = new Map();  // stage -> Map(key -> {element, item})
    this.shown = new Set();  // the stages on the page
    this.late = new Map();  // key -> children that took long, for the next drawing
    this.turn = new Map();  // stage -> the drawing that counts
    context.subscriptions.push(tree.onDidChangeTreeData(changed => this.draw(changed)), jobs.onDidChange(() => this.status()),
      vscode.languages.onDidChangeDiagnostics(() => { clearTimeout(this.soon); this.soon = setTimeout(() => this.draw(), 400); }), { dispose: () => clearTimeout(this.soon) });
  }

  resolveWebviewView(view) {
    this.view = view;
    const here = vscode.Uri.joinPath(this.context.extensionUri, "media");
    view.webview.options = { enableScripts: true, localResourceRoots: [here] };
    view.webview.onDidReceiveMessage(message => this.heard(message));
    view.onDidChangeVisibility(() => view.visible && this.draw());
    view.onDidDispose(() => { if (this.view === view) this.view = undefined; });
    const nonce = require("crypto").randomBytes(16).toString("base64"), at = name => view.webview.asWebviewUri(vscode.Uri.joinPath(here, name)).toString(), csp = view.webview.cspSource;
    view.webview.html = `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; font-src ${csp}; style-src ${csp} 'unsafe-inline'; script-src 'nonce-${nonce}';">
<style>@font-face { font-family: codicon; src: url("${at("codicon.ttf")}") format("truetype"); }</style><link rel="stylesheet" href="${at("side.css")}"></head>
<body><button id="ask" type="button" hidden></button><div id="side"></div><script nonce="${nonce}">const ICONS = ${fs.readFileSync(path.join(__dirname, "media", "codicons.json"), "utf8")};</script>
<script nonce="${nonce}" src="${at("side-page.js")}"></script></body></html>`;
  }

  post(message) { if (this.view) this.view.webview.postMessage(message); }
  status() { this.post({ jobs: this.shownJobs() }); this.hideFailures(); }
  shownJobs() { return Object.fromEntries([...this.rows.values()].flatMap(rows => [...rows.values()].map(r => r.item.job).filter(Boolean)).map(job => [job, this.job(job)])); }
  job(row) {
    const job = jobs.view(row);
    // an error's own remedies, at the button
    return job && { ...job, fixes: job.state === "bad" ? failures.fixesOf(key => jobs.rowOf(key) === row).map(({ label }) => label) : [] };
  }
  // told at the button already: the failure's row at the head of the stage goes (or comes back) with it
  hideFailures() {
    const now = JSON.stringify([...this.rows.values()].flatMap(rows => [...rows.values()].map(r => r.item.job)).filter(row => row && jobs.view(row)?.state === "bad"));
    if (now !== this.told) { this.told = now; this.draw(); }
  }
  told_(element, rows) {
    const row = element.contextValue === "failure" && jobs.rowOf(/^failure:(.*):\d+$/.exec(element.id)?.[1] || "");
    return row && jobs.view(row)?.state === "bad" && rows.some(r => r === row);
  }

  // changed: the stages to draw anew; undefined: all
  async draw(changed) {
    if (!this.view?.visible) return;
    const stages = await this.tree.getChildren();
    if (!stages.length) return this.post({ welcome: welcome() });
    if (!stages[0].provider) {  // no folder, and something failed
      const rows = new Map(), drawn = await this.down("none", stages, "none", rows);
      this.rows = new Map([["none", rows]]);
      return this.post({ stages: ["none"], stage: { id: "none", label: "Start", open: true, rows: drawn } });
    }
    this.rows.delete("none");
    this.shown = new Set(stages.map(s => s.id));  // without a login: only that panel, whatever else has changed
    for (const id of [...this.rows.keys()]) if (!this.shown.has(id)) this.rows.delete(id);
    const list = (Array.isArray(changed) ? changed : changed ? [changed] : stages).filter(s => this.shown.has(s.id));
    this.post({ stages: [...this.shown], ask: this.shown.has("project") });
    await Promise.all(list.filter(s => s.provider).map(stage => this.stage(stage)));
  }

  async stage(stage) {
    const turn = {}, key = `stage:${stage.id}`;
    this.turn.set(stage.id, turn);
    const item = this.tree.getTreeItem(stage), open = this.open.get(key) ?? stage.open, rows = new Map([[key, { element: stage, item }]]);
    let drawn = [];
    try { drawn = open ? await this.down(key, await this.tree.getChildren(stage), stage.id, rows) : []; }
    catch (error) { drawn = [{ key: `${key}/error`, label: failures.short(error.message), icon: "error", color: "var(--vscode-testing-iconFailed)", inline: [], menu: [] }]; }
    if (this.turn.get(stage.id) !== turn || !this.shown.has(stage.id)) return;  // a newer one is under way, or it was hidden meanwhile
    this.rows.set(stage.id, rows);
    this.post({ stage: { id: stage.id, key, label: stage.label, open, icon: item.iconPath?.id, color: color(item.iconPath?.color), text: item.description || "", ...menuOf(item.contextValue), rows: drawn }, jobs: this.shownJobs() });
  }

  async down(parent, elements, stage, rows) {
    const jobRows = elements.flatMap(e => [e.job, ...(e.jobs || [])]).filter(Boolean), seen = new Map(), drawn = [];
    for (const element of elements) {
      if (this.told_(element, jobRows)) continue;
      const item = await this.tree.getTreeItem(element);
      const label = words(item.label?.label ?? item.label) || path.basename(item.resourceUri?.fsPath || "");
      let key = `${parent}/${item.id || label}`;
      const twice = seen.get(key) || 0;
      seen.set(key, twice + 1);
      if (twice) key += `#${twice}`;
      rows.set(key, { element, item });
      const folds = (item.collapsibleState || None) !== None, open = folds && (this.open.get(key) ?? item.collapsibleState === Expanded);
      const row = { key, label, strong: !!item.label?.highlights, text: item.description === true ? "" : item.description || "", tip: words(item.tooltip) || `${label}${item.description ? ` ${item.description}` : ""}`,
        icon: item.iconPath?.id, color: color(item.iconPath?.color), folds, open, runs: !!item.command, group: element.head, button: element.button, select: element.select, flow: element.flow, form: element.form, at: element.at, job: item.job, problems: problems(item.resourceUri, folds), ...menuOf(item.contextValue) };
      if (open) {
        const children = await this.children(key, element, stage);
        row.rows = children ? await this.down(key, children, stage, rows) : [{ key: `${key}/\u2026`, label: "Loading\u2026", icon: "loading", inline: [], menu: [] }];
      }
      drawn.push(row);
    }
    return drawn;
  }

  // undefined while it takes long (a bridge that is asked): it is drawn when it is there
  async children(key, element, stage) {
    if (this.late.has(key)) { const found = this.late.get(key); this.late.delete(key); return found; }
    let done = false;
    const asked = Promise.resolve(this.tree.getChildren(element)).then(found => { done = true; return found; });
    const found = await Promise.race([asked, new Promise(late => setTimeout(late, 300))]);
    if (done) return found;
    asked.catch(error => [new vscode.TreeItem(failures.short(error.message))]).then(async rows => {
      this.late.set(key, rows);
      const now = (await this.tree.getChildren()).find(s => s.id === stage);
      if (now?.provider) this.stage(now);
    });
  }

  find(key) { for (const rows of this.rows.values()) if (rows.has(key)) return rows.get(key); }

  async heard(message) {
    if (message.ready) return this.draw();
    if (message.ask) return vscode.commands.executeCommand("tiaScl.chatOpen");
    if (message.command && message.start) return vscode.commands.executeCommand(message.command);  // the start page's buttons
    if (message.dismiss) { failures.clearWhere(key => jobs.rowOf(key) === message.dismiss); return jobs.dismiss(message.dismiss); }
    if (message.details) return vscode.commands.executeCommand("tiaScl.showResult");
    if (message.fix) {
      const fix = failures.fixesOf(key => jobs.rowOf(key) === message.fix)[message.at];
      return fix && vscode.commands.executeCommand(fix.command, ...(fix.args || []));
    }
    if (message.form) {
      let failed;
      try { failed = (await this.forms[message.form]?.(message.values))?.failed; } catch (error) { failed = error.message; }
      return this.post({ form: message.form, failed: failed ? failures.short(failed) : "" });
    }
    const row = this.find(message.key);
    if (!row) return;
    if (message.toggle !== undefined) {
      this.open.set(message.key, message.toggle);
      const id = message.key.split("/")[0].replace(/^stage:/, ""), stage = (await this.tree.getChildren()).find(s => s.id === id);
      return stage?.provider ? this.stage(stage) : this.draw();
    }
    const { inline, menu } = menuOf(row.item.contextValue);
    if (message.select !== undefined) {  // only what the row's list offers
      const select = row.element.select;
      return select?.options.some(o => o.value === message.select) && vscode.commands.executeCommand(select.command, message.select);
    }
    if (message.action) {  // only what this row offers
      const offered = [...inline, ...menu].flatMap(e => e.entries || [e]).some(e => e.command === message.action);
      return offered && vscode.commands.executeCommand(message.action, row.element);
    }
    const { command } = row.item;
    if (message.run && command) return vscode.commands.executeCommand(command.command, ...(command.arguments || []));
  }
}

function problems(uri, folder) {
  if (!uri || folder) return;
  const found = vscode.languages.getDiagnostics(uri), count = severity => found.filter(d => d.severity === severity).length;
  const errors = count(vscode.DiagnosticSeverity.Error), warnings = count(vscode.DiagnosticSeverity.Warning);
  return errors ? { count: errors, bad: true } : warnings ? { count: warnings } : undefined;
}

module.exports = { SideBar, applies, menuOf, welcome };
