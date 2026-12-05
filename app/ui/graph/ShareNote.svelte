<script lang="ts">
  import Button from "../controls/Button.svelte";
  import { invoke } from "@tauri-apps/api/core";

  // A link to one note on the account's storage (14.04). The password is optional; with one, the note is
  // encrypted on this computer first, so send the password separately from the link.
  let { path, onclose }: { path: string; onclose: () => void } = $props();

  type Expiry = "1h" | "1d" | "7d";
  const LABEL: Record<Expiry, string> = {
    "1h": "1 hour",
    "1d": "1 day",
    "7d": "7 days",
  };
  type Link = { url: string; expires_in: number; needs_password: boolean };

  let password = $state("");
  let expires = $state<Expiry>("1h");
  let busy = $state(false);
  let error = $state<string | null>(null);
  let link = $state<(Link & { lasts: string }) | null>(null);
  let copied = $state(false);
  const passwordTooShort = $derived(password.length > 0 && password.length < 8);

  async function make(): Promise<void> {
    busy = true;
    error = null;
    try {
      const params: Record<string, unknown> = { path, expires };
      if (password) params.password = password;
      const made = await invoke<Link>("sidecar_call", {
        method: "share",
        params,
      });
      link = { ...made, lasts: LABEL[expires] };
    } catch (cause) {
      error = String(cause);
    } finally {
      busy = false;
    }
  }

  async function copy(): Promise<void> {
    if (!link) return;
    try {
      await navigator.clipboard.writeText(link.url);
      copied = true;
    } catch {
      copied = false;
    }
  }
</script>

<section class="share" aria-label="Share this note">
  {#if link}
    <p>Link ready. It ends after {link.lasts}.</p>
    <input readonly aria-label="Share link" value={link.url} />
    {#if !link.needs_password}
      <p class="muted">
        This link has no password: anyone who has it can read the note.
      </p>
    {/if}
    {#if link.needs_password}
      <p class="muted">Send the password separately.</p>
      <p class="muted">
        A link with a password cannot be opened yet: the page that asks for the
        password comes with the website.
      </p>
    {/if}
    <div class="row">
      <Button onclick={copy}>{copied ? "Copied" : "Copy"}</Button>
      <button type="button" onclick={onclose}>Done</button>
    </div>
  {:else}
    <label
      >Password (optional, 8 or more characters)
      <input
        type="password"
        autocomplete="new-password"
        aria-label="Link password"
        bind:value={password}
      /></label
    >
    {#if !password}
      <p class="muted">
        Without a password, anyone who has the link can read the note.
      </p>
    {/if}
    {#if password}
      <p class="muted">
        A link with a password cannot be opened yet: the page that asks for the
        password comes with the website.
      </p>
    {/if}
    {#if passwordTooShort}
      <p class="muted">
        A password needs 8 or more characters. Clear it for none.
      </p>
    {/if}
    <label
      >Ends after
      <select aria-label="Link expires" bind:value={expires}>
        <option value="1h">1 hour</option>
        <option value="1d">1 day</option>
        <option value="7d">7 days</option>
      </select></label
    >
    <div class="row">
      <Button disabled={busy || passwordTooShort} onclick={make}
        >Make link</Button
      >
      <button type="button" onclick={onclose}>Cancel</button>
    </div>
  {/if}
  {#if error}<p class="muted" role="alert">{error}</p>{/if}
</section>

<style>
  .share {
    display: grid;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }
  label {
    display: grid;
    gap: var(--space-1);
  }
  .row {
    display: flex;
    gap: var(--space-2);
  }
</style>
