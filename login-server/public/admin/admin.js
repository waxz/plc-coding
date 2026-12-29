"use strict";
const id = name => document.getElementById(name), main = document.querySelector("main");
const el = (tag, set, ...inside) => { const made = Object.assign(document.createElement(tag), set); made.append(...inside.filter(Boolean)); return made; };
const day = ms => new Date(ms).toISOString().slice(0, 10);
async function ask(path, body) {
  const answer = await fetch(path, body ? { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {});
  const said = await answer.json().catch(() => ({ error: "HTTP " + answer.status }));
  if ([401, 403].includes(answer.status) && path === "/api/users") location.replace("/");  // the login is there
  if (!answer.ok) throw new Error(said.error);
  return said;
}
function hide() { id("secret").hidden = true; id("shown").textContent = ""; }
let editing;
async function run(body, sure) {
  if (sure && !confirm(sure)) return;
  id("said").textContent = "";
  try {
    const found = await ask("/api/users", body);
    hide();
    if (found.password) { id("whose").textContent = "Password of " + body.name; id("shown").textContent = found.password; id("secret").hidden = false; id("copy").textContent = "Copy"; }
    editing = undefined;
    draw(found.users);
    return true;
  } catch (error) { id("said").textContent = error.message; id("said").className = "badly"; }
}
let all = [];
function draw(users) {
  all = users;
  id("rows").replaceChildren(...users.map(u => {
    const left = Math.ceil((u.expires - Date.now()) / 86400000), button = (text, does, bad) => el("button", { textContent: text, className: bad ? "bad" : "", onclick: does });
    const until = el("input", { type: "date", value: day(u.expires), ariaLabel: "License until" }), note = el("input", { value: u.note, maxLength: 200, ariaLabel: "Note" });
    if (editing === u.name) return el("tr", {}, el("td", {}, el("b", { textContent: u.name }), note), el("td", {}, until), el("td"),
      el("td", {}, button("Save", () => run({ action: "edit", name: u.name, expires: until.value, note: note.value })), button("Cancel", () => { editing = undefined; draw(all); })));
    const state = u.disabled ? ["blocked", "badly"] : left <= 0 ? ["ended", "badly"] : left <= 30 ? [left + (left === 1 ? " day left" : " days left"), "wait"] : [left + " days left", "good"];
    return el("tr", {}, el("td", {}, el("b", { textContent: u.name }), u.note && el("small", { textContent: u.note })),
      el("td", {}, day(u.expires), el("small", { textContent: state[0], className: state[1] })),
      el("td", {}, u.place || "no", u.since && el("small", { textContent: "since " + new Date(u.since).toLocaleString() })),
      el("td", {}, u.place && button("Release", () => run({ action: "release", name: u.name }, "Release the login of " + u.name + " in " + u.place + "? The user can then log in elsewhere. That editor notices it when it starts the next time.")),
        button("Edit", () => { editing = u.name; draw(all); }), button("New password", () => run({ action: "password", name: u.name }, "Make a new password for " + u.name + "? The old one stops working.")),
        u.disabled ? button("Unblock", () => run({ action: "unblock", name: u.name })) : button("Block", () => run({ action: "block", name: u.name }, "Block " + u.name + "?")),
        button("Delete", () => run({ action: "delete", name: u.name }, "Delete " + u.name + " and the license?"), true)));
  }), ...(users.length ? [] : [el("tr", {}, el("td", { colSpan: 4, textContent: "No users yet." }))]));
}
async function start() { main.hidden = false; try { draw((await ask("/api/users")).users); } catch (error) { id("said").textContent = error.message; id("said").className = "badly"; } }
id("leave").onclick = async () => { await ask("/api/logout", {}).catch(() => {}); location.replace("/"); };
id("add").onsubmit = async event => { event.preventDefault(); if (await run({ action: "add", name: id("name").value.trim().toLowerCase(), expires: id("until").value, note: id("note").value })) { id("name").value = id("note").value = ""; } };
id("copy").onclick = async () => { try { await navigator.clipboard.writeText(id("shown").textContent); id("copy").textContent = "Copied"; } catch { getSelection().selectAllChildren(id("shown")); } };
id("done").onclick = hide;
id("until").value = day(Date.now() + 365 * 86400000);
start();
