"use strict";
// One place that says "the sources changed": typed in an editor (after a pause), saved, pulled, made or deleted by anyone.
// The checks, the tag tables, the ladder views and the monitors all listen here, so that a change shows everywhere at once.
const vscode = require("vscode");

const SOURCE = /\.(scl|udt|db|awl|xml)$/i;
const heard = new Set();
let files = new Map(), timer;  // uri as text -> {uri, type: 1 made, 2 changed, 3 deleted; 0: only typed, not on the disk}

function changed(uri, type) {
  const key = uri.toString(), was = files.get(key);
  files.set(key, { uri, type: type === 2 && was?.type === 1 ? 1 : type || was?.type || 0 });  // made and then written: still new
  clearTimeout(timer);
  timer = setTimeout(() => {
    const batch = [...files.values()];
    files = new Map();
    for (const listen of heard) try { listen(batch); } catch (error) { console.error(error); }
  }, 350);
}

// listen([{uri, type}]) after each change
function onChange(listen) {
  heard.add(listen);
  return { dispose: () => heard.delete(listen) };
}

// {path: text} of the sources that are edited and not saved
const unsaved = () => Object.fromEntries(vscode.workspace.textDocuments.filter(d => d.isDirty && d.uri.scheme === "file" && SOURCE.test(d.uri.fsPath)).map(d => [d.uri.fsPath, d.getText()]));

module.exports = { changed, onChange, unsaved };
