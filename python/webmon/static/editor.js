"use strict";
// The SCL editor, and the buttons that compile and upload the game.
const source = $("source");
let tiaInterface;  // the adapter a device was found on; TIA downloads through it
DeviceScanner($("scan"), { connect: (device, adapter) => {
  $("address").value = device.ip;
  tiaInterface = adapter.description;
  $("connect").click();
} });
CpuStatus($("cpu"), "/api/cpu?who=game");
let file = GAMES[current].file, stored = "", working = false;

const dirty = () => source.value !== stored;
function numbers() {
  const count = source.value.split("\n").length;
  $("lines").textContent = Array.from({ length: count }, (_, i) => i + 1).join("\n");
  $("saved").textContent = dirty() ? "unsaved changes" : "";
  $("lines").scrollTop = source.scrollTop;
}
async function open(name) {
  const reply = await api("/api/game/code?file=" + encodeURIComponent(name));
  file = reply.file;
  $("file").replaceChildren(...reply.files.map(f => Object.assign(document.createElement("option"), { textContent: f, selected: f === file })));
  source.value = stored = reply.text.replace(/\r\n/g, "\n");
  numbers();
  if (reply.edited) $("saved").textContent = "your edited version";
}
async function save() {
  if (!dirty()) return;
  await api("/api/game/code", { file, text: source.value });
  stored = source.value;
  $("saved").textContent = "saved";
}
async function goTo(line, name) {
  if (name && name !== file) { await save(); await open(name); }
  const start = source.value.split("\n").slice(0, line - 1).join("\n").length + (line > 1);
  show("code");
  source.focus();
  source.setSelectionRange(start, source.value.indexOf("\n", start) >>> 0);
  source.scrollTop = Math.max(0, (line - 8) * 19);
}
function showLog(status) {
  // TIA puts several rows in one message; one line each, so that each can be a link.
  const text = status.log.join("\n").replace(/(?<!\.scl)\s+(?=(?:\w+\.scl )?Row \d+:)/g, "\n");
  panel.progress(status.state, text.split("\n").filter(Boolean));
}
function busy(on) {
  working = on;
  for (const id of ["load", "upload", "check", "connect"]) $(id).disabled = on;
}
async function follow() {
  const status = await api("/api/game/status");
  showLog(status);
  busy(status.state === "working");
  if (status.state === "working") setTimeout(() => follow().catch(fail), 1000);
}
const fail = error => { busy(false); panel.note(error.message); };

async function run(download) {
  if (download && !await Dialogs.confirm(`Compile and download to the PLC at ${$("address").value}?\n\nThe CPU stops, its whole program is replaced by these games, and PUT/GET (access without login) is switched on.`)) return;
  await save();
  await api("/api/game/load", { address: $("address").value, trust_plc: $("trust").checked, download, interface: tiaInterface });
  panel.note("");
  panel.progress("working", ["Starting TIA Portal: a minute or two…"]);
  await follow();
}
function show(name) {
  for (const tab of document.querySelectorAll(".tab")) {
    tab.classList.toggle("active", tab.dataset.tab === name);
    $(tab.dataset.tab).classList.toggle("hidden", tab.dataset.tab !== name);
  }
}
for (const tab of document.querySelectorAll(".tab")) tab.onclick = () => show(tab.dataset.tab);
source.oninput = numbers;
source.onscroll = () => $("lines").scrollTop = source.scrollTop;
source.onkeydown = e => {
  if (e.key === "Tab") { e.preventDefault(); source.setRangeText("   ", source.selectionStart, source.selectionEnd, "end"); numbers(); }
};
addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save().catch(fail); }
});
addEventListener("beforeunload", e => { if (dirty()) e.preventDefault(); });
$("file").onchange = () => save().then(() => open($("file").value)).catch(fail);
$("save").onclick = () => save().catch(fail);
$("reset").onclick = async () => {
  if (await Dialogs.confirm(`Throw away your changes to ${file}?`)) api("/api/game/reset", { file }).then(() => open(file)).catch(fail);
};
$("check").onclick = () => run(false).catch(fail);
$("upload").onclick = $("load").onclick = () => run(true).catch(fail);
$("connect").onclick = () => api("/api/game/connect", { address: $("address").value })
  .then(() => panel.note("")).catch(fail);
open(file).catch(fail);
follow().catch(fail);
