<script lang="ts">
  import { invoke } from "@tauri-apps/api/core";
  import { getCurrentWindow } from "@tauri-apps/api/window";
  import { onMount } from "svelte";
  import { crossFade } from "./motion.ts";
  import { watchAlerts } from "./alerts.ts";
  import GraphRegion from "./regions/GraphRegion.svelte";
  import NoteSidebar from "./regions/NoteSidebar.svelte";
  import Ribbon from "./regions/Ribbon.svelte";
  import RightPanel, { PANEL_TABS } from "./regions/RightPanel.svelte";
  import { prefs } from "./prefs.svelte.ts";
  import StatusBar from "./regions/StatusBar.svelte";
  import AgentBar from "./owner/AgentBar.svelte";
  import AccountDialog from "./overlays/AccountDialog.svelte";
  import LoadingScreen from "./overlays/LoadingScreen.svelte";
  import HealthBar from "./overlays/HealthBar.svelte";
  import Notices from "./overlays/Notices.svelte";
  import PanelBoundary from "./controls/PanelBoundary.svelte";
  import { onChanged } from "./changed.ts";
  import { bootTask, boot } from "./owner/bootTasks.svelte.ts";
  // The dialogs are loaded when first opened, so their code is not part of the start-up bundle.
  const ToolsDialog = () => import("./overlays/ToolsDialog.svelte");
  const AddAgentDialog = () => import("./settings/AddAgentDialog.svelte");
  const SettingsDialog = () => import("./settings/SettingsDialog.svelte");
  const DashboardsView = () => import("./dashboards/DashboardsView.svelte");
  import CommandBox, { type Item } from "./overlays/CommandBox.svelte";
  import SearchEverything from "./overlays/SearchEverything.svelte";
  import QuickCapture from "./overlays/QuickCapture.svelte";
  import Tour from "./overlays/Tour.svelte";
  import Dictation from "./overlays/Dictation.svelte";
  import { report } from "./notices.svelte.ts";
  import { invoke as tauriInvoke } from "@tauri-apps/api/core";
  import { listen } from "@tauri-apps/api/event";
  import type { GraphData } from "./graph/model.ts";
  import { selectAgent, selection } from "./owner/addedAgents.svelte.ts";
  import { SETTINGS_PAGES, type SettingsPage } from "./settings/model.ts";
  import { tick } from "svelte";

  let data = $state<GraphData | null>(null);
  let error = $state<string | null>(null);
  let query = $state("");
  let tag = $state<string | null>(null);
  let memory = $state(false);
  let selectedId = $state<string | null>(null);
  // Phones and portrait tablets start with the note list and assistant closed, so the graph gets the screen.
  const narrow = window.matchMedia("(max-width: 900px)").matches;
  let sidebarOpen = $state(!narrow);
  let panelOpen = $state(!narrow);
  // The shell element, so a drag handle can set the sidebar and panel widths on it.
  let shell: HTMLDivElement | undefined = $state();

  /** Drag a side column's edge to resize it; the graph takes the rest. */
  function startResize(side: "left" | "right", event: PointerEvent): void {
    if (!shell) return;
    event.preventDefault(); // no text selection while dragging
    const column = side === "left" ? "--sidebar-col" : "--panel-col";
    const startX = event.clientX;
    const startWidth =
      (side === "left"
        ? shell.querySelector(".sidebar")
        : shell.querySelector(".right-panel")
      )?.getBoundingClientRect().width ?? 240;
    let width = startWidth;
    let frame: number | null = null;
    // Apply at most one width per animation frame, so the graph redraws once per frame, not per mouse move.
    const move = (e: PointerEvent): void => {
      const delta = side === "left" ? e.clientX - startX : startX - e.clientX;
      // The right panel never shrinks below its 500px default; the notes sidebar goes down to 160px.
      const min = side === "left" ? 160 : 500;
      width = Math.min(560, Math.max(min, startWidth + delta));
      frame ??= requestAnimationFrame(() => {
        frame = null;
        shell?.style.setProperty(column, `${width}px`);
      });
    };
    document.body.style.userSelect = "none";
    document.body.style.cursor = "col-resize";
    const up = (): void => {
      if (frame !== null) cancelAnimationFrame(frame);
      shell?.style.setProperty(column, `${width}px`);
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }
  // Which overlay box is open: the quick switcher (Ctrl+O) or the command palette (Ctrl+P).
  let box = $state<"switcher" | "palette" | "search" | "capture" | null>(null);
  // Whether Ctrl+Shift+Space works everywhere (null until the shell answers).
  let captureGlobal = $state<boolean | null>(null);
  let searchEl = $state<HTMLInputElement | null>(null);
  // Bumping this remounts the graph, which refits it to the canvas.
  let viewKey = $state(0);
  // Setup and account: opens on first run (no brain yet) and from the ribbon or the palette.
  let setupOpen = $state(false);
  const SETUP_SEEN = "hippocampus.setupSeen";
  // N.26: the first-run tour. It waits until the setup checklist is closed, and shows once.
  const TOUR_SEEN = "hippocampus.tourSeen";
  let tourOpen = $state(false);
  function closeTour(): void {
    tourOpen = false;
    try {
      localStorage.setItem(TOUR_SEEN, "1");
    } catch {
      /* storage blocked: the tour shows again next start */
    }
  }
  async function tourDemo(): Promise<void> {
    try {
      await invoke("sidecar_call", { method: "demo_open", params: {} });
      window.dispatchEvent(new CustomEvent("graph-changed"));
    } catch (cause) {
      report("Opening the demo vault", cause);
    }
    closeTour();
  }
  // The assistant tool allowlist: from the command palette.
  let toolsOpen = $state(false);
  let addOpen = $state(false);
  // The dashboards: from the top bar, the palette or Ctrl+D. The graph is the main dashboard; any other one
  // takes the space of the notes, graph and Control Room, the bottom bar goes and the agent cards move to a
  // column on the right. The graph and the terminals stay mounted underneath, so nothing restarts.
  let dashOpen = $state(false);
  function openDashboards(): void {
    crossFade(() => (dashOpen = true));
  }
  function closeDashboards(): void {
    crossFade(() => {
      dashOpen = false;
      viewKey++; // the graph was hidden, so refit it to its canvas
    });
  }
  // The settings: six tabs, from the ribbon or the command palette.
  let settingsOpen = $state(false);
  let settingsStart = $state<SettingsPage>("General");
  // Full screen layout from the top bar: only the terminal and the agent cards show.
  let terminalOnly = $state(false);
  // Focus mode: with an agent selected, everything but its terminal and card dims. Escape leaves.
  let focusOn = $state(false);
  $effect(() => {
    if (selection.id === null) focusOn = false;
  });

  // Ctrl on Linux and Windows, Cmd on macOS. Both shortcuts take over the browser default.
  // F11 toggles full screen, as in browsers. Needs the window fullscreen permissions in capabilities.
  async function toggleFullscreen(): Promise<void> {
    const win = getCurrentWindow();
    await win.setFullscreen(!(await win.isFullscreen()));
  }

  function onKey(e: KeyboardEvent): void {
    if (e.key === "Escape" && focusOn) {
      focusOn = false;
      return;
    }
    if (e.key === "F11" && !e.altKey && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      void toggleFullscreen();
      return;
    }
    if (
      (e.ctrlKey || e.metaKey) &&
      e.shiftKey &&
      !e.altKey &&
      e.code === "Space"
    ) {
      e.preventDefault();
      box = "capture";
      return;
    }
    if (
      (e.ctrlKey || e.metaKey) &&
      e.shiftKey &&
      !e.altKey &&
      e.key.toLowerCase() === "f"
    ) {
      e.preventDefault();
      box = "search";
      return;
    }
    if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey) return;
    if (e.key === "o") box = "switcher";
    else if (e.key === "p") box = "palette";
    else if (e.key === "f") void focusSearch();
    else if (e.key === "d") {
      // In a terminal Ctrl+D ends the input, so it is left to the terminal there.
      if ((e.target as HTMLElement | null)?.closest?.(".xterm")) return;
      if (dashOpen) closeDashboards();
      else openDashboards();
    } else if (e.key === ",") {
      settingsStart = "General";
      settingsOpen = true;
    } else return;
    e.preventDefault();
  }

  async function focusSearch(): Promise<void> {
    box = null;
    sidebarOpen = true;
    await tick();
    searchEl?.focus();
    searchEl?.select();
  }

  const commands: Item[] = [
    {
      id: "toggle-sidebar",
      label: "Toggle note list",
      run: () => (sidebarOpen = !sidebarOpen),
    },
    {
      id: "toggle-assistant",
      label: "Toggle assistant",
      run: () => (panelOpen = !panelOpen),
    },
    { id: "search", label: "Search notes", run: focusSearch },
    {
      id: "search-all",
      label: "Search everything (Ctrl+Shift+F)",
      run: () => (box = "search"),
    },
    {
      id: "fullscreen",
      label: "Toggle full screen (F11)",
      run: toggleFullscreen,
    },
    {
      id: "reset-graph",
      label: "Reset graph view",
      run: () => viewKey++,
    },
    {
      id: "account",
      label: "Setup and account",
      run: () => (setupOpen = true),
    },
    {
      id: "focus",
      label: "Focus on the selected agent (Escape leaves)",
      run: () => (focusOn = selection.id !== null),
    },
    {
      id: "tools",
      label: "Assistant tools",
      run: () => (toolsOpen = true),
    },
    {
      id: "work",
      label: "Dispatch, jobs and triggers",
      run: () => {
        settingsStart = "Work";
        settingsOpen = true;
      },
    },
    {
      id: "settings",
      label: "Settings",
      run: () => {
        settingsStart = "General";
        settingsOpen = true;
      },
    },
    { id: "add-agent", label: "Add an agent", run: () => (addOpen = true) },
    { id: "dashboards", label: "Dashboards", run: openDashboards },
    // One entry per right-panel tab, so every view opens from the keyboard.
    ...PANEL_TABS.map((id) => ({
      id: `tab-${id}`,
      label: `Show tab: ${id}`,
      run: () => {
        panelOpen = true;
        window.dispatchEvent(new CustomEvent("show-tab", { detail: id }));
      },
    })),
    ...(["dark", "light", "system"] as const).map((theme) => ({
      id: `theme-${theme}`,
      label: `Theme: ${theme}`,
      run: () => (prefs.theme = theme),
    })),
    {
      id: "quiet",
      label: "Quiet mode on or off",
      run: () => (prefs.quiet = !prefs.quiet),
    },
    // One entry per Settings page, so the palette jumps straight to it.
    ...SETTINGS_PAGES.map((entry) => ({
      id: `settings-${entry.id}`,
      label: `Settings: ${entry.id}`,
      run: () => {
        settingsStart = entry.id;
        settingsOpen = true;
      },
    })),
  ];

  const noteItems = $derived<Item[]>(
    (data?.nodes ?? []).map((node) => ({
      id: node.id,
      label: node.title,
      hint: node.id,
      run: () => (selectedId = node.id),
    })),
  );

  // Reloads when the backend reports a note change (and every 15 s as a safety net) so notes the agents add or change show up. The data is swapped only when
  // notes or links changed, so the graph layout does not reset on each poll.
  // The loading screen lifts after the first attempt, whether it worked or not.
  let booted = $state(false);

  async function load(): Promise<void> {
    try {
      const next = await invoke<GraphData>("sidecar_call", { method: "graph" });
      const changed =
        !data ||
        next.nodes.length !== data.nodes.length ||
        next.edges.length !== data.edges.length ||
        // Tags too: a colour change alters only the tags, and the colour is drawn from them.
        next.nodes.some(
          (node, i) =>
            node.id !== data?.nodes[i]?.id ||
            node.tags.join() !== data?.nodes[i]?.tags.join(),
        );
      if (changed) data = next;
      error = null;
    } catch (cause) {
      error = String(cause);
    } finally {
      booted = true;
    }
  }

  // The graph menu and sidebar fire this after a change, so it redraws at once rather than at the next poll.
  onMount(() => watchAlerts());
  // N.17: the shell brings the window up and sends this when Ctrl+Shift+Space is pressed anywhere.
  onMount(() => {
    let stop: (() => void) | undefined;
    listen("quick-capture", () => (box = "capture"))
      .then((un) => (stop = un))
      .catch(() => {});
    tauriInvoke<boolean>("capture_global")
      .then((taken) => (captureGlobal = taken))
      .catch(() => (captureGlobal = false));
    return () => stop?.();
  });
  // A card's note page (and other panels) ask for a note to open in the graph.
  onMount(() => {
    const open = (e: Event): void => {
      const path = (e as CustomEvent<string>).detail;
      if (typeof path === "string" && path) selectedId = path;
    };
    window.addEventListener("open-note", open);
    return () => window.removeEventListener("open-note", open);
  });
  onMount(() => {
    // 7.29: on the very first start, Setup and account opens by itself to show the setup checks. Once only.
    try {
      if (!localStorage.getItem(SETUP_SEEN)) {
        localStorage.setItem(SETUP_SEEN, "1");
        setupOpen = true;
      }
      if (!localStorage.getItem(TOUR_SEEN)) tourOpen = true;
    } catch {
      /* storage blocked: no first-run checklist, Setup still opens from its button */
    }
    // The first graph load (the vault) counts as start-up work; later polls do not.
    const doneVault = bootTask("Notes and graph");
    void load().finally(doneVault);
    const stopPoll = onChanged("notes", () => void load(), 15000);
    const onGraphChanged = () => void load();
    window.addEventListener("graph-changed", onGraphChanged);
    // TALK on a card needs the right panel on screen before its message box can take the cursor.
    const onTalk = () => (panelOpen = true);
    window.addEventListener("agent-talk", onTalk);
    // The graph reads its colours when it is created; a new theme needs a new graph.
    const onTheme = () => viewKey++;
    window.addEventListener("theme-changed", onTheme);
    // The spend meter in the status bar opens Settings on the page it names.
    const onOpenSettings = (event: Event) => {
      settingsStart = (event as CustomEvent<SettingsPage>).detail;
      settingsOpen = true;
    };
    window.addEventListener("open-settings", onOpenSettings);
    const onTour = () => (tourOpen = true);
    window.addEventListener("start-tour", onTour);
    // The browser's own right-click menu is off everywhere; the app's own menus still open from their handlers.
    const noNativeMenu = (e: MouseEvent) => e.preventDefault();
    window.addEventListener("contextmenu", noNativeMenu);
    return () => {
      window.removeEventListener("contextmenu", noNativeMenu);
      window.removeEventListener("theme-changed", onTheme);
      window.removeEventListener("open-settings", onOpenSettings);
      window.removeEventListener("start-tour", onTour);
      stopPoll();
      window.removeEventListener("graph-changed", onGraphChanged);
      window.removeEventListener("agent-talk", onTalk);
    };
  });
</script>

<svelte:window onkeydown={onKey} />

{#if box === "palette"}
  <CommandBox
    items={commands}
    placeholder="Type a command"
    label="Command palette"
    onclose={() => (box = null)}
  />
{:else if box === "search"}
  <SearchEverything
    onclose={() => (box = null)}
    onnote={(path) => (selectedId = path)}
    onagent={(id) => selectAgent(id)}
    ondashboards={openDashboards}
  />
{:else if box === "capture"}
  <QuickCapture onclose={() => (box = null)} global={captureGlobal} />
{:else if box === "switcher"}
  <CommandBox
    items={noteItems}
    placeholder="Open a note by name"
    label="Quick switcher"
    onclose={() => (box = null)}
  />
{/if}

{#if toolsOpen}
  <PanelBoundary name="Tools"
    >{#await ToolsDialog() then { default: Dialog }}<Dialog
        onclose={() => (toolsOpen = false)}
      />{/await}</PanelBoundary
  >
{/if}

{#if addOpen}
  <PanelBoundary name="Add agent"
    >{#await AddAgentDialog() then { default: Dialog }}<Dialog
        onclose={() => (addOpen = false)}
      />{/await}</PanelBoundary
  >
{/if}

{#if settingsOpen}
  <PanelBoundary name="Settings"
    >{#await SettingsDialog() then { default: Dialog }}<Dialog
        start={settingsStart}
        onclose={() => (settingsOpen = false)}
      />{/await}</PanelBoundary
  >
{/if}

<Dictation />

{#if tourOpen && !setupOpen}
  <Tour onclose={closeTour} ondemo={() => void tourDemo()} />
{/if}

{#if setupOpen}
  <AccountDialog
    onclose={() => (setupOpen = false)}
    onopened={() => {
      error = null;
      void load();
    }}
  />
{/if}

<LoadingScreen ready={booted && !boot.busy} />
<HealthBar
  backendDown={booted && error !== null && /sidecar|backend/i.test(error)}
/>
<Notices />

<div
  class="shell"
  bind:this={shell}
  class:no-sidebar={!sidebarOpen}
  class:no-panel={!panelOpen}
  class:terminal-only={terminalOnly}
  class:focus={focusOn}
  class:dash={dashOpen}
>
  <Ribbon
    bind:sidebarOpen
    bind:panelOpen
    onaccount={() => (setupOpen = true)}
    onsettings={() => {
      settingsStart = "General";
      settingsOpen = true;
    }}
  />
  {#if sidebarOpen && data && !terminalOnly}
    <PanelBoundary name="Notes" area="sidebar">
      <NoteSidebar
        {data}
        bind:query
        bind:tag
        bind:memory
        bind:selectedId
        bind:searchEl
      />
    </PanelBoundary>
  {/if}
  <PanelBoundary name="Graph" area="graph">
    <GraphRegion
      {data}
      {error}
      {query}
      {tag}
      {memory}
      {selectedId}
      {viewKey}
      fullscreen={terminalOnly}
      onfullscreen={() => (terminalOnly = !terminalOnly)}
      ondashboards={openDashboards}
      onadd={() => (addOpen = true)}
      onpalette={() => (box = "palette")}
      onlock={() => {
        settingsStart = "Dashboards";
        settingsOpen = true;
      }}
      onselect={(id) => (selectedId = id)}
    />
  </PanelBoundary>
  <PanelBoundary name="Control Room" area="panel">
    <RightPanel open={panelOpen || terminalOnly} />
  </PanelBoundary>
  {#if dashOpen}
    <PanelBoundary name="Dashboards" area="board"
      >{#await DashboardsView() then { default: View }}<View
          onclose={closeDashboards}
          onsettings={() => {
            settingsStart = "Dashboards";
            settingsOpen = true;
          }}
        />{/await}</PanelBoundary
    >
    <aside class="agent-rail md-theme" aria-label="Agent cards">
      <AgentBar vertical onadd={() => (addOpen = true)} />
    </aside>
  {/if}
  {#if sidebarOpen && data && !terminalOnly && !dashOpen}
    <div
      class="resize-handle left"
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize notes sidebar"
      onpointerdown={(e) => startResize("left", e)}
    ></div>
  {/if}
  {#if (panelOpen || terminalOnly) && !dashOpen}
    <div
      class="resize-handle right"
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize right panel"
      onpointerdown={(e) => startResize("right", e)}
    ></div>
  {/if}
  {#if !dashOpen}
    <StatusBar {data} onadd={() => (addOpen = true)} />
  {/if}
</div>

<style>
  .resize-handle {
    position: absolute;
    top: 0;
    bottom: var(--layout-status-bar-height);
    width: 6px;
    cursor: col-resize;
    z-index: 2;
  }
  .resize-handle.left {
    inset-inline-start: calc(
      var(--layout-ribbon-width) + var(--sidebar-col) - 3px
    );
  }
  .resize-handle.right {
    inset-inline-end: calc(var(--panel-col) - 3px);
  }
  .shell {
    position: relative;
    --sidebar-col: var(--layout-sidebar-width);
    --panel-col: 500px; /* the right panel's default width */
    --layout-status-bar-height: 136px;
    display: grid;
    grid-template-columns:
      var(--layout-ribbon-width) var(--sidebar-col) minmax(0, 1fr)
      var(--panel-col);
    grid-template-rows: minmax(0, 1fr) var(--layout-status-bar-height);
    grid-template-areas:
      "rail sidebar graph panel"
      "status status status status";
    height: 100%;
    overflow: hidden;
  }

  /* Narrow windows (960px wide) keep the graph readable: the panels yield width first. */
  @media (max-width: 1100px) {
    .shell {
      --sidebar-col: 200px;
      --panel-col: min(400px, 34vw);
    }
  }

  /* Tablets and phones: the rail grows to a 44px touch target. */
  @media (max-width: 1100px) {
    .shell {
      --layout-ribbon-width: 60px;
    }
  }

  /* Phones and portrait tablets: the graph takes the screen, and the note list and assistant
     open over it as drawers. */
  @media (max-width: 900px) {
    .shell {
      grid-template-columns: var(--layout-ribbon-width) minmax(0, 1fr);
      grid-template-areas:
        "rail graph"
        "status status";
    }

    .shell > :global(.sidebar),
    .shell > :global(.right-panel) {
      position: fixed;
      top: 0;
      bottom: var(--layout-status-bar-height);
      inset-inline-start: var(--layout-ribbon-width);
      z-index: 5;
      grid-area: auto;
      max-width: calc(100vw - var(--layout-ribbon-width));
      box-shadow: var(--layout-drawer-shadow);
    }

    .shell > :global(.sidebar) {
      width: min(
        var(--layout-sidebar-width),
        100vw - var(--layout-ribbon-width)
      );
    }

    .shell > :global(.right-panel) {
      inset-inline-end: 0;
      width: auto;
    }
  }

  .shell.no-sidebar {
    --sidebar-col: 0px;
  }

  .shell.no-panel {
    --panel-col: 0px;
  }

  /* Full screen layout: the graph column shrinks to its top bar, the terminal takes the rest. */
  /* Focus mode: the notes and the graph step back; the right panel and the agent cards stay. */
  .shell > :global(.sidebar),
  .shell > :global(.graph),
  .shell > :global(.right-panel) {
    transition: opacity var(--duration-base) var(--ease-standard);
  }

  .shell.focus > :global(.sidebar),
  .shell.focus > :global(.graph) {
    opacity: 0.3;
  }

  .shell.focus :global(.chip:not(.selected)) {
    opacity: 0.4;
  }

  /* A dashboard other than the graph: the rail on the far left, the agent cards in a column beside the
     dashboard, and the top bar kept at the top. The notes, graph and Control Room stay mounted but
     hidden, so terminals keep running; the bottom bar is not drawn and there is no right sidebar. */
  .shell.dash,
  .shell.dash.terminal-only {
    grid-template-columns:
      var(--layout-ribbon-width) var(--agent-rail-col)
      minmax(0, 1fr);
    grid-template-rows: auto minmax(0, 1fr);
    grid-template-areas:
      "rail top top"
      "rail agents board";
    --agent-rail-col: 344px; /* one agent card (320px) and the rail padding */
  }

  .shell.dash > :global(.sidebar),
  .shell.dash > :global(.right-panel) {
    display: none;
  }

  /* A hidden region that failed must not take a column or row of its own on the dashboards page. */
  .shell.dash > :global(.failed:not([data-area="board"])) {
    display: none;
  }

  /* The graph region's box is dropped, so its top bar joins the shell's grid; everything else in it is hidden. */
  .shell.dash > :global(.graph) {
    display: contents;
  }

  .shell.dash > :global(.graph) > :global(*:not(.topbar)) {
    display: none;
  }

  .shell.dash > :global(.graph) > :global(.topbar) {
    grid-area: top;
  }

  @media (max-width: 900px) {
    .shell.dash,
    .shell.dash.terminal-only {
      grid-template-columns: var(--layout-ribbon-width) minmax(0, 1fr);
      grid-template-areas:
        "rail top"
        "rail board";
    }

    .shell.dash > .agent-rail {
      display: none;
    }
  }

  @media (max-width: 600px) {
    .shell {
      --layout-status-bar-height: 200px;
    }
  }

  .agent-rail {
    grid-area: agents;
    min-height: 0;
    padding: var(--space-3);
    background: var(--color-bg-1);
    border-right: 1px solid var(--color-border);
    overflow-y: auto;
  }

  .shell.terminal-only {
    grid-template-columns: var(--layout-ribbon-width) auto minmax(0, 1fr);
    grid-template-areas:
      "rail graph panel"
      "status status status";
  }

  /* The graph's status notice spans the whole graph area, which includes the note drawer beside it;
     let clicks and wheel reach the drawer. shortcut: fix the notice rule in ui/graph/BrainGraph.svelte. */
  :global(.brain > .notice) {
    pointer-events: none;
  }
</style>
