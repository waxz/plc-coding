"use strict";
// The page of the shared libraries: which blocks of each library every PLC imports. Only these, and what they need of the
// same library, are checked, simulated and pushed with the PLC (plc-project.json, python/sclang/plcs.py).
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const { shell, nonce } = require("./compare");

const script = () => fs.readFileSync(path.join(__dirname, "media", "libraries-page.js"), "utf8");
const page = (state, key) => shell(key, "", `<div id="page"></div>
<style>
.library { margin: 12px 0 22px; } .library.at { outline: 1px solid var(--vscode-focusBorder); outline-offset: 6px; }
.library h2 { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; } .library h2 .muted { font-size: 12px; margin: 0; }
th { position: sticky; top: 0; background: var(--vscode-editor-background); } td.pick, th.pick { text-align: center; width: 90px; }
td.says { max-width: 520px; } a { color: var(--vscode-textLink-foreground); cursor: pointer; } .needed { font-size: 11px; opacity: .75; }
th.on { color: var(--vscode-textLink-foreground); } tr.none td:not(.pick) { opacity: .7; } input[type=search] { background: var(--vscode-input-background); color: var(--vscode-input-foreground);
  border: 1px solid var(--vscode-input-border, #8886); padding: 4px 8px; width: 220px; }
</style>
<script type="application/json" id="data">${JSON.stringify(state).replace(/</g, "\\u003c")}</script>
<script nonce="${key}">${script()}</script>`);

// deps: {overview() -> plcs.overview, choose(reference, picks), add(), make(node, given), remove(reference), open(file)}
function panel(deps) {
  let shown, at = {};
  const send = async () => shown?.webview.postMessage({ state: await deps.overview() });
  const does = {
    apply: ({ picks }) => deps.choose(picks.reference, picks.plcs),
    add: () => deps.add(), remove: ({ reference }) => deps.remove(reference), open: ({ file }) => deps.open(file),
    make: ({ library, kind }) => deps.make({ reference: library.reference, shared: library.path }, { kind }),
    instance: ({ plc, of }) => deps.make({ ofPlc: plc }, { kind: "DB", of }),
  };
  return {
    // begin: {plc, reference or path} that the page shows first
    async show(begin = {}) {
      const state = await deps.overview();
      at = { plc: begin.plc, reference: begin.reference || state.libraries.find(l => l.path === begin.path)?.reference };
      if (!shown) {
        shown = vscode.window.createWebviewPanel("tiaScl.libraries", "Shared Libraries", vscode.ViewColumn.Active, { enableScripts: true, retainContextWhenHidden: true });
        shown.iconPath = new vscode.ThemeIcon("references");
        shown.onDidDispose(() => { shown = undefined; });
        shown.webview.onDidReceiveMessage(async message => {
          try { await does[message.type]?.(message); } catch (error) { vscode.window.showErrorMessage(error.message); }
          await send().catch(() => {});
          shown?.webview.postMessage({ done: true });
        });
      } else shown.reveal();
      shown.webview.html = page({ ...state, at }, nonce());
      return state;
    },
    refresh: () => send(),
  };
}

module.exports = { panel, page };
