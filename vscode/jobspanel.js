"use strict";
// The Jobs panel: what this window does in TIA Portal and what the bridge does for everybody, with progress, log and a
// way to stop. This window's jobs come from viewer.js and jobs.js, the bridge's from its GET /v1/jobs (bridge/server.py).
const vscode = require("vscode");
const { shell, escape, nonce } = require("./compare");
const jobs = require("./jobs");
const viewer = require("./viewer");

const NAMES = { compare: "Compare with the TIA project", push: "Push into the TIA project", pull: "Pull from the TIA project", compile: "Compile", check: "Check with TIA",
  download: "Download to the PLC", upload: "Upload from the PLC", "upload-into": "Upload into a TIA project", plcdiff: "Compare the PLC with the TIA project",
  "settings-pull": "Read the project settings", "settings-push": "Write the project settings", "settings-read": "Read the PLC's settings", "settings-save": "Save the PLC's settings",
  enable: "Switch on in the project", connection: "Add an S7 connection", build: "Make a TIA project" };
const ROWS = { deploy: "Deploy", first: "First load", compare: "Compare", compareMerge: "Compare and merge", compileProject: "Compile", compileHardware: "Compile the hardware",
  upload: "Upload", pullSoftware: "Pull", cpu: "CPU", buildProject: "Make a TIA project", importProject: "Import" };
const STATE = { run: ["\u23f3", "running"], wait: ["\u2753", "waits for you"], queue: ["\u231b", "waits its turn"], ok: ["\u2713", "done"], bad: ["\u2717", "failed"], stopped: ["\u25a0", "stopped"] };

const titleOf = args => { const at = args.indexOf("--device"); return `${NAMES[args[0]] || args[0]}${at > 0 ? `: ${args[at + 1]}` : ""}`; };

// What is shown: {id, title, part, state, text, began, ended, log: [{at, text}], stop: undefined | "can" | "asked" | "late"}
function local(ran, running) {
  const own = ran.map(e => ({ id: `job:${e.n}`, title: titleOf(e.args), part: e.row && ROWS[e.row] !== NAMES[e.args[0]] ? ROWS[e.row] || "" : "", state: e.state, began: e.began, ended: e.ended, log: e.log,
    text: e.error || e.log.at(-1)?.text || "", stop: e.state !== "run" ? undefined : e.stopping ? "asked" : e.late ? "late" : "can" }));
  // a button's whole run (a deploy has several TIA jobs, and waits for answers in between)
  const whole = running.filter(r => r.waiting || ["deploy", "first"].includes(r.row) || !ran.some(e => e.state === "run" && e.row === r.row)).map(r => ({ id: `row:${r.row}`, title: ROWS[r.row] || r.row, part: "", state: r.waiting ? "wait" : "run", began: r.began, log: r.steps.map(text => ({ text })),
    text: r.waiting || r.steps.at(-1) || "", stop: r.stopping ? "asked" : "can" }));
  return [...whole, ...own];
}
const remote = (found, window) => (found?.jobs || []).map(j => ({ id: `bridge:${j.n}`, title: j.what, part: `${j.who}${window && j.window === window ? " \u00b7 this window" : ""}`, other: !j.mine,
  state: j.state === "queued" ? "queue" : j.state !== "done" ? "run" : j.code ? j.code === 4 ? "stopped" : "bad" : "ok", text: j.result || "",
  // by the bridge's clock: this PC's may differ
  seconds: Math.max(0, (j.finished || found.now) - (j.started || j.created)), at: j.created * 1000, log: [], stop: j.can ? "can" : j.state === "done" ? undefined : "late" }));

const took = s => s < 60 ? `${Math.round(s)} s` : s < 3600 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min`;
const clock = at => at ? new Date(at).toLocaleTimeString() : "";

function rows(list, now) {
  return list.map(j => {
    const [icon, word] = STATE[j.state], tone = { ok: "good", bad: "bad" }[j.state] || "";
    const button = j.stop === "can" ? `<button data-stop="${escape(j.id)}">${j.state === "queue" ? "Cancel" : "Stop"}</button>`
      : j.stop === "asked" ? `<span class="muted">stops after this step\u2026</span>` : j.stop === "late" ? `<span class="muted" title="Saving a project, loading a PLC and a step that TIA Portal is at are not broken off: that could leave them half done.">goes on to its end</span>` : "";
    return `<tr><td class="${tone}">${icon} ${word}</td><td class="text"><b>${escape(j.title)}</b>${j.part ? ` <span class="muted">${escape(j.part)}</span>` : ""}
      ${j.text ? `<div class="${j.state === "bad" ? "bad" : "muted"}">${escape(j.text.slice(0, 600))}</div>` : ""}
      ${j.log.length ? `<details data-id="${escape(j.id)}"><summary>Log (${j.log.length} lines)</summary><pre>${escape(j.log.map(l => `${l.at ? `${clock(l.at)}  ` : ""}${l.text}`).join("\n"))}</pre></details>` : ""}</td>
      <td class="muted">${clock(j.at ?? j.began)}</td><td class="muted">${took(j.seconds ?? ((j.ended || now) - j.began) / 1000)}</td><td>${button}</td></tr>`;
  }).join("");
}

// view: {ran, running, bridge: undefined (none is set) | {jobs, now, old, error}, window}
function body(view, now = Date.now()) {
  const mine = local(view.ran, view.running), there = remote(view.bridge, view.window);
  const live = list => list.filter(j => ["run", "wait", "queue"].includes(j.state)), past = list => list.filter(j => !live([j]).length);
  const table = (list, none) => list.length ? `<table>${rows(list, now)}</table>` : `<p class="muted">${none}</p>`;
  const bridge = !view.bridge ? "" : `<h2><b>On the bridge</b> <span class="muted">TIA Portal does one job at a time, for everybody who uses it</span></h2>${
    view.bridge.error ? `<p class="bad">${escape(view.bridge.error)}</p>`
      : view.bridge.old ? `<p class="muted">The bridge that runs there is older than this list. Update it on the TIA PC and restart it, to see and cancel its jobs here. This window's jobs are above either way.</p>`
        : view.bridge.jobs ? `${table(live(there), "Nothing runs or waits there.")}${past(there).length ? `<details data-id="past:bridge"><summary>Ended in the last hour (${past(there).length})</summary><table>${rows(past(there), now)}</table></details>` : ""}` : `<p class="muted">Asking\u2026</p>`}`;
  return `<h2><b>This window</b></h2>${table(live(mine), "Nothing is running.")}
${past(mine).length ? `<details data-id="past:window" open><summary>Ended (${past(mine).length})</summary><table>${rows(past(mine), now)}</table></details>` : ""}${bridge}`;
}

const page = (view, key) => shell(key, "", `<div class="bar"><button id="log">Whole log</button></div><div id="list">${body(view)}</div>
<style>td { vertical-align: top; } td.text { width: 100%; overflow-wrap: anywhere; } td:not(.text) { white-space: nowrap; } pre { white-space: pre-wrap; margin: 4px 0; max-height: 50vh; overflow: auto; } details { margin: 6px 0; } summary { cursor: pointer; }</style>
<script nonce="${key}">
const host = acquireVsCodeApi(), list = document.getElementById("list");
document.getElementById("log").onclick = () => host.postMessage({ log: true });
list.addEventListener("click", e => { const b = e.target.closest("[data-stop]"); if (b) { b.disabled = true; host.postMessage({ stop: b.dataset.stop }); } });
addEventListener("message", e => {  // drawn anew, with what was open still open and scrolled as it was
  const was = new Map([...list.querySelectorAll("details")].map(d => [d.dataset.id, { open: d.open, top: d.querySelector("pre")?.scrollTop }]));
  list.innerHTML = e.data.body;
  for (const d of list.querySelectorAll("details")) { const old = was.get(d.dataset.id); if (old) { d.open = old.open; const pre = d.querySelector("pre"); if (pre && old.top) pre.scrollTop = old.top; } }
});
</script>`);

const EVERY = 3000;
// deps: {bridgeUrl(), list(), cancel(n), window, showLog()}
function register(context, deps) {
  let panel, found, last, timer, asking, drawn;
  const view = () => ({ ran: viewer.ran, running: jobs.running(), window: deps.window, bridge: deps.bridgeUrl() ? found || {} : undefined });
  const draw = () => {
    if (!panel?.visible) return;
    const now = body(view());
    if (now !== last) panel.webview.postMessage({ body: last = now });
  };
  const soon = () => { drawn ||= setTimeout(() => { drawn = undefined; draw(); }, 100); };  // many lines at once: one drawing
  async function ask() {  // not while nobody looks
    if (asking || !panel?.visible || !deps.bridgeUrl()) return;
    asking = true;
    try { found = await deps.list(); } catch (error) { found = { error: error.message.split("\n")[0] }; } finally { asking = false; }
    draw();
  }
  async function stop(id) {
    const [kind, key] = [id.slice(0, id.indexOf(":")), id.slice(id.indexOf(":") + 1)];
    if (kind === "job") {  // the rest of a deploy, say, does not go on without it
      const entry = viewer.ran.find(e => e.n === Number(key));
      if (entry?.row) jobs.stop(entry.row);
      return viewer.stopJob(Number(key));
    }
    if (kind === "row") {
      jobs.stop(key);
      return Promise.all(viewer.ran.filter(e => e.state === "run" && e.row === key).map(e => viewer.stopJob(e.n)));
    }
    const job = remote(found, deps.window).find(j => j.id === id);
    if (job?.other && await vscode.window.showWarningMessage("Cancel another user's job on the bridge?", { modal: true, detail: `${job.title}\n${job.part}` }, "Cancel the Job") !== "Cancel the Job") return draw();
    const said = await deps.cancel(Number(key));
    if (!said.cancelled) vscode.window.showInformationMessage(`Not cancelled: ${said.why}.`);
    return ask();
  }
  function open() {
    if (panel) return panel.reveal();
    panel = vscode.window.createWebviewPanel("tiaScl.jobs", "Jobs", vscode.ViewColumn.Active, { enableScripts: true, retainContextWhenHidden: true });
    timer = setInterval(() => { draw(); ask(); }, EVERY);
    panel.onDidDispose(() => { clearInterval(timer); panel = last = undefined; });
    panel.onDidChangeViewState(() => { draw(); ask(); });
    panel.webview.onDidReceiveMessage(message => message.log ? deps.showLog() : message.stop && stop(message.stop)
      .catch(error => vscode.window.showErrorMessage(`Jobs: ${error.message.split("\n")[0]}`)).then(() => { last = undefined; draw(); }));
    panel.webview.html = page(view(), nonce());
    ask();
  }
  const watching = [viewer.onDidChange(soon), jobs.onDidChange(soon), require("./failures").command("tiaScl.jobs", () => { open(); })];
  return { dispose: () => { clearInterval(timer); clearTimeout(drawn); watching.forEach(w => w.dispose()); panel?.dispose(); }, stop };
}

module.exports = { register, body, page, local, remote };
