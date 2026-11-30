<script lang="ts">
  import Button from "../controls/Button.svelte";
  import ErrorRow from "../controls/ErrorRow.svelte";
  import { invoke } from "@tauri-apps/api/core";
  import { onMount } from "svelte";
  import StatusCard from "../controls/StatusCard.svelte";

  // Search the assistant's memory notes. Text search always works. Search by meaning
  // needs an embedding model; until one is installed, a Planned card gives the reason.
  type MemoryStatus = { ready: boolean; reason: string; max_bytes: number };
  type Hits = {
    mode: "text" | "meaning";
    hits: (string | { path: string; score: number })[];
    // Set when a search by meaning fell back to text search: why (one quiet line).
    notice?: string;
  };

  let status = $state<MemoryStatus | null>(null);
  let mode = $state<"text" | "meaning">("text");
  let query = $state("");
  let results = $state<string[] | null>(null);
  let notice = $state<string | null>(null);
  let error = $state<string | null>(null);
  // True while a search runs (13.03): search by meaning can take a few seconds.
  let busy = $state(false);

  async function load(): Promise<void> {
    try {
      status = await invoke<MemoryStatus>("sidecar_call", {
        method: "memory_status",
      });
    } catch (cause) {
      error = String(cause);
    }
  }

  async function search(): Promise<void> {
    error = null;
    notice = null;
    busy = true;
    try {
      const found = await invoke<Hits>("sidecar_call", {
        method: "memory_search",
        params: { query, mode },
      });
      results = found.hits.map((hit) =>
        typeof hit === "string"
          ? hit
          : `${hit.path} (${Math.round(hit.score * 100)}%)`,
      );
      notice = found.mode === "text" ? (found.notice ?? null) : null;
    } catch (cause) {
      error = String(cause);
    } finally {
      busy = false;
    }
  }

  onMount(() => void load());
</script>

<section class="control-section" aria-labelledby="control-memory">
  <h3 id="control-memory">Memory search</h3>
  <p class="hint">
    Search the assistant's memory notes. Long memory notes are trimmed on open:
    the oldest sections move to an archive note, which keeps an index link.
  </p>
  <div class="row" role="group" aria-label="Search mode">
    <button
      type="button"
      class="segment"
      aria-pressed={mode === "text"}
      onclick={() => (mode = "text")}>By text</button
    >
    <button
      type="button"
      class="segment"
      aria-pressed={mode === "meaning"}
      disabled={!status?.ready}
      onclick={() => (mode = "meaning")}>By meaning</button
    >
  </div>
  <form
    class="row"
    onsubmit={(e) => {
      e.preventDefault();
      void search();
    }}
  >
    <input
      type="text"
      aria-label="Search memory"
      placeholder="Search memory notes"
      bind:value={query}
    />
    <Button type="submit" variant="primary" disabled={busy}
      >{busy ? "Searching…" : "Search"}</Button
    >
  </form>
  {#if notice}<p class="hint">{notice}</p>{/if}
  {#if results}
    {#if results.length === 0}
      <p class="muted">No memory notes match.</p>
    {:else}
      <ul aria-label="Memory results">
        {#each results as path (path)}
          <li class="mono">{path}</li>
        {/each}
      </ul>
    {/if}
  {/if}
  {#if error}<ErrorRow message={error} onretry={load} />{/if}
  {#if status && !status.ready}
    <StatusCard
      name="Search by meaning"
      what="Finds notes on the same subject even when they use different words."
      status="Planned"
      reason={status.reason}
    />
  {/if}
</section>
