# Security review (plan item 14.13), 2026-12-05

Scope: `core/`, `ai/`, `tools/`, `app/` (Svelte and Tauri), `supabase/`, `website/` share and account pages.
Method: reading the code, a pattern search of the git history for keys, `pip-audit`, `npm audit`, tests.
Not done: no live Supabase project, Slack workspace or phone was used; the sandbox fix was checked on its
command line only (bubblewrap cannot start where the review ran); `cargo audit` is not installed here, so
Rust crates were not checked. This is one reviewer's pass, not a second-person sign-off.

## High: fixed in this review

Each has a test in `tests/core/test_security_review.py` that fails on the old code.

| # | Finding | Where | Fix made |
|---|---|---|---|
| H1 | "Approve for this folder" on a shell command could cover a second command: `npm test & rm -rf x`, `<(...)` and a carriage return were not seen as chaining. | `core/approvals.py:111` | Any `&`, `\|`, `<(` or `\r` now asks again. |
| H2 | An agent could run code outside its sandbox: it writes a hook or `core.fsmonitor` into its own repository, then the app runs git there (the commit queue does this by itself). | `core/commit_queue.py:30`, `core/code_editor.py:166`, `core/session_agents.py:395`, `core/worktrees.py:23`, `core/github_repos.py:71` | New `core/safe_git.py`: hooks, fsmonitor and signing off; a repository whose own config sets a filter is refused. |
| H3 | The sandbox left the desktop session's sockets reachable. Through the message bus an agent could read the keychain (all API keys and tokens) or start a program outside the sandbox. | `core/sandbox.py:104` | `/run/user/<uid>` is now empty inside the sandbox. |
| H4 | Stop (kill switch) or a timeout left the chat's Claude program running, still able to edit and delete notes. | `ai/providers/claude_cli.py:105` | The program is killed. |

Behaviour changes to know about:

- Git hooks no longer run for commits made from inside the app (commit queue and code editor).
- A repository that uses `git lfs install --local` (or any repository-level filter) is now refused by these screens.
- Sandboxed agents can no longer use the keychain, notifications, the clipboard or the SSH agent.

Left open in H2: git submodules' own configs are not checked.

## High: fixed

| # | Finding | Where | Suggested fix |
|---|---|---|---|
| H5 | The main chat on Claude Code edits, moves, deletes and exports notes with **no confirm card**, and the tool server does not check the kill switch. Breaks AGENTS.md rules 2 and 4 and the Write and Act tiers. Text in a note could steer it. | `ai/providers/claude_cli.py`, `tools/vault_mcp.py` | **Fixed in `1770a7038cd083b8f776ff5c4c171311476a8c88`.** Note-changing calls use the existing approvals queue, show the tool preview, and stop before running if denied, timed out or stopped. Test: `test_vault_mutations_wait_for_an_approval_and_stop_cancels_them`. |
| H6 | The sandbox keeps the whole home folder writable. An agent can add to `~/.bashrc`, `~/.profile`, `~/.config/autostart`, `~/.config/systemd/user` or `~/.gitconfig`, which later runs outside the sandbox. | `core/sandbox.py` | **Fixed in `311f0d2a8f8292b1a524ac4e3fe0ec8cd5110e4e`.** Home is read-only; explicit work and app-data binds remain writable, and startup and user-systemd paths are rebound read-only. Tests: `test_sandbox_home_is_read_only_except_explicit_work_and_protected_paths` and `tests/core/test_sandbox.py`. |
| H7 | Slack: anyone who can message or mention the bot sends a "request" to an agent. There is no list of allowed people or channels. With an agent on full autonomy this is remote command execution by any workspace member. | `core/slack_socket.py`, Settings > Slack | **Fixed in `1964c773d21acd9f9fd38dde4482946ee65eff3e`.** Only configured Slack user IDs are forwarded. The setting defaults to an empty list, which refuses all requests until IDs are added. Tests: `test_unknown_slack_users_are_refused_by_default` and `test_slack_allowlist_defaults_closed_and_round_trips`. |

Behaviour changes: every main-chat note mutation now waits for an approval card, including creates and edits, because the existing tools replace whole notes and the approval model has no smaller safe edit operation. Reads stay direct. Slack requests from every user are refused until the owner adds allowed user IDs in Settings > Slack; Slack token validation does not reveal the workspace member who installed the app.

## Medium

| # | Finding | Where | Suggested fix | Status |
|---|---|---|---|---|
| M1 | Wrong-password limit on share links can be beaten by many calls at once: the count is read without a lock. | `supabase/migrations/20261118_account_features.sql:81` | `select * into hit ... for update`, in a new migration. | **Fixed in `3a619cc`.** `open_share` reads the row `for update`. In the new migration, not yet applied. |
| M2 | Anyone holding a share link can lock it for good with 10 wrong passwords. | same file, line 83 | Lock for a time (store `locked_until`) instead of for good. | **Fixed in `3a619cc`.** 10 wrong passwords lock the link for 15 minutes (`locked_until`). In the new migration, not yet applied. |
| M3 | Teams: no way to remove a member or change the join code, and joining has no rate limit. A leaked code gives lasting access. | `supabase/migrations/20261124_teams.sql:9,66` | Add owner-only `remove_member` and `rotate_join_code` functions; rate limit `join_team`. | **Fixed in `3a619cc`.** Owner-only `remove_member` and `rotate_join_code` with buttons in Settings, Teams; 10 join tries an hour for each account. Not yet applied. |
| M4 | Teams: any member can overwrite or delete any shared item, including agent definitions that others then load. | same file, line 47 | Delete only by author or owner; show who changed an item before it is loaded. | **Fixed in `3a619cc`.** Delete only by the item's creator or the team owner; the database stamps who changed it and the Teams screen shows it. Any member can still overwrite. Not yet applied. |
| M5 | The sandbox hides only five private folders. `~/.local/share/keyrings`, `~/.netrc`, `~/.git-credentials`, `~/.docker`, `~/.kube`, `~/.config/gcloud` and browser profiles are readable, and the network is open. | `core/sandbox.py:24` | Add them (files need `--ro-bind /dev/null`). | **Fixed in `3a619cc`.** The listed folders, common browser profiles, `.netrc` and the git credential files are hidden. |
| M6 | A folder rule keys on the first word only. Approving one `bash`, `sh`, `env`, `python`, `npx` or `find` command allows any later one. | `core/approvals.py:94` | Do not offer "for this folder" for interpreters, or match the first two words. | **Fixed in `3a619cc`.** No folder approval for interpreters, shells or commands that start with `VAR=`; older saved rules no longer cover them. |
| M7 | Share encryption cost is low for a file that can be guessed offline (scrypt n=2^14, password from 8 characters). Without a password the link alone reads the note. | `core/share.py:27,34` | Raise n to 2^17 with a new file header; say plainly in the dialog that a link without a password is open to anyone holding it. | **Fixed in `3a619cc`.** New files use n=2^17 (`HNOTE2`), old ones still open; the share dialog says an unprotected link is open to anyone who has it. |
| M8 | The window can call every backend method, and some "approvals" are only a flag the window sends. A script injected into the window would have full control. Today the content security policy blocks outside scripts and notes are never rendered as HTML. | `app/src-tauri/src/sidecar.rs:506`, `core/__main__.py:538` | Keep the policy strict; never add `{@html}`; move confirmation of installs to a native dialog. | Open by decision. A test in `3a619cc` fails if `{@html}` appears in `app/ui`. |
| M9 | Default tool servers are downloaded and run by `npx` and `uvx`. Top versions are pinned, their dependencies are not. | `core/mcp_config.py:99` | Ship them locked, or ask before the first run. | **Fixed in `3a619cc`.** `npx --before` and `uvx --exclude-newer` fix dependencies to what existed on 2026-10-14. A date lock, not a hash lock. |

Each fix has a test in `tests/core/test_security_medium.py`. The migration `supabase/migrations/20261205_security_fixes.sql` was run twice and exercised on PGlite (Postgres built for WebAssembly), **not** on the live project: until it is applied, M1 to M4 are open there, and the new Remove and New code buttons fail.

## Low

| # | Finding | Where | Suggested fix |
|---|---|---|---|
| L1 | Key masking in logs misses Slack app tokens (`xapp-`) and Supabase tokens that appear without "Bearer". | `core/app_log.py:20` | Add `xapp-` and a `eyJ...` pattern. |
| L2 | Phone picture stream allows any web origin; a random token in the address guards it. | `core/phone_view.py:199` | Allow only the app's own origins. |
| L3 | `delete-account` allows any web origin. It needs the user's own token, so the risk is small. | `supabase/functions/delete-account/index.ts:8` | Limit to the website's domain once it has one. |
| L4 | No limit on how many 5 MB files one account may store. | `supabase/migrations/20261130_shared_notes_bucket.sql:5` | Add a per-user count or size check. |
| L5 | CI actions are pinned to tags, not commit ids, and the dependency audit never fails the run. | `.github/workflows/release.yml:33`, `ci.yml:117` | Pin by commit id; fail on high advisories in shipped packages. |

## Checked, nothing found

- **Secrets:** a pattern search of all history found only made-up test tokens. API keys and Slack tokens are kept in the system keychain.
- **Network listeners:** the app and window talk over stdin and stdout. Two short-lived listeners on 127.0.0.1 exist: the sign-in return address (protected by PKCE, one use, times out) and the phone picture stream (random token). AGENTS.md rule 5 says "no listener", so it should name these two.
- **Tauri:** capabilities are narrow (core defaults, fullscreen, folder picker). No shell or file-system plugin.
- **Supabase row level security:** on for `sync_items`, `usage_days`, `shares`, `teams`, `team_members`, `team_items`; `security definer` functions set `search_path`. Storage rules keep each user in their own folder. Read, not run against a database.
- **Website share page:** note text is set as text, never as HTML.
- **Paths:** note, document, code editor, plugin zip, skill and note-history paths are kept inside their folders.

## Dependencies

| Check | Result |
|---|---|
| `pip-audit` on the locked Python packages | No known vulnerabilities |
| `npm audit --omit=dev` (shipped) | 0 vulnerabilities |
| `npm audit` (with build tools) | 13: 10 critical, 3 moderate, from `cross-spawn` (Windows command injection) and `minimatch`, in lint tooling only. Update when a fixed version is out |
| Rust crates | Not checked here; CI job `audit` runs `cargo audit` |

## Before an account release

- [ ] A second person reviews this and the account threat model (token theft, phishing, sync uploading private data).
- [x] H5 to H7 decided and fixed above.
- [ ] `20261205_security_fixes.sql` applied (M1 to M4, fixed in `3a619cc`).
- [ ] Tests: expired token, offline start, sign-out wipes the token, sync upload contains no note text and no key.
- [ ] Rate limits confirmed at the provider; the four migrations run on a staging project.
