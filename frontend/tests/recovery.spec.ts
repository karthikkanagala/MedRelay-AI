import { expect, test } from "@playwright/test";

test("Dashboard actions preserve context and compact layout", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/login");
  await page.getByRole("button", { name: /Enter Judge Demo Sandbox/i }).click();
  const action = page.locator('main a[href^="/redistribution?"]').first();
  await expect(action).toBeVisible();
  const query = new URL(await action.getAttribute("href") as string, page.url()).searchParams;
  const list = page.getByRole("heading", { name: "Prioritized Action Centre" });
  const extra = await list.evaluate(h => {
    const card = h.parentElement!.parentElement!;
    return card.getBoundingClientRect().bottom - card.lastElementChild!.getBoundingClientRect().bottom;
  });
  expect(extra).toBeLessThan(40);
  await action.click();
  await expect(page.locator("main select").first()).toHaveValue(query.get("medicine_id")!);
  await expect(page.getByText("Alert at " + query.get("facility_id"))).toBeVisible();
  for (const path of ["/inventory", "/predictive", "/crisistwin"]) {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(path, { waitUntil: "networkidle" });
    await expect(page.locator("main h1")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(392);
  }
});

test("Atlas recovers from a secondary outage and offline counts stay available", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: /Enter Judge Demo Sandbox/i }).click();
  await expect(page.getByRole("heading", { name: "Regional Command Centre" })).toBeVisible();
  await page.route("**/api/impact/outcome-learning?*", route =>
    route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":"Outcome data unavailable"}' }));
  await page.goto("/atlas");
  await expect(page.locator("main tbody tr")).toHaveCount(15);
  await expect(page.getByText("Outcome data unavailable")).toBeVisible();
  await page.unroute("**/api/impact/outcome-learning?*");
  await page.getByRole("button", {name:"Retry"}).click();
  await expect(page.getByText(/Monte Carlo Baseline Unmet/)).toBeVisible();

  await page.goto("/truststock", { waitUntil: "networkidle" });
  await page.route("http://127.0.0.1:5173/api/**", route => route.abort("internetdisconnected"));
  await page.reload();
  await page.getByRole("button", {name:"Save Offline"}).click();
  await expect(page.getByText(/1 queued/)).toBeVisible();
  await page.unroute("http://127.0.0.1:5173/api/**");
  await page.getByRole("button", {name:"Sync to Server"}).click();
  await expect(page.getByText(/Synced: 1/)).toBeVisible();
});
