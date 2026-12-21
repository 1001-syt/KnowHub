import { fileURLToPath } from "node:url";
import { Agent } from "@earendil-works/pi-agent-core";
import { PI_AI_VERSION } from "@earendil-works/pi-ai";
import { Budget } from "./probe/budget.mjs";
import { serve } from "./service.js";
if (typeof Agent !== "function" || !PI_AI_VERSION)
  throw Error("Incompatible pi exports");
serve(
  new Budget(
    fileURLToPath(new URL("../../.local/deepseek-costs.json", import.meta.url)),
  ),
);
