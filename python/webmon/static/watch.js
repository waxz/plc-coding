"use strict";
// Watch tables, several like the trend panels, and the highlight that ties a variable to both.
//   Watches.add(name, tableIndex?); Watches.build(); Watches.get() / set(list)
//   select(name, { table } | { trend })   highlights it everywhere and scrolls there
let selected = null;

const Watches = (() => {
  let tables = [], active = 0;  // active: the table a plain click adds to
  const fresh = (names = []) => ({ title: `Watch table ${tables.length + 1}`, names });
  const host = () => document.getElementById("watchTables");
  const names = () => [...new Set(tables.flatMap(t => t.names))];

  function add(name, index = active) {
    if (!tables.length) tables.push(fresh());
    const table = tables[index] || tables[0];
    if (!table.names.includes(name)) table.names.push(name);
    build();
  }
  // a variable that is in no table any more is not plotted or forced either
  function dropped(gone) {
    const left = new Set(names());
    for (const name of gone) if (!left.has(name)) { Charts.remove(name); act("/api/force", { name, value: null }); }
    build(); changed(); sendWatch();
  }

  function row(table, name) {
    const v = variables.get(name);
    const input = el("input", { type: "text" });
    const modify = () => act("/api/write", { name, value: input.value }).then(done => {
      if (done?.kept === false) Dialogs.tell(`${name} was written, but the PLC changed it right away: it is ${done.now} now.\n\n` +
        "The program writes this value too, so Modify and Force cannot keep it." +
        (done.shares.length ? ` It also shares memory with ${done.shares.join(", ")}.` : ""));
    });
    input.onkeydown = e => { if (e.key === "Enter") modify(); };
    const node = el("tr", {},
      el("td", {}, el("button", { textContent: "✕", title: "remove from this table",
        onclick: () => { table.names = table.names.filter(n => n !== name); dropped([name]); } })),
      el("td", { textContent: name, className: v ? "" : "missing", title: v ? "" : "not in the loaded project" }),
      el("td", { textContent: v?.address ?? "" }), el("td", { textContent: v?.type ?? "" }),
      el("td", { className: "value" }),
      el("td", {}, input, " ", el("button", { textContent: "Modify", onclick: modify })),
      el("td", {}, el("button", { textContent: "Force", title: "write the value again before every sample",
        onclick: () => act("/api/force", { name, value: input.value }) }),
        " ", el("button", { textContent: "Release", onclick: () => act("/api/force", { name, value: null }) })),
      el("td", {}, el("select", { className: "chartList" })));
    node.dataset.name = name;
    node.onclick = e => { if (!e.target.closest("button, input, select")) select(name); };
    node.oncontextmenu = e => { if (!e.target.closest("input")) quickMenu(e, name); };
    node.querySelector(".chartList").onchange = e => {
      const value = e.target.value;
      if (value === "") return;
      if (value === "new") Charts.addPanel();
      Charts.add(value === "new" ? Charts.titles().length - 1 : +value, name);
      changed(); select(name);
    };
    return node;
  }

  function panel(table, index) {
    const head = ["", "Name", "Address", "Type", "Monitor value", "Modify value", "", "Chart"];
    const node = el("section", { className: "watch" + (index === active ? " active" : "") },
      el("div", { className: "bar" },
        el("input", { className: "title", value: table.title, onchange: e => { table.title = e.target.value; changed(); } }),
        el("small", { textContent: table.names.length ? "" : "empty: click a variable, or right-click it to choose this table" }),
        el("button", { textContent: "✕", title: "remove this table", disabled: tables.length === 1,
          onclick: () => { tables.splice(index, 1); active = 0; dropped(table.names); } })),
      el("table", {}, el("thead", {}, el("tr", {}, ...head.map(h => el("th", { textContent: h })))),
        el("tbody", {}, ...table.names.map(n => row(table, n)))));
    node.onpointerdown = () => {
      active = index;
      [...host().children].forEach((other, i) => other.classList.toggle("active", i === index));
    };
    return node;
  }

  function build() {
    if (!tables.length) tables.push(fresh());
    host().replaceChildren(...tables.map(panel));
    refreshChartLists();
    showValues();
    mark();
  }

  return {
    add, build, names,
    addTable: () => { tables.push(fresh()); active = tables.length - 1; build(); },
    titles: () => tables.map(t => t.title),
    has: (index, name) => !!tables[index]?.names.includes(name),
    rows: () => host().querySelectorAll("tbody tr"),
    get: () => structuredClone(tables),
    set: list => { tables = structuredClone(list || []); active = 0; build(); },
  };
})();

// the panels that hold the selected variable first, then its row and its chip
function mark() {
  for (const row of document.querySelectorAll("#tree .var")) row.classList.toggle("selected", row.dataset.name === selected);
  for (const panel of document.querySelectorAll("#watchTables .watch, #charts .chart")) {
    let hit = false;
    for (const item of panel.querySelectorAll("tbody tr, .chip")) {
      const on = item.dataset.name === selected;
      item.classList.toggle("selected", on);
      hit ||= on;
    }
    panel.classList.toggle("hit", hit);
  }
}
function select(name, to) {
  selected = name;
  mark(); Charts.draw();
  const panels = to?.table !== undefined ? [document.querySelectorAll("#watchTables .watch")[to.table]]
    : to?.trend !== undefined ? [document.querySelectorAll("#charts .chart")[to.trend]]
      : [document.querySelector("#charts .chart.hit"), document.querySelector("#watchTables .watch.hit")];
  for (const panel of panels) if (panel) {
    panel.scrollIntoView({ block: "nearest" });
    panel.querySelector("tr.selected")?.scrollIntoView({ block: "nearest" });
  }
}
