"use strict";
// A menu at the pointer and a bar that can be dragged to resize what is next to it.
//   QuickMenu(event, title, [[label, run, disabled], …])
//   Splitter(handle, "x" | "y", () => size now, size => apply it, () => done)
function QuickMenu(event, title, items) {
  event.preventDefault();
  event.stopPropagation();
  document.querySelector(".quickmenu")?.remove();
  const menu = document.createElement("div");
  menu.className = "quickmenu";
  menu.append(Object.assign(document.createElement("b"), { textContent: title }));
  const close = () => {
    menu.remove();
    removeEventListener("pointerdown", outside, true);
    removeEventListener("keydown", escape, true);
  };
  const outside = e => { if (!menu.contains(e.target)) close(); };
  const escape = e => { if (e.key === "Escape") close(); };
  for (const [label, run, disabled] of items)
    menu.append(Object.assign(document.createElement("button"), { textContent: label, disabled: !!disabled, onclick: () => { close(); run(); } }));
  document.body.append(menu);
  menu.style.left = `${Math.min(event.clientX, innerWidth - menu.offsetWidth - 4)}px`;
  menu.style.top = `${Math.min(event.clientY, innerHeight - menu.offsetHeight - 4)}px`;
  addEventListener("pointerdown", outside, true);
  addEventListener("keydown", escape, true);
}

function Splitter(handle, axis, size, apply, done) {
  handle.onpointerdown = down => {
    down.preventDefault();
    const at = axis === "x" ? down.clientX : down.clientY, start = size();
    handle.setPointerCapture(down.pointerId);
    handle.classList.add("dragging");
    handle.onpointermove = move => apply(start + (axis === "x" ? move.clientX : move.clientY) - at);
    handle.onpointerup = handle.onpointercancel = () => {
      handle.onpointermove = handle.onpointerup = handle.onpointercancel = null;
      handle.classList.remove("dragging");
      done();
    };
  };
}
