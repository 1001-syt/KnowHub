import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Budget, price } from "./probe/budget.mjs";
import { probe } from "./probe/pi.mjs";

const scratch = new Set();
afterEach(() => {
  for (const folder of scratch)
    rmSync(folder, { recursive: true, force: true });
  scratch.clear();
});
function ledger(limit = 30000000) {
  const folder = mkdtempSync(join(tmpdir(), "kh-probe-"));
  scratch.add(folder);
  const path = join(folder, "usage.json");
  return new Budget(path, limit);
}

test("reserve before sending, isolate retries and share concurrent limit", async () => {
  const b = ledger(100);
  const peer = new Budget(b.path, 100);
  let sends = 0;
  const send = async () => {
    sends++;
    await new Promise((resolve) => setTimeout(resolve, 5));
  };
  const outcomes = await Promise.allSettled([
    b.call("job-1", 60, send),
    peer.call("job-2", 60, send),
    peer.call("job-1", 60, send),
  ]);
  assert.equal(outcomes.filter((r) => r.status === "fulfilled").length, 1);
  assert.equal(sends, 1);
  b.settle("job-1", 20);
  assert.throws(() => b.settle("job-1", 0));
  await assert.rejects(peer.call("job-1", 60, send), /duplicate/);
  await peer.call("retry-2", 80, send);
  await assert.rejects(b.call("job-3", 1, send), /budget/);
  assert.equal(sends, 2);
  assert.equal(price(4, 2, 3, 5), 22);
});

test("transport failure retains hold, invalid amount and unreadable ledger fail closed", async () => {
  const b = ledger(30);
  await assert.rejects(
    b.call("call", 30, () => {
      throw Error("timeout");
    }),
    /timeout/,
  );
  await assert.rejects(
    b.call("retry", 1, () => assert.fail()),
    /budget/,
  );
  assert.throws(() => b.settle("call", -1));
  assert.throws(() => b.settle("call", 31));
  await assert.rejects(
    b.call("bad", NaN, () => assert.fail()),
    /amount/,
  );
  const wrong = new Budget(join(b.path, "invalid"));
  await assert.rejects(wrong.call("bad", 1, () => assert.fail()));
});

const fakeKey = "offline-placeholder-only";
const packet = (delta, finish_reason = null) =>
  "data: " +
  JSON.stringify({
    id: "p1",
    object: "chat.completion.chunk",
    created: 1,
    model: "deepseek-flash",
    choices: [{ index: 0, delta, finish_reason }],
  }) +
  "\n\n";
const streamHeaders = { "content-type": "text/event-stream" };
test("real pi loop over controlled SSE invokes read tool then aborts", async () => {
  const b = ledger();
  let calls = 0;
  const result = await probe(fakeKey, b, async (url, options) => {
    const body = JSON.parse(options.body);
    calls++;
    if (calls === 1) {
      assert.equal(body.tools.length, 1);
      const tool = {
        index: 0,
        id: "call_1",
        type: "function",
        function: {
          name: "read_document_sections",
          arguments: '{"section_id":"demo"}',
        },
      };
      return new Response(
        packet({ role: "assistant", tool_calls: [tool] }) +
          packet({}, "tool_calls") +
          'data: {"choices":[],"usage":{"prompt_tokens":50,"completion_tokens":12,"total_tokens":62}}\n\ndata: [DONE]\n\n',
        { headers: streamHeaders },
      );
    }
    assert.equal(calls, 2);
    assert.equal(body.tool_choice, "none");
    assert.ok(options.body.includes("MINT-47"));
    return new Response(
      new ReadableStream({
        start(controller) {
          controller.enqueue(
            Buffer.from(packet({ role: "assistant", content: "MINT" })),
          );
          const timer = setTimeout(() => controller.close(), 1800);
          options.signal.addEventListener(
            "abort",
            () => {
              clearTimeout(timer);
              controller.error(new DOMException("cancelled", "AbortError"));
            },
            { once: true },
          );
        },
      }),
      { headers: streamHeaders },
    );
  });
  assert.equal(calls, 2);
  assert.equal(result.outcome, "aborted");
  assert.equal(result.tools, 1);
  assert.equal(result.late, 0);
  assert.equal(result.transportAborted, true);
  const records = JSON.parse(readFileSync(b.path, "utf8"));
  assert.equal(records.length, 2);
  assert.equal(records[0].charged, 196);
  assert.deepEqual(records[0].tokens, { input: 50, output: 12 });
  assert.equal(records[1].charged, undefined);
  assert.ok(!JSON.stringify([result, records]).includes(fakeKey));
});
test("401 classified without response or key in log", async () => {
  const b = ledger();
  const result = await probe(fakeKey, b, async () =>
    Response.json({ error: { message: fakeKey } }, { status: 401 }),
  );
  assert.equal(result.outcome, "auth");
  assert.ok(!JSON.stringify(result).includes(fakeKey));
  assert.ok(!readFileSync(b.path, "utf8").includes(fakeKey));
});
test("pi does not send if budget is insufficient", async () => {
  let count = 0;
  const result = await probe(fakeKey, ledger(1), async () => {
    count++;
  });
  assert.equal(count, 0);
  assert.equal(result.outcome, "budget");
});

test("missing key produces no request or reservation", async () => {
  const b = ledger();
  let count = 0;
  const result = await probe("", b, async () => {
    count++;
  });
  assert.equal(count, 0);
  assert.equal(result.outcome, "missing_key");
  assert.throws(() => readFileSync(b.path), { code: "ENOENT" });
});

test("model account balance error receives a separate classification", async () => {
  const b = ledger();
  const result = await probe(fakeKey, b, async () =>
    Response.json(
      { error: { message: "insufficient balance" } },
      { status: 402 },
    ),
  );
  assert.equal(result.outcome, "balance");
  assert.equal(result.requests, 1);
});

test("a provider cannot execute a second read even if it ignores tool_choice", async () => {
  let calls = 0;
  const result = await probe(fakeKey, ledger(), async () => {
    const tool = {
      index: 0,
      id: "call_" + ++calls,
      type: "function",
      function: {
        name: "read_document_sections",
        arguments: '{"section_id":"demo"}',
      },
    };
    return new Response(
      packet({ role: "assistant", tool_calls: [tool] }) +
        packet({}, "tool_calls") +
        "data: [DONE]\n\n",
      { headers: streamHeaders },
    );
  });
  assert.equal(calls, 2);
  assert.equal(result.tools, 1);
  assert.equal(result.outcome, "tool_limit");
});
