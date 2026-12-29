"use strict";
// The language server for an AI: what is in the program, where a name is declared and used, what a LAD block says, and
// whether a file is right. It asks by name, since a model is bad at counting columns. The server behind it is a second
// one that knows the project folder and only the saved files (sclang/lsp.py: sclang/find, look, scl).
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const { inside } = require("./project");

const PLC = /\.(scl|udt|db|xml)$/i, MOST = 60;
const text = description => ({ type: "string", description });
const schema = (properties = {}, required = []) => ({ type: "object", properties, required, additionalProperties: false });
const more = (list, limit = MOST) => list.length > limit ? [...list.slice(0, limit), `(${list.length - limit} more)`] : list;

// {root(), server(root) -> {request(method, params)}, unsaved()}
function make({ root, server, unsaved }) {
  const short = file => path.relative(root(), file).split(path.sep).join("/");
  const named = uri => short(vscode.Uri.parse(uri).fsPath);
  const at = file => {
    const where = path.resolve(root(), file);
    if (!inside(root(), where) || !fs.existsSync(where)) throw new Error(`${file} is not a file of the project folder`);
    if (!PLC.test(where)) throw new Error(`${file} is no PLC source: .scl, .udt, .db or .xml`);
    return where;
  };
  const uri = file => ({ textDocument: { uri: vscode.Uri.file(at(file)).toString() } });
  async function ask(method, params) {
    if (!root()) throw new Error("no project folder is open");
    let timer;
    const late = new Promise((_, reject) => { timer = setTimeout(() => reject(new Error("the language server did not answer within a minute")), 60000); });
    try {
      const said = await Promise.race([server(root()).request(method, params), late]);
      if (said === null) throw new Error("the language server could not answer this: see the PLC Proof output");
      return said;
    } finally { clearTimeout(timer); }
  }
  const lines = new Map();
  const place = ({ uri: where, line }) => {  // path:line: the line
    const file = vscode.Uri.parse(where).fsPath;
    if (!lines.has(file)) { try { lines.set(file, fs.readFileSync(file, "utf8").split(/\r?\n/)); } catch { lines.set(file, []); } }
    return `${short(file)}:${line}: ${/\.xml$/i.test(file) ? "(LAD/FBD or tag table: read_ladder shows a block)" : (lines.get(file)[line - 1] || "").trim().slice(0, 160)}`;
  };
  const told = (file, findings) => findings.map(d => `${file}:${d.range.start.line + 1}: ${d.severity === 1 ? "error" : "warning"}: ${d.message}`);

  async function look(file) {
    const said = await ask("sclang/look", uri(file)), name = short(at(file));
    return { file: name, findings: more(told(name, said.findings)), files_that_use_it: said.users, findings_there: more(said.others.flatMap(o => told(named(o.uri), o.findings))) };
  }
  // for after a change: one text, or nothing for a file that is no PLC source. It never makes the change fail.
  async function after(file) {
    try {
      const where = path.resolve(root(), file);
      if (!PLC.test(where) || !inside(root(), where) || !fs.existsSync(where)) return "";
      const { file: name, findings, files_that_use_it: users, findings_there: there } = await look(file);
      return `The language server on ${name}: ${findings.length ? `\n${findings.join("\n")}` : "no findings."}` +
        (there.length ? `\nIn files that use it (some may have been there before):\n${there.join("\n")}` : users ? `\nNo findings in the ${users} file${users === 1 ? "" : "s"} that use it.` : "");
    } catch (error) { return `The language server did not check this change: ${error.message}`; }
  }

  const tools = [
    { name: "code_outline", description: "What the program consists of, from the language server. Without file: every block, data type and tag with its file. With file: its blocks and their interface " +
      "(parameters, statics, temporaries with types). Use it to find your way before you read whole files.", inputSchema: schema({ file: text("Path in the project folder"), contains: text("Only names that contain this text") }), readOnly: true,
      run: async ({ file, contains = "" }) => {
        const like = name => name.toLowerCase().includes(contains.toLowerCase());
        if (file && /\.xml$/i.test(file)) throw new Error("for a LAD/FBD block use read_ladder; tags are listed when file is left out");
        if (file) {
          const said = await ask("textDocument/documentSymbol", uri(file));
          return { file: short(at(file)), blocks: said.map(b => ({ name: b.name, kind: b.detail, line: b.range.start.line + 1, declares: more((b.children || []).filter(v => like(v.name)).map(v => `${v.name}: ${v.detail.trim().replace(/\s{2,}/, ", ")} (line ${v.range.start.line + 1})`), 300) })) };
        }
        const said = await ask("sclang/outline", {});
        return { blocks: more(said.blocks.filter(b => like(b.name)).map(b => `${b.kind} "${b.name}" ${named(b.uri)}:${b.line + 1}`), 300),
          tags: more(said.tags.filter(t => like(t.name)).map(t => `"${t.name}" : ${t.type} ${t.address || ""} ${named(t.uri)}`.replace(/\s+/g, " ")), 300) };
      } },
    { name: "find_symbol", description: "Where a block, data type, tag, data block member or local variable is declared and every place that uses it, in SCL and in LAD/FBD; for a block also who calls it and what it calls. " +
      "It follows the declaration, so other things of the same name are left out: use it instead of a text search, and always before you rename, remove or change something declared.",
      inputSchema: schema({ name: text("\"Motor\", \"DB\".member or \"Tag\"; for a local variable #name, with file and line"), file: text("A file that uses or declares it: needed when several PLCs have this name"),
        line: { type: "integer", minimum: 1, description: "A line of file where the name stands" } }, ["name"]), readOnly: true,
      run: async ({ name, file, line }) => {
        if (line && !file) throw new Error("line needs file");
        if (name.trim().startsWith("#") && !line) throw new Error("for a local variable give file and a line where it stands");
        const said = await ask("sclang/find", { name, line, ...(file ? uri(file) : {}) });
        lines.clear();
        if (said.none) throw new Error(`${name} is not declared${file ? ` for ${file}` : " in the project"}${said.none.length ? `. There is: ${said.none.join(", ")}` : ". code_outline lists what there is"}`);
        if (said.several) throw new Error(`several PLCs have ${name}: give file, one of ${said.several.map(named).join(", ")}`);
        return { is: said.label, declared: place(said.at), used: more(said.uses.map(place), 150), called_by: said.callers, calls: said.calls };
      } },
    { name: "check_file", description: "The language server's findings in one source file as it is saved, SCL, LAD/FBD or tag table, and in the files that use what it declares. Quick: call it after each change of a file. " +
      "verify checks the whole program at the end.", inputSchema: schema({ file: text("Path in the project folder") }, ["file"]), readOnly: true, run: async ({ file }) => ({ ...await look(file), ...unsaved() }) },
    { name: "read_ladder", description: "A LAD or FBD block (.xml) as SCL text: its interface and each network. Read this instead of the XML; the XML is what you change.",
      inputSchema: schema({ file: text("Path in the project folder, such as north/blocks/Limits.xml") }, ["file"]), readOnly: true,
      run: async ({ file }) => {
        if (!/\.xml$/i.test(file)) throw new Error(`${file} is text: read it as it is`);
        return await ask("sclang/scl", uri(file)) || "no LAD or FBD block is in this file";
      } }];
  return { tools, after };
}

module.exports = { make };
