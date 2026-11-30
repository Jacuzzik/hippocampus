# Hippocampus

Hippocampus is a desktop app for your notes. Your notes are Markdown files in a folder on your computer (a "vault"). The app shows how the notes link together in a graph, lets you search them, and runs the AI tools you choose to use: a chat assistant, and terminals for coding agents such as Claude Code and Codex. Each action that changes a file or sends a message asks you first.

- **Local first.** Notes stay on your computer. The only network calls go to the model providers and services you set up yourself.
- **Open source.** MIT licence. See [LICENSE](LICENSE).
- **Platforms.** Linux first, then Windows, then macOS. The app is developed on Arch Linux under Wayland.
- **Themes.** Dark, Light or System, set in Settings, Appearance.

Demo: the dashboards, shown in the built app.

![Hippocampus dashboards](docs/demo.gif)

## What it does

- **Notes.** Graph of linked notes, search (`Ctrl+F`), a note list with tags, and a link doctor that lists broken links and notes with no links (read only).
- **Assistant.** A chat that can search and read your notes. Creating or changing a note needs your approval. Stop (or Escape) halts pending tool calls within one second.
- **Agents.** Add agents that each run a real command-line tool (Claude Code, Codex, Gemini CLI, Ollama, OpenCode, or your own command) in a terminal panel. An agent can use its own git worktree. Autonomy has three levels: ask first, edit freely (the default), or act without asking.
- **Fleet.** The monitor shows each agent's status, its boss (the lead agent it reports to), whether its tool is running, and its context use. The same data is written to `fleet.json` for outside tools.
- **Budgets and the circuit breaker.** Token caps per agent for 5 hours, a day, a week and a month. The circuit breaker steps from steer to constrain to stop as an agent uses more tokens. Warn and stop token marks are set in Settings, Budgets (defaults 10 million and 20 million a month).
- **Providers.** Chat uses your Claude Code login first, then a saved Claude key. OpenAI, Gemini and OpenRouter use the keys you save. Ollama runs local models. LM Studio and vLLM addresses can be set in Settings and only point at this computer.
- **Slack.** Connects over Socket Mode, so the app opens no port. Mentions and direct messages go to an agent, and its answer is posted in the thread.
- **Share links.** Share one note for 1 hour, 1 day or 7 days, with an optional password. The note is uploaded only when you are signed in. With a password, the note is encrypted on your computer first.
- **Code editor.** Edits an agent's folder, or the vault's files.
- **Scheduled jobs and webhooks.** Jobs of known kinds can be added from the Work tab and start switched off. Each saved webhook has a Test button.
- **Telemetry.** Off by default. When on, it writes a local file only. Nothing is sent anywhere.
- **Still planned.** Some features are shown in Settings, Planned and are not built yet, for example teams, MCP servers, a system-wide dictation hotkey and more languages. See [docs/PHASE.md](docs/PHASE.md) for the full list and [docs/PHASE-progress.md](docs/PHASE-progress.md) for what each batch closed.

## Install

Every platform needs [Rust](https://rustup.rs/), [uv](https://docs.astral.sh/uv/) and Node 24 or newer.

### Linux

Arch Linux:

```bash
sudo pacman -S --needed webkit2gtk-4.1 base-devel curl wget file openssl \
  appmenu-gtk-module libappindicator-gtk3 librsvg
```

Debian or Ubuntu (the packages CI installs, plus the build tools Tauri needs):

```bash
sudo apt update
sudo apt install build-essential curl wget file libxdo-dev libssl-dev \
  libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev
```

Other distributions: follow the [Tauri prerequisites for Linux](https://v2.tauri.app/start/prerequisites/#linux).

Saved API keys go in the Secret Service (GNOME Keyring or KWallet). Start one before you save a key. Without one, keys cannot be saved.

### macOS

```bash
xcode-select --install
```

The full Xcode app is not needed. Keys go to the macOS Keychain, which needs no setup.

### Windows

- Install the [Microsoft C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) with the "Desktop development with C++" workload.
- Install Microsoft Edge WebView2. Windows 10 (1803 or later) and Windows 11 usually have it.
- Install Rust with [rustup](https://rustup.rs/), using the default MSVC toolchain.
- If you build an MSI installer, turn on the VBSCRIPT optional feature.

Keys go to the Windows Credential Manager. The commands below also work in PowerShell.

## First run

Set up the Python side and run its tests:

```bash
uv sync --locked
uv run pytest
```

Start the app from `app/`:

```bash
cd app
npm ci
npm run tauri dev
```

`npm run tauri dev` starts Vite (the window's web server, always on port 1420) and the Tauri shell, which opens the window and starts the Python backend. If port 1420 is taken, Vite stops with "Port 1420 is already in use". Free the port and start again. The first run compiles the Rust shell, which takes a few minutes.

The app opens the vault named in `config/settings.toml` (`data/brains/Hippocampus` by default). The first run creates it with a starter note.

Linux under Wayland: on some Intel GPUs the window stays blank or white. If so, start with `WEBKIT_DISABLE_DMABUF_RENDERER=1 npm run tauri dev`. The app does not set this for you.

## Owner setup

These steps need accounts or programs that the app does not install for you.

1. **Supabase (accounts, teams, share links).** Apply the SQL files in `supabase/migrations/` to your project, in date order: `20261118_account_features.sql`, `20261124_teams.sql`, `20261130_shared_notes_bucket.sql`. The app does not apply them. Share links need the `shared-notes` bucket from the last file.
2. **whisper.cpp (voice dictation).** Install `whisper-cli` or `whisper-cpp` and a ggml model file. The app looks in `~/.local/share/whisper.cpp/models`, `~/whisper.cpp/models` and `~/.cache/whisper.cpp`. `faster-whisper` also works, with a model already in the Hugging Face cache.
3. **Slack.** Create a Slack app with Socket Mode turned on. Save its app-level token (starts with `xapp-`) and its bot token (starts with `xoxb-`) in Settings, Connectors, Slack. Use Test, then Enable. Changing either token switches Slack off again. Settings shows the same steps with links.
4. **Claude.** Either sign in with Claude Code, or save a Claude API key in Settings, Models and keys.
5. **Ollama (optional).** Install Ollama for local chat. The default model is `qwen2.5:1.5b` (set in `config/settings.toml`). For search by meaning, also pull an embedding model, for example `ollama pull nomic-embed-text`. Without an embedding model, search uses plain text matching and shows a one-line notice.

## What the app font does not reach

The whole window uses one font from `design/tokens.json`, and a test fails the build if a screen uses another. Three things belong to the operating system, so the app cannot style them: the window title bar, the tray icon and its menu, and native dialogs such as the folder picker. They follow your system theme and font.

## Settings

Settings can be changed in the app or by editing `config/settings.toml` by hand. Both read and write the same values. Changes apply at once and are logged. The file holds no secrets: keys go to the keychain.

## Run the tests

Python (unit and backend tests):

```bash
uv run ruff check . && uv run ruff format --check . && uv run pytest
uv run pytest -m slow    # the 2,000-note timing check, optional
```

App (TypeScript, Svelte and the UI unit tests):

```bash
cd app
npm run format:check && npm run lint && npm run check && npm test && npm run build
```

`npm test` needs Node 24 or newer.

Browser tests (Playwright). They run the UI in Chromium with the Tauri bridge mocked, so they need no Rust build and no Python backend:

```bash
cd app
npx playwright install chromium   # once
npm run e2e
```

## Index a vault

The backend can index a folder of Markdown notes (links, `#tags` and frontmatter `tags:`) into a SQLite file under `data/storage/index/`. The index is a cache: delete it at any time and it is rebuilt. It needs SQLite 3.35.0 or newer.

```bash
uv run python tests/fixtures/make_sample_vault.py data/brains/sample
uv run python -m core index data/brains/sample
uv run python -m core watch data/brains/sample    # keeps the index current; Ctrl+C stops
```

Both commands take `--storage DIR` to keep the index somewhere other than `data/storage/`.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) first. Every commit must be signed off (`git commit -s`) under the Developer Certificate of Origin.

## License

MIT. See [LICENSE](LICENSE). The name and logo are covered by [TRADEMARKS.md](TRADEMARKS.md).
