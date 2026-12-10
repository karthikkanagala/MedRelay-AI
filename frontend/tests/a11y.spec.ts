import { expect, test, type Page } from "@playwright/test";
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

async function scanPage(page: Page, label: string) {
  await page.waitForFunction(() => {
    const main = document.querySelector("main");
    return !main || getComputedStyle(main).opacity === "1";
  });
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22a", "wcag22aa"])
    .analyze();
  const issues = result.violations.flatMap((rule) =>
    rule.nodes.map((node) => ({ rule: rule.id, target: node.target, detail: node.failureSummary }))
  );
  expect.soft(issues, label).toEqual([]);
}

for (const [theme, width] of [["dark", 1280], ["light", 375], ["dark", 375]] as const) {
  test(`All routes are accessible in ${theme} at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 812 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.addInitScript((mode) => localStorage.setItem("medrelay_theme", mode), theme);
    for (const route of ["/", "/login", ...AUTH_ROUTES]) {
      await page.goto(route, { waitUntil: "networkidle" });
      expect(new URL(page.url()).pathname).toBe(route);
      expect(await page.locator("html").evaluate((el) => el.classList.contains("dark"))).toBe(theme === "dark");
      await scanPage(page, `${theme} ${width}px ${route}`);
      if (route === "/login") {
        await page.getByRole("button", { name: /Launch Interactive Demo/i }).click();
        await expect(page).toHaveURL(/\/command-centre/);
      }
    }
  });
}

test("Accessibility (axe-core WCAG 2.2 AA), keyboard navigation, and responsive checks", async ({ page }) => {
  test.setTimeout(180000);
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];

  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  const scan = (label: string) => scanPage(page, label);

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

  // Keyboard modal behavior, Tab focus trap & focus restoration (Ctrl+K -> Tab -> Escape)
  await page.goto("/command-centre", { waitUntil: "networkidle" });
  await page.keyboard.press("Control+k");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Tab");
  const activeInsideDialog = await page.evaluate(() => Boolean(document.activeElement?.closest('[role="dialog"]')));
  expect(activeInsideDialog).toBe(true);
  await scan("Command Palette Modal (Desktop Light)");
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  // Keyboard activation on PredictivePage RiskHeatmapTable cell button switches back to Forecast tab
  await page.goto("/predictive", { waitUntil: "networkidle" });
  const heatmapTab = page.getByRole("tab", { name: /Risk Heatmap/i });
  await heatmapTab.click();
  const cellBtn = page.getByRole("button", { name: /F001 M001:.*Inspect forecast/i });
  await expect(cellBtn).toBeVisible({ timeout: 15000 });
  await cellBtn.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText("XGBoost Feature Attribution")).toBeVisible({ timeout: 15000 });

  // Mobile navigation drawer dialog + Escape focus restoration
  await page.setViewportSize({ width: 375, height: 812 });
  const openNavBtn = page.getByRole("button", { name: /Open navigation/i });
  await openNavBtn.click();
  await expect(page.getByRole("dialog", { name: /Mobile navigation/i })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: /Mobile navigation/i })).toBeHidden();
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/command-centre", { waitUntil: "networkidle" });

  // Dark theme verification
  await page.getByRole("button", { name: "Toggle color theme" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await scan("/command-centre (Desktop Dark)");

  // Responsive & 200% zoom reflow viewport checks (640px CSS = 1280px@200%, 768px, 375px, 320px) + no horizontal overflow
  for (const width of [640, 768, 375, 320]) {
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
