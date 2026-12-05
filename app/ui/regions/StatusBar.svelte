<script lang="ts">
  import { ORB_LABELS } from "../assistant/model";
  import { assistant } from "../assistant/session.svelte";
  import AgentBar from "../owner/AgentBar.svelte";
  import SpendMeter from "./SpendMeter.svelte";
  import type { GraphData } from "../graph/model.ts";

  let { data = null, onadd }: { data?: GraphData | null; onadd: () => void } =
    $props();

  const links = $derived(data?.edges.length ?? 0);
</script>

<footer class="status-bar md-theme">
  <AgentBar {onadd} />
  <span class="counts">
    <span>{data?.nodes.length ?? 0} notes</span>
    <span>{links} links</span>
    <span class="assistant-state">{ORB_LABELS[assistant.chat.orb]}</span>
    <SpendMeter />
  </span>
</footer>

<style>
  .status-bar {
    grid-area: status;
    display: flex;
    align-items: center;
    gap: var(--space-4);
    height: var(--layout-status-bar-height);
    padding: 0 var(--space-3);
    background: var(--color-bg-1);
    border-top: 1px solid var(--color-border);
    color: var(--color-text-muted);
    font-size: var(--font-size-xs);
    white-space: nowrap;
  }

  /* Next to the agent cards and their controls, not alone at the far edge. */
  .counts {
    display: flex;
    gap: var(--space-3);
    flex: none;
  }

  @media (max-width: 600px) {
    .status-bar {
      flex-direction: column;
      justify-content: center;
      align-items: stretch;
      gap: var(--space-2);
      white-space: normal;
    }

    .status-bar > :global(.agent-bar) {
      width: 100%;
      flex: none;
    }

    .status-bar > :global(.agent-bar) > :global(.add) {
      display: none;
    }

    .counts {
      width: 100%;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: var(--space-2);
    }
  }
</style>
