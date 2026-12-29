"use strict";
// Stands in for AI providers in tests, in the three ways apichat.js speaks: /v1/chat/completions, /v1/responses and
// /v1/messages, and refuses a history a real one would refuse. steps: [{text, calls: [[name, input]], status, broken}].
const http = require("http");
const assert = require("assert");

const calledBy = { chat: h => h.flatMap(m => (m.tool_calls || []).map(c => c.id)), responses: h => h.filter(i => i.type === "function_call").map(i => i.call_id),
  messages: h => h.flatMap(m => Array.isArray(m.content) ? m.content.filter(b => b.type === "tool_use").map(b => b.id) : []) };
const answeredIn = { chat: h => h.filter(m => m.role === "tool").map(m => m.tool_call_id), responses: h => h.filter(i => i.type === "function_call_output").map(i => i.call_id),
  messages: h => h.flatMap(m => Array.isArray(m.content) ? m.content.filter(b => b.type === "tool_result").map(b => b.tool_use_id) : []) };

function check(way, asked, headers) {
  const history = way === "chat" ? asked.messages : way === "responses" ? asked.input : asked.messages;
  assert.deepStrictEqual(calledBy[way](history), answeredIn[way](history), "a tool call without its result");
  if (way === "messages") {
    assert.ok(headers["x-api-key"] && headers["anthropic-version"] && asked.max_tokens);
    history.forEach((m, n) => assert.strictEqual(m.role, n % 2 ? "assistant" : "user", "roles do not alternate"));
    for (const m of history.filter(m => m.role === "assistant" && m.content.some(b => b.type === "tool_use"))) assert.deepStrictEqual(m.content[0], { type: "thinking", thinking: "", signature: "sig" }, "the thinking was not sent back");
  }
  if (way === "chat") for (const m of history.filter(m => m.tool_calls)) {
    assert.strictEqual(m.reasoning_content, "hm, so", "the reasoning was not sent back");
    assert.deepStrictEqual(m.tool_calls[0].extra_content, { google: { thought_signature: "s" } });
    assert.deepStrictEqual(m.reasoning_details, [{ type: "reasoning.text", index: 0, text: "ab", signature: "z" }]);
  }
  if (way === "responses") { assert.strictEqual(asked.store, false); assert.strictEqual(history.filter(i => i.type === "reasoning").length, history.filter(i => i.type === "function_call").length ? history.filter(i => i.type === "reasoning").length || 1 : 0); }
}

const halves = text => [text.slice(0, text.length >> 1), text.slice(text.length >> 1)];
const stream = {
  chat(step, n, send) {
    const piece = (delta, finish_reason = null) => send({ choices: [{ index: 0, delta, finish_reason }] });
    piece({ role: "assistant", content: "" });
    if (step.calls) {
      piece({ reasoning_content: "hm, " }); piece({ reasoning_content: "so" });
      piece({ reasoning_details: [{ type: "reasoning.text", index: 0, text: "a" }] }); piece({ reasoning_details: [{ type: "reasoning.text", index: 0, text: "b", signature: "z" }] });
    }
    for (const half of halves(step.text || "")) piece({ content: half });
    (step.calls || []).forEach(([name, input], i) => {
      const id = `c${n}_${i}`, extra = i ? {} : { extra_content: { google: { thought_signature: "s" } } };
      if (step.whole) return piece({ tool_calls: [{ id, type: "function", ...extra, function: { name, arguments: JSON.stringify(input) } }] });  // no index
      const [a, b] = halves(step.cut ? '{"file": "x' : JSON.stringify(input));
      piece({ tool_calls: [{ index: i, id, type: "function", ...extra, function: { name, arguments: "" } }] });
      piece({ tool_calls: [{ index: i, function: { arguments: a } }] }); piece({ tool_calls: [{ index: i, function: { arguments: b } }] });
    });
    if (!step.broken) { piece({}, step.cut ? "length" : step.calls ? "tool_calls" : "stop"); send("[DONE]"); }
  },
  responses(step, n, send) {
    if (step.calls) send({ type: "response.output_item.done", item: { type: "reasoning", id: `r${n}`, summary: [], encrypted_content: "e" } });
    for (const half of halves(step.text || "")) send({ type: "response.output_text.delta", delta: half });
    if (step.text) send({ type: "response.output_item.done", item: { type: "message", role: "assistant", content: [{ type: "output_text", text: step.text }] } });
    (step.calls || []).forEach(([name, input], i) => send({ type: "response.output_item.done", item: { type: "function_call", id: `f${n}_${i}`, call_id: `c${n}_${i}`, name, arguments: JSON.stringify(input) } }));
    if (!step.broken) send({ type: "response.completed", response: {} });
  },
  messages(step, n, send) {
    send({ type: "message_start", message: {} });
    let index = 0;
    const block = (content_block, ...deltas) => { send({ type: "content_block_start", index, content_block }); deltas.forEach(delta => send({ type: "content_block_delta", index, delta })); send({ type: "content_block_stop", index: index++ }); };
    if (step.calls) block({ type: "thinking", thinking: "", signature: "" }, { type: "signature_delta", signature: "sig" });
    if (step.text) block({ type: "text", text: "" }, ...halves(step.text).map(text => ({ type: "text_delta", text })));
    (step.calls || []).forEach(([name, input], i) => block({ type: "tool_use", id: `c${n}_${i}`, name, input: {} }, ...halves(JSON.stringify(input)).map(partial_json => ({ type: "input_json_delta", partial_json }))));
    send({ type: "message_delta", delta: { stop_reason: step.refused ? "refusal" : step.calls ? "tool_use" : "end_turn" } });
    if (!step.broken) send({ type: "message_stop" });
  } };

function serve(steps, port = 0) {
  const requests = [], wrong = [];
  let n = 0;
  const server = http.createServer((request, response) => {
    let body = "";
    request.on("data", data => { body += data; });
    request.on("end", () => {
      const json = (status, said, more = {}) => { response.writeHead(status, { "Content-Type": "application/json", ...more }); response.end(JSON.stringify(said)); };
      const key = request.headers["x-api-key"] || (request.headers.authorization || "").replace("Bearer ", "");
      if (request.url.startsWith("/moved/")) { response.writeHead(302, { Location: "http://127.0.0.1:9/models" }); return response.end(); }
      if (key === "wrong") return json(401, { error: { message: "Incorrect API key" } });
      if (request.url.startsWith("/v1/models")) return json(200, { data: [{ id: "models/test-1" }, { id: "text-embedding-3" }, { id: "no-tools", supported_parameters: ["max_tokens"] }] });
      const way = { "/v1/chat/completions": "chat", "/v1/responses": "responses", "/v1/messages": "messages" }[request.url];
      if (!way) return json(404, { error: { message: "no such address" } });
      const asked = JSON.parse(body), step = steps[Math.min(n++, steps.length - 1)];
      requests.push(asked);
      try { check(way, asked, request.headers); } catch (error) { wrong.push(error.message); return json(400, { error: { message: error.message } }); }
      if (step.status) return json(step.status, { error: { message: "busy" } }, { "retry-after": "0.05" });
      response.writeHead(200, { "Content-Type": "text/event-stream" });
      const bytes = [];
      stream[way](step, n, event => bytes.push(Buffer.from(`data: ${typeof event === "string" ? event : JSON.stringify(event)}\r\n\r\n`)));
      const all = Buffer.concat(bytes);
      for (let at = 0; at < all.length; at += 7) response.write(all.subarray(at, at + 7));  // cut anywhere, also inside a character
      response.end();
    });
  });
  return new Promise(resolve => server.listen(port, "127.0.0.1", () => resolve({ url: `http://127.0.0.1:${server.address().port}`, requests, wrong, close: () => { server.close(); server.closeAllConnections(); } })));
}
module.exports = { serve };
if (require.main === module) serve([{ text: "I'll check the program first.", calls: [["verify", {}]] },  // alone, to look at the side bar: node fake-ai.js PORT
  { text: "Line 6 writes `#nn`, which is **not declared**. The variable is `n`.", calls: [["edit_file", { file: "src/Main.scl", old_text: "#nn := 1;", new_text: "#n := 1;" }]] },
  { calls: [["verify", {}]] }, { text: "Fixed in src/Main.scl:6; the check and the test pass." }], Number(process.argv[2])).then(s => console.log(s.url));
