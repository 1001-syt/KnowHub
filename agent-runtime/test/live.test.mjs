import { test } from "node:test";
import { strict as assert } from "node:assert";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createInterface } from "node:readline";

test(
  "compiled ESM starts with no database or document configuration",
  { timeout: 60000 },
  async () => {
    const pkg = JSON.parse(
      await readFile(new URL("../package.json", import.meta.url), "utf8"),
    );
    assert.equal(
      pkg.dependencies["@earendil-works/pi-agent-core"],
      pkg.dependencies["@earendil-works/pi-ai"],
    );
    const child = spawn(process.execPath, ["dist/main.js"], {
      env: { SystemRoot: process.env.SystemRoot, PORT: "0" },
      stdio: ["ignore", "pipe", "inherit"],
    });
    const closed = once(child, "exit");
    const lines = createInterface({ input: child.stdout });
    try {
      const line = await Promise.race([
        once(lines, "line"),
        closed.then(() => {
          throw new Error("startup failed");
        }),
      ]);
      const origin = line[0];
      assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
      const res = await fetch(origin + "/health/live");
      assert.equal(res.status, 200);
      assert.deepEqual(await res.json(), { status: "ok" });
      assert.equal((await fetch(origin + "/tools")).status, 404);
      assert.equal(
        (await fetch(origin + "/health/live", { method: "POST" })).status,
        404,
      );
    } finally {
      lines.close();
      child.kill();
      await closed;
    }
  },
);
