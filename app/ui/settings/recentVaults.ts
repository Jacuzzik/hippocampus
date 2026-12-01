// 7.07: the vaults this app has opened, newest first, so Settings can switch back without retyping a path.
// Kept in localStorage on this computer only; a folder is never sent anywhere.
const KEY = "hippocampus.recentVaults";
const MAX = 8;

export function recentVaults(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(value)
      ? value
          .filter((item): item is string => typeof item === "string")
          .slice(0, MAX)
      : [];
  } catch (cause) {
    console.warn("Recent vaults could not be read; starting empty", cause);
    return [];
  }
}

// Puts the folder first and returns the new list.
export function rememberVault(folder: string): string[] {
  const next = [
    folder,
    ...recentVaults().filter((item) => item !== folder),
  ].slice(0, MAX);
  localStorage.setItem(KEY, JSON.stringify(next));
  return next;
}
