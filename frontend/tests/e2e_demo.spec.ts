import { test, expect } from "@playwright/test";

test("MedRelay AI Phase 2 full demonstration, Copilot, EquityAI, War Room & Mobile", async ({ page }) => {
  const consoleErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });

  // 1. Landing Page -> Launch Demo -> Login
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await expect(page.getByText(/Prevent medicine shortages and expiry wastage/i)).toBeVisible({ timeout: 15000 });
  await page.getByRole("link", { name: /Launch M001 ORS Interactive Demo/i }).click();
  await expect(page).toHaveURL(/\/login/);

  // Enter Judge Demo Sandbox (1-click isolated demonstration session)
  await page.getByRole("button", { name: /Enter Judge Demo Sandbox/i }).click();
  await expect(page).toHaveURL(/command-centre/);
  await expect(page.getByText("Regional Command Centre")).toBeVisible({ timeout: 15000 });

  // 2. Healthcare Network (React Flow + Facility Health + Propagation)
  await page.getByRole("link", { name: /Healthcare Network/i }).click();
  await expect(page.getByText("Regional Shortage Propagation Timeline")).toBeVisible({ timeout: 15000 });

  // 3. Predictive Intelligence + Risk Heatmap
  await page.getByRole("link", { name: /Predictive Intelligence/i }).click();
  await expect(page.getByText("XGBoost Feature Attribution")).toBeVisible({ timeout: 15000 });
  await page.getByRole("button", { name: /Risk Heatmap/i }).click();
  await expect(page.getByText(/15 Facilities × 30 Medicines/i)).toBeVisible({ timeout: 15000 });

  // 4. ExpiryShield + Rescue Calendar
  await page.getByRole("link", { name: /ExpiryShield/i }).click();
  await expect(page.getByText("B-F003-M001-1").first()).toBeVisible({ timeout: 15000 });
  await expect(page.getByText("Medicine Rescue Calendar")).toBeVisible();

  // 5. EquityAI Policy Comparison
  await page.getByRole("link", { name: /EquityAI Policy Compare/i }).click();
  await expect(page.getByText("Recipient Fairness & Rural Accessibility")).toBeVisible({ timeout: 15000 });

  // 6. RippleGuard & Plan B + F019 Proactive Repositioning -> Create Proposals
  await page.getByRole("link", { name: /RippleGuard Redistribution/i }).click();
  await expect(page.getByText("Recommended Safe Transfers")).toBeVisible({ timeout: 15000 });
  await expect(page.getByText(/Proactive Pre-Stockout Repositioning/i)).toBeVisible({ timeout: 15000 });
  await page.getByRole("button", { name: /Compute Plan B/i }).click();
  await expect(page.getByText(/Plan B \(/i)).toBeVisible({ timeout: 15000 });
  await page.getByRole("button", { name: /Create Proposals for Approval/i }).click();
  await expect(page.getByText(/Saved \d+ transfer proposal/i)).toBeVisible({ timeout: 15000 });

  // 7. Approvals & Safety -> Full Lifecycle
  await page.getByRole("link", { name: "Approvals & Safety", exact: true }).click();
  await expect(page.getByText(/TP-M001-/i).first()).toBeVisible({ timeout: 15000 });
  await page.getByRole("button", { name: /Safety Report/i }).first().click();
  await expect(page.getByText(/NOT a regulatory or clinical certificate/i)).toBeVisible();
  await page.getByRole("button", { name: /Approve Transfer/i }).first().click();
  await expect(page.getByRole("button", { name: /Reserve Stock/i }).first()).toBeVisible({ timeout: 10000 });
  await page.getByRole("button", { name: /Reserve Stock/i }).first().click();
  await expect(page.getByRole("button", { name: /Dispatch \(In Transit\)/i }).first()).toBeVisible({ timeout: 10000 });
  await page.getByRole("button", { name: /Dispatch \(In Transit\)/i }).first().click();
  await expect(page.getByRole("button", { name: /Confirm Receipt/i }).first()).toBeVisible({ timeout: 10000 });
  await page.getByRole("button", { name: /Confirm Receipt/i }).first().click();
  await expect(page.getByText("RECEIVED").first()).toBeVisible({ timeout: 10000 });

  // 8. Procurement & Suppliers
  await page.getByRole("link", { name: /Procurement & Suppliers/i }).click();
  await expect(page.getByText(/Supplier Reliability & Lead-Time/i)).toBeVisible({ timeout: 15000 });

  // 9. CrisisTwin War Room
  await page.getByRole("link", { name: /CrisisTwin War Room/i }).click();
  await expect(page.getByText(/6-Strategy Baseline & Intervention Matrix/i)).toBeVisible({ timeout: 15000 });

  // 10. Supply Copilot
  await page.getByRole("link", { name: /Supply Copilot/i }).click();
  await page.getByRole("button", { name: /Why can't West Godavari District Hospital/i }).click();
  await expect(page.getByText(/find_safe_surplus/i).first()).toBeVisible({ timeout: 15000 });

  // 11. TrustStock & SmartImport
  await page.getByRole("link", { name: /TrustStock & SmartImport/i }).click();
  await expect(page.getByText(/Facility TrustStock Scores/i)).toBeVisible({ timeout: 15000 });
  await expect(page.getByLabel("OCR extraction mode")).toBeVisible();

  // 12. ImpactProof, Atlas, Audit & Guided Demo
  await page.getByRole("link", { name: /ImpactProof/i }).click();
  await expect(page.getByText(/Simulated Strategy Cost Breakdown/i)).toBeVisible({ timeout: 15000 });

  await page.getByRole("link", { name: /Shortage Atlas/i }).click();
  await expect(page.getByText(/Historical Stockout Events by Facility/i)).toBeVisible({ timeout: 15000 });

  await page.getByRole("link", { name: /Audit History/i }).click();
  await expect(page.getByText("TRANSFER_RECEIVED").first()).toBeVisible({ timeout: 15000 });

  await page.getByRole("link", { name: /Guided Demo & Settings/i }).click();
  await page.getByRole("button", { name: /Run Full Pipeline/i }).click();
  await expect(page.getByText(/Stage 9:/i)).toBeVisible({ timeout: 20000 });

  // 13. Mobile viewport responsiveness check
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: /Open navigation/i }).click();
  await expect(page.getByRole("link", { name: /Command Centre/i }).first()).toBeVisible();

  expect(consoleErrors).toEqual([]);
});
