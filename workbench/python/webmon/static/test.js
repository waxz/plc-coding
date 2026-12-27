"use strict";
// Interactive test: controls that write a variable, indicators that show the PLC's answer, and a script.
const Tests = (() => {
  let widgets = [];  // {name, mode: "control" | "indicator", min, max}

  const isNumber = v => !["Bool", "Char"].includes(v.type) && !v.type.startsWith("String");
  const write = (name, value) => act("/api/write", { name, value: String(value) });

  function widget(w, index) {
    const v = variables.get(w.name);
    const control = w.mode === "control";
    const node = el("div", { className: "widget" }, el("header", {},
      el("span", { textContent: w.name, title: `${w.name} ${v?.address ?? "(not in this project)"}` }),
      el("button", { textContent: control ? "✎" : "👁", title: control ? "control; click to make it an indicator" : "indicator; click to make it a control",
        onclick: () => { w.mode = control ? "indicator" : "control"; build(); changed(); } }),
      el("button", { textContent: "✕", onclick: () => { widgets.splice(index, 1); build(); changed(); sendWatch(); } })));
    if (!v) return node;
    if (v.type === "Bool") {
      const lamp = el("span", { className: "lamp" }), text = el("span", { className: "big" });
      node.append(el("div", {}, lamp, text));
      if (control) node.append(el("button", { textContent: "Toggle", onclick: () => write(w.name, !node.value) }), " ",
        el("button", { textContent: "Set TRUE", title: "a push button: the program takes it back", onclick: () => write(w.name, true) }));
      node.show = value => { node.value = value; lamp.classList.toggle("on", value === true); text.textContent = value === undefined ? "—" : value ? "TRUE" : "FALSE"; };
      return node;
    }
    const text = el("div", { className: "big" });
    node.append(text);
    if (isNumber(v)) {
      const meter = el("meter", { min: w.min, max: w.max });
      const limit = key => el("input", { type: "number", value: w[key], title: key, onchange: e => { w[key] = +e.target.value; build(); changed(); } });
      if (control) {
        const slider = el("input", { type: "range", min: w.min, max: w.max, step: v.type.includes("Real") ? "any" : 1,
          onchange: e => { write(w.name, e.target.value); e.target.blur(); } });
        const entry = el("input", { type: "number", placeholder: "value", onkeydown: e => { if (e.key === "Enter") write(w.name, e.target.value); } });
        node.append(slider, entry);
        node.show = value => { text.textContent = value === undefined ? "—" : +(+value).toFixed(3);
          if (document.activeElement !== slider && value !== undefined) slider.value = value; };
      } else {
        node.append(meter);
        node.show = value => { text.textContent = value === undefined ? "—" : +(+value).toFixed(3); meter.value = value ?? w.min; };
      }
      node.append(el("div", {}, el("label", { textContent: "range " }), limit("min"), " ", limit("max")));
      return node;
    }
    if (control) node.append(el("input", { type: "text", placeholder: "text, Enter", onkeydown: e => { if (e.key === "Enter") write(w.name, e.target.value); } }));
    node.show = value => { text.textContent = value ?? "—"; };
    return node;
  }

  function build() {
    document.getElementById("widgets").replaceChildren(...widgets.map(widget));
    document.getElementById("addWidget").replaceChildren(el("option", { value: "", textContent: "+ add a variable" }),
      ...[...variables.keys()].filter(n => !widgets.some(w => w.name === n)).map(n => el("option", { value: n, textContent: n })));
  }

  function show(values) {
    const nodes = document.getElementById("widgets").children;
    widgets.forEach((w, i) => nodes[i]?.show?.(values[w.name]));
  }

  function showResults(test) {
    document.getElementById("results").replaceChildren(...test.results.map(r => el("tr", {},
      el("td", { className: r.ok ? "pass" : "fail", textContent: r.ok ? "✓" : "✗" }),
      el("td", { textContent: r.text }), el("td", { textContent: r.detail }), el("td", { textContent: r.ms === undefined ? "" : `${r.ms} ms` }))));
    const failed = test.results.filter(r => !r.ok).length;
    document.getElementById("summary").textContent = test.running ? "running…"
      : test.results.length ? `${test.results.length - failed} passed, ${failed} failed` : "";
    document.getElementById("summary").className = failed ? "fail" : "pass";
  }

  document.getElementById("addWidget").onchange = e => {
    const name = e.target.value;
    if (!name) return;
    // By default a member of an instance DB is feedback, everything else is something to set.
    widgets.push({ name, mode: /_DB\./.test(name) ? "indicator" : "control", min: 0, max: variables.get(name).type === "Real" ? 100 : 1000 });
    build(); changed(); sendWatch();
  };
  document.getElementById("run").onclick = () => act("/api/test/run", { script: document.getElementById("script").value });
  document.getElementById("stop").onclick = () => act("/api/test/stop", {});
  document.getElementById("script").oninput = () => changed();

  return {
    build, show, showResults,
    names: () => widgets.map(w => w.name),
    get: () => ({ widgets, script: document.getElementById("script").value }),
    set: saved => { widgets = structuredClone(saved?.widgets || []); document.getElementById("script").value = saved?.script || ""; build(); },
  };
})();
