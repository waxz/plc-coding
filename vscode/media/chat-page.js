"use strict";
// The chat's page. The extension (chat.js) holds the conversation; this draws it. Text from the model is put in as
// text, never as HTML.
(() => {
  const host = acquireVsCodeApi();
  const $ = id => document.getElementById(id);
  const el = (tag, props = {}, ...children) => {
    const e = Object.assign(document.createElement(tag), props);
    e.append(...children.filter(c => c !== undefined && c !== ""));
    return e;
  };
  // small line icons, drawn here: the editor's own icon font is not given to a page
  const SHAPES = { send: "M8 13V3M3.5 7.5 8 3l4.5 4.5", stop: "M4.5 4.5h7v7h-7z", attach: "M11.5 6.5 7 11a1.8 1.8 0 0 1-2.6-2.6l5-5a2.7 2.7 0 0 1 3.9 3.9l-5.2 5.2a4 4 0 0 1-5.6-5.6L7 2.4",
    file: "M4 2h5l3 3v9H4zM9 2v3h3", close: "m4.5 4.5 7 7m0-7-7 7", plus: "M8 3.5v9M3.5 8h9", down: "M8 3v10m-4.5-4.5L8 13l4.5-4.5", more: "m4.5 6.5 3.5 3.5 3.5-3.5", fold: "m6.5 4.5 3.5 3.5-3.5 3.5",
    copy: "M6 5.5h7V14H6zM3.5 11V2.5H10", ok: "m3.5 8.5 3 3 6-7", failed: "m4.5 4.5 7 7m0-7-7 7", bad: "M8 3v6.5M8 12v.5", stopped: "M4 8h8", run: "M8 2.5A5.5 5.5 0 1 1 2.5 8",
    chat: "M2 3h12v8.5H7.5L4.5 14v-2.5H2z", back: "M13 8H3m4.5-4.5L3 8l4.5 4.5", none: "" };
  const icon = name => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    svg.setAttribute("viewBox", "0 0 16 16"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("class", `icon ${name}`);
    path.setAttribute("d", SHAPES[name]);
    svg.append(path);
    return svg;
  };
  const copier = text => el("button", { type: "button", className: "copier", title: "Copy", ariaLabel: "Copy", onclick: event => {
    host.postMessage({ copy: text });
    const button = event.currentTarget;
    button.replaceChildren(icon("ok")); setTimeout(() => button.replaceChildren(icon("copy")), 1200);
  } }, icon("copy"));
  const items = new Map(), drawn = new Map();
  let state = { setup: "checking" };

  // ---- the Markdown a model writes: code, lists, tables, headings, bold, and places in files as links ----
  const PLACE = /(?:[\w.\-]+\/)*[\w.\- ]*[\w\-]\.(?:scl|udt|db|xml|txt|awl|md|json)(?::\d+)?/i;
  const place = text => { const [, file, line] = /^(.*?)(?::(\d+))?$/.exec(text); return el("a", { textContent: text, tabIndex: 0, onclick: () => host.postMessage({ open: { file, line: Number(line) || 1 } }) }); };
  const PARTS = new RegExp("(`[^`\\n]+`)|(\\*\\*[^*\\n]+\\*\\*)|((?:[\\w.\\-]+\\/)*[\\w\\-.]*[\\w\\-]\\.(?:scl|udt|db|xml|txt|awl)(?::\\d+)?\\b)", "gi");
  function inline(text) {
    const out = [];
    let from = 0;
    for (const m of text.matchAll(PARTS)) {
      out.push(text.slice(from, m.index));
      if (m[1]) { const code = m[1].slice(1, -1); out.push(new RegExp(`^${PLACE.source}$`, "i").test(code) && !code.includes("*") ? el("code", {}, place(code)) : el("code", { textContent: code })); }
      else if (m[2]) out.push(el("strong", {}, ...inline(m[2].slice(2, -2))));
      else out.push(place(m[3]));
      from = m.index + m[0].length;
    }
    return [...out, text.slice(from)].filter(x => x !== "");
  }
  const cells = line => line.trim().replace(/^\||\|$/g, "").split("|").map(c => c.trim());
  function markdown(text) {
    const lines = text.split("\n"), out = [];
    for (let n = 0; n < lines.length;) {
      const line = lines[n];
      if (/^\s*```/.test(line)) {
        const code = [];
        for (n++; n < lines.length && !/^\s*```/.test(lines[n]); n++) code.push(lines[n]);
        n++;
        out.push(el("div", { className: "code" }, el("pre", {}, el("code", { textContent: code.join("\n") })), copier(code.join("\n"))));
      } else if (/^\s*([-*]|\d+[.)])\s+/.test(line)) {
        const list = el(/^\s*\d/.test(line) ? "ol" : "ul");
        for (; n < lines.length && /^\s*([-*]|\d+[.)])\s+/.test(lines[n]); n++) list.append(el("li", {}, ...inline(lines[n].replace(/^\s*([-*]|\d+[.)])\s+/, ""))));
        out.push(list);
      } else if (line.includes("|") && /^[\s|:-]+$/.test(lines[n + 1] || "") && (lines[n + 1] || "").includes("-")) {
        const table = el("table", {}, el("tr", {}, ...cells(line).map(c => el("th", {}, ...inline(c)))));
        for (n += 2; n < lines.length && lines[n].includes("|"); n++) table.append(el("tr", {}, ...cells(lines[n]).map(c => el("td", {}, ...inline(c)))));
        out.push(table);
      } else if (/^#{1,6}\s/.test(line)) { out.push(el("h3", {}, ...inline(line.replace(/^#+\s*/, "")))); n++; }
      else if (!line.trim()) n++;
      else {
        const paragraph = [line];
        for (n++; n < lines.length && lines[n].trim() && !/^\s*(```|[-*]\s|\d+[.)]\s|#{1,6}\s)/.test(lines[n]) && !lines[n].includes("|"); n++) paragraph.push(lines[n]);
        out.push(el("p", {}, ...inline(paragraph.join(" "))));
      }
    }
    return out;
  }

  // ---- the items ----
  const changes = (sign, text) => (text ? text.replace(/\n$/, "").split("\n") : []).map(line => el("div", { className: sign === "+" ? "plus" : "minus", textContent: `${sign} ${line}` }));
  // what a tool does, in words: while it runs, and after
  const DOES = { check_program: ["Checking the program", "Checked the program"], compile_in_tia: ["Compiling in TIA Portal", "Compiled in TIA Portal"], edit_file: ["Editing", "Edited"],
    write_file: ["Writing", "Wrote"], list_files: ["Listing the files", "Listed the files"], profile_program: ["Measuring the cycle", "Measured the cycle"], project_status: ["Looking at the project", "Looked at the project"],
    read_file: ["Reading", "Read"], read_values: ["Reading values", "Read values"], run_tests: ["Running the tests", "Ran the tests"], search_files: ["Searching for", "Searched for"], show_in_editor: ["Opening", "Opened"],
    simulation: ["Simulation", "Simulation"], verify: ["Verifying the program", "Verified the program"], write_simulation_value: ["Setting a value in the simulation", "Set a value in the simulation"],
    Read: ["Reading", "Read"], Glob: ["Looking for files", "Looked for files"], Grep: ["Searching for", "Searched for"], Edit: ["Editing", "Edited"], Write: ["Writing", "Wrote"] };
  const HOW = { failed: "found problems", bad: "did not work", stopped: "stopped" };
  const last = file => String(file).split(/[\\/]/).pop();
  const draw = {
    user: i => el("div", { className: "user" }, el("div", { className: "said", textContent: i.text }),
      i.refs?.length ? el("div", { className: "used" }, ...i.refs.map(r => el("span", { className: "chip", title: r }, icon("file"), last(r)))) : ""),
    text: i => el("div", { className: "text" }, ...markdown(i.text)),
    note: i => el("div", { className: `note${i.bad ? " bad" : ""}` }, i.bad ? icon("bad") : "", el("div", {}, i.text, i.button ? el("div", {}, el("button", { type: "button", textContent: i.button.label, onclick: () => host.postMessage({ [i.button.command]: true }) })) : "")),
    tool: i => {
      const file = i.input?.file_path || i.input?.file, about = file ? last(file) : (i.name === "search_files" && i.input?.text) || i.input?.pattern || i.input?.action || i.input?.names?.join(", ") || i.input?.name || "";
      const box = el("details", { className: `tool ${i.state}`, open: !!drawn.get(i.id)?.open },
        el("summary", { title: file || "" }, icon(i.state), el("b", { textContent: DOES[i.name]?.[i.state === "run" ? 0 : 1] || i.name.replace(/_/g, " ") }), el("span", { textContent: about }), HOW[i.state] ? el("em", { textContent: HOW[i.state] }) : "", icon("fold")));
      if (i.result) box.append(el("pre", { textContent: i.result }));
      return box;
    },
    ask: i => {
      const what = { Edit: "Change", Write: i.before === undefined ? "Create" : "Replace" }[i.tool];
      const title = what ? el("div", { className: "title" }, icon("file"), el("span", {}, el("strong", { textContent: `${what} ` }), place(i.file))) : el("div", { className: "title" }, el("strong", { textContent: `Allow ${i.tool}?` }));
      const body = i.input ? el("pre", { textContent: JSON.stringify(i.input, null, 1) }) : el("pre", { className: "diff" }, ...changes("-", i.before), ...changes("+", i.after));
      const pick = (choice, label, className = "") => el("button", { type: "button", className, textContent: label, onclick: () => host.postMessage({ answer: { id: i.id, choice } }) });
      const said = { yes: "Allowed", all: "Allowed, and later changes in this chat", no: "Declined", gone: "Withdrawn" }[i.choice];
      if (!i.open) return el("details", { className: "ask done", open: !!drawn.get(i.id)?.matches("details[open]") }, el("summary", {}, icon(["yes", "all"].includes(i.choice) ? "ok" : "stopped"), title, el("em", { textContent: said }), icon("fold")), body);
      return el("div", { className: "ask" }, title, body, el("div", { className: "choices" }, pick("yes", "Allow", "primary"), i.rest ? pick("all", "Allow all in this chat") : "", pick("no", "Decline")));
    } };
  const atEnd = () => $("log").scrollHeight - $("log").scrollTop - $("log").clientHeight < 60;
  function show(item) {
    const follow = atEnd();
    items.set(item.id, item);
    const made = draw[item.kind](item), old = drawn.get(item.id);
    if (old) old.replaceWith(made); else { document.querySelector(".welcome")?.remove(); $("log").append(made); $("ideas").hidden = true; }
    drawn.set(item.id, made);
    if (follow || item.kind === "user" || item.open) $("log").scrollTop = $("log").scrollHeight;
  }

  // ---- around them ----
  let attach = true, before = [], back = 0;
  const send = text => {
    if (state.busy || !text.trim()) return;
    if (state.setup !== "ready") return state.setup === "choose" ? choose() : host.postMessage({ check: true });  // the text stays
    host.postMessage({ send: text, attach: attach && !$("context").hidden });
    before.push(text); back = 0;
    $("text").value = ""; $("send").disabled = true;
  };
  const IDEAS = ["Verify the program and explain what fails", "Explain what the open file does", "Write a test script for the open block", "Where does the cycle time go?"];
  function welcome() {
    const button = (label, message, className) => el("button", { type: "button", textContent: label, className: className || "", onclick: () => host.postMessage(message) });
    const link = (label, message) => el("a", { textContent: label, tabIndex: 0, onclick: () => host.postMessage(message) });
    const other = el("a", { textContent: "Use another AI", tabIndex: 0, onclick: () => choose() });
    const [title, text, ...more] = {
      choose: ["Ask about this PLC program", "Checks, tests and simulates the program with you, and asks before each change to a file. It can't save to TIA Portal or load a PLC.",
        el("button", { type: "button", className: "primary", textContent: ai.providers.length || ai.claude === "ready" ? "Choose a model…" : "Set up an AI…", onclick: () => choose() }), el("p", { className: "small", textContent: "Your own API key, a model on your computer, Claude Code or Kilo Code. What you ask and the files it reads go to the one you choose." }),
        link("Connect another AI program over MCP", { connect: true })],
      missing: ["Claude Code is needed", "The chat runs Claude Code with your own account. Install its extension, or set tiaScl.claudePath.",
        button("Find the Extension", { install: true }, "primary"), link("Check again", { check: true }), other],
      login: ["Log in to Claude", "The chat uses your own account. The login opens in a terminal and your browser. If the terminal asks for a code, open its link, log in, and paste the code there.",
        button("Log In", { login: true }, "primary"), link("Check again", { check: true }), other],
    }[state.setup] || ["Ask about this PLC program", "Checks, tests and simulates the program with you, and asks before each change to a file. It can't save to TIA Portal or load a PLC."];
    $("log").replaceChildren(el("div", { className: "welcome" }, icon("chat"), el("h2", { textContent: title }), el("p", { textContent: text }), ...more));
  }
  function showSend() {
    $("send").replaceChildren(icon(state.busy ? "stop" : "send"));
    $("send").title = $("send").ariaLabel = state.busy ? "Stop" : "Send (Enter; Shift+Enter for a new line)";
    $("send").disabled = !state.busy && !$("text").value.trim();
  }
  function showState() {
    const ready = state.setup === "ready";
    $("who").replaceChildren(state.who || (state.setup === "checking" ? "" : "Choose a model"), icon("more"));
    $("busy").hidden = !state.busy;
    $("busy").querySelector("span").textContent = state.doing || "";
    if (!ready && state.setup !== "checking" && items.size && !document.querySelector(".again")) {  // the login ran out in the middle
      $("log").append(el("div", { className: "note bad again" }, icon("bad"), el("div", {}, state.setup === "login" ? "You are logged out. " : state.setup === "missing" ? "Claude Code was not found. " : "No AI is chosen. ",
        el("div", {}, el("button", { type: "button", textContent: state.setup === "login" ? "Log In" : "Choose an AI…", onclick: () => state.setup === "login" ? host.postMessage({ login: true }) : choose() })))));
    } else if (ready) document.querySelector(".again")?.remove();
    if (!items.size) welcome();
    showIdeas();
    showSend();
  }
  function showIdeas() {
    $("ideas").hidden = state.setup !== "ready" || !!items.size;
    if (!$("ideas").childElementCount) $("ideas").append(el("small", { textContent: "Suggested" }), ...IDEAS.map(text => el("button", { type: "button", textContent: text, onclick: () => send(text) })));
  }
  function showContext() {
    const file = $("context").dataset.file || "";
    $("context").hidden = !file;
    $("context").className = `chip${attach ? "" : " off"}`;
    $("context").ariaPressed = String(attach);
    $("context").title = attach ? `The assistant is told that ${file} is open. Click to leave it out.` : `Tell the assistant that ${file} is open`;
    $("context").replaceChildren(icon("file"), el("span", { textContent: last(file) }), icon(attach ? "close" : "plus"));
  }

  // ---- which AI: the list of models over the message box, and the settings page in place of the chat ----
  const ai = { providers: [], lists: {}, now: {}, claude: "checking", kilo: false };
  const press = (label, run, className = "") => el("button", { type: "button", className, textContent: label, onclick: run });
  const link = (label, run, title = "") => el("a", { textContent: label, title, tabIndex: 0, role: "button", onclick: run });
  let only, at = 0;  // only: the address of one provider, when its models are asked for
  const sources = () => [...ai.providers.map(p => ({ from: p.url, name: p.name })), ...(ai.claude === "ready" ? [{ from: "claude", name: "Claude Code" }] : [])];
  function choose(from) {
    if (!from && !ai.providers.length && ai.claude !== "ready" && ai.now.from !== "claude") return openSettings(true);
    only = from;
    $("settings").hidden = true;
    document.body.classList.remove("setting");
    host.postMessage({ settings: true });
    const find = el("input", { id: "find", type: "text", placeholder: from ? `Models of ${sources().find(s => s.from === from)?.name}` : "Search models", ariaLabel: "Search models", autocomplete: "off", spellcheck: false });
    find.oninput = () => { at = 0; drawMenu(); };
    find.onkeydown = event => {
      if (event.isComposing) return;
      const rows = [...$("menu").querySelectorAll(".row")];
      if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); at = (at + (event.key === "ArrowDown" ? 1 : -1) + rows.length) % (rows.length || 1); mark(true); }
      else if (event.key === "Enter") { event.preventDefault(); rows[at]?.click(); }
      else if (event.key === "Escape") { event.stopPropagation(); closeMenu(); $("text").focus(); }
    };
    $("menu").replaceChildren(find, el("div", { id: "models", role: "listbox" }), el("div", { className: "foot" },
      press("AI settings…", () => openSettings(true)), from ? press("All models", () => choose()) : ""));
    $("menu").hidden = false;
    at = -1;
    drawMenu();
    find.focus();
  }
  function closeMenu() { $("menu").hidden = true; }
  function mark(scroll) {
    [...$("menu").querySelectorAll(".row")].forEach((row, n) => { row.classList.toggle("at", n === at); if (n === at && scroll) row.scrollIntoView({ block: "nearest" }); });
  }
  function drawMenu() {
    const asked = $("find").value.trim(), words = asked.toLowerCase().split(/\s+/), box = $("models"), top = box.scrollTop;
    const row = (from, model, label, about) => {
      const now = ai.now.from === from && ai.now.model === model;
      return el("div", { className: `row${now ? " now" : ""}`, role: "option", ariaSelected: String(now), title: about || label, onclick: () => { host.postMessage({ use: { from, model } }); closeMenu(); $("text").focus(); } },
        icon(now ? "ok" : "none"), el("span", { textContent: label }), about ? el("small", { textContent: about }) : "");
    };
    const groups = sources().filter(s => !only || s.from === only).map(({ from, name }) => {
      const said = ai.lists[from] || { loading: true }, all = said.list || [];
      const found = all.filter(m => words.every(w => `${name} ${m.label} ${m.model} ${m.description || ""}`.toLowerCase().includes(w)));
      const typed = asked && !/\s/.test(asked) && !said.loading && !all.some(m => m.model === asked) && (!all.length || !found.length);  // some servers give no list, or not all of it
      const how = said.loading && !all.length ? el("p", { textContent: "Getting the list of models…" })
        : said.error || !all.length ? el("p", { className: said.error ? "wrong" : "" }, said.refused ? "The key was refused. " : said.error ? `No list of models: ${said.error}. ` : "It has no model yet. ",
          said.refused ? link("Change it", () => openSettings(from)) : link("Try again", () => host.postMessage({ models: from })), all.length || said.refused ? "" : " Or type the model's name above.") : "";
      if (asked && !found.length && !typed) return "";
      return el("div", { className: "group", role: "group", ariaLabel: name }, el("h4", { textContent: name }), asked && all.length ? "" : how, ...found.map(m => row(from, m.model, m.label, m.description)),
        typed ? row(from, asked, `Use “${asked}”`, "not in its list") : "");
    });
    box.replaceChildren(...groups.filter(Boolean));
    if (!box.childElementCount) box.append(el("p", { textContent: asked ? "No model of that name." : "Looking for your AIs…" }));
    if (at < 0) { const now = [...box.querySelectorAll(".row")].findIndex(r => r.classList.contains("now")); if (now >= 0) { at = now; mark(true); } } else { box.scrollTop = top; mark(); }
  }
  document.addEventListener("mousedown", event => { if (!$("menu").hidden && !$("menu").contains(event.target) && !$("who").contains(event.target)) closeMenu(); });

  // The settings are drawn anew when something changes; what is being typed lives in `fields` and stays.
  const fields = new Map(), told = new Map(), working = new Set();
  let opened, leaving;  // the card that is open; the provider whose removal waits for a second click
  const field = (name, props) => { if (!fields.has(name)) fields.set(name, el("input", { autocomplete: "off", spellcheck: false, ...props })); return fields.get(name); };
  const hostOf = url => { try { return new URL(url).host; } catch { return "that address"; } };
  function openSettings(what) {
    closeMenu();
    opened = typeof what === "string" ? what : undefined;
    leaving = undefined;
    $("settings").hidden = false;
    document.body.classList.add("setting");
    host.postMessage({ settings: true });
    drawSettings();
    (opened ? fields.get(`key ${opened}`) : $("settings").querySelector("button"))?.focus();
  }
  function closeSettings() {
    for (const input of fields.values()) input.value = "";  // no key is left lying in the page
    fields.clear(); told.clear();
    $("settings").hidden = true;
    document.body.classList.remove("setting");
    $("text").focus();
  }
  function savedOne({ form, url, error, unsafe }) {
    working.delete(form);
    told.set(form, { error, unsafe });
    if (url) {
      for (const name of [`key ${form}`, `url ${form}`]) fields.delete(name);
      told.delete(form);
      told.set(url, { good: "Saved." });
      opened = url;
    }
    drawSettings();
    if (!url) fields.get(`key ${form}`)?.focus();
  }
  // the fields for a key, of a new provider (form: its id) or of one that is there (form: its address)
  function form(name, p, label) {
    const said = told.get(name) || {}, custom = p.id === "custom", fresh = !p.key && name === p.id;
    const url = custom && fresh ? field(`url ${name}`, { type: "text", placeholder: "https://ai.example.com/v1", ariaLabel: "Address of the API" }) : undefined;
    const key = p.local ? undefined : field(`key ${name}`, { type: "password", placeholder: p.key ? "Paste a new key to replace it" : custom ? "API key, if it wants one" : "Paste your API key", ariaLabel: `API key for ${p.name}` });
    const save = unsafe => {
      if (working.has(name)) return;
      working.add(name); told.delete(name);
      host.postMessage({ save: { form: name, id: p.id, url: url ? url.value : p.url, key: key?.value || "", unsafe } });
      drawSettings();
    };
    const busy = working.has(name);
    return el("form", { className: "fields", onsubmit: event => { event.preventDefault(); save(false); } }, url, key,
      key ? el("small", { textContent: `Kept in the editor's secret storage and sent only to ${custom && fresh ? "that address" : hostOf(p.url)}.` }) : el("small", { textContent: `Looks for it at ${hostOf(p.url)}, on the computer the extension runs on.` }),
      said.error ? el("p", { className: "wrong", role: "alert", textContent: said.error }) : "",
      said.good ? el("p", { className: "good", role: "status" }, icon("ok"), said.good) : "",
      said.unsafe ? el("p", { className: "wrong", role: "alert" }, said.unsafe, press("Use It Anyway", () => save(true))) : "",
      el("div", { className: "buttons" }, el("button", { type: "submit", className: fresh ? "primary" : "", disabled: busy, textContent: busy ? "Checking…" : label }), fresh ? press("Cancel", () => { fields.delete(`key ${name}`); fields.delete(`url ${name}`); told.delete(name); opened = undefined; drawSettings(); }) : ""));
  }
  const card = (name, title, how, className, ...body) => {
    const box = el("details", { className: "card", open: opened === name }, el("summary", {}, icon("fold"), el("strong", { textContent: title }), el("em", { className, textContent: how })), el("div", { className: "body" }, ...body));
    box.querySelector("summary").onclick = event => { event.preventDefault(); opened = opened === name ? undefined : name; leaving = undefined; drawSettings(); };
    return box;
  };
  function drawSettings() {
    const focus = document.activeElement, top = $("settings").scrollTop;
    const mine = ai.providers.map(p => {
      const said = ai.lists[p.url] || {}, count = said.list?.length || 0, now = ai.now.from === p.url;
      const how = now ? `In use · ${ai.now.model}` : said.loading && !count ? "Checking…" : said.refused ? "Key refused" : said.error ? "No list of models" : count ? `${count} model${count === 1 ? "" : "s"}` : said.list ? "No model yet" : "";
      return card(p.url, p.name, how, said.refused || (said.error && !now) ? "wrong" : now ? "good" : "", el("small", { textContent: p.url }),
        said.error ? el("p", { className: "wrong", textContent: said.error }) : "",
        el("div", { className: "buttons" }, press("Choose a Model…", () => { closeSettings(); choose(p.url); }, "primary"), press("Check Again", () => host.postMessage({ models: p.url }))),
        p.local ? "" : form(p.url, p, p.key ? "Replace the Key" : "Save the Key"),
        leaving === p.url ? el("div", { className: "sure" }, `Remove ${p.name}${p.key ? " and its key" : ""}?`, press("Remove", () => { opened = leaving = undefined; host.postMessage({ remove: p.url }); }), press("Keep", () => { leaving = undefined; drawSettings(); }))
          : link("Remove", () => { leaving = p.url; drawSettings(); }));
    });
    const row = (p, about) => {
      if (opened === p.id) return el("div", { className: "card new" }, el("strong", { textContent: p.name }), form(p.id, p, "Add"));
      return el("button", { type: "button", className: "offer", onclick: () => { opened = p.id; drawSettings(); (fields.get(`url ${p.id}`) || fields.get(`key ${p.id}`))?.focus(); } }, icon("plus"), el("span", { textContent: p.name }), about ? el("small", { textContent: about }) : "");
    };
    const free = (state.providers || []).filter(p => p.id === "custom" || !ai.providers.some(q => q.url === p.url));
    const claude = { checking: ["Checking…", ""], missing: ["Not installed", "Install its extension, or set tiaScl.claudePath.", press("Find the Extension", () => host.postMessage({ install: true }), "primary")],
      login: ["Not logged in", "The login opens in a terminal and your browser. If the terminal asks for a code, open its link, log in, and paste the code there.", press("Log In", () => host.postMessage({ login: true }), "primary")],
      ready: [ai.now.from === "claude" ? `In use${ai.now.model ? ` · ${ai.now.model}` : ""}` : "Logged in", "Runs with your own Claude account.", press("Choose a Model…", () => { closeSettings(); choose("claude"); }, "primary")] }[ai.claude];
    $("settings").replaceChildren(
      el("header", {}, el("button", { type: "button", className: "plain", title: "Back to the chat", ariaLabel: "Back to the chat", onclick: closeSettings }, icon("back")), el("h2", { textContent: "AI settings" })),
      mine.length ? el("h3", { textContent: "Your providers" }) : "", ...mine,
      el("h3", { textContent: mine.length ? "Add another" : "Add a provider" }), mine.length ? "" : el("p", { textContent: "Add as many as you like. You switch between all their models at the bottom left of the chat." }),
      ...free.map(p => row(p, p.about || (p.local ? "on your own computer" : ""))),
      el("h3", { textContent: "Other programs" }),
      card("claude", "Claude Code", claude[0], ai.claude === "ready" && ai.now.from === "claude" ? "good" : "", el("p", { textContent: claude[1] }), el("div", { className: "buttons" }, claude[2] || "", press("Check Again", () => host.postMessage({ settings: true })))),
      card("kilo", "Kilo Code", ai.kilo ? "In use" : "", ai.kilo ? "good" : "", el("p", { textContent: "An open-source chat by another publisher, in its own side bar with its own providers. Setting it up installs it, after asking, and writes our limits into the project's .kilo folder." }),
        el("div", { className: "buttons" }, press(ai.kilo ? "Open It" : "Set It Up", () => host.postMessage({ kilo: true })))),
      el("p", {}, link("Copy the MCP configuration", () => host.postMessage({ connect: true })), " to use the tools from any other AI program."));
    $("settings").scrollTop = top;
    if (focus?.isConnected && focus !== document.activeElement) focus.focus();
  }
  $("add").append(icon("attach"), "Add Context…");
  $("down").append(icon("down"));
  $("down").onclick = () => { $("log").scrollTop = $("log").scrollHeight; };
  $("log").onscroll = () => { $("down").hidden = atEnd(); };
  $("context").onclick = () => { attach = !attach; showContext(); };
  $("ask").onsubmit = event => { event.preventDefault(); if (state.busy) host.postMessage({ stop: true }); else send($("text").value); };
  $("ask").onclick = event => { if (["ask", "bar", "refs"].includes(event.target.id)) $("text").focus(); };
  $("text").oninput = () => { back = 0; showSend(); };
  $("text").onkeydown = event => {
    if (event.isComposing) return;
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); send($("text").value); }
    else if ((event.key === "ArrowUp" && (back || !$("text").value) && back < before.length) || (event.key === "ArrowDown" && back)) {  // what was asked before
      event.preventDefault();
      back += event.key === "ArrowUp" ? 1 : -1;
      $("text").value = back ? before[before.length - back] : "";
      showSend();
    }
  };
  window.onkeydown = event => { if (event.key === "Escape" && !$("settings").hidden) closeSettings(); else if (event.key === "Enter" && event.target.tagName === "A") event.target.click(); };
  $("who").onclick = () => $("menu").hidden ? choose() : closeMenu();
  $("add").onclick = () => host.postMessage({ add: true });
  let pending = new Set();
  window.addEventListener("message", ({ data }) => {
    if (data.providers || data.lists) {
      for (const name of ["providers", "claude", "kilo", "now", "lists"]) if (data[name] !== undefined) ai[name] = data[name];
      if (!$("settings").hidden) drawSettings();
      if (!$("menu").hidden) drawMenu();
      if (!items.size && data.providers) welcome();
    }
    if (data.saved) savedOne(data.saved);
    if (data.settings) openSettings(data.settings);
    if (data.menu) choose();
    if (data.state) { state = data.state; showState(); }
    if (data.all) { items.clear(); drawn.clear(); $("log").replaceChildren(); data.all.forEach(show); if (!data.all.length) { welcome(); showIdeas(); } before = data.all.filter(i => i.kind === "user").map(i => i.text); }
    if (data.item) show(data.item);
    if (data.more) {  // drawn once per frame, however fast it comes
      const item = items.get(data.more.id);
      if (item) { item.text += data.more.text; if (!pending.size) requestAnimationFrame(() => { pending.forEach(show); pending = new Set(); }); pending.add(item); }
    }
    if (data.files) {
      $("files").hidden = !data.files.length;
      $("files").replaceChildren(...data.files.map(file => el("button", { type: "button", className: "chip", title: `Leave out ${file}`, onclick: () => host.postMessage({ drop: file }) }, icon("file"), el("span", { textContent: last(file) }), icon("close"))));
    }
    if (data.context !== undefined) { $("context").dataset.file = data.context; showContext(); }
  });
  host.postMessage({ ready: true });
})();
