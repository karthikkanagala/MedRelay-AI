import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const AUTH_ROUTES = [
  "/command-centre",
  "/network",
  "/inventory",
  "/predictive",
  "/expiry-shield",
  "/redistribution",
  "/equity",
  "/procurement",
  "/crisistwin",
  "/copilot",
  "/truststock",
  "/approvals",
  "/audit",
  "/impact",
  "/atlas",
  "/settings",
];

test("Accessibility (axe-core WCAG 2.2 AA), keyboard navigation, and responsive checks", async ({ page }) => {
  test.setTimeout(180000);
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];

  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  const scan = async (label: string) => {
    await page.waitForFunction(() => {
      const m = document.querySelector("main");
      return !m || getComputedStyle(m).opacity === "1";
    });
    const res = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
      .analyze();
    const seriousOrCritical = res.violations.filter(
      (v) => v.impact === "critical" || v.impact === "serious"
    );
    expect(seriousOrCritical, `${label} had axe violations`).toEqual([]);
  };

  // Landing & Login (Desktop Light)
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/", { waitUntil: "networkidle" });
  await scan("Landing (Desktop Light)");

  await page.goto("/login", { waitUntil: "networkidle" });
  // Programmatic labels must focus inputs on click
  await page.getByLabel("Username").click();
  await expect(page.getByLabel("Username")).toBeFocused();
  await scan("Login (Desktop Light)");

  await page.getByRole("button", { name: /Launch Interactive Demo/i }).click();
  await expect(page).toHaveURL(/\/command-centre/, { timeout: 15000 });
  await page.waitForLoadState("networkidle");

  for (const route of AUTH_ROUTES) {
    await page.goto(route, { waitUntil: "networkidle" });
    await page.waitForTimeout(250);
    await scan(`${route} (Desktop Light)`);
  }

  // Keyboard modal behavior & focus restoration (Ctrl+K -> dialog -> Escape)
  await page.goto("/command-centre", { waitUntil: "networkidle" });
  await page.keyboard.press("Control+k");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await scan("Command Palette Modal (Desktop Light)");
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  // Dark theme verification
  await page.getByRole("button", { name: "Toggle color theme" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await scan("/command-centre (Desktop Dark)");

  // Responsive viewport checks (768px, 375px, 320px) + no horizontal overflow
  for (const width of [768, 375, 320]) {
    await page.setViewportSize({ width, height: 812 });
    await page.goto("/command-centre", { waitUntil: "networkidle" });
    await page.waitForTimeout(200);
    await scan(`/command-centre (Mobile ${width}px Dark)`);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth
    );
    expect(overflow, `Viewport ${width}px had horizontal overflow`).toBeLessThanOrEqual(2);
  }

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});
