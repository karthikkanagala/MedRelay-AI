import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  timeout: 180000,
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:5173",
    ...(process.env.CI ? {} : { channel: "chrome" }),
    headless: true,
  },
  retries: 0,
});
