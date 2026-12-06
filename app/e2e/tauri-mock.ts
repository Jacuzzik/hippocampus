// Only the part of Playwright's Page this file uses, so the app can import it without Playwright.
type Page = {
  addInitScript<A>(fn: (arg: A) => void, arg: A): Promise<unknown> | unknown;
};

// Stands in for the Tauri bridge and the Python sidecar. It answers the same requests with the
// same shapes as core/__main__.py, so the UI runs unchanged. The Python side has its own tests.
// `orphan` adds a fourth note with no links, for the orphans toggle. `noVault` starts with no brain
// open, so the setup opens, until "open" is called. `signedIn` starts with a saved Claude key.
export async function mockSidecar(
  page: Page,
  options: {
    orphan?: boolean;
    noVault?: boolean;
    signedIn?: boolean;
    /** This build has the Hippocampus sign-in service set up (Settings > Account shows). */
    account?: boolean;
    intro?: boolean;
    /** Act out the very first start: the setup checklist opens by itself. */
    firstRun?: boolean;
    /** Methods that fail, to test what the user is told. */
    fail?: string[];
  } = {},
): Promise<void> {
  await page.addInitScript(
    (opts: {
      orphan: boolean;
      noVault: boolean;
      signedIn: boolean;
      account: boolean;
      intro: boolean;
      firstRun: boolean;
      fail: string[];
    }) => {
      // Tests start past the first-run setup checklist unless they ask for it.
      try {
        if (!opts.firstRun) {
          localStorage.setItem("hippocampus.setupSeen", "1");
          localStorage.setItem("hippocampus.tourSeen", "1");
        }
      } catch {
        /* storage blocked */
      }
      // Tests skip the start-up logo (Settings > Appearance), which otherwise covers the app for 12 seconds.
      try {
        const saved = JSON.parse(
          localStorage.getItem("hippocampus.prefs") ?? "{}",
        );
        if (!opts.intro && saved.intro === undefined)
          localStorage.setItem(
            "hippocampus.prefs",
            JSON.stringify({ ...saved, intro: "off" }),
          );
      } catch {
        /* storage blocked: the logo shows, the test is only slower */
      }
      const callbacks = new Map<number, (payload: unknown) => void>();
      const listeners = new Map<string, number[]>();
      let nextId = 1;
      const pending = new Map<number, (value: unknown) => void>();

      const graph = {
        nodes: [
          { id: "alpha.md", title: "Alpha", tags: ["idea"] },
          { id: "beta.md", title: "Beta", tags: [] },
          { id: "gamma.md", title: "Gamma", tags: ["idea"] },
        ],
        edges: [
          ["alpha.md", "beta.md"],
          ["beta.md", "gamma.md"],
        ],
      };
      if (opts.orphan)
        graph.nodes.push({ id: "delta.md", title: "Delta", tags: [] });
      let vaultOpen = !opts.noVault;
      // The Hippocampus account. Tests call window.__finishSignIn() to act out the browser coming back.
      let userShares = [
        {
          id: "s1",
          title: "Plan for Q4",
          expires_at: "2099-01-01T00:00:00Z",
          url: "https://site.test/share.html#s1",
        },
      ];
      const userAccount = {
        configured: opts.account,
        signed_in: false,
        waiting: false,
        consent: { sync: false, usage: false, asked: false },
        email: "",
        name: "",
        plan: "free",
      };
      (window as unknown as { __finishSignIn: () => void }).__finishSignIn =
        () => {
          Object.assign(userAccount, {
            signed_in: true,
            waiting: false,
            email: "ada@example.com",
            name: "Ada",
          });
        };
      // Every terminal start and stop, in order, for tests to read.
      // Tests set window.__boot to act out a backend restart.
      const bootId = () =>
        (window as unknown as { __boot?: string }).__boot ?? "boot-1";
      let shellOn = false;
      let telemetryOn = false;
      const NUMBER_LIMITS: Record<string, [number, number]> = {
        "ai.max_tool_calls": [1, 200],
        "memory.max_bytes": [1000, 1000000],
        "inbox.delivery_seconds": [1, 60],
      };
      const numbers: Record<string, number> = {
        "ai.max_tool_calls": 20,
        "memory.max_bytes": 32000,
        "inbox.delivery_seconds": 3,
      };
      const shellState = () => ({
        on: shellOn,
        sandbox_available: true,
        main: ["Shell: allowed for simple tasks."],
        agents: shellOn
          ? [
              "Shell: allowed for simple tasks.",
              "Your program runs in a sandbox.",
            ]
          : ["Shell: not available to this agent."],
        note: "Applies to agents on Claude Code.",
      });
      // Messages between agents, in the backend's schema; a sent message is added at the top.
      const inboxRows: Record<string, string>[] = [
        {
          id: "m-1",
          from: "hippoherman",
          to: "kevin",
          act: "request",
          subject: "Research the plan",
          body: "Read the audit and list the gaps.",
          work: "T-1",
          thread: "m-1",
          priority: "normal",
          created_at: "2026-10-29T12:30:00+00:00",
          state: "queued",
        },
        {
          id: "m-2",
          from: "kevin",
          to: "hippoherman",
          act: "done",
          subject: "Research done",
          body: "Three gaps found.",
          work: "T-1",
          thread: "m-1",
          priority: "normal",
          created_at: "2026-10-29T13:10:00+00:00",
          state: "delivered",
        },
        {
          id: "m-3",
          from: "kevin",
          to: "zed",
          act: "request",
          subject: "Lost message",
          body: "x",
          work: "",
          thread: "m-3",
          priority: "normal",
          created_at: "2026-10-28T09:00:00+00:00",
          state: "failed",
          failed: 'No agent has the id "zed".',
        },
      ];
      const terminalCalls: Record<string, unknown>[] = [];
      (window as unknown as { __terminalCalls: unknown }).__terminalCalls =
        terminalCalls;
      let savedAgents: unknown[] = [];
      // The Claude key is kept here, never sent back to the page: account reports only yes or no.
      let claudeKey: string | null = opts.signedIn ? "sk-saved" : null;
      const workspaceFolders = ["IT"];
      let crashRows: { at: string; source: string; message: string }[] = [];

      // The note text the drawer reads through the "read" method.
      const noteHistory: Record<string, { id: string; text: string }[]> = {};
      let mcpRows: {
        name: string;
        kind: string;
        command: string;
        env: string;
      }[] = [];
      const ownerCards: {
        id: string;
        title: string;
        body: string;
        source: string;
        status: string;
        depends_on: string[];
      }[] = [];
      const texts: Record<string, string> = {
        "alpha.md": [
          "# Alpha",
          "",
          "A first idea, see [[Beta]] and [[gamma|the last note]].",
          "",
          "## Steps",
          "",
          "- read the [docs](https://example.com)",
          "- check `config/settings.toml`",
          "",
          "```",
          "let x = 1;",
          "```",
          "",
        ].join("\n"),
        "beta.md": "# Beta\n",
        "gamma.md": "# Gamma\n\nNo links here.\n",
      };

      const emit = (name: string, payload: unknown) => {
        for (const id of listeners.get(name) ?? [])
          callbacks.get(id)?.({ event: name, payload, id });
      };

      // Tests call this to act out an event pushed by the backend.
      (
        window as unknown as { __sidecarEvent?: (payload: unknown) => void }
      ).__sidecarEvent = (payload) => emit("sidecar-event", payload);
      // Tests call this to act out a shell event, such as the system-wide dictation key (dictation-toggle).
      (
        window as unknown as {
          __emitEvent?: (name: string, payload: unknown) => void;
        }
      ).__emitEvent = emit;

      const diff =
        "--- /dev/null\n+++ b/ideas/new.md\n@@ -0,0 +1 @@\n+# New idea\n";

      async function chat(args: {
        params: { chat: number; text: string; continue?: boolean };
      }): Promise<unknown> {
        const { chat, text } = args.params;
        if (args.params.continue)
          return { reply: "Carried on to the end.", stopped: false };
        if (text.includes("many"))
          return { reply: "", stopped: false, limit: 20 };
        if (text.includes("long")) {
          // Runs until the user presses Stop.
          return new Promise((resolve) =>
            pending.set(chat, () => resolve({ reply: "", stopped: true })),
          );
        }
        if (text.includes("make")) {
          emit("sidecar-event", {
            event: "confirm",
            chat,
            call: "c1",
            name: "create_note",
            tier: "write",
            preview: diff,
          });
          return new Promise((resolve) =>
            pending.set(chat, (approved) =>
              resolve({
                reply: approved
                  ? "Created ideas/new.md."
                  : "Okay, I did not create it.",
                stopped: false,
              }),
            ),
          );
        }
        emit("sidecar-event", {
          event: "tool",
          chat,
          call: "t1",
          name: "search_notes",
          tier: "read",
          status: "running",
        });
        emit("sidecar-event", {
          event: "tool",
          chat,
          call: "t1",
          name: "search_notes",
          tier: "read",
          status: "done",
        });
        return { reply: "Found Alpha in projects/alpha.md.", stopped: false };
      }

      // The assistant tool allowlist the fake sidecar holds: null means every tool.
      let allowlist: string[] | null = null;

      // Control panel state the fake sidecar holds.
      let networkMode = "off";
      let budgetCaps = {
        app: { five_hour: 0, daily: 200000, weekly: 0, monthly: 0 },
        assistant: { five_hour: 20000, daily: 50000, weekly: 0, monthly: 0 },
      };
      // Each agent with its own caps (kevin has a daily cap), kept as the fake sidecar's state.
      let breakerLimits = { warn: 10000000, stop: 20000000 };
      let agentCaps: Record<
        string,
        { five_hour: number; daily: number; weekly: number; monthly: number }
      > = {
        kevin: { five_hour: 0, daily: 5000, weekly: 0, monthly: 0 },
      };
      const budgetUsed = {
        app: { five_hour: 4100, daily: 12400, weekly: 30100, monthly: 41000 },
        assistant: {
          five_hour: 3900,
          daily: 9800,
          weekly: 25000,
          monthly: 33000,
        },
      };
      // The budget as the Settings window reads it: caps, use, and each agent's own caps.
      const budgetView = () => ({
        caps: budgetCaps,
        used: budgetUsed,
        allowance,
        by_agent: { assistant: 12000, kevin: 3400 },
        agents: Object.fromEntries(
          Object.entries(agentCaps).map(([name, caps]) => [
            name,
            {
              caps,
              used: { five_hour: 0, daily: 3400, weekly: 0, monthly: 0 },
            },
          ]),
        ),
      });
      let allowance = false;
      let localServers: Record<string, string> = {};
      const activityRows = [
        {
          ts: "2026-10-27T09:12:04+00:00",
          kind: "approval",
          tool: "create_note",
          tier: "write",
          approved: true,
          agent: "hippoherman",
        },
        {
          ts: "2026-10-27T09:12:01+00:00",
          kind: "tool",
          tool: "search_notes",
          tier: "read",
          status: "done",
          agent: "kevin",
        },
        {
          ts: "2026-10-27T09:10:48+00:00",
          kind: "budget",
          text: "paused: assistant daily cap reached",
        },
        {
          ts: "2026-10-27T08:55:10+00:00",
          kind: "error",
          method: "chat",
          text: "network is Off: no call to api.anthropic.com",
        },
        {
          ts: "2026-10-27T08:50:00+00:00",
          kind: "setting",
          text: "network set to converse",
        },
      ];
      const hookRows: { id: string; name: string; kind: string }[] = [];
      const connectorRows = [
        {
          id: "ollama",
          kind: "check",
          name: "Local model (Ollama)",
          what: "Runs a model on this computer, with no key and no network.",
          state: "Connected",
          reason:
            "Answered at http://127.0.0.1:11434. Model in use: qwen2.5:1.5b.",
          needs: "",
          details: ["qwen2.5:1.5b", "llama3.2:3b"],
          checked: "2026-11-13T20:00:00+00:00",
        },
        {
          id: "github",
          kind: "check",
          name: "GitHub",
          what: "Open issues for an agent's folder, shown on the Monitor tab.",
          state: "Not connected",
          reason: "You are not logged in. Run `gh auth login`.",
          needs: "gh login",
          details: [],
          checked: "2026-11-13T20:00:00+00:00",
        },
        {
          id: "slack",
          kind: "card",
          name: "Slack",
          what: "One bot that answers in chosen channels and replies in threads.",
          state: "Needs setup",
          reason:
            "Save the app token (xapp-) and the bot token (xoxb-) under Settings.",
          needs: "An app token and a bot token",
          details: [],
          checked: "2026-11-13T20:00:00+00:00",
        },
      ];
      const jobRows = [
        {
          id: "link-check",
          name: "Weekly link check",
          kind: "link_check",
          every_days: 7,
          enabled: true,
          last_run: "2026-10-26T07:00:00+00:00",
        },
      ];
      let missionRows: {
        id: string;
        label: string;
        message: string;
        agent: string;
        every_minutes: number | null;
        days: number[];
        at: string;
        enabled: boolean;
        last_run: string | null;
      }[] = [];
      let helperRows: {
        id: number;
        prompt: string;
        status: string;
        result: string;
      }[] = [
        {
          id: 1,
          prompt: "Summarise the project notes",
          status: "done",
          result: "Three notes cover the roadmap.",
        },
      ];
      let skillRows = [
        {
          name: "tidy-notes",
          description: "Keeps the note list tidy",
          path: "skills/tidy-notes",
        },
      ];
      const keyRows = () => [
        {
          provider: "claude",
          label: "Claude (Anthropic)",
          saved: claudeKey !== null,
          hint: claudeKey ? claudeKey.slice(-4) : null,
        },
        { provider: "openai", label: "OpenAI", saved: false, hint: null },
      ];

      const extras = {
        updates: false,
        updateLast: null as null | Record<string, unknown>,
        calendar: false,
        notion: false,
        meaning: 0,
        trailOn: true,
        captured: [] as string[],
        demo: false,
        dictation: {
          ready: false,
          mode: "type",
          configured_model: "",
          listening: false,
        },
        teams: [] as string[],
        slack: {
          app: false,
          bot: false,
          on: false,
          team: "",
          botName: "",
          allowed: [] as string[],
        },
        sharedNotes: [
          {
            id: "s1",
            note: "Plan for Q4",
            expires_at: 4102444800,
            expired: false,
          },
          {
            id: "s2",
            note: "Old draft",
            expires_at: 1767225600,
            expired: true,
          },
        ] as {
          id: string;
          note: string;
          expires_at: number;
          expired: boolean;
        }[],
        answers: [] as string[],
        agentRules: [] as { label: string }[],
        agentWaiting: [] as Record<string, string>[],
        edited: {} as Record<string, string>,
        plugins: [] as Record<string, unknown>[],
      };
      (window as unknown as { __captured: string[] }).__captured =
        extras.captured;
      // Tests put an agent's waiting request here, and read how each was answered.
      (window as unknown as Record<string, unknown>).__agentWaiting =
        extras.agentWaiting;
      (window as unknown as Record<string, unknown>).__agentAnswers =
        extras.answers;
      async function sidecarCall(args: {
        method: string;
        params?: Record<string, unknown>;
      }): Promise<unknown> {
        if (opts.fail.includes(args.method))
          throw new Error(`mock: ${args.method} is set to fail`);
        switch (args.method) {
          case "engine":
            return {
              provider: "claude",
              model: "claude-sonnet-4-5",
              folder: "/home/me/notes",
            };
          case "issues":
            return { issues: [] };
          case "tokens":
            return { folders: {}, activity: {} };
          case "agents":
            return {
              agents:
                (window as unknown as { __agents?: unknown[] }).__agents ??
                savedAgents,
            };
          case "save_agents":
            savedAgents = (args.params?.agents as unknown[]) ?? [];
            (window as unknown as { __savedAgents: unknown[] }).__savedAgents =
              savedAgents;
            return { agents: savedAgents };
          case "graph":
            if (!vaultOpen) throw new Error("no vault is open");
            return graph;
          case "open":
            if (!String(args.params?.vault).startsWith("/"))
              throw new Error("vault folder not found");
            vaultOpen = true;
            return { vault: args.params?.vault };
          case "tasks":
            return {
              tasks: [
                {
                  id: "MDF-1",
                  title: "Ship the Tasks page",
                  status: "doing",
                  assignee: "hippoherman",
                  updatedAt: null,
                },
                {
                  id: "MDF-2",
                  title: "Check the Inbox feed",
                  status: "todo",
                  assignee: null,
                  updatedAt: null,
                },
                {
                  id: "MDF-3",
                  title: "Pick the release date",
                  status: "blocked",
                  assignee: "kevin",
                  updatedAt: null,
                  waiting: true,
                },
              ],
            };
          case "inbox":
            return {
              messages: inboxRows,
              acts: [
                "request",
                "inform",
                "note",
                "propose",
                "query",
                "agree",
                "refuse",
                "done",
              ],
            };
          case "inbox_search": {
            const words = String(args.params?.query ?? "").toLowerCase();
            return {
              messages: inboxRows.filter((m) =>
                `${m.subject} ${m.body} ${m.from} ${m.to}`
                  .toLowerCase()
                  .includes(words),
              ),
            };
          }
          case "inbox_thread":
            return {
              messages: inboxRows.filter(
                (m) => m.thread === args.params?.thread,
              ),
              markdown: "# Research the plan\n",
            };
          case "task_send": {
            const targets =
              args.params?.to === "all"
                ? ["hippoherman"]
                : [String(args.params?.to)];
            const ids = targets.map((to, i) => {
              const id = `m-new-${inboxRows.length + i}`;
              inboxRows.unshift({
                id,
                from: "user",
                to,
                act: "request",
                subject: String(args.params?.subject ?? ""),
                body: String(args.params?.body ?? ""),
                work: "",
                thread: id,
                priority: String(args.params?.priority ?? "normal"),
                created_at: "2026-11-12T08:00:00+00:00",
                state: "queued",
              });
              return id;
            });
            return { id: ids[0], ids };
          }
          case "settings":
            return {
              general: { vault: "data/brains/Hippocampus", network: "off" },
              agents: {
                provider: "claude",
                model: "claude-sonnet-5-5",
                ollama: "qwen2.5:1.5b",
              },
              budgets: {
                app: { five_hour: 0, daily: 0, weekly: 0, monthly: 0 },
                assistant: {
                  five_hour: 0,
                  daily: 50000,
                  weekly: 0,
                  monthly: 0,
                },
                max_tool_calls: numbers["ai.max_tool_calls"],
              },
              memory: { max_bytes: numbers["memory.max_bytes"] },
              inbox: { delivery_seconds: numbers["inbox.delivery_seconds"] },
              limits: NUMBER_LIMITS,
              shell: shellState(),
            };
          case "set_number": {
            const key = String(args.params?.key);
            const value = Number(args.params?.value);
            const limits = NUMBER_LIMITS[key];
            if (!limits || !(value >= limits[0] && value <= limits[1]))
              throw new Error(
                `${key} must be a whole number from ${limits?.[0]} to ${limits?.[1]}`,
              );
            numbers[key] = value;
            return { key, value };
          }
          case "set_agent_shell":
            shellOn = Boolean(args.params?.on);
            return shellState();
          case "telemetry":
            return {
              enabled: telemetryOn,
              path: "/home/me/.hippocampus/telemetry.jsonl",
            };
          case "set_telemetry":
            telemetryOn = Boolean(args.params?.on);
            return {
              enabled: telemetryOn,
              path: "/home/me/.hippocampus/telemetry.jsonl",
            };
          case "memory":
            return {
              notes: [
                {
                  agent: "god",
                  bytes: 4096,
                  updated_at: "2026-10-29T13:30",
                  rules: 4,
                  notes: 12,
                  repeated: 2,
                },
                { agent: "kevin", bytes: 2048, updated_at: "2026-10-28T09:12" },
                {
                  agent: "oscar",
                  bytes: 30000,
                  updated_at: "2026-10-27T08:00",
                },
              ],
              max_bytes: 32000,
            };
          case "user_account":
            return structuredClone(userAccount);
          case "user_sign_in":
            if (!userAccount.configured)
              throw new Error("Accounts are not set up in this build yet.");
            userAccount.waiting = true;
            return { url: "https://auth.test/auth/v1/authorize" };
          case "user_sign_in_cancel":
            userAccount.waiting = false;
            return structuredClone(userAccount);
          case "user_sign_out":
          case "user_delete":
            Object.assign(userAccount, {
              signed_in: false,
              email: "",
              name: "",
            });
            return structuredClone(userAccount);
          case "user_sync_save":
            return { saved: ["agents", "settings"], usage_days: 0 };
          case "user_sync_fetch":
            return {
              fetched: ["agents", "settings"],
              saved_at: "2026-11-18T00:00:00Z",
            };
          case "user_shares":
            return { shares: structuredClone(userShares) };
          case "user_share_delete":
            userShares = userShares.filter((x) => x.id !== args.params?.id);
            return { shares: structuredClone(userShares) };
          case "share":
            return {
              url: "https://site.test/share.html#new",
              expires_in: { "1h": 3600, "1d": 86400, "7d": 604800 }[
                String(args.params?.expires ?? "1h")
              ],
              needs_password: Boolean(args.params?.password),
            };
          case "user_consent":
            userAccount.consent = {
              sync: args.params?.sync === true,
              usage: args.params?.usage === true,
              asked: true,
            };
            return structuredClone(userAccount);
          case "user_plan":
            return { plan: userAccount.plan, signed_in: userAccount.signed_in };
          case "account":
            return {
              claude: claudeKey !== null,
              model: claudeKey !== null ? "claude-sonnet-5-5" : "qwen2.5:1.5b",
              provider: claudeKey !== null ? "claude" : "ollama",
              ready: claudeKey !== null,
              // A test sets window.__noOllama to act out no key and no Ollama.
              local:
                claudeKey !== null ||
                !(window as unknown as { __noOllama?: boolean }).__noOllama,
            };
          case "read": {
            const path = String(args.params?.path);
            if (!(path in texts)) throw new Error(`mock: no note ${path}`);
            return { id: path, text: texts[path] };
          }
          // The graph's right-click actions, as core/__main__.py answers them.
          case "note_text":
            return {
              id: args.params?.path,
              text: texts[String(args.params?.path)],
            };
          case "note_save": {
            const at = String(args.params?.path);
            const kept = (noteHistory[at] ??= []);
            kept.unshift({
              id: String(1_800_000_000_000 + kept.length),
              text: texts[at] ?? "",
            });
            texts[at] = String(args.params?.text);
            return { saved: `edited ${at}` };
          }
          case "search_all": {
            const q = String(args.params?.query ?? "").toLowerCase();
            return {
              notes: Object.keys(texts)
                .filter((path) =>
                  (path + texts[path]).toLowerCase().includes(q),
                )
                .map((path) => ({
                  path,
                  title: path.replace(/\.md$/, ""),
                  snippet: "",
                })),
              messages: "release".includes(q)
                ? [
                    {
                      id: "m9",
                      from: "pam",
                      to: "user",
                      subject: "Release notes",
                      snippet: "",
                    },
                  ]
                : [],
              tasks: [],
              events: [],
              agents: "hippoherman".includes(q)
                ? [{ id: "hippoherman", name: "Hippoherman" }]
                : [],
            };
          }
          case "remote_status":
            return {
              state: "connected",
              url: "https://claude.ai/code/session_mock",
            };
          case "agent_worktree": {
            const list = savedAgents as {
              id: string;
              folder?: string;
              worktree_of?: string;
              branch?: string;
            }[];
            const one = list.find((a) => a.id === args.params?.agent);
            if (!one)
              throw new Error("Only an added agent can have a worktree.");
            if (args.params?.on) {
              one.worktree_of = one.folder;
              one.folder = `${one.folder}-worktrees/${one.id}`;
              one.branch = `agent/${one.id}`;
            } else {
              one.folder = one.worktree_of;
              delete one.worktree_of;
              delete one.branch;
            }
            return { agent: { ...one }, restart: true };
          }
          case "mcp_servers":
            return { servers: mcpRows };
          case "mcp_add":
            mcpRows.push({
              name: String(args.params?.name),
              kind: "stdio",
              command: String(args.params?.line),
              env: "",
            });
            return { servers: mcpRows, restart: true };
          case "mcp_remove":
            mcpRows = mcpRows.filter((r) => r.name !== args.params?.name);
            return { servers: mcpRows, restart: true };
          case "cards":
            return { cards: ownerCards };
          case "card_create": {
            const card = {
              id: `c${ownerCards.length + 1}`,
              title: String(args.params?.title),
              body: String(args.params?.body),
              source: "",
              status: "todo",
              depends_on: [],
            };
            ownerCards.push(card);
            return { card };
          }
          case "card_update": {
            const card = ownerCards.find((row) => row.id === args.params?.id);
            if (!card) throw new Error("no card with that id");
            if (args.params?.title !== undefined)
              card.title = String(args.params.title);
            if (args.params?.body !== undefined)
              card.body = String(args.params.body);
            if (Array.isArray(args.params?.depends_on))
              card.depends_on = args.params.depends_on.map(String);
            if (args.params?.status !== undefined) {
              // Like the backend: a card moves to doing only when every card it waits on is done.
              const open = card.depends_on.filter(
                (id) =>
                  ownerCards.find((row) => row.id === id)?.status !== "done",
              );
              if (args.params.status === "doing" && open.length > 0)
                throw new Error(`waits on open cards: ${open.join(", ")}`);
              card.status = String(args.params.status);
            }
            return { card };
          }
          case "card_from_note": {
            const card = {
              id: `c${ownerCards.length + 1}`,
              title:
                String(args.params?.text ?? "")
                  .trim()
                  .split("\n")[0] ?? "",
              body: String(args.params?.text ?? ""),
              source: String(args.params?.path),
              status: "todo",
              depends_on: [] as string[],
            };
            if (!card.title)
              throw new Error("Select some text in the note first.");
            ownerCards.push(card);
            return { card };
          }
          case "card_note":
            return { note: `Cards/${String(args.params?.id)}.md` };
          case "playbook_run":
            return { message: "m2", steps: 3 };
          case "handoff":
            return {
              note: `Handoffs/2026-11-23 1400 ${String(args.params?.from)} to Hippoherman.md`,
              message: "m1",
            };
          case "breakers":
            return {
              breakers:
                (window as unknown as { __breakers?: unknown[] }).__breakers ??
                [],
            };
          case "fleet":
            return {
              path: "/home/me/.hippocampus/office/fleet.json",
              requests: "/home/me/.hippocampus/office/requests",
              commits: "/home/me/.hippocampus/office/commits",
              // Fleet rows (core/fleet.py); a test sets __fleetAgents to show other agents' boss and online state.
              agents: (window as unknown as { __fleetAgents?: unknown[] })
                .__fleetAgents ?? [
                { id: "hippoherman", status: "idle", boss: null, online: true },
              ],
            };
          // Note history, as core/session_notes.py answers it.
          case "note_history":
            return {
              id: args.params?.path,
              versions: (noteHistory[String(args.params?.path)] ?? []).map(
                (v) => ({
                  id: v.id,
                  time: Number(v.id),
                  chars: v.text.length,
                  first: v.text.split("\n").find((l) => l.trim()) ?? "",
                }),
              ),
            };
          case "note_version":
          case "note_restore": {
            const at = String(args.params?.path);
            const kept = (noteHistory[at] ?? []).find(
              (v) => v.id === args.params?.version,
            );
            if (!kept) throw new Error("That version is no longer kept.");
            if (args.method === "note_restore") {
              const list = (noteHistory[at] ??= []);
              list.unshift({
                id: String(1_800_000_000_000 + list.length),
                text: texts[at] ?? "",
              });
              texts[at] = kept.text;
            }
            return { id: at, version: kept.id, text: kept.text };
          }
          case "note_colour":
            return { changed: [args.params?.path] };
          case "note_delete":
            return { deleted: [args.params?.path] };
          case "chat":
            return chat(
              args as unknown as { params: { chat: number; text: string } },
            );
          case "confirm": {
            const params = args.params as { call: string; approve: boolean };
            const w = window as unknown as {
              __approvals?: { call: string }[];
              __decided?: [string, boolean][];
            };
            w.__approvals = (w.__approvals ?? []).filter(
              (a) => a.call !== params.call,
            );
            (w.__decided ??= []).push([params.call, params.approve]);
            // The fake sidecar keeps one pending chat per card: find it through the call id.
            for (const [chat, resolve] of pending) {
              resolve(params.approve);
              pending.delete(chat);
              emit("sidecar-event", {
                event: "tool",
                chat,
                call: params.call,
                name: "create_note",
                tier: "write",
                status: params.approve ? "done" : "declined",
              });
            }
            return { call: params.call };
          }
          case "tools": {
            const rows = [
              { name: "read_note", tier: "read" },
              { name: "create_note", tier: "write" },
            ];
            return {
              tools: rows.map((t) => ({
                ...t,
                allowed: allowlist === null || allowlist.includes(t.name),
              })),
              every: allowlist === null,
            };
          }
          case "set_tools":
            allowlist = (args.params?.names ?? null) as string[] | null;
            return { names: allowlist };
          case "stop":
            for (const [chat, resolve] of pending) {
              resolve(undefined);
              pending.delete(chat);
            }
            return { stopped: true };
          // The control panel: the same shapes as core/__main__.py answers.
          case "network":
            return {
              mode: networkMode,
              modes: ["off", "listen", "converse", "open"],
            };
          case "set_network":
            networkMode = String(args.params?.mode);
            return {
              mode: networkMode,
              modes: ["off", "listen", "converse", "open"],
            };
          case "budget":
            return budgetView();
          case "breaker_limits":
            return breakerLimits;
          case "set_breaker_limits": {
            // Refuses like core/session_settings.py: whole numbers from 1, stop above warn.
            const warn = args.params?.warn as number;
            const stop = args.params?.stop as number;
            if (!Number.isInteger(warn) || warn < 1)
              throw new Error('"warn" must be a whole number of 1 or more');
            if (!Number.isInteger(stop) || stop < 1)
              throw new Error('"stop" must be a whole number of 1 or more');
            if (stop <= warn) throw new Error('"stop" must be above "warn"');
            breakerLimits = { warn, stop };
            return breakerLimits;
          }
          case "set_agent_budget": {
            const name = String(args.params?.agent);
            const caps = args.params?.caps as (typeof agentCaps)[string];
            agentCaps = Object.values(caps).some((v) => v > 0)
              ? { ...agentCaps, [name]: caps }
              : Object.fromEntries(
                  Object.entries(agentCaps).filter(([k]) => k !== name),
                );
            return budgetView();
          }
          case "set_budget":
            budgetCaps = args.params as typeof budgetCaps;
            return { caps: budgetCaps, used: budgetUsed, allowance };
          case "budget_allow":
            allowance = true;
            return { allowance: true };
          case "save_export":
            return {
              path: `/home/me/.hippocampus/exports/20261114-${String(args.params?.name)}`,
            };
          case "export_notes":
            return {
              path: "/home/me/.hippocampus/exports/20261114-notes.zip",
              notes: 3,
            };
          case "clear_activity":
            return { rows: [] };
          case "export_activity":
            return {
              path: "/home/me/.hippocampus/exports/activity-log.md",
              rows: activityRows.filter(
                (row) =>
                  (!args.params?.agent || row.agent === args.params.agent) &&
                  (!args.params?.kind || row.kind === args.params.kind),
              ).length,
            };
          case "activity":
            // A test sets window.__newActivity to act out a line written after the tab was read.
            return {
              rows: (window as unknown as { __newActivity?: boolean })
                .__newActivity
                ? [
                    {
                      ts: "2026-10-27T10:00:00+00:00",
                      kind: "setting",
                      text: "pushed by an event",
                    },
                    ...activityRows,
                  ]
                : activityRows,
            };
          case "asks":
            return {
              asks: [
                {
                  call: "ask-1",
                  question: "Which folder should the new note go in?",
                },
              ],
              // Tests put waiting tool approvals here; confirm removes them.
              approvals:
                (
                  window as unknown as {
                    __approvals?: {
                      call: string;
                      name: string;
                      preview: string;
                    }[];
                  }
                ).__approvals ?? [],
              agent_waiting: extras.agentWaiting,
              agent_rules: extras.agentRules,
            };
          case "approvals_state":
            return { waiting: extras.agentWaiting, rules: extras.agentRules };
          case "approvals_answer": {
            const at = extras.agentWaiting.findIndex(
              (r) => r.id === args.params?.id,
            );
            const [row] = extras.agentWaiting.splice(at, 1);
            extras.answers.push(`${row?.id}:${String(args.params?.decision)}`);
            if (args.params?.decision === "folder" && row)
              extras.agentRules.push({ label: row.rule ?? "" });
            return {};
          }
          case "approvals_rule_remove":
            extras.agentRules.splice(Number(args.params?.index), 1);
            return {};
          case "answer":
            return { call: args.params?.call };
          case "memory_status":
            return {
              ready: false,
              reason:
                "No embedding model is installed, so search by meaning is not set up. Text search still works.",
              max_bytes: 32000,
            };
          case "memory_search":
            // As core/memory.py: a search by meaning with no model answers text search and says why.
            return {
              mode: "text",
              hits: ["ideas/memory.md"],
              notice:
                (window as unknown as { __memoryNotice?: string })
                  .__memoryNotice ??
                (args.params?.mode === "meaning"
                  ? "Search by meaning needs Ollama with an embedding model. Text search still works."
                  : undefined),
            };
          case "system":
            return { cpu: 42, ram: 61, swap: 12, disk: 33, disk_free: 120.5 };
          case "chat_history":
            return { sessions: [] };
          case "current_session":
            return { session: "mock-session" };
          case "chat_history_save":
            return { saved: true };
          case "agent_session":
          case "new_session":
            return { session: "mock-session" };
          case "provider_status":
            return { clis: [] };
          case "set_local_server": {
            const provider = String(args.params?.provider);
            const address = String(args.params?.address ?? "").trim();
            if (
              address &&
              !/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(address)
            )
              throw new Error("Only addresses on this computer are accepted.");
            localServers = {
              ...Object.fromEntries(
                Object.entries(localServers).filter(([k]) => k !== provider),
              ),
              ...(address ? { [provider]: address } : {}),
            };
            return {
              servers: { ...localServers },
              local: [
                { provider: "ollama", running: true },
                { provider: "lmstudio", running: false },
                { provider: "vllm", running: false },
              ],
            };
          }
          case "local_status":
            return {
              servers: [
                { provider: "ollama", running: true },
                { provider: "lmstudio", running: false },
                { provider: "vllm", running: false },
              ],
            };
          case "set_vault":
            if (!String(args.params?.vault).startsWith("/"))
              throw new Error("vault folder not found");
            vaultOpen = true;
            return { vault: args.params?.vault, notes: 3 };
          case "remove_data":
            return { removed: true };
          case "record_crash":
            crashRows.unshift({
              at: String(args.params?.at),
              source: String(args.params?.source),
              message: String(args.params?.message),
            });
            return { ok: true };
          case "crashes":
            return { crashes: crashRows };
          case "clear_crashes":
            crashRows = [];
            return { crashes: [] };
          case "workspaces":
            return { root: "/home/me/workspaces", folders: workspaceFolders };
          case "create_workspace":
            workspaceFolders.push(String(args.params?.name));
            return {
              root: "/home/me/workspaces",
              folders: [...workspaceFolders],
            };
          case "terminal_start":
            terminalCalls.push({ method: args.method, ...args.params });
            return { running: true };
          case "terminal_stop":
            terminalCalls.push({ method: args.method, ...args.params });
            return { ok: true };
          case "terminal_detach":
            terminalCalls.push({ method: args.method, ...args.params });
            return { running: true };
          case "logs":
            return {
              path: "/home/me/.hippocampus/logs/backend.log",
              lines: [
                "2026-11-12 10:00:00 INFO hippocampus.core: Synced vault",
                "2026-11-12 10:00:05 WARNING hippocampus.core: slow call",
              ],
            };
          case "terminal_input": {
            // A test reads window.__typed to see what was typed into a terminal.
            const w = window as unknown as { __typed?: string[] };
            (w.__typed ??= []).push(String(args.params?.data));
            return { ok: true };
          }
          case "terminal_resize":
            return { ok: true };
          case "context_action": {
            // Mirrors core/context_commands.py: the CLI's own command is typed (text, then Enter); no line when none.
            const w = window as unknown as {
              __cliCommand?: string;
              __typed?: string[];
            };
            const cli =
              (w.__cliCommand ?? "").trim().split(/\s+/)[0]?.split("/").pop() ??
              "";
            const table: Record<string, Record<string, string>> = {
              claude: { compact: "/compact", clear: "/clear" },
              codex: { compact: "/compact", clear: "/new" },
              gemini: { compact: "/compress", clear: "/clear" },
            };
            const line = table[cli]?.[String(args.params?.action)] ?? null;
            if (line) (w.__typed ??= []).push(line, "\r");
            return { cli, line };
          }
          case "terminal_context": {
            // A test sets window.__contextEstimated to act out a CLI that does not report its context.
            const estimated = Boolean(
              (window as unknown as { __contextEstimated?: boolean })
                .__contextEstimated,
            );
            return {
              percent: 42,
              estimate: estimated,
              source: estimated
                ? "codex screen size (estimate)"
                : "Claude Code",
            };
          }
          case "provider_usage": {
            const days = (values: number[]) => [
              ...Array.from({ length: 14 - values.length }, () => 0),
              ...values,
            ];
            return {
              today: "2026-11-17",
              days: 14,
              providers: [
                {
                  id: "claude",
                  name: "Claude Code",
                  found: true,
                  note: "",
                  today: 120000,
                  week: 900000,
                  month: 2400000,
                  models: [
                    { model: "claude-sonnet-5-5", tokens: 1800000 },
                    { model: "claude-haiku-5-5", tokens: 600000 },
                  ],
                  days: days([300000, 480000, 120000]),
                },
                {
                  id: "codex",
                  name: "Codex",
                  found: true,
                  note: "",
                  today: 0,
                  week: 40000,
                  month: 90000,
                  models: [{ model: "gpt-6-luna", tokens: 90000 }],
                  days: days([40000, 0, 0]),
                },
                {
                  id: "antigravity",
                  name: "Antigravity",
                  found: true,
                  note: "16 conversations on this computer. Antigravity keeps no token counts here, so its use cannot be shown.",
                  today: 0,
                  week: 0,
                  month: 0,
                  models: [],
                  days: days([]),
                },
                ...(
                  [
                    ["opencode", "OpenCode", false, "not set up"],
                    ["ollama", "Ollama", true, "installed"],
                    ["openai", "OpenAI", true, "key saved"],
                    ["xai", "xAI Grok", false, "not set up"],
                    ["moonshot", "Moonshot Kimi", false, "not set up"],
                    ["gemini", "Google Gemini (API)", false, "not set up"],
                    ["qwen", "Alibaba Qwen", false, "not set up"],
                    ["deepseek", "DeepSeek", false, "not set up"],
                    ["mistral", "Mistral", false, "not set up"],
                    ["groq", "Groq", false, "not set up"],
                    ["openrouter", "OpenRouter", false, "not set up"],
                  ] as const
                ).map(([id, name, found, setup]) => ({
                  id,
                  name,
                  found,
                  setup,
                  note: "",
                  today: 0,
                  week: 0,
                  month: 0,
                  models: [],
                  days: days([]),
                })),
              ],
            };
          }
          case "briefing_build":
          case "briefing_blocks_set": {
            if (args.method === "briefing_blocks_set")
              extras.trailOn = Boolean(args.params?.on);
            const blocks = [
              {
                id: "base",
                title: "Rules and role",
                size: 4200,
                optional: false,
                on: true,
              },
              {
                id: "trail",
                title: "Trail note",
                size: 380,
                optional: true,
                on: extras.trailOn,
              },
              {
                id: "limits",
                title: "Start-up inbox, tools and limits",
                size: 900,
                optional: false,
                on: true,
              },
            ];
            const size = blocks
              .filter((b) => b.on)
              .reduce((n, b) => n + b.size, 0);
            return {
              text: "1. Role\nYou are an agent.",
              size,
              limit: 16000,
              blocks,
              problems: [],
              version: 10,
              hash: "abcd1234",
            };
          }
          case "trail_notes":
            return { rows: [], on: extras.trailOn };
          case "editor_tree": {
            const path = String(args.params?.path ?? "");
            return {
              rows: path
                ? [{ name: "util.ts", path: "src/util.ts", dir: false }]
                : [
                    { name: "src", path: "src", dir: true },
                    { name: "notes.md", path: "notes.md", dir: false },
                  ],
            };
          }
          case "editor_read":
            return {
              path: args.params?.path,
              text:
                extras.edited[String(args.params?.path)] ?? "# Notes\nhello\n",
              size: 14,
            };
          case "editor_save":
            extras.edited[String(args.params?.path)] = String(
              args.params?.text,
            );
            return { path: args.params?.path, size: 1 };
          case "editor_git":
            return {
              repo: true,
              branch: "main",
              files: [{ state: "M", path: "notes.md" }],
              branches: ["main", "feature"],
            };
          case "editor_diff":
            return { text: "@@ -1 +1 @@\n-hello\n+hello world" };
          case "editor_history":
            return {
              rows: [
                {
                  sha: "abc1234",
                  author: "Ada",
                  date: "2026-11-20",
                  subject: "first commit",
                },
              ],
            };
          case "editor_compare":
            return {
              base: args.params?.base,
              head: args.params?.head,
              ahead: 2,
              behind: 1,
              files: [{ state: "A", path: "src/new.ts" }],
            };
          case "editor_search":
            return {
              rows: [{ path: "notes.md", line: 2, text: "hello world" }],
            };
          case "editor_replace":
            return { files: ["notes.md"], count: 1 };
          case "editor_commit":
            return {
              repo: true,
              branch: "main",
              files: [],
              branches: ["main", "feature"],
            };
          case "slack_status":
          case "slack_allowlist_set":
          case "slack_set_tokens":
          case "slack_test":
          case "slack_enable":
          case "slack_disable": {
            const s = extras.slack;
            if (args.method === "slack_allowlist_set")
              s.allowed = [...((args.params?.user_ids as string[]) ?? [])];
            if (args.method === "slack_set_tokens") {
              const p = args.params ?? {};
              if ("app_token" in p) s.app = Boolean(p.app_token);
              if ("bot_token" in p) s.bot = Boolean(p.bot_token);
              s.on = false;
              s.team = "";
              s.botName = "";
            }
            if (args.method === "slack_test") {
              if (!s.app || !s.bot)
                throw new Error("Save both Slack tokens first.");
              s.team = "Acme";
              s.botName = "hippo";
            }
            if (args.method === "slack_enable") {
              if (!s.app || !s.bot)
                throw new Error("Save both Slack tokens first.");
              s.on = true;
            }
            if (args.method === "slack_disable") s.on = false;
            // Tokens are reported as saved or not, never as values.
            return {
              app_token: s.app,
              bot_token: s.bot,
              on: s.on,
              connected: s.on,
              team: s.team,
              bot: s.botName,
              error: "",
              forwarded: 3,
              answered: 2,
              allowed_user_ids: [...s.allowed],
            };
          }
          case "share_list":
            return { shares: structuredClone(extras.sharedNotes) };
          case "share_revoke":
            extras.sharedNotes = extras.sharedNotes.filter(
              (x) => x.id !== args.params?.id,
            );
            return { shares: structuredClone(extras.sharedNotes) };
          case "teams_state":
          case "team_create":
          case "team_join":
          case "team_leave": {
            if (args.method === "team_create") extras.teams.push("Core team");
            if (args.method === "team_leave") extras.teams.length = 0;
            const teams = extras.teams.map((name) => ({
              id: "11111111-1111-1111-1111-111111111111",
              name,
              role: "owner",
              code: "abcdef012345",
            }));
            return {
              signed_in: true,
              configured: true,
              teams,
              members: teams.length
                ? [{ email: "a@x.org", role: "owner" }]
                : undefined,
              shared: teams.length
                ? {
                    agents: ["Ada"],
                    tasks: ["Ship it (doing)"],
                    notes: ["Team/Plan.md"],
                  }
                : undefined,
            };
          }
          case "team_save":
            return { agents: 1, tasks: 1, notes: 1 };
          case "team_get":
            return {
              agents_added: ["Ada"],
              notes_written: 1,
              notes_unchanged: 0,
            };
          case "dictation_state":
          case "dictation_set": {
            if (args.method === "dictation_set") {
              extras.dictation.mode = String(args.params?.mode);
              extras.dictation.configured_model = String(
                args.params?.model ?? "",
              );
            }
            return {
              ready: extras.dictation.ready,
              recorder: extras.dictation.ready ? "pw-record" : null,
              engine: extras.dictation.ready ? "whisper.cpp" : null,
              typer: "wtype",
              copier: "wl-copy",
              model: "",
              missing: extras.dictation.ready
                ? []
                : [
                    {
                      what: "A speech-to-text program",
                      how: "Install whisper.cpp (on Arch: yay -S whisper.cpp) and a model.",
                    },
                  ],
              recording: false,
              hotkey:
                args.method === "dictation_set" && args.params?.hotkey
                  ? String(args.params.hotkey)
                  : "Ctrl+Alt+Space",
              mode: extras.dictation.mode,
              configured_model: extras.dictation.configured_model,
            };
          }
          case "dictation_start":
            extras.dictation.listening = true;
            return { recording: true };
          case "dictation_stop":
            extras.dictation.listening = false;
            return {
              text: "hello from the microphone",
              did: "typed with wtype",
            };
          case "usage_stats":
            return {
              statement:
                "These numbers are counted on this computer from your own activity log. Nothing is collected, nothing is sent anywhere, and there is no account or identifier behind them.",
              total: 7,
              since: "2026-11-20",
              kinds: [
                { name: "tool", count: 5 },
                { name: "approval", count: 2 },
              ],
              tools: [{ name: "read_note", count: 4 }],
              agents: [{ name: "kelly", count: 3 }],
              approvals: { asked: 2, approved: 1, declined: 1 },
              failed_tools: 1,
              days: Array.from({ length: 14 }, (_, i) => ({
                day: `2026-11-${String(i + 11).padStart(2, "0")}`,
                count: i % 3,
              })),
              file: "/data/storage/activity.jsonl",
            };
          case "demo_state":
            return { in_demo: extras.demo, notes: 14, label: "Demo vault" };
          case "demo_open":
            extras.demo = true;
            return { in_demo: true, notes: 14, label: "Demo vault" };
          case "demo_leave":
            extras.demo = false;
            return { in_demo: false, notes: 14, label: "Demo vault" };
          case "capture":
            extras.captured.push(String(args.params?.text ?? ""));
            return { path: "Inbox.md", line: String(args.params?.text ?? "") };
          case "update_state":
            return {
              on: extras.updates,
              current: "0.1.0",
              last: extras.updateLast,
              page: "https://github.com",
            };
          case "update_set":
            extras.updates = Boolean(args.params?.on);
            return {
              on: extras.updates,
              current: "0.1.0",
              last: extras.updateLast,
              page: "",
            };
          case "update_check":
            extras.updateLast = {
              latest: "v0.2.0",
              newer: true,
              notes: "Faster graph.",
              text: "Version v0.2.0 is out.",
              url: "https://github.com",
            };
            return {
              on: true,
              current: "0.1.0",
              last: extras.updateLast,
              page: "",
            };
          case "calendar_link_state":
          case "calendar_read":
            return {
              connected: extras.calendar,
              name: "Work",
              events: extras.calendar
                ? [{ date: "2026-11-24", time: "09:00", title: "Stand-up" }]
                : [],
              read_at: "",
            };
          case "calendar_link_set":
            extras.calendar = true;
            return {
              connected: true,
              name: "Work",
              events: [
                { date: "2026-11-24", time: "09:00", title: "Stand-up" },
              ],
              read_at: "",
            };
          case "calendar_link_clear":
            extras.calendar = false;
            return { connected: false, name: "", events: [], read_at: "" };
          case "notion_state":
            return { connected: extras.notion, folder: "Notion" };
          case "notion_connect":
            extras.notion = true;
            return { connected: true, folder: "Notion" };
          case "notion_disconnect":
            extras.notion = false;
            return { connected: false, folder: "Notion" };
          case "notion_search":
            return {
              results: [
                {
                  id: "a".repeat(32),
                  kind: "page",
                  title: "Roadmap",
                  edited: "2026-11-20",
                  url: "",
                },
              ],
            };
          case "notion_import":
            return { path: "Notion/Roadmap.md", title: "Roadmap" };
          case "semantic_state":
            return {
              model: "nomic-embed-text",
              notes: extras.meaning,
              built: extras.meaning > 0,
            };
          case "semantic_build":
            extras.meaning = 12;
            return {
              model: "nomic-embed-text",
              notes: 12,
              built: true,
              read: 12,
            };
          case "semantic_search":
            return {
              results: [{ path: "Projects/Hippocampus.md", score: 0.81 }],
            };
          case "plugin_list":
          case "plugin_enable":
          case "plugin_remove":
            if (args.method === "plugin_remove") extras.plugins = [];
            if (args.method === "plugin_enable")
              extras.plugins = extras.plugins.map((p) => ({
                ...p,
                enabled: Boolean(args.params?.on),
              }));
            return { plugins: extras.plugins };
          case "plugin_install":
            extras.plugins = [
              {
                name: "writer",
                version: "1.0",
                description: "Drafting skills",
                skills: 2,
                commands: 1,
                helpers: 0,
                servers: [],
                enabled: true,
              },
            ];
            return { plugins: extras.plugins };
          case "mail_status":
          case "mail_connect":
          case "mail_scan":
          case "mail_disconnect":
          case "purchases_import":
          case "purchases_remove": {
            const w = window as unknown as {
              __mail?: string;
              __files?: string[];
            };
            const files = (w.__files ??= []);
            if (args.method === "purchases_import") {
              const p = args.params as { name: string; data: string };
              if (!p.name.endsWith(".csv"))
                throw "Nothing that looks like a purchase or a subscription was found in this file.";
              files.push(p.name);
            }
            if (args.method === "purchases_remove") {
              const p = args.params as { name: string };
              files.splice(files.indexOf(p.name), 1);
            }
            const bank = files.length
              ? [
                  {
                    name: "SPOTIFY",
                    store: "bank",
                    store_name: "statement",
                    price: 21.99,
                    currency: "",
                    period: "month",
                    status: "active",
                    last: "2026-11-14",
                    renews: "",
                    charges: 4,
                    how: "repeated charges",
                    sources: ["file"],
                    evidence: [
                      { date: "2026-11-14", subject: "SPOTIFY (purchase)" },
                    ],
                  },
                ]
              : [];
            const fileRows = files.map((name) => ({
              name,
              added: "2026-11-23T18:00:00+00:00",
              events: 5,
            }));
            if (args.method === "mail_connect") {
              const p = args.params as { email: string; password: string };
              if (!p.password.startsWith("abcd"))
                throw "Gmail refused the sign-in. Use an app password.";
              w.__mail = p.email;
            }
            if (args.method === "mail_disconnect") w.__mail = undefined;
            if (!w.__mail)
              return {
                connected: false,
                account: "",
                scanned_at: "",
                read: 0,
                messages: 0,
                files: fileRows,
                found: files.length
                  ? {
                      subscriptions: bank,
                      purchases: [],
                      sales: [],
                      refunds: [],
                    }
                  : null,
                network: "converse",
              };
            return {
              connected: true,
              account: w.__mail,
              network: "converse",
              scanned_at: "2026-11-23T18:00:00+00:00",
              read: 9,
              messages: 5,
              files: fileRows,
              found: {
                subscriptions: [
                  ...bank,
                  {
                    name: "PhotoApp Pro",
                    store: "apple",
                    price: 4.99,
                    currency: "USD",
                    period: "month",
                    status: "active",
                    last: "2026-11-20",
                    renews: "2026-12-20",
                    charges: 1,
                    how: "notice",
                    sources: ["email"],
                    evidence: [],
                  },
                  {
                    name: "Calm Notes",
                    store: "google",
                    price: 19.99,
                    currency: "AED",
                    period: "month",
                    status: "inactive",
                    last: "2026-03-02",
                    renews: "",
                    charges: 1,
                    how: "notice",
                    sources: ["email"],
                    evidence: [],
                  },
                ],
                purchases: [
                  {
                    date: "2026-11-03",
                    store: "google",
                    item: "City Builder",
                    amount: 2.99,
                    currency: "USD",
                  },
                ],
                sales: [
                  {
                    date: "2026-11-21",
                    store: "paypal",
                    item: "You received a payment",
                    amount: 25,
                    currency: "USD",
                  },
                ],
                refunds: [],
              },
            };
          }
          case "finance":
          case "finance_save": {
            const w = window as unknown as {
              __plans?: {
                currency: string;
                plans: {
                  name: string;
                  provider: string;
                  monthly: number;
                  per_million: number;
                }[];
                subs?: {
                  name: string;
                  store: string;
                  price: number;
                  period: string;
                  renews: string;
                  status: string;
                  link: string;
                }[];
                wallets?: {
                  name: string;
                  kind: string;
                  balance: number;
                  currency: string;
                  updated: string;
                  link: string;
                }[];
                hidden?: string[];
              };
              __mail?: string;
            };
            if (args.method === "finance_save")
              w.__plans = args.params?.plans as typeof w.__plans;
            const plans = (w.__plans ??= {
              currency: "USD",
              plans: [
                {
                  name: "Claude Max",
                  provider: "claude",
                  monthly: 200,
                  per_million: 0,
                },
              ],
            });
            const tokens: Record<string, number> = {
              claude: 2400000,
              codex: 90000,
            };
            const rows = plans.plans.map((plan) => {
              const used = plan.per_million ? (tokens[plan.provider] ?? 0) : 0;
              const metered = (used / 1_000_000) * plan.per_million;
              return {
                ...plan,
                provider_name:
                  plan.provider === "codex" ? "Codex" : "Claude Code",
                tokens: used,
                metered,
                total: plan.monthly + metered,
              };
            });
            // With Gmail connected, found rows fill the board beside the user's own.
            const hidden = new Set(plans.hidden ?? []);
            const autoOn = Boolean(w.__mail);
            if (autoOn && !hidden.has("Claude Pro"))
              rows.push({
                name: "Claude Pro",
                provider: "claude",
                monthly: 20,
                per_million: 0,
                auto: true,
                provider_name: "Claude Code",
                tokens: 0,
                metered: 0,
                total: 20,
              } as (typeof rows)[number]);
            const stores: Record<string, string> = {
              apple: "https://apps.apple.com/account/subscriptions",
              google: "https://play.google.com/store/account/subscriptions",
              other: "",
            };
            const subs = (plans.subs ?? []).map((sub) => ({
              ...sub,
              state: sub.status,
              active: sub.status === "active",
              monthly: sub.period === "year" ? sub.price / 12 : sub.price,
              manage: stores[sub.store] ?? "",
              resubscribe: sub.link || (stores[sub.store] ?? ""),
            }));
            if (
              autoOn &&
              !hidden.has("Netflix") &&
              !(plans.subs ?? []).some((sub) => sub.name === "Netflix")
            )
              subs.push({
                name: "Netflix",
                store: "other",
                store_name: "Netflix",
                price: 39,
                period: "month",
                renews: "",
                status: "active",
                link: "",
                auto: true,
                state: "active",
                active: true,
                monthly: 39,
                manage: "",
                resubscribe: "",
              } as (typeof subs)[number]);
            const walletPages: Record<string, string> = {
              paypal: "https://www.paypal.com/myaccount/summary",
            };
            const activity = {
              auto: false,
              received_month: 0,
              received_year: 0,
              spent_month: 0,
              last: "",
              moves: 0,
              pays_for: [] as string[],
              pays_monthly: 0,
              covers_months: null as number | null,
            };
            const wallets = (plans.wallets ?? []).map((wallet) => ({
              ...wallet,
              ...activity,
              ...(autoOn && wallet.kind === "paypal"
                ? { received_month: 25, received_year: 25, moves: 1 }
                : {}),
              open: wallet.link || (walletPages[wallet.kind] ?? ""),
            }));
            if (
              autoOn &&
              !hidden.has("wallet:PayPal") &&
              !wallets.some((wallet) => wallet.kind === "paypal")
            )
              wallets.push({
                name: "PayPal",
                kind: "paypal",
                balance: 0,
                currency: plans.currency,
                updated: "",
                link: "",
                open: walletPages.paypal ?? "",
                ...activity,
                auto: true,
                received_month: 25,
                received_year: 25,
                moves: 1,
                last: "2026-11-21",
              });
            const walletTotals: Record<string, number> = {};
            for (const wallet of wallets)
              walletTotals[wallet.currency] =
                (walletTotals[wallet.currency] ?? 0) + wallet.balance;
            const subsMonthly = subs
              .filter((sub) => sub.active)
              .reduce((n, sub) => n + sub.monthly, 0);
            const fixed = rows.reduce((n, r) => n + r.monthly, 0) + subsMonthly;
            const metered = rows.reduce((n, r) => n + r.metered, 0);
            return {
              plans: {
                ...plans,
                subs: plans.subs ?? [],
                wallets: plans.wallets ?? [],
              },
              report: {
                currency: plans.currency,
                rows,
                subs,
                subs_monthly: subsMonthly,
                wallets,
                wallet_totals: walletTotals,
                fixed,
                metered,
                total: fixed + metered,
                projected: fixed + (metered / 17) * 30,
                day: 17,
                days_in_month: 30,
                daily: Array.from({ length: 14 }, () => 0),
                found: autoOn ? 5 : 0,
                history: Array.from({ length: 12 }, (_, i) => ({
                  month: `2026-${String(i + 1).padStart(2, "0")}`,
                  spent: autoOn ? 40 + i : 0,
                  received: autoOn && i === 10 ? 25 : 0,
                })),
              },
              providers: [
                { id: "claude", name: "Claude Code" },
                { id: "codex", name: "Codex" },
              ],
              currencies: ["USD", "EUR", "AED"],
            };
          }
          case "open_link": {
            const w = window as unknown as { __opened?: string[] };
            (w.__opened ??= []).push(String(args.params?.url));
            return { opened: args.params?.url };
          }
          case "vault_board":
          case "vault_insights_request": {
            const w = window as unknown as { __asked?: number };
            if (args.method === "vault_insights_request")
              w.__asked = (w.__asked ?? 0) + 1;
            return {
              sent: args.method === "vault_insights_request",
              stats: {
                notes: 42,
                links: 30,
                orphans: 5,
                broken: 1,
                important: 4,
                projects: 3,
                project_names: ["Alpha", "Beta", "Hippocampus"],
                daily: 12,
                memory: 6,
                tags: 9,
                top_tags: [
                  ["project", 3],
                  ["important", 4],
                ],
                folders: [
                  ["Projects", 10],
                  ["Daily", 12],
                ],
                changed_week: 7,
                recent: [
                  {
                    path: "Projects/Alpha/plan.md",
                    title: "Plan",
                    at: "2026-11-17T09:00",
                  },
                ],
              },
              insights: w.__asked
                ? {
                    summary:
                      "Three projects are active; Alpha has open to-dos.",
                    numbers: [{ label: "Open to-dos", value: "8", note: "" }],
                    highlights: ["Alpha/plan.md has 5 unchecked boxes"],
                    generated_at: "2026-11-17T10:00:00",
                  }
                : null,
            };
          }
          case "github_all":
            return {
              days: 30,
              others: [],
              repos: [
                {
                  repo: "me/hippocampus",
                  description: "The app",
                  private: true,
                  fork: false,
                  pushed: "2026-11-17T08:00:00Z",
                  language: "Svelte",
                  stars: 3,
                  agents: [
                    {
                      agent: "frank",
                      name: "Frank",
                      folder: "/w/frank",
                      commits: 4,
                      last: "2026-11-16",
                      subjects: ["Fix the tabs", "Add the calendar"],
                    },
                  ],
                },
                {
                  repo: "me/notes",
                  description: "",
                  private: false,
                  fork: false,
                  pushed: "2026-10-01T08:00:00Z",
                  language: "",
                  stars: 0,
                  agents: [],
                },
              ],
            };
          case "calendar":
          case "calendar_add":
          case "calendar_remove":
          case "calendar_mark": {
            type Ev = {
              id: string;
              date: string;
              time: string;
              title: string;
              note: string;
              agent: string;
              status: string;
              result: string;
            };
            const w = window as unknown as { __events?: Ev[] };
            const ev = (
              id: string,
              date: string,
              time: string,
              title: string,
              status: string,
              result = "",
            ): Ev => ({
              id,
              date,
              time,
              title,
              note: "",
              agent: "hippoherman",
              status,
              result,
            });
            const events = (w.__events ??= [
              ev("e1", "2026-11-20", "15:30", "Dentist", "scheduled"),
              ev(
                "e2",
                "2026-11-17",
                "09:00",
                "Send the weekly report",
                "done",
                "Sent it to the team.",
              ),
              ev(
                "e3",
                "2026-11-18",
                "11:30",
                "Renew the domain",
                "failed",
                "No card on file.",
              ),
              ev("e4", "2026-11-17", "14:00", "Review notes", "sent"),
            ]);
            if (args.method === "calendar_add") {
              if (String(args.params?.title) === "boom")
                throw new Error("An event needs a title.");
              events.push(
                ev(
                  `e${events.length + 1}`,
                  String(args.params?.date),
                  String(args.params?.time ?? ""),
                  String(args.params?.title),
                  "scheduled",
                ),
              );
            }
            if (args.method === "calendar_remove")
              events.splice(
                events.findIndex((event) => event.id === args.params?.id),
                1,
              );
            if (args.method === "calendar_mark") {
              const found = events.find(
                (event) => event.id === args.params?.id,
              );
              if (found) found.status = String(args.params?.status);
            }
            const month =
              args.method === "calendar_add"
                ? String(args.params?.date).slice(0, 7)
                : String(args.params?.month ?? "2026-11");
            const first = new Date(`${month}-01T00:00:00Z`);
            return {
              month,
              first_weekday: (first.getUTCDay() + 6) % 7,
              days: new Date(
                Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0),
              ).getUTCDate(),
              today: "2026-11-17",
              events: events.filter((event) => event.date.startsWith(month)),
              job_runs:
                month === "2026-11"
                  ? [{ date: "2026-11-19", name: "Weekly link check" }]
                  : [],
              upcoming: events
                .filter(
                  (event) =>
                    event.status === "sent" ||
                    (event.status === "scheduled" &&
                      event.date >= "2026-11-17"),
                )
                .sort((a, b) =>
                  (a.date + a.time).localeCompare(b.date + b.time),
                )
                .slice(0, 4),
              agents: ["hippoherman"],
            };
          }
          case "apps":
          case "app_connect":
          case "app_disconnect": {
            const w = window as unknown as {
              __apps?: Record<
                string,
                { hint: string; saved: Record<string, string> }
              >;
              __appKeys?: string[];
            };
            const on = (w.__apps ??= {});
            if (args.method === "app_connect") {
              const key = String(args.params?.key ?? "");
              const fields = (args.params?.fields ?? {}) as Record<
                string,
                string
              >;
              if (
                args.params?.id === "shopify" &&
                !/^[a-z0-9.-]+\.[a-z]+$/.test(fields.shop ?? "")
              )
                throw new Error(
                  "Shop address must look like my-shop.myshopify.com.",
                );
              // A test reads window.__appKeys to see the key reached the backend, and only there.
              (w.__appKeys ??= []).push(key);
              on[String(args.params?.id)] = {
                hint: key.slice(-4),
                saved: fields,
              };
            }
            if (args.method === "app_disconnect")
              Reflect.deleteProperty(on, String(args.params?.id));
            const catalogue = [
              {
                id: "shopify",
                name: "Shopify",
                what: "Orders, products and customers of your shop.",
                fields: [
                  {
                    key: "shop",
                    label: "Shop address",
                    example: "my-shop.myshopify.com",
                  },
                ],
                numbers: ["Orders", "Products", "Customers"],
              },
              {
                id: "builtbybit",
                name: "BuiltByBit",
                what: "Your resources and unread alerts.",
                fields: [],
                numbers: ["Your resources", "Unread alerts"],
              },
              {
                id: "stripe",
                name: "Stripe",
                what: "Balance, charges and customers.",
                fields: [],
                numbers: ["Available balance"],
              },
            ];
            return {
              network: "converse",
              apps: catalogue.map((app) => ({
                ...app,
                key_help: "An API key or access token with read access.",
                saved: on[app.id]?.saved ?? {},
                connected: app.id in on,
                hint: on[app.id]?.hint ?? null,
              })),
            };
          }
          case "app_board":
            return {
              id: args.params?.id,
              name: "Shopify",
              numbers: [
                { label: "Orders", value: "12", error: "" },
                { label: "Products", value: "40", error: "" },
                {
                  label: "Customers",
                  value: "",
                  error:
                    "The key may not read this (403). It needs read access.",
                },
              ],
            };
          case "phone_control": {
            if (args.params?.approve !== true)
              throw new Error("controlling a phone needs the user's approval");
            const w = window as unknown as { __controls?: unknown[] };
            (w.__controls ??= []).push(args.params?.action);
            return { ok: true };
          }
          case "phone_status":
          case "phone_mirror":
          case "phone_view":
          case "phone_stop": {
            const w = window as unknown as {
              __mirroring?: string[];
              __showing?: Record<string, string>;
            };
            w.__mirroring ??= [];
            w.__showing ??= {};
            if (args.method === "phone_view") {
              if (args.params?.approve !== true)
                throw new Error("mirroring a phone needs the user's approval");
              // A 1 by 1 picture stands in for the phone's stream.
              w.__showing[String(args.params?.serial)] =
                "data:image/gif;base64,R0lGODlhAQABAAAAACw=";
            }
            if (args.method === "phone_mirror") {
              if (args.params?.approve !== true)
                throw new Error("mirroring a phone needs the user's approval");
              w.__mirroring.push(String(args.params?.serial));
            }
            if (args.method === "phone_stop") {
              w.__mirroring = [];
              w.__showing = {};
            }
            return {
              adb: true,
              scrcpy: true,
              devices: [
                { serial: "R58M123ABC", state: "device", model: "SM A525F" },
                {
                  serial: "192.168.1.20:5555",
                  state: "unauthorized",
                  model: "",
                },
              ],
              mirroring: w.__mirroring,
              showing: w.__showing,
              error: "",
            };
          }
          case "github_board":
            if (String(args.params?.repo) === "nobody/nothing")
              return { error: "HTTP 404: Not Found" };
            return {
              repo: String(args.params?.repo),
              pulls: 2,
              drafts: 1,
              issues: 1,
              runs: 3,
              failed_runs: 1,
              running_runs: 1,
              newest_run: { name: "tests", branch: "main", state: "failed" },
              newest_pulls: [{ number: 7, title: "Add dashboards" }],
              newest_issues: [{ number: 3, title: "Graph is slow" }],
              capped: [],
            };
          case "ci":
            return { state: "failed", text: "tests on main: failure." };
          case "briefing_preview": {
            const text = `1. Role\nYou are ${String(args.params?.name)}, an agent in the Hippocampus app. Your goal: ${String(args.params?.goal)}.`;
            return { text, version: 5, characters: text.length };
          }
          case "agent_pins": {
            // Each pinned note costs 900 tokens here, so two pins pass the 1500 warning line.
            const row = (
              savedAgents as { id: string; pinned?: string[] }[]
            ).find((a) => a.id === args.params?.agent);
            const notes = (row?.pinned ?? []).map((path) => ({
              path,
              tokens: 900,
              cut: false,
              missing: "",
            }));
            const tokens = notes.length * 900;
            return { notes, tokens, warn: tokens > 1500, limit: 1500 };
          }
          case "terminal_rebrief": {
            const w = window as unknown as { __rebriefed?: string[] };
            (w.__rebriefed ??= []).push(String(args.params?.agent));
            return { path: "/home/me/.hippocampus/briefings/agent.md" };
          }
          case "webhooks":
            return { webhooks: hookRows };
          case "save_webhook":
            hookRows.push({
              id: `hook-${hookRows.length + 1}`,
              name: String(args.params?.name),
              kind: String(args.params?.kind),
              ...(args.params?.agent
                ? { agent: String(args.params.agent) }
                : {}),
            });
            return { webhooks: hookRows };
          case "run_webhook":
            if (args.params?.approve !== true)
              throw new Error("needs approval");
            return { result: "Link check: 3 links checked, all working." };
          case "delete_webhook": {
            const at = hookRows.findIndex((h) => h.id === args.params?.id);
            if (at < 0) throw new Error("no webhook with that id");
            hookRows.splice(at, 1);
            return { webhooks: hookRows };
          }
          case "connectors":
            return { connectors: connectorRows };
          case "jobs":
            return { jobs: jobRows };
          case "add_job": {
            const name = String(args.params?.name ?? "").trim();
            if (!name) throw new Error("the job needs a name");
            jobRows.push({
              id: name.toLowerCase().replace(/[^a-z0-9]+/g, "-"),
              name,
              kind: String(args.params?.kind),
              every_days: Number(args.params?.every_days),
              enabled: false,
              last_run: "",
            });
            return { jobs: jobRows };
          }
          case "set_job": {
            const [job] = jobRows;
            if (!job) throw new Error("mock: no job");
            job.enabled = Boolean(args.params?.enabled);
            if (args.params?.every_days)
              job.every_days = Number(args.params.every_days);
            return { jobs: jobRows };
          }
          case "run_job": {
            const [job] = jobRows;
            if (!job) throw new Error("mock: no job");
            if (args.params?.approve !== true)
              throw new Error("needs approval");
            job.last_run = "2026-11-15T09:00:00";
            return {
              jobs: jobRows,
              result: `${job.name}: 3 links checked, all working.`,
            };
          }
          case "missions":
            return { missions: missionRows, cap: 20 };
          case "mission_save": {
            const row = args.params?.mission as Record<string, unknown>;
            if (!String(row.label ?? "").trim())
              throw new Error("The label must be 1 to 60 characters.");
            const id = String(row.id ?? `mission-${missionRows.length + 1}`);
            const saved = {
              id,
              label: String(row.label),
              message: String(row.message),
              agent: String(row.agent),
              every_minutes: (row.every_minutes as number | undefined) ?? null,
              days: (row.days as number[] | undefined) ?? [],
              at: String(row.at ?? ""),
              enabled: row.enabled === true,
              last_run: null,
            };
            missionRows = row.id
              ? missionRows.map((m) => (m.id === id ? saved : m))
              : [...missionRows, saved];
            return { missions: missionRows, cap: 20 };
          }
          case "mission_remove":
            missionRows = missionRows.filter((m) => m.id !== args.params?.id);
            return { missions: missionRows, cap: 20 };
          case "helpers":
            return { helpers: helperRows, limit: 4 };
          case "start_helper": {
            const parts = args.params?.parts as
              { objective?: string } | undefined;
            const prompt = String(
              args.params?.prompt ?? parts?.objective ?? "",
            );
            if (!prompt.trim()) throw new Error('"prompt" is empty');
            helperRows = [
              ...helperRows,
              {
                id: helperRows.length + 1,
                prompt,
                status: "running",
                result: "",
              },
            ];
            return { helpers: helperRows, limit: 4 };
          }
          case "skills":
            return { skills: skillRows };
          case "open_skill_folder":
            return { skills: skillRows };
          case "remove_skill":
            skillRows = skillRows.filter((k) => k.name !== args.params?.name);
            return { skills: skillRows };
          case "install_skill": {
            const path = String(args.params?.path ?? "");
            if (path.includes("slow"))
              await new Promise((r) => setTimeout(r, 4000));
            const name = path.split("/").pop() ?? "";
            skillRows = [
              ...skillRows,
              { name, description: "Installed from a folder", path },
            ];
            return { skills: skillRows };
          }
          case "keys":
            return { keys: keyRows() };
          case "save_key":
            if (String(args.params?.provider) === "claude")
              claudeKey = String(args.params?.key);
            return { keys: keyRows() };
          case "clear_key":
            if (String(args.params?.provider) === "claude") claudeKey = null;
            return { keys: keyRows() };
          case "link_doctor":
            return {
              notes: 3,
              broken_count: 1,
              lonely_count: 1,
              broken: [{ note: "Alpha.md", link: "Missing note" }],
              lonely: ["Gamma.md"],
            };
          case "settings_export":
            return { text: '[network]\nmode = "ask"\n', path: "/mock" };
          case "settings_import":
            if (!String(args.params?.text).includes("["))
              throw new Error("This is not a settings file: no section found");
            return { imported: true, restart: "Restart the app." };
          case "doctor":
            return {
              checks: [
                {
                  name: "Backend",
                  state: "ok",
                  found: "Running, version 0.1.0.",
                  fix: "",
                },
                {
                  name: "Codex program",
                  state: "bad",
                  found: "Installed, but not signed in.",
                  fix: "Run `codex login` in a terminal.",
                },
                {
                  name: "Agent sandbox",
                  state: "warn",
                  found: "bubblewrap cannot start here.",
                  fix: "Install bubblewrap.",
                },
              ],
              summary: { ok: 1, warn: 1, bad: 1 },
            };
          case "terminal_traces":
            return {
              traces: [
                {
                  at: "2026-11-12T10:01:00Z",
                  tool: "Bash",
                  detail: "rm notes.md",
                  status: "failed",
                },
                {
                  at: "2026-11-12T10:00:00Z",
                  tool: "mcp__vault__read_note",
                  detail: "MAIN.md",
                  status: "done",
                },
              ],
            };
          case "terminal_command":
            // No program is running in tests; the id says which run of the backend answered.
            // A test sets window.__cliCommand to act out a CLI running in every terminal.
            return {
              command:
                (window as unknown as { __cliCommand?: string }).__cliCommand ??
                null,
              status: null,
              boot: bootId(),
              // A test sets window.__crashed to act out a CLI that ended with an error.
              crashed:
                (window as unknown as { __crashed?: number }).__crashed ?? null,
              // A test sets window.__delivery to act out how the briefing reached the CLI.
              delivery:
                (window as unknown as { __delivery?: string }).__delivery ??
                null,
            };
          default:
            throw new Error(`mock: unknown method ${args.method}`);
        }
      }

      Object.assign(window, {
        __TAURI_EVENT_PLUGIN_INTERNALS__: { unregisterListener: () => {} },
        __TAURI_INTERNALS__: {
          metadata: {
            currentWindow: { label: "main" },
            currentWebview: { label: "main", windowLabel: "main" },
          },
          transformCallback: (callback: (payload: unknown) => void) => {
            const id = nextId++;
            callbacks.set(id, callback);
            return id;
          },
          unregisterCallback: (id: number) => callbacks.delete(id),
          invoke: async (cmd: string, args: Record<string, unknown> = {}) => {
            if (cmd === "plugin:event|listen") {
              const name = args.event as string;
              listeners.set(name, [
                ...(listeners.get(name) ?? []),
                args.handler as number,
              ]);
              return args.handler;
            }
            if (cmd === "plugin:event|unlisten") return undefined;
            if (cmd === "capture_global") return false;
            if (cmd === "open_vault_window") {
              const vault = String(args.vault);
              if (vault.includes("missing"))
                throw new Error(`${vault} is not a folder.`);
              (window as unknown as { __windows: string[] }).__windows ??= [];
              (window as unknown as { __windows: string[] }).__windows.push(
                vault,
              );
              return vault.split("/").pop();
            }
            if (cmd === "sidecar_call")
              return sidecarCall(
                args as { method: string; params?: Record<string, unknown> },
              );
            throw new Error(`mock: unknown command ${cmd}`);
          },
        },
      });
    },
    {
      orphan: options.orphan === true,
      noVault: options.noVault === true,
      signedIn: options.signedIn === true,
      account: options.account === true,
      intro: options.intro === true,
      firstRun: options.firstRun === true,
      fail: options.fail ?? [],
    },
  );
}
