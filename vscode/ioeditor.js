"use strict";
// The I/O exchange between simulated PLCs (softplc-io.json, read by softplc/exchange.py) as a table: from which PLC's
// %Q or %M, to which PLC's %I or %M, how many bytes. The file stays the truth: what else is in it is kept, and it can
// be edited as text too.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");

const SIZE = 65536;
const ADDRESS = /^(.+?)\s+%?([IQM])B?(\d+)\s*$/i;  // exchange.py's ADDRESS

// the file's transfers as rows; an end that is not an address keeps its text, and check() says it
function parse(text) {
  const data = text.trim() ? JSON.parse(text) : {};
  const end = (said, area) => {
    const found = ADDRESS.exec(String(said ?? ""));
    return found ? { plc: found[1], area: found[2].toUpperCase(), byte: +found[3] } : { plc: String(said ?? ""), area, byte: 0 };
  };
  return { data, rows: (data.transfers || []).map(t => ({ from: end(t.from, "Q"), to: end(t.to, "I"), bytes: +t.bytes || 0 })) };
}

// what is wrong with the rows, as softplc would say it, and two that write the same bytes
function check(rows, plcs) {
  const wrong = [];
  rows.forEach((row, n) => {
    const say = text => wrong.push(`Row ${n + 1}: ${text}`);
    for (const [end, areas, word] of [[row.from, "QM", "from"], [row.to, "IM", "to"]]) {
      if (!plcs.includes(end.plc)) say(`${word}: there is no PLC "${end.plc}" in the project`);
      if (!areas.includes(end.area) || end.area.length !== 1) say(`${word}: %${end.area} can't be used here`);
      if (!Number.isInteger(end.byte) || end.byte < 0 || end.byte >= SIZE) say(`${word}: the byte is a whole number from 0 to ${SIZE - 1}`);
    }
    if (!Number.isInteger(row.bytes) || row.bytes < 1) say("the length is at least 1 byte");
    else if (Math.max(row.from.byte, row.to.byte) + row.bytes > SIZE) say("it does not fit into the area");
    rows.slice(0, n).forEach((other, m) => {
      if (other.to.plc === row.to.plc && other.to.area === row.to.area && row.to.byte < other.to.byte + other.bytes && other.to.byte < row.to.byte + row.bytes)
        say(`it writes bytes of %${row.to.area} of ${row.to.plc} that row ${m + 1} writes`);
    });
  });
  return wrong;
}

function write(data, rows) {
  const said = end => `${end.plc} %${end.area}${end.byte}`;
  return JSON.stringify({ ...data, transfers: rows.map(r => ({ from: said(r.from), to: said(r.to), bytes: r.bytes })) }, null, 2) + "\n";
}

const open = new Map();  // file -> panel

// deps: {plcs: [names], saved()}
function show(context, file, deps) {
  if (open.has(file)) return open.get(file).reveal();
  const media = vscode.Uri.joinPath(context.extensionUri, "media");
  const panel = vscode.window.createWebviewPanel("tiaScl.ioTable", "I/O Exchange", vscode.ViewColumn.Active,
    { enableScripts: true, localResourceRoots: [media], retainContextWhenHidden: true });
  open.set(file, panel);
  panel.onDidDispose(() => open.delete(file));
  const load = () => {
    try {
      const { rows } = parse(fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "");
      panel.webview.postMessage({ plcs: deps.plcs, rows, wrong: check(rows, deps.plcs) });
    } catch (error) { panel.webview.postMessage({ broken: `${path.basename(file)} is not readable: ${error.message}` }); }
  };
  panel.webview.onDidReceiveMessage(async message => {
    if (message.ready || message.reload) return load();
    if (message.text) return vscode.window.showTextDocument(vscode.Uri.file(file));
    if (message.check) return panel.webview.postMessage({ wrong: check(message.check, deps.plcs) });
    if (!message.save) return;
    const wrong = check(message.save, deps.plcs);
    if (wrong.length) return panel.webview.postMessage({ wrong });
    try {
      const text = fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "";
      fs.writeFileSync(file, write(parse(text).data, message.save));  // not over a file that can't be read
    } catch (error) { return panel.webview.postMessage({ wrong: [`not saved: ${error.message}`] }); }
    panel.webview.postMessage({ saved: true, wrong: [] });
    deps.saved();
  });
  const at = name => panel.webview.asWebviewUri(vscode.Uri.joinPath(media, name)).toString();
  const nonce = require("crypto").randomBytes(16).toString("base64");
  panel.webview.html = `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${panel.webview.cspSource}; script-src ${panel.webview.cspSource} 'nonce-${nonce}';">
<link rel="stylesheet" href="${at("io.css")}"></head><body><div id="table"></div><script nonce="${nonce}" src="${at("io-page.js")}"></script></body></html>`;
}

module.exports = { parse, check, write, show };
