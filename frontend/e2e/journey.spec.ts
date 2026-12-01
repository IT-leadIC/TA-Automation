import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

/**
 * The main hiring journey in a real browser against the real API and database, seeded by
 * backend/scripts/e2e_seed.py. Runs in CI (job "e2e"); locally it needs the stack running.
 */
const PASSWORD = process.env.E2E_PASSWORD ?? "";
const RECRUITER = process.env.E2E_RECRUITER_EMAIL ?? "";
const MANAGER = process.env.E2E_MANAGER_EMAIL ?? "";
const CODES = (process.env.E2E_RECOVERY_CODES ?? "").split(",").filter(Boolean);
const SEEDED = Boolean(PASSWORD && RECRUITER && MANAGER && CODES.length >= 3);

test.describe.configure({ mode: "serial" });
test.skip(!SEEDED, "needs the seeded E2E stack (see backend/scripts/e2e_seed.py)");

async function signIn(page: Page, email: string, recovery?: string) {
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.locator("input[autocomplete=current-password]").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  if (recovery) {
    await page.getByRole("button", { name: "Lost your phone? Use a recovery code" }).click();
    await page.getByLabel("Recovery code").fill(recovery);
    await page.getByRole("button", { name: /Verify|Continue|Sign in/ }).click();
  }
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/Good (morning|afternoon|evening)/);
}

async function noSeriousAccessibilityProblems(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).disableRules(["color-contrast"]).analyze();
  const serious = result.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id} on ${page.url()}: ${v.nodes.map((x) => x.html.slice(0, 160)).join(" | ")}`)).toEqual([]);
}

test("a recruiter adds a candidate, screens them and asks for shortlist approval", async ({ page }) => {
  await signIn(page, RECRUITER);
  await expect(page.getByText("Strong AI matches")).toBeVisible(); // their own dashboard
  await noSeriousAccessibilityProblems(page);

  await page.goto("/candidates/new");
  await page.getByLabel("Full name").fill("Kiran Rao");
  await page.getByLabel("Email").fill("kiran.rao@example.com");
  await page.getByLabel("Mobile").fill("9876543210");
  await page.getByLabel("Current title").fill("STA Engineer");
  await page.getByRole("button", { name: "Add candidate" }).click();
  await expect(page.getByRole("heading", { name: "Kiran Rao" })).toBeVisible();
  await noSeriousAccessibilityProblems(page);

  await page.goto("/requirements");
  await page.getByRole("link", { name: "Senior STA Engineer" }).first().click();
  await page.getByRole("button", { name: "Add candidate" }).click();
  const add = page.getByRole("dialog");
  await add.getByLabel("Candidate").fill("Kiran");
  await page.getByRole("option", { name: /Kiran Rao/ }).click();
  await add.getByRole("button", { name: "Add" }).click();
  await expect(page.getByText("Kiran Rao").first()).toBeVisible();

  await page.getByRole("button", { name: "Open" }).first().click();
  const drawer = page.getByRole("dialog");
  await drawer.getByLabel("Notes").fill("Strong STA background, 30 days notice");
  await drawer.getByRole("button", { name: "Save screening" }).click();
  await expect(drawer.getByText("Strong STA background, 30 days notice")).toBeVisible();
  await drawer.getByRole("tab", { name: "Client" }).click();
  await drawer.getByRole("button", { name: "Request shortlist approval" }).click();
  await expect(drawer.getByText("Pending")).toBeVisible();
});

test("the manager approves the shortlist and reads the reports", async ({ page }) => {
  await signIn(page, MANAGER, CODES[1]);
  await page.getByRole("link", { name: "Approvals" }).click();
  await expect(page.getByText("Kiran Rao").first()).toBeVisible();
  await noSeriousAccessibilityProblems(page);
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Nothing is waiting for you.")).toBeVisible();

  await page.goto("/reports?report=conversion");
  await expect(page.getByRole("cell", { name: "Shortlisted", exact: true })).toBeVisible();
  const excel = page.getByRole("link", { name: "Excel" });
  await expect(excel).toHaveAttribute("href", /\/api\/v1\/reports\/conversion\/export\?format=xlsx/);
  const download = page.waitForEvent("download");
  await excel.click();
  expect((await download).suggestedFilename()).toMatch(/^leadic-conversion-\d{8}-\d{8}\.xlsx$/);
  await noSeriousAccessibilityProblems(page);
});

test("the recruiter is told the shortlist was approved", async ({ page }) => {
  await signIn(page, RECRUITER);
  await page.getByRole("button", { name: /Notifications, \d+ unread/ }).click();
  await expect(page.getByText("Shortlist approved: Kiran Rao for Senior STA Engineer")).toBeVisible();
});
