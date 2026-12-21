import { defineConfig } from "@playwright/test";

export default defineConfig({
  timeout: 90000,
  testDir: "e2e",
  use: {
    channel: process.env.PW_CHANNEL,
    ignoreHTTPSErrors: process.env.KH_HTTPS_TEST === "1",
  },
});
