<script lang="ts">
  // One chart or breakdown above a dashboard's tiles. Colours and spacing come from the design tokens.
  import TrendChart from "./TrendChart.svelte";
  import { t, tf } from "../i18n/index.svelte.ts";
  import type { Panel } from "./model.ts";

  // fill: the panel takes the height its board gives it, and a long list scrolls inside it.
  let { panel, fill = false }: { panel: Panel; fill?: boolean } = $props();

  const RING = 40;
  // The chart's box, so a chart that fills its panel is drawn at its real size.
  let boxW = $state(0);
  let boxH = $state(0);
  const heatMax = $derived(
    panel.kind === "heat" ? Math.max(1, ...panel.values) : 1,
  );
  function noteText(note: string): string {
    const patterns: [RegExp, string, string][] = [
      [/^(\d+) numbers$/, "{count} numbers", "count"],
      [
        /^(\d+) of (\d+) set up here$/,
        "{count} of {total} set up here",
        "count",
      ],
      [
        /^(\d+) found in project folders or tagged project\.$/,
        "{count} found in project folders or tagged project.",
        "count",
      ],
      [
        /^(\d+) notes changed in 7 days\.$/,
        "{count} notes changed in 7 days.",
        "count",
      ],
      [/^(\d+) links between them\.$/, "{count} links between them.", "count"],
      [/^(\d+) events read\.$/, "{count} events read.", "count"],
      [/^In the last (\d+) days\.$/, "In the last {days} days.", "days"],
      [/^(\d+), newest push first\.$/, "{count}, newest push first.", "count"],
    ];
    for (const [pattern, phrase, name] of patterns) {
      const match = note.match(pattern);
      if (match) {
        if (name === "count" && phrase.includes("{total}"))
          return tf(phrase, { count: match[1] ?? "", total: match[2] ?? "" });
        return tf(phrase, { [name]: match[1] ?? "" });
      }
    }
    let match = note.match(/^Last (\d+) days · (.+) this month$/);
    if (match)
      return tf("Last {days} days · {amount} this month", {
        days: match[1] ?? "",
        amount: match[2] ?? "",
      });
    match = note.match(
      /^Commits in the last (\d+) days, from each agent's folder\.$/,
    );
    if (match)
      return tf("Commits in the last {days} days, from each agent's folder.", {
        days: match[1] ?? "",
      });
    match = note.match(/^Written (.+)$/);
    if (match) return tf("Written {time}", { time: match[1] ?? "" });
    return t(note);
  }
</script>

<div
  class="panel"
  class:fill
  class:wide={(panel.kind === "list" || panel.kind === "text") && panel.wide}
  class:grid={panel.kind === "list" && panel.grid}
>
  <div class="head">
    <span class="label">{t(panel.title)}</span>
    <span class="note">{noteText(panel.note)}</span>
  </div>

  {#if panel.kind === "trend"}
    <div class="body" bind:clientWidth={boxW} bind:clientHeight={boxH}>
      <TrendChart
        values={panel.values}
        labels={panel.labels}
        label={t(panel.title)}
        width={fill ? boxW : 0}
        height={fill ? boxH : 0}
      />
    </div>
  {:else if panel.kind === "breakdown"}
    <ul class="rows">
      {#each panel.rows as row (row.label)}
        <li class:warn={row.warn}>
          <span class="name">{row.label}</span>
          <span
            class="track"
            role="img"
            aria-label={tf("{percent}% of the whole", {
              percent: Math.round(row.share * 100),
            })}
          >
            <span style:width={`${row.share * 100}%`}></span>
          </span>
          <span class="value">{row.value}</span>
        </li>
      {/each}
    </ul>
  {:else if panel.kind === "rings"}
    <ul class="rings">
      {#each panel.rings as ring (ring.label)}
        <li class:warn={ring.warn}>
          <svg
            viewBox="0 0 100 100"
            role="img"
            aria-label={tf("{label} {percent} percent", {
              label: t(ring.label),
              percent: Math.round(ring.percent),
            })}
          >
            <circle cx="50" cy="50" r={RING + 6} class="ring-track" />
            <circle
              cx="50"
              cy="50"
              r={RING + 6}
              class="ring-arc"
              stroke-dasharray={`${(Math.min(100, ring.percent) / 100) * 2 * Math.PI * (RING + 6)} ${2 * Math.PI * (RING + 6)}`}
              transform="rotate(-90 50 50)"
            />
            <text x="50" y="54" text-anchor="middle" class="ring-value"
              >{Math.round(ring.percent)}%</text
            >
          </svg>
          <span class="name">{t(ring.label)}</span>
        </li>
      {/each}
    </ul>
  {:else if panel.kind === "text"}
    <p class="text">{panel.text}</p>
  {:else if panel.kind === "list"}
    {#if panel.rows.length}
      <ul class="list">
        {#each panel.rows as row, i (i)}
          <li class={row.tone ?? "plain"}>
            <div class="line">
              <span class="title">{row.title}</span>
              {#if row.badge}<span class="badge">{row.badge}</span>{/if}
              {#if row.meta}<span class="meta">{row.meta}</span>{/if}
            </div>
            {#each row.lines ?? [] as line, j (j)}
              <span class="detail">{line}</span>
            {/each}
          </li>
        {/each}
      </ul>
    {:else}
      <p class="text muted">{t(panel.empty ?? "Nothing here yet.")}</p>
    {/if}
  {:else}
    <div class="heat" role="img" aria-label={t("Events per day over 13 weeks")}>
      {#each panel.values as value, i (i)}
        <span
          class="cell"
          style:--v={`${Math.max(12, Math.round((value / heatMax) * 100))}%`}
          title={tf(value === 1 ? "{count} event" : "{count} events", {
            count: value,
          })}
        ></span>
      {/each}
    </div>
    <div class="legend">
      <span>{t("Fewer")}</span>
      <span class="swatches">
        <i style:--v="12%"></i><i style:--v="40%"></i><i style:--v="70%"></i><i
          style:--v="100%"
        ></i>
      </span>
      <span>{t("More")}</span>
    </div>
  {/if}
</div>

<style>
  .panel {
    display: grid;
    gap: var(--space-3);
    align-content: start;
    min-width: 0;
  }
  /* In a board that fits the window: the head, then the content in the height that is left. */
  .panel.fill {
    grid-template-rows: auto minmax(0, 1fr);
    align-content: stretch;
    min-height: 0;
    overflow: hidden;
  }
  .fill .body {
    height: auto;
    min-height: 0;
  }
  .fill .list,
  .fill .rows,
  .fill .text {
    max-height: none;
    min-height: 0;
    overflow-y: auto;
    align-content: start;
  }
  /* A long list across the whole board: short cards in as many columns as fit, so all show at once. */
  .panel.grid .list {
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 190px), 1fr));
    align-items: start;
  }
  .fill .heat {
    grid-template-rows: repeat(7, minmax(6px, 1fr));
    min-height: 0;
  }
  .fill .rings {
    align-content: center;
  }
  .text {
    margin: 0;
    max-width: 75ch;
    line-height: 1.5;
    white-space: pre-line;
  }
  .muted {
    color: var(--color-text-muted);
  }
  .list {
    display: grid;
    gap: var(--space-2);
    max-height: 420px;
    margin: 0;
    padding: 0;
    overflow-y: auto;
    list-style: none;
  }
  .list li {
    display: grid;
    gap: 2px;
    padding: var(--space-2) var(--space-3);
    background: var(--color-bg-0);
    border: 1px solid var(--color-border);
    border-left: 3px solid var(--color-graph-1);
    border-radius: var(--radius-sm);
  }
  .list li.warn {
    border-left-color: var(--color-danger);
  }
  .list li.good {
    border-left-color: var(--color-success);
  }
  .line {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-2);
    align-items: baseline;
    min-width: 0;
  }
  .title {
    overflow-wrap: anywhere;
  }
  .badge {
    padding: 0 var(--space-1);
    color: var(--color-text-muted);
    font-size: var(--font-size-xs);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
  }
  .meta {
    margin-inline-start: auto;
    color: var(--color-text-muted);
    font-size: var(--font-size-xs);
    font-variant-numeric: tabular-nums;
  }
  .detail {
    color: var(--color-text-muted);
    font-size: var(--font-size-sm);
    overflow-wrap: anywhere;
  }
  .head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: var(--space-3);
    flex-wrap: wrap;
  }
  .note {
    color: var(--color-text-muted);
    font-size: var(--font-size-sm);
  }
  .body {
    position: relative;
    height: 200px;
  }
  .body :global(svg) {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
  }

  .rows {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: var(--space-2);
  }
  .rows li {
    display: grid;
    grid-template-columns: minmax(0, 160px) minmax(0, 1fr) auto;
    gap: var(--space-3);
    align-items: center;
    font-size: var(--font-size-sm);
  }
  .name {
    overflow-wrap: anywhere;
  }
  .track {
    display: block;
    height: 8px;
    border-radius: 999px;
    background: color-mix(in srgb, var(--color-text-muted) 18%, transparent);
    overflow: hidden;
  }
  .track > span {
    display: block;
    height: 100%;
    border-radius: inherit;
    background: var(--color-graph-1);
  }
  .rows li.warn .track > span {
    background: var(--color-danger);
  }
  .value {
    font-variant-numeric: tabular-nums;
    color: var(--color-text-muted);
  }

  .rings {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(96px, 1fr));
    gap: var(--space-3);
  }
  .rings li {
    display: grid;
    justify-items: center;
    gap: var(--space-2);
    font-size: var(--font-size-sm);
  }
  .rings svg {
    width: 96px;
    height: 96px;
  }
  .ring-track {
    fill: none;
    stroke: color-mix(in srgb, var(--color-text-muted) 18%, transparent);
    stroke-width: 8;
  }
  .ring-arc {
    fill: none;
    stroke: var(--color-graph-1);
    stroke-width: 8;
    stroke-linecap: round;
  }
  .rings li.warn .ring-arc {
    stroke: var(--color-danger);
  }
  .ring-value {
    fill: var(--color-text);
    font-size: 16px;
    font-variant-numeric: tabular-nums;
  }

  .heat {
    display: grid;
    grid-template-columns: repeat(13, minmax(0, 1fr));
    grid-template-rows: repeat(7, 14px);
    grid-auto-flow: column;
    gap: 3px;
  }
  .cell {
    border-radius: 2px;
    background: color-mix(
      in srgb,
      var(--color-graph-1) var(--v),
      var(--color-bg-1)
    );
  }
  .legend {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--font-size-sm);
    color: var(--color-text-muted);
  }
  .swatches {
    display: inline-flex;
    gap: 3px;
  }
  .swatches i {
    width: 12px;
    height: 12px;
    border-radius: 2px;
    background: color-mix(
      in srgb,
      var(--color-graph-1) var(--v),
      var(--color-bg-1)
    );
  }
</style>
