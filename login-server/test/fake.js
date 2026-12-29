// The Worker without Cloudflare: a Map in place of the Durable Object's storage. vscode/test/activation.js and license.js use it too.
import { generateKeyPairSync } from "node:crypto";
import { Book } from "../src/users.js";
import { app } from "../src/app.js";

export function server() {
  const store = new Map(), book = new Book({ get: key => structuredClone(store.get(key)), put: (key, value) => { store.set(key, structuredClone(value)); }, delete: key => store.delete(key),
    list: ({ prefix }) => [...store].filter(([key]) => key.startsWith(prefix)).sort(([a], [b]) => a < b ? -1 : 1) });
  book.most = Infinity;
  const seen = [], allow = book.allow.bind(book);
  book.allow = (keys, now) => { seen.push(...keys); return allow(keys, now); };
  const USERS = { idFromName: name => name, get: () => ({ act: async (what, ...given) => structuredClone(book[what](...given)) }) };
  const { privateKey, publicKey } = generateKeyPairSync("ed25519");
  const env = { USERS, LICENSE_KEY: privateKey.export({ type: "pkcs8", format: "der" }).toString("base64"), ADMIN_PASSWORD: "an administrator's one" };
  const fetch = (path, body, headers = {}, origin = "https://login.example") => app(new Request(origin + path, body === undefined ? { headers } :
    { method: "POST", headers: { "content-type": "application/json", "cf-connecting-ip": "1.2.3.4", ...headers }, body: typeof body === "string" ? body : JSON.stringify(body) }), env);
  const ask = async (...args) => { const r = await fetch(...args); return [r.status, await r.json()]; };
  let cookie;
  const admin = async body => {
    cookie ||= (await fetch("/api/login", { user: "admin", password: env.ADMIN_PASSWORD }, { origin: "https://login.example" })).headers.get("set-cookie").split(";")[0];
    return ask("/api/users", body, { cookie, origin: "https://login.example" });
  };
  return { env, book, store, seen, fetch, ask, admin, publicKey: publicKey.export({ type: "spki", format: "der" }).subarray(-32).toString("base64url") };
}
