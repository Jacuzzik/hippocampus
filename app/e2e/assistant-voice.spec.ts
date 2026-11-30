import { expect, test } from "@playwright/test";
import { mockSidecar } from "./tauri-mock";

// The assistant's Voice button uses the same dictation as the dictation hotkey (Ctrl+Alt+Space). With no speech-to-text
// program installed (the mock's default), it says what is missing instead of recording.
test("the assistant's Voice button says what is missing when dictation is not set up", async ({
  page,
}) => {
  await mockSidecar(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Voice", exact: true }).click();
  const notice = page.locator("aside.assistant p.notice");
  await expect(notice).toContainText("Voice input is not set up yet");
  await expect(notice).toContainText("a speech-to-text program");
});
