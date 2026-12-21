import { fileURLToPath } from "node:url";
import { Budget } from "./budget.mjs";
import { probe } from "./pi.mjs";

const path = fileURLToPath(
  new URL("../../../.local/deepseek-costs.json", import.meta.url),
);
try {
  const report = await probe(process.env.DEEPSEEK_API_KEY, new Budget(path));
  console.log(JSON.stringify(report));
  if (report.outcome !== "aborted") process.exitCode = 2;
} catch {
  console.error("Live probe failed. Check prerequisites and ledger.");
  process.exitCode = 1;
}
