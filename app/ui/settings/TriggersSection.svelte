<script lang="ts">
  import ErrorRow from "../controls/ErrorRow.svelte";
  import Button from "../controls/Button.svelte";
  import { invoke } from "@tauri-apps/api/core";
  import { onMount } from "svelte";
  import { NETWORK_TEXT, type NetworkMode } from "./model";
  import Loading from "../controls/Loading.svelte";
  import { report } from "../notices.svelte.ts";
  import MissionsSection from "./MissionsSection.svelte";

  // What starts work without you: the network state, scheduled jobs, context compaction and webhooks.
  type Job = { enabled: boolean };
  type Webhook = { id: string; name: string; kind: string; agent?: string };
  type Agent = { id: string; name: string };

  let mode = $state<NetworkMode | null>(null);
  let jobs = $state<Job[]>([]);
  let webhooks = $state<Webhook[]>([]);
  let agents = $state<Agent[]>([]);
  let error = $state<string | null>(null);
  // False until the first answer (or failure).
  let loaded = $state(false);
  const on = $derived(jobs.filter((job) => job.enabled).length);

  async function load(): Promise<void> {
    try {
      mode = (
        await invoke<{ mode: NetworkMode }>("sidecar_call", {
          method: "network",
        })
      ).mode;
      jobs = (await invoke<{ jobs: Job[] }>("sidecar_call", { method: "jobs" }))
        .jobs;
      webhooks = (
        await invoke<{ webhooks: Webhook[] }>("sidecar_call", {
          method: "webhooks",
        })
      ).webhooks;
      agents =
        (
          await invoke<{ agents: Agent[] }>("sidecar_call", {
            method: "agents",
          })
        ).agents ?? [];
    } catch (cause) {
      error = String(cause);
    } finally {
      loaded = true;
    }
  }

  onMount(() => void load());

  // The only job a webhook can run today is the link check (core/jobs.py KINDS).
  const KINDS = [{ id: "link_check", label: "Link check" }];
  let newName = $state("");
  let newKind = $state(KINDS[0]?.id ?? "link_check");
  // "" means no agent: the result goes nowhere but the tool log. A chosen agent also gets it in its inbox.
  let newAgent = $state("");
  let confirming = $state<string | null>(null);

  async function add(): Promise<void> {
    const name = newName.trim();
    if (!name) return;
    try {
      webhooks = (
        await invoke<{ webhooks: Webhook[] }>("sidecar_call", {
          method: "save_webhook",
          params: { name, kind: newKind, agent: newAgent },
        })
      ).webhooks;
      newName = "";
    } catch (cause) {
      report("Could not save the webhook", cause);
    }
  }

  // Test runs the webhook once. The click is the user's approval; nothing runs without it.
  let testResult = $state<{ id: string; text: string } | null>(null);

  async function test(hook: Webhook): Promise<void> {
    testResult = null;
    try {
      const { result } = await invoke<{ result: string }>("sidecar_call", {
        method: "run_webhook",
        params: { id: hook.id, approve: true },
      });
      testResult = { id: hook.id, text: result };
    } catch (cause) {
      report("The test run failed", cause);
    }
  }

  async function remove(id: string): Promise<void> {
    if (confirming !== id) {
      confirming = id;
      return;
    }
    confirming = null;
    try {
      webhooks = (
        await invoke<{ webhooks: Webhook[] }>("sidecar_call", {
          method: "delete_webhook",
          params: { id },
        })
      ).webhooks;
    } catch (cause) {
      report("Could not remove the webhook", cause);
    }
  }
</script>

<section class="control-section" aria-labelledby="control-triggers">
  <h3 id="control-triggers">Triggers</h3>
  <p class="hint">What can start work on its own, without you asking.</p>
  {#if !loaded}
    <Loading what="the triggers" />
  {:else}
    <dl class="facts">
      <dt>Network</dt>
      <dd>{mode ? `${mode}: ${NETWORK_TEXT[mode]}` : "Checking…"}</dd>
      <dt>Scheduled jobs</dt>
      <dd>{jobs.length} set, {on} on</dd>
    </dl>
    <p class="muted">
      Context compaction is on: in a long chat the assistant gets your newest
      turns in full and a short digest of the older ones, so it keeps the thread
      without a model call.
    </p>
    <MissionsSection />
    <h4>Webhooks</h4>
    {#if webhooks.length === 0}
      <p class="muted">None saved yet.</p>
    {:else}
      <ul>
        {#each webhooks as hook (hook.id)}
          <li>
            {hook.name}
            <span class="muted"
              >runs {hook.kind}{hook.agent
                ? `, result to ${agents.find((a) => a.id === hook.agent)?.name ?? hook.agent}`
                : ""}</span
            >
            <Button
              variant="secondary"
              size="sm"
              aria-label={`Test ${hook.name}`}
              onclick={() => void test(hook)}>Test</Button
            >
            <Button
              variant="danger"
              size="sm"
              aria-label={confirming === hook.id
                ? `Confirm remove ${hook.name}`
                : `Remove ${hook.name}`}
              onclick={() => void remove(hook.id)}
              >{confirming === hook.id ? "Confirm remove" : "Remove"}</Button
            >
            {#if testResult?.id === hook.id}
              <p class="muted" role="status">Test result: {testResult.text}</p>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
    <form
      class="add"
      onsubmit={(e) => {
        e.preventDefault();
        void add();
      }}
    >
      <label
        >Name <input
          type="text"
          bind:value={newName}
          maxlength="80"
          placeholder="Nightly link check"
        /></label
      >
      <label
        >Runs
        <select bind:value={newKind}>
          {#each KINDS as kind (kind.id)}
            <option value={kind.id}>{kind.label}</option>
          {/each}
        </select>
      </label>
      <label
        >Result goes to
        <select bind:value={newAgent} aria-label="Agent for the result">
          <option value="">No agent</option>
          {#each agents as agent (agent.id)}
            <option value={agent.id}>{agent.name}</option>
          {/each}
        </select>
      </label>
      <Button type="submit" variant="primary" disabled={!newName.trim()}
        >Add webhook</Button
      >
    </form>
    <p class="muted">
      A webhook runs one local job after you approve it. Nothing listens on a
      network port, so no outside service can call it yet.
    </p>
  {/if}
  {#if error}<ErrorRow message={error} onretry={load} />{/if}
</section>

<style>
  .facts {
    display: grid;
    grid-template-columns: max-content 1fr;
    gap: var(--space-1) var(--space-3);
    margin: 0;
  }

  .facts dt {
    color: var(--color-text-muted);
  }

  .facts dd {
    margin: 0;
  }

  h4 {
    margin: var(--space-3) 0 var(--space-1);
    font-size: var(--font-size-sm);
  }

  ul {
    margin: 0;
    padding-inline-start: var(--space-4);
  }

  li {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .add {
    display: grid;
    grid-template-columns: 1fr 1fr;
    align-items: end;
    gap: var(--space-2);
    margin-top: var(--space-2);
  }

  .add input,
  .add select {
    width: 100%;
    box-sizing: border-box;
  }

  .add :global(button[type="submit"]) {
    grid-column: 1 / -1;
    justify-self: start;
  }

  .add label {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    font-size: var(--font-size-xs);
    color: var(--color-text-muted);
  }
</style>
