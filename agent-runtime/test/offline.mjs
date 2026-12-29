import { join } from "node:path";
import { appendFileSync } from "node:fs";
import { Budget } from "../dist/probe/budget.mjs";
import { serve } from "../dist/service.js";
if (!process.env.KH_WEB_FIXTURE) process.env.KH_SHORT_TEST = "yes";
const root = process.env.KH_TEST_DIR;
const packet = (delta, finish_reason = null) =>
  "data: " +
  JSON.stringify({
    id: "x",
    object: "chat.completion.chunk",
    model: "deepseek-flash",
    created: 1,
    usage: finish_reason
      ? { prompt_tokens: 120, completion_tokens: 30, total_tokens: 150 }
      : undefined,
    choices: [{ index: 0, delta, finish_reason }],
  }) +
  "\n\n";
const failed = new Set();
serve(new Budget(join(root, "budget.json")), async (_, opts) => {
  appendFileSync(join(root, "calls"), "1");
  if (opts.body.includes("KH-REPO-CANARY-149"))
    appendFileSync(join(root, "repository-leak"), "1");
  let auth = new Headers(opts.headers).get("authorization");
  if (opts.body.includes("天枢")) {
    const user = JSON.parse(opts.body).messages.find(
      (m) => m.role === "user",
    )?.content;
    const input = typeof user === "string" ? user : user?.[0]?.text;
    if (input?.startsWith("{")) {
      const q = JSON.parse(input).question;
      if (q === "天枢等待停止") auth = "Bearer hanging";
      if (q?.startsWith("天枢重试样本") && !failed.has(q)) {
        failed.add(q);
        auth = "Bearer bad";
      }
    }
  }
  if (auth === "Bearer bad")
    return Response.json({ error: { message: "bad" } }, { status: 401 });
  const headers = { "content-type": "text/event-stream" };
  if (auth === "Bearer limit")
    return Response.json({ error: { message: "SECRET" } }, { status: 429 });
  if (auth === "Bearer network") throw Error("SECRET");
  if (auth === "Bearer timeout")
    throw new DOMException("SECRET", "TimeoutError");
  if (auth === "Bearer malformed")
    return new Response("data: {bad}\\n\\n", { headers });
  if (auth === "Bearer hanging")
    return new Response(
      new ReadableStream({
        start(c) {
          c.enqueue(
            Buffer.from(packet({ role: "assistant", content: "正在生成" })),
          );
          opts.signal.addEventListener(
            "abort",
            () => {
              appendFileSync(join(root, "aborted"), "1");
              c.error(new DOMException("cancelled", "AbortError"));
            },
            { once: true },
          );
        },
      }),
      { headers },
    );
  const payload = JSON.parse(opts.body);
  if (payload.tools?.some((t) => t.function.name === "browse_directory")) {
    const replies = payload.messages.filter((m) => m.role === "tool");
    const calls = payload.messages.flatMap((m) => m.tool_calls ?? []);
    const rows = replies.length ? JSON.parse(replies.at(-1).content) : [];
    if (replies.length)
      appendFileSync(
        join(root, "source-log"),
        JSON.stringify({ name: calls.at(-1).function.name, rows }) + "\n",
      );
    const input = payload.messages.find((m) => m.role === "user").content;
    const info = JSON.parse(typeof input === "string" ? input : input[0].text);
    if (info.phase && info.refs) {
      const chosen = [...new Set(info.refs.map((r) => r.project_id))].map(
        () => 0,
      );
      return new Response(
        packet({ role: "assistant", content: JSON.stringify(chosen) }) +
          packet({}, "stop") +
          "data: [DONE]\n\n",
        { headers },
      );
    }
    const steps =
      info.question === "查接口 books"
        ? [["query_relations", { kind: "route", query: "books" }]]
        : info.question === "查询问题记录"
          ? [
              [
                "query_development",
                {
                  source_id: 0,
                  kind: "issue",
                  state: "closed",
                  since: "2026-01-04",
                  until: "2026-01-04",
                },
              ],
            ]
          : info.question === "定位 nested"
            ? [
                ["browse_directory", { directory: "src" }],
                ["find_definition", { symbol: "nested" }],
              ]
            : [
                [
                  "search_source",
                  {
                    query:
                      info.topic ??
                      info.question.match(/[a-zA-Z_]+/)?.[0] ??
                      info.question,
                  },
                ],
              ];
    appendFileSync(join(root, "sizes"), Buffer.byteLength(opts.body) + "\n");
    if (info.question === "补读 late" && replies.length === 1) {
      steps.push([
        "read_lines",
        { locator: rows[0].locator, first: 27, last: 27 },
      ]);
    }
    const modules =
      info.checks?.length === 2 &&
      info.question.includes("注册路由") &&
      info.question.includes("Worker");
    if (modules) steps.push(["search_source", { query: "QUEUES" }]);
    const checkLogin = info.question.startsWith("login 账号校验和停用判断");
    if (
      checkLogin &&
      replies.length === 1 &&
      !info.question.includes("仅首段")
    ) {
      const [first, last] = rows[0].span.unread[0];
      steps.push(["read_lines", { locator: rows[0].locator, first, last }]);
    }
    const next = info.question.includes("反复查询")
      ? steps[0]
      : steps[replies.length];
    const match = rows.find((r) => r.id && r.text);
    const answer = modules
      ? replies
          .flatMap((m) =>
            JSON.parse(m.content)
              .filter((r) => r.id)
              .slice(0, 1),
          )
          .map((r) => ({ text: r.text, refs: [r.id] }))
      : checkLogin
        ? replies
            .flatMap((m) => JSON.parse(m.content))
            .filter((r) => r.id)
            .map((r) => ({ text: r.text, refs: [r.id] }))
        : match
          ? [{ text: match.text, refs: [match.id] }]
          : [{ text: "现有资料未说明", refs: [] }];
    const delta = next
      ? {
          role: "assistant",
          tool_calls: [
            {
              index: 0,
              id: "c" + replies.length,
              type: "function",
              function: { name: next[0], arguments: JSON.stringify(next[1]) },
            },
          ],
        }
      : { role: "assistant", content: JSON.stringify(answer) };
    return new Response(
      packet(delta) +
        packet({}, next ? "tool_calls" : "stop") +
        "data: [DONE]\n\n",
      { headers },
    );
  }
  if (payload.messages.some((m) => JSON.stringify(m).includes("guide-v1"))) {
    const input = payload.messages.find((m) => m.role === "user").content;
    const { notes } = JSON.parse(
      typeof input === "string" ? input : input[0].text,
    );
    const data = {};
    for (const section of [
      "背景",
      "目标",
      "进展",
      "决策",
      "阅读顺序",
      "缺口与冲突",
    ]) {
      const rows = notes.flatMap((n) =>
        n.refs
          ? n.section === section
            ? [{ text: n.body, refs: n.refs }]
            : []
          : n.body
              .split("\n")
              .filter((line) => line.startsWith(section + "："))
              .map((line) => ({
                text: line.slice(section.length + 1),
                refs: [n.id],
              })),
      );
      data[section] = rows.length
        ? rows
        : [{ text: "现有资料未说明", refs: [] }];
    }
    if (data["进展"].length > 1) data["缺口与冲突"] = data["进展"].slice();
    if (data["进展"][0].refs.length && !/20\d\d/.test(data["进展"][0].text))
      data["进展"].push({ text: "现有资料未说明业务日期", refs: [] });
    data["阅读顺序"] = [
      { text: "先读项目说明", refs: notes[0].refs ?? [notes[0].id] },
    ];
    return new Response(
      packet({ role: "assistant", content: JSON.stringify(data) }) +
        packet({}, "stop") +
        "data: [DONE]\n\n",
      { headers },
    );
  }
  if (
    payload.tools?.some((t) => t.function.name === "search_project_documents")
  ) {
    const read =
      auth !== "Bearer loop" && payload.messages.find((m) => m.role === "tool");
    const source = JSON.stringify(read ?? {}).replaceAll("\\", "");
    const ref = source.match(/"id":\s*"(E[0-9]+|[a-f0-9]{32})"/)?.[1];
    const delta = read
      ? {
          role: "assistant",
          content:
            source.includes("北岸") || source.includes("南岸")
              ? JSON.stringify([
                  {
                    text: source.includes("南岸") ? "南岸" : "北岸",
                    refs: [ref],
                  },
                ])
              : JSON.stringify([{ text: "现有资料未说明", refs: [] }]),
        }
      : {
          role: "assistant",
          tool_calls: [
            {
              index: 0,
              id: "c1",
              type: "function",
              function: {
                name: "search_project_documents",
                arguments: JSON.stringify({ query: "天枢" }),
              },
            },
          ],
        };
    return new Response(
      packet(delta) +
        packet({}, read ? "stop" : "tool_calls") +
        "data: [DONE]\n\n",
      { headers },
    );
  }
  if (JSON.parse(opts.body).tool_choice === "none") {
    return new Response(
      new ReadableStream({
        start(c) {
          c.enqueue(
            Buffer.from(packet({ role: "assistant", content: "MINT" })),
          );
          opts.signal.addEventListener(
            "abort",
            () => c.error(new DOMException("cancelled", "AbortError")),
            { once: true },
          );
        },
      }),
      { headers },
    );
  }
  const tool = {
    index: 0,
    id: "call_1",
    type: "function",
    function: {
      name: "read_document_sections",
      arguments: JSON.stringify({ section_id: "demo" }),
    },
  };
  const missing = auth === "Bearer no-tool";
  return new Response(
    packet(
      missing
        ? { role: "assistant", content: "no" }
        : { role: "assistant", tool_calls: [tool] },
    ) +
      packet({}, missing ? "stop" : "tool_calls") +
      "data: [DONE]\n\n",
    { headers },
  );
});
