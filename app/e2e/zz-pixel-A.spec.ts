import { expect, test, type Page } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import { mockSidecar } from "./tauri-mock";

const OUT = "/tmp/hippo-pixel-audit/A";
const viewportCases = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "mobile", width: 390, height: 844 },
];
const dashboards = [
  "Graph",
  "Connected apps",
  "Providers and models",
  "Money and spend",
  "Vault",
  "System",
  "Activity",
  "GitHub",
  "Calendar and scheduling",
  "Phone",
];

async function screenshot(page: Page, label: string): Promise<void> {
  const viewport = page.viewportSize();
  const theme = await page.locator("html").getAttribute("data-theme");
  const size = viewport?.width === 390 ? "mobile" : "desktop";
  await page.screenshot({
    path: `${OUT}/${size}-${theme}-${label}.png`,
    animations: "disabled",
  });
}

test("part A UI screenshots and geometry inventory", async ({ page }) => {
  test.setTimeout(120_000);
  await mkdir(OUT, { recursive: true });
  const measurements: unknown[] = [];
  for (const size of viewportCases) {
    for (const theme of ["dark", "light"] as const) {
      await page.setViewportSize(size);
      await page.goto("http://127.0.0.1:1441/");
      await page.evaluate((selectedTheme) => {
        localStorage.setItem("hippocampus.prefs", JSON.stringify({ intro: "off", motion: "off", theme: selectedTheme, dashboardsLocked: false }));
      }, theme);
      await mockSidecar(page);
      await page.goto("http://127.0.0.1:1441/");
      await expect(page.getByLabel("Agents")).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      await screenshot(page, "main");

      const inventory = await page.locator("body").evaluate((body) => {
        const root = document.documentElement;
        const viewportWidth = root.clientWidth;
        const rows: Array<{ label: string; x: number; y: number; width: number; height: number }> = [];
        for (const element of Array.from(body.querySelectorAll("button, a, input, [role=tab], [role=menuitem], [role=checkbox]"))) {
          const box = element.getBoundingClientRect();
          if (!box.width || !box.height || getComputedStyle(element).visibility === "hidden") continue;
          const label = element.getAttribute("aria-label") || element.textContent?.trim().replace(/\s+/g, " ") || element.tagName;
          rows.push({ label: label.slice(0, 80), x: Math.round(box.x), y: Math.round(box.y), width: Math.round(box.width), height: Math.round(box.height) });
        }
        return { viewportWidth, scrollWidth: root.scrollWidth, rows };
      });
      measurements.push({ viewport: size.name, theme, ...inventory });

      const topbar = page.locator("header.topbar");
      await topbar.getByRole("button", { name: "Dashboards", exact: true }).click();
      const dashboardsView = page.getByRole("region", { name: "Dashboards" });
      for (const dashboard of dashboards) {
        if (!(await dashboardsView.isVisible().catch(() => false))) {
          await topbar.getByRole("button", { name: "Dashboards", exact: true }).click();
          await expect(dashboardsView).toBeVisible();
        }
        const button = dashboardsView.getByRole("button", { name: dashboard, exact: true });
        if (!(await button.isVisible().catch(() => false))) continue;
        await button.click();
        await page.waitForTimeout(150);
        await screenshot(page, `dashboard-${dashboard.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`);
      }
    }
  }
  await writeFile(`${OUT}/geometry.json`, JSON.stringify(measurements, null, 2));
});
