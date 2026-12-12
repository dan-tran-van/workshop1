import { expect, test, type Page } from "@playwright/test";
import { installApiMocks } from "./fixtures";

/**
 * End-to-end user flow: subscribe → register → login → check quota.
 * Signup, login and the workspace are all browser-only demo mocks (no backend).
 */

const PASSWORD = "demo-password-1";

test.beforeEach(async ({ page }) => {
  await installApiMocks(page);
});

async function register(page: Page, email: string) {
  await page.getByLabel("Full name").fill("Jamie Rivera");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Restaurant name").fill("Hearth & Honey");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
}

async function signIn(page: Page, email: string, password = PASSWORD) {
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
  await page.getByRole("textbox", { name: "Email" }).fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

async function openPlanUsage(page: Page) {
  await page.getByRole("button", { name: "Plan & usage" }).click();
  await expect(page.getByRole("heading", { name: "Usage this month" })).toBeVisible();
}

async function analyze(page: Page) {
  const button = page.getByRole("button", { name: /^(Analyze reviews|Refresh analysis)$/ });
  await button.click();
  await expect(page.getByRole("button", { name: "Refresh analysis" })).toBeEnabled();
}

test("free tier: subscribe, register, log in and hit every quota", async ({ page }) => {
  const email = "free-owner@example.com";

  // Subscribe from the landing page.
  await page.goto("/");
  await page.getByRole("banner").getByRole("link", { name: "Start free" }).click();
  await register(page, email);
  await page.getByRole("button", { name: "Create free account" }).click();
  await expect(page.getByRole("heading", { name: /You're all set/ })).toBeVisible();
  await page.getByRole("button", { name: "Continue to sign in" }).click();

  // Wrong password is rejected, then the right one opens the demo workspace.
  await signIn(page, email, "wrong-password");
  await expect(page.getByText("Invalid email or password.")).toBeVisible();
  await signIn(page, email);
  await expect(page.locator(".plan-badge")).toHaveText("Free plan");
  await expect(page.getByRole("button", { name: /Hearth & Honey/ }).first()).toBeVisible();

  // Starting quota.
  await openPlanUsage(page);
  await expect(page.getByTestId("current-plan")).toHaveText("Free");
  await expect(page.getByTestId("usage-locations")).toContainText("1 / 1");
  await expect(page.getByTestId("usage-reviews")).toContainText("0 / 100");

  const originalViewport = page.viewportSize()!;
  for (const width of [903, 390]) {
    await page.setViewportSize({ width, height: 901 });
    const layout = await page.locator(".plan-usage-page").evaluate((container) => {
      const summary = container.querySelector(".plan-summary-panel")!.getBoundingClientRect();
      const copy = container.querySelector(".plan-summary-panel > div")!.getBoundingClientRect();
      const upgrade = container.querySelector(".plan-summary-actions")!.getBoundingClientRect();
      const list = container.querySelector(".plan-feature-list")!;
      const featuresPanel = list.closest("section")!;
      const features = featuresPanel.getBoundingClientRect();
      const heading = featuresPanel.querySelector("h2")!.getBoundingClientRect();
      const featureList = list.getBoundingClientRect();
      return {
        summaryInset: copy.left - summary.left,
        upgradeInset: summary.right - upgrade.right,
        upgradeBelowCopy: upgrade.top >= copy.bottom,
        featureInset: featureList.left - features.left,
        featureBottomInset: features.bottom - featureList.bottom,
        headingOffset: featureList.left - heading.left,
      };
    });
    expect(layout.summaryInset).toBeGreaterThanOrEqual(16);
    expect(layout.upgradeInset).toBeGreaterThanOrEqual(16);
    expect(layout.featureInset).toBeGreaterThanOrEqual(16);
    expect(layout.featureBottomInset).toBeGreaterThanOrEqual(16);
    expect(Math.abs(layout.headingOffset)).toBeLessThanOrEqual(1);
    expect(layout.upgradeBelowCopy).toBe(width === 390);
  }
  await page.setViewportSize(originalViewport);
  await expect(page.getByRole("button", { name: "Upgrade to Pro" })).toBeVisible();
  await page.getByRole("button", { name: "Upgrade to Business" }).click();
  const businessDialog = page.getByRole("dialog", { name: "Upgrade to Business" });
  await expect(businessDialog).toContainText("Your Free plan resumes after the trial.");
  await businessDialog.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByTestId("current-plan")).toHaveText("Free");

  // Two analyses of 40 reviews fit in the 100-review monthly quota; the third does not.
  await page.getByRole("button", { name: "Overview" }).click();
  await analyze(page);
  await analyze(page);
  await page.getByRole("button", { name: "Refresh analysis" }).click();
  const dialog = page.getByRole("dialog", { name: "Upgrade to Pro" });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("only 20 of your 100 monthly reviews are left");
  await dialog.getByRole("button", { name: "Not now" }).click();

  await openPlanUsage(page);
  await expect(page.getByTestId("usage-reviews")).toContainText("80 / 100");

  // Location quota: the Free plan already has its one location.
  await page.getByRole("button", { name: "Add restaurant" }).click();
  await expect(dialog).toContainText("location limit on the Free plan");
  await dialog.getByRole("button", { name: "Not now" }).click();

  // Pro-only feature is locked.
  await page.getByRole("button", { name: "Market comparison" }).click();
  await expect(page.getByRole("heading", { name: "Market comparison is a Pro feature" })).toBeVisible();

  // Upgrade unlocks it and lifts the limits.
  await page.getByRole("region", { name: "Market comparison locked" }).getByRole("button", { name: "Upgrade to Pro" }).click();
  await expect(page.getByRole("heading", { name: "Market comparison is a Pro feature" })).toHaveCount(0);
  await expect(page.locator(".plan-badge")).toHaveText("Pro trial");
  await openPlanUsage(page);
  await expect(page.getByTestId("usage-reviews")).toContainText("80 used · Unlimited");
  await expect(page.getByTestId("usage-locations")).toContainText("1 / 10");
});

test("pro tier: subscribe, register, log in and use Pro quota", async ({ page }) => {
  const email = "pro-owner@example.com";

  await page.clock.install({ time: new Date("2026-05-12T12:00:00Z") });
  await page.goto("/#/pricing");
  await page.getByRole("button", { name: /Annual/ }).click();
  await page.getByRole("link", { name: "Start 14-day Pro trial" }).click();
  await register(page, email);
  await page.getByRole("button", { name: "Continue to payment" }).click();
  await page.getByRole("button", { name: "Confirm subscription" }).click();
  await expect(page.getByText(/Your Pro trial for Hearth & Honey is active until/)).toBeVisible();
  await page.getByRole("button", { name: "Continue to sign in" }).click();

  await signIn(page, email);
  await expect(page.locator(".plan-badge")).toHaveText("Pro trial");

  await openPlanUsage(page);
  await expect(page.getByTestId("current-plan")).toHaveText("Pro trial");
  await expect(page.getByTestId("usage-locations")).toContainText("1 / 10");
  await expect(page.getByTestId("usage-reviews")).toContainText("0 used · Unlimited");

  // Three analyses (120 reviews) would exceed Free, but Pro is unlimited.
  await page.getByRole("button", { name: "Overview" }).click();
  await analyze(page);
  await analyze(page);
  await analyze(page);
  await expect(page.getByRole("dialog", { name: "Upgrade to Pro" })).toHaveCount(0);

  // Pro can add a second location.
  await page.getByRole("button", { name: "Add restaurant" }).click();
  const addDialog = page.getByRole("dialog", { name: "Add a restaurant" });
  await addDialog.getByLabel("Restaurant name").fill("Hearth & Honey Riverside");
  await addDialog.getByLabel("Google Place ID").fill("demo-riverside");
  await addDialog.getByRole("button", { name: "Add restaurant" }).click();
  await expect(addDialog).toHaveCount(0);

  await openPlanUsage(page);
  await expect(page.getByTestId("usage-locations")).toContainText("2 / 10");
  await expect(page.getByTestId("usage-reviews")).toContainText("120 used · Unlimited");

  // Market comparison is unlocked.
  await page.getByRole("button", { name: "Market comparison" }).click();
  await expect(page.getByRole("heading", { name: "Market comparison is a Pro feature" })).toHaveCount(0);
  await expect(page.getByText("Saffron Table").first()).toBeVisible();

  await openPlanUsage(page);
  const readAccount = () => page.evaluate(() => JSON.parse(window.localStorage.getItem("gather-demo-accounts") ?? "[]")[0]);
  const pro = await readAccount();
  await expect(page.getByRole("button", { name: "Upgrade to Pro" })).toHaveCount(0);
  await page.getByRole("button", { name: "Upgrade to Business" }).click();
  const businessDialog = page.getByRole("dialog", { name: "Upgrade to Business" });
  await expect(businessDialog).toContainText("Your Pro plan resumes after the trial.");
  await businessDialog.getByRole("button", { name: "Start 3-day trial" }).click();
  await expect(page.getByTestId("current-plan")).toHaveText("Business trial");
  await expect(page.getByRole("button", { name: "Upgrade to Business" })).toHaveCount(0);
  await page.clock.fastForward(3 * 86_400_000);
  await expect(page.getByTestId("current-plan")).toHaveText("Pro trial");
  expect(await readAccount()).toMatchObject({ planId: "pro", billing: "annual", trialEndsAt: pro.trialEndsAt });
});

test("demo session survives a reload and signs out cleanly", async ({ page }) => {
  const email = "reload@example.com";
  await page.goto("/#/signup?plan=free");
  await register(page, email);
  await page.getByRole("button", { name: "Create free account" }).click();
  await page.getByRole("button", { name: "Continue to sign in" }).click();
  await signIn(page, email);
  await expect(page.locator(".plan-badge")).toHaveText("Free plan");

  await page.reload();
  await expect(page.locator(".plan-badge")).toHaveText("Free plan");

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
});
