import { expect, test } from "@playwright/test";
import { mockSidecar } from "./tauri-mock";

test("the top bar has icons for dashboards, the lock, adding an agent and the palette", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  const bar = page.locator("header.topbar");
  for (const name of [
    "Dashboards",
    "Dashboards are locked",
    "Add an agent",
    "Command palette",
    "Full screen layout",
  ])
    await expect(bar.getByRole("button", { name, exact: true })).toBeVisible();
  await bar.getByRole("button", { name: "Add an agent" }).click();
  await expect(page.getByRole("dialog", { name: "Add agent" })).toBeVisible();
  await page.keyboard.press("Escape");
  await bar.getByRole("button", { name: "Command palette" }).click();
  await expect(
    page.getByRole("dialog", { name: "Command palette" }),
  ).toBeVisible();
});

test("dashboards open from the top bar, list the dashboards and show numbers from the backend", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  await page
    .locator("header.topbar")
    .getByRole("button", { name: "Dashboards", exact: true })
    .click();
  const view = page.getByRole("region", { name: "Dashboards" });
  // The dashboards are icon buttons; each one is named by its label.
  await expect(view.locator("nav.icons button")).toHaveCount(10);
  const names = await view
    .locator("nav.icons button")
    .evaluateAll((buttons) => buttons.map((b) => b.getAttribute("aria-label")));
  expect(names).toEqual([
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
  ]);
  const board = view.getByRole("tabpanel");
  // With no app connected, the first board says where to connect one.
  await expect(board.getByText(/No app is connected yet/)).toBeVisible();
  await view
    .getByRole("button", { name: "Providers and models", exact: true })
    .click();
  await expect(
    board.locator("li", { hasText: "Claude Code" }).first(),
  ).toContainText("2.4M");
  await expect(board.getByText("Keeps no token counts here.")).toBeVisible();
  // Every tool the app supports is listed, set up here or not.
  const tools = board.locator(".panel", {
    hasText: "Every tool the app supports",
  });
  for (const name of ["OpenCode", "Ollama", "OpenAI", "OpenRouter", "Groq"])
    await expect(tools.getByText(name, { exact: true })).toBeVisible();
  await expect(
    tools.locator("li", { hasText: "OpenAI" }).first(),
  ).toContainText("key saved");
  await expect(board.getByText("Codex · gpt-6-luna")).toBeVisible();
  await view.getByRole("button", { name: "Vault", exact: true }).click();
  await expect(
    board.locator("li", { hasText: "Projects" }).first(),
  ).toContainText("3");
  await view.getByRole("button", { name: "System", exact: true }).click();
  await expect(board.locator("li", { hasText: "Free disk" })).toContainText(
    "120.5 GB",
  );
  await expect(view.getByText(/^Read at /)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(view).toBeHidden();
});

test("the GitHub dashboard loads one repository board", async ({ page }) => {
  await mockSidecar(page);
  await page.addInitScript(() =>
    localStorage.setItem(
      "hippocampus.prefs",
      JSON.stringify({ intro: "off", dashboardsLocked: false }),
    ),
  );
  await page.goto("/");
  await page
    .locator("header.topbar")
    .getByRole("button", { name: "Dashboards", exact: true })
    .click();
  const view = page.getByRole("region", { name: "Dashboards" });
  await view.getByRole("button", { name: "GitHub", exact: true }).click();
  const board = view.getByRole("tabpanel");
  await board
    .getByRole("textbox", { name: "GitHub repository" })
    .fill("me/hippocampus");
  await board.getByRole("button", { name: "Load repository" }).click();
  await expect(board.getByText("Open pull requests")).toBeVisible();
  await expect(board.getByText("Add dashboards")).toBeVisible();
});

test("Ctrl+D and the palette open the dashboards", async ({ page }) => {
  await mockSidecar(page);
  await page.goto("/");
  await page.keyboard.press("Control+d");
  const view = page.getByRole("region", { name: "Dashboards" });
  await expect(view).toBeVisible();
  await view.getByRole("button", { name: "Close dashboards" }).click();
  await page.keyboard.press("Control+p");
  await page
    .getByRole("dialog", { name: "Command palette" })
    .getByRole("combobox")
    .fill("dashboards");
  await page.keyboard.press("Enter");
  await expect(view).toBeVisible();
});

test("dashboards are locked by default, and the switch in Settings unlocks them and is kept", async ({
  page,
}) => {
  await mockSidecar(page, { fail: ["vault_board"] });
  await page.goto("/");
  await page.keyboard.press("Control+d");
  const view = page.getByRole("region", { name: "Dashboards" });
  const board = view.getByRole("tabpanel");
  await expect(view.getByRole("button", { name: /locked/ })).toHaveText(
    "Locked",
  );
  await expect(board).toHaveAttribute("inert", "");
  // Locked: the failed dashboard's own button cannot be reached, but Refresh in the header can.
  await view.getByRole("button", { name: "Vault", exact: true }).click();
  await expect(board.getByRole("alert")).toBeVisible();
  await expect(view.getByRole("button", { name: "Refresh" })).toBeEnabled();
  const retry = board.getByRole("button", { name: "Try again" });
  const takesFocus = () =>
    retry.evaluate((node: HTMLElement) => {
      node.focus();
      return document.activeElement === node;
    });
  expect(await takesFocus()).toBe(false);

  await view.getByRole("button", { name: /locked/ }).click();
  const settings = page.getByRole("dialog", { name: "Settings" });
  await expect(
    settings.getByRole("tab", { name: "Dashboards", exact: true }),
  ).toHaveAttribute("aria-selected", "true");
  const lock = settings.getByRole("checkbox", { name: "Lock dashboards" });
  await expect(lock).toBeChecked();
  await lock.uncheck();
  await expect(settings.getByText("Dashboards are unlocked.")).toBeVisible();
  await settings.getByRole("button", { name: "Close settings" }).click();
  await expect(view.getByRole("button", { name: /unlocked/ })).toHaveText(
    "Unlocked",
  );
  await expect(board).not.toHaveAttribute("inert", "");
  expect(await takesFocus()).toBe(true);

  await page.reload();
  await expect(
    page
      .locator("header.topbar")
      .getByRole("button", { name: "Dashboards are unlocked" }),
  ).toBeVisible();
});

test("GitHub lists every repository with what each agent did there; the vault asks the agent for a summary; money adds a plan", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.addInitScript(() => {
    if (sessionStorage.getItem("seeded")) return;
    sessionStorage.setItem("seeded", "1");
    localStorage.setItem(
      "hippocampus.prefs",
      JSON.stringify({ intro: "off", dashboardsLocked: false }),
    );
  });
  await page.goto("/");
  await page.keyboard.press("Control+d");
  const view = page.getByRole("region", { name: "Dashboards" });
  const board = view.getByRole("tabpanel");
  await view.getByRole("button", { name: "GitHub", exact: true }).click();
  await expect(
    board.locator("li", { hasText: "Repositories" }).first(),
  ).toContainText("2");
  const worked = board.locator(".panel", {
    hasText: "Where the agents worked",
  });
  await expect(worked).toContainText("me/hippocampus");
  await expect(worked).toContainText("Frank: 4 commits in 30 days");
  await expect(worked).not.toContainText("me/notes");
  await expect(
    board.locator(".panel", { hasText: "All repositories" }),
  ).toContainText("me/notes");

  await view.getByRole("button", { name: "Vault", exact: true }).click();
  await expect(board.getByText(/No summary yet/)).toBeVisible();
  await board
    .getByRole("button", { name: "Ask the agent for a summary" })
    .click();
  await expect(
    board.getByRole("status").filter({ hasText: "Sent to Hippoherman" }),
  ).toBeVisible();
  await view.getByRole("button", { name: "Refresh" }).click();
  await expect(board.getByText("Three projects are active")).toBeVisible();
  await expect(
    board.getByText("Alpha/plan.md has 5 unchecked boxes"),
  ).toBeVisible();

  await view
    .getByRole("button", { name: "Money and spend", exact: true })
    .click();
  await expect(
    board.locator("li", { hasText: "This month so far" }),
  ).toContainText("$200");
  // The numbers and charts are the Overview tab; each form has its own tab, so the board fits the window.
  const tab = (name: string) =>
    board.getByRole("tab", { name, exact: true }).click();
  await tab("Plans and prices");
  const form = board.getByRole("form", { name: "Your plans and prices" });
  await form.getByRole("button", { name: "Add a plan" }).click();
  await form.getByLabel("Name").nth(1).fill("Codex API");
  await form.getByRole("button", { name: "Tokens from, plan 2" }).click();
  await board.getByRole("option", { name: "Codex" }).click();
  await form.getByLabel("Per million tokens").nth(1).fill("10");
  await form.getByRole("button", { name: "Save" }).click();
  await expect(
    board.getByRole("status").filter({ hasText: "Saved." }),
  ).toBeVisible();
  await tab("Overview");
  await expect(
    board.locator("li", { hasText: "Real tokens times your price" }),
  ).toContainText("$0.90");
  await tab("Subscriptions");

  // An Apple subscription is added, cancelled on Apple's page, marked cancelled, and resubscribed.
  const add = board.getByRole("form", { name: "Add a subscription" });
  await add.getByLabel("Name").fill("iCloud+");
  await add.getByLabel("Price").fill("2.99");
  await add.getByRole("button", { name: "Add subscription" }).click();
  const active = board.getByRole("list", { name: "Active subscriptions" });
  await expect(active).toContainText("iCloud+");
  await tab("Overview");
  await expect(
    board.locator("li", { hasText: "Subscriptions" }).first(),
  ).toContainText("$2.99");
  await tab("Subscriptions");
  await active.getByRole("button", { name: "Cancel on Apple" }).click();
  await active.getByRole("button", { name: "Mark cancelled" }).click();
  const inactive = board.getByRole("region", {
    name: "Inactive subscriptions",
  });
  await expect(inactive).toContainText("Cancelled");
  await expect(active).not.toContainText("iCloud+");
  await inactive.getByRole("button", { name: "Resubscribe" }).click();
  const opened = await page.evaluate(
    () => (window as unknown as { __opened: string[] }).__opened,
  );
  expect(opened).toEqual([
    "https://apps.apple.com/account/subscriptions",
    "https://apps.apple.com/account/subscriptions",
  ]);

  // A PayPal wallet is added, its balance changed, and its own page opened.
  await tab("Wallets");
  const addWallet = board.getByRole("form", { name: "Add a wallet" });
  await addWallet.getByLabel("Wallet name").fill("PayPal business");
  await addWallet.getByLabel("Balance").fill("120.5");
  await addWallet.getByRole("button", { name: "Add wallet" }).click();
  const wallets = board.getByRole("list", { name: "Your wallets" });
  await expect(wallets).toContainText("PayPal business");
  await expect(wallets).toContainText("$120.50");
  await wallets.getByLabel("Balance of PayPal business").fill("80");
  await wallets.getByLabel("Balance of PayPal business").press("Enter");
  await wallets.getByLabel("Balance of PayPal business").blur();
  await expect(wallets).toContainText("$80.00");
  await tab("Overview");
  await expect(
    board.locator("li", { hasText: "came in this month" }),
  ).toContainText("$80.00");
  await tab("Wallets");
  await wallets.getByRole("button", { name: "Open PayPal" }).click();
  const after = await page.evaluate(
    () => (window as unknown as { __opened: string[] }).__opened,
  );
  expect(after.at(-1)).toBe("https://www.paypal.com/myaccount/summary");

  // Gmail is connected with an app password; the receipts found show, and the subscriptions join the list.
  await tab("Find subscriptions");
  const connect = board.getByRole("form", { name: "Connect Gmail" });
  await connect.getByLabel("Gmail address").fill("me@gmail.com");
  await connect.getByLabel("App password").fill("wrong-password");
  await connect.getByRole("button", { name: "Connect and scan" }).click();
  await expect(board.getByRole("alert")).toContainText("app password");
  await connect.getByLabel("App password").fill("abcd efgh ijkl mnop");
  await connect.getByRole("button", { name: "Connect and scan" }).click();
  const subsFound = board.locator(".panel", { hasText: "Subscriptions found" });
  await expect(subsFound).toContainText("PhotoApp Pro");
  await expect(subsFound).toContainText("1 active of 2");
  await expect(
    board.locator(".panel", { hasText: "Latest purchases" }),
  ).toContainText("City Builder");
  await expect(
    board.locator(".panel", { hasText: "Latest sales" }),
  ).toContainText("$25.00");
  await board
    .getByRole("button", { name: "Add found subscriptions to my list" })
    .click();
  await expect(
    board.getByRole("status").filter({ hasText: "Added 2" }),
  ).toBeVisible();
  await tab("Subscriptions");
  await expect(
    board.getByRole("list", { name: "Active subscriptions" }),
  ).toContainText("PhotoApp Pro");

  // Found rows fill the other tabs: a found plan can be kept, a found wallet shows its money.
  await tab("Plans and prices");
  const foundPlans = board.getByRole("list", { name: "Plans found for you" });
  await expect(foundPlans).toContainText("Claude Pro");
  await foundPlans.getByRole("button", { name: "Hide Claude Pro" }).click();
  await expect(foundPlans).toHaveCount(0);
  await tab("Wallets");
  const walletList = board.getByRole("list", { name: "Your wallets" });
  // The PayPal wallet entered earlier now shows the payment received in the receipts.
  await expect(walletList).toContainText("In this month $25.00");
  await tab("Overview");
  await expect(
    board.locator(".panel", { hasText: "Spent per month, from receipts" }),
  ).toBeVisible();

  // A bank statement added as a file: its monthly charge is found as a subscription; a file that
  // holds no purchases is refused with a plain reason, and an added file can be removed.
  await tab("Find subscriptions");
  await board.getByRole("button", { name: "Add a source" }).click();
  await expect(
    board.getByRole("region", { name: "Google Play" }),
  ).toBeVisible();
  const picker = board.locator('input[type="file"]');
  await picker.setInputFiles({
    name: "notes.txt.json",
    mimeType: "application/json",
    buffer: Buffer.from("{}"),
  });
  await expect(board.getByRole("alert")).toContainText("Nothing that looks");
  await picker.setInputFiles({
    name: "statement.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("Date,Description,Amount\n2026-11-14,SPOTIFY,-21.99\n"),
  });
  await expect(subsFound).toContainText("SPOTIFY");
  await expect(subsFound).toContainText("charged 4 times");
  await board.getByRole("button", { name: "Remove statement.csv" }).click();
  await expect(subsFound).not.toContainText("SPOTIFY");
});

test("the calendar shows a week with checks and crosses, adds, marks and removes an event, and shows a month", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.addInitScript(() => {
    if (sessionStorage.getItem("seeded")) return;
    sessionStorage.setItem("seeded", "1");
    localStorage.setItem(
      "hippocampus.prefs",
      JSON.stringify({ intro: "off", dashboardsLocked: false }),
    );
  });
  await page.goto("/");
  await page.keyboard.press("Control+d");
  const view = page.getByRole("region", { name: "Dashboards" });
  await view
    .getByRole("button", { name: "Calendar and scheduling", exact: true })
    .click();
  const board = view.getByRole("tabpanel");
  // The week of the mock's today (Tuesday 17 November): a check, a cross and one the agent is on.
  const tuesday = board.getByRole("group", { name: "2026-11-17", exact: true });
  await expect(
    tuesday.getByRole("button", {
      name: "09:00 Send the weekly report, Completed",
    }),
  ).toBeVisible();
  await expect(
    board.getByRole("button", {
      name: "11:30 Renew the domain, Not completed",
    }),
  ).toBeVisible();
  await expect(
    tuesday.getByRole("button", {
      name: "14:00 Review notes, Agent is on it",
    }),
  ).toBeVisible();
  await expect(
    board.getByRole("group", { name: "All day 2026-11-19" }),
  ).toContainText("Weekly link check");
  const upcoming = board.getByRole("region", { name: "Upcoming" });
  await expect(upcoming).toContainText("Review notes");
  await expect(upcoming).toContainText("Dentist");

  await expect(board.getByRole("button", { name: "Add event" })).toBeDisabled();
  await board.getByLabel("Date").fill("2026-11-19");
  await board.getByLabel("Time").fill("16:00");
  await board.getByLabel("Event", { exact: true }).fill("Pay rent");
  await board.getByRole("button", { name: "Add event" }).click();
  const rent = board.getByRole("button", {
    name: "16:00 Pay rent, Scheduled",
  });
  await expect(rent).toBeVisible();
  await rent.click();
  const details = page.getByRole("dialog", { name: "Pay rent" });
  await details.getByRole("button", { name: "Mark completed" }).click();
  await expect(details).toContainText("Completed");
  await details.getByRole("button", { name: "Remove Pay rent" }).click();
  await expect(details).toHaveCount(0);
  await expect(board.getByText("Pay rent")).toHaveCount(0);

  await board.getByLabel("Event", { exact: true }).fill("boom");
  await board.getByRole("button", { name: "Add event" }).click();
  await expect(board.getByRole("alert")).toContainText(
    "An event needs a title.",
  );

  await board.getByRole("button", { name: "Month" }).click();
  await expect(board.getByText("November 2026")).toBeVisible();
  await expect(board.getByRole("gridcell")).toHaveCount(30);
  await expect(
    board.getByRole("gridcell", { name: "2026-11-20" }),
  ).toContainText("15:30 Dentist");
  await board.getByRole("button", { name: "Next month" }).click();
  await expect(board.getByText("December 2026")).toBeVisible();
  await expect(board.getByRole("gridcell")).toHaveCount(31);
  await board.getByRole("button", { name: "Today" }).click();
  await expect(board.getByText("November 2026")).toBeVisible();
});

test("the Phone dashboard lists devices and starts and stops mirroring; a phone that has not allowed the computer cannot be mirrored", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.addInitScript(() => {
    if (sessionStorage.getItem("seeded")) return;
    sessionStorage.setItem("seeded", "1");
    localStorage.setItem(
      "hippocampus.prefs",
      JSON.stringify({ intro: "off", dashboardsLocked: false }),
    );
  });
  await page.goto("/");
  await page.keyboard.press("Control+d");
  const view = page.getByRole("region", { name: "Dashboards" });
  await view.getByRole("button", { name: "Phone", exact: true }).click();
  const board = view.getByRole("tabpanel");
  const ready = board.locator("li", { hasText: "SM A525F" });
  await expect(ready).toContainText("R58M123ABC · Ready");
  const blocked = board.locator("li", { hasText: "192.168.1.20:5555" });
  await expect(blocked).toContainText("Accept the USB debugging prompt");
  await expect(
    blocked.getByRole("button", { name: "Show here" }),
  ).toBeDisabled();
  // The screen is shown inside the app, below the phone's row.
  await ready.getByRole("button", { name: "Show here" }).click();
  await expect(ready).toContainText("mirroring");
  await expect(board.getByLabel("Screen of SM A525F")).toBeVisible();
  // A click on the screen taps the phone; the buttons under it press keys; text is typed.
  await board.getByLabel("Screen of SM A525F").click();
  await ready.getByRole("button", { name: "Home" }).click();
  await ready.getByLabel("Type on SM A525F").fill("hello there");
  await ready.getByLabel("Type on SM A525F").press("Enter");
  const sent = await page.evaluate(
    () => (window as unknown as { __controls: { kind: string }[] }).__controls,
  );
  expect(sent.map((action) => action.kind)).toEqual(["tap", "key", "text"]);
  // scrcpy's own window can be opened as well.
  await ready.getByRole("button", { name: "Own window" }).click();
  await ready.getByRole("button", { name: "Stop mirroring" }).click();
  await expect(board.getByLabel("Screen of SM A525F")).toHaveCount(0);
  await expect(ready.getByRole("button", { name: "Show here" })).toBeEnabled();
});

test("an app is connected in Settings with a key that is never shown again, gets its own dashboard, and is disconnected", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  await page.keyboard.press("Control+d");
  const view = page.getByRole("region", { name: "Dashboards" });
  await expect(
    view.getByRole("button", { name: "Shopify", exact: true }),
  ).toHaveCount(0);
  await view.getByRole("button", { name: /locked/ }).click();
  const settings = page.getByRole("dialog", { name: "Settings" });
  await expect(settings.getByText("0 of 3 connected")).toBeVisible();
  await settings.getByLabel("Find an app").fill("shop");
  await expect(settings.getByRole("button", { name: /^Connect / })).toHaveCount(
    1,
  );
  await settings.getByRole("button", { name: "Connect Shopify" }).click();
  const save = settings.getByRole("button", { name: "Save key" });
  await expect(save).toBeDisabled();
  const key = settings.getByLabel("Key for Shopify");
  await expect(key).toHaveAttribute("type", "password");
  await key.fill("shpat_secret1234");
  await settings.getByLabel("Shop address").fill("evil.com/x");
  await save.click();
  await expect(settings.getByRole("alert")).toContainText("must look like");
  await settings.getByLabel("Shop address").fill("my-shop.myshopify.com");
  await save.click();
  await expect(settings.getByText("Connected · key ends 1234")).toBeVisible();
  await expect(settings.getByText("1 of 3 connected")).toBeVisible();
  // The key reached the backend once and is nowhere on the page.
  expect(
    await page.evaluate(
      () => (window as unknown as { __appKeys: string[] }).__appKeys,
    ),
  ).toEqual(["shpat_secret1234"]);
  expect(await page.content()).not.toContain("shpat_secret1234");
  await settings.getByRole("button", { name: "Close settings" }).click();

  await view.getByRole("button", { name: "Shopify", exact: true }).click();
  const board = view.getByRole("tabpanel");
  await expect(board.locator("li", { hasText: "Orders" })).toContainText("12");
  await expect(board.locator("li", { hasText: "Customers" })).toContainText(
    "Not read",
  );
  await expect(board.locator("li", { hasText: "Customers" })).toContainText(
    "needs read access",
  );
  // Every connected app is also on one board together.
  await view
    .getByRole("button", { name: "Connected apps", exact: true })
    .click();
  const shopify = board.locator(".panel", { hasText: "Shopify" });
  await expect(shopify.locator("li", { hasText: "Orders" })).toContainText(
    "12",
  );

  await view.getByRole("button", { name: /locked/ }).click();
  await settings.getByRole("button", { name: "Disconnect Shopify" }).click();
  await expect(settings.getByText("0 of 3 connected")).toBeVisible();
  await settings.getByRole("button", { name: "Close settings" }).click();
  await expect(
    view.getByRole("button", { name: "Shopify", exact: true }),
  ).toHaveCount(0);
  await expect(
    view.getByRole("button", { name: "Connected apps", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
});

async function box_(
  locator: import("@playwright/test").Locator,
): Promise<{ x: number; y: number; width: number; height: number }> {
  const found = await locator.boundingBox();
  if (!found) throw new Error("The element has no box: it is not on screen.");
  return found;
}

test("a dashboard takes the notes, graph and Control Room space; the bottom bar goes and the agent cards stand on the right", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await mockSidecar(page);
  await page.goto("/");
  await expect(page.locator("footer.status-bar")).toBeVisible();
  await page.keyboard.press("Control+d");
  const view = page.getByRole("region", { name: "Dashboards" });
  for (const name of [
    "Connected apps",
    "Providers and models",
    "Money and spend",
    "Vault",
    "System",
    "Activity",
    "GitHub",
    "Calendar and scheduling",
    "Phone",
  ]) {
    await view.getByRole("button", { name, exact: true }).click();
    // No bottom bar, no Control Room, no note list, no graph: only the rail, the dashboard and the cards.
    await expect(page.locator("footer.status-bar")).toHaveCount(0);
    await expect(page.locator(".right-panel")).toBeHidden();
    await expect(
      page.getByRole("complementary", { name: "Notes" }),
    ).toBeHidden();
    // The top bar stays; the graph itself is not drawn.
    await expect(page.locator("header.topbar")).toBeVisible();
    await expect(
      page.locator("main.graph > :not(header.topbar)").first(),
    ).toBeHidden();
    const rail = page.getByRole("complementary", { name: "Agent cards" });
    await expect(rail.locator("[data-agent='hippoherman']")).toBeVisible();
    // The agent cards sit left of the dashboard; the dashboard reaches the right and bottom edges.
    const box = await box_(view);
    const railBox = await box_(rail);
    expect(Math.round(box.y + box.height)).toBe(1080);
    expect(Math.round(box.x + box.width)).toBe(1920);
    expect(Math.round(box.x)).toBe(Math.round(railBox.x + railBox.width));
  }
  // Every board fits the window: the board itself never scrolls (a long list scrolls in its panel).
  for (const name of [
    "Providers and models",
    "Money and spend",
    "Vault",
    "Activity",
    "GitHub",
  ]) {
    await view.getByRole("button", { name, exact: true }).click();
    await expect(
      view.getByRole("tabpanel").locator(".panel").first(),
    ).toBeVisible();
    const sizes = await view
      .getByRole("tabpanel")
      .evaluate((el) => [el.scrollHeight, el.clientHeight]);
    expect(sizes[0], name).toBeLessThanOrEqual(sizes[1] + 1);
  }
  // The tiles and charts fill the board: the last one ends near the board's bottom.
  await view.getByRole("button", { name: "System", exact: true }).click();
  const board = await box_(view.getByRole("tabpanel"));
  const last = await box_(view.locator(".panels"));
  expect(last.y + last.height).toBeGreaterThan(board.y + board.height - 40);
  // The graph is the main dashboard: choosing it brings the normal layout back.
  await view.getByRole("button", { name: "Graph", exact: true }).click();
  await expect(page.locator("footer.status-bar")).toBeVisible();
  await expect(page.getByRole("main", { name: "Brain graph" })).toBeVisible();
  await expect(
    page.getByRole("complementary", { name: "Agent cards" }),
  ).toHaveCount(0);
});
