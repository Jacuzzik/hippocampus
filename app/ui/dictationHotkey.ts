// 7.27: the dictation hotkey, as the user wrote it in Settings > Dictation (for example "Ctrl+Alt+Space").
// The system-wide key is registered by the shell; this file keeps the saved text and checks key presses
// inside the window, for when the desktop does not let the shell take the key.
export const DEFAULT_DICTATION_HOTKEY = "Ctrl+Alt+Space";
const KEY = "hippocampus.dictationHotkey";

export function savedDictationHotkey(): string {
  return localStorage.getItem(KEY) || DEFAULT_DICTATION_HOTKEY;
}

export function saveDictationHotkey(accel: string): void {
  localStorage.setItem(KEY, accel);
}

// Turns the last part of a combination into the KeyboardEvent.code it names ("d" to "KeyD", "space" to "Space").
function codeFor(key: string): string {
  if (/^[a-z]$/.test(key)) return `Key${key.toUpperCase()}`;
  if (/^[0-9]$/.test(key)) return `Digit${key}`;
  return key.charAt(0).toUpperCase() + key.slice(1);
}

export function matchesHotkey(accel: string, event: KeyboardEvent): boolean {
  const parts = accel.split("+").map((part) => part.trim().toLowerCase());
  const key = parts.pop() ?? "";
  const has = (...names: string[]): boolean => names.some((name) => parts.includes(name));
  return (
    event.ctrlKey === has("ctrl", "control") &&
    event.altKey === has("alt", "option") &&
    event.shiftKey === has("shift") &&
    event.metaKey === has("super", "cmd", "meta", "win") &&
    event.code === codeFor(key)
  );
}
