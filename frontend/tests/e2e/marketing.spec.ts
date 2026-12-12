import { expect, test } from "@playwright/test";
import { installApiMocks } from "./fixtures";

test.beforeEach(async ({ page }) => {
  await installApiMocks(page);
});

test("landing page is shown to signed-out visitors", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: /Hear every guest/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Start free/ }).first()).toBeVisible();
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Pricing" }).click();
  await expect(page).toHaveURL(/#\/pricing$/);
  await expect(page.getByRole("heading", { level: 1, name: "Simple pricing for every kitchen" })).toBeVisible();
});

test("sign in link opens the existing login screen", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("banner").getByRole("link", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
  await page.getByRole("link", { name: /Back to home/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Hear every guest/ })).toBeVisible();
});

test("pricing billing toggle switches Pro price", async ({ page }) => {
  await page.goto("/#/pricing");
  await expect(page.getByTestId("price-pro")).toContainText("$49");
  const annual = page.getByRole("button", { name: /Annual/ });
  await annual.click();
  await expect(page.getByTestId("price-pro")).toContainText("$39");
  await expect(page.getByTestId("price-free")).toContainText("$0");
  await expect(page).toHaveURL(/#\/pricing\?billing=annual$/);
  await expect(annual).toBeFocused();
  await page.getByRole("link", { name: "Start 14-day Pro trial" }).click();
  await expect(page.getByRole("heading", { name: "Start with gather" })).toBeVisible();
  await page.goBack();
  await expect(annual).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Billed $468 yearly", { exact: true })).toBeInViewport();
});

test("the landing comparison link scrolls and focuses the pricing table heading", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Compare all plan features" }).press("Enter");
  const comparison = page.getByRole("heading", { name: "Compare plans" });
  await expect(comparison).toBeFocused();
  await expect(comparison).toBeInViewport();
  await expect(page.getByRole("table", { name: "Compare plans" })).toBeInViewport();
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Pricing" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Simple pricing for every kitchen" })).toBeFocused();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
});

test("both plans can be compared on a phone and public pages reflow at 320 pixels", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/pricing");
  await expect(page.getByTestId("price-free")).toBeInViewport();
  await expect(page.getByTestId("price-pro")).toBeInViewport();
  await expect(page.getByRole("link", { name: "Start 14-day Pro trial" })).toBeInViewport();
  await page.setViewportSize({ width: 320, height: 720 });
  const hasHorizontalOverflow = () => page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  await expect.poll(hasHorizontalOverflow).toBe(false);
  await page.goto("/#/");
  await expect(page.getByRole("heading", { level: 1, name: /Hear every guest/ })).toBeVisible();
  await expect.poll(hasHorizontalOverflow).toBe(false);
});

test("account step validates required fields", async ({ page }) => {
  await page.goto("/#/signup?plan=free");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Enter your full name.")).toBeVisible();
  await expect(page.getByText("Enter a valid work email.")).toBeVisible();
  await expect(page.getByText("Password must be at least 8 characters.")).toBeVisible();
});

async function fillAccount(page: import("@playwright/test").Page) {
  await page.getByLabel("Full name").fill("Jamie Rivera");
  await page.getByLabel("Work email").fill("jamie@example.com");
  await page.getByLabel("Restaurant name").fill("Hearth & Honey");
  await page.getByLabel("Password").fill("demo-password-1");
  await page.getByRole("button", { name: "Continue" }).click();
}

test("free signup completes without payment and stores the mocked plan", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("banner").getByRole("link", { name: "Start free" }).click();
  await fillAccount(page);
  await expect(page.getByRole("radio", { name: /Free/ })).toBeChecked();
  await page.getByRole("button", { name: "Create free account" }).click();
  await expect(page.getByRole("heading", { name: /You're all set, Jamie/ })).toBeVisible();
  await expect(page.getByText("Hearth & Honey is on the Free plan.")).toBeVisible();

  const [stored] = await page.evaluate(() => JSON.parse(window.localStorage.getItem("gather-demo-accounts") ?? "[]"));
  expect(stored).toMatchObject({ planId: "free", email: "jamie@example.com", trialEndsAt: null });
  expect(stored).not.toHaveProperty("password");
  expect(stored.passwordHash).not.toContain("demo-password-1");

  await page.getByRole("button", { name: "Continue to sign in" }).click();
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
});

test("pro signup goes through mocked checkout and starts a trial", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Billed $468 yearly, or $49 billed monthly")).toBeVisible();
  await page.getByRole("link", { name: "Start 14-day Pro trial" }).click();
  await expect(page.getByText(/Your account is stored in this browser/)).toBeVisible();
  await fillAccount(page);
  await expect(page.getByRole("radio", { name: /Pro/ })).toBeChecked();
  await page.getByRole("button", { name: "Continue to payment" }).click();
  await expect(page.getByText(/Demo mode:/)).toBeVisible();
  await expect(page.getByText("$39/mo, billed $468/yr")).toBeVisible();
  await page.getByRole("button", { name: "Confirm subscription" }).click();
  await expect(page.getByText(/Your Pro trial for Hearth & Honey is active until/)).toBeVisible();

  const [stored] = await page.evaluate(() => JSON.parse(window.localStorage.getItem("gather-demo-accounts") ?? "[]"));
  expect(stored).toMatchObject({ planId: "pro", billing: "annual" });
  expect(stored.trialEndsAt).toBeTruthy();
});
