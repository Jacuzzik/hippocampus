<!-- The live activity log, read only: tool runs, approvals and errors, newest first. -->
<script lang="ts">
  import Loading from "../controls/Loading.svelte";
  import { onMount } from "svelte";
  import { onChanged } from "../changed.ts";
  import { every } from "../poll.ts";
  import { flagOn } from "../flags.svelte.ts";
  import { invoke } from "@tauri-apps/api/core";
  import Toggle from "../controls/Toggle.svelte";

  type Row = {
    ts: string;
    kind: string;
    text?: string;
    tool?: string;
    tier?: string;
    status?: string;
    approved?: boolean;
    agent?: string;
  };

  let rows = $state<Row[]>([]);
  let failed = $state(false);
  // False until the first answer (or failure), so an empty list is not shown while it is still loading.
  let loaded = $state(false);
  // Filters: a kind (all by default), a word in the line, and a pause switch that stops the refresh.
  let kind = $state("all");
  let agent = $state("all");
  let word = $state("");
  // A date range (YYYY-MM-DD, both ends included); empty means no limit on that side.
  let from = $state("");
  let to = $state("");
  let paused = $state(false);
  const kinds = $derived([...new Set(rows.map((row) => row.kind))].sort());
  const agents = $derived(
    [
      ...new Set(
        rows.map((row) => row.agent).filter((name): name is string => !!name),
      ),
    ].sort(),
  );
  // The export message, or the reason an export failed; both are read out.
  let exported = $state<string | null>(null);
  let exportFailed = $state<string | null>(null);

  // Read again every few seconds while this tab is open, so it does not go stale.
  async function load(): Promise<void> {
    if (paused && loaded) return;
    try {
      rows = (
        await invoke<{ rows: Row[] }>("sidecar_call", { method: "activity" })
      ).rows;
      failed = false;
      loaded = true;
    } catch (cause) {
      failed = true;
      loaded = true;
      console.error("Could not read the activity log", cause);
    }
  }
  onMount(() => {
    void load();
    const stopTimer = every(load, 5000);
    const stopChanges = flagOn("panelRefresh")
      ? onChanged("activity", load)
      : undefined;
    return () => {
      stopTimer();
      stopChanges?.();
    };
  });

  const label = (row: Row) =>
    row.text ??
    [row.tool, row.tier, row.approved ? "approved" : row.status]
      .filter(Boolean)
      .join(" · ");
  // Save the rows the filters show as a Markdown table in the exports folder. The log is only read.
  async function exportLog(): Promise<void> {
    exported = null;
    exportFailed = null;
    try {
      const result = await invoke<{ path: string; rows: number }>(
        "sidecar_call",
        {
          method: "export_activity",
          params: {
            kind: kind === "all" ? undefined : kind,
            agent: agent === "all" ? undefined : agent,
            since: from || undefined,
            until: to || undefined,
          },
        },
      );
      exported = `${result.rows} rows saved to ${result.path}`;
    } catch (cause) {
      exportFailed = String(cause);
    }
  }

  const shown = $derived(
    rows.filter(
      (row) =>
        (kind === "all" || row.kind === kind) &&
        (agent === "all" || row.agent === agent) &&
        (!from || row.ts.slice(0, 10) >= from) &&
        (!to || row.ts.slice(0, 10) <= to) &&
        label(row).toLowerCase().includes(word.trim().toLowerCase()),
    ),
  );
</script>

<section class="activity" aria-label="Activity">
  {#if !loaded}
    <Loading what="the activity log" />
  {:else if failed}
    <p class="muted">Could not read the activity log.</p>
  {:else if rows.length === 0}
    <p class="muted">No activity yet.</p>
  {:else}
    <div class="filters">
      <select aria-label="Filter by kind" bind:value={kind}>
        <option value="all">All kinds</option>
        {#each kinds as k (k)}<option value={k}>{k}</option>{/each}
      </select>
      {#if agents.length > 0}
        <select aria-label="Filter by agent" bind:value={agent}>
          <option value="all">All agents</option>
          {#each agents as name (name)}<option value={name}>{name}</option
            >{/each}
        </select>
      {/if}
      <input
        type="search"
        aria-label="Search activity"
        placeholder="Search activity"
        bind:value={word}
      />
      <label class="date"
        >From <input
          type="date"
          aria-label="From date"
          bind:value={from}
        /></label
      >
      <label class="date"
        >To <input type="date" aria-label="To date" bind:value={to} /></label
      >
      <Toggle bind:checked={paused} label="Pause" />
      <button type="button" onclick={() => void exportLog()}>Export</button>
    </div>
    {#if exported}<p class="muted" role="status">{exported}</p>{/if}
    {#if exportFailed}<p class="muted" role="alert">{exportFailed}</p>{/if}
    {#if shown.length === 0}
      <p class="muted">Nothing matches.</p>
    {/if}
    <ul>
      {#each shown as row, i (`${i}:${row.ts}`)}
        <li>
          <span class="kind {row.kind}">{row.kind}</span>
          <span class="text">{label(row)}</span>
          <small>{row.ts.replace("T", " ").slice(0, 19)}</small>
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .activity {
    font-family: var(--font-ui);
    font-size: var(--font-size-xs);
    color: var(--color-md-text);
    overflow-y: auto;
  }

  .filters {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
    padding-bottom: var(--space-2);
  }

  /* The search box takes its own row when the panel is narrow, so it never shrinks to a few letters. */
  .filters input[type="search"] {
    flex: 1 1 12rem;
    min-width: 10rem;
  }

  .filters .date {
    display: flex;
    gap: var(--space-1);
    align-items: center;
    color: var(--color-md-card-muted);
  }

  ul {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  li {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: baseline;
    padding: var(--space-1) 0;
    border-bottom: 1px solid var(--color-border);
  }

  .kind {
    color: var(--color-md-accent);
  }

  .kind.error {
    color: var(--color-md-text);
  }

  .text {
    color: var(--color-md-text-muted);
  }

  li small {
    margin-inline-start: auto;
    color: var(--color-md-text-subtle);
  }

  .muted {
    color: var(--color-md-text-muted);
  }
</style>
