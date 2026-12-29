"use strict";
// A conversation with an AI provider's API, with tools: ask, run the tools it calls, ask again, until it answers.
// Three ways of speaking: OpenAI's Responses, Anthropic's Messages, and "chat completions", which nearly every other
// provider and every local server takes. No editor here, and no library: what is sent and to whom is all below.

const { reach } = require("./proxy");
const ROUNDS = 40;  // answers with tool calls to one request, before the person is asked to go on
const parse = text => { try { const said = JSON.parse(text || "{}"); return said && typeof said === "object" && !Array.isArray(said) ? said : undefined; } catch { } };

// Each way: headers(key), first(text) and results([{id, name, text, bad}]) -> what goes into the history,
// ask({model, system, tools, history}) -> [path, body], hear(event, turn, say) for each event of the stream, and
// done(turn) -> {items for the history, calls: [{id, name, input}], cut, refused}. turn.over: the stream said it is complete.
const WAYS = {
  chat: {
    headers: key => key ? { Authorization: `Bearer ${key}` } : {},
    first: text => [{ role: "user", content: text }],
    results: list => list.map(r => ({ role: "tool", tool_call_id: r.id, content: r.text })),
    ended: text => [{ role: "assistant", content: text }],
    ask: ({ model, system, tools, history }) => ["/chat/completions", { model, stream: true, messages: [{ role: "system", content: system }, ...history],
      tools: tools.map(t => ({ type: "function", function: { name: t.name, description: t.description, parameters: t.inputSchema } })) }],
    hear(event, turn, say) {
      const choice = event.choices?.[0], delta = choice?.delta || {};
      turn.calls ||= []; turn.text ||= ""; turn.thought ||= {};
      if (typeof delta.content === "string" && delta.content) { turn.text += delta.content; say(delta.content); }
      // what the model thought has to go back with its tool calls, as it came
      if (typeof delta.reasoning_content === "string") turn.thought.reasoning_content = (turn.thought.reasoning_content || "") + delta.reasoning_content;
      for (const part of delta.reasoning_details || []) {
        const all = turn.thought.reasoning_details ||= [], last = all[all.length - 1];
        if (last && last.type === part.type && last.index === part.index && part.index !== undefined) {
          for (const [name, value] of Object.entries(part)) last[name] = ["text", "summary", "data"].includes(name) && typeof value === "string" ? (last[name] || "") + value : value ?? last[name];
        } else all.push({ ...part });
      }
      for (const part of delta.tool_calls || []) {
        // some servers leave the index out and send each call whole
        const at = part.index ?? (part.id ? turn.calls.length : turn.calls.length - 1);
        const call = turn.calls[at] ||= { id: "", type: "function", function: { name: "", arguments: "" } };
        const { index, function: made = {}, ...rest } = part;
        for (const [name, value] of Object.entries(rest)) if (value) call[name] = value;  // also Gemini's signature (extra_content)
        if (made.name) call.function.name = made.name;
        if (made.arguments) call.function.arguments += typeof made.arguments === "string" ? made.arguments : JSON.stringify(made.arguments);
      }
      if (choice?.finish_reason) { turn.over = true; turn.why = choice.finish_reason; }
    },
    done(turn) {
      const calls = (turn.calls || []).filter(c => c?.function.name);
      calls.forEach((call, n) => { call.id ||= `call_${Date.now().toString(36)}${n}`; });
      const heard = calls.map(c => ({ id: c.id, name: c.function.name, input: parse(c.function.arguments) }));
      for (const call of calls) if (!parse(call.function.arguments)) call.function.arguments = "{}";  // else the server refuses the history
      return { items: calls.length || turn.text ? [{ role: "assistant", content: turn.text || null, ...(calls.length ? { tool_calls: calls, ...turn.thought } : {}) }] : [],
        calls: heard, cut: turn.why === "length", refused: turn.why === "content_filter" };
    } },

  responses: {
    headers: key => ({ Authorization: `Bearer ${key}` }),
    first: text => [{ role: "user", content: text }],
    results: list => list.map(r => ({ type: "function_call_output", call_id: r.id, output: r.text })),
    ended: text => [{ role: "assistant", content: text }],
    ask: ({ model, system, tools, history }) => ["/responses", { model, stream: true, instructions: system, input: history, store: false, include: ["reasoning.encrypted_content"],
      tools: tools.map(t => ({ type: "function", name: t.name, description: t.description, parameters: t.inputSchema, strict: false })) }],
    hear(event, turn, say) {
      turn.items ||= [];
      if (event.type === "response.output_text.delta") say(event.delta);
      else if (event.type === "response.refusal.delta") { say(event.delta); turn.refused = true; }
      else if (event.type === "response.output_item.done") turn.items.push(event.item);
      else if (event.type === "response.completed") turn.over = true;
      else if (event.type === "response.incomplete") { turn.over = turn.cut = true; }
      else if (event.type === "response.failed") throw new Error(event.response?.error?.message || "the model failed");
    },
    done: turn => ({ items: turn.items || [], cut: turn.cut, refused: turn.refused,
      calls: (turn.items || []).filter(i => i.type === "function_call").map(i => ({ id: i.call_id, name: i.name, input: parse(i.arguments) })) }) },

  messages: {
    headers: key => ({ "x-api-key": key, "anthropic-version": "2026-10-21" }),
    first: text => [{ role: "user", content: [{ type: "text", text }] }],
    results: list => [{ role: "user", content: list.map(r => ({ type: "tool_result", tool_use_id: r.id, content: r.text, ...(r.bad ? { is_error: true } : {}) })) }],
    ended: text => [{ role: "assistant", content: [{ type: "text", text }] }],
    ask: ({ model, system, tools, history }) => ["/messages", { model, stream: true, max_tokens: 32000, system, messages: history, cache_control: { type: "ephemeral" },
      tools: tools.map(t => ({ name: t.name, description: t.description, input_schema: t.inputSchema })) }],
    hear(event, turn, say) {
      const blocks = turn.blocks ||= [], json = turn.json ||= [];
      if (event.type === "content_block_start") blocks[event.index] = { ...event.content_block };
      else if (event.type === "content_block_delta") {
        const block = blocks[event.index], { delta } = event;
        if (delta.type === "text_delta") { block.text += delta.text; say(delta.text); }
        else if (delta.type === "thinking_delta") block.thinking = (block.thinking || "") + delta.thinking;
        else if (delta.type === "signature_delta") block.signature = delta.signature;
        else if (delta.type === "input_json_delta") json[event.index] = (json[event.index] || "") + delta.partial_json;
      } else if (event.type === "message_delta") turn.why = event.delta.stop_reason || turn.why;
      else if (event.type === "message_stop") turn.over = true;
    },
    done(turn) {
      const calls = [];
      (turn.blocks || []).forEach((block, n) => {
        if (block.type !== "tool_use") return;
        const input = turn.json[n] === undefined ? block.input : parse(turn.json[n]);
        calls.push({ id: block.id, name: block.name, input });
        block.input = input || {};
      });
      const content = (turn.blocks || []).filter(b => b && (b.type !== "text" || b.text));
      return { items: content.length ? [{ role: "assistant", content }] : [], calls, cut: ["max_tokens", "model_context_window_exceeded"].includes(turn.why), refused: turn.why === "refusal" };
    } } };

class ApiError extends Error { constructor(text, status) { super(text); this.status = status; } }

// what a server says is wrong, whatever the shape
async function trouble(response) {
  const text = (await response.text().catch(() => "")).slice(0, 4000);
  let said;
  try { const all = JSON.parse(text), one = Array.isArray(all) ? all[0] : all; said = one?.error?.message || one?.message || one?.detail || one?.error; } catch { }
  return new ApiError(`${response.status}: ${typeof said === "string" ? said.slice(0, 600) : said ? JSON.stringify(said).slice(0, 600) : response.statusText || "no reason given"}`, response.status);
}

// A key goes to the address it was given for and nowhere else: a redirect is an error.
async function request(url, { headers, body, signal }, again = true) {
  try {
    return await reach(url, { method: body ? "POST" : "GET", redirect: "error", signal, headers: { ...headers, ...(body ? { "Content-Type": "application/json" } : {}) }, body: body && JSON.stringify(body) });
  } catch (error) {
    if (signal?.aborted) throw error;
    const code = error.proxy ? error.message : error.cause?.code || error.cause?.errors?.[0]?.code || error.cause?.message || error.message;
    if (again && ["UND_ERR_SOCKET", "ECONNRESET"].includes(code)) return request(url, { headers, body, signal }, false);  // an idle connection the server had closed
    throw new ApiError(`${new URL(url).host} can't be reached (${code})`);
  }
}

async function* events(response) {
  const decoder = new TextDecoder();
  let rest = "";
  for await (const part of response.body) {
    rest += decoder.decode(part, { stream: true });
    const lines = rest.split(/\r?\n/);
    rest = lines.pop();
    for (const line of lines) if (line.startsWith("data:")) yield line.slice(5).trim();
  }
  if (rest.startsWith("data:")) yield rest.slice(5).trim();
}

// [names], or throws an ApiError
async function models({ way, url, key }) {
  const response = await request(`${url}/models${way === "messages" ? "?limit=1000" : ""}`, { headers: WAYS[way].headers(key), signal: AbortSignal.timeout(20000) });
  if (!response.ok) throw await trouble(response);
  const said = await response.json(), list = Array.isArray(said) ? said : said.data || [];
  const names = found => found.map(m => String(m.id).replace(/^models\//, "")), all = list.filter(m => m?.id);
  const fit = names(all.filter(m => !(m.supported_parameters && !m.supported_parameters.includes("tools")))).filter(id => !/embed|whisper|tts|dall-e|image|moderation|audio|realtime|transcri|rerank/i.test(id));
  return fit.length ? fit : names(all);  // better too many than none
}

class ApiChat {
  // {way, url, key, model, system, tools: [{name, description, inputSchema}], call(name, input, signal) -> {text, bad},
  //  on: {text(more), call({id, name, input}), result({id, text, bad})}}
  constructor(set) { Object.assign(this, set); this.history = []; this.speak = WAYS[set.way]; }

  // One request of the person, to its answer. Gives "" or a note on why it ended early. After an error or a stop the
  // history is one the provider takes again.
  async send(text, signal) {
    const before = this.history.length;
    this.history.push(...this.speak.first(text));
    try {
      for (let round = 0; round < ROUNDS; round++) {
        const { items, calls, cut, refused } = await this.turn(signal);
        if (refused) { this.history.length = before; return "The model declined this request. It is not in the conversation any more."; }
        this.history.push(...items);
        if (!calls.length) {
          if (!items.length) this.history.push(...this.speak.ended("(no answer)"));
          return cut ? "The answer was cut off at the model's limit. Ask it to go on, or start a new chat." : items.length ? "" : "The model gave no answer.";
        }
        const results = [];
        for (const call of calls) {  // one after the other: a question to the person at a time
          this.on.call({ ...call, input: call.input || {} });
          const said = signal.aborted ? { text: "Stopped by the person before it ran.", bad: true }
            : !call.input ? { text: `The arguments were not complete JSON${cut ? ": the answer was cut off. Make a smaller change" : ""}.`, bad: true }
              : await this.call(call.name, call.input, signal);
          results.push({ id: call.id, name: call.name, ...said });
          this.on.result(results[results.length - 1]);
        }
        this.history.push(...this.speak.results(results));
        if (signal.aborted) throw new Error("stopped");
      }
      this.history.push(...this.speak.ended("(paused)"));
      return `Paused after ${ROUNDS} steps. Say "go on" to continue.`;
    } catch (error) {
      if (this.history.length === before + 1) this.history.length = before;  // nothing came of it
      else this.history.push(...this.speak.ended("(interrupted)"));
      if (signal.aborted) return "Stopped.";
      throw error;
    }
  }

  async turn(signal) {
    const [path, body] = this.speak.ask(this);
    let response;
    for (let tries = 0; ; tries++) {
      response = await request(this.url + path, { headers: this.speak.headers(this.key), body, signal });
      if (response.ok) break;
      const error = await trouble(response), wait = Number(response.headers.get("retry-after")) || 2 * (tries + 1);
      if (tries >= 2 || !(response.status === 429 || response.status >= 500) || wait > 30) throw error;
      await new Promise((resolve, reject) => {
        const timer = setTimeout(resolve, wait * 1000);
        signal.addEventListener("abort", () => { clearTimeout(timer); reject(new Error("stopped")); }, { once: true });
      });
    }
    const turn = {};
    for await (const data of events(response)) {
      if (data === "[DONE]") { turn.over = true; break; }
      let event;
      try { event = JSON.parse(data); } catch { continue; }
      if (event.error || event.type === "error") throw new ApiError(event.error?.message || event.message || "the provider reported an error");
      this.speak.hear(event, turn, more => this.on.text(more));
    }
    if (!turn.over) throw new ApiError("The connection ended before the answer was complete.");
    return this.speak.done(turn);
  }
}

module.exports = { ApiChat, ApiError, models };
