import { expect, test } from "@playwright/test";

const email = process.env.E2E_RECRUITER_EMAIL;
const password = process.env.E2E_RECRUITER_PASSWORD;

test("an anonymous visitor is sent to the sign-in page", async ({ page }) => {
  await page.goto("/admin/users");
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("a wrong password shows a generic message", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Work email").fill("nobody@leadic.example");
  await page.locator("input[autocomplete=current-password]").fill("Wrong-Password-1");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText("Email or password is incorrect");
});

test.describe("recruiter journey", () => {
  test.skip(!email || !password, "set E2E_RECRUITER_EMAIL and E2E_RECRUITER_PASSWORD");

  test("signs in, cannot see administration, signs out", async ({ page }) => {
    await page.goto("/login");
    await page.getByLabel("Work email").fill(email!);
    await page.locator("input[autocomplete=current-password]").fill(password!);
    await page.getByRole("button", { name: "Sign in" }).click();

    await expect(page.getByRole("heading", { level: 1 })).toContainText(/Good (morning|afternoon|evening)/);
    await expect(page.getByRole("link", { name: "Users" })).toHaveCount(0);

    await page.goto("/admin/audit");
    await expect(page.getByText("does not include access")).toBeVisible();

    await page.getByRole("button", { name: "Account menu" }).click();
    await page.getByRole("menuitem", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login$/);
  });
});
