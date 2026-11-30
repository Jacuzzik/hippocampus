<script lang="ts">
  import { onMount } from "svelte";
  import Button from "../controls/Button.svelte";
  import Toggle from "../controls/Toggle.svelte";
  import { call } from "./call";

  // Slack over Socket Mode (cf77606). Two tokens sit in the system keychain. The app opens one outbound
  // connection to Slack, so nothing listens on a port. A saved token is never sent back to the window.
  type Status = {
    app_token: boolean;
    bot_token: boolean;
    on: boolean;
    connected: boolean;
    team: string;
    bot: string;
    error: string;
    forwarded: number;
    answered: number;
  };
  let status = $state<Status | null>(null);
  let appToken = $state("");
  let botToken = $state("");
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
    status = await call<Status>("slack_status");
  }
  // Only the fields the user typed are sent: an absent field is left alone, an empty one clears that token.
  async function saveTokens(params: Record<string, string>): Promise<void> {
    await call<Status>("slack_set_tokens", params);
    appToken = "";
    botToken = "";
    await refresh();
  }
  function typedTokens(): Record<string, string> {
    const params: Record<string, string> = {};
    if (appToken.trim()) params.app_token = appToken.trim();
    if (botToken.trim()) params.bot_token = botToken.trim();
    return params;
  }
  onMount(() => void act(refresh));
</script>

<section class="control-section" aria-labelledby="slack-title">
  <h3 id="slack-title">Slack bot</h3>
  <p class="hint">
    The bot answers in Slack direct messages and where it is mentioned, and
    posts the agent's reply in the thread. Setup takes about five minutes:
  </p>
  <ol class="steps">
    <li>
      Go to api.slack.com/apps and create an app from scratch in your workspace.
    </li>
    <li>
      Under Socket Mode, turn it on and make an app-level token (xapp-) with the
      connections:write scope.
    </li>
    <li>
      Under OAuth &amp; Permissions, add these bot scopes: chat:write,
      app_mentions:read, im:history, im:read.
    </li>
    <li>
      Under Event Subscriptions, turn events on and subscribe to the bot events
      app_mention and message.im.
    </li>
    <li>
      Install the app to your workspace, then copy the bot token (xoxb-) from
      OAuth &amp; Permissions.
    </li>
    <li>
      Paste both tokens below, press Test, then turn the bridge on. The tokens
      are kept in the system keychain.
    </li>
  </ol>
  {#if status}
    <form
      class="tokens"
      onsubmit={(e) => {
        e.preventDefault();
        void act(() => saveTokens(typedTokens()));
      }}
    >
      <label>
        App token (xapp-)
        <input
          type="password"
          autocomplete="off"
          placeholder={status.app_token ? "Saved. Type to replace." : "xapp-…"}
          bind:value={appToken}
        />
      </label>
      <label>
        Bot token (xoxb-)
        <input
          type="password"
          autocomplete="off"
          placeholder={status.bot_token ? "Saved. Type to replace." : "xoxb-…"}
          bind:value={botToken}
        />
      </label>
      <div class="row">
        <Button
          type="submit"
          variant="primary"
          disabled={busy || (!appToken.trim() && !botToken.trim())}
          >Save tokens</Button
        >
        <Button
          variant="ghost"
          disabled={busy || (!status.app_token && !status.bot_token)}
          onclick={() =>
            void act(() => saveTokens({ app_token: "", bot_token: "" }))}
          >Clear tokens</Button
        >
      </div>
    </form>
    <p class="muted">
      {status.app_token ? "App token saved." : "No app token saved."}
      {status.bot_token ? "Bot token saved." : "No bot token saved."}
      {#if status.team}Workspace {status.team}, bot {status.bot}.{/if}
    </p>
    <div class="row">
      <Toggle
        ariaLabel="Slack bridge"
        checked={status.on}
        label={status.on ? "On" : "Off"}
        onchange={(on) =>
          void act(async () => {
            status = await call<Status>(on ? "slack_enable" : "slack_disable");
          })}
      />
      <Button
        disabled={busy || !status.app_token || !status.bot_token}
        onclick={() =>
          void act(async () => {
            status = await call<Status>("slack_test");
          })}>Test tokens</Button
      >
    </div>
    {#if status.on}
      <p>
        {status.connected ? "Connected" : "Connecting"}. Forwarded {status.forwarded},
        answered {status.answered}.
      </p>
    {/if}
    {#if status.error}<p class="error" role="alert">{status.error}</p>{/if}
  {/if}
  {#if error}<p class="error" role="alert">{error}</p>{/if}
</section>

<style>
  .steps {
    margin: 0 0 var(--space-2);
    padding-inline-start: var(--space-4);
    display: grid;
    gap: var(--space-1);
  }
  .tokens {
    display: grid;
    gap: var(--space-2);
  }
  .tokens label {
    display: grid;
    gap: var(--space-1);
  }
  .tokens input {
    min-width: 0;
  }
  .row {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    flex-wrap: wrap;
  }
</style>
