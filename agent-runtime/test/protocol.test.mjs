import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { parseMessage } from "../dist/protocol.js";
import { contractRevision } from "../../contracts/revision.ts";

const cases = JSON.parse(
  readFileSync(new URL("../../contracts/cases.json", import.meta.url), "utf8"),
);
for (const [i, value] of cases.valid.entries()) {
  test("accept " + value.kind + i, () => {
    assert.equal(value.version, String(contractRevision));
    assert.deepEqual(parseMessage(Buffer.from(JSON.stringify(value))), value);
  });
}
for (const [i, value] of cases.invalid.entries()) {
  test("reject " + i, () =>
    assert.throws(() => parseMessage(Buffer.from(JSON.stringify(value)))),
  );
}
test("byte limit, malformed JSON and invalid UTF-8", () => {
  const raw = Buffer.from(JSON.stringify(cases.valid[5]));
  const exact = Buffer.concat([raw, Buffer.alloc(65536 - raw.length, 32)]);
  assert.ok(parseMessage(exact));
  for (const bytes of [
    Buffer.concat([exact, Buffer.from(" ")]),
    Buffer.from([255]),
    Buffer.from("{"),
  ]) {
    assert.throws(() => parseMessage(bytes));
  }
});
