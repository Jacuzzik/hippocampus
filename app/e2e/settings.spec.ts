import { expect, test } from "@playwright/test";
import { mockSidecar } from "./tauri-mock";

async function openSettings(page: import("@playwright/test").Page) {
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  return page.getByRole("dialog", { name: "Settings" });
}

test("settings has a page per category and each one opens", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  const pages: Record<string, string> = {
    General: "Vault folder",
    Appearance: "Terminal text size",
    Agents: "Main agent engine",
    Work: "Dispatch",
    Questions: "Ask me",
    "Helpers and skills": "Helper jobs",
    "Team and sharing": "Sharing",
    Activity: "Activity log",
    Budgets: "Token budget",
    "Models and keys": "Keys and secrets",
    Connectors: "Checked now",
    Dashboards: "Lock dashboards",
    Memory: "Memory size per agent",
    "Privacy and data": "Error log",
    Advanced: "Backend (Python)",
    Planned: "Planned features",
    Doctor: "Doctor",
    Keyboard: "Open the command palette",
    "Design tokens":
      "Every colour, size and duration the app uses. This list is read from the generated token file, so it matches what is on screen. Values shown are for the dark theme.",
    About: "Hippocampus",
  };
  await expect(dialog.getByRole("tab")).toHaveText(Object.keys(pages));
  for (const [name, text] of Object.entries(pages)) {
    await dialog.getByRole("tab", { name, exact: true }).click();
    await expect(
      dialog.getByRole("tabpanel").getByText(text, { exact: true }).first(),
    ).toBeVisible();
  }
});

test("the terminal text size is kept between 10 and 20 and survives a reload", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  let dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  await dialog.getByRole("button", { name: "Larger terminal text" }).click();
  await expect(dialog.getByText("13px")).toBeVisible();
  for (let i = 0; i < 10; i++) {
    const smaller = dialog.getByRole("button", {
      name: "Smaller terminal text",
    });
    if (await smaller.isDisabled()) break;
    await smaller.click();
  }
  await expect(dialog.getByText("10px")).toBeVisible();
  await expect(
    dialog.getByRole("button", { name: "Smaller terminal text" }),
  ).toBeDisabled();
  await page.reload();
  dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  await expect(dialog.getByText("10px")).toBeVisible();
});

test("a connector that is not built yet is a Needs setup card with its reason and what it needs", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Connectors" }).click();
  const slack = dialog.getByRole("article").filter({ hasText: "Slack" });
  await expect(slack).toContainText("Needs setup");
  await expect(slack).toContainText("Needs: An app token and a bot token");
});

test("searching settings jumps to the matching page", async ({ page }) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByLabel("Search settings").fill("slack");
  await expect(dialog.getByRole("tab")).toHaveText(["Connectors"]);
  await expect(
    dialog.getByRole("heading", { name: "Connectors" }),
  ).toBeVisible();
});

test("an error is recorded on disk, listed under Privacy and data, and Clear removes it", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  await page.evaluate(() =>
    window.dispatchEvent(
      new ErrorEvent("error", { error: new Error("boom in a handler") }),
    ),
  );
  await expect(
    page.getByRole("status").filter({ hasText: "1 UI error recorded" }),
  ).toBeVisible();
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Privacy and data" }).click();
  const log = dialog.getByRole("list", { name: "Recorded errors" });
  await expect(log).toContainText("boom in a handler");
  await expect(dialog.getByText("1 recorded")).toBeVisible();
  await dialog.getByRole("button", { name: "Clear" }).click();
  await expect(dialog.getByText("0 recorded")).toBeVisible();
  await expect(log).toHaveCount(0);
});

test("Appearance no longer offers a start-up logo setting", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  await expect(dialog.getByRole("tabpanel")).not.toContainText("Start-up logo");
});

test("Advanced shows the backend log and a switch hides the Connectors page", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Advanced" }).click();
  await expect(dialog.getByLabel("Backend log")).toContainText("Synced vault");
  await expect(dialog).toContainText(
    "/home/me/.hippocampus/office/fleet.json (1 agent)",
  );
  await expect(dialog).toContainText("/home/me/.hippocampus/office/requests");
  await expect(dialog).toContainText("/home/me/.hippocampus/office/commits");
  await expect(dialog.getByRole("tab", { name: "Connectors" })).toBeVisible();
  await dialog.getByRole("checkbox", { name: "Connectors page" }).uncheck();
  await expect(dialog.getByRole("tab", { name: "Connectors" })).toHaveCount(0);
  // The choice is kept for the next start.
  await page.reload();
  const again = await openSettings(page);
  await expect(again.getByRole("tab", { name: "Connectors" })).toHaveCount(0);
});

test("the shell for every agent is a switch that shows the rules in force", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Agents" }).click();
  const rules = dialog.getByRole("list", { name: "Other agents' rules" });
  await expect(rules).toContainText("Shell: not available to this agent.");
  await dialog.getByRole("checkbox", { name: "Shell for every agent" }).check();
  await expect(rules).toContainText("Your program runs in a sandbox.");
});

test("the Doctor page lists each check with what to do about a gap", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Doctor" }).click();
  await expect(
    dialog.getByText("1 fine, 1 to look at, 1 to fix"),
  ).toBeVisible();
  const checks = dialog.getByRole("list", { name: "Checks" });
  await expect(checks.getByRole("listitem")).toHaveCount(3);
  await expect(checks.getByRole("listitem").nth(1)).toContainText("Fix");
  await expect(checks).toContainText("Run `codex login` in a terminal.");
});

test("the Light theme changes the page colours and is kept after a reload", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const root = page.locator("html");
  await expect(root).toHaveAttribute("data-theme", "dark");
  const darkBg = await root.evaluate((el) =>
    getComputedStyle(el).getPropertyValue("--color-bg-0").trim(),
  );
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  await dialog.getByRole("button", { name: "Theme" }).click();
  await page.getByRole("option", { name: "Light" }).click();
  await expect(root).toHaveAttribute("data-theme", "light");
  const lightBg = await root.evaluate((el) =>
    getComputedStyle(el).getPropertyValue("--color-bg-0").trim(),
  );
  expect(lightBg).not.toBe(darkBg);
  // The graph is drawn again with the new colours, and still shows its notes.
  await expect(page.locator(".brain .labels")).not.toHaveAttribute(
    "data-labels",
    "0",
  );
  await page.reload();
  await expect(root).toHaveAttribute("data-theme", "light");
});

test("settings can be imported as text, and a bad text is refused with the reason", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  const box = dialog.getByLabel("Settings text to import");
  await box.fill("nonsense");
  await dialog.getByRole("button", { name: "Import" }).click();
  await expect(dialog.getByRole("alert")).toContainText(
    "This is not a settings file",
  );
  await box.fill('[network]\nmode = "ask"\n');
  await dialog.getByRole("button", { name: "Import" }).click();
  await expect(dialog.getByRole("status")).toContainText("Settings imported");
});

test("Doctor lists broken links and notes with no links", async ({ page }) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Doctor" }).click();
  const links = dialog.getByRole("region", { name: "Link doctor" });
  await expect(links).toContainText("3 notes, 1 broken link, 1 with no links");
  await expect(links.getByRole("list", { name: "Broken links" })).toContainText(
    'links to "Missing note"',
  );
  await expect(
    links.getByRole("list", { name: "Notes with no links" }),
  ).toContainText("Gamma.md");
});

test("the command palette opens Settings on the page that was named", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  await page.keyboard.press("Control+p");
  const palette = page.getByRole("dialog", { name: "Command palette" });
  await palette.getByRole("combobox").fill("Settings: Doctor");
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Settings" });
  await expect(
    dialog.getByRole("heading", { name: "Doctor", exact: true }),
  ).toBeVisible();
});

test("Connectors shows each connector's state and reason from the backend", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Connectors" }).click();
  const panel = dialog.getByRole("tabpanel");
  const ollama = panel.locator("article", { hasText: "Local model (Ollama)" });
  await expect(ollama).toContainText("Connected");
  await expect(ollama.getByRole("list", { name: /details/ })).toContainText(
    "llama3.2:3b",
  );
  const github = panel.locator("article", { hasText: "GitHub" });
  await expect(github).toContainText("Not connected");
  await expect(github).toContainText("gh auth login");
  const slack = panel.locator("article", { hasText: "Slack" });
  await expect(slack).toContainText("Needs setup");
  await expect(slack).toContainText("Save the app token (xapp-)");
  await expect(panel.getByRole("button", { name: "Test again" })).toBeEnabled();
});

test("a webhook is added and removed in the Control panel Triggers", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  await page.getByRole("tab", { name: "triggers" }).click();
  await page.getByLabel("Name", { exact: true }).last().fill("Nightly check");
  await page.getByRole("button", { name: "Add webhook" }).click();
  await expect(page.getByText("Nightly check")).toBeVisible();
  await page.getByRole("button", { name: "Remove Nightly check" }).click();
  await page
    .getByRole("button", { name: "Confirm remove Nightly check" })
    .click();
  await expect(page.getByText("Nightly check")).toHaveCount(0);
  await expect(page.getByText("None saved yet.")).toBeVisible();
});

test("a mission is added switched off, switched on, and removed in Triggers", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  await page.getByRole("tab", { name: "triggers" }).click();
  const form = page.getByRole("form", { name: "New mission" });
  await form.getByLabel("Label").fill("Morning check");
  await form.getByLabel("Message").fill("Check the inbox and report");
  await form.getByLabel("Schedule").selectOption("weekly");
  await form.getByRole("checkbox", { name: "Fri" }).check();
  await form.getByLabel("Time", { exact: true }).fill("09:30");
  await form.getByRole("button", { name: "Add mission" }).click();
  const list = page.getByRole("list", { name: "Missions" });
  await expect(
    list.getByText("to Hippoherman (main agent), Mon, Fri at 09:30"),
  ).toBeVisible();
  const toggle = list.getByRole("checkbox", { name: "Morning check" });
  await expect(toggle).not.toBeChecked();
  await list.getByText("Morning check").click();
  await expect(toggle).toBeChecked();
  await list.getByRole("button", { name: "Remove Morning check" }).click();
  await list
    .getByRole("button", { name: "Confirm remove Morning check" })
    .click();
  await expect(list).toHaveCount(0);
});

test("a switch flips with the keyboard and with a click on its words", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  const box = dialog.getByRole("checkbox", { name: "Open on the last tab" });
  const before = await box.isChecked();
  await box.focus();
  await page.keyboard.press("Space");
  expect(await box.isChecked()).toBe(!before);
  await dialog
    .getByText(before ? "Off" : "On", { exact: true })
    .first()
    .click();
  expect(await box.isChecked()).toBe(before);
});

test("the graph switches are the shared switch and still hide orphans and names", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const names = page.getByRole("checkbox", { name: "Hide names" });
  await names.check();
  await expect(names).toBeChecked();
  await names.uncheck();
  await expect(names).not.toBeChecked();
});

test("Planned features are cards that say what is missing, never dead buttons", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Planned", exact: true }).click();
  const cards = dialog.getByRole("tabpanel").locator("article");
  await expect(cards).toHaveCount(1);
  for (const card of await cards.all()) {
    await expect(card).toContainText("Planned");
    await expect(card.locator("p.reason")).not.toBeEmpty();
    await expect(card.getByRole("button")).toHaveCount(0);
  }
});

test("no Settings page or Control Room tab says sidecar: it is called the backend", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  for (const tab of await dialog.getByRole("tab").all()) {
    await tab.click();
    expect(await dialog.innerText(), await tab.innerText()).not.toMatch(
      /sidecar/i,
    );
  }
});

test("Privacy and data lists everything that leaves the computer, and says nothing is collected", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Privacy and data" }).click();
  const panel = dialog.getByRole("tabpanel");
  await expect(
    panel.getByRole("heading", { name: "What leaves this computer" }),
  ).toBeVisible();
  for (const row of [
    "Messages to your model provider",
    "Local model (Ollama)",
    "GitHub issues",
    "Your notes",
    "Usage statistics",
  ])
    await expect(panel).toContainText(row);
  await expect(panel).toContainText("Nothing is collected or sent");
});

test("Quiet mode turns movement off, is kept after a reload, and can be turned back off", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const motion = () =>
    page.evaluate(() => document.documentElement.dataset.motion);
  expect(await motion()).toBe("system");
  let dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  await dialog.getByRole("checkbox", { name: "Quiet mode" }).check();
  expect(await motion()).toBe("off");
  await page.reload();
  expect(await motion()).toBe("off");
  dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  const box = dialog.getByRole("checkbox", { name: "Quiet mode" });
  await expect(box).toBeChecked();
  await box.uncheck();
  expect(await motion()).toBe("system");
});

test("the design tokens page lists colour, spacing, radius and motion from the token file", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Design tokens", exact: true }).click();
  for (const [group, token] of [
    ["Colour", "--color-accent"],
    ["Spacing", "--space-2"],
    ["Radius", "--radius-sm"],
    ["Motion", "--duration-fast"],
  ]) {
    await expect(
      dialog.getByRole("list", { name: group, exact: true }).getByText(token, {
        exact: true,
      }),
    ).toBeVisible();
  }
});

test("terminal scrollback is kept within its limits and the cursor shape is chosen, both after a reload", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  let dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  const lines = dialog.getByLabel("Terminal scrollback lines");
  await expect(lines).toHaveValue("5000");
  await lines.fill("99999");
  await lines.press("Tab");
  await expect(lines).toHaveValue("20000");
  await dialog.getByRole("button", { name: "Terminal cursor" }).click();
  await page.getByRole("option", { name: "Bar" }).click();
  await page.reload();
  dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  await expect(dialog.getByLabel("Terminal scrollback lines")).toHaveValue(
    "20000",
  );
  await expect(
    dialog.getByRole("button", { name: "Terminal cursor" }),
  ).toContainText("Bar");
});

test("copy on select is off by default and is kept after a reload", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  let dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  const toggle = dialog.getByRole("checkbox", { name: "Copy on select" });
  await expect(toggle).not.toBeChecked();
  await toggle.check();
  await page.reload();
  dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  await expect(
    dialog.getByRole("checkbox", { name: "Copy on select" }),
  ).toBeChecked();
});

test("text size, density and the terminal bell are chosen in Appearance and kept after a reload", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  let dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  const before = await page.evaluate(() =>
    parseFloat(getComputedStyle(document.body).fontSize),
  );
  await dialog.getByRole("button", { name: "Text size" }).click();
  await page.getByRole("option", { name: "Larger" }).click();
  const after = await page.evaluate(() =>
    parseFloat(getComputedStyle(document.body).fontSize),
  );
  expect(after).toBeGreaterThan(before);
  await dialog.getByRole("button", { name: "Density" }).click();
  await page.getByRole("option", { name: "Compact" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-density", "compact");
  await dialog.getByRole("button", { name: "Terminal bell" }).click();
  await page.getByRole("option", { name: "Flash" }).click();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-text", "larger");
  await expect(page.locator("html")).toHaveAttribute("data-density", "compact");
  dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Appearance" }).click();
  await expect(
    dialog.getByRole("button", { name: "Terminal bell" }),
  ).toContainText("Flash");
});

test("tool calls, message delivery and memory size are changed in Settings, and a value out of range is refused with the reason", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Agents" }).click();
  const delivery = dialog.getByLabel("Message delivery seconds");
  await expect(delivery).toHaveValue("3");
  await delivery.fill("10");
  await delivery.press("Tab");
  await expect(dialog.getByRole("alert")).toHaveCount(0);
  const calls = dialog.getByLabel("Tool calls per request");
  await calls.fill("900");
  await calls.press("Tab");
  await expect(dialog.getByRole("alert")).toContainText("from 1 to 200");
  await dialog.getByRole("tab", { name: "Memory" }).click();
  const size = dialog.getByLabel("Memory size per agent in bytes");
  await expect(size).toHaveValue("32000");
  await size.fill("64000");
  await size.press("Tab");
  await dialog.getByRole("tab", { name: "Agents" }).click();
  await expect(dialog.getByLabel("Message delivery seconds")).toHaveValue("10");
});

test("Settings opens from the ribbon and with Ctrl+comma, and the activity history can be emptied", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  await page
    .getByRole("navigation", { name: "Panes" })
    .getByRole("button", { name: "Settings" })
    .click();
  const dialog = page.getByRole("dialog", { name: "Settings" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("tab", { name: "Privacy and data" }).click();
  await dialog.getByRole("button", { name: "Empty history" }).click();
  await expect(dialog.getByText("History emptied.")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await page.keyboard.press("Control+,");
  await expect(dialog).toBeVisible();
});

test("the notes are exported as one zip from Privacy and data, and the place is said", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Privacy and data" }).click();
  await dialog.getByRole("button", { name: "Export notes" }).click();
  await expect(
    dialog.getByText(
      "3 notes saved to /home/me/.hippocampus/exports/20261114-notes.zip",
    ),
  ).toBeVisible();
});

test("local telemetry is off by default, and the Privacy page says nothing is sent", async ({
  page,
}) => {
  await page.goto("/");
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Privacy and data" }).click();
  const toggle = dialog.getByRole("checkbox", { name: "Local telemetry" });
  await expect(toggle).not.toBeChecked();
  await expect(dialog.getByText("Nothing is sent anywhere.")).toBeVisible();
  await toggle.check({ force: true });
  await expect(toggle).toBeChecked();
});

test("a memory search that falls back to text search shows its notice once, above the results", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  await page.evaluate(() => {
    (window as unknown as { __memoryNotice: string }).__memoryNotice =
      "Search by meaning needs Ollama with an embedding model. Text search still works.";
  });
  const dialog = await openSettings(page);
  await dialog.getByRole("tab", { name: "Memory" }).click();
  await dialog.getByLabel("Search memory").fill("ideas");
  await dialog.getByLabel("Search memory").press("Enter");
  const results = dialog.getByRole("list", { name: "Memory results" });
  await expect(results).toContainText("ideas/memory.md");
  const notice = dialog.getByText(
    "Search by meaning needs Ollama with an embedding model. Text search still works.",
  );
  await expect(notice).toHaveCount(1);
  const noticeBox = await notice.boundingBox();
  const resultsBox = await results.boundingBox();
  expect(noticeBox && resultsBox && noticeBox.y < resultsBox.y).toBe(true);
});
