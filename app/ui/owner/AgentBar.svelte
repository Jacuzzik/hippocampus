<!-- The bottom agent row: the main agent first (fixed), then added agents that can be moved. -->
<script lang="ts">
  import { still } from "../motion.ts";
  import CountUp from "../controls/CountUp.svelte";
  import Dialog from "../controls/Dialog.svelte";
  import { backend } from "../backend.svelte.ts";
  import { report } from "../notices.svelte.ts";
  import { every } from "../poll.ts";
  import { onMount } from "svelte";
  import { invoke } from "@tauri-apps/api/core";
  import { listen } from "@tauri-apps/api/event";
  import logo from "../assets/brand/hippocampus-mark-purple.png";
  import {
    addedAgents,
    agentEdit,
    archived,
    archiveAgent,
    removeAgent,
    saveEdit,
    selectAgent,
    selection,
    startEdit,
  } from "./addedAgents.svelte";
  import { AGENT_PROVIDERS, CARD_FACES, providerLogo } from "../settings/model";

  type Account = { claude: boolean; model: string; provider: string };

  // N.03, 12.10: when the backend delivers a hive message, an envelope flies from the sender's card to the
  // receiver's. Skipped when motion is off (the Motion setting, quiet mode, or the computer's reduced motion).
  let bar: HTMLDivElement | undefined = $state();
  let sent = $state(0);
  let envelopes = $state<
    { key: number; x0: number; y0: number; x1: number; y1: number }[]
  >([]);
  let envelopeKey = 0;
  const ENVELOPES_MAX = 4;
  function cardAt(id: string): DOMRect | null {
    const card = bar?.querySelector(`[data-agent="${CSS.escape(id)}"]`);
    return card ? card.getBoundingClientRect() : null;
  }
  function flyEnvelope(from: string, to: string): void {
    sent += 1;
    if (from === to || still() || envelopes.length >= ENVELOPES_MAX) return;
    const a = cardAt(from);
    const b = cardAt(to);
    if (!a || !b) return; // the sender or receiver has no card (archived, or the user)
    envelopes = [
      ...envelopes,
      {
        key: envelopeKey++,
        x0: a.left + a.width / 2,
        y0: a.top,
        x1: b.left + b.width / 2,
        y1: b.top,
      },
    ];
  }
  onMount(() => {
    let stop: (() => void) | undefined;
    let gone = false;
    listen<{ event?: string; from?: string; to?: string }>(
      "sidecar-event",
      (event) => {
        const { payload } = event;
        if (payload.event === "message_sent")
          flyEnvelope(String(payload.from ?? ""), String(payload.to ?? ""));
      },
    ).then(
      (unlisten) => {
        if (gone) unlisten();
        else stop = unlisten;
      },
      () => {
        /* no event bridge (a plain browser): no envelopes */
      },
    );
    return () => {
      gone = true;
      stop?.();
    };
  });

  let account = $state<Account | null>(null);
  // Added agents only, minus archived ones; the main agent is not in this list, so it cannot be moved.
  const added = $derived(
    addedAgents.list.filter((a) => !archived.ids.includes(a.id)),
  );
  // The card whose options menu is open; null when closed. The bar sits at the bottom of the window, so the menu opens upward.
  let menu = $state<{ id: string; x: number; bottom: number } | null>(null);

  // The menu opens at the cursor.
  function openMenu(e: MouseEvent, id: string): void {
    menu = { id, x: e.clientX, bottom: window.innerHeight - e.clientY };
  }

  // The info box for an added agent; the card's INFO button and the menu's Open both use it.
  function showInfo(agent: (typeof added)[number]): void {
    info = {
      name: agent.name,
      role: "Added",
      provider: labelOf(agent.provider),
      model: agent.model,
      folder: agent.folder,
      ...liveInfo(agent.id),
    };
  }

  // Opens the Add agent dialog (identity, workspace, engine, briefing).
  // vertical: the cards stack in a column, for the agent rail beside a dashboard.
  let { onadd, vertical = false }: { onadd: () => void; vertical?: boolean } =
    $props();

  // Reads the provider and model in use. Runs at start and again when the Monitor tab changes the engine.
  async function loadAccount(): Promise<void> {
    try {
      account = await invoke<Account>("sidecar_call", { method: "account" });
    } catch (cause) {
      console.error("Could not read the provider in use", cause);
    }
  }
  onMount(() => {
    void loadAccount();
    window.addEventListener("engine-changed", loadAccount);
    return () => window.removeEventListener("engine-changed", loadAccount);
  });

  const provider = $derived(
    account
      ? (AGENT_PROVIDERS.find((p) => p.id === account?.provider)?.label ??
          account?.provider)
      : "...",
  );
  const labelOf = (id: string): string =>
    AGENT_PROVIDERS.find((p) => p.id === id)?.label ?? id;

  // The card whose INFO panel is open; null when closed. "—" marks a row the app has no data for yet.
  let info = $state<{
    name: string;
    role: string;
    provider: string;
    model: string;
    folder: string;
    status: string;
    ctx: string;
    briefing: string;
    delivery: string;
    undelivered: boolean;
    autonomy: string;
  } | null>(null);
  const NO_DATA = "—";
  // What each added agent's terminal is running and its context use; read every few seconds.
  // TALK opens that agent's panel and puts the cursor in its message box. (Voice is not built.)
  function talkTo(id: string): void {
    window.dispatchEvent(new CustomEvent("agent-talk", { detail: id }));
  }

  // The briefing an agent last started with: its version, a short hash and when it was handed over.
  type Briefing = { version: number; hash: string; at: string };
  let live = $state<
    Record<
      string,
      {
        command: string | null;
        status: string | null;
        percent: number | null;
        // True when the CLI did not report the context and the screen size was used instead; source says which.
        estimate?: boolean;
        source?: string | null;
        running?: string[];
        last?: string | null;
        model?: string | null;
        briefing?: Briefing | null;
        delivery?: string | null;
        autonomy?: string | null;
        crashed?: number | null;
      }
    >
  >({});
  // What the info box says about an agent's program right now, from the same live state the card shows.
  function liveInfo(id: string): {
    status: string;
    ctx: string;
    briefing: string;
    delivery: string;
    undelivered: boolean;
    autonomy: string;
  } {
    const now = live[id];
    const brief = now?.briefing;
    return {
      status:
        now?.crashed != null
          ? `Crashed with exit code ${now.crashed}. Open its terminal to start it again.`
          : (now?.status ?? "Not running"),
      ctx: now?.percent != null ? `${now.percent}%` : NO_DATA,
      briefing: brief
        ? `v${brief.version} · ${brief.hash} · handed over ${brief.at.slice(11, 16)}`
        : "Not handed over in this run",
      delivery: now?.delivery ?? NO_DATA,
      undelivered: (now?.delivery ?? "").startsWith("Not delivered"),
      // The level the CLI really started with (core/autonomy.py), not only the one picked.
      autonomy: (now?.autonomy ?? NO_DATA).replace(/^Autonomy: /, ""),
    };
  }
  // Compact or clear through the CLI's own command (context_action). The CLIs with a command are these three.
  const CONTEXT_CLIS = new Set(["claude", "codex", "gemini"]);
  const cliOf = (command: string): string =>
    (command.trim().split(/\s+/)[0] ?? "").split("/").pop() ?? "";
  // No line back means the CLI has no such command, or the agent is not running: hand off and restart
  // through the agent's panel (it writes the handoff note, then clears).
  function contextAction(id: string, action: "compact" | "clear"): void {
    invoke<{ line: string | null }>("sidecar_call", {
      method: "context_action",
      params: { agent: id, action },
    })
      .then((done) => {
        if (done.line === null)
          window.dispatchEvent(
            new CustomEvent("agent-clear", { detail: { id } }),
          );
      })
      .catch((cause) => report("Could not send to the terminal", cause));
  }
  // The one word under a card: Working, Idle, or Crashed when its program ended with an error.
  const statusOf = (id: string): string =>
    live[id]?.crashed != null
      ? `Crashed (code ${live[id]?.crashed})`
      : live[id]?.status === "Working"
        ? "Working"
        : "Idle";
  // Points a running agent at its briefing file again, for a session that drifted or was cleared.
  function resendBriefing(agent: string): void {
    invoke("sidecar_call", {
      method: "terminal_rebrief",
      params: { agent },
    }).catch((cause) => report("Could not resend the briefing", cause));
  }
  // CMD shows what is running now, else the last command the agent ran.
  const cmdOf = (id: string): string => {
    const info = live[id];
    const shown = info?.running?.length
      ? info.running
      : info?.last
        ? [info.last]
        : [];
    // Drop the tool word the terminal puts in front ("Bash: ls ...", "exec ...").
    return (
      shown
        .map((c) => c.replace(/^\s*(bash|exec|sh|shell|cmd)\b\s*:?\s*/i, ""))
        .join("  ·  ") || NO_DATA
    );
  };
  // The provider a card's terminal runs (its CLI name), else the agent's own provider: its name and logo.
  const providerOf = (
    id: string,
    fallback: string,
  ): { name: string; logo?: string } => {
    const word = (live[id]?.command ?? "").split(" ")[0] ?? "";
    return {
      name: CLI_ID[word] ? labelFor(CLI_ID[word]) : labelOf(fallback),
      logo: providerLogo(CLI_ID[word] ?? fallback),
    };
  };
  // The provider HIPPO's terminal actually runs, from its CLI name; the account's provider until a terminal runs.
  // Names come from the Monitor picker list (AGENT_PROVIDERS), so one provider has one name everywhere.
  const labelFor = (id: string): string =>
    AGENT_PROVIDERS.find((p) => p.id === id)?.label ?? id;
  const CLI_ID: Record<string, string> = {
    claude: "claude",
    codex: "codex",
    ollama: "ollama",
    agy: "antigravity",
  };
  const cliWord = $derived(
    (live.hippoherman?.command ?? "").split(" ")[0] ?? "",
  );
  const runningProvider = $derived(
    CLI_ID[cliWord] ? labelFor(CLI_ID[cliWord]) : provider,
  );
  // Fallback is the account's own provider, not a guess: a Codex account with no running CLI must not show Ollama.
  const runningId = $derived(CLI_ID[cliWord] ?? account?.provider ?? "");
  const runningLogo = $derived(providerLogo(runningId));
  // 7.33: the crash records the backend wrote for each agent ("agent <id>"), newest first.
  let crashes = $state<Record<string, { count: number; last: string }>>({});
  async function refreshCrashes(): Promise<void> {
    try {
      const rows = (
        await invoke<{ crashes: { at: string; source: string }[] }>(
          "sidecar_call",
          { method: "crashes" },
        )
      ).crashes;
      const next: Record<string, { count: number; last: string }> = {};
      for (const row of rows) {
        if (!row.source.startsWith("agent ")) continue;
        const id = row.source.slice(6);
        const seen = next[id];
        if (seen) seen.count += 1;
        else next[id] = { count: 1, last: row.at };
      }
      crashes = next;
    } catch {
      /* no records to show; the status word still says Crashed */
    }
  }
  function crashNote(id: string): string {
    const c = crashes[id];
    return c
      ? `${c.count} earlier ${c.count === 1 ? "crash" : "crashes"}, last ${c.last.slice(0, 16).replace("T", " ")}`
      : "";
  }
  async function refreshLive(): Promise<void> {
    void refreshCrashes();
    for (const id of ["hippoherman", ...added.map((a) => a.id)]) {
      try {
        const info = await invoke<{
          command: string | null;
          status: string | null;
          running?: string[];
          last?: string | null;
          model?: string | null;
          boot?: string;
          briefing?: Briefing | null;
          delivery?: string | null;
          crashed?: number | null;
        }>("sidecar_call", {
          method: "terminal_command",
          params: { agent: id },
        });
        backend.seen(info.boot);
        const reading = info.command
          ? await invoke<{
              percent: number;
              estimate?: boolean;
              source?: string;
            }>("sidecar_call", {
              method: "terminal_context",
              params: { agent: id },
            })
          : null;
        live[id] = {
          command: info.command,
          status: info.status,
          percent: reading?.percent ?? null,
          estimate: reading?.estimate ?? false,
          source: reading?.source ?? null,
          running: info.running,
          last: info.last,
          model: info.model,
          briefing: info.briefing ?? null,
          delivery: info.delivery ?? null,
          crashed: info.crashed ?? null,
        };
      } catch {
        live[id] = { command: null, status: null, percent: null };
      }
    }
  }
  onMount(() => {
    void refreshLive();
    return every(() => void refreshLive(), 3000);
  });
</script>

<svelte:window
  onkeydown={(e) => {
    if (e.key !== "Escape") return;
    info = null;
    menu = null;
    agentEdit.current = null;
  }}
/>

{#if menu}
  {@const open = menu}
  <div
    class="menu-scrim"
    role="presentation"
    onmousedown={() => (menu = null)}
  ></div>
  <div
    class="card-menu"
    role="menu"
    style="left: {open.x}px; bottom: {open.bottom}px"
  >
    <button
      type="button"
      role="menuitem"
      onclick={() => {
        const agent = added.find((a) => a.id === open.id);
        menu = null;
        if (agent) showInfo(agent);
      }}>Open</button
    >
    <button
      type="button"
      role="menuitem"
      onclick={() => {
        startEdit(open.id, "note");
        menu = null;
      }}>Add note</button
    >
    <button
      type="button"
      role="menuitem"
      onclick={() => {
        startEdit(open.id, "rename");
        menu = null;
      }}>Rename</button
    >
    {#if live[open.id]?.command}
      <button
        type="button"
        role="menuitem"
        onclick={() => {
          resendBriefing(open.id);
          menu = null;
        }}>Resend briefing</button
      >
    {/if}
    {#if CONTEXT_CLIS.has(cliOf(live[open.id]?.command ?? ""))}
      <button
        type="button"
        role="menuitem"
        onclick={() => {
          contextAction(open.id, "compact");
          menu = null;
        }}>Compact context</button
      >
      <button
        type="button"
        role="menuitem"
        class="danger"
        onclick={() => {
          // An added agent's panel takes this first: it asks for a handoff, then clears (8.15).
          const handled = !window.dispatchEvent(
            new CustomEvent("agent-clear", {
              detail: { id: open.id },
              cancelable: true,
            }),
          );
          if (!handled) contextAction(open.id, "clear");
          menu = null;
        }}>Clear context</button
      >
    {/if}
    <button
      type="button"
      role="menuitem"
      onclick={() => {
        archiveAgent(open.id);
        menu = null;
      }}
      class="danger">Archive</button
    >
    <button
      type="button"
      role="menuitem"
      class="danger"
      onclick={() => {
        removeAgent(open.id);
        menu = null;
      }}>Delete</button
    >
  </div>
{/if}

{#if agentEdit.current}
  <Dialog
    title={agentEdit.current.mode === "rename" ? "Rename agent" : "Agent note"}
    heading={agentEdit.current.mode === "rename"
      ? "Rename"
      : "Note (only you can see this)"}
    onclose={() => (agentEdit.current = null)}
    center
    dim
    z={30}
    width="min(var(--size-320), calc(100vw - 2 * var(--space-4)))"
  >
    {#if agentEdit.current.mode === "rename"}
      <input
        class="edit-field"
        bind:value={agentEdit.current.value}
        aria-label="Name"
      />
    {:else}
      <textarea
        class="edit-field"
        rows="5"
        bind:value={agentEdit.current.value}
        aria-label="Note"></textarea>
    {/if}
    <div class="edit-actions">
      <button type="button" onclick={() => (agentEdit.current = null)}
        >Cancel</button
      >
      <button type="button" onclick={saveEdit}>Save</button>
    </div>
  </Dialog>
{/if}

{#if info}
  <Dialog
    title="{info.name} details"
    heading={info.name}
    closeLabel="Close info"
    onclose={() => (info = null)}
    center
    dim
    z={30}
    width="min(var(--size-320), calc(100vw - 2 * var(--space-4)))"
  >
    <dl>
      <dt>ROLE</dt>
      <dd>{info.role}</dd>
      <dt>PROVIDER</dt>
      <dd>{info.provider}</dd>
      <dt>MODEL</dt>
      <dd>{info.model}</dd>
      {#if info.folder}
        <dt>FOLDER</dt>
        <dd>{info.folder}</dd>
      {/if}
      <dt>STATUS</dt>
      <dd>{info.status}</dd>
      <dt>CTX</dt>
      <dd>{info.ctx}</dd>
      <dt>BRIEFING</dt>
      <dd>{info.briefing}</dd>
      <dt>DELIVERY</dt>
      <dd class:undelivered={info.undelivered}>
        {info.delivery}{#if info.undelivered}. Use Resend briefing in the card
          menu.{/if}
      </dd>
      <dt>AUTONOMY</dt>
      <dd>{info.autonomy}</dd>
    </dl>
  </Dialog>
{/if}

<div
  class="agent-bar"
  class:vertical
  aria-label="Agents"
  bind:this={bar}
  data-messages-sent={sent}
>
  <!-- Selecting HIPPO's card highlights it; the Control Room stays in the right panel. Its buttons do their own job. -->
  <div
    data-agent="hippoherman"
    class="chip main"
    class:selected={selection.id === "hippoherman"}
    role="button"
    tabindex="0"
    aria-pressed={selection.id === "hippoherman"}
    onclick={(e) => {
      if ((e.target as HTMLElement).closest("button")) return;
      selectAgent("hippoherman");
    }}
    onkeydown={(e) => {
      if (e.key === "Enter" || e.key === " ") selectAgent("hippoherman");
    }}
  >
    <img
      src={CARD_FACES.find((f) => f.id === "card-face-17")?.url ?? logo}
      alt=""
      class="face"
    />
    <div class="text">
      <span class="head">
        <b>Hippoherman</b>
        <span class="badge">MAIN</span>
      </span>
      <span class="row">
        <span class="val provider-line">
          {#if runningLogo}<span
              class="provider-logo"
              style:--logo={`url("${runningLogo}")`}
            ></span>{/if}
          <span class="provider-name">{runningProvider}</span>
        </span>
      </span>
      <span class="row">
        <span class="val model"
          >{live.hippoherman?.model ?? account?.model ?? NO_DATA}</span
        >
      </span>
      <span class="row wide cmd-row">
        <span class="val cmd">{cmdOf("hippoherman")}</span>
      </span>
      <span
        class="row wide"
        aria-label="Context {live.hippoherman?.percent ?? NO_DATA}"
      >
        <span class="ctx-bar" aria-hidden="true"
          ><span
            class="ctx-fill"
            style="width: {live.hippoherman?.percent ?? 0}%"
          ></span></span
        >
        <span
          class="pct"
          title={live.hippoherman?.estimate
            ? live.hippoherman?.source
            : undefined}
          >{live.hippoherman?.estimate ? "~" : ""}<CountUp
            value={live.hippoherman?.percent}
            none={NO_DATA}
          /></span
        >
      </span>
    </div>
    <div class="side">
      <button
        type="button"
        class="talk"
        title="Write to Hippoherman"
        onclick={() => talkTo("hippoherman")}>TALK</button
      >
      <button
        type="button"
        class="info"
        aria-label="Info"
        onclick={() =>
          (info = {
            name: "Hippoherman",
            role: "Orchestrator: routes work, asks you only what needs you",
            provider: runningProvider,
            model: account?.model ?? "Loading model",
            folder: "",
            ...liveInfo("hippoherman"),
          })}>INFO</button
      >
      <span class="status" class:crashed={live.hippoherman?.crashed != null}
        >{statusOf("hippoherman")}</span
      >
      {#if crashes.hippoherman}
        <span class="crash-strip" title={crashNote("hippoherman")}
          >⚠ {crashes.hippoherman.count}</span
        >
      {/if}
    </div>
  </div>
  {#each added as agent (agent.id)}
    <div
      data-agent={agent.id}
      class="chip main added"
      class:selected={selection.id === agent.id}
    >
      <button
        type="button"
        class="card-open"
        aria-haspopup="menu"
        aria-label="{agent.name} options"
        aria-pressed={selection.id === agent.id}
        onclick={() => selectAgent(agent.id)}
        oncontextmenu={(e) => {
          e.preventDefault();
          openMenu(e, agent.id);
        }}
      >
        <img
          src={CARD_FACES.find((f) => f.id === agent.character)?.url ?? logo}
          alt=""
          class="face"
        />
        <span class="text">
          <span class="head">
            {#if agent.colour}<i
                class="colour-dot"
                style:background-color="var({agent.colour})"
              ></i>{/if}
            <b>{agent.name}</b>
          </span>
          {#if agent.goal}<span class="goal" title={agent.goal}
              >{agent.goal}</span
            >{/if}
          <span class="row">
            <span class="val provider-line">
              {#if providerOf(agent.id, agent.provider).logo}<span
                  class="provider-logo"
                  style:--logo={`url("${providerOf(agent.id, agent.provider).logo}")`}
                ></span>{/if}
              <span class="provider-name"
                >{providerOf(agent.id, agent.provider).name}</span
              >
            </span>
          </span>
          <span class="row">
            <span class="val model"
              >{agent.model || live[agent.id]?.model || "No model set"}</span
            >
          </span>
          <span class="row wide cmd-row">
            <span class="val cmd">{cmdOf(agent.id)}</span>
          </span>
          <span
            class="row wide"
            aria-label="Context {live[agent.id]?.percent ?? NO_DATA}"
          >
            <span class="ctx-bar" aria-hidden="true"
              ><span
                class="ctx-fill"
                style="width: {live[agent.id]?.percent ?? 0}%"
              ></span></span
            >
            <span
              class="pct"
              title={live[agent.id]?.estimate
                ? live[agent.id]?.source
                : undefined}
              >{live[agent.id]?.estimate ? "~" : ""}<CountUp
                value={live[agent.id]?.percent}
                none={NO_DATA}
              /></span
            >
          </span>
        </span>
      </button>
      <div class="side">
        <button
          type="button"
          class="talk"
          title={`Write to ${agent.name}`}
          onclick={() => talkTo(agent.id)}>TALK</button
        >
        <button
          type="button"
          class="info"
          aria-label="Info"
          onclick={() => showInfo(agent)}>INFO</button
        >
        <span class="status" class:crashed={live[agent.id]?.crashed != null}
          >{statusOf(agent.id)}</span
        >
        {#if crashes[agent.id]}
          <span class="crash-strip" title={crashNote(agent.id)}
            >⚠ {crashes[agent.id]?.count}</span
          >
        {/if}
      </div>
    </div>
  {/each}
  <button type="button" class="add" onclick={onadd}>+ Add agent</button>
</div>
{#each envelopes as env (env.key)}
  <span
    class="envelope"
    aria-hidden="true"
    style="--x0: {env.x0}px; --y0: {env.y0}px; --x1: {env.x1}px; --y1: {env.y1}px"
    onanimationend={() =>
      (envelopes = envelopes.filter((e) => e.key !== env.key))}>✉</span
  >
{/each}

<style>
  /* Fixed, so the bar's scrolling does not clip it; it rises above the cards on its way across. */
  .envelope {
    position: fixed;
    inset-inline-start: 0;
    top: 0;
    z-index: 50;
    pointer-events: none;
    color: var(--color-accent);
    font-size: var(--font-size-lg);
    animation: fly 900ms var(--ease-standard) forwards;
  }
  @keyframes fly {
    from {
      opacity: 0;
      transform: translate(var(--x0), var(--y0)) translate(-50%, -50%);
    }
    15% {
      opacity: 1;
    }
    50% {
      transform: translate(
          calc((var(--x0) + var(--x1)) / 2),
          calc(var(--y0) - var(--space-6))
        )
        translate(-50%, -50%);
    }
    85% {
      opacity: 1;
    }
    to {
      opacity: 0;
      transform: translate(var(--x1), var(--y1)) translate(-50%, -50%);
    }
  }

  .agent-bar {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    overflow-x: auto;
  }

  /* Beside a dashboard the cards stack top to bottom and take the column's width. */
  .agent-bar.vertical {
    flex-direction: column;
    align-items: stretch;
    height: 100%;
    overflow-x: hidden;
    overflow-y: auto;
  }

  .agent-bar.vertical > :global(*) {
    flex: none;
    min-width: 0;
  }

  .agent-bar.vertical .chip {
    width: 100%;
    min-width: 0;
  }

  .chip {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex: none;
    min-height: var(--size-64);
    min-width: var(--size-180);
    padding: var(--space-2) var(--space-3);
    background: var(--color-md-card);
    color: var(--color-md-card-text);
    border-radius: var(--radius-md);
    box-shadow: 2px 2px 0 var(--color-md-shadow);
    white-space: nowrap;
    transition: translate var(--duration-fast) var(--ease-standard);
  }

  /* A card lifts a little under the pointer. */
  .chip:hover {
    translate: 0 -2px;
  }

  .chip img {
    width: var(--size-40);
    height: var(--size-40);
    object-fit: contain;
    flex: none;
  }

  .chip b {
    display: block;
    font-size: var(--font-size-xs);
  }

  .add {
    box-shadow: none;
    flex: none;
    min-height: var(--layout-touch-target);
    padding: 0 var(--space-3);
    border: 1px dashed var(--color-border);
    border-radius: var(--radius-md);
    background: none;
    color: var(--color-text-muted);
    font-family: var(--font-ui);
    font-size: var(--font-size-tag);
    cursor: pointer;
  }

  .chip button {
    padding: 0 var(--space-1);
    border: 1px solid var(--color-md-border);
    border-radius: var(--radius-sm);
    background: var(--color-md-surface);
    color: var(--color-md-text);
    box-shadow: none;
    cursor: pointer;
  }

  .chip .info {
    font-family: var(--font-ui);
    font-size: var(--font-size-tag);
  }

  /* HIPPO main card, per the mockup: white body, purple top bar and outline.
     --hippo-purple is the light accent (--color-accent). */
  .chip {
    --hippo-purple: var(--color-accent);
    align-items: flex-start;
    width: var(--size-320);
    min-height: 0;
    padding: 8px 12px 8px;
    background: var(--color-md-card);
    color: var(--color-md-card-text);
    border: 2px solid var(--hippo-purple);
    border-top-width: 8px;
    border-radius: 0 0 2px 2px;
    box-shadow: none;
    font-family: var(--font-ui);
  }

  .chip img.face {
    width: var(--size-52);
    height: var(--size-52);
    margin-top: 4px;
  }

  .chip .text {
    flex: 1;
    min-width: 0;
  }

  .chip b {
    font-size: var(--font-size-lg);
    font-weight: 700;
    line-height: 1.2;
  }

  .chip .badge {
    padding: 3px 6px;
    border-radius: var(--radius-sm);
    background: var(--hippo-purple);
    color: var(--color-md-card);
    font-family: var(--font-ui);
    font-size: var(--font-size-tag);
    font-weight: 700;
  }

  /* The logo is drawn in the brand colour: a mask shows the logo's shape, filled with the colour or gradient. */
  .chip .provider-line {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }

  .chip .provider-logo {
    width: var(--size-12);
    height: var(--size-12);
    flex: none;
    background: currentColor;
    -webkit-mask-image: var(--logo);
    mask-image: var(--logo);
    -webkit-mask-size: contain;
    mask-size: contain;
    -webkit-mask-repeat: no-repeat;
    mask-repeat: no-repeat;
    -webkit-mask-position: center;
    mask-position: center;
  }

  .chip .row {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: var(--font-size-xs);
    line-height: 1.6;
  }

  .chip .val {
    overflow: hidden;
    text-overflow: ellipsis;
  }

  /* The model name sits a touch higher than the rows around it. */
  .chip .model {
    position: relative;
    top: -2px;
  }

  /* The CMD text is highlighted like the MAIN badge. */
  /* The command stops short of the TALK and INFO column and ends in "…". */
  .chip .row.wide.cmd-row {
    margin-inline-end: 0;
  }

  .chip .cmd {
    display: block;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    align-self: flex-start;
    padding: 1px 4px;
    line-height: 1.4;
    border-radius: var(--radius-sm);
    background: var(--hippo-purple);
    color: var(--color-md-card);
    font-weight: 700;
  }

  /* CMD and CTX rows start under the face and run out to the card's right edge. */
  .chip .row.wide {
    margin-inline-start: calc(-52px - var(--space-2));
    margin-inline-end: -12px;
  }

  /* One continuous loading-style bar: the fill's width is the context percentage. */
  .chip .ctx-bar {
    flex: 1;
    min-width: var(--size-140);
    height: 5px;
    border-radius: var(--radius-sm);
    background: var(--color-ctx-track);
    overflow: hidden;
  }

  .chip .ctx-fill {
    display: block;
    height: 100%;
    background: var(--hippo-purple);
    transition: width var(--duration-slow) var(--ease-standard);
  }

  .chip .pct {
    font-size: var(--font-size-tag);
    color: var(--color-md-card-muted);
  }

  .chip .side {
    display: flex;
    flex: none;
    flex-direction: column;
    gap: 6px;
    width: var(--size-64);
    align-self: stretch;
  }

  .chip .talk,
  .chip .info {
    width: 100%;
    height: var(--size-32);
    padding: 0;
    border-radius: var(--radius-sm);
    font-family: var(--font-ui);
    font-size: var(--font-size-tag);
    font-weight: 700;
    cursor: pointer;
  }

  .chip .talk {
    border: none;
    background: var(--hippo-purple);
    color: var(--color-md-card);
  }

  .chip .talk:disabled {
    opacity: 1;
    cursor: not-allowed;
  }

  .chip .info {
    border: 1px solid var(--hippo-purple);
    background: var(--color-md-card);
    color: var(--hippo-purple);
  }

  /* Added agents: HIPPO's layout and outline, but no purple accent top line. */
  /* The 6px less top border is made up in padding, so the card is as tall as HIPPO's. */
  .chip.main.added {
    border-top-width: 2px;
    padding-top: 14px;
    box-shadow: none;
  }

  /* The card whose panel is open in the right panel. */
  .chip.main.selected {
    outline: 2px solid var(--hippo-purple);
    outline-offset: 2px;
  }

  /* The card-open button wraps the text, so it takes HIPPO's font and column layout. */
  .chip.main.added .card-open {
    flex: 1;
    min-width: 0;
    align-items: flex-start;
    font: inherit;
    line-height: inherit;
    border-radius: 0;
    box-shadow: none;
  }

  .chip.main .status {
    margin-top: auto;
    align-self: flex-end;
    font-size: var(--font-size-tag);
    font-weight: 700;
    letter-spacing: 0.06em;
    color: var(--hippo-purple);
  }

  .edit-field {
    box-sizing: border-box;
    width: 100%;
    font: inherit;
    padding: var(--space-2);
    background: var(--color-bg-0);
    color: var(--color-text);
    border: 1px solid var(--color-border);
    border-radius: 0;
  }

  .edit-actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--space-2);
    margin-top: var(--space-3);
  }

  dl {
    display: grid;
    grid-template-columns: 80px 1fr;
    gap: var(--space-1) var(--space-2);
    margin: 0;
    font-size: var(--font-size-xs);
  }

  dt {
    color: var(--color-md-card-muted);
    font-size: var(--font-size-tag);
  }

  dd {
    margin: 0;
    overflow-wrap: anywhere;
  }

  /* .chip .card-open beats the generic .chip button rule. */
  .chip .card-open {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    padding: 0;
    border: none;
    background: none;
    color: inherit;
    text-align: start;
    cursor: pointer;
  }

  .text {
    display: block;
  }

  .head {
    display: flex;
    align-items: center;
    gap: var(--space-1);
  }

  /* The agent's colour, a small dot before its name. */
  .colour-dot {
    width: 0.5rem;
    height: 0.5rem;
    border-radius: 50%;
    flex: none;
  }

  /* The agent's goal, one line, full text on hover. */
  .goal {
    display: block;
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
    font-size: var(--font-size-xs);
    color: var(--color-text-muted);
  }

  .badge {
    padding: 1px 3px;
    border-radius: var(--radius-sm);
    background: var(--color-accent);
    color: var(--color-accent-on);
    font-family: var(--font-ui);
    font-size: var(--font-size-tag);
  }

  .pct {
    margin-inline-start: 4px;
  }

  .status {
    text-transform: uppercase;
  }

  .talk {
    font-family: var(--font-ui);
    font-size: var(--font-size-tag);
  }

  .talk:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }

  .menu-scrim {
    position: fixed;
    inset: 0;
    z-index: 20;
  }

  .card-menu {
    position: fixed;
    z-index: 21;
    display: grid;
    min-width: var(--size-140);
    padding: var(--space-1);
    background: var(--pop-bg);
    color: var(--color-text);
    border: 1px solid var(--color-border);
    border-radius: 0;
  }

  .card-menu button {
    padding: var(--space-2);
    border: none;
    background: none;
    color: inherit;
    text-align: start;
    font-size: var(--font-size-xs);
    cursor: pointer;
  }

  .card-menu button:hover {
    background: var(--color-surface);
  }

  /* Archive and Delete sit under a divider, in red, as in the office app's menu. */
  .card-menu .danger {
    margin-top: 4px;
    padding-top: var(--space-2);
    border-top: 1px solid var(--color-border);
    color: var(--color-danger);
  }

  .crash-strip {
    color: var(--color-ds-warning);
    font-size: var(--font-size-tag);
  }

  .status.crashed {
    color: var(--color-ds-warning);
  }

  .undelivered {
    color: var(--color-ds-warning);
  }
</style>
