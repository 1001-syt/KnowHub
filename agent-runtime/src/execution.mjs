import { randomUUID } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { Agent } from "@earendil-works/pi-agent-core";
import { createModels } from "@earendil-works/pi-ai";
import { deepseekProvider } from "@earendil-works/pi-ai/providers/deepseek";
import { price } from "./probe/budget.mjs";
import { tools } from "./tools.mjs";
import { parseMessage } from "./protocol.js";
import { z } from "zod";

const active = new Map();
const seen = new Set();
const start = z.strictObject({
  op: z.literal("start"),
  source: z.boolean().optional(),
  settings: z.unknown(),
  system: z.string().max(6000),
  input: z.string().max(60000),
  part: z.string().max(64),
});
export function command(scope, p, config, budget, send) {
  if (p.op === "abort") {
    let aborted = false;
    for (const r of active.values())
      if (isDeepStrictEqual(scope, r.scope) && !r.done) {
        r.stop("cancelled");
        aborted = true;
      }
    return { aborted };
  }
  const id = scope.attempt_id + ":" + p.part;
  if (p.op === "start") {
    const data = start.parse(p);
    if (active.size >= 16) return { error: "rate" };
    const { key } = config.parse(data.settings);
    if (seen.has(id)) throw Error();
    seen.add(id);
    setTimeout(() => seen.delete(id), 660000).unref();
    const state = { scope, delta: "", pending: new Map(), pulse: Date.now() };
    active.set(id, state);
    execute(state, data, key, budget, send)
      .catch(() => {
        state.error ??= "service";
      })
      .finally(() => {
        state.done = true;
        setTimeout(() => active.delete(id), 30000).unref();
      });
    return { ok: true };
  }
  const r = active.get(id);
  if (!r || !isDeepStrictEqual(scope, r.scope) || p.op !== "poll")
    throw Error();
  r.pulse = Date.now();
  if (r.error) {
    if (r.done) active.delete(id);
    return { error: r.error, done: true };
  }
  if (p.permit && r.permit) {
    r.permit.resolve();
    r.permit = undefined;
  }
  for (const [k, v] of Object.entries(p.answers ?? {})) {
    const cb = r.pending.get(k);
    if (!cb) throw Error();
    r.pending.delete(k);
    if (Array.isArray(v)) cb.resolve({ content: v });
    else {
      const result = parseMessage(Buffer.from(JSON.stringify(v)));
      if (
        result.kind !== "source_result" ||
        result.request_id !== k ||
        result.attempt_id !== scope.attempt_id ||
        result.run_id !== scope.run_id
      )
        throw Error();
      cb.resolve({ content: result.rows });
    }
  }
  const delta = r.delta;
  r.delta = "";
  if (r.done) active.delete(id);
  return {
    delta,
    done: !!r.done,
    error: r.error,
    output: r.output,
    requests: Array.from(r.pending.values(), (v) => v.call),
  };
}

async function execute(r, data, key, budget, send) {
  const models = createModels();
  models.setProvider(deepseekProvider());
  const model = models.getModel("deepseek", "deepseek-flash");
  let current,
    requests = 0,
    calls = 0;
  const maxTokens = 4096;
  async function guarded(url, opts) {
    if (++requests > 5) r.stop("tool_limit");
    if (Buffer.byteLength(opts.body) > 98304) r.stop("context");
    const body = JSON.parse(opts.body);
    if (
      String(url) !== "https://api.deepseek.com/chat/completions" ||
      body.model !== "deepseek-flash" ||
      body.max_tokens !== maxTokens ||
      r.error
    )
      throw Error();
    if (data.source) {
      await new Promise((resolve, reject) => {
        r.permit = { resolve, reject };
      });
      if (r.error) throw Error("stopped");
    }
    current = randomUUID();
    try {
      const res = await budget.call(current, price(1048576, maxTokens), () =>
        send(url, { ...opts, redirect: "error" }),
      );
      if (!res.ok)
        r.error ??=
          {
            401: "auth",
            403: "auth",
            402: "balance",
            429: "rate",
            408: "timeout",
          }[res.status] ?? "service";
      return res;
    } catch (e) {
      r.error ??=
        e.message === "budget"
          ? "budget"
          : ["AbortError", "TimeoutError"].includes(e.name)
            ? "timeout"
            : "network";
      throw Error("provider");
    }
  }
  const agent = new Agent({
    initialState: {
      model,
      systemPrompt: data.system,
      tools: tools(
        (name, args) =>
          new Promise((resolve, reject) => {
            if (++calls > 4) r.stop("tool_limit");
            if (r.error) return reject(Error("stopped"));
            const id = randomUUID();
            r.pending.set(id, {
              call: parseMessage(
                Buffer.from(
                  JSON.stringify({
                    version: "1",
                    kind: "tool",
                    run_id: r.scope.run_id,
                    attempt_id: r.scope.attempt_id,
                    request_id: id,
                    args: { ...args, name },
                  }),
                ),
              ),
              resolve: (v) => resolve(v.content),
              reject,
            });
          }),
        data.source,
      ),
    },
    onPayload: (p) => ({ ...p, thinking: { type: "disabled" } }),
    getApiKey: () => key,
    streamFn: (m, c, o) =>
      models.streamSimple(m, c, {
        ...o,
        apiKey: key,
        maxTokens,
        maxRetries: 0,
        fetch: guarded,
        timeoutMs: 30000,
      }),
  });
  r.stop = (reason) => {
    r.error ??= reason;
    r.delta = "";
    for (const cb of r.pending.values()) cb.reject(Error("stopped"));
    r.pending.clear();
    r.permit?.reject(Error("stopped"));
    agent.abort();
  };
  agent.subscribe((e) => {
    if (r.error) return;
    if (
      e.type === "message_update" &&
      e.assistantMessageEvent.type === "text_delta"
    )
      r.delta += e.assistantMessageEvent.delta;
    if (e.type === "message_end" && e.message.role === "assistant") {
      const u = e.message.usage;
      if (current && u?.input > 0 && u.output > 0) {
        const input = u.input + (u.cacheRead || 0) + (u.cacheWrite || 0);
        budget.settle(current, price(input, u.output), {
          input,
          output: u.output,
        });
      }
    }
  });
  const short = process.env.KH_SHORT_TEST === "yes";
  const timer = setTimeout(
    () => r.stop("timeout"),
    short ? (data.source ? 12000 : 3000) : 90000,
  );
  const lease = setInterval(() => {
    if (Date.now() - r.pulse > (short ? 1000 : 8000)) r.stop("lease_expired");
  }, 200);
  try {
    await agent.prompt(data.input);
  } finally {
    clearTimeout(timer);
    clearInterval(lease);
  }
  const last = agent.state.messages.at(-1);
  if (last?.role !== "assistant" || last.stopReason !== "stop") {
    r.error ??= "parse";
    throw Error();
  }
  r.output = last.content
    .filter((c) => c.type === "text")
    .map((c) => c.text)
    .join("");
}
