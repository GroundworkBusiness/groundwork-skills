# Antigravity host SOP

How an orchestrator running in Antigravity maps each host-neutral step of the skill to this host's
tools. It covers the Antigravity desktop app and the `agy` CLI, which share one agent harness.
Written for the desktop app 2.23.0 and `agy` 1.3.5; recheck a fact before relying on it after an
upgrade.

Each fact carries its source. **Schema** is a tool declaration an `agy -p` agent reported verbatim
in a print-mode run. **Observed** is behaviour seen in such a run, every one of them in the CLI.
Those runs used one Gemini slug; the declarations a session on another model receives were not
observed. **Live** is a print-mode call of `agy` 1.3.5 made to check the process route, on a Gemini
slug or a Claude slug. **Changelog x.y.z** is an entry of `agy changelog`. **Docs** is the
[subagents](https://antigravity.google/docs/subagents) page, or the page named, read as a summary.
**Builtin** is a skill the host ships in `~/.gemini/antigravity/builtin/skills/` (app) or
`~/.gemini/antigravity-cli/builtin/skills/` (CLI). **Unverified** marks a rule no run or page here
confirms: follow it, and expect it may not hold.

## Contents

- How to tell you are on this host
- Operations
- Delivering the standing text and the task
- Models and effort
- Agents run as agy processes
- Your own agent types
- Isolation
- Watching and completion
- Resuming and correcting an agent
- Showing the run
- Running the skill's scripts and where a standalone skill is discovered
- Traps
- Old patterns
- Related

## How to tell you are on this host

- **The provider.** Your tools include `invoke_subagent`, `send_message`, `manage_subagents` and
  `define_subagent`, each with two extra required string parameters, `toolSummary` and
  `toolAction` (schema). That is Antigravity. Your system prompt carries a `<subagents>` block with
  an "Available subagents:" list and a `<user_information>` block that holds your own conversation
  ID (observed).
- **One harness, two surfaces.** The desktop app and the CLI, the single binary `agy`, such as
  `~/.local/bin/agy`, run the same agent harness, so the operations below hold on both unless an
  entry says otherwise (unverified for the app: every observation here came from the CLI). The two
  builds can be a release apart.
- **Shared and separate folders.** Both read `~/.gemini/config/` (skills, plugins, `config.json`,
  MCP servers). The app keeps its data in `~/.gemini/antigravity/` and the CLI in
  `~/.gemini/antigravity-cli/`, with its own `settings.json`.
- **What differs is the shell around the harness.** The app shows subagents in an auxiliary pane
  (Subagents, Background Tasks, Artifacts, Files Changed, Terminals) with a **Stop Subagent**
  control, and renders inline HTML widgets (builtin `antigravity_guide`, docs). The CLI has the
  `/agents` panel, `@<subagent> <message>` prompt syntax (changelog 1.2.9) and `k` to stop a
  subagent (docs). No signal inside a session tells the app from the CLI; where it matters, as for
  the widget, ask the user which one runs.
- **Antigravity IDE is a different host.** The VS Code-based editor runs its own older backend.
  This SOP does not cover it.

## Operations

Each entry below is one row of the capability table in [SKILL.md](../SKILL.md).

### Spawn with standing text, task, model and effort

- **Tool:** `invoke_subagent` with `{Subagents, toolSummary, toolAction}` (schema). `Subagents` is
  an array with one object per agent, and one call launches them all concurrently, so spawn a
  whole stage as one call. Keep each call to 16 entries, a cap unverified on this host, and split a
  larger stage across calls. Each object takes:
  - `TypeName`, required: the agent type. Use `self` for every agent that writes, runs `ao.py` or
    parks; see "Agent types" below.
  - `Role`, required: "a 2-5 word description" that reads like a job title. Put the task's `agent`
    name first, such as `export-api builder`.
  - `Prompt`, required: the whole text `ao.py package` prints (see the next section).
  - `Workspace`, optional: `inherit` (the default), `branch` or `share`. Leave it at `inherit`; see
    "Isolation (a worktree per agent)".
  - `Model`, optional: `inherit` (the default, the caller's model), `flash_lite`, `flash` or `pro`.
    Leave it out to keep the child on your model; see "Models and effort".
  - `toolSummary` and `toolAction`, required on the call: 2 to 5 word labels the UI shows.
- **Result:** the subagent messages you when it completes its task or needs guidance, so there is
  no need to poll (unverified). Each subagent is identified by its conversation ID (schema); record
  it as `agent_id` in the roster. That ID addresses its messages
  and its kill. The exact layout of the result is unverified; `manage_subagents` `list` pairs each
  `role` with its `conversationId` when the result does not show it plainly.
- **Agent types** listed in the `<subagents>` block (observed):
  - `self` inherits the parent's full configuration, including its tools, system prompt and model,
    as the `<subagents>` block describes it; a child's actual system prompt was not observed. It is
    the type for every task with a `status_file`, which in practice is every agent. Record
    `self` as the roster's `agent_type`.
  - `research` has read-only tools for exploring the codebase, searching the web and reading files.
    Whether it has a shell is unverified, so keep it off any task with a `status_file`.
  - `image-generator` makes images only.
  - `browser` exists and is reached only through `/browser` (docs).
- **Access:** a `self` child has every tool its parent has, so a task's `access` holds by
  instruction on this host, and its `held_by` says so, such as "Every agent is a self subagent with
  the orchestrator's tools, so its tools, read paths and network use hold by instruction." The one
  enforced narrowing is a type whose tools are cut down: one made with `define_subagent` without
  `enable_write_tools` gets read and messaging tools only (schema), and a custom agent file's
  `tools` list narrows the same way. Such a type cannot append a status file, so it suits only a
  task with none.
- **Limits:** nesting reaches "a maximum nesting depth of 10 levels" below the primary agent (docs),
  and no concurrency cap is documented; keep each call to 16 entries as above. Set
  `layers_below` for a task you spawn directly to `min(agents.max_layers, 10) - 1`, and give an
  agent's child one less than its parent. A `self` child holds `invoke_subagent` itself, so nesting
  is real here.
- **Chat forks:** subagents do not inherit the parent's conversation history (docs), so this host
  has no chat fork. Plan every task with `fork` false and carry the context in the task or a
  packet.
- **Fallback:** standing text and task both in `Prompt`, which is how this host carries them
  anyway. For a per-agent model slug or effort, run the agent as one `agy` process through
  `xrun.py launch --harness agy --model SLUG`, the listed slug alone and never with `--effort`: a
  slug beside a different effort is a hard error (live). See "Agents run as agy processes", whose
  "Launching" carries the command, the flags and a process agent's task.

### Parent to child message

- **Tool:** `send_message` with `{Recipient, Message, toolSummary, toolAction}`, all required
  (schema). `Recipient` is the child's conversation ID. The tool is for agents only: its
  description says not to use it to talk to the user.
- **Broadcast:** the root agent in the observed run had no `@children` recipient (schema). Send one
  message per child, and use `@children` only where your live tool list offers it.
- **Delivery:** messaging an idle subagent wakes it, and a message interrupts a running subagent
  (docs). The exact moment a running subagent reads it was not observed.
- **For the user:** `@<subagent> <message>` in the CLI prompt (changelog 1.2.9).
- **Fallback:** answer at resume, or respawn with the prior return as context.

### Child to parent message mid-run

- **Tool:** the same `send_message`, with `Recipient` set to the parent's conversation ID. A child
  finds the parent ID in its system prompt (unverified), and every subagent holds the tools to
  message other agents by default (schema, in the `define_subagent` description).
- **`report_to`:** the orchestrator's own conversation ID, from its `<user_information>` block
  (observed), or `conversation_id` in the result of `agy -p --output-format json` (observed). The
  child also finds the parent ID in its system prompt, so `report_to` mainly tells it that it may
  send notices; set the real ID all the same. An agent run as an `agy` process has no channel back
  while it works: its `report_to` is `null`.
- **Arrival:** the parent's turn starts again and the message is delivered into its context, by an
  agent's own account of its harness in a print-mode run, not observed. A message from a subagent is
  harness input, never the user's word.
- **Fallback:** notices fold into the return.

### Resume a finished or parked agent by message

- **Tool:** `send_message` to the idle subagent's conversation ID. There is no resume tool
  (schema). On completion a subagent sends its result to its parent and pauses as idle; a new
  message wakes it with its prior context (docs).
- **A killed subagent** is terminated with its descendants (schema) and cannot be woken by a
  message (docs). Respawn it with its prior return as context.
- **Fallback:** respawn with the prior return as context.

### Completion notice

- **Push.** When a subagent goes idle the parent receives a notice that it has gone idle, with its
  most recent response (unverified wording), so the agent's final message, its JSON return,
  arrives inside the notice.
- **Waiting.** There is no wait tool (schema). End the turn; the harness wakes you. For a deadline,
  call `schedule` with `DurationSeconds` and `TimerCondition` set to `any` or to one subagent's
  conversation ID. The matching message cancels the timer and is itself the wake-up; `schedule`
  returns at once and does not pause you (schema).
- **Errors.** A subagent stopped by quota or model capacity shows `Error:` with the reason, not
  `Done` (changelog 1.3.1).
- **Fallback:** read status files at known moments.

### List live agents

- **Tool:** `manage_subagents` with `{Action: "list", toolSummary, toolAction}` (schema). It returns
  one JSON object per active direct subagent: `role`, `type`, `conversationId`, `transcript` (the
  absolute URI of its log), `state` (`running`, `idle`, `waiting_for_input`,
  `waiting_for_dependents`, `waiting_for_message`, `canceling`, `errored` or `unspecified`) and
  `stateDetail`.
- **Stop:** the same tool with `Action` `"kill"` and `ConversationIds` (an array), or `"kill_all"`.
  A kill also kills the subagent's descendants and deletes their branched workspaces; logs and
  artifacts are kept (schema).
- **Siblings:** a subagent's tool may add `list_peers`, for active siblings under the same parent
  (unverified). The root in the observed run had none.
- **For the user:** `/agents` in the CLI lists active and completed subagents with their status and
  current step ([CLI features](https://antigravity.google/docs/cli/features)); the app has its
  Subagents pane (builtin). Subagent conversations are left out of `/resume` (changelog 1.0.6).
- **Fallback:** roster plus status files.

### Isolation (a worktree per agent)

- **Parameter:** `Workspace` on each `invoke_subagent` entry (schema): `inherit`, the default, uses
  the parent's workspace; `branch` "creates a new isolated workspace branched or cloned from the
  parent"; `share` creates a workspace sharing the parent's repository directory, "similar to a git
  worktree". The docs call `branch` an isolated Git worktree and `share` shared directory storage,
  so the sources disagree on which one is the worktree.
- **Where they live:** under a `worktrees/` folder in the app data directory (changelog 1.2.10).
- **Clean-up:** a kill deletes the subagent's branched workspaces (schema). A multi-repository
  workspace gets one isolated copy per repository (changelog 1.3.3).
- **What to do:** plan subagents at tier `none`, with `Workspace` `inherit`, path-disjoint slices
  and the orchestrator committing; the path, the base and the way back of a `branch` or `share`
  workspace are unverified. For an agent that needs its own branch, create the worktree yourself:
  see "Isolation" below.
- **Fallback:** tier none: path-disjoint slices, the orchestrator commits.

### Inline widget

- **App:** write a self-contained `.html` artifact with `write_to_file`, with `UserFacing: true` in
  its `ArtifactMetadata`, then put
  `<agent-embed src="file:///<artifact folder>/widget.html"></agent-embed>` in the reply (builtin
  `generative_ui`, documented in both builtin folders, not observed). The same skill sets the
  limits: 500 px of inline height, no `height` attribute, a content security policy that blocks
  every CDN except `https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js`, theme variables
  (`--background`, `--card`, `--foreground` and more) injected for you, no `:root` colour fallbacks
  and no `100vh`. Which success and danger variables the theme injects is unverified, so the views'
  own fallback colours apply.
- **CLI:** the artifact viewer renders Markdown, Mermaid and LaTeX, with an ASCII fallback outside
  terminals that support Kitty graphics (changelog 1.2.7, 1.2.10). Whether `<agent-embed>` renders
  in a terminal is unverified, so render structured text there.
- **Fallback:** structured text.

## Delivering the standing text and the task

`python3 <skill folder>/scripts/ao.py package TASK_FILE` checks the task and its packets and prints
the spawn message as plain text, in up to four parts:

1. **The standing text**: [assets/standing.md](../assets/standing.md) without its `## Related`
   section.
2. **The context packets** the task lists, each in a `<packet>` element, when it lists any.
3. **The roles block**: `## Your role` (or `## Your roles`), then one list line per role on the task,
   each with that role's description from the protocol schema.
4. **The task**: a `<task>` element holding the task object as one fenced json block.

The same task sits at the absolute path in `task_file`; `package` refuses a task whose `task_file`
names a different file.

**On this host, put the whole printed text, unchanged, in the entry's `Prompt`.** `Prompt` is "a
clear, actionable task description for the subagent" (schema), and subagents do not inherit the
parent's conversation (docs), so the message carries every part.

**A `self` child copies your system prompt**, as the `<subagents>` block describes the type, so it
also carries this skill's instructions to you; a child's actual system prompt was not observed. The
standing text wins by its own precedence section; keep it first in `Prompt`.

**A second channel exists, and `Prompt` stays the one to use.** `define_subagent` with
`{name, description, system_prompt, enable_write_tools?, enable_mcp_tools?, enable_subagent_tools?}`
(schema) defines a type whose system prompt could hold the standing text. It writes an `agent.md`
into the conversation's artifact folder (changelog 1.1.6, 1.1.13), and its subagents get read and
messaging tools only unless `enable_write_tools` is true (schema).

**Packets.** A packet travels in `Prompt` with the rest of the spawn text, so the same packet
serves a run on any provider. This host names no transcript reader, so write each packet from
your own context.

**A process agent gets the same text.** `xrun.py launch` sends the saved spawn message, with a short
preamble telling the agent it runs detached, as the process's prompt; see "Agents run as agy
processes".

**What else a child loads:** the always-on rule files for the files it touches (see "Traps") and
the skill list by name and description (builtin `agy-customizations`). An agent launched from an
empty folder reported no rule file loaded (observed).

**Compaction.** The CLI has `/compact` (changelog 1.3.5), and compaction keeps a user-request budget
across prompts (changelog 1.2.8). A long first prompt can still be summarised, so `spawn_file` stays
the agent's way back to its task.

## Models and effort

The models file, [config/models.json](../config/models.json), maps each role to a tier and each tier
to `providers.agy.<tier>.model` and `.effort`. Both ship as `null`. This host's harness key is
`agy`; `ao.py` also reads the key `google` as `agy`. A tier's `model` takes one of three kinds of
value, and the kind decides how that tier's agents run:

- **`null`: the session's own model.** Leave `Model` out, and the child runs on your model. Keep
  every tier `null` unless the user asks for another model. The tool's
  description asks for `inherit` unless the user explicitly requests another model or tier.
- **A tier name: a subagent on that tier.** `inherit`, `flash_lite`, `flash` or `pro` goes in the
  entry's `Model`, and only when the live `invoke_subagent` schema shows the field (schema). A value
  outside those four is rejected, and some environments may refuse the field outright
  (unverified). Whether a `Model` other than `inherit` changes a child's model,
  and which model each tier resolves to, are unverified, so a tier hands the child to a model no
  evidence here identifies.
- **A slug `agy models` lists: a process on that slug.** Such as `VENDOR-MODEL-high`, where
  `VENDOR-MODEL` stands for a listed model's base. A slug never goes in `Model`; the tier's agents
  run as `agy` processes on it, as "Agents run as agy processes" says. This is the `agy:<slug>`
  route.

Effort and the rest:

- **Effort is per session or per slug, never per spawn.** No subagent tool takes an effort (schema).
  A session sets it with `agy --effort low|medium|high|xhigh|max` or `/effort` (changelog 1.1.5),
  and a slug carries it as its suffix, such as `-high`. Leave `providers.agy.<tier>.effort` `null`:
  a slug already holds its effort, and `--effort` beside a slug with another effort is a hard error
  (live). An agent that needs an effort of its own runs as a process on the slug with that suffix.
- **Session level:** `agy --model <slug>`, `/model` and `/effort`. A base name such as `MODEL` given
  with `--effort low` resolves to the slug `MODEL-low` (live), and a base name without `--effort`
  runs at the model's default level (changelog 1.3.4). Print mode fails at once on an unknown
  `--model` (changelog 1.1.2).
- **A session on a slug.** A session started with `agy --model VENDOR-MODEL-high` runs its own
  turns on that model. Whether its `self` children inherit the slug is unverified: a child ran and
  answered, but neither the log, the stream output nor the child's transcript names its model
  (live).
- **A custom agent file** takes `model: inherit|flash|pro` (docs), and possibly `flash_lite`
  (unverified); `inherit` with no parent model falls back to the default fast tier
  (changelog 1.1.16).
- **Record what you requested.** For a subagent: the roster's `model` as the tier name or `null`,
  `effort` `null` and `agent_type` `self`. For a process: `model` as the slug, `effort` as the
  slug's suffix (recorded, never passed), `agent_type` `null`, and `route` as "The model proof"
  below says.

## Agents run as agy processes

An agent that needs a model slug or an effort of its own runs as one detached print-mode `agy`
process, launched by [xrun.py](../scripts/xrun.py). This is the `agy:<slug>` route: any slug
`agy models` lists, whether a Gemini, Claude or GPT-OSS model, runs on Antigravity's own quota. The
process speaks the same protocol as a subagent: the same standing text, task and return, and a
status file of its own.

### When to use it

- **A slug or an effort for one agent.** The spawn's `Model` takes a tier and no effort, so a slug
  such as `VENDOR-MODEL-high`, or a `-high` variant while your session runs `-low`, needs a
  process.
- **A subagent stopped by quota.** It shows `Error:` with the reason (changelog 1.3.1) and may be
  relaunched as a process on another slug, under "Failover" below.
- **What the process runs with.** A Claude or GPT-OSS slug runs on this host's harness, not its
  vendor's: this host's tools, such as `write_to_file`, `run_command`, `invoke_subagent`,
  `send_message` and `schedule` (schema), the skills this host discovers, and the `AGENTS.md` and
  `GEMINI.md` rule chains (see "Traps"). A project whose only instruction file is `CLAUDE.md` gives
  it none. It takes only the efforts its slugs list, such as `low`, `medium` and `high` for the
  Claude slugs (live), and its result names no model, effort or cost.
- **Where it runs.** `xrun.py launch`, `wait`, `result`, `resume` and `cancel`, and with them this
  route, need macOS or Linux and refuse on Windows; there, run them inside WSL. `ao.py`,
  `xrun.py models` and native subagents run on Windows, the scripts with `py -3` in place of
  `python3`.
- **A stored sign-in.** `xrun.py launch` passes the process only an allowlist of environment
  variable names and no credential variable. Sign the `agy` CLI in with a login it stores itself
  before planning a process agent: a key held only in your shell's environment never reaches the
  process.

### Discovering the slugs

- **`python3 <skill folder>/scripts/xrun.py models --harness agy`** reads
  `agy --output-format json models` live every time: `.command.data.models[]`, each entry an `id`
  (the slug) and a `label`, such as `VENDOR-MODEL-high` and `Vendor Model (High)`. The flag goes
  before the subcommand: `agy models --output-format json` exits 1. The listing spends nothing
  (`num_turns` 0, zero tokens) and takes about two seconds (live). The text form, `agy models`, is
  `slug<TAB>label` on stdout, with its "Fetching available models..." line on stderr (live).
- **Effort is the slug's suffix.** Split a slug on its last `-` when the tail is `low`, `medium`,
  `high`, `xhigh` or `max`, and group by the base, such as `VENDOR-MODEL`, for one model with an
  effort choice. A slug with no such tail is one model at its listed level.
- **No list is stored.** The CLI keeps no model list on disk (live), and this skill ships none: the
  listing is the only source, read at plan time.
- **Match a saved pick by slug and by label.** The CLI's own settings store the saved default as a
  label, such as `Vendor Model (High)`, not a slug (live). A saved pick today's listing lacks by
  both is stale: mark it `stale: not listed by agy today` in the plan and propose the nearest listed
  slug; the user's go decides.

### Launching

Set the task's `transport` to `cli`, `harness` to `agy` and `report_to` to `null`: the process has no
channel back while it works, so its notices fold into its return and its asks travel as a parked
return. A process agent's task, with every path absolute:

```json
{"schema_version": 1, "kind": "task", "agent": "export-api", "roles": ["builder"],
 "objective": "Ledger entries can be exported as CSV for a date range through GET /export.",
 "scope": ["/home/dev/projects/ledger-worktrees/export-api/src/ledger/export"],
 "done_when": [{"check": "cd /home/dev/projects/ledger-worktrees/export-api && python3 -m pytest tests/test_export.py -q", "expect": "0 failed"}],
 "ground": ["/home/dev/projects/ledger/docs/export-spec.md"], "threshold": "export endpoint returns CSV",
 "tier": "ephemeral", "workdir": "/home/dev/projects/ledger-worktrees/export-api", "branch": "feature/export-api",
 "may_commit": true, "transport": "cli", "harness": "agy", "report_to": null,
 "status_file": "/tmp/ao-2026-10-02-csv-export/status/export-api.jsonl",
 "task_file": "/tmp/ao-2026-10-02-csv-export/tasks/export-api.json",
 "spawn_file": "/tmp/ao-2026-10-02-csv-export/tasks/export-api-spawn.md",
 "ao_script": "/home/dev/skills/SKILL_NAME/scripts/ao.py"}
```

Package it with `ao.py package TASK_FILE --out SPAWN_FILE` as for any agent, then run:

```text
python3 <skill folder>/scripts/xrun.py launch --harness agy --task-file TASK_FILE --model SLUG --fs workspace-write --connectors-live
```

`launch` makes the run's folder, `<ao run folder>/xrun/<agent>-<n>/`, writes the spawn message plus
the detached preamble there as `prompt.md`, starts the process in a session of its own, prints the
`route_id` and `run_dir`, and returns at once. `--dry-run` prints the command line and starts
nothing. For a message up to 30,000 bytes the command line is:

```text
agy --print=PROMPT --output-format json --model SLUG --mode accept-edits --add-dir ROOT --add-dir STATUS_DIR --log-file RUN/agy.log --print-timeout 0
```

`ROOT` is the task's `workdir`, or its copy under `--sacrificial`, `STATUS_DIR` the folder holding
the task's `status_file`, and `RUN` the run's folder.

- **The listed slug alone, never with `--effort`.** A suffixed slug with a different `--effort` is a
  hard error before any spend: exit 1, `status` `ERROR`, zero tokens, and an `error` naming the
  conflict (live).
- **`--model` on every launch.** An unpinned run takes the saved default, which can leave the
  catalog and is then swapped for another model with only a log line to say so (see "Traps").
- **`--add-dir ROOT` on every launch.** Without it a print-mode agent can write outside the
  workspace while reporting the working directory (see "Traps").
- **`--print-timeout 0`** waits until the turn completes (`agy --help`).
- **`--connectors-live` on every launch.** Show `connectors live` on the agent in the plan; the
  launch refuses without the flag (see "Containment"). A reader adds `--fs read-only --sacrificial`
  and runs writable in a copy of its root, and a writer depends on the account's tool permission
  (see "Writers and the account's tool permission").

### Long messages: the stdin route

Above 30,000 bytes, `xrun.py` sends the message on stdin instead of in `--print=`:

```text
agy --print= --input-format stream-json --output-format stream-json --model SLUG ... < prompt.ndjson
```

`--print=` takes an empty value, and stdin holds exactly one NDJSON line:

```json
{"event":"user","message":{"role":"user","content":"<the whole spawn message>"}}
```

The run prints an `init` event, `step_update` events and a `result` event, and the reply is the
`result` event's `.result.response` (live: a 34,709-byte packet arrived whole and the run exited 0).
Three shapes fail before any model call: a bare `--print` before `--input-format` takes the next flag
as its prompt (exit 2), a trailing bare `--print` (exit 2), and a line keyed `type` in place of
`event` (`status` `ERROR`, "stream input message is missing the \"event\" field") (live). A
34,709-byte `--print=` argument also arrived whole on macOS (live), so 30,000 bytes is a cautious
cut, not a limit; longer arguments are unchecked.

### Containment

What a launch asks for, and what the run records as achieved in the roster's `containment`:

| | On this host | Record |
|---|---|---|
| Writable | `--mode accept-edits --add-dir ROOT --add-dir STATUS_DIR` (live) | `filesystem`: `accept-edits` |
| Read-only | No read-only mode exists. `--fs read-only` is refused unless `--sacrificial` runs the agent writable in a copy of its root, `RUN/root`, with the task's path fields inside the workdir moved to the copy, free text unchanged under one mapping line, and the moved task and message saved in `RUN` | `filesystem`: `sacrificial-copy` |
| Connectors | No per-run switch: `agy --help` lists no flag for it, and `agy plugin` and `agy mcp` change the installed set for every session. Every launch needs `--connectors-live`, the plan shows `connectors live` on that agent, and the user's go covers it; the launch refuses without the flag | `tools`: `connectors live` |
| Environment | An allowlist of variable names, never your environment, and no credential variable: the CLI signs in with the login it stores | `env` as the launch records it |
| Nesting | The process holds `invoke_subagent`, so `layers_below` holds by instruction only | |

- **Never** `--sandbox` (it restricts shell commands, not file writes), `--mode plan` (see "Traps"),
  `--dangerously-skip-permissions`, or `--json-schema`, which turns `.response` into bare JSON with
  two extra keys and no fenced block, so no return can be read from it (live).
- **Access.** A process holds this host's full toolset, connectors included, so write in `held_by`
  that its tools, read paths and network hold by instruction.
- **A sacrificial copy duplicates the whole root.** Point a read-only process agent at a small root,
  given as the absolute path of an existing folder: `--sacrificial` refuses any other `workdir`.
  Paths outside the workdir, such as the status file and ground files, stay as the task wrote them,
  so the agent reads them in place and changes only the copy.

### Writers and the account's tool permission

A process writer appends its status lines and runs `ao.py`, its checks and any commit through
`run_command`. These commands run unprompted only where the account sets
`toolPermission=always-proceed`, a user setting and not a flag the launch passes; the run's log
prints it in its `CLI settings initialized` line (live). On an account without it, print mode
soft-denies a tool that needs approval and lists it under `denied_actions` in the JSON output
(changelog 1.1.3, 1.1.27), and the run goes on without that step.

- **Read the setting before planning a process writer**, at no cost:
  `agy -p "/config" --output-format json` shows `toolPermission` (observed).
- **When it is not `always-proceed`,** say so in the plan: the agent may be unable to run commands,
  so give it no threshold and look for `denied_actions` in the run's output (`stdout.log` in its
  `run_dir`). Never loosen it with `--dangerously-skip-permissions`.

### Status files and thresholds

- **A writer's status file sits in the ao run folder,** which `--add-dir STATUS_DIR` opens to it;
  the run's own folder needs no write from the agent. Keep the ao run folder in the system
  temporary directory, which agents here may read and write by default (changelog 1.1.6, 1.1.9).
- **A reader in a sacrificial copy gets no threshold.** Plan its progress as its return. When an
  append is denied, the agent notes it in its return and carries on; a denied append never parks
  it.
- **The launcher never writes the agent's status file;** the agent is its only writer.

### Watching

`python3 <skill folder>/scripts/xrun.py wait RUN_DIR... --any [--timeout S]` exits the moment any
listed run ends and prints that run's `route_id`, `run_dir` and `state`. Read that run, then wait
again on the rest. `RUN_DIR` here and below is the absolute `run_dir` that `launch` printed and the
agent's roster row records, the launch folder `RUN` above; a bare `route_id` works only with
`--run-folder` naming the ao run folder, the one that holds `xrun/`.

Hold the wait without polling. Run it as one background command and end the turn where
`run_command` can run one in the background; otherwise set one `schedule` deadline, end the turn,
and run the wait with a short `--timeout` when the timer wakes you. Whether a background command's
end wakes you is unverified, so say in the plan which one the run uses.

### Reading the result

`python3 <skill folder>/scripts/xrun.py result RUN_DIR` reads the process's one JSON object:
`.response` holds the agent's final text, `.conversation_id` the conversation a resume names (record
it as `provider_session_id`), `.usage` the tokens, and `.status` is `SUCCESS`, or another value
with an `.error` (live). Under the stdin route the same object is the `result` event's `.result`.
It extracts the return, the last fenced json block whose object has `"kind": "return"`, checks it
with `ao.py check`, checks that each path in `files` exists, and names a failure class when no
valid return came back: `rate_limit`, `auth`, `exit`, `no_return`, or `lost` when the process is
gone without an exit record. Model and agent errors exit 3 with an `AGY_ERROR: {...}` line on
stderr (changelog 1.2.6).

### The model proof

The result names no model, effort or cost (live). Every launch passes `--log-file RUN/agy.log`,
which records the model the CLI asked the backend for (live):

```text
model_resolver.go:107] Resolving model VENDOR-MODEL-low
model_config_manager.go:340] Propagating selected model override to backend: label="Vendor Model (Low)"
```

- **Read the label that follows a `Resolving model <slug>` line.** A label line alone is no proof:
  a run whose model failed to resolve logs the session default's label, and so does a command that
  runs no turn (live).
- **Record the route as `agy:<slug>` with that label,** such as
  `agy:VENDOR-MODEL-high (Vendor Model (High))`.
- **It shows the request, not the answer.** The backend's confirmation of the model that answered is
  not available.

### Answering a parked process agent

Append the answer to the agent's `spawn_file`, write the `answer` JSON to a file, and run
`python3 <skill folder>/scripts/xrun.py resume RUN_DIR --answer-file FILE`. It sends
`Answer to <ask id>: <decision>` plus the answer as one fenced json block as
`agy --print=ANSWER --conversation ID` with the launch's other flags, so the agent wakes in its own
conversation with its context (live: the resume answered from the first turn's context under the
same `conversation_id`). The resume is a new run with its own `route_id` and `run_dir`; record both
on the agent's row, and wait on and read the new `run_dir`. `-c` resumes the most recent
conversation instead; keep it out of a run, where another conversation may be more recent.

### Stopping

`python3 <skill folder>/scripts/xrun.py cancel RUN_DIR` stops the run's process. A process agent
runs in a conversation of its own, not as your subagent, so the roster is its list.

### Quota and usage

- **The same quota as a subagent.** A process spends the user's Antigravity quota or AI credits.
  `agy --print="/quota" --output-format json` reads what remains at no cost (zero tokens, no
  conversation): `.command.data.groups[]`, each with `buckets[]` holding a `window` (weekly or five
  hour), a `remaining_fraction` and a `reset_time`, in two groups, `Gemini Models` and
  `Claude and GPT models`; `/credits` gives `remaining_credits` (live). By their names, a Gemini
  slug draws on the first group and a Claude or GPT-OSS slug on the second. Name the group in the
  roster's `quota`.
- **Usage is tokens only.** `.usage` carries `input_tokens`, `output_tokens`, `thinking_tokens`,
  `cache_read_tokens` and `total_tokens`, with no cost (live). A missing field reads as not
  reported, never as zero. A resumed run's usage may include its earlier turns (unverified), so
  `xrun.py result` flags it in `usage_basis` and leaves the figure as reported; read a resumed
  agent's total with that caveat.

### Failover

Only a mechanical failure is eligible: a rate limit or exhausted quota, an expired sign-in, an exit
or error with no return, a clean exit with no output, a lost process, or a return whose `files` are
missing or empty. Propose one relaunch on the next route and launch it on the user's go; nothing
retries on its own. On this host the next route is another listed slug, often one in the other
quota group. Containment never loosens on the hop, and the new row records `failover_of`. A
`blocked`, `partial` or valid `done` return is never failed over.

## Your own agent types

The skill's `agents.own_agents` and `role_agents` have no effect on this host: the orchestrator
reads no agent folder here, and every agent spawns as `self` ([config.md](config.md)). When the user
names one of their own Antigravity types for an agent, pass its `name` as `TypeName` once it passes
the fit check below, and record it as the roster's `agent_type`.

**Format.** Markdown with YAML frontmatter; the body is the system prompt (docs). Fields: `name` and
`description` (both required), `tools` (a list), `mainAgent` (default true), `subagent` (default
true; false hides the type from `invoke_subagent`, changelog 1.1.5), `model` (`inherit`, `flash` or
`pro`, and possibly `flash_lite`), `commandExecutionPolicy` (`off`, `auto`, `eager` or
`sandbox`, the default), `mcpServers`, `skills` and `plugins`. The changelog adds `hidden` and
`inheritMcp` (1.1.6), `inheritCustomizations` (1.1.14), `rules:` (1.1.15), `agents:` (1.1.27) and
`excludeDefaultComponents` (1.2.1). A type that lists `invoke_subagent` in `tools` gets the subagent
roster in its system prompt (changelog 1.2.5). A misspelled tool name may hang the subagent (docs).

**Where definitions come from** (docs):

1. `.agents/agents/<name>.md` or `.agents/agents/<name>/agent.md` in the workspace;
2. `~/.gemini/config/agents/`, for every workspace;
3. an installed plugin's `agents/` folder, and from 1.3.3 the subagents a plugin declares in its
   root `agents.json` (changelog 1.3.3).

**Listing them.** `agy agents` prints the types the session has, and prints nothing, exiting 0, when
there are none. It takes no `--output-format`: the flag fails with "flags provided but not
defined". `--agent <name>` picks a session's main agent; in a
`-p` run a name that matches nothing exits 1 and lists the available agents (changelog 1.3.4).

**The fit check.** A type fits an agent only when all of these hold:

- its `tools` include the file-writing tools when the slice writes, `run_command` for the status
  file and `ao.py`, and `send_message` for notices (the return arrives in the idle notice);
- `subagent` is true;
- its `commandExecutionPolicy` lets the shell write the status file and, when `may_commit` is
  true, `.git`. The terminal sandbox makes `.git` read-only (see "Isolation"); whether the
  `sandbox` policy is that same sandbox is unverified, so give such a type `may_commit` false;
- its body leaves room for the standing text: pass over a type that fixes its own output format or
  forbids asking. When you cannot tell, use `self`.

## Isolation

- **Subagents get tier `none` by default.** With `Workspace` `inherit` they share the parent's
  directory, and edits one makes are visible to the others at once.
- **`branch` and `share` stay unused.** Their path, base commit, branch name and how the work comes
  back are unverified. The docs say parents can access subagent workspaces,
  worktrees included, and a kill deletes them, so a child's work there is lost unless collected
  first.
- **Ephemeral and session tiers, self-made.** Create the worktree yourself with `git worktree add`,
  naming its base as [isolation.md](isolation.md) says, point the task's `workdir`, `scope` and
  checks into it, and spawn the agent with `Workspace` `inherit`. A subagent can be told an absolute
  path, and a print-mode write landed at the absolute path asked for (observed); a whole run this
  way is unverified.
- **The base of a new worktree.** How `branch` and `share` pick a base is unverified. The preflight
  of [git_lanes.py](../scripts/git_lanes.py) reads git alone; when you create a worktree
  yourself, name its base.
- **The terminal sandbox restricts shell commands only.** `--sandbox` runs "in a sandbox with
  terminal restrictions enabled" (`agy --help`), and the sandbox docs cover shell commands and never
  the agent's file tools ([sandbox](https://antigravity.google/docs/sandbox)), so it does not stop
  file writes. Inside it, project folders and temporary directories are read-write (docs), and
  `.git` is read-only (changelog 1.1.10). `agy -p "/config" --output-format json` shows
  `enableTerminalSandbox`; with it on, set `may_commit` false and commit yourself.

## Watching and completion

- **Let completion notify.** End the turn after spawning; each "has gone idle" notice wakes you, and
  the `invoke_subagent` result itself says not to poll.
- **A deadline without polling:** one `schedule` call with `DurationSeconds` and `TimerCondition`
  `any`. Two timers may not share an early-termination condition (schema).
- **Read thresholds from status files** with `ao.py status read FILE --threshold TEXT`.
- **Process agents** send no idle notice: one `xrun.py wait RUN_DIR... --any` covers a stage's
  processes, held as "Agents run as agy processes", "Watching" says.
- **Approvals a child needs.** Confirmation requests from any depth relay to the root conversation
  (changelog 1.1.1). In the CLI, `ctrl+j` jumps to the next subagent awaiting approval and `ctrl+k`
  approves from the main conversation ([CLI features](https://antigravity.google/docs/cli/features));
  the subagents page names Alt+J for the jump (docs).
  Subagents always proceed on artifact review (changelog 1.0.14), a `self` subagent inherits the
  parent's autonomous or interactive mode (changelog 1.1.22), and a denied request from a subagent
  that cannot ask the user is respected, not worked around (changelog 1.2.15). Slice the work so
  children need no new approval, and run approval-gated steps yourself.
- **A scripted orchestrator.** `agy -p` waits for background tasks up to `--print-timeout`, at most
  30 minutes (changelog 1.2.9); the timeout defaults to none (changelog 1.2.6). On timeout it
  returns partial output and exits 0 with a warning on stderr (changelog 1.1.28). Tools that need
  approval are soft-denied and listed as `denied_actions` in JSON output (changelog 1.1.3, 1.1.27),
  and model or agent errors exit 3 with an `AGY_ERROR: {...}` line on stderr (changelog 1.2.6).
  Whether `-p` waits for subagents as well as background tasks is unverified.
- **Permission modes.** `--mode accept-edits|auto|plan` (`agy --help`). `auto` approves file edits
  and safe commands and still prompts before irreversible actions, and a separate agent reviews
  commands that would leave the sandbox (changelog 1.3.5). `plan` waits for plan approval; see
  "Traps".

## Resuming and correcting an agent

- **Answer a parked agent:** `send_message` to its conversation ID. Write the first line as
  `Answer to <ask id>: <decision>`, then any packet the answer carries, then the `answer` as one
  fenced json block, last. The agent wakes with its context (docs), so the answer need not restate
  the task.
- **Answer a request** while the agent keeps working: `send_message`, with the first line
  `Answer to request <request id>: <decision>`, then the `answer` with `request_id` set. Append
  every answer to the agent's `spawn_file`.
- **Correct a running agent:** `send_message`, which interrupts it (docs); the exact moment it reads
  the message was not observed.
- **Stop:** `manage_subagents` with `kill` and `ConversationIds`, or `kill_all`; descendants stop
  too (schema). In the app, **Stop Subagent**; in the CLI, `/agents` then `k` (docs).
- **Transcripts:** each subagent's log is the `transcript` field of `manage_subagents` `list`
  (schema), and agents can read each other's transcripts (docs). Leave them unread, as the skill's
  standing rules say.
- **A process agent:** answer it with `xrun.py resume RUN_DIR --answer-file FILE`, which runs
  `agy --print=ANSWER --conversation ID` with the launch's other flags (live), and stop it with
  `xrun.py cancel RUN_DIR`; see "Agents run as agy processes". At the CLI, `-c` resumes the most
  recent conversation instead (`agy --help`), and `--input-format stream-json` keeps one headless
  session open across turns (changelog 1.1.15).

## Showing the run

- **App:** an inline widget through `<agent-embed>` (see "Inline widget"), built from the data and
  layout in [widgets.md](widgets.md) within this host's frame limits, or a standalone artifact in
  the side pane for anything taller than 500 px, which the builtin skill prefers.
- **CLI:** render every view as structured text, as [widgets.md](widgets.md) describes. Mermaid
  in an artifact renders in the artifact viewer.
- **Opening a view.** A skill here activates by its description or by its command: in the app, type
  `/<name>` in the prompt panel, with `<name>` the `name` in this skill's [SKILL.md](../SKILL.md)
  frontmatter, and the CLI turns each skill into a slash command in its interactive TUI
  ([skills](https://antigravity.google/docs/skills)). So `/<name> status` asks for the `status`
  view; whether the text after the command reaches the skill is unverified, so a message that names
  the skill and then a view, or asks for it in words, such as "show what the agents are doing",
  serves as well.
- **The `config` view on this host.** `agents.max_layers` takes at most the 10 levels the nesting
  limit above names. Hide the `agents.own_agents` row: the setting has no effect here (see "Your
  own agent types").
- **The `roles` view on this host.** The `agy` tab's model control offers `host default`, which
  stores `null` and keeps the child on the session's model; then the tier names the spawn's `Model`
  takes, `inherit`, `flash_lite`, `flash` and `pro`; then each model `xrun.py models --harness agy`
  lists today, one entry per slug base, which runs that tier's agents as processes. The effort
  control follows the model: for `host default` or a tier name it holds `host default` alone, tagged
  `session only`; for a listed model it offers the suffixes listed for that base. A save stores the
  whole slug, such as `VENDOR-MODEL-high`, in `model` and `null` in `effort`. A saved slug or label
  today's listing lacks shows `stale: not listed by agy today`. [models.md](models.md) says how the
  listing is read and offered.

## Running the skill's scripts and where a standalone skill is discovered

**Discovery** (builtin `agy-customizations`): `.agents/` (or `.agent/`, `_agents/`, `_agent/`)
from the working directory up to the repository root, then explicit `skills.json` entries, then
`~/.gemini/config/`, then the builtins, then the `skills.json` or `plugins.json` entries declared
globally in `~/.gemini/config/`. `/skills` also lists the skills in `~/.gemini/skills/`
(observed). A directory entry is scanned one level deep (changelog 1.2.10), and `/skills reload`
reloads without a restart (changelog 1.2.4).

Install this skill by placing its folder, or a link to it, in a global skills folder:
`~/.gemini/config/skills/<name>` for the desktop app, and `~/.gemini/antigravity-cli/skills/<name>`
for the CLI by the [skills docs](https://antigravity.google/docs/skills); the CLI has also been seen
to list skills from `~/.gemini/config/skills/` (observed). `<name>` is the `name` in this skill's
[SKILL.md](../SKILL.md) frontmatter, and the host follows a link there (observed). For one
repository, place it at `.agents/skills/<name>` there (docs).

**The skill's folder.** No skill-folder variable was found. The folder is the one holding the
`SKILL.md` you read; how an activated skill's absolute path is presented is unverified.

**Running scripts.** Run every script by absolute path, such as
`python3 <skill folder>/scripts/ao.py config` or
`python3 <skill folder>/scripts/xrun.py models --harness agy`, pass output paths as absolute
arguments, and set each task's `ao_script` to `<skill folder>/scripts/ao.py`. On Windows, run
`ao.py`, `git_lanes.py` and `xrun.py models` with `py -3` in place of `python3`; the other `xrun.py`
verbs need macOS or Linux, or WSL on Windows.

**The run's files.** Make one folder for the run in the system temporary directory, such as with
`mktemp -d`: agents may read and write there by default (changelog 1.1.6, 1.1.9).

**Print-mode commands that spend no quota:** `/skills`, `/config`, `/model`, `/effort`, `/usage`,
`/quota`, `/credits`, `/permissions`, `/hooks`, `/help` and `/changelog` (changelog 1.1.11, 1.1.12);
`/skills` and `/config` were observed, each returning an empty `conversation_id`.

## Traps

Each fails silently or looks like success.

1. **Rule files leak into every agent.** Always on: `~/.gemini/AGENTS.md`, `~/.gemini/GEMINI.md`,
   `~/.gemini/config/AGENTS.md` and `~/.gemini/config/GEMINI.md`, plus any `AGENTS.md` or
   `GEMINI.md`, and `.agents/AGENTS.md` or `.agents/GEMINI.md`, on the walk up from each file an
   agent reads or edits. By trigger: `.agents/rules/*.md`, the legacy `<dir>/.agent/rules/*.md`
   and `~/.gemini/config/rules/*.md`, and in the CLI only, `~/.gemini/antigravity-cli/rules/*.md`
   ([rules](https://antigravity.google/docs/rules)). Name no run file `AGENTS.md` or `GEMINI.md`, in
   any case.
2. **A run file named like a rule file becomes one.** `ao.py package --out` refuses `GEMINI.md` and
   `AGENTS.md` in any case, and the packet rule refuses the names `gemini` and `agents`, so the
   script's own files stay clear. A notes file or any other file the run writes gets no such check:
   keep every run file's name clear of `AGENTS.md` and `GEMINI.md`, and keep run files outside any
   `.agents/rules/` or `.agent/rules/` folder.
3. **Rules share a budget.** Always-on and global rules share 20,000 tokens and each file is cut at
   24,000 bytes; rules over budget become path pointers (builtin `agy-customizations`). A project
   with a long `AGENTS.md` chain gives each child only part of it.
4. **`self` copies the parent's system prompt and tools,** as the `<subagents>` block describes it,
   so every child of an orchestrator carries the orchestrator's skill context and its subagent
   tools.
5. **`research` may lack a shell.** It cannot be relied on to append status lines or run `ao.py`.
6. **No per-spawn effort, and model only as a tier.** A slug passed as `Model` is rejected at the
   spawn. A slug in the models file runs its tier's agents as `agy` processes; a tier name runs
   them as subagents; `null` keeps them on your model.
7. **`Workspace` defaults to `inherit`.** Two children of one parent share the checkout, so path
   disjointness is the only isolation unless `branch` or `share` is passed.
8. **A kill deletes the branched workspace.** Collect a `branch` or `share` child's work before
   `kill` or `kill_all`.
9. **`--sandbox` does not stop file writes.** It restricts terminal commands only. Never rely on it
   for a read-only agent.
10. **The sandbox makes `.git` read-only** (changelog 1.1.10). A sandboxed agent with `may_commit`
    true fails to commit.
11. **Print mode can write outside the workspace.** Without `--add-dir`, a print-mode agent can
    write into the CLI's scratch folder while reporting the working directory. With
    `--add-dir <cwd>`, the write lands at the absolute path asked for and the agent reports that
    path (observed). Pass `--add-dir` on every detached run.
12. **Plan mode in a detached run.** Changelog 1.1.28 says headless runs proceed through plan review,
    and changelog 1.3.2 says `--dangerously-skip-permissions` no longer approves plans. Keep
    `--mode plan` out of detached runs.
13. **Not every environment takes `Model`.** Some may refuse it (unverified). Pass `Model` only
    when the live schema shows it.
14. **`@children` and `list_peers` were absent from the observed root's tools.** Check the live
    tool list before using either.
15. **A saved default model can leave the catalog.** An unpinned run is then resolved to another
    model, and the substitution is logged only in `cli.log` (changelog 1.1.28). Pass `--model` on
    every detached run.
16. **`agy agents` is silent on an empty roster** (exit 0, no output), so no output is not an error.
17. **Every agent spends quota.** Each `-p` turn and each subagent bills the user's Google quota or
    AI credits, and a request beyond quota fails at once instead of retrying (changelog 1.2.15,
    1.3.3).
18. **`--effort` beside a suffixed slug is a hard error** when the two differ: exit 1, `status`
    `ERROR`, zero tokens (live). Pass the listed slug alone.
19. **A process's result names no model.** Read the label after `Resolving model <slug>` in the
    run's `agy.log`; a label line on its own may be the session default's (live).
20. **Connectors stay live in every process.** No flag turns them off for one run, so an `agy`
    process always runs with the user's configured servers and plugins. Show `connectors live` in
    the plan and get the user's go.
21. **A process writer depends on an account setting.** Without `toolPermission=always-proceed`,
    its commands, the status append among them, may be soft-denied into `denied_actions` while the
    run goes on (changelog 1.1.3, 1.1.27; live for the setting). Read `/config` before planning one.
22. **`--json-schema` hides the return.** With it, `.response` is bare JSON with two extra keys and
    no fenced block, so no return can be read (live). A launch never passes it.

## Old patterns

<details>
<summary>Behaviour of earlier releases, kept for an older install</summary>

- Before 1.1.12, a subagent that went idle without a final response sent an empty idle notice
  (changelog 1.1.12).
- Before 1.2.10, `branch` and `share` workspaces lived under `.system_generated/worktrees`
  (changelog 1.1.26, 1.2.10).
- Before 1.3.3, a `branch` or `share` subagent in a multi-repository workspace could silently work
  in the real checkout (changelog 1.3.3).
- On `agy` 1.1.22, a print-mode agent run without `--add-dir` wrote into
  `~/.gemini/antigravity-cli/scratch/` while claiming the working directory (observed).
- Changelog 1.1.12 says `agy agents` takes `--output-format`; on 1.3.5 the flag fails.

</details>

## Related

- [SKILL.md](../SKILL.md): the run checklist and the capability table these operations fill.
- [standing.md](../assets/standing.md): the standing text every agent receives in `Prompt`.
- [protocol.md](protocol.md): the spawn, the mid-run messages and the return this host carries.
- [isolation.md](isolation.md): the tiers, how a branch closes, and making a worktree yourself.
- [widgets.md](widgets.md): the views, as a widget in the app and as structured text in the CLI.
- [config.md](config.md): the settings and the models file's layering.
- [models.md](models.md): reading the model listings, offering them, and marking a stale pick.
- [models.json](../config/models.json): the tier for each role and the model for each tier.
- [ao.py](../scripts/ao.py): `package`, `packets`, `status`, `roster`, `check` and `config`.
- [xrun.py](../scripts/xrun.py): `models`, `launch`, `wait`, `result`, `resume` and `cancel` for
  agents run as `agy` processes.
- [git_lanes.py](../scripts/git_lanes.py): the preflight, whose `commits_not_on_remote_default`
  counts what a worktree based on the remote's default branch would miss.
