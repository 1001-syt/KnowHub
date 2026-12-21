import { randomUUID } from "node:crypto";
import { Agent } from "@earendil-works/pi-agent-core";
import { createModels } from "@earendil-works/pi-ai";
import { deepseekProvider } from "@earendil-works/pi-ai/providers/deepseek";
import { price } from "./budget.mjs";

const modelName = "deepseek-flash";
const maxTokens = 512;
const demoTool = {
  name: "read_document_sections",
  label: "Read demo",
  description: "Read the demo section. Use section_id demo.",
  parameters: {
    type: "object",
    properties: { section_id: { type: "string", enum: ["demo"] } },
    required: ["section_id"],
    additionalProperties: false,
  },
  async execute(_, args) {
    if (args.section_id !== "demo") throw Error("unknown section");
    return { content: [{ type: "text", text: "MINT-47" }], details: {} };
  },
};
export async function probe(key, budget, send = globalThis.fetch) {
  if (!key?.trim()) return { outcome: "missing_key" };
  const models = createModels();
  models.setProvider(deepseekProvider());
  const model = models.getModel("deepseek", modelName);
  if (!model || model.baseUrl !== "https://api.deepseek.com")
    throw Error("unsupported model");
  let current,
    failure,
    stopped = false,
    transportAborted = false,
    readStarted = false,
    tools = 0,
    late = 0,
    deltas = 0,
    requests = 0;
  async function guarded(url, opts) {
    const payload = JSON.parse(opts.body);
    if (
      stopped ||
      opts.signal?.aborted ||
      requests >= 2 ||
      String(url) !== "https://api.deepseek.com/chat/completions" ||
      payload.model !== modelName ||
      payload.max_tokens !== maxTokens
    ) {
      failure ??= "request_guard";
      throw Error(failure);
    }
    const requestId = randomUUID();
    current = requestId;
    const reserve = price(1048576, maxTokens);
    try {
      return await budget.call(current, reserve, async () => {
        requests++;
        opts.signal?.addEventListener(
          "abort",
          () => {
            if (stopped && requests === 2 && current === requestId)
              transportAborted = true;
          },
          { once: true },
        );
        const response = await send(url, { ...opts, redirect: "error" });
        if (response.status === 401 || response.status === 403)
          failure = "auth";
        else if (response.status === 402) failure = "balance";
        else if (!response.ok) failure = "service";
        return response;
      });
    } catch (e) {
      if (!stopped) failure = e.message === "budget" ? "budget" : "transport";
      throw Error("probe failed");
    }
  }
  const agent = new Agent({
    initialState: {
      model,
      systemPrompt:
        "Call read_document_sections exactly once for demo. After reading it, write a paragraph explaining the returned test code, using only the result.",
      tools: [demoTool],
    },
    // Enforce one read locally even if a provider asks for several in one turn.
    beforeToolCall: async () => {
      if (readStarted || requests !== 1) {
        failure = "tool_limit";
        return {
          block: true,
          terminate: true,
          reason: "Only one demo read allowed",
        };
      }
      readStarted = true;
    },
    onPayload: (payload) => ({
      ...payload,
      thinking: { type: "disabled" },
      tool_choice:
        requests === 0
          ? { type: "function", function: { name: demoTool.name } }
          : "none",
    }),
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
  agent.subscribe((e) => {
    if (
      e.type === "tool_execution_end" &&
      !e.isError &&
      e.toolName === demoTool.name
    )
      tools++;
    if (e.type === "message_end" && e.message.role === "assistant" && current) {
      const u = e.message.usage;
      if (u?.input > 0 && u.output > 0 && !stopped && !failure) {
        const input = u.input + (u.cacheRead || 0) + (u.cacheWrite || 0);
        budget.settle(current, price(input, u.output), {
          input,
          output: u.output,
        });
      }
    }
    if (
      e.type === "message_update" &&
      e.assistantMessageEvent.type === "text_delta" &&
      e.assistantMessageEvent.delta
    ) {
      if (stopped) late++;
      else if (tools === 1) {
        deltas++;
        stopped = true;
        agent.abort();
      }
    }
  });
  const timer = setTimeout(() => {
    failure = "timeout";
    agent.abort();
  }, 45000);
  try {
    await agent.prompt("Read demo now.");
  } catch {
    failure ??= "execution";
  } finally {
    clearTimeout(timer);
  }
  const ok =
    stopped &&
    tools === 1 &&
    deltas === 1 &&
    !late &&
    transportAborted &&
    requests === 2;
  return {
    outcome: failure ?? (ok ? "aborted" : "incomplete"),
    tools,
    deltas,
    late,
    requests,
    transportAborted,
  };
}
