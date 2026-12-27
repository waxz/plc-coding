"use strict";
// Only input and drawing: every rule of the game runs in the PLC.
const $ = id => document.getElementById(id);
const canvas = $("field"), g = canvas.getContext("2d");
let state = null, current = "rally", beat = 0, pressed = {};
const held = new Set();
// errors of TIA name a file and a row; those lines open the editor there
const panel = StatusPanel($("status"), { link: line => {
  const found = /(?:(\w+\.scl) )?Row 0*(\d+):/.exec(line);
  return found && (() => goTo(+found[2], found[1]).catch(fail));
} });
const player = Math.random().toString(36).slice(2);  // tells this page from other open ones

async function api(path, body) {
  const reply = await fetch(path, body === undefined ? {} :
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error);
  return data;
}

function draw() {
  g.setTransform(canvas.width / 400, 0, 0, canvas.height / 240, 0, 0);
  g.fillStyle = "#1d232d"; g.fillRect(0, 0, 400, 240);
  g.textAlign = "center";
  g.imageSmoothingEnabled = false;  // pixel art stays sharp
  if (!state) return;
  GAMES[state.game].draw(state);
  if (state.paused) banner("PAUSED");
}

async function loop() {
  const started = performance.now();
  try {
    // no sign of life while hidden or editing: the PLC pauses
    if (document.hidden || $("play").classList.contains("hidden") || working) return setTimeout(loop, 200);
    const key = current, sent = pressed; pressed = {};
    beat = (beat + 1) % 32000;
    // Input is sent only when you touch something; that also makes this page the player.
    const { playing } = await api("/api/game", { player, game: key, beat, ...GAMES[key].input(held), ...sent });
    const reply = await api("/api/game?game=" + key);
    state = key === current ? { ...reply, game: key } : null;
    panel.note(playing ? "" : "Another page is playing. Press a key or click here to take over.");
  } catch (error) {
    panel.note(error.message);
    state = null;
    await new Promise(done => setTimeout(done, 800));
  }
  draw();
  setTimeout(loop, Math.max(0, 33 - (performance.now() - started)));
}

function choose(key) {
  current = key; state = null; pressed = {}; held.clear();
  for (const button of document.querySelectorAll(".pick")) button.classList.toggle("active", button.dataset.game === key);
  $("help").textContent = GAMES[key].help;
  $("boost").classList.toggle("hidden", key !== "rally");
  GAMES[key].sent = "";
  location.hash = key;
  draw();
}

for (const [key, game] of Object.entries(GAMES)) {
  const button = Object.assign(document.createElement("button"), { textContent: game.title, className: "pick" });
  button.dataset.game = key;
  button.onclick = () => {
    button.blur();
    choose(key);
    if (!$("code").classList.contains("hidden")) save().then(() => open(game.file)).catch(fail);
  };
  $("games").append(button);
}
$("start").onclick = e => { pressed.start = true; e.target.blur(); };
$("boost").onclick = e => { pressed.boost = true; e.target.blur(); };
function point(e, down) {
  const rect = canvas.getBoundingClientRect();
  GAMES[current].pointer((e.clientX - rect.left) / rect.width * 400, (e.clientY - rect.top) / rect.height * 240, down);
}
canvas.onpointermove = e => point(e, false);
canvas.onpointerdown = e => point(e, true);
const KEYS = { ArrowUp: "up", KeyW: "up", ArrowDown: "down", KeyS: "down", ArrowLeft: "left", KeyA: "left",
               ArrowRight: "right", KeyD: "right", Space: "jump", ShiftLeft: "dash", ShiftRight: "dash", KeyJ: "dash" };
addEventListener("keydown", e => {
  if (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) || e.ctrlKey || e.metaKey) return;
  if (KEYS[e.code]) { held.add(KEYS[e.code]); e.preventDefault(); }
  if (e.code === "Enter") { pressed.start = true; e.preventDefault(); }
  if (GAMES[current].keys[e.code]) pressed[GAMES[current].keys[e.code]] = true;
});
addEventListener("keyup", e => held.delete(KEYS[e.code]));
addEventListener("blur", () => held.clear());
choose(GAMES[location.hash.slice(1)] ? location.hash.slice(1) : "rally");
loop();
