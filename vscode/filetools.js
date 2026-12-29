"use strict";
// The files of the project, for a model reached by its API: find, search, read; change only after the person's yes.
// Nothing outside the project folder, and nothing in dot folders or .env files, which hold settings and secrets.
const fs = require("fs");
const path = require("path");
const { inside } = require("./project");

// a file of the project, through links too, and not in a dot folder. A new file: its folder counts.
function plainFile(root, file) {
  try {
    let at = path.resolve(root, file);
    const rest = [];
    while (!fs.existsSync(at)) { rest.unshift(path.basename(at)); at = path.dirname(at); }
    const real = path.join(fs.realpathSync(at), ...rest), top = fs.realpathSync(root);
    return inside(top, real) && !path.relative(top, real).split(path.sep).some(part => part.startsWith("."));
  } catch { return false; }
}

const MOST_FILES = 5000, MOST_BYTES = 4 * 1024 * 1024, MOST_TEXT = 60000;
const text = description => ({ type: "string", description });
const schema = (properties, required = []) => ({ type: "object", properties, required, additionalProperties: false });

// {root(), approve({tool_name, input}, signal) -> JSON {behavior, message}, unsaved(file) -> bool, after(file) -> what the language server says of it}
function tools({ root, approve, unsaved, after }) {
  const top = () => { const at = root(); if (!at) throw new Error("no project folder is open"); return at; };
  const named = file => path.relative(top(), file).split(path.sep).join("/");
  const at = file => {
    if (!plainFile(top(), file)) throw new Error(`${file} is not a file you may use: only files in the project folder, none in dot folders`);
    return path.resolve(top(), file);
  };
  const load = file => {
    const bytes = fs.readFileSync(at(file));
    if (bytes.length > MOST_BYTES) throw new Error(`${file} is too large (${bytes.length} bytes)`);
    try { return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes); }
    catch { throw new Error(`${file} is not UTF-8 text`); }
  };
  const all = () => {
    const found = [], folders = [top()];
    while (folders.length && found.length < MOST_FILES) {
      const folder = folders.pop();
      let entries = [];
      try { entries = fs.readdirSync(folder, { withFileTypes: true }); } catch { }
      for (const e of entries) {
        if (e.name.startsWith(".") || ["node_modules", "__pycache__"].includes(e.name)) continue;
        if (e.isDirectory()) folders.push(path.join(folder, e.name)); else if (e.isFile()) found.push(path.join(folder, e.name));
      }
    }
    return found.map(named).sort();
  };
  const like = pattern => {
    if (!pattern) return () => true;
    const made = new RegExp("^" + pattern.replace(/\\/g, "/").replace(/[.+^${}()|[\]]/g, "\\$&").replace(/\*\*\/|\*+|\?/g, m => m === "**/" ? "(?:.*/)?" : m === "**" ? ".*" : m === "?" ? "[^/]" : "[^/]*") + "$", "i");
    return name => made.test(pattern.includes("/") ? name : name.split("/").pop());
  };
  const most = (list, limit) => list.slice(0, limit).join("\n") + (list.length > limit ? `\n(${list.length - limit} more: be more specific)` : "");

  // ask, then write if the file is still what the person saw
  async function change(file, was, now, tool_name, input, signal) {
    const where = at(file);
    if (unsaved(where)) throw new Error(`${file} has unsaved changes in the editor: the person has to save or undo them first`);
    const said = JSON.parse(await approve({ tool_name, input: { file_path: where, ...input } }, signal));
    if (said.behavior !== "allow") throw new Error(said.message);
    if ((fs.existsSync(where) ? load(file) : undefined) !== was || unsaved(where)) throw new Error(`${file} changed in the meantime: read it again`);
    fs.mkdirSync(path.dirname(at(file)), { recursive: true });
    fs.writeFileSync(where, now);
    return `${file} is changed. ${await after?.(file) || ""}`.trim();
  }

  return [
    { name: "list_files", description: "The project's files, as paths.", inputSchema: schema({ pattern: text("Such as *.scl or src/**/*.xml; all files when left out") }),
      run: ({ pattern }) => most(all().filter(like(pattern)), 500) || "no files" },
    { name: "search_files", description: "Lines that hold a text, as path:line: line. Upper and lower case are the same.",
      inputSchema: schema({ text: text("What to find, taken literally"), pattern: text("Only in these files, such as *.scl") }, ["text"]),
      run: ({ text: wanted, pattern }) => {
        const found = [], small = wanted.toLowerCase();
        if (!small) throw new Error("text is empty");
        for (const file of all().filter(like(pattern))) {
          let said;
          try { said = load(file); } catch { continue; }
          said.split(/\r?\n/).forEach((line, n) => { if (line.toLowerCase().includes(small)) found.push(`${file}:${n + 1}: ${line.trim().slice(0, 300)}`); });
          if (found.length > 1000) break;
        }
        return most(found, 200) || "nothing found";
      } },
    { name: "read_file", description: "A file's text, each line with its number and a tab before it (they are not part of the file).",
      inputSchema: schema({ file: text("Path in the project folder"), from: { type: "integer", minimum: 1, description: "First line" }, to: { type: "integer", minimum: 1, description: "Last line" } }, ["file"]),
      run: ({ file, from = 1, to = Infinity }) => {
        const lines = load(file).replace(/^\uFEFF/, "").split(/\r?\n/);
        let size = 0, n = from;
        const shown = [];
        for (; n <= Math.min(to, lines.length) && size < MOST_TEXT; n++) { shown.push(`${n}\t${lines[n - 1]}`); size += lines[n - 1].length; }
        return shown.join("\n") + (n <= Math.min(to, lines.length) ? `\n(the file has ${lines.length} lines: read on from ${n})` : "");
      } },
    { name: "edit_file", description: "Replace one place in a file. The person sees the change and allows or declines it.",
      inputSchema: schema({ file: text("Path in the project folder"), old_text: text("The text there now, exactly, with enough around it to occur once"), new_text: text("The text in its place") }, ["file", "old_text", "new_text"]),
      run: async ({ file, old_text, new_text }, signal) => {
        const was = load(file), ends = was.includes("\r\n") ? t => t.replace(/\r?\n/g, "\r\n") : t => t;
        const old = ends(old_text), now = ends(new_text), count = old ? was.split(old).length - 1 : 0;
        if (count !== 1) throw new Error(count ? `old_text occurs ${count} times in ${file}: give more of the lines around it` : `old_text is not in ${file}: read the file again`);
        return change(file, was, was.replace(old, () => now), "Edit", { old_string: old_text, new_string: new_text }, signal);
      } },
    { name: "write_file", description: "Create a file, or replace all of its text. The person sees it and allows or declines it. For a change to a file use edit_file.",
      inputSchema: schema({ file: text("Path in the project folder"), text: text("The whole text") }, ["file", "text"]),
      run: async ({ file, text: now }, signal) => {
        const was = fs.existsSync(at(file)) ? load(file) : undefined;
        const made = was?.includes("\r\n") ? now.replace(/\r?\n/g, "\r\n") : now;
        return change(file, was, was?.startsWith("\uFEFF") && !made.startsWith("\uFEFF") ? "\uFEFF" + made : made, "Write", { content: now }, signal);
      } }];
}

module.exports = { tools, plainFile };
