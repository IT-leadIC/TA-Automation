import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against a running stack (API + database + this SPA).
 *   E2E_BASE_URL            default http://localhost:5173 (vite dev server proxying the API)
 *   E2E_RECRUITER_EMAIL / E2E_RECRUITER_PASSWORD   a test recruiter account
 * Tests that need an account skip when the variables are not set.
 */
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  retries: 0,
  // In CI, failures also become check-run annotations ("github" reporter).
  reporter: process.env.CI ? [["github"], ["list"], ["html", { open: "never" }]] : [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5173",
    trace: "retain-on-failure",
    locale: "en-IN",
    timezoneId: "Asia/Kolkata",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
