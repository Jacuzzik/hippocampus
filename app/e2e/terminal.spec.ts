import { expect, test, type Page } from "@playwright/test";
import { mockSidecar } from "./tauri-mock";

type Call = { method: string; agent: string; [key: string]: unknown };
const calls = (page: Page): Promise<Call[]> =>
  page.evaluate(
    () => (window as unknown as { __terminalCalls: Call[] }).__terminalCalls,
  );

test.beforeEach(async ({ page }) => {
  await mockSidecar(page);
  await page.goto("/");
});

test("the main agent's terminal starts its CLI once", async ({ page }) => {
  await expect(page.getByLabel("Live terminal").locator(".xterm")).toHaveCount(
    1,
  );
  const starts = (await calls(page)).filter(
    (call) => call.method === "terminal_start",
  );
  expect(starts).toHaveLength(1);
  expect(starts[0]).toMatchObject({ agent: "hippoherman", block_tools: false });
});

test("an added agent runs in the same terminal, and block tools restarts it", async ({
  page,
}) => {
  await page
    .getByLabel("Agents")
    .getByRole("button", { name: "+ Add agent" })
    .click();
  const add = page.getByRole("dialog", { name: "Add agent" });
  await add.getByRole("textbox", { name: "Name", exact: true }).fill("Ada");
  await add.getByRole("button", { name: "Next" }).click();
  await add.getByLabel("Folder in workspaces").selectOption("IT");
  await add.getByRole("button", { name: "Next" }).click();
  await add.getByRole("button", { name: "claude-sonnet-5-5" }).click();
  await add.getByRole("button", { name: "Next" }).click();
  await add
    .getByRole("textbox", { name: "Goal", exact: true })
    .fill("Tidy the inbox notes");
  await add.getByRole("button", { name: "Spawn" }).click();

  const screen = page.getByLabel("Terminal for Ada");
  await expect(screen.locator(".xterm")).toHaveCount(1);
  const own = async (): Promise<Call[]> =>
    (await calls(page)).filter((call) => call.agent !== "hippoherman");
  await expect.poll(async () => (await own()).length).toBe(1);
  expect((await own())[0]).toMatchObject({
    method: "terminal_start",
    model: "claude-sonnet-5-5",
    block_tools: false,
  });
  expect(String((await own())[0].folder)).toContain("IT");

  await page.getByLabel("Agents").getByText("Ada").click();
  await expect(page.getByLabel("Remote control status")).toContainText(
    "Remote control on",
  );
  // Blocking tools ends the session, so it asks first; Cancel changes nothing.
  await page.getByRole("button", { name: "block tools" }).click();
  await page.getByRole("button", { name: "Cancel" }).click();
  expect((await own()).length).toBe(1);
  await page.getByRole("button", { name: "block tools" }).click();
  await page.getByRole("button", { name: "Restart without tools" }).click();
  await expect
    .poll(async () => (await own()).map((call) => call.method))
    .toEqual(["terminal_start", "terminal_stop", "terminal_start"]);
  expect((await own())[2]).toMatchObject({ block_tools: true });
  // The old screen is gone: one terminal in the box, not two drawn over each other.
  await expect(screen.locator(".xterm")).toHaveCount(1);

  // Traces lists what the agent ran, with the result; Messages lists its own messages.
  await page.getByRole("tab", { name: "Traces" }).click();
  const traces = page.getByRole("list", { name: "Tool calls by Ada" });
  await expect(traces.getByRole("listitem").first()).toContainText("failed");
  await expect(traces).toContainText("rm notes.md");
  await expect(traces).toContainText("read_note");
  // Replay steps through the calls oldest first.
  await page.getByRole("button", { name: "Replay session" }).click();
  const replay = page.getByRole("region", { name: "Replay of Ada's session" });
  await expect(replay.getByLabel("Replay step")).toHaveText("1 of 2");
  await expect(replay.getByLabel("What it ran")).toHaveText("MAIN.md");
  await replay.getByRole("button", { name: "Step forward" }).click();
  await expect(replay.getByLabel("What it ran")).toHaveText("rm notes.md");
  await expect(replay).toContainText("1 min after the one before");
  await page.getByRole("tab", { name: "Messages" }).click();
  await expect(page.getByText("No messages yet")).toBeVisible();

  // Its own worktree: on, then off again.
  await page.getByRole("tab", { name: "Git" }).click();
  await page.getByRole("button", { name: "Use own worktree" }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "worktree" }),
  ).toContainText("Now in its own worktree on agent/");
  await page.getByRole("button", { name: "Leave own worktree" }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "folder" }),
  ).toContainText("Back in its own folder");

  // MCP: a server added to this agent's own folder, then removed.
  await page.getByRole("tab", { name: "MCP" }).click();
  const mcp = page.getByRole("region", { name: "MCP servers of Ada" });
  await mcp.getByLabel("Server name").fill("fs");
  await mcp.getByLabel("Command or https address").fill("npx -y server-fs");
  await mcp.getByRole("button", { name: "Add" }).click();
  await expect(mcp.getByRole("list", { name: "Servers" })).toContainText(
    "npx -y server-fs",
  );
  await expect(mcp.getByRole("status")).toContainText("next start");
  await mcp.getByRole("button", { name: "Remove fs" }).click();
  await expect(mcp).toContainText("No MCP servers");

  // Hand off: a note and a message to the agent picked.
  await page.getByRole("button", { name: "hand off" }).click();
  const form = page.getByRole("form", { name: "Hand off this agent's work" });
  await form.getByLabel("What to pick up").fill("Finish the inbox tidy.");
  await form.getByRole("button", { name: "Hand off" }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Handed to" }),
  ).toContainText("Handed to Hippoherman. The note is Handoffs/");
});

test("leaving an agent's tab detaches its CLI, and coming back reattaches it", async ({
  page,
}) => {
  await page
    .getByLabel("Agents")
    .getByRole("button", { name: "+ Add agent" })
    .click();
  const add = page.getByRole("dialog", { name: "Add agent" });
  await add.getByRole("textbox", { name: "Name", exact: true }).fill("Ada");
  await add.getByRole("button", { name: "Next" }).click();
  await add.getByLabel("Folder in workspaces").selectOption("IT");
  await add.getByRole("button", { name: "Next" }).click();
  await add.getByRole("button", { name: "claude-sonnet-5-5" }).click();
  await add.getByRole("button", { name: "Next" }).click();
  await add
    .getByRole("textbox", { name: "Goal", exact: true })
    .fill("Tidy the inbox notes");
  await add.getByRole("button", { name: "Spawn" }).click();

  await expect(
    page.getByLabel("Terminal for Ada").locator(".xterm"),
  ).toHaveCount(1);
  const methods = async (): Promise<string[]> =>
    (await calls(page))
      .filter((call) => call.agent !== "hippoherman")
      .map((call) => call.method);
  await page.getByLabel("Agents").getByText("Ada").click();
  await expect.poll(methods).toEqual(["terminal_start"]);

  // TALK on the main card opens the main agent's tab: Ada's tab is left, so its CLI is detached.
  await page
    .getByLabel("Agents")
    .getByRole("button", { name: "TALK", exact: true })
    .first()
    .click();
  await expect.poll(methods).toEqual(["terminal_start", "terminal_detach"]);

  // Back on Ada's tab: the CLI is started again (reattached), not stopped.
  await page.getByLabel("Agents").getByText("Ada").click();
  await expect
    .poll(methods)
    .toEqual(["terminal_start", "terminal_detach", "terminal_start"]);
  expect((await calls(page)).at(-1)).toMatchObject({
    method: "terminal_start",
    block_tools: false,
  });
  expect(await methods()).not.toContain("terminal_stop");
});

test("TALK on the main agent's card puts the cursor in its message box", async ({
  page,
}) => {
  await page.getByRole("tab", { name: "tasks" }).click();
  await page
    .getByLabel("Agents")
    .getByRole("button", { name: "TALK", exact: true })
    .first()
    .click();
  await expect(page.getByRole("tab", { name: "terminal" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(
    page.getByRole("textbox", { name: /^Message / }).first(),
  ).toBeFocused();
});

test("after the backend restarts, the agent's program is started again", async ({
  page,
}) => {
  await expect(page.getByLabel("Live terminal").locator(".xterm")).toHaveCount(
    1,
  );
  const starts = async (): Promise<number> =>
    (await calls(page)).filter((call) => call.method === "terminal_start")
      .length;
  await expect.poll(starts).toBe(1);
  // The cards ask for each agent's state every few seconds; a new id in the answer means a restart.
  await page.waitForTimeout(3500);
  expect(await starts()).toBe(1); // the same backend: nothing is started twice
  await page.evaluate(
    () => ((window as unknown as { __boot: string }).__boot = "boot-2"),
  );
  await expect.poll(starts, { timeout: 10000 }).toBe(2);
  await expect(page.getByLabel("Live terminal").locator(".xterm")).toHaveCount(
    1,
  );
});

test("the terminal's state is a live region a screen reader announces", async ({
  page,
}) => {
  const state = page.getByRole("status", { name: "Terminal state" });
  await expect(state).toHaveText(/running|idle/);
  await expect(state).toHaveAttribute("role", "status");
});

test("focus mode dims the notes and the graph around the selected agent, and Escape leaves", async ({
  page,
}) => {
  await page
    .getByLabel("Agents")
    .getByRole("button", { name: "+ Add agent" })
    .click();
  const add = page.getByRole("dialog", { name: "Add agent" });
  await add.getByRole("textbox", { name: "Name", exact: true }).fill("Ada");
  await add.getByRole("button", { name: "Next" }).click();
  await add.getByLabel("Folder in workspaces").selectOption("IT");
  await add.getByRole("button", { name: "Next" }).click();
  await add.getByRole("button", { name: "claude-sonnet-5-5" }).click();
  await add.getByRole("button", { name: "Next" }).click();
  await add
    .getByRole("textbox", { name: "Goal", exact: true })
    .fill("Tidy the inbox notes");
  await add.getByRole("button", { name: "Spawn" }).click();
  const opacity = () =>
    page
      .locator("main.graph")
      .evaluate((node) => getComputedStyle(node).opacity);
  const focus = async (): Promise<void> => {
    await page.keyboard.press("Control+p");
    await page
      .getByRole("combobox", { name: "Command palette" })
      .fill("Focus on the selected agent");
    await page.keyboard.press("Enter");
  };
  // With no agent selected, the command does nothing.
  await focus();
  expect(await opacity()).toBe("1");
  await page.getByRole("button", { name: "TALK" }).last().click();
  await focus();
  await expect.poll(opacity).toBe("0.3");
  await page.keyboard.press("Escape");
  await expect.poll(opacity).toBe("1");
});

test("the terminal's state says crashed when its program ends with an error, and stopped when it is stopped", async ({
  page,
}) => {
  const state = page.getByRole("status", { name: "Terminal state" });
  await expect(state).toHaveText("idle");
  const push = (payload: Record<string, unknown>) =>
    page.evaluate((event) => {
      (
        window as unknown as { __sidecarEvent?: (payload: unknown) => void }
      ).__sidecarEvent?.({ event: "terminal", agent: "hippoherman", ...event });
    }, payload);
  await push({ exit: 1 });
  await expect(state).toHaveText("crashed");
  await push({ exit: 0, stopped: true });
  await expect(state).toHaveText("stopped");
});
