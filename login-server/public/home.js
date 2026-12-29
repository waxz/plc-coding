"use strict";
const id = name => document.getElementById(name);
async function ask(path, body) {
  const answer = await fetch(path, body ? { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {});
  const said = await answer.json().catch(() => ({ error: `HTTP ${answer.status}` }));
  if (!answer.ok) throw Object.assign(new Error(said.error), { status: answer.status });
  return said;
}
const sentence = text => `${text[0].toUpperCase()}${text.slice(1)}.`;
function show(me) {
  id("open").hidden = !!me.user; id("leave").hidden = !me.user; id("admin").hidden = !me.admin; id("enter").hidden = true;
  id("account").hidden = !me.user || !!me.admin;
  if (!me.user || me.admin) return;
  const left = Math.ceil((me.expires - Date.now()) / 86400000);
  id("who").textContent = id("name").value = me.user;
  id("until").textContent = `${new Date(me.expires).toISOString().slice(0, 10)}, ${left > 0 ? `${left} day${left === 1 ? "" : "s"} left` : "ended"}`;
  id("until").className = left <= 0 ? "badly" : left <= 30 ? "wait" : "good";
  id("place").textContent = me.place ? `${me.place}, since ${new Date(me.since).toLocaleString()}` : "in no editor";
}
id("open").onclick = () => { id("open").hidden = true; id("enter").hidden = false; id("user").focus(); };
id("enter").querySelector("form").onsubmit = async event => {
  event.preventDefault(); id("refused").textContent = "";
  const password = id("password").value; id("password").value = "";
  try { const me = await ask("/api/login", { user: id("user").value, password }); if (me.admin) location.assign("/admin/"); else show(me); }
  catch (error) { id("refused").textContent = sentence(error.message); id("password").focus(); }
};
id("account").querySelector("form").onsubmit = async event => {
  event.preventDefault();
  const said = id("said"), password = id("new").value;
  said.className = "badly";
  if (password !== id("again").value) { said.textContent = "The two are not the same."; return; }
  try {
    await ask("/api/password", { password });
    id("new").value = id("again").value = ""; said.className = "good"; said.textContent = "Changed. Use it from the next login on.";
  } catch (error) {
    if (error.status === 401 || error.status === 409) { show({}); id("open").click(); id("refused").textContent = sentence(error.message); } else said.textContent = sentence(error.message);
  }
};
id("leave").onclick = async () => { await ask("/api/logout", {}).catch(() => {}); id("said").textContent = ""; show({}); };
ask("/api/me").then(show, error => { show({}); id("open").click(); id("refused").textContent = sentence(error.message); });
