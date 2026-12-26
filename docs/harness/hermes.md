# pstack in Hermes Agent

pstack skills use Cursor names. In [Hermes Agent](https://github.com/NousResearch/hermes-agent), read this file once per session, then map each Cursor name in a skill with the tables below. `<pstack>` means the folder that holds `skills/` and `docs/`. If a Cursor field has no row, drop it and say so. Never pass a field or value the tool schema rejects.

Add the owner-stack clone’s `skills/` directory to `skills.external_dirs` in `config.yaml` to use the complete set.

Hermes ignores `disable-model-invocation: true`, so each installed pstack skill sits in the always-injected skill index and Hermes may route to it on its own. Install the skills you want rather than all of them, turn the rest off with `hermes skills config`, and raise `skills.index_desc_limit` (default 60) if pstack's descriptions clip mid-sentence.

## Tools

| Cursor | Hermes |
| --- | --- |
| `Task` | `delegate_task`. One entry in `tasks` per worker, each with `goal`, `context`, and optional `output_schema`. `action: "steer"`, `"stop"`, and `"continue"` drive a running or finished child. |
| `AskQuestion` | `clarify`, with `questions` as a list. It is absent in `hermes chat -q`, cron, and other unattended runs, so ask in plain text or follow autonomous-run rules. |
| Open a todolist, or copy steps into the todolist tool | `todo_list`, a deferred tool: find it with `tool_search`, load its schema with `tool_describe`, then call it through `tool_call`. It is not in the startup tool list, so a step that says "open a todolist" is skipped unless you go through `tool_search`. |
| Run another pstack skill (`/name` or "the **name** skill") | `skill_view(name)` for an installed skill, or `read_file` on `<pstack>/skills/<name>/SKILL.md`. Hermes has no slash commands for skills, so when you ask the user to run one, write "use the **name** skill". |
| `Grep`, `Glob` | `search_files`, with `target: "content"` or `target: "files"`. |
| `/loop` | `cronjob_manage` (deferred, reached through `tool_search`), or `hermes cron add` in the terminal. |
| `control-ui` | `browser_exec` for a web UI, `computer_use` for the desktop. |
| Read a file, edit a file, run a command | `read_file`, `write_file`, `patch`, `terminal`. `execute_code` runs Python that calls these tools in a loop. |

## Delegation

Follow the [delegation guide](../../skills/poteto-mode/references/delegation.md) first.
Use the native task tool in the table only for host fallback.
Give parallel writers separate working directories and provide paths accessible to each worker.

## Paths

| Cursor | Hermes |
| --- | --- |
| `.cursor/skills/`, `~/.cursor/skills/` | `$HERMES_HOME/skills/<category>/<name>/`, where `$HERMES_HOME` is `~/.hermes` or `~/.hermes/profiles/<name>/`. Shared folders listed in `skills.external_dirs` load too. |
| `.cursor/rules/*.mdc`, always-applied rules | `AGENTS.md`, `.hermes.md`, or `CLAUDE.md` in the project. Hermes never reads `.mdc` files. |
| Repo-local skills | `<root>/.hermes/skills/` and `<root>/.agents/skills/`, which load only after `hermes skills trust <root>`. |
| `~/.cursor/plugins/`, `.cursor-plugin/plugin.json` | `$HERMES_HOME/plugins/`, installed with `hermes plugins install`. The root `plugin.json` here is not a Hermes plugin. |
| `https://github.com/lideming0815/owner-stack/blob/main/<path>` | `<pstack>/<path>` when that file exists. Read the local copy and never fetch it. Give the user the URL when they need a link. |
| Transcripts in `~/.cursor/projects/<slug>/agent-transcripts/` | `$HERMES_HOME/state.db`, a SQLite store with full-text search. Read it with the `session_search` deferred tool, or with `hermes sessions list` and `hermes sessions export <id>`. |

## Cursor-only features

Hermes has no Cursor Automations, Bugbot, Cursor cloud agents, or built-in PR tool. When a step needs one, put one line in your reply, `Skipped in Hermes: <step>. <reason>.`, then go on to the next step. Do not stop, ask, or retry. When a later step needs what the skipped step made, such as a URL or a key, leave a placeholder and name it in the line.

| Cursor | Hermes |
| --- | --- |
| Cursor Automations: routines, `update_state` routine calls, `api2.cursor.sh/automations` webhooks, routine wakes, and `SendToUser` secret requests | Skip with the line. A recurring job is `cronjob_manage`, and an event-driven run is a Hermes webhook route, but neither is a routine. |
| Bugbot | Bugbot comments on a GitHub PR are ordinary review threads, so triage them with the forge command that the step gives. Skip a step that starts, waits for, or configures Bugbot when the PR has no Bugbot check or comment. |
| Cursor cloud agents | Use isolated workers for code tasks. Disclose unsupported dashboard features. |
| A built-in PR tool | Use the forge command that the step gives, such as `gh pr create`. That is not a skip, so write no line. |
