"use strict";
// "Accessible devices": choose an interface, scan it, connect to one of the devices found.
//   DeviceScanner(button, { connect: (device, interface) => …, note: text => … })
function DeviceScanner(button, { connect }) {
  const node = (tag, props = {}, ...children) => {
    const element = Object.assign(document.createElement(tag), props);
    element.append(...children);
    return element;
  };
  const select = node("select"), scan = node("button", { type: "button", textContent: "Scan", className: "primary" }),
    close = node("button", { type: "button", textContent: "Close" }), rows = node("tbody"), info = node("div", { className: "ds-info" });
  const dialog = node("dialog", { className: "ds" },
    node("div", { className: "ds-bar" }, node("b", { textContent: "Accessible devices" }), node("label", { textContent: "Interface" }), select, scan, close),
    node("div", { className: "ds-scroll" }, node("table", {},
      node("thead", {}, node("tr", {}, ...["Name", "Type", "IP address", "MAC address", "Role", ""].map(t => node("th", { textContent: t })))), rows)),
    info);
  document.body.append(dialog);
  let adapters = [];

  async function call(path, body) {
    const reply = await fetch(path, body === undefined ? {} :
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await reply.json();
    if (!reply.ok) throw new Error(data.error);
    return data;
  }
  const remembered = () => localStorage.getItem("scanInterface");

  async function open() {
    dialog.showModal();
    info.textContent = "Reading the interfaces…";
    scan.disabled = true;
    try {
      adapters = await call("/api/interfaces");
      // the last choice, else a PLC simulator's adapter
      const best = adapters.find(a => a.id === remembered()) || adapters.find(a => /PLCSIM/i.test(a.description)) || adapters[0];
      select.replaceChildren(...adapters.map(a => node("option", { value: a.id, selected: a === best,
        textContent: `${a.name} — ${a.description} (${[].concat(a.addresses).join(", ") || "no IP"})` })));
      info.textContent = adapters.length ? "Press Scan." : "No network interface is up.";
      scan.disabled = !adapters.length;
    } catch (error) { info.textContent = error.message; }
  }

  async function run() {
    scan.disabled = select.disabled = true;
    info.textContent = "Scanning (PROFINET DCP)…";
    rows.replaceChildren();
    try {
      const found = await call("/api/scan", { interface: select.value });
      localStorage.setItem("scanInterface", select.value);
      rows.replaceChildren(...found.devices.map(device => {
        const reachable = device.ip && device.ip !== "0.0.0.0";
        const pick = node("button", { type: "button", textContent: "Connect", disabled: !reachable,
          title: reachable ? "" : "the device has no IP address yet" });
        pick.onclick = () => { dialog.close(); connect(device, found.interface); };
        return node("tr", {}, ...[device.name || "(unnamed)", device.type, device.ip || "—", device.mac, device.role]
          .map(t => node("td", { textContent: t })), node("td", {}, pick));
      }));
      info.textContent = found.devices.length ? `${found.devices.length} device(s) found.`
        : "No device answered. Is it powered, on this interface, and does it speak PROFINET?";
    } catch (error) { info.textContent = error.message; }
    scan.disabled = select.disabled = false;
  }

  button.onclick = () => { button.blur(); open(); };
  scan.onclick = run;
  close.onclick = () => dialog.close();
  // keys typed here are not for the page behind (the games listen to them)
  for (const type of ["keydown", "keyup"]) dialog.addEventListener(type, e => e.stopPropagation());
}
