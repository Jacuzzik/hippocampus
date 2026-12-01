<!-- 7.29 First-run setup: the steps (notes folder, an AI provider or key, an agent program, then optional dictation and
     Slack), each with its Doctor check, a Back, Next and Skip. The answer for each step is remembered on this computer.
     The full Doctor checklist is one button away. Shown in Setup and account, and opened by itself once, on the first start. -->
<script lang="ts">
  import { invoke } from "@tauri-apps/api/core";
  import { onMount } from "svelte";
  import Loading from "../controls/Loading.svelte";

  type Check = {
    name: string;
    state: "ok" | "warn" | "bad";
    found: string;
    fix: string;
  };
  const MARK = { ok: "✓", warn: "!", bad: "✗" } as const;
  const SAID = { ok: "Ready", warn: "Needs a look", bad: "Missing" } as const;

  let checks = $state<Check[] | null>(null);
  let error = $state<string | null>(null);
  let busy = $state(false);
  let showAll = $state(false);
  let savedKeys = $state(0);
  let dictationReady = $state(false);

  // The answer for each step ("done" or "skipped"), kept on this computer so the wizard picks up where it was.
  const STORE = "hippocampus.setupSteps";
  function readAnswers(): Record<string, string> {
    try {
      return JSON.parse(localStorage.getItem(STORE) ?? "{}");
    } catch (cause) {
      console.warn("Setup answers could not be read; starting again", cause);
      return {};
    }
  }
  let answers = $state<Record<string, string>>(readAnswers());
  // Set only by Back; null means "the first step without an answer".
  let at = $state<number | null>(null);

  type Step = {
    id: string;
    title: string;
    optional: boolean;
    state: "ok" | "warn" | "bad" | "unknown";
    found: string;
    fix: string;
  };
  const steps = $derived<Step[]>(
    checks
      ? (() => {
          const all: Check[] = checks ?? [];
          const rows = (name: (n: string) => boolean) =>
            all.filter((c) => name(c.name));
          const vault = rows((n) => n === "Vault");
          const programs = rows((n) => n.endsWith(" program"));
          const agentOk = programs.some((c) => c.state === "ok");
          return [
            {
              id: "vault",
              title: "Your notes folder",
              optional: false,
              state: vault[0]?.state ?? "bad",
              found: vault[0]?.found ?? "No vault folder is set.",
              fix:
                vault[0]?.fix ??
                "Settings > General: choose your notes folder.",
            },
            {
              id: "provider",
              title: "An AI provider or key",
              optional: false,
              state: savedKeys > 0 || agentOk ? "ok" : "warn",
              found:
                savedKeys > 0
                  ? `${savedKeys} key${savedKeys === 1 ? "" : "s"} saved.`
                  : agentOk
                    ? "An agent program is ready to use."
                    : "No key is saved yet.",
              fix: "Settings > Keys: add an API key, or log in to an agent program below.",
            },
            {
              id: "cli",
              title: "An agent program",
              optional: false,
              state: agentOk ? "ok" : "warn",
              found: agentOk
                ? "At least one agent program is ready."
                : "No agent program is ready yet.",
              fix:
                programs.find((c) => c.fix)?.fix ??
                "Install and log in to one agent program.",
            },
            {
              id: "dictation",
              title: "Dictation (optional)",
              optional: true,
              state: dictationReady ? "ok" : "unknown",
              found: dictationReady
                ? "Ready to turn speech into text."
                : "Not set up.",
              fix: "Settings > Dictation: set up a speech-to-text program when you want to talk instead of type.",
            },
            {
              id: "slack",
              title: "Slack (optional)",
              optional: true,
              state: "unknown",
              found:
                "Connect a Slack app when you want the team to reach agents from Slack.",
              fix: "Settings > Slack.",
            },
          ] satisfies Step[];
        })()
      : [],
  );
  // The step on screen: the first one without an answer, unless the user went Back.
  const firstOpen = $derived(
    Math.max(
      0,
      steps.findIndex((s) => !answers[s.id]),
    ),
  );
  const current = $derived(at ?? firstOpen);
  const active = $derived<Step | undefined>(steps[current]);

  function answer(step: Step, value: "done" | "skipped"): void {
    answers = { ...answers, [step.id]: value };
    try {
      localStorage.setItem(STORE, JSON.stringify(answers));
    } catch (cause) {
      console.warn("Setup answer could not be saved", cause);
    }
    at = null;
  }
  function back(): void {
    at = Math.max(0, current - 1);
  }

  async function run(): Promise<void> {
    busy = true;
    error = null;
    try {
      checks = (
        await invoke<{ checks: Check[] }>("sidecar_call", { method: "doctor" })
      ).checks;
      const keys = await invoke<{ keys: { saved: boolean }[] }>(
        "sidecar_call",
        { method: "keys" },
      );
      savedKeys = keys.keys.filter((k) => k.saved).length;
      const dictation = await invoke<{ ready: boolean }>("sidecar_call", {
        method: "dictation_state",
      });
      dictationReady = dictation.ready;
    } catch (cause) {
      error = String(cause);
    } finally {
      busy = false;
    }
  }
  onMount(() => void run());

  const ready = $derived(checks?.filter((c) => c.state === "ok").length ?? 0);
</script>

<div class="setup">
  {#if checks === null && !error}
    <Loading what="the setup checks" />
  {:else if checks}
    <ol class="steps" aria-label="Setup steps">
      {#each steps as step, i (step.id)}
        <li>
          <button
            type="button"
            aria-current={i === current ? "step" : undefined}
            onclick={() => (at = i)}
            >{step.title}{answers[step.id]
              ? ` · ${answers[step.id]}`
              : ""}</button
          >
        </li>
      {/each}
    </ol>
    {#if active}
      {@const step = active}
      <section
        class="wizard"
        aria-label={`Step ${current + 1} of ${steps.length}`}
      >
        <h3>{step.title}</h3>
        <p>
          <span class={step.state} aria-hidden="true"
            >{step.state === "unknown" ? "–" : MARK[step.state]}</span
          >
          <span class="sr"
            >{step.state === "unknown" ? "Optional" : SAID[step.state]}.</span
          >
          {step.found}
        </p>
        {#if step.state !== "ok"}<p class="fix">{step.fix}</p>{/if}
        <div class="nav">
          <button type="button" disabled={current === 0} onclick={back}
            >Back</button
          >
          <button type="button" onclick={() => answer(step, "skipped")}
            >Skip</button
          >
          <button type="button" onclick={() => answer(step, "done")}
            >Next</button
          >
        </div>
      </section>
    {:else}
      <p class="muted">Every step is answered. Check again any time.</p>
    {/if}
    <p>
      <button
        type="button"
        class="link"
        onclick={() => (showAll = !showAll)}
        aria-expanded={showAll}
        >{showAll ? "Hide all checks" : "Show all checks"}</button
      >
    </p>
    {#if showAll}
      <p class="muted">{ready} of {checks.length} ready.</p>
      <ul aria-label="Setup checks">
        {#each checks as check (check.name)}
          <li class={check.state}>
            <span class="mark" aria-hidden="true">{MARK[check.state]}</span>
            <span class="what">
              <strong>{check.name}</strong>
              <span class="sr">{SAID[check.state]}.</span>
              {check.found}
              {#if check.state !== "ok" && check.fix}
                <span class="fix">{check.fix}</span>
              {/if}
            </span>
          </li>
        {/each}
      </ul>
    {/if}
  {/if}
  {#if error}<p role="alert" class="error">{error}</p>{/if}
  <div>
    <button type="button" disabled={busy} onclick={run}
      >{busy ? "Checking…" : "Check again"}</button
    >
  </div>
</div>

<style>
  .setup {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  ul {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  li {
    display: flex;
    gap: var(--space-2);
    align-items: baseline;
  }

  .mark {
    flex: none;
    width: var(--size-16);
    text-align: center;
    font-weight: 700;
  }

  .ok .mark {
    color: var(--color-accent);
  }

  .warn .mark,
  .bad .mark {
    color: var(--color-danger);
  }

  .what {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  .fix {
    color: var(--color-text-muted);
  }

  button {
    min-height: var(--size-28);
    font: inherit;
    color: var(--color-text);
    background: var(--color-bg-0);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    padding: var(--space-1) var(--space-3);
    cursor: pointer;
  }

  .muted {
    margin: 0;
    color: var(--color-text-muted);
  }

  .error {
    color: var(--color-danger);
  }

  .steps {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .steps button[aria-current="step"],
  .wizard h3 {
    font-weight: 700;
  }

  .wizard {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .wizard h3,
  .wizard p {
    margin: 0;
  }

  .wizard .ok {
    color: var(--color-accent);
  }

  .wizard .warn,
  .wizard .bad {
    color: var(--color-danger);
  }

  .nav {
    display: flex;
    gap: var(--space-2);
  }

  .link {
    background: none;
    border: none;
    padding: 0;
    color: var(--color-text-muted);
    text-decoration: underline;
  }

  .sr {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
</style>
