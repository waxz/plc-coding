"use strict";
// The project tree.
//   const tree = ProjectTree(element, { choose: (id, path, label) => … })
//   tree.show(nodes); tree.find(path) -> id of the object now at that path
function ProjectTree(host, { choose }) {
  const node = (tag, props = {}, ...children) => {
    const element = Object.assign(document.createElement(tag), props);
    element.append(...children);
    return element;
  };
  const ICONS = { project: "P", device: "HW", cpu: "CPU", folder: "", module: "M", OB: "OB", FB: "FB", FC: "FC", DB: "DB", UDT: "UDT", tags: "T", locked: "!" };
  const opened = new Map();  // path -> open, so that a reload keeps the tree as you left it
  let selected = "";
  const icon = kind => node("i", { className: "ic ic-" + kind, textContent: ICONS[kind] ?? "" });

  function draw(item, path, depth) {
    const here = `${path}/${item.label}`;
    const label = node("span", { textContent: item.label });
    const note = node("small", { textContent: item.note || "" });
    if (item.children) {
      const box = node("details", { open: opened.get(here) ?? (depth < 2 || item.label === "Program blocks") },
        node("summary", {}, icon(item.icon), label), ...item.children.map(child => draw(child, here, depth + 1)));
      box.ontoggle = () => opened.set(here, box.open);
      return box;
    }
    const row = node("div", { className: "leaf" + (here === selected ? " selected" : "") }, icon(item.icon), label, note);
    row.onclick = () => {
      host.querySelectorAll(".selected").forEach(e => e.classList.remove("selected"));
      row.classList.add("selected");
      selected = here;
      choose(item.id, here, item.label);
    };
    return row;
  }

  const empty = () => node("p", { className: "empty", textContent: "Load a project to see its hardware, blocks, data types and tags." });
  const paths = new Map();
  function index(items, path) {
    for (const item of items) {
      const here = `${path}/${item.label}`;
      if (item.children) index(item.children, here); else paths.set(here, item.id);
    }
  }
  function show(nodes) {
    paths.clear();
    index(nodes, "");
    host.replaceChildren(...(nodes.length ? nodes.map(item => draw(item, "", 0)) : [empty()]));
  }
  show([]);
  return { show, find: path => paths.get(path), pathOf: id => [...paths].find(([, value]) => value === id)?.[0] };
}
