import { tick } from "svelte";

/** True when motion is off: the Motion setting, quiet mode, or the computer's reduced-motion choice. */
export function still(): boolean {
  const motion = document.documentElement.dataset.motion;
  return (
    motion === "off" ||
    (motion !== "on" &&
      typeof matchMedia === "function" &&
      matchMedia("(prefers-reduced-motion: reduce)").matches)
  );
}

/** L.27: runs a change of view as a short cross-fade of the old picture into the new one.
    With motion off or reduced, or in a web view without view transitions, the change happens at once. */
export function crossFade(change: () => void): void {
  if (still() || !document.startViewTransition) {
    change();
    return;
  }
  document.startViewTransition(async () => {
    change();
    await tick();
  });
}
