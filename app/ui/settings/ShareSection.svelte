<script lang="ts">
  import { onMount } from "svelte";
  import Button from "../controls/Button.svelte";
  import { call } from "./call";

  // Shared notes on the account's storage (af52481). Revoke deletes the note now, so its link stops working.
  // Links are made from a note in the graph, with its Share button.
  type Shared = {
    id: string;
    note: string;
    expires_at: number;
    expired: boolean;
  };
  let shares = $state<Shared[]>([]);
  let error = $state("");
  let busy = $state(false);

  async function act(fn: () => Promise<void>): Promise<void> {
    busy = true;
    error = "";
    try {
      await fn();
    } catch (cause) {
      error = String(cause);
    } finally {
      busy = false;
    }
  }
  async function refresh(): Promise<void> {
    shares = (await call<{ shares: Shared[] }>("share_list")).shares;
  }
  async function revoke(id: string): Promise<void> {
    shares = (await call<{ shares: Shared[] }>("share_revoke", { id })).shares;
  }
  function ends(share: Shared): string {
    const when = new Date(share.expires_at * 1000).toLocaleString();
    return share.expired ? `Ended ${when}` : `Ends ${when}`;
  }
  onMount(() => void act(refresh));
</script>

<section class="control-section" aria-labelledby="control-share">
  <h3 id="control-share">Sharing</h3>
  <p class="hint">
    Make a link from a note in the graph with its Share button. A link lasts 1
    hour, 1 day or 7 days, and its note is deleted when the link ends. A
    password is optional.
  </p>
  <h4>Shared links</h4>
  {#if shares.length}
    <ul class="shares">
      {#each shares as share (share.id)}
        <li>
          <span>{share.note}</span>
          <span class="muted">{ends(share)}</span>
          <Button
            variant="ghost"
            disabled={busy}
            onclick={() => void act(() => revoke(share.id))}>Revoke</Button
          >
        </li>
      {/each}
    </ul>
  {:else}
    <p class="muted">No shared notes.</p>
  {/if}
  {#if error}<p class="error" role="alert">{error}</p>{/if}
</section>

<style>
  .shares {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: var(--space-2);
  }
  .shares li {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    flex-wrap: wrap;
  }
</style>
