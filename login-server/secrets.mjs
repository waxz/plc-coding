// Makes the server's two secrets once and stores them in Cloudflare: npm run secrets workers, npm run secrets pages
//   LICENSE_KEY     signs the licenses; its public half goes into the extension (vscode/package.py)
//   ADMIN_PASSWORD  of the user "admin"
// They are kept in .keys/ (not in git), and are the same for both. Keep a copy of that folder: with another
// LICENSE_KEY every extension must be installed anew, and every user needs a new password.
import { spawnSync } from "node:child_process";
import { generateKeyPairSync, randomInt } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const here = fileURLToPath(new URL(".", import.meta.url)), folder = `${here}.keys/`, places = process.argv.slice(2);
if (places.some(p => !["workers", "pages"].includes(p))) { console.error("say workers, pages, or both"); process.exit(2); }
mkdirSync(folder, { recursive: true, mode: 0o700 });
const once = (name, make) => { if (!existsSync(folder + name)) { writeFileSync(folder + name, make(), { mode: 0o600, flag: "wx" }); console.log(`made ${folder}${name}`); } return folder + name; };
const key = once("license-private.txt", () => {
  const { privateKey, publicKey } = generateKeyPairSync("ed25519");
  writeFileSync(`${folder}license-public.txt`, publicKey.export({ type: "spki", format: "der" }).subarray(-32).toString("base64url"));
  return privateKey.export({ type: "pkcs8", format: "der" }).toString("base64");
});
const letters = "abcdefghjkmnpqrstuvwxyz23456789";
const password = once("admin-password.txt", () => Array.from({ length: 4 }, () => Array.from({ length: 6 }, () => letters[randomInt(letters.length)]).join("")).join("-"));
for (const place of places) for (const [name, file] of [["LICENSE_KEY", key], ["ADMIN_PASSWORD", password]]) {
  const { status } = spawnSync(`npx wrangler ${place === "pages" ? "pages " : ""}secret put ${name}${place === "pages" ? " --project-name plc-proof" : ""}`,
    { shell: true, cwd: place === "pages" ? `${here}pages/` : here, input: readFileSync(file, "utf8").trim(), stdio: ["pipe", "inherit", "inherit"] });
  if (status) process.exit(status);
}
if (!places.length) console.log("not stored in Cloudflare: say workers, pages, or both");
