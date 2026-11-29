// Agents the user created in the add-agent form. The sidecar keeps them in data/storage/agents.json;
// localStorage mirrors the list and is what loads when the sidecar cannot answer.
import { report } from "../notices.svelte.ts";
import { invoke } from "@tauri-apps/api/core";
import { SvelteSet } from "svelte/reactivity";
import type { AgentDraft } from "../settings/model";

// The note is private to the user: it is shown only in the card's menu dialog.
// pinned: note paths whose text goes into the agent's briefing at every start (core/pins.py).
export type SavedAgent = AgentDraft & {
  id: string;
  note?: string;
  pinned?: string[];
  /** Set while the agent works in its own git worktree (7.06): its own folder before, and its branch. */
  worktree_of?: string;
  branch?: string;
};

const KEY = "hippocampus.addedAgents";

function readLocal(): SavedAgent[] {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "[]");
  } catch (cause) {
    report("Could not read the saved agents", cause);
    return [];
  }
}

function writeLocal(list: SavedAgent[]): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(list));
  } catch (cause) {
    report("Could not save the agents", cause);
  }
}

// Sends the whole list to the sidecar. The local copy is written first, so a failed call loses nothing.
async function persist(list: SavedAgent[]): Promise<void> {
  writeLocal(list);
  try {
    await invoke("sidecar_call", {
      method: "save_agents",
      params: { agents: list },
    });
  } catch (cause) {
    report("Could not save the agents to the backend", cause);
  }
}

export const addedAgents = $state<{ list: SavedAgent[] }>({
  list: readLocal(),
});

// Archived agent ids: hidden from the bottom bar, kept on this machine only.
const ARCHIVE_KEY = "hippocampus.archivedAgents";

function readArchived(): string[] {
  try {
    return JSON.parse(localStorage.getItem(ARCHIVE_KEY) ?? "[]");
  } catch (cause) {
    report("Could not read the archived agents", cause);
    return [];
  }
}

export const archived = $state<{ ids: string[] }>({ ids: readArchived() });

export function setArchived(id: string, on: boolean): void {
  archived.ids = on
    ? [...archived.ids.filter((x) => x !== id), id]
    : archived.ids.filter((x) => x !== id);
  try {
    localStorage.setItem(ARCHIVE_KEY, JSON.stringify(archived.ids));
  } catch (cause) {
    report("Could not save the archived agents", cause);
  }
  // The sidecar keeps the archived ids too, so Agent Lists can show them as archived.
  invoke("sidecar_call", {
    method: "save_agents",
    params: { agents: addedAgents.list, archived: archived.ids },
  }).catch((cause) => report("Could not sync the archived agents", cause));
}

import { bootTask } from "./bootTasks.svelte.ts";

// Set once the user changes the list, so a slow load never overwrites a newer agent.
let changed = false;

async function load(): Promise<void> {
  try {
    const { agents } = await invoke<{ agents: SavedAgent[] }>("sidecar_call", {
      method: "agents",
    });
    if (changed) return;
    if (agents.length === 0 && addedAgents.list.length > 0) {
      await persist(addedAgents.list); // first run with the sidecar: move the local list over
      return;
    }
    addedAgents.list = agents;
    writeLocal(agents);
  } catch (cause) {
    report(
      "Could not load the agents; the copy saved in this window is used",
      cause,
    );
  }
}
// The agent list is start-up work too: the loading screen waits for it, so every terminal can start.
const doneAgents = bootTask("Agent list");
void load().finally(doneAgents);

/** A readable, unique id: the agent's name and a 4-digit number, e.g. "Brooke#9716". Its notes are "<id>-PriorityNotes". */
function newAgentId(name: string, taken: Set<string>): string {
  const base = name.trim() || "Agent";
  for (;;) {
    const id = `${base}#${1000 + Math.floor(Math.random() * 9000)}`;
    if (!taken.has(id)) return id;
  }
}

export function addAgent(draft: AgentDraft): SavedAgent {
  const taken = new SvelteSet(addedAgents.list.map((a) => a.id));
  const agent = { ...draft, id: newAgentId(draft.name, taken) };
  setAddedAgents([...addedAgents.list, agent]);
  // Each agent gets its own Claude Code session at setup; the sidecar keeps it across restarts.
  // The sidecar creates the folder and returns its full path; the agent is saved with that path.
  invoke<{ session: string; folder: string | null }>("sidecar_call", {
    method: "agent_session",
    params: { agent: agent.id, folder: agent.folder },
  }).then(
    async (result) => {
      if (result.folder && result.folder !== agent.folder)
        setAddedAgents(
          addedAgents.list.map((a) =>
            a.id === agent.id ? { ...a, folder: result.folder ?? a.folder } : a,
          ),
        );
      // "Own git worktree" in the add dialog: the sidecar reads the agent from the list saved above.
      if (agent.isolation) await moveToWorktree(agent.id);
    },
    (cause) => report("Could not create the agent's session or folder", cause),
  );
  return agent;
}

async function moveToWorktree(id: string): Promise<void> {
  try {
    const answer = await invoke<{ agent: SavedAgent }>("sidecar_call", {
      method: "agent_worktree",
      params: { agent: id, on: true },
    });
    const next = answer.agent;
    setAddedAgents(
      addedAgents.list.map((a) =>
        a.id === id
          ? {
              ...a,
              folder: next.folder,
              worktree_of: next.worktree_of,
              branch: next.branch,
            }
          : a,
      ),
    );
  } catch (cause) {
    report("Could not move the agent into its own worktree", cause);
  }
}

export function setAddedAgents(list: SavedAgent[]): void {
  changed = true;
  addedAgents.list = list;
  void persist(list);
}

// The card the user clicked; its panel shows in the right panel. Null when none is selected.
export const selection = $state<{ id: string | null }>({ id: null });

export function selectAgent(id: string | null): void {
  selection.id = id;
}

// The rename or note dialog, opened from the card menu or the agent panel. Its markup lives in AgentBar.
export const agentEdit = $state<{
  current: { id: string; mode: "rename" | "note"; value: string } | null;
}>({ current: null });

export function startEdit(id: string, mode: "rename" | "note"): void {
  const agent = addedAgents.list.find((a) => a.id === id);
  if (!agent) return;
  agentEdit.current = {
    id,
    mode,
    value: mode === "rename" ? agent.name : (agent.note ?? ""),
  };
}

export function saveEdit(): void {
  const edit = agentEdit.current;
  if (!edit) return;
  const { id, mode, value } = edit;
  setAddedAgents(
    addedAgents.list.map((a) =>
      a.id !== id
        ? a
        : mode === "rename"
          ? { ...a, name: value.trim() || a.name }
          : { ...a, note: value },
    ),
  );
  agentEdit.current = null;
}

/** Pins a note to an agent, or unpins it. Takes effect at the agent's next start. */
export function togglePin(id: string, path: string): void {
  setAddedAgents(
    addedAgents.list.map((a) => {
      if (a.id !== id) return a;
      const pinned = a.pinned ?? [];
      return {
        ...a,
        pinned: pinned.includes(path)
          ? pinned.filter((p) => p !== path)
          : [...pinned, path],
      };
    }),
  );
}

export function archiveAgent(id: string): void {
  setArchived(id, true);
  if (selection.id === id) selection.id = null;
}

export function removeAgent(id: string): void {
  setAddedAgents(addedAgents.list.filter((a) => a.id !== id));
  if (selection.id === id) selection.id = null;
}
