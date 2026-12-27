"use strict";
// The connected CPU in the title bar: RUN or STOP, its type, and the rest as a tooltip.
//   CpuStatus(element, "/api/cpu")
function CpuStatus(host, url) {
  async function poll() {
    let cpu = { connected: false };
    try { cpu = await (await fetch(url)).json(); } catch { /* the server is gone: show offline */ }
    const state = cpu.connected ? cpu.state : "OFFLINE";
    host.dataset.state = state;
    host.textContent = cpu.connected ? `${state}  ${cpu.type || ""}` : "no PLC";
    host.title = cpu.connected ? [["Station", cpu.station], ["Name", cpu.name], ["Order number", cpu.order], ["Serial", cpu.serial]]
      .filter(([, value]) => value).map(([label, value]) => `${label}: ${value}`).join("\n") : "not connected";
    setTimeout(poll, 2000);
  }
  host.classList.add("cpu");
  poll();
}
