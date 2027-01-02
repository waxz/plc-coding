// The blocks of a source folder by what they are: OB, FB, FC, data block, data type. And a new one, made as such:
// code outside a block is nothing to TIA, and the CPU calls only OBs, so a program starts with OB1.
"use strict";
const fs = require("fs");
const path = require("path");

const WORDS = { ORGANIZATION_BLOCK: "OB", FUNCTION_BLOCK: "FB", FUNCTION: "FC", DATA_BLOCK: "DB", TYPE: "UDT" };
const ORDER = ["OB", "FB", "FC", "DB", "UDT"];
const ICONS = { OB: "play-circle", FB: "symbol-class", FC: "symbol-method", DB: "database", UDT: "symbol-structure" };
// TIA numbers an OB from an SCL source by its name (sclang/organization.py: measured with V21)
const EVENTS = [
  { name: "Main", number: 1, secondary: "ProgramCycle", label: "Main program", says: "runs every cycle: calls the other blocks" },
  { name: "Startup", number: 100, secondary: "Startup", label: "Startup", says: "runs once, when the CPU goes to RUN" },
  { name: "Cyclic interrupt", number: 30, secondary: "CyclicInterrupt", label: "Cyclic interrupt", says: "runs at a fixed interval, for example a controller" }];

// [{kind, name, number, language}] of a source file's text
function read(file, text) {
  if (/\.xml$/i.test(file) || /^\uFEFF?\s*</.test(text)) {
    const kind = /<SW\.Blocks\.(OB|FB|FC|GlobalDB|InstanceDB|ArrayDB)[\s>]/.exec(text)?.[1];
    if (!kind) return [];
    const value = tag => new RegExp(`<${tag}>([^<]*)</${tag}>`).exec(text)?.[1];
    return [{ kind: kind.endsWith("DB") ? "DB" : kind, name: value("Name") || path.basename(file, ".xml"), number: Number(value("Number")) || undefined,
      language: value("ProgrammingLanguage") || "" }];
  }
  const code = text.replace(/\(\*[\s\S]*?\*\)|\/\/[^\n]*/g, "");
  return [...code.matchAll(/^[ \t\uFEFF]*(ORGANIZATION_BLOCK|FUNCTION_BLOCK|FUNCTION|DATA_BLOCK|TYPE)[ \t]+(?:"([^"\n]+)"|([\w.]+))/gmi)].map(m => ({
    kind: WORDS[m[1].toUpperCase()], name: m[2] || m[3], number: undefined,
    language: /\.awl$/i.test(file) ? "STL" : /DATA_BLOCK|TYPE/i.test(m[1]) ? "" : "SCL" }));
}

// The tag table every PLC has, as TIA names it in its languages (project_sync.py has the same list). As in TIA it can
// neither be deleted nor renamed.
const DEFAULTS = ["Default tag table", "\u9ed8\u8ba4\u53d8\u91cf\u8868", "Standard-Variablentabelle", "Table de variables standard", "Tabla de variables est\u00e1ndar", "Tabella delle variabili standard"];
const isDefault = file => /\.xml$/i.test(file) && DEFAULTS.includes(path.basename(file, path.extname(file))) && /[\\/]tags[\\/]/.test(file) && !/[\\/]\.tia-sync[\\/]/.test(file);

const seen = new Map();  // file -> {at, blocks}: the tree asks for every file each time it is drawn
function of(file) {
  if (!/\.(scl|udt|db|awl|xml)$/i.test(file)) return [];
  try {
    const { mtimeMs, size } = fs.statSync(file), at = `${mtimeMs}:${size}`;
    if (seen.get(file)?.at !== at) seen.set(file, { at, blocks: size > 5e6 ? [] : read(file, fs.readFileSync(file, "utf8")) });
    return seen.get(file).blocks;
  } catch { return []; }
}

const numberOf = block => block.number || (block.kind === "OB" ? EVENTS.find(e => e.name.toLowerCase() === block.name.toLowerCase())?.number : undefined);

// {text: "OB1 · SCL", icon, rank} of a file's row; undefined for a file that holds no block
function about(file) {
  const blocks = of(file);
  if (!blocks.length) return undefined;
  const kinds = ORDER.filter(kind => blocks.some(b => b.kind === kind));
  const text = blocks.length === 1 ? `${blocks[0].kind}${numberOf(blocks[0]) || ""}`
    : kinds.map(kind => { const n = blocks.filter(b => b.kind === kind).length; return n > 1 ? `${n} ${kind}` : kind; }).join(", ");
  return { text: [text, [...new Set(blocks.map(b => b.language).filter(Boolean))].join(", ")].filter(Boolean).join(" · "), icon: ICONS[kinds[0]], rank: ORDER.indexOf(kinds[0]) };
}

// the files that hold no code of the PLC: hidden folders, tables, and what the extension keeps
const APART = new Set(["node_modules", "backups", "__pycache__", "tags", "watch", "monitor"]);
function under(folder, apart = APART) {
  let entries;
  try { entries = fs.readdirSync(folder, { withFileTypes: true }); } catch { return []; }
  return entries.filter(e => !e.name.startsWith(".") && !(e.isDirectory() && apart.has(e.name)))
    .flatMap(e => e.isDirectory() ? under(path.join(folder, e.name), apart) : of(path.join(folder, e.name)).map(b => ({ ...b, file: path.join(folder, e.name) })));
}

// there is code, and no OB that runs it in every cycle or at an interval
const lacksMain = blocks => blocks.some(b => b.kind === "FB" || b.kind === "FC") && !blocks.some(b => b.kind === "OB" && numberOf(b) !== 100);

const escaped = text => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

// the text of a new block. language: "SCL" or "LAD"; event: one of EVENTS, for an OB; of: the FB or data type of a DB;
// optimized: false for a DB whose members have addresses, for S7
function source({ kind, name, language, event, number = 123, of: made, optimized = true }) {
  if (kind === "DB") return `DATA_BLOCK "${name}"\n{ S7_Optimized_Access := '${optimized ? "TRUE" : "FALSE"}' }\nVERSION : 0.1\n${made ? `"${made}"\n` : `   STRUCT\n      value : Int;   // one line for each value: name : type;\n   END_STRUCT;\n`}\nBEGIN\n\nEND_DATA_BLOCK\n`;
  if (kind === "UDT") return `TYPE "${name}"\nVERSION : 0.1\n   STRUCT\n      value : Int;   // one line for each member: name : type;\n   END_STRUCT;\n\nEND_TYPE\n`;
  if (language === "SCL") {
    const head = (word, more = "") => `${word} "${name}"${more}\n{ S7_Optimized_Access := 'TRUE' }\nVERSION : 0.1\n`;
    if (kind === "OB") return `${head("ORGANIZATION_BLOCK")}\nBEGIN\n   // ${event?.says || "one more block that runs every cycle"}\n   ;\nEND_ORGANIZATION_BLOCK\n`;
    const part = section => `   ${section}\n   END_VAR\n`;
    return kind === "FB" ? `${head("FUNCTION_BLOCK")}${part("VAR_INPUT")}${part("VAR_OUTPUT")}${part("VAR")}\nBEGIN\n   ;\nEND_FUNCTION_BLOCK\n`
      : `${head("FUNCTION", " : Void")}${part("VAR_INPUT")}${part("VAR_OUTPUT")}${part("VAR_TEMP")}\nBEGIN\n   ;\nEND_FUNCTION\n`;
  }
  const sections = { OB: ["Input", "Temp", "Constant"], FB: ["Input", "Output", "InOut", "Static", "Temp", "Constant"], FC: ["Input", "Output", "InOut", "Temp", "Constant"] }[kind];
  return `<?xml version="1.0" encoding="utf-8"?>
<Document>
  <Engineering version="V21" />
  <SW.Blocks.${kind} ID="0">
    <AttributeList>
      <Interface><Sections xmlns="http://www.siemens.com/automation/Openness/SW/Interface/v5">
${sections.map(s => `        <Section Name="${s}" />\n`).join("")}${kind === "FC" ? `        <Section Name="Return"><Member Name="Ret_Val" Datatype="Void" /></Section>\n` : ""}      </Sections></Interface>
      <MemoryLayout>Optimized</MemoryLayout>
      <Name>${escaped(name)}</Name>
      <Namespace />
${kind === "OB" ? `      <Number>${event?.number || number}</Number>\n` : ""}      <ProgrammingLanguage>LAD</ProgrammingLanguage>
${kind === "OB" ? `      <SecondaryType>${event?.secondary || "ProgramCycle"}</SecondaryType>\n` : ""}    </AttributeList>
    <ObjectList>
      <SW.Blocks.CompileUnit ID="1" CompositionName="CompileUnits">
        <AttributeList>
          <NetworkSource />
          <ProgrammingLanguage>LAD</ProgrammingLanguage>
        </AttributeList>
      </SW.Blocks.CompileUnit>
    </ObjectList>
  </SW.Blocks.${kind}>
</Document>
`;
}

// why a block cannot have this name; undefined when it can
function refuses(name, blocks) {
  const wanted = (name || "").trim();
  if (!wanted) return "a name";
  if (/[<>:"/\\|?*\x00-\x1f]/.test(wanted) || /^\.|\.$/.test(wanted)) return "no < > : \" / \\ | ? *, and no dot at an end";
  if (/^(con|prn|aux|nul|com\d|lpt\d)$/i.test(wanted)) return "Windows takes no file of this name";
  if (wanted.length > 125) return "at most 125 characters";
  const other = blocks.find(b => b.name.toLowerCase() === wanted.toLowerCase());
  return other && `this name is taken by the ${other.kind} in ${path.basename(other.file)}`;
}

// writes it into the PLC's blocks/ folder and returns the file; never over one that is there
function create(folder, block, taken = []) {
  const there = [...under(folder), ...taken], why = refuses(block.name, there);
  if (why) throw new Error(`"${block.name}": ${why}`);
  const file = block.kind === "UDT" ? path.join(folder, "types", `${block.name}.udt`)
    : path.join(folder, "blocks", `${block.name}.${block.kind === "DB" ? "db" : block.language === "SCL" ? "scl" : "xml"}`);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  let number = 123;  // TIA takes no OB as XML without its number; its own free ones for program cycle OBs start here
  while (there.some(b => b.kind === "OB" && numberOf(b) === number)) number++;
  fs.writeFileSync(file, source({ ...block, number }), { flag: "wx" });
  return file;
}

// where: {plcs: [{name, folder}], folder, plc: of the clicked row, library: {name, path} to make it there, imported(plc) ->
// blocks it has of libraries}; given: {kind: "OB", "FB", "FC"... to skip the first question, of: the FB or type of a DB,
// optimized: of a DB}.
// Asks what the block is before anything else. -> {file, block} or undefined
async function ask(vscode, where, given = {}) {
  const pick = (items, title, placeHolder) => vscode.window.showQuickPick(items, { title, placeHolder });
  let plc = where.plcs.find(p => p.name === where.plc);
  if (where.library) plc = undefined;
  else if (!plc && where.plcs.length) plc = where.plcs.length === 1 ? where.plcs[0] : (await pick(where.plcs.map(p => ({ label: p.name, plc: p })), "New block: in which PLC?"))?.plc;
  if (!plc && !where.library && where.plcs.length) return undefined;
  const folder = where.library?.path || plc?.folder || where.folder, taken = !where.library && where.imported?.(plc?.name) || [], there = [...under(folder), ...taken];
  const title = `New block${where.library ? ` in the library ${where.library.name}` : plc ? ` in ${plc.name}` : ""}`;
  const kind = given.kind || (await pick([
    ...(where.library ? [] : [{ label: "$(play-circle) Organization block (OB)", detail: "Called by the CPU: the main program OB1, startup, a fixed interval. A program needs OB1.", kind: "OB" }]),
    { label: "$(symbol-class) Function block (FB)", detail: "With a memory of its own: each use has a data block. A motor, a valve, a sequence.", kind: "FB" },
    { label: "$(symbol-method) Function (FC)", detail: "Without memory: a calculation, or a part of the program.", kind: "FC" },
    { label: "$(database) Data block (DB)", detail: "Values that stay: of its own, or the memory of one use of an FB (instance DB).", kind: "DB" },
    { label: "$(symbol-structure) PLC data type (UDT)", detail: "A structure with a name, used as the type of variables: a motor's state, a recipe.", kind: "UDT" }], title, "What is it?"))?.kind;
  if (!kind) return undefined;
  let event = EVENTS.find(e => e.name === given.name), name = given.name;
  if (kind === "OB" && !event) {
    const free = EVENTS.filter(e => !there.some(b => b.kind === "OB" && (numberOf(b) === e.number || b.name.toLowerCase() === e.name.toLowerCase())));
    const picked = await pick([...free.map(e => ({ label: `${e.label} (OB${e.number})`, detail: e.says, event: e })),
      { label: "Another program cycle OB", detail: "Runs every cycle, after OB1. TIA numbers it from 123 on." }], title, "When does it run?");
    if (!picked) return undefined;
    event = picked.event;
    name = event?.name;
  }
  let made = given.of;
  if (kind === "DB" && made === undefined) {
    const from = kinds => there.filter(b => b.kind === kinds).sort((a, b) => a.name.localeCompare(b.name)).map(b => ({ label: `$(${ICONS[b.kind]}) ${b.name}`,
      description: b.kind === "FB" ? `instance DB of this FB, ${require("./optimized").of(b.file, b.name) ? "" : "not "}optimized as the FB` : "with the members of this data type", detail: taken.includes(b) ? "imported from a library" : undefined, of: b.name }));
    const picked = await pick([{ label: "$(database) Values of its own", description: "global DB: its members are written in it", of: "" }, ...from("FB"), ...from("UDT")], title, "What does the data block hold?");
    if (!picked) return undefined;
    made = picked.of;
  }
  // an instance DB has the setting of its FB; for the others it is asked
  const owner = kind === "DB" && made && there.find(b => b.kind === "FB" && b.name === made);
  let optimized = owner ? require("./optimized").of(owner.file, owner.name) : given.optimized;
  if (kind === "DB" && optimized === undefined) {
    const picked = await pick([
      { label: "$(database) Optimized", description: "TIA's default", detail: "Members are reached by name: in the program and over OPC UA. S7 (PUT/GET) can't read them.", optimized: true },
      { label: "$(database) Not optimized", description: "with addresses", detail: "Also for S7: an HMI, PUT/GET, %DB1.DBW0 and PEEK. Any S7 client can write it where PUT/GET is enabled.", optimized: false }], title, "How is the data block reached?");
    if (!picked) return undefined;
    optimized = picked.optimized;
  }
  const language = given.language || (kind === "UDT" || kind === "DB") && "SCL" || (await pick([
    { label: "SCL", detail: "Text, written in this editor", language: "SCL" },
    { label: "LAD", detail: "Ladder: an empty block. Its networks are drawn in TIA Portal, then pulled", language: "LAD" }], title, "In which language?"))?.language;
  if (!language) return undefined;
  let proposed = made && there.some(b => b.kind === "FB" && b.name === made) ? `${made}_DB` : undefined;
  for (let n = 2; proposed && refuses(proposed, there); n++) proposed = `${made}_DB_${n}`;
  name ||= await vscode.window.showInputBox({ title: `Name of the new ${kind === "UDT" ? "data type (UDT)" : kind}`, value: proposed || `${{ OB: "Main", FB: "Block", FC: "Function", DB: "Data", UDT: "Type" }[kind]}_${there.length + 1}`, validateInput: t => refuses(t, there) });
  if (!name) return undefined;
  const block = { kind, name: name.trim(), language, event, of: made, optimized };
  return { file: create(folder, block, taken), block };
}

// folders first, then OB, FB, FC, DB
const inOrder = (a, b) => (b.folder - a.folder) || (a.block?.rank ?? 9) - (b.block?.rank ?? 9) || a.name.localeCompare(b.name);

module.exports = { WORDS, isDefault, DEFAULTS, ICONS, inOrder, read, of, about, under, lacksMain, source, refuses, create, ask, EVENTS };
