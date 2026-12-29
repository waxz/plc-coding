"use strict";
// Stands in for the Claude API in tests: Claude Code itself is real, what "the model" says is this script. One step
// per request of the conversation. Nothing leaves this machine. Alone: node fake-claude-api.js PORT PROJECT
const http = require("http");
const path = require("path");

function script(root) {
  const main = path.join(root, "src", "Main.scl");
  return [
    { text: "I'll check the program first.", tool: "mcp__tia__verify", input: {} },
    { tool: "Read", input: { file_path: main } },
    { text: "Line 6 writes `#nn`, which is **not declared**. The variable is `n`.", tool: "Edit", input: { file_path: main, old_string: "#nn := 1;", new_string: "#n := 1;" } },
    { tool: "mcp__tia__verify", input: {} },
    { text: "Fixed in src/Main.scl:6 and verified:\n\n| Step | Result |\n|---|---|\n| Program check | passed |\n| Tests | 1/1 passed |\n\nNext:\n- compare with the TIA project\n- you decide what to push" }];
}

// steps: [{text, tool, input}], or a function of the request that gives one. Gives {port, requests, close()}.
function serve(steps, port = 0) {
  const requests = [];
  let n = 0;
  const server = http.createServer((request, response) => {
    let body = "";
    request.on("data", data => { body += data; });
    request.on("end", () => {
      const asked = body ? JSON.parse(body) : {};
      if (!request.url.startsWith("/v1/messages") || request.url.includes("count_tokens") || !asked.tools?.length) {
        response.writeHead(request.url.includes("count_tokens") ? 200 : 404, { "Content-Type": "application/json" });
        return response.end('{"input_tokens": 1}');
      }
      requests.push(asked);
      const step = steps[Math.min(n++, steps.length - 1)];
      const send = (type, more) => response.write(`event: ${type}\ndata: ${JSON.stringify({ type, ...more })}\n\n`);
      response.writeHead(200, { "Content-Type": "text/event-stream" });
      send("message_start", { message: { id: `msg_${n}`, type: "message", role: "assistant", model: asked.model, content: [], stop_reason: null, stop_sequence: null, usage: { input_tokens: 1, output_tokens: 1 } } });
      let index = 0;
      const block = (content_block, deltas) => {
        send("content_block_start", { index, content_block });
        for (const delta of deltas) send("content_block_delta", { index, delta });
        send("content_block_stop", { index: index++ });
      };
      if (step.text) block({ type: "text", text: "" }, step.text.match(/[\s\S]{1,12}/g).map(text => ({ type: "text_delta", text })));
      if (step.tool) block({ type: "tool_use", id: `toolu_${n}`, name: step.tool, input: {} }, [{ type: "input_json_delta", partial_json: JSON.stringify(step.input) }]);
      send("message_delta", { delta: { stop_reason: step.tool ? "tool_use" : "end_turn", stop_sequence: null }, usage: { output_tokens: 1 } });
      send("message_stop", {});
      response.end();
    });
  });
  return new Promise(resolve => server.listen(port, "127.0.0.1", () => resolve({ port: server.address().port, requests, close: () => { server.close(); server.closeAllConnections(); } })));
}

module.exports = { serve, script };
if (require.main === module) serve(script(process.argv[3]), Number(process.argv[2])).then(s => console.log(`listening ${s.port}`));
