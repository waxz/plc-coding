"use strict";
// Trend panels. Each panel has its own signals and time window; each signal its own colour, scale and line.
const COLORS = ["#0a6ed1", "#e8710a", "#14833b", "#9b32b5", "#c0392b", "#00838f", "#7a6a00", "#d81b60"];
const Charts = (() => {
  let panels = [], hover = null, editing = null;  // hover: seconds before the newest sample

  const kind = name => {
    const type = variables.get(name)?.type;
    return type === "Bool" ? "digital" : !type ? "missing" : type === "Char" || type.startsWith("String") ? "text" : "analog";
  };
  const newPanel = (title, signals = []) => ({ title, window: 30, height: 260, signals });
  const signal = (name, panel) => ({ name, color: COLORS[panel.signals.length % COLORS.length], min: null, max: null, step: kind(name) === "digital" });

  function add(panelIndex, name) {
    if (!panels.length) panels.push(newPanel("Trend 1"));
    const panel = panels[panelIndex] || panels[0];
    if (!panel.signals.some(s => s.name === name)) panel.signals.push(signal(name, panel));
    build();
  }
  function remove(name) {
    for (const p of panels) p.signals = p.signals.filter(s => s.name !== name);
    build();
  }

  function editor(panel, s) {
    const number = (label, key) => el("label", {}, label + " ", el("input", { type: "number", step: "any", placeholder: "auto",
      value: s[key] ?? "", onchange: e => { s[key] = e.target.value === "" ? null : +e.target.value; changed(); } }));
    const box = el("div", { className: "editor", style: "display:flex" }, el("b", { textContent: s.name }),
      el("input", { type: "color", value: s.color, onchange: e => { s.color = e.target.value; build(); changed(); } }));
    if (kind(s.name) === "analog")
      box.append(number("min", "min"), number("max", "max"), el("label", {},
        el("input", { type: "checkbox", checked: s.step, onchange: e => { s.step = e.target.checked; changed(); } }), " step line"));
    box.append(el("button", { textContent: "Remove", onclick: () => {
      panel.signals = panel.signals.filter(x => x !== s); editing = null; build(); changed(); } }),
      el("button", { textContent: "Close", onclick: () => { editing = null; build(); } }));
    return box;
  }

  function build() {
    document.getElementById("charts").replaceChildren(...panels.map((panel, index) => {
      const select = el("select", { onchange: e => { if (e.target.value) { add(index, e.target.value); changed(); } } },
        el("option", { value: "", textContent: "+ signal" }), ...Watches.names().filter(n => variables.has(n)).map(n => el("option", { value: n, textContent: n })));
      const canvas = el("canvas", {
        onmousemove: e => { hover = (1 - (e.offsetX - 6) / Math.max(1, canvas.clientWidth - 12)) * panel.window; draw(); },
        onmouseleave: () => { hover = null; draw(); } });
      const node = el("section", { className: "chart", style: `height:${panel.height}px` },
        el("div", { className: "bar" },
          el("input", { className: "title", value: panel.title, onchange: e => { panel.title = e.target.value; changed(); refreshChartLists(); } }),
          select,
          el("select", { onchange: e => { panel.window = +e.target.value; changed(); draw(); } },
            ...[10, 30, 120, 600].map(s => el("option", { value: s, textContent: s < 120 ? `${s} s` : `${s / 60} min`, selected: s === panel.window }))),
          el("button", { textContent: "✕", title: "remove this panel", onclick: () => { panels.splice(index, 1); editing = null; build(); changed(); } })),
        el("div", { className: "chips" }, ...panel.signals.map(s => el("span", {
          className: "chip" + (editing === s ? " editing" : "") + (variables.has(s.name) ? "" : " missing"),
          style: `border-left-color:${s.color}`, textContent: s.name, title: "click: highlight, scale and colour; right-click: more",
          oncontextmenu: e => quickMenu(e, s.name),
          onclick: () => { editing = editing === s ? null : s; build(); select(s.name, { trend: index }); } }))),
        ...(panel.signals.includes(editing) ? [editor(panel, editing)] : []),
        el("div", { className: "canvasbox" }, canvas));
      panel.canvas = canvas;
      new ResizeObserver(() => {  // the panel was dragged taller or shorter
        if (node.offsetHeight && node.offsetHeight !== panel.height) { panel.height = node.offsetHeight; changed(); draw(); }
      }).observe(node);
      return node;
    }));
    for (const chip of document.querySelectorAll("#charts .chip")) chip.dataset.name = chip.textContent;
    refreshChartLists();
    mark();
    draw();
  }

  function drawPanel(panel, data) {
    const canvas = panel.canvas, ratio = devicePixelRatio || 1;
    const width = canvas.clientWidth, height = canvas.clientHeight;
    canvas.width = width * ratio; canvas.height = height * ratio;
    const g = canvas.getContext("2d");
    g.scale(ratio, ratio);
    g.font = "12px Segoe UI, sans-serif";
    const signals = panel.signals.filter(s => variables.has(s.name));
    if (!signals.length || !data.length) {
      g.fillStyle = "#6b7686";
      g.fillText(signals.length ? "Waiting for samples." : "Add a signal with “+ signal” or the watch table.", 10, 20);
      return;
    }
    const end = data[data.length - 1][0], start = end - panel.window;
    const visible = data.filter(s => s[0] >= start);
    const left = 6, right = width - 6, x = t => left + (t - start) / panel.window * (right - left);
    const at = hover === null ? visible[visible.length - 1]
      : visible.reduce((a, b) => Math.abs(b[0] - (end - hover)) < Math.abs(a[0] - (end - hover)) ? b : a, visible[0]);

    g.strokeStyle = "#e4e8ed"; g.fillStyle = "#6b7686";
    const ticks = width < 500 ? 2 : 4;
    for (let i = 0; i <= ticks; i++) {
      const t = start + panel.window * i / ticks;
      g.beginPath(); g.moveTo(x(t), 0); g.lineTo(x(t), height - 14); g.stroke();
      g.textAlign = i === 0 ? "left" : i === ticks ? "right" : "center";
      g.fillText(new Date(t * 1000).toLocaleTimeString(), x(t), height - 3);
    }
    g.textAlign = "left";

    const digital = signals.filter(s => kind(s.name) !== "analog"), analog = signals.filter(s => kind(s.name) === "analog");
    const lane = Math.min(30, (height - 16) * (analog.length ? 0.55 : 1) / Math.max(1, digital.length));
    const top = digital.length * lane, analogHeight = height - 16 - top;
    const trace = (s, y, step) => {
      g.strokeStyle = s.color; g.lineWidth = s.name === selected ? 3.2 : 1.6; g.beginPath();
      let previous = null;
      for (const [t, values] of visible) {
        const value = values[s.name];
        if (typeof value !== "number" && typeof value !== "boolean") { previous = null; continue; }
        const px = x(t), py = y(+value);
        if (previous === null) g.moveTo(px, py);
        else { if (step) g.lineTo(px, previous); g.lineTo(px, py); }
        previous = py;
      }
      g.stroke(); g.lineWidth = 1;
    };
    const format = v => typeof v === "number" ? +v.toFixed(3) : v === undefined ? "—" : String(v).toUpperCase();

    digital.forEach((s, i) => {
      const base = (i + 1) * lane - 3;
      if (kind(s.name) === "digital") trace(s, v => base - v * Math.max(5, lane - 17), true);
      else {  // text: write each new value where it starts
        let last;
        g.fillStyle = s.color;
        for (const [t, values] of visible)
          if (values[s.name] !== last) { last = values[s.name]; if (last !== undefined) { g.fillRect(x(t), base - 12, 1, 12); g.fillText(last, x(t) + 3, base - 1); } }
      }
      g.fillStyle = s.color; g.fillText(`${s.name} = ${format(at?.[1][s.name])}`, left + 2, i * lane + 11);
    });

    // Signals with a fixed scale or their own range each use the full analog area.
    analog.forEach((s, i) => {
      let low = Infinity, high = -Infinity;
      for (const [, values] of visible) {
        const v = values[s.name];
        if (typeof v === "number") { low = Math.min(low, v); high = Math.max(high, v); }
      }
      if (low > high) [low, high] = [0, 1];
      if (low === high) [low, high] = [low - 1, high + 1];
      low = s.min ?? low; high = s.max ?? high;
      if (high <= low) high = low + 1;
      const bottom = height - 18, ceiling = top + 16 + i * 13;
      g.save(); g.beginPath(); g.rect(0, top, width, analogHeight); g.clip();
      trace(s, v => bottom - (v - low) / (high - low) * Math.max(10, bottom - ceiling), s.step);
      g.restore();
      g.fillStyle = s.color;
      g.fillText(`${s.name} = ${format(at?.[1][s.name])}   [${format(low)} … ${format(high)}]`, left + 2, top + 12 + i * 13);
    });
    if (hover !== null) {
      const px = x(end - hover);
      g.strokeStyle = "#1d2633"; g.beginPath(); g.moveTo(px, 0); g.lineTo(px, height - 14); g.stroke();
    }
  }

  function draw() {
    const data = paused || samples;
    for (const panel of panels) if (panel.canvas) drawPanel(panel, data);
  }

  return {
    draw, build, add, remove,
    addPanel: () => { panels.push(newPanel(`Trend ${panels.length + 1}`)); build(); },
    titles: () => panels.map(p => p.title),
    panelsOf: name => panels.filter(p => p.signals.some(s => s.name === name)).map(p => p.title),
    indexesOf: name => panels.flatMap((p, i) => p.signals.some(s => s.name === name) ? [i] : []),
    names: () => [...new Set(panels.flatMap(p => p.signals.map(s => s.name)))],
    get: () => panels.map(({ canvas, ...p }) => p),
    set: list => { panels = structuredClone(list || []); editing = null; build(); },
  };
})();
