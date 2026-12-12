import { expect, test } from "@playwright/test";
import { installApiMocks } from "./fixtures";

test.beforeEach(async ({ page }) => {
  await installApiMocks(page);
});

test("landing page is shown to signed-out visitors", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: /Hear every guest/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Start free/ }).first()).toBeVisible();
  const teasers = page.locator(".mk-teaser-grid");
  await expect(teasers.getByRole("article")).toHaveCount(3);
  for (const [name, price] of [["Free", 0], ["Pro", 49], ["Business", 149]]) {
    await expect(teasers.getByRole("article", { name: `${name} plan` })).toContainText(`$${price}/mo`);
  }
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Pricing" }).click();
  await expect(page).toHaveURL(/#\/pricing$/);
  await expect(page.getByRole("heading", { level: 1, name: "Simple pricing for every kitchen" })).toBeVisible();
});

test("landing Business price matches the live comparison and opens its trial", async ({ page }) => {
  await page.route("**/plans", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    await route.fulfill({
      headers: { "access-control-allow-origin": "*" },
      json: { plans: [{ plan: "BUSINESS", price_usd_per_month: 159, competitor_limit: null, features: [], quotas: [] }] },
    });
  });
  await page.goto("/");
  const business = page.getByRole("article", { name: "Business plan" });
  await expect(business).toContainText("$159/mo");
  await business.getByRole("link", { name: "Start 3-day trial" }).click();
  await fillAccount(page);
  await expect(page.getByRole("radio", { name: /Business.*159/ })).toBeChecked();
  await page.goto("/#/pricing?section=compare");
  await expect(page.getByRole("columnheader", { name: "Business $159/mo" })).toBeVisible();
});

test("landing hero and review bars respect reduced motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/");
  const intro = page.locator(".mk-hero-copy");
  const firstBar = page.locator(".mk-mock-bar i").first();
  await expect(intro).toHaveCSS("animation-name", "mk-landing-enter");
  await expect(firstBar).toHaveCSS("animation-name", "mk-landing-bar-fill");

  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(intro).toHaveCSS("animation-name", "none");
  await expect(firstBar).toHaveCSS("animation-name", "none");
  await expect(page.getByRole("link", { name: "See pricing" })).toBeVisible();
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
  await expect(page.getByTestId("price-business")).toContainText("$149/mo");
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

test("the comparison shows all three tiers and published quotas when the catalogue is unavailable", async ({ page }) => {
  await page.goto("/#/pricing?section=compare");
  const table = page.getByRole("table", { name: "Compare plans" });
  await expect(table.getByRole("columnheader")).toHaveText(["Feature", "Free $0", "Pro $49/mo", "Business $149/mo"]);
  const expectedRows = [
    ["Analyses / month", "5", "300", "Unlimited"],
    ["Pinned or manual competitors", "2", "15", "Unlimited"],
    ["Competitive set + gap table", "Yes", "Yes", "Yes"],
    ["Gap explanations / month", "No", "100", "Unlimited"],
    ["Manager chat / month", "No", "500", "Unlimited"],
    ["Playbook refreshes / month", "No", "30", "Unlimited"],
    ["Price-Power Radar, Strike Alerts", "No", "Yes", "Yes"],
    ["Text-to-speech", "No", "Yes", "Yes"],
    ["Social visuals / month", "No", "5", "3,000 (about 100 a day)"],
  ];
  for (const [label, ...values] of expectedRows) {
    const row = table.getByRole("row").filter({ has: page.getByRole("rowheader", { name: label, exact: true }) });
    await expect(row.getByRole("cell")).toHaveText(values);
  }
});

test("the comparison uses current prices and quotas from the public catalogue", async ({ page }) => {
  await page.route("**/plans", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    await route.fulfill({
      headers: { "access-control-allow-origin": "*" },
      json: { plans: [{
        plan: "BUSINESS", price_usd_per_month: 159, competitor_limit: null,
        features: [], quotas: [{ metric: "playbook_media", limit: 3_600 }],
      }] },
    });
  });
  await page.goto("/#/pricing?billing=annual&section=compare");
  const business = page.getByRole("article", { name: "Business plan" });
  await expect(business.getByTestId("price-business")).toHaveText("$159/mo");
  await expect(page.getByRole("heading", { name: "Compare plans" })).toBeFocused();
  const table = page.getByRole("table", { name: "Compare plans" });
  await expect(table.getByRole("columnheader", { name: "Business $159/mo" })).toBeVisible();
  await expect(table.getByRole("cell", { name: "3,600 (about 120 a day)" })).toBeVisible();
  await business.getByRole("link", { name: "Start 3-day trial" }).click();
  await fillAccount(page);
  await expect(page.getByRole("radio", { name: /Business.*159/ })).toBeChecked();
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
  const tableHasHorizontalOverflow = () => page.getByRole("table", { name: "Compare plans" }).evaluate((table) => {
    const scroller = table.parentElement!;
    return scroller.scrollWidth > scroller.clientWidth;
  });
  await expect.poll(tableHasHorizontalOverflow).toBe(false);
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
  await expect(page.getByRole("article", { name: "Pro plan" })).toContainText("$49/mo");
  await page.getByRole("link", { name: "Start 14-day Pro trial" }).click();
  await expect(page.getByText(/Your account is stored in this browser/)).toBeVisible();
  await fillAccount(page);
  await expect(page.getByRole("radio", { name: /Pro/ })).toBeChecked();
  await page.getByRole("button", { name: "Continue to payment" }).click();
  await expect(page.getByText(/Demo mode:/)).toBeVisible();
  await expect(page.getByRole("definition").filter({ hasText: /^\$49\/mo$/ })).toBeVisible();
  await expect(page.getByRole("definition").filter({ hasText: "Pro (monthly)" })).toBeVisible();
  await page.getByRole("button", { name: "Confirm subscription" }).click();
  await expect(page.getByText(/Your Pro trial for Hearth & Honey is active until/)).toBeVisible();

  const [stored] = await page.evaluate(() => JSON.parse(window.localStorage.getItem("gather-demo-accounts") ?? "[]"));
  expect(stored).toMatchObject({ planId: "pro", billing: "monthly" });
  expect(stored.trialEndsAt).toBeTruthy();
});

test("Business starts a 3-day demo trial and switches to Free when it expires", async ({ page }) => {
  const threeDays = 3 * 86_400_000;
  await page.clock.install({ time: new Date("2026-05-12T12:00:00Z") });
  await page.goto("/#/pricing?billing=annual");
  const business = page.getByRole("article", { name: "Business plan" });
  await business.getByRole("link", { name: "Start 3-day trial" }).click();
  await fillAccount(page);
  await expect(page.getByRole("radio", { name: /Business/ })).toBeChecked();
  await expect(page.getByRole("group", { name: "Billing cycle" })).toHaveCount(0);
  await page.getByRole("button", { name: "Review trial" }).click();
  await expect(page.getByRole("heading", { name: "Confirm your Business trial" })).toBeVisible();
  await expect(page.getByText("3 days", { exact: true })).toBeVisible();
  await expect(page.getByText("$0.00", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Start 3-day trial" }).click();
  await expect(page.getByText(/Your Business trial for Hearth & Honey is active until/)).toBeVisible();

  const [stored] = await page.evaluate(() => JSON.parse(window.localStorage.getItem("gather-demo-accounts") ?? "[]"));
  expect(stored).toMatchObject({ planId: "business", billing: "monthly" });
  expect(Date.parse(stored.trialEndsAt) - Date.parse(stored.createdAt)).toBe(threeDays);

  await page.getByRole("button", { name: "Continue to sign in" }).click();
  await page.getByLabel("Email").fill("jamie@example.com");
  await page.getByLabel("Password").fill("demo-password-1");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator(".plan-badge")).toHaveText("Business trial");
  await page.clock.fastForward(threeDays);
  await expect(page.locator(".plan-badge")).toHaveText("Free plan");
  await page.reload();
  await expect(page.locator(".plan-badge")).toHaveText("Free plan");
});
