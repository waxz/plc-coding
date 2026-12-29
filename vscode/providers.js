"use strict";
// Whose AI the side bar talks to: the providers known, those the person set up, and the one in use. The list and the
// choice are in the settings, each key in the editor's secret storage, by the address it belongs to.
const vscode = require("vscode");
const { models } = require("./apichat");

const PROVIDERS = [
  { id: "openai", name: "OpenAI", way: "responses", url: "https://api.openai.com/v1" },
  { id: "anthropic", name: "Anthropic", way: "messages", url: "https://api.anthropic.com/v1" },
  { id: "gemini", name: "Google Gemini", way: "chat", url: "https://generativelanguage.googleapis.com/v1beta/openai" },
  { id: "openrouter", name: "OpenRouter", way: "chat", url: "https://openrouter.ai/api/v1", about: "many models, one key" },
  { id: "deepseek", name: "DeepSeek", way: "chat", url: "https://api.deepseek.com/v1" },
  { id: "mistral", name: "Mistral", way: "chat", url: "https://api.mistral.ai/v1" },
  { id: "ollama", name: "Ollama", way: "chat", url: "http://127.0.0.1:11434/v1", local: true },
  { id: "lmstudio", name: "LM Studio", way: "chat", url: "http://127.0.0.1:1234/v1", local: true },
  { id: "custom", name: "Another address", way: "chat", about: "any server that takes OpenAI chat completions" }];

const settings = () => vscode.workspace.getConfiguration("tiaScl");
const here = url => /^(127\.\d+\.\d+\.\d+|localhost|\[::1\])$/.test(new URL(url).hostname);

function address(text) {
  let url;
  try { url = new URL(text.trim()); } catch { return; }
  if (!/^https?:$/.test(url.protocol) || url.username || url.search || url.hash) return;
  return (url.origin + url.pathname).replace(/\/+$/, "").replace(/\/(chat\/completions|models)$/, "");
}

// a server of one's own goes by its address: ai.example.com, or ai.example.com/team when there is more than /v1
const called = url => new URL(url).host + new URL(url).pathname.replace(/\/v\d+\w*$/, "").replace(/\/$/, "");

// the one chosen: {id, name, way, url, local, model}, or nothing
function chosen() {
  const provider = PROVIDERS.find(p => p.id === settings().get("apiProvider"));
  if (!provider) return;
  const url = provider.id === "custom" ? address(settings().get("apiUrl") || "") : provider.url;
  return url && { ...provider, url, model: settings().get("apiModel") || "", name: provider.id === "custom" ? called(url) : provider.name };
}
const secret = url => `ai:${url}`;
const save = async values => { for (const [name, value] of Object.entries(values)) await settings().update(name, value, vscode.ConfigurationTarget.Global); };


// ---- the ones set up: any number, told apart by their address ----
const known = url => PROVIDERS.find(p => p.url === url);
function entry({ provider, url }) {
  const one = PROVIDERS.find(p => p.id === provider), at = one && (one.url || address(url || ""));
  return at && { ...one, url: at, name: one.url ? one.name : called(at) };
}
function list() {
  const saved = settings().get("apiProviders"), out = new Map();
  for (const said of Array.isArray(saved) ? saved : []) { const one = entry(said || {}); if (one) out.set(one.url, one); }
  const now = chosen();  // set up before there was a list
  if (now && !out.has(now.url)) out.set(now.url, entry({ provider: now.id, url: now.url }));
  return [...out.values()];
}
const keep = all => save({ apiProviders: all.map(p => ({ provider: p.id, ...(p.id === "custom" ? { url: p.url } : {}) })) });

// Adds one, or gives one that is there another key, after asking it for its models. Gives {url, models} when it is saved,
// or {error} or {unsafe} (an address without encryption, until the person says yes) when nothing was.
async function add(secrets, { id, url: text, key = "", unsafe }) {
  let url = PROVIDERS.find(p => p.id === id)?.url || address(text || "");
  if (!url) return { error: "Enter an address such as https://ai.example.com/v1" };
  const one = entry({ provider: known(url)?.id || "custom", url });
  key = key.trim();
  if (one.id !== "custom" && !one.local && !key) return { error: "Paste the key from your account there." };
  if (url.startsWith("http:") && !here(url) && !unsafe) return { unsafe: `${new URL(url).host} is not encrypted: the key and your program can be read on the network between here and there.` };
  const ask = at => models({ ...one, url: at, key }).then(found => ({ found }), error => ({ error, found: [] }));
  let said = await ask(url);
  if (one.id === "custom" && !said.found.length && ![401, 403].includes(said.error?.status) && !/\/v\d+\w*$/.test(url)) {  // typed without the /v1 most servers have
    const longer = await ask(`${url}/v1`);
    if (longer.found.length || [401, 403].includes(longer.error?.status)) { said = longer; url += "/v1"; }
  }
  const { error } = said;
  if (error && [401, 403].includes(error.status)) return { error: key ? `The key was refused: ${error.message}` : "This server wants a key." };
  if (error && one.local) return { error: `${one.name} does not answer at ${url}. Start it on the computer the extension runs on (with a remote window, the remote one).` };
  if (error && (one.id !== "custom" || !error.status)) return { error: error.message };  // a server of one's own may have no list
  if (key) await secrets.store(secret(url), key); else await secrets.delete(secret(url));
  await keep([...list().filter(p => p.url !== url), { ...one, url }]);
  return { url, models: said.found, why: error?.message };
}

async function remove(secrets, url) {
  const left = list().filter(p => p.url !== url);
  if (chosen()?.url === url) await save({ apiProvider: undefined, apiModel: undefined, apiUrl: undefined, ...(settings().get("assistant") === "api" ? { assistant: "" } : {}) });
  await keep(left);
  await secrets.delete(secret(url));
}

async function use(url, model) {
  const all = list(), one = all.find(p => p.url === url);
  if (!one || !model) return;
  await keep(all);
  await save({ apiProvider: one.id, apiUrl: one.id === "custom" ? url : undefined, apiModel: model, assistant: "api" });
}

module.exports = { PROVIDERS, chosen, list, add, remove, use, save, address, models: async (secrets, one) => models({ ...one, key: await secrets.get(secret(one.url)) }),
  key: (secrets, url) => secrets.get(secret(url)), forget: (secrets, url) => secrets.delete(secret(url)), store: (secrets, url, key) => secrets.store(secret(url), key) };
