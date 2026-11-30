<script lang="ts">
  import ErrorRow from "../controls/ErrorRow.svelte";
  import Button from "../controls/Button.svelte";
  import { invoke } from "@tauri-apps/api/core";
  import { onMount } from "svelte";
  import Loading from "../controls/Loading.svelte";
  import {
    WINDOWS,
    WINDOW_LABELS,
    overrunOf,
    parseCap,
    usageLine,
    type Caps,
    type Window,
  } from "./model";

  // Token caps per day, week and month. 0 means no cap. Over a cap, the assistant pauses.
  type Scope = { caps: Caps; used: Caps };
  type BudgetState = {
    caps: { app: Caps; assistant: Caps };
    used: { app: Caps; assistant: Caps };
    allowance: boolean;
    by_agent?: Record<string, number>;
    // Each agent with its own caps, and what it has used.
    agents?: Record<string, Scope>;
  };
  const LABELS = { app: "Whole app", assistant: "Assistant" } as const;
  const SCOPES = ["app", "assistant"] as const;

  let budget = $state<BudgetState | null>(null);
  let draft = $state<Record<string, string>>({});
  // One row per agent: its caps (draft text, keyed "agent.window") and agents added here before any use.
  let agentDraft = $state<Record<string, string>>({});
  let extraAgents = $state<string[]>([]);
  let newAgent = $state("");
  let error = $state<string | null>(null);
  let saved = $state(false);
  // The circuit breaker's warn and stop token marks, shared by every agent (draft text).
  let limits = $state({ warn: "", stop: "" });
  let limitsError = $state<string | null>(null);
  let limitsSaved = $state(false);

  async function loadLimits(): Promise<void> {
    try {
      const found = await invoke<{ warn: number; stop: number }>(
        "sidecar_call",
        { method: "breaker_limits" },
      );
      limits = { warn: String(found.warn), stop: String(found.stop) };
    } catch (cause) {
      limitsError = String(cause);
    }
  }

  // Both marks are sent together; the backend says why a pair is refused (for example, stop not above warn).
  async function saveLimits(): Promise<void> {
    limitsError = null;
    limitsSaved = false;
    const warn = limits.warn.trim();
    const stop = limits.stop.trim();
    if (!/^\d+$/.test(warn) || !/^\d+$/.test(stop)) {
      limitsError = "A limit is a whole number.";
      return;
    }
    try {
      const found = await invoke<{ warn: number; stop: number }>(
        "sidecar_call",
        {
          method: "set_breaker_limits",
          params: { warn: Number(warn), stop: Number(stop) },
        },
      );
      limits = { warn: String(found.warn), stop: String(found.stop) };
      limitsSaved = true;
    } catch (cause) {
      limitsError = String(cause);
    }
  }

  async function load(): Promise<void> {
    try {
      budget = await invoke<BudgetState>("sidecar_call", { method: "budget" });
      draft = Object.fromEntries(
        Object.entries(budget.caps).flatMap(([scope, caps]) =>
          WINDOWS.map((w) => [`${scope}.${w}`, caps[w] ? String(caps[w]) : ""]),
        ),
      );
      fillAgentDrafts(budget);
    } catch (cause) {
      error = String(cause);
    }
  }

  function fillAgentDrafts(state: BudgetState): void {
    for (const [name, row] of Object.entries(state.agents ?? {})) {
      for (const w of WINDOWS) {
        agentDraft[`${name}.${w}`] = row.caps[w] ? String(row.caps[w]) : "";
      }
    }
  }

  // Every agent with caps, every agent used today, and any added here: one row each, sorted.
  // The assistant has its own scope above, so it is not listed as an agent here.
  const agentNames = $derived(
    [
      ...new Set([
        ...Object.keys(budget?.agents ?? {}),
        ...Object.keys(budget?.by_agent ?? {}),
        ...extraAgents,
      ]),
    ]
      .filter((name) => name !== "assistant")
      .sort(),
  );

  function agentCap(name: string, w: Window): number {
    return budget?.agents?.[name]?.caps[w] ?? 0;
  }

  function agentUse(name: string, w: Window): number {
    const row = budget?.agents?.[name];
    if (row) return row.used[w];
    return w === "daily" ? (budget?.by_agent?.[name] ?? 0) : 0;
  }

  function addAgentRow(): void {
    const name = newAgent.trim();
    if (name && !extraAgents.includes(name))
      extraAgents = [...extraAgents, name];
    newAgent = "";
  }

  // Saving an agent's caps: all zero removes them. The row is kept, with its use.
  async function saveAgent(name: string): Promise<void> {
    error = null;
    const caps = {} as Caps;
    for (const w of WINDOWS) {
      const value = parseCap(agentDraft[`${name}.${w}`] ?? "");
      if (value === null) {
        error = "A cap is a whole number, or empty for no cap.";
        return;
      }
      caps[w] = value;
    }
    try {
      budget = await invoke<BudgetState>("sidecar_call", {
        method: "set_agent_budget",
        params: { agent: name, caps },
      });
      fillAgentDrafts(budget);
    } catch (cause) {
      error = String(cause);
    }
  }

  function scopeOf(key: "app" | "assistant"): Scope | null {
    return budget ? { caps: budget.caps[key], used: budget.used[key] } : null;
  }

  async function save(): Promise<void> {
    error = null;
    saved = false;
    const body: Record<string, Caps> = {};
    for (const scope of ["app", "assistant"] as const) {
      const caps = {} as Caps;
      for (const w of WINDOWS) {
        const value = parseCap(draft[`${scope}.${w}`] ?? "");
        if (value === null) {
          error = "A cap is a whole number, or empty for no cap.";
          return;
        }
        caps[w] = value;
      }
      body[scope] = caps;
    }
    try {
      budget = await invoke<BudgetState>("sidecar_call", {
        method: "set_budget",
        params: body,
      });
      saved = true;
    } catch (cause) {
      error = String(cause);
    }
  }

  async function allowOne(): Promise<void> {
    try {
      await invoke("sidecar_call", { method: "budget_allow" });
      await load();
    } catch (cause) {
      error = String(cause);
    }
  }

  // The first cap reached, for the status line. The assistant also shows a card when it pauses.
  // An agent past its own cap is paused too, so its line names the agent.
  const reached = $derived.by(() => {
    for (const key of ["app", "assistant"] as const) {
      const scope = scopeOf(key);
      const hit = scope && overrunOf(key, scope.caps, scope.used);
      if (hit) return hit;
    }
    for (const [name, row] of Object.entries(budget?.agents ?? {})) {
      const hit = overrunOf(`agent ${name}`, row.caps, row.used);
      if (hit) return hit;
    }
    return null;
  });

  // "the assistant", "the whole app" or "agent kevin", as the status line reads it.
  function scopeWords(scope: string): string {
    return (LABELS as Record<string, string>)[scope]?.toLowerCase() ?? scope;
  }

  // False until the first answer, so the loader shows and an empty list is not claimed too early.
  let loaded = $state(false);
  onMount(() => {
    void load().finally(() => (loaded = true));
    void loadLimits();
  });
</script>

<section class="control-section" aria-labelledby="control-budget">
  <h3 id="control-budget">Token budget</h3>
  <p class="hint">
    A cap on model tokens per 5 hours, day, week and month. Over a cap the
    assistant pauses and waits for you. 0 or empty means no cap.
  </p>
  {#if reached}
    <p class="error" role="status">
      Paused: the {scopeWords(reached.scope)}
      {WINDOW_LABELS[reached.window]} cap is used ({usageLine(
        reached.used,
        reached.cap,
      )}).
    </p>
  {/if}
  {#if !loaded}<Loading what="the budgets" />{/if}
  {#if budget}
    {#each SCOPES as key (key)}
      <div class="budget-scope">
        <p class="muted">
          {LABELS[key]}: today {usageLine(
            budget.used[key].daily,
            budget.caps[key].daily,
          )}
        </p>
        <div class="row">
          {#each WINDOWS as w (w)}
            <label>
              {WINDOW_LABELS[w]}
              <input
                type="text"
                inputmode="numeric"
                size="8"
                aria-label={`${LABELS[key]} ${WINDOW_LABELS[w]} cap`}
                bind:value={draft[`${key}.${w}`]}
              />
            </label>
          {/each}
        </div>
      </div>
    {/each}
    <h4>Used today, by agent</h4>
    {#if Object.keys(budget.by_agent ?? {}).length === 0}
      <p class="muted">No tokens used today.</p>
    {:else}
      <ul aria-label="Tokens used today by agent">
        {#each Object.entries(budget.by_agent ?? {}) as [agent, tokens] (agent)}
          <li>{agent}: {tokens.toLocaleString("en-US")} tokens</li>
        {/each}
      </ul>
    {/if}
    <h4>Agents</h4>
    <p class="hint">
      Each agent's own caps. A chat from an agent past one of its caps pauses
      the same way. 0 or empty means no cap; all zero removes them.
    </p>
    {#each agentNames as name (name)}
      <div class="budget-scope">
        <p class="muted">
          {name}: today {usageLine(
            agentUse(name, "daily"),
            agentCap(name, "daily"),
          )}
        </p>
        <div class="row">
          {#each WINDOWS as w (w)}
            <label>
              {WINDOW_LABELS[w]}
              <input
                type="text"
                inputmode="numeric"
                size="8"
                aria-label={`${name} ${WINDOW_LABELS[w]} cap`}
                bind:value={agentDraft[`${name}.${w}`]}
              />
              <small class="muted"
                >{agentUse(name, w).toLocaleString("en-US")} used</small
              >
            </label>
          {/each}
          <button
            type="button"
            aria-label={`Save ${name} caps`}
            onclick={() => void saveAgent(name)}>Save caps</button
          >
        </div>
      </div>
    {/each}
    <form
      class="row"
      aria-label="Add an agent cap"
      onsubmit={(event) => {
        event.preventDefault();
        addAgentRow();
      }}
    >
      <input
        type="text"
        aria-label="Agent to cap"
        placeholder="Agent id"
        bind:value={newAgent}
      />
      <button type="submit" disabled={!newAgent.trim()}>Add agent row</button>
    </form>
    <h4>Token limits per agent</h4>
    <p class="hint">
      The circuit breaker's monthly marks for each agent. Past warn it warns;
      past stop it halts the agent. Whole numbers, and stop must be above warn.
    </p>
    <form
      class="row"
      aria-label="Token limits per agent"
      onsubmit={(event) => {
        event.preventDefault();
        void saveLimits();
      }}
    >
      <label>
        Warn
        <input
          type="text"
          inputmode="numeric"
          size="10"
          aria-label="Warn limit"
          bind:value={limits.warn}
        />
      </label>
      <label>
        Stop
        <input
          type="text"
          inputmode="numeric"
          size="10"
          aria-label="Stop limit"
          bind:value={limits.stop}
        />
      </label>
      <button type="submit">Save limits</button>
      {#if limitsSaved}<span class="muted">Saved.</span>{/if}
    </form>
    {#if limitsError}<p class="error" role="alert">{limitsError}</p>{/if}
    <div class="row">
      <Button variant="primary" onclick={save}>Save caps</Button>
      <Button disabled={!budget.allowance && !reached} onclick={allowOne}
        >Allow one more request</Button
      >
      {#if saved}<span class="muted">Saved.</span>{/if}
    </div>
  {/if}
  {#if error}<ErrorRow message={error} onretry={load} />{/if}
</section>
