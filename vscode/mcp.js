"use strict";
// An MCP server (Model Context Protocol) inside the editor: other programs of this user call the extension's tools
// over HTTP on 127.0.0.1 (the "Streamable HTTP" transport, one request at a time, no session). Every request needs
// the token; a web page (it sends an Origin) is refused. What the tools do: mcptools.js.
const http = require("http");
const crypto = require("crypto");
const fs = require("fs");
const os = require("os");
const path = require("path");

const VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
const MOST = 8 * 1024 * 1024;  // bytes of one request

const same = (a, b) => {
  const [x, y] = [a, b].map(text => crypto.createHash("sha256").update(String(text)).digest());
  return crypto.timingSafeEqual(x, y);
};

// why a value does not fit its schema, in words a model can act on; undefined when it does
function misfit(value, wanted, name) {
  const kind = value === null ? "null" : Array.isArray(value) ? "array" : typeof value, types = [wanted.type || []].flat();
  const is = type => type === kind || type === "integer" && Number.isInteger(value);
  const example = { array: `a list, such as ["..."]`, string: "a text", integer: "a whole number", number: "a number", boolean: "true or false", object: "an object" };
  if (types.length && !types.some(is)) return `${name}: ${types.map(t => example[t] || t).join(" or ")} is wanted, not ${JSON.stringify(value)?.slice(0, 80)}`;
  if (wanted.enum && !wanted.enum.includes(value)) return `${name}: ${wanted.enum.join(", ")}; not ${JSON.stringify(value)}`;
  if (wanted.minimum > value) return `${name}: ${wanted.minimum} or more`;
  if (kind !== "array") return undefined;
  if (value.length < (wanted.minItems || 0) || value.length > (wanted.maxItems ?? Infinity)) return `${name}: ${wanted.minItems || 0} to ${wanted.maxItems ?? "any number of"} entries, not ${value.length}`;
  return wanted.items && value.map((v, n) => misfit(v, wanted.items, `${name}[${n}]`)).find(Boolean);
}

// the answer to one JSON-RPC request. toolset: {name, version, instructions, tools: [{name, description, inputSchema,
// annotations, run(arguments, signal) -> anything JSON holds, or a string}]}
async function answer(toolset, { method, params = {} }, signal) {
  if (method === "initialize") return {
    protocolVersion: VERSIONS.includes(params.protocolVersion) ? params.protocolVersion : VERSIONS[0],
    capabilities: { tools: {} }, serverInfo: { name: toolset.name, version: toolset.version }, instructions: toolset.instructions };
  if (method === "ping") return {};
  if (method === "tools/list") return { tools: toolset.tools.map(({ run, ...told }) => told) };
  if (method === "tools/call") {
    const tool = toolset.tools.find(t => t.name === params.name);
    if (!tool) throw Object.assign(new Error(`no tool "${params.name}"`), { code: -32602 });
    try {  // a tool that fails is an answer too: the model reads why
      const known = Object.keys(tool.inputSchema.properties || {}), given = params.arguments || {};
      const wrong = Object.keys(given).filter(name => !known.includes(name));
      if (wrong.length) throw new Error(`unknown argument ${wrong.join(", ")}; it takes ${known.join(", ") || "none"}`);
      const missing = (tool.inputSchema.required || []).filter(name => given[name] === undefined);
      if (missing.length) throw new Error(`missing argument ${missing.join(", ")}`);
      for (const [name, value] of Object.entries(given)) { const why = misfit(value, tool.inputSchema.properties[name], name); if (why) throw new Error(why); }
      const said = await tool.run(given, signal);
      return { content: [{ type: "text", text: typeof said === "string" ? said : JSON.stringify(said, null, 1) }] };
    } catch (error) { return { content: [{ type: "text", text: error.message || String(error) }], isError: true }; }
  }
  throw Object.assign(new Error(`no method "${method}"`), { code: -32601 });
}

// routes: {"/path": {token, toolset}}. Gives {port, close()} once it listens.
function serve(routes) {
  const server = http.createServer((request, response) => {
    const end = (status, body) => {
      response.writeHead(status, { "Content-Type": "application/json" });
      response.end(body ? JSON.stringify(body) : undefined);
    };
    const { host = "", origin, authorization = "" } = request.headers;
    if (origin || !/^(127\.0\.0\.1|localhost):\d+$/.test(host)) return end(403);
    const route = Object.hasOwn(routes, request.url) ? routes[request.url] : undefined;
    if (!route) return end(404);
    if (!same(authorization, `Bearer ${route.token}`)) return end(401);
    if (request.method !== "POST") return end(405);
    const version = request.headers["mcp-protocol-version"];
    if (version && !VERSIONS.includes(version)) return end(400);
    const parts = [];
    let size = 0;
    request.on("data", part => { size += part.length; if (size <= MOST) parts.push(part); });
    request.on("error", () => { });
    request.on("end", async () => {
      if (size > MOST) return end(413);
      let message;
      try { message = JSON.parse(Buffer.concat(parts).toString("utf8")); } catch { }
      if (!message || typeof message !== "object" || Array.isArray(message)) return end(400);
      if (route.hook) return route.hook(message).then(said => end(200, said), () => end(200, {}));  // Claude Code tells of a change (chat.js)
      if (message.id === undefined || !message.method) return end(202);  // a notification
      const gone = new AbortController();
      response.on("close", () => gone.abort());
      let beat;
      if (message.method === "tools/call") {  // may take minutes, or wait for a person: kept open as an event stream
        response.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
        response.write(": working\n\n");
        beat = setInterval(() => response.write(": working\n\n"), 15000);
      }
      let reply;
      try { reply = { jsonrpc: "2.0", id: message.id, result: await answer(route.toolset, message, gone.signal) }; }
      catch (error) { reply = { jsonrpc: "2.0", id: message.id, error: { code: error.code || -32603, message: error.message } }; }
      clearInterval(beat);
      if (beat) response.end(`event: message\ndata: ${JSON.stringify(reply)}\n\n`); else end(200, reply);
    });
  });
  server.requestTimeout = 0;
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => resolve({ port: server.address().port,
      close: () => { server.close(); server.closeAllConnections?.(); } }));
  });
}

// ---- how a program outside the editor finds the server: python/editor_mcp.py reads these files ----
const noted = () => path.join(process.env.XDG_CONFIG_HOME || (process.platform === "win32" && process.env.APPDATA) ||
  path.join(os.homedir(), ".config"), "plc-coding", "editors");

function note(details) {  // {url, token, folder}; only this user can read it
  const folder = noted();
  fs.mkdirSync(folder, { recursive: true, mode: 0o700 });
  for (const name of fs.readdirSync(folder)) {  // windows that ended without tidying up
    const pid = Number(/^(\d+)\.json$/.exec(name)?.[1]);
    if (!pid || pid === process.pid) continue;
    try { process.kill(pid, 0); } catch (error) { if (error.code === "ESRCH") fs.rmSync(path.join(folder, name), { force: true }); }
  }
  const file = path.join(folder, `${process.pid}.json`), next = `${file}.new`;
  fs.writeFileSync(next, JSON.stringify(details), { mode: 0o600 });
  fs.renameSync(next, file);
}
const forget = () => fs.rmSync(path.join(noted(), `${process.pid}.json`), { force: true });

module.exports = { serve, answer, note, forget, newToken: () => crypto.randomBytes(32).toString("hex") };
