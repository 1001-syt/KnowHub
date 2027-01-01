import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Budget } from "../agent-runtime/src/probe/budget.mjs";
import { reservePair, balance } from "./trial_budget.mjs";
test("297 pair and retries use a single reservation", async () => {
  const path = join(mkdtempSync(join(tmpdir(), "trial-")), "ledger.json");
  const budget = new Budget(path, 40);
  const policy = {
    question: true,
    model: true,
    sources: [{ id: 1, category: "code", allowed: true }],
  };
  let calls = 0;
  const run = (id, authorization, unit = 10) =>
    reservePair(budget, id, authorization, unit, 1, () => {
      calls++;
    });
  await assert.rejects(run("blocked", { ...policy, question: false }));
  await assert.rejects(run("blocked", { ...policy, sources: [] }));
  await assert.rejects(run("cost", policy, 11));
  assert.equal(calls, 0);
  const outcomes = await Promise.allSettled([
    run("a", policy),
    run("b", policy),
  ]);
  if (calls !== 1) throw outcomes[0].reason;
  assert.equal(calls, 1);
  const rows = JSON.parse(readFileSync(path));
  assert.deepEqual(balance(rows, 40), { used: 0, reserved: 40, available: 0 });
  budget.settle(rows[0].id, 12);
  assert.equal(balance(JSON.parse(readFileSync(path)), 40).available, 28);
});
