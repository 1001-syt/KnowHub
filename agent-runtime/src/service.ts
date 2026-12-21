import { command } from "./execution.mjs";
import { authenticate } from "./internal.js";
import { createServer } from "node:http";
import { z } from "zod";
import { probe } from "./probe/pi.mjs";
import { Budget } from "./probe/budget.mjs";

const config = z.strictObject({
  provider: z.literal("deepseek"),
  address: z.literal("https://api.deepseek.com"),
  model: z.literal("deepseek-flash"),
  key: z.string().min(1).max(512),
});
export function serve(budget: Budget, send = globalThis.fetch) {
  const server = createServer(async (req, res) => {
    if (req.method === "GET" && req.url === "/health/live") {
      res
        .writeHead(200, { "Content-Type": "application/json" })
        .end(JSON.stringify({ status: "ok" }));
      return;
    }
    if (
      req.method !== "POST" ||
      (req.url !== "/internal/check" &&
        req.url !== "/internal/probe" &&
        req.url !== "/internal/run")
    ) {
      res
        .writeHead(404, { "Content-Type": "application/json" })
        .end(JSON.stringify({ error: { code: "not_found" } }));
      return;
    }
    let auth;
    try {
      const chunks: Buffer[] = [];
      let size = 0;
      for await (const chunk of req) {
        size += chunk.length;
        if (size > (req.url === "/internal/run" ? 262144 : 65536))
          throw Error();
        chunks.push(chunk);
      }
      auth = authenticate(Buffer.concat(chunks), req.url);
    } catch {
      res.writeHead(401).end();
      return;
    }
    if (req.url === "/internal/check") {
      res.end(auth.reply({ ok: true }));
      return;
    }
    try {
      if (req.url === "/internal/run") {
        res.end(
          auth.reply(command(auth.scope, auth.payload, config, budget, send)),
        );
        return;
      }
      const settings = config.parse(auth.payload);
      if (auth.scope.project_id !== "system" || auth.scope.revision !== "0")
        throw Error();
      const report = await probe(settings.key, budget, send);
      res.end(auth.reply(report));
    } catch {
      res.end(
        auth.reply(
          req.url === "/internal/run"
            ? { error: "service" }
            : { outcome: "service" },
        ),
      );
    }
  });
  const host = process.env.KH_CONTAINER === "1" ? "0.0.0.0" : "127.0.0.1";
  server.listen(Number(process.env.PORT ?? 8787), host, () => {
    const address = server.address();
    if (address && typeof address !== "string")
      console.log("http://" + host + ":" + address.port);
  });
}
