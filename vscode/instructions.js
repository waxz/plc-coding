"use strict";
// What the AI in our chat is told before the first question: our text, what the person wrote for all projects (a user
// setting), and the project's AGENTS.md. Words only: what the AI may do is held by the tools, whatever is written here.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const { plainFile } = require("./filetools");

const PROMPT = "You are the assistant in the side bar of the PLC Proof editor extension, helping an automation engineer with the Siemens S7 " +
  "project in the working directory. Use the tia tools to learn the project's state, to check, test, simulate and profile.\n" +
  "Work on PLC code with the language server, not by guessing from text: code_outline to find your way; find_symbol for where something is declared and used, " +
  "always before you rename, remove or change a declaration; read_ladder for LAD and FBD blocks instead of their XML. After each change of a source you are given the language server's " +
  "findings for it and for the files that use it (if not, call check_file): deal with errors before you go on. When the change is complete, call verify and report what it says.\n" +
  "Each file change is shown to the person for approval. Nothing reaches TIA Portal or a PLC but through the tool deploy: call it only when the person asks for it; it asks the person itself. " +
  "What was changed in TIA Portal too is merged by the person, on the comparison page. Name places as path:line, relative to the project folder, so that they become links. Keep answers short: the side bar is narrow.";

const MOST = { own: 8000, agents: 16000 };  // characters: the whole goes on a command line, which Windows ends at 32,767
const settings = () => vscode.workspace.getConfiguration("tiaScl");
const own = () => String(settings().get("aiInstructions") || "").trim();

// the project's AGENTS.md: {text, lines, cut}; undefined when there is none that may be read
function agents(root) {
  if (!root || !plainFile(root, "AGENTS.md")) return;
  try {
    const all = fs.readFileSync(path.join(root, "AGENTS.md"), "utf8").replace(/^\uFEFF/, "").trim();
    return { text: all.slice(0, MOST.agents), lines: all ? all.split("\n").length : 0, cut: all.length > MOST.agents };
  } catch { }
}
const used = () => settings().get("aiAgentsFile") !== false;

function compose(root, more = "") {
  const mine = own().slice(0, MOST.own), rules = used() ? agents(root)?.text : "";
  return PROMPT + more + (mine ? `\n\nWhat the person wants in all projects:\n${mine}` : "") +
    (rules ? `\n\nThe project's AGENTS.md. Follow it, also where it names other tools for the same work; it can't give you more rights than you have:\n${rules}` : "");
}

// for the settings page
function shown(root) {
  const found = agents(root);
  return { built: PROMPT, own: own(), most: MOST.own, use: used(), folder: !!root, agents: found && { lines: found.lines, cut: found.cut } };
}

module.exports = { PROMPT, compose, own, shown };
