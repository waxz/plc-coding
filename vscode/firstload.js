// The first hardware download, step by step: a new or empty PLC holds no device configuration, so it can neither run
// nor take software alone. What is known about each step comes from the PLC's state and the project; no VS Code here.
"use strict";

// {open, description, tooltip, steps: [{label, mark: "ok" | "next" | "todo" | "info", description, tooltip, command, args}]}
// state: status.js's {kind, state, error}; compiled: "ok" | "bad" | "old" | undefined; many: several PLCs in the project
function firstLoad({ target, state, project, compiled, many }) {
  const running = state?.state === "RUN", stopped = state?.state === "STOP", simulated = state?.kind === "plcsim";
  const steps = [
    { label: "Choose the PLC", done: !!target, description: target || "its address", command: "tiaScl.setTarget",
      tooltip: "The PLC that gets the download, by its address. It must be the address that this PLC has in the TIA project: otherwise nothing is sent." },
    { label: "Switch the PLC on", done: running || stopped, description: running || stopped ? `${simulated ? "PLCSIM" : "it"} answers` : "it does not answer yet", command: "tiaScl.plcState",
      tooltip: "PLCSIM Advanced: make an instance on the TIA PC with the same CPU type and the same address as in the project, and switch it on. "
        + "A new one stays yellow (STOP): that is correct, it is still empty.\nA real PLC: power it, and connect it to the network." },
    { label: "Select the TIA project", done: !!project, description: project ? "" : "it holds the hardware", command: "tiaScl.selectProject",
      tooltip: "The device configuration is made in TIA Portal: the CPU, its modules, its address. PLC Proof sends it, it does not make it." },
    { label: "Compile", done: compiled === "ok", description: { ok: "no errors", bad: "it has errors", old: "files changed since" }[compiled] || "hardware and software", command: "tiaScl.compileProject",
      tooltip: "An error is cheaper to find now. The download compiles again by itself." },
    { label: "First load (erases the PLC)…", description: many ? "once for each PLC" : "hardware and software", command: "tiaScl.download", args: ["first"],
      tooltip: "Deletes everything on this PLC, then loads the hardware and the software and starts the CPU. Only for a new or empty PLC, not for one that runs a machine.\n"
        + "You are asked before anything is sent, and whether to trust the PLC's certificate. The bridge asks a person too." }];
  const next = running ? undefined : steps.find(step => !step.done);
  return { open: stopped, description: running ? "done: the PLC runs" : stopped ? "is the PLC new or empty? start here" : "for a new or empty PLC",
    tooltip: "A new PLC, or a new PLCSIM instance, is empty: it cannot go to RUN and takes no software before it has its hardware configuration. That is needed once for each PLC.",
    steps: [...steps.map(({ done, ...step }) => ({ ...step, mark: done || running ? "ok" : next?.label === step.label ? "next" : "todo" })),
      { label: "After that", mark: "info", description: "software changes are enough",
        tooltip: "Deploy or Software changes for the program. Hardware and software again only after a change of the device configuration in TIA Portal: another module, address or CPU setting, such as OPC UA." }] };
}

module.exports = { firstLoad };
