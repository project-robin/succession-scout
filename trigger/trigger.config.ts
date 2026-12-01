import { defineConfig } from "@trigger.dev/sdk/v3";

export default defineConfig({
  project: "successionscout",
  runtime: "node",
  logLevel: "info",
  maxDuration: 900,
  retries: {
    enabledInDev: true,
    default: {
      maxAttempts: 3,
      minTimeoutInMs: 1000,
      maxTimeoutInMs: 15000,
      factor: 2,
    },
  },
  dirs: ["./src/trigger"],
});
