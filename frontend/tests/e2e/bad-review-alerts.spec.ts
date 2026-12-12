import { expect, test } from "@playwright/test";
import { authenticateTestUser, installApiMocks } from "./fixtures";

test("owners see low-rated review alerts on overview and restaurant detail", async ({ page }) => {
  await installApiMocks(page, { role: "OWNER" });
  await page.goto("/");
  await authenticateTestUser(page);

  await expect(page.getByRole("region", { name: "Low-rated review alerts" })).toBeVisible();
  await expect(page.getByText("Long wait and the food arrived cold.")).toBeVisible();
  await expect(page.getByText("Hearth & Honey")).toBeVisible();

  await page.getByRole("button", { name: /Hearth & Honey/ }).click();
  await expect(page.getByLabel("Low-rated reviews after sync")).toBeVisible();
  await expect(page.getByRole("button", { name: "View review" })).toBeVisible();
});

test("analysts can load workspace alerts without owner-only restaurant filtering errors", async ({ page }) => {
  await installApiMocks(page, { role: "ANALYST" });
  await page.goto("/");
  await authenticateTestUser(page);

  await expect(page.getByRole("region", { name: "Low-rated review alerts" })).toBeVisible();
});