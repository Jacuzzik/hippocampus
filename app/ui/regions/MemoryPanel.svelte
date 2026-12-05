<!-- Each agent's memory notes, read only: size and last update, newest first. -->
<script lang="ts">
  import Loading from "../controls/Loading.svelte";
  import { onMount } from "svelte";
  import { onChanged } from "../changed.ts";
  import { flagOn } from "../flags.svelte.ts";
  import { invoke } from "@tauri-apps/api/core";

  type Note = {
    agent: string;
    bytes: number;
    updated_at: string;
    rules?: number;
    notes?: number;
    repeated?: number;
  };

  let notes = $state<Note[]>([]);
  let cap = $state(32000);
  let failed = $state(false);
  // False until the first answer (or failure), so an empty list is not shown while it is still loading.
  let loaded = $state(false);

  // Read again every few seconds while this tab is open, so it does not go stale.
  async function load(): Promise<void> {
    try {
      const found = await invoke<{ notes: Note[]; max_bytes?: number }>(
        "sidecar_call",
        { method: "memory" },
      );
      notes = found.notes;
      cap = found.max_bytes ?? cap;
      failed = false;
      loaded = true;
    } catch (cause) {
      failed = true;
      loaded = true;
      console.error("Could not read the memory notes", cause);
    }
  }
  onMount(() => {
    void load();
    return flagOn("panelRefresh") ? onChanged("memory", load) : undefined;
  });
</script>

<section class="memory" aria-label="Memory">
  {#if !loaded}
    <Loading what="the memory notes" />
  {:else if failed}
    <p class="muted">Could not read the memory notes.</p>
  {:else if notes.length === 0}
    <p class="muted">No memory notes yet.</p>
  {:else}
    <ul>
      {#each notes as note (note.agent)}
        <li>
          <span class="agent">{note.agent}</span>
          <small
            >{(note.bytes / 1024).toFixed(1)} of {(cap / 1024).toFixed(1)} KB · {note.updated_at.replace(
              "T",
              " ",
            )}</small
          >
          <meter
            class:full={note.bytes >= cap * 0.8}
            min="0"
            max={cap}
            value={note.bytes}
            aria-label="{note.agent} memory size"
          ></meter>
          <span class="counts"
            >{note.rules ?? 0} rules · {note.notes ?? 0} notes{#if (note.repeated ?? 0) > 0}&nbsp;·
              <span class="near">{note.repeated} repeated</span>{/if}</span
          >
          {#if note.bytes >= cap * 0.8}
            <span class="near"
              >{note.bytes >= cap ? "Full" : "Nearly full"}</span
            >
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .memory {
    font-family: var(--font-ui);
    font-size: var(--font-size-xs);
    color: var(--color-md-text);
    overflow-y: auto;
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

  .agent {
    color: var(--color-md-accent);
  }

  li small {
    margin-inline-start: auto;
    color: var(--color-md-text-muted);
  }

  meter {
    flex-basis: 100%;
    width: 100%;
    height: var(--space-2);
  }

  .counts {
    color: var(--color-md-text-muted);
  }

  .near {
    color: var(--color-ds-warning);
  }

  .muted {
    color: var(--color-md-text-muted);
  }
</style>
