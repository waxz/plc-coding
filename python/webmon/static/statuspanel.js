"use strict";
// A status and progress panel for a top bar: a one-line summary that opens into the full log.
//   const panel = StatusPanel(element, { link: line => null or a click handler });
//   panel.progress("idle" | "working" | "done" | "failed", lines)   a job and what it has said so far
//   panel.note("text")                                              the current condition; "" clears it
function StatusPanel(host, { link = () => null } = {}) {
  const node = (tag, className) => Object.assign(document.createElement(tag), { className });
  const button = node("button", "sp-summary"), dot = node("span", "sp-dot"), text = node("span", "sp-text"),
    time = node("span", "sp-time"), log = node("div", "sp-log");
  let state = "idle", lines = [], note = "", since = 0, shown = "";
  button.type = "button";
  button.title = "show the log";
  button.append(dot, text, time);
  log.hidden = true;
  host.classList.add("sp");
  host.replaceChildren(button, log);

  function draw() {
    const running = state === "working";
    dot.dataset.state = !running && note ? "warn" : state;
    text.textContent = (!running && note) || lines[lines.length - 1] || "Ready";
    text.setAttribute("role", "status");
    if (running) time.textContent = `${Math.round((Date.now() - since) / 1000)} s`;
  }
  function fill() {
    const rows = [...(note ? [note] : []), ...lines];
    log.replaceChildren(...(rows.length ? rows : ["Nothing to report."]).map(line => {
      const row = node("div", state === "failed" && lines.includes(line) ? "sp-line sp-bad" : "sp-line");
      row.textContent = line;
      const open = link(line);
      if (open) { row.classList.add("sp-link"); row.onclick = () => { log.hidden = true; open(); }; }
      return row;
    }));
  }
  function open() {
    log.hidden = false;
    log.style.left = "0px";  // then pulled back if it would leave the window
    const over = log.getBoundingClientRect().right - (document.documentElement.clientWidth - 8);
    if (over > 0) log.style.left = `${-Math.min(over, host.getBoundingClientRect().left - 8)}px`;
    log.scrollTop = log.scrollHeight;
  }
  function update() {
    const now = JSON.stringify([state, lines, note]);  // a caller may repeat itself many times a second
    if (now === shown) return;
    shown = now;
    fill();
    draw();
  }
  button.onclick = () => log.hidden ? open() : (log.hidden = true);
  addEventListener("click", e => { if (!host.contains(e.target)) log.hidden = true; });
  addEventListener("keydown", e => { if (e.key === "Escape") log.hidden = true; });
  setInterval(() => { if (state === "working") draw(); }, 1000);
  update();
  return {
    progress(next, said = []) {
      if (next === "working" && state !== "working") since = Date.now();
      const failed = next === "failed" && state === "working";
      state = next;
      lines = said;
      update();
      if (failed) open();  // a job that just failed shows why
    },
    note(value) { note = value || ""; update(); },
  };
}
