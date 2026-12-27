"use strict";
// shown inside the VS Code extension, which then owns the code, the project and the PLC address
const HOSTED = new URLSearchParams(location.search).get("host") === "vscode" && parent !== window;
// In-page replacements for alert, confirm and prompt: a frame (the VS Code extension shows the page
// in one) silently ignores the browser's own, so "Save" would do nothing.
const Dialogs = (() => {
  function open(message, { input, cancel = true }) {
    return new Promise(resolve => {
      const dialog = document.createElement("dialog"), form = document.createElement("form");
      form.method = "dialog";
      form.append(Object.assign(document.createElement("p"), { textContent: message }));
      const field = input ? Object.assign(document.createElement("input"), { type: "text" }) : null;
      if (field) form.append(field);
      const row = document.createElement("menu");
      if (cancel) row.append(Object.assign(document.createElement("button"), { value: "", textContent: "Cancel" }));
      row.append(Object.assign(document.createElement("button"), { value: "ok", textContent: "OK" }));
      form.append(row);
      dialog.className = "ask";
      dialog.append(form);
      form.onsubmit = event => { event.preventDefault(); dialog.close(event.submitter?.value ?? "ok"); };
      dialog.onclose = () => {
        dialog.remove();
        resolve(dialog.returnValue === "ok" ? (field ? field.value : true) : (field ? null : false));
      };
      document.body.append(dialog);
      dialog.showModal();
      (field || row.lastChild).focus();
    });
  }
  return {
    tell: message => open(message, { cancel: false }),
    confirm: message => open(message, {}),
    prompt: message => open(message, { input: true }),
  };
})();
