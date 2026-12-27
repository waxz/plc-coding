"use strict";
// An SCL editor: a textarea over a coloured copy of its text, checked while it is typed.
//   const code = SclEditor(text, { readOnly, lint, changed(text), check: async text => [{line, column, severity, message}] })
//   code.element, code.problems, code.summary; code.goTo(line)
const SclEditor = (() => {
  const TOKEN = /(\/\/[^\n]*|\(\*[\s\S]*?(?:\*\)|$)|\/\*[\s\S]*?(?:\*\/|$))|(\{[^}\n]*\})|('(?:\$.|[^'$\n])*'?)|(#(?:"[^"\n]*"|\w+))|("[^"\n]*"?)|(\b(?:T|TIME|LT|LTIME|D|DATE|TOD|DTL|DT|W?CHAR|W?STRING|[BWDL]?(?:WORD|BYTE)|U?[SDL]?INT|L?REAL|BOOL)#[\w.:#+\-']+|\b\d[\d_]*(?:#[\w_]+|\.\d+)?(?:[eE][+-]?\d+)?)|([A-Za-z_]\w*)/g;
  const CLASS = [null, "co", "at", "st", "lo", "gl", "nu", null];
  const words = text => new Set(text.split(" "));
  const KEYWORDS = words("IF THEN ELSIF ELSE END_IF CASE OF END_CASE FOR TO BY DO END_FOR WHILE END_WHILE REPEAT UNTIL END_REPEAT CONTINUE EXIT RETURN GOTO " +
    "AND OR XOR NOT MOD TRUE FALSE NULL REGION END_REGION BEGIN VERSION TITLE AUTHOR FAMILY NAME CONSTANT RETAIN NON_RETAIN DB_SPECIFIC AT REF_TO " +
    "FUNCTION FUNCTION_BLOCK ORGANIZATION_BLOCK DATA_BLOCK TYPE END_FUNCTION END_FUNCTION_BLOCK END_ORGANIZATION_BLOCK END_DATA_BLOCK END_TYPE " +
    "VAR VAR_INPUT VAR_OUTPUT VAR_IN_OUT VAR_TEMP END_VAR");
  const TYPES = words("BOOL BYTE WORD DWORD LWORD SINT INT DINT LINT USINT UINT UDINT ULINT REAL LREAL CHAR WCHAR STRING WSTRING TIME LTIME DATE TOD LTOD DT LDT DTL " +
    "ARRAY STRUCT END_STRUCT VOID VARIANT TON TOF TP TONR TON_TIME TOF_TIME TP_TIME R_TRIG F_TRIG CTU CTD CTUD TIMER COUNTER");

  // the coloured copy; marks: "line:column" -> severity
  function paint(target, text, marks) {
    const out = document.createDocumentFragment();
    let done = 0, line = 1, start = 0;
    const plain = end => {
      if (end <= done) return;
      const part = text.slice(done, end);
      for (let at = part.indexOf("\n"); at >= 0; at = part.indexOf("\n", at + 1)) { line++; start = done + at + 1; }
      out.append(part);
      done = end;
    };
    for (const match of text.matchAll(TOKEN)) {
      plain(match.index);
      const value = match[0], group = match.findIndex((g, i) => i && g !== undefined);
      const name = value.toUpperCase();
      let kind = CLASS[group] ?? (KEYWORDS.has(name) ? "kw" : TYPES.has(name) ? "ty" : "");
      const mark = marks.get(`${line}:${match.index - start + 1}`);
      if (mark) kind = `${kind} ${mark}`;
      if (kind) out.append(Object.assign(document.createElement("span"), { className: kind, textContent: value }));
      else out.append(value);
      for (let at = value.indexOf("\n"); at >= 0; at = value.indexOf("\n", at + 1)) { line++; start = match.index + at + 1; }
      done = match.index + value.length;
    }
    plain(text.length);
    out.append("\n ");  // room for the last line under the textarea's scrollbar
    target.replaceChildren(out);
  }

  return function (source, { readOnly, lint, changed, check }) {
    const make = (tag, className = "") => Object.assign(document.createElement(tag), { className });
    const element = make("div", "code"), lines = make("pre", "lines"), sheet = make("div", "sheet"), copy = make("pre", "paint");
    const text = Object.assign(make("textarea"), { spellcheck: false, wrap: "off", readOnly, value: source });
    const problems = make("div", "problems"), summary = make("small", "summary");
    sheet.append(copy, text);
    element.append(lines, sheet);
    let found = [], timer, asked = 0;

    const scroll = () => { lines.scrollTop = copy.scrollTop = text.scrollTop; copy.scrollLeft = text.scrollLeft; };
    function draw() {
      const marks = new Map(found.map(d => [`${d.line}:${d.column}`, d.severity])), worst = new Map();
      for (const d of found) if (worst.get(d.line) !== "error") worst.set(d.line, d.severity);
      paint(copy, text.value, marks);
      lines.replaceChildren(...text.value.split("\n").flatMap((_, i) =>
        [Object.assign(make("span", worst.get(i + 1) ?? ""), { textContent: i + 1 }), "\n"]), "\n");
      scroll();
    }
    function goTo(line) {
      const all = text.value.split("\n");
      const begin = all.slice(0, line - 1).join("\n").length + (line > 1);
      text.focus();
      text.setSelectionRange(begin, begin + (all[line - 1] ?? "").length);
      text.scrollTop = Math.max(0, (line - 6) * 19);
      scroll();
    }
    async function inspect() {
      if (!lint) return;
      const mine = ++asked;
      let answer;
      try { answer = await check(text.value); } catch { summary.textContent = "live check not available"; return; }
      if (mine !== asked) return;  // the text has moved on
      found = answer;
      const errors = found.filter(d => d.severity === "error").length, warnings = found.length - errors;
      summary.textContent = found.length ? `Live check: ${errors} error${errors === 1 ? "" : "s"}, ${warnings} warning${warnings === 1 ? "" : "s"}` : "Live check: no problems found (TIA has the last word)";
      problems.replaceChildren(...found.map(d => {
        const row = make("div", d.severity);
        row.append(Object.assign(make("b"), { textContent: `Row ${d.line}` }), ` ${d.message}`);
        row.onclick = () => goTo(d.line);
        return row;
      }));
      draw();
    }
    text.oninput = () => {
      found = [];  // old positions are wrong now
      draw(); changed(text.value);
      clearTimeout(timer);
      timer = setTimeout(inspect, 350);
    };
    text.onscroll = scroll;
    text.onkeydown = e => {
      if (e.key === "Tab" && !readOnly) { e.preventDefault(); text.setRangeText("   ", text.selectionStart, text.selectionEnd, "end"); text.oninput(); }
    };
    draw(); inspect();
    return { element, problems, summary, text, goTo };
  };
})();
