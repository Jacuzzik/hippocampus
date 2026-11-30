// 7.27: the dictation hotkey, as the user wrote it in Settings > Dictation (for example "Ctrl+Alt+Space").
// The system-wide key is registered by the shell (it sends dictation-toggle); this file keeps the saved text
// for the on-screen hints and the window's copy of it.
export const DEFAULT_DICTATION_HOTKEY = "Ctrl+Alt+Space";
const KEY = "hippocampus.dictationHotkey";

export function savedDictationHotkey(): string {
  return localStorage.getItem(KEY) || DEFAULT_DICTATION_HOTKEY;
}

export function saveDictationHotkey(accel: string): void {
  localStorage.setItem(KEY, accel);
}
