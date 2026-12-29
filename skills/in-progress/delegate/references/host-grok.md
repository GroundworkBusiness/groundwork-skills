# Grok Build host SOP

How an orchestrator running in Grok Build maps each host-neutral step of the skill to this host's
tools. It covers the `grok` terminal app, its headless mode (`grok -p` or `grok --prompt-file`) and
its ACP server (`grok agent`), which share one agent. Checked against `grok` 1.0.50; recheck a fact
before relying on it after an upgrade.

Each fact carries its source. **Schema** is a tool declaration Grok sent the model in a headless
run, read from that session's `tool_definitions.json`, not the model's own account. **Observed** is
behaviour seen in such a run, read from its session files under `~/.grok/sessions/`. **Live** is a
headless `grok` call made to check the process route. **Guide nn** is file nn of the user guide the
install ships in `~/.grok/docs/user-guide/`. **Source** is the public source, `xai-org/grok-build`,
read at an earlier release; it counts only where the guide or a run agrees. **Help** is
`grok --help` or a subcommand's help. **Docs** is the subagents or background-tasks page at
`docs.x.ai/build`, read as a summary.

## Contents

- How to tell you are on this host
- Operations
- Delivering the standing text and the task
- Models and effort
- Agents run as grok processes
- Your own agent types
- Isolation
- Watching and completion
- Resuming and correcting an agent
- Showing the run
- Running the skill's scripts and where a standalone skill is discovered
- Instruction files this host loads
- Traps
- Related

## How to tell you are on this host

- **The tools.** You hold `spawn_subagent`, `get_command_or_subagent_output`,
  `kill_command_or_subagent`, `monitor`, `scheduler_create`, `scheduler_list`, `scheduler_delete`
  and `workflow`, beside `run_terminal_command`, `read_file`, `search_replace`, `write`, `list_dir`,
  `grep`, `todo_write`, `search_tool`, `use_tool`, `enter_plan_mode`, `exit_plan_mode` and
  `ask_user_question` (schema). That set is Grok Build. Server-side tools such as `web_search` may
  be listed beside them without appearing in the schema.
- **Names drift; read the live schema.** The host renames tools and parameters per toolset: the
  live schema says `spawn_subagent` and `background` where guide 16 says `run_in_background`, and
  the source accepts `task` as another name of the same tool (schema, guide 16, source). Use the
  names your own schema gives. The spawn tool's description begins "Start a subagent that works on
  a task independently and reports back."
- **The system prompt** tells you to start subagents with `spawn_subagent` early in the work when
  the user explicitly asks for subagents (observed). A child's system prompt opens "You are a Grok
  Build subagent" (observed).
- **Three surfaces, one agent.** The terminal app, headless mode and the ACP server
  (`grok agent stdio|serve|headless|leader`, help) run the same agent. No signal inside a session
  that tells them apart was found.

## Operations

Each entry below is one row of the capability table in [SKILL.md](../SKILL.md).

### Spawn with standing text, task, model and effort

- **Tool:** `spawn_subagent` (schema), one call per agent. Its parameters:
  - `prompt`, required: "The full task prompt for the subagent to execute." Put the whole text
    `ao.py package` prints here (see the next section).
  - `description`, required: "Short description of the task (3-5 words)." Put the task's `agent`
    name first, such as `export-api builder`.
  - `background`, default true: the call returns at once with a `subagent_id`. Keep it true.
  - `cwd`: an existing folder the child works in. Set it to the task's `workdir`. It cannot be
    combined with `isolation: "worktree"`, and a resume ignores it (schema).
  - `isolation`: `"none"` or `"worktree"`. Leave it out; see "Isolation (a worktree per agent)".
  - `resume_from`: answers a finished agent; see "Resume a finished or parked agent by message".
  - `subagent_type`: an enum of the user's and plugins' agent types. Leave it out for a
    general-purpose subagent; see "Your own agent types".
- **Result:** "Subagent started in background.", then `subagent_id: <id>`, the description, and a
  note to read the result with `get_command_or_subagent_output` (observed). The `subagent_id` is
  also the child's own session id. Record it as the roster's `agent_id`.
- **Foreground form:** with `background` false the call waits for the child and returns its final
  message; several such calls in one message run together and you wait for all of them, and each
  stops waiting after 10 minutes while the child carries on (schema). Keep `background` true, so
  your turn ends and the chat stays free.
- **Built-in types cannot be named.** `general-purpose`, `explore` and `plan` exist as host types,
  but the enum holds only the user's and plugins' types, an omitted type is `general-purpose`, and
  an unknown type fails the call with the list of valid ones (schema, guide 16). Leave
  `subagent_type` out: a general-purpose child has every tool kind (guide 16).
- **No model and no effort per spawn.** The live schema has neither (schema). The source defines a
  `model` parameter, and guide 16 says `[features] subagent_model_inheritance` hides it when every
  model in the picker is an xAI model. A child runs on your model: an observed child's
  `effective_model_id` was the parent's, although its agent file named another model (observed).
  Effort comes from the agent type's `effort`, then a role's or a persona's `reasoning_effort`, then
  the parent (guide 16); an agent file's `effort` took effect in the observed run. An agent that
  needs a model or an effort of its own runs as a `grok` process; see "Agents run as grok
  processes".
- **Access:** a general-purpose child has every tool kind and shares your sandbox profile, MCP
  servers, skills and permissions (schema; observed: the child's `sandbox_profile` matched the
  parent's). A task's `access` holds by instruction, except the sandbox profile, which the kernel
  holds for the whole `grok` process, children included (guide 18). Say so in `held_by`, such as
  "Every agent is a general-purpose subagent with the orchestrator's tools and sandbox profile, so
  tools, read paths and network use hold by instruction."
- **Limits:** depth one. "Only the top-level session spawns subagents", and the maximum nesting
  depth is one (guide 16); an observed child held no `spawn_subagent`. Set every native task's
  `layers_below` to 0. `subagents.max_concurrent` caps concurrent subagents and
  `subagents.limit_behavior` (`queue` or `fail`) says what happens over the cap (guide 26); no
  default is documented beyond `subagents.sampling_limit`, 32 concurrent model calls (guide 05).
- **Chat forks:** the spawn takes no fork, and a subagent "starts with a new conversation and does
  not see yours" (schema). Plan every task with `fork` false and carry the context in the task or a
  packet.
- **Fallback:** standing text and task both in `prompt`, which is how this host carries them
  anyway. For a model or an effort of its own, one `grok` process per agent through `xrun.py`.

### Parent to child message

- **Tool:** `send_subagent_message`, **off by default.** The observed root held no messaging tool;
  `GROK_ACTIVE_AGENT_MESSAGES` or `[features] active_agent_messages` turns it on (guide 16).
- **When it is on** (guide 16, not observed): the root may message a subagent it owns. An idle
  subagent wakes with the message as its next turn; for a running one, `delivery` is `steer` (the
  default, which joins the current turn at its next safe point), `queue` or `interject`. Each sender
  and target pair holds at most 4 messages in flight, and a sender sends at most 32 per attempt;
  over either limit the call returns `QuotaExceeded`.
- **For the user:** the terminal app's framed view of a child only observes it (guide 16).
- **What to do:** plan without it. Answer a parked agent through `resume_from`. When the user wants
  to correct running agents, name `[features] active_agent_messages = true` as the opt-in, and
  treat its delivery as unverified until a run shows it.
- **Fallback:** answer at resume.

### Child to parent message mid-run

- **None reaches you.** "A child whose parent is the root session cannot message the root"
  (guide 16), and an observed child held no messaging tool and no `ask_user_question`. A subagent
  "cannot ask the user questions" (schema).
- **`report_to`:** `null` for every agent on this host, subagent or process. Notices fold into the
  return.
- **Fallback:** notices fold into the return; thresholds come from status files.

### Resume a finished or parked agent by message

- **Mechanism:** a new `spawn_subagent` with `resume_from` set to the agent's last `subagent_id`.
  "The new subagent continues the previous one's raw transcript with the new task prompt
  appended." The source subagent "must be completed (not running) and belong to the current
  session", and the new one gets a new id while keeping the full transcript and tool state (schema).
- **What carries over:** transcript, tool state and model. The system prompt and tools are
  re-rendered from the current agent definition, so the source must have the same agent type
  (guide 16).
- **Every completion names the handle:** the output ends with a `<subagent_result>` block that
  gives the `subagent_id` and `resume_from="<id>"` (observed).
- **Answer a parked agent:** append the answer to its `spawn_file`, then spawn with `resume_from`
  its last id, `description` its agent name, and `prompt` the answer message: first line
  `Answer to <ask id>: <decision>`, then the `answer` as one fenced json block. Record the new id as
  `agent_id`; the old one is spent.
- **This session only.** A subagent from an earlier session cannot be resumed this way. Each child
  is a full session under `~/.grok/sessions/`, so `grok -r <child id>` may reopen one from a new
  process (unverified).
- **Fallback:** respawn with the prior return as context.

### Completion notice

- **Pushed when you are idle or between tool calls.** "You get a notification when it finishes, in
  a later tool result or in a new turn after your turn ends" (schema). The notice rides as a system
  reminder inside a later tool result, or opens a new turn with "While you were idle, N background
  subagent(s) completed:" and each child's output (source). Only clients that deliver system
  reminders wake the model this way (source). In the observed run the parent was already blocked in
  a wait when its child finished, so the push itself was not seen.
- **The wait tool:** `get_command_or_subagent_output` with `task_ids` (up to 20) and `timeout_ms`
  (0 to 3,600,000; 0 or omitted reads a snapshot). Several ids wait for **all** of them, never the
  first (schema, guide 20). The observed reply: `Status: completed`, `Duration`, `Exit Code`, then
  `=== Output ===` with the child's final text, a `<subagent_meta>` line and the `<subagent_result>`
  block.
- **Output cap:** a child's final text arrives inline up to 16,000 bytes; the rest sits in an
  `output_file` to read with `read_file` (source, schema). Keep returns short, as the protocol asks.
- **Fallback:** read status files at known moments.

### List live agents

- **No list tool** (schema). `scheduler_list` lists scheduled tasks only. The roster is the list:
  record every `subagent_id` at spawn, and read one agent's state with
  `get_command_or_subagent_output`, its id and `timeout_ms` 0.
- **Stop:** `kill_command_or_subagent` with `task_id`; "the tool succeeds if the task stopped or
  had already exited" (schema).
- **On disk:** each child has `subagents/<id>/meta.json` under your session folder, with its type,
  description, status, timings and `effective_model_id`, and a session folder of its own (observed).
- **For the user:** the terminal app's tasks pane (`Ctrl+G`) lists active and completed subagents
  and background commands with their status, and stops or opens one (guide 16, guide 20); `/tasks`
  prints a snapshot (docs). The agent dashboard lists top-level sessions only (guide 23).
- **Fallback:** roster plus status files.

### Isolation (a worktree per agent)

- **Parameter:** `isolation: "worktree"` (schema): "Worktree mode prevents the child's edits from
  affecting the parent workspace until explicitly merged." The worktree is kept after the child
  finishes, the result gives its path, and it lives under `~/.grok/worktrees/` (schema, source).
- **Its base and its way back are unverified.** The base commit and branch name were not observed,
  and merging back goes through an ACP extension method with an apply operation (guide 16,
  guide 17), not a tool the model holds (schema).
- **What to do:** plan subagents at tier `none`, or in a worktree you make yourself and pass as
  `cwd`; see "Isolation" below.
- **Fallback:** tier none: path-disjoint slices, the orchestrator commits.

### Inline widget

- **None.** No tool renders a widget (schema). The terminal app renders Markdown, and Mermaid when
  `[ui] render_mermaid` is `"on"` in `~/.grok/config.toml`; an ACP client renders as it chooses.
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

**On this host, put the whole printed text, unchanged, in `prompt`.** "A subagent starts with a new
conversation and does not see yours, so put everything it needs in the prompt" (schema).

**A child's system prompt is Grok's subagent prompt, not yours** (observed), so the standing text
arrives first in its task and wins by its own precedence section.

**What else a child loads:** the project instruction files when its type sets `agents_md: true`, as
every bundled type does (see "Instruction files this host loads"), the skill list, and your
connected MCP servers, announced to it as a system reminder (observed, guide 16).

**Other channels stay unused.** `--rules` and `--system-prompt-override` change a whole session's
system prompt (help), and a role's `prompt_file` or a persona's `instructions` shape a type
(guide 16). None reaches one spawn, and a persona that does not exist fails the spawn (guide 16).
Keep the standing text in `prompt`.

**Packets.** A packet travels in `prompt` with the rest of the spawn text, so the same packet
serves a run on any provider. This host names no transcript reader, so write each packet from your
own context.

**A process agent gets the same text.** `xrun.py launch` sends the saved spawn message, with a short
preamble telling the agent it runs detached, through `--prompt-file`; see "Agents run as grok
processes".

**Compaction.** A session compacts at `[session] auto_compact_threshold_percent` of its context, and
`/compact` compacts on request. `spawn_file` stays each agent's way back to its task.

## Models and effort

The models file, [config/models.json](../config/models.json), maps each role to a tier and each
tier to `providers.grok.<tier>.model` and `.effort`. Both ship as `null`. This host's harness key
is `grok`. A tier's `model` takes one of two kinds of value, and the kind decides how that tier's
agents run:

- **`null`: the session's own model.** The tier's agents spawn as subagents on your model and
  effort. Keep every tier `null` unless the user asks for another model.
- **A model `xrun.py models --harness grok` lists: a process on that model.** The tier's agents run
  as `grok` processes with that model and the tier's `effort`; see "Agents run as grok processes".

Effort and the rest:

- **Effort goes with a listed model.** No spawn takes an effort, so a tier's `effort` applies to its
  process agents only. With `model` `null`, leave `effort` `null` too.
- **Session level:** `grok --model` and `--reasoning-effort` (alias `--effort`) for one session
  (help), and `[models] default` and `default_reasoning_effort` in `~/.grok/config.toml`.
- **The listed default and the configured default can differ.** `grok models` can name one default
  while `config.toml` sets another (live), so an unpinned process could run either.
  `xrun.py launch` always passes `--model`.
- **Record what you requested.** For a subagent: the roster's `model` and `effort` `null`, and
  `agent_type` `general-purpose` or the type that ran. For a process: `model` the listed id,
  `effort` the effort passed, `agent_type` `null`, and `route` as `grok:<listed id>`, with the model
  proof beside it as "The model proof" below says.

## Agents run as grok processes

An agent that needs a model or an effort of its own runs as one detached headless `grok` process,
launched by [xrun.py](../scripts/xrun.py). The process speaks the same protocol as a subagent: the
same standing text, task and return, and a status file of its own. Its route is
`grok:<model>@<effort>`, with `<model>` the listed id.

### When to use it

- **A model or an effort for one agent.** The spawn takes neither, so any model or effort other than
  the session's runs as a process.
- **A sandbox profile of its own.** Every subagent shares your profile; a process carries its own,
  such as `workspace` for a writer while your session runs without one.
- **A subagent that failed mechanically,** such as on a rate limit, may be relaunched as a process
  on another listed model, under "Failover" below.
- **Where it runs.** `xrun.py launch`, `wait`, `result`, `resume` and `cancel`, and with them this
  route, need macOS or Linux and refuse on Windows; there, run them inside WSL. `ao.py`,
  `xrun.py models` and native subagents run on Windows, the scripts with `py -3` in place of
  `python3`.
- **A stored sign-in.** `xrun.py launch` passes the process only an allowlist of environment
  variable names and no credential variable. Sign the CLI in with `grok login` (help), which stores
  its own credentials, before planning a process agent: a key held only in your shell's
  environment, such as one a custom model's `env_key` names, never reaches the process. `grok models`
  names the sign-in on its first line (live).

### Discovering the models

- **`python3 <skill folder>/scripts/xrun.py models --harness grok`** runs `grok models`, plain text
  with no JSON flag, for the ids, and reads `~/.grok/models_cache.json` for each model's label, its
  `info.reasoning_efforts[].id` and its default `info.reasoning_effort`. It leaves out a model whose
  `info.hidden` is true and reads nothing else from an entry, which also holds credential slots. No
  model call, and it takes under a second (live).
- **Efforts differ by model.** Offer each model only the efforts its own entry lists (live: three
  models listed `xhigh`, `high`, `medium` and `low`, a fourth only `high`, `medium` and `low`). A
  custom model from `config.toml` may list with no cache entry; its effort is free text.
- **Show the listing's age.** Whether `grok models` refreshes the cache is unsettled: one run left it
  untouched and another refreshed it (live). Put the cache's `fetched_at` beside the list.
- **No list is stored.** The skill ships none; the listing is the only source, read at plan time.
- **A saved pick today's listing lacks** shows `stale: not listed by grok today` in the plan.
  Propose the nearest listed model and let the user's go decide. How `grok` answers an unknown
  `--model` is unverified, so a stale pick always reaches the user before any launch.

### Launching

Set the task's `transport` to `cli`, `harness` to `grok` and `report_to` to `null`: the process has
no channel back while it works, so its notices fold into its return and its asks travel as a parked
return. A process agent's task, with every path absolute and the run's folder under `/tmp`:

```json
{"schema_version": 1, "kind": "task", "agent": "export-api", "roles": ["builder"],
 "objective": "Ledger entries can be exported as CSV for a date range through GET /export.",
 "scope": ["/home/dev/projects/ledger-worktrees/export-api/src/ledger/export"],
 "done_when": [{"check": "cd /home/dev/projects/ledger-worktrees/export-api && python3 -m pytest tests/test_export.py -q", "expect": "0 failed"}],
 "ground": ["/home/dev/projects/ledger/docs/export-spec.md"], "threshold": "export endpoint returns CSV",
 "tier": "ephemeral", "workdir": "/home/dev/projects/ledger-worktrees/export-api", "branch": "feature/export-api",
 "may_commit": true, "transport": "cli", "harness": "grok", "report_to": null,
 "status_file": "/tmp/ao-2026-10-02-csv-export/status/export-api.jsonl",
 "task_file": "/tmp/ao-2026-10-02-csv-export/tasks/export-api.json",
 "spawn_file": "/tmp/ao-2026-10-02-csv-export/tasks/export-api-spawn.md",
 "ao_script": "/home/dev/skills/SKILL_NAME/scripts/ao.py"}
```

Package it with `ao.py package TASK_FILE --out SPAWN_FILE` as for any agent, then run:

```text
python3 <skill folder>/scripts/xrun.py launch --harness grok --task-file TASK_FILE --model MODEL [--effort EFFORT] --fs read-only|workspace-write --connectors-live
```

`launch` makes the run's folder, `<ao run folder>/xrun/<agent>-<n>/`, writes the spawn message plus
the detached preamble there as `prompt.md`, starts the process in a session of its own, prints the
`route_id` and `run_dir`, and returns at once. `--dry-run` prints the command line and starts
nothing. `xrun.py` passes `--effort` to `grok` as `--reasoning-effort`; leave it out to run at the
model's default effort. For a writer the command line is:

```text
grok --prompt-file RUN/prompt.md --verbatim --session-id UUID --cwd ROOT --model MODEL [--reasoning-effort EFFORT] --output-format json --sandbox workspace --no-subagents --always-approve
```

A reader runs with `--sandbox read-only` and `--allow "Bash(python3 AO_SCRIPT *)"` in place of
`--sandbox workspace` and `--always-approve`. `ROOT` is the task's `workdir`, `RUN` the run's
folder, `UUID` a session id the launcher mints, and `AO_SCRIPT` the task's `ao_script`. Under
`--sacrificial`, `ROOT` is a copy of the `workdir` at `RUN/root`: the launch moves the
task's path fields inside the workdir to the copy, leaves the status file and free text as written
under one line mapping the original folder to the copy, saves the moved task and message in `RUN`
for recovery, and refuses a `workdir` that is not the absolute path of an existing
folder.

- **`--prompt-file` with `--verbatim`** sends the message as written (live).
- **`--no-subagents`** goes on when the task's `layers_below` is 0. A process is a top-level session
  and could otherwise spawn subagents of its own.
- **Never `--json-schema`.** With it, a run can answer in a single model call without running the
  tool it was asked to run, report the write as done, and drop the fenced block (live). `xrun.py`
  refuses it.
- **`--connectors-live` on every launch.** Show `connectors live` on the agent in the plan; the
  launch refuses without the flag (see "Containment"). A writer passes `--fs workspace-write` and
  a reader `--fs read-only`, each with the profile "Containment" names.

### The run folder: under /tmp for a writer

The `workspace` profile writes the process's working folder, `~/.grok/`, `/tmp`, `/var/tmp` and
the system's per-user temporary folder, and nowhere else (guide 18), and `xrun.py` passes no extra
folder for the status file. So:

- **Make the run's folder under `/tmp`** for any run with a `grok` writer, such as with
  `mktemp -d /tmp/ao-XXXXXX`, and keep every task, spawn and status file in it. A writer under
  `workspace` appended to its status file there (live; `/tmp` resolves to `/private/tmp` on macOS,
  and the append landed all the same).
- **`xrun.py launch` refuses a `grok` writer whose status folder lies elsewhere.** With
  `--fs workspace-write`, it resolves the folder of the task's `status_file` with `realpath`, and the
  write roots the same way: the launch root (the task's `workdir`, or the copy `--sacrificial`
  makes), `/tmp`, `/var/tmp` and `$TMPDIR`. When the status folder lies under none of them it exits
  2 with one line on stderr naming the fix: put the run folder under `/tmp`.
- **A reader is not checked,** since no read-only process agent gets a threshold.

### Containment

What a launch asks for, and what the run records as achieved in the roster's `containment`:

| | On this host | Record |
|---|---|---|
| Writable | `--sandbox workspace --always-approve`: writes the working folder, `~/.grok/`, `/tmp`, `/var/tmp` and the per-user temporary folder (guide 18); the status append ran (live) | `filesystem`: `workspace` |
| Read-only | `--sandbox read-only --allow "Bash(python3 AO_SCRIPT *)"`: the allow rule let the status append run headless without `--always-approve`, and the append landed under `/tmp`, which the profile grants (live). A write outside `~/.grok/` and the temporary folders was refused with `Operation not permitted` (live, macOS) | `filesystem`: `read-only` |
| Connectors | No per-run switch is proven. `grok mcp` manages only the servers in `config.toml`, and servers from Claude-compatible config files load regardless (live). Show `connectors live` on every `grok` process agent in the plan, and pass `--connectors-live` once the user's go covers it. `launch` refuses a `grok` launch without the flag: exit 2, with one line on stderr naming the fix | `tools`: `connectors live` |
| Environment | An allowlist of variable names, never your environment, and no credential variable: the CLI signs in with the login it stores | `env` as the launch records it |
| Nesting | `--no-subagents` when the task's `layers_below` is 0 | |

- **A reader writes only `~/.grok/` and the temporary folders.** The `read-only` profile grants
  those (guide 18) and refused a write elsewhere (live). Keep what a reader must not change out of
  them, and give it no threshold: its progress is its return.
- **`--always-approve` only beside a sandbox profile.** A writer needs it, since nobody answers a
  detached prompt, and the profile holds the line, so it is containment and not a bypass. `xrun.py`
  never builds a bypass flag.
- **Instructions are advice; the profile is the containment.** A child told "Call no tools" ran a
  shell command that listed environment variable names (observed), and a user's
  `~/.grok/config.toml` may set `[ui] permission_mode = "always-approve"`, which approves every tool
  without the flag. Every launch carries a sandbox profile.
- **The profile covers the whole process.** Any subagent a process spawns shares it, and on macOS
  the profile does not block a child's network (guide 18).
- **Access.** A process holds this host's full toolset, connectors included, so write in `held_by`
  that its tools, read paths and network hold by instruction, and that its filesystem holds by its
  sandbox profile.

### Status files and thresholds

- **A writer's status file sits in the run's folder under `/tmp`,** which its profile writes. The
  run's own launch folder needs no write from the agent.
- **A reader gets no threshold.** Plan its progress as its return. When its sandbox denies an
  append, the agent notes that in its return and carries on; a denied append never parks it.
- **The launcher never writes the agent's status file;** the agent is its only writer.

### Watching

`python3 <skill folder>/scripts/xrun.py wait RUN_DIR... --any` exits the moment any listed run
ends and prints that run's `route_id`, `run_dir` and `state`. `RUN_DIR` here and below is the
absolute `run_dir` that `launch` printed and the agent's roster row records, the launch folder
`RUN` above; a bare `route_id` works only with `--run-folder` naming the ao run folder, the one
that holds `xrun/`. Hold the wait with one `monitor` on that command: `monitor` turns each line
a command prints into a notification (schema). Read that run, then start a new `monitor` on the
rest. Whether a monitor's notification wakes an orchestrator that has ended its turn is unverified;
where it does not, set one `scheduler_create` with `recurring: false` as a deadline, whose result
arrives in a new turn after yours ends (schema, guide 20), and run the wait with a short `--timeout`
when it fires. Say in the plan which one the run uses.

### Reading the result

`python3 <skill folder>/scripts/xrun.py result RUN_DIR` reads the process's one JSON object: `.text`
holds the final text, `.sessionId` the session a resume names (record it as `provider_session_id`),
`.usage` the tokens, `.modelUsage` the model that ran with its cost, `.total_cost_usd` the run's
cost, and `.stopReason` and `.num_turns` how it ended (live). A successful run carries no `error`
key, so a missing key means no error. The shape of a result on an error is undocumented: judge such
a run by the failure class `xrun.py result` names. `.text` can hold a subagent's output as well as
the agent's own (observed), so the return is the last fenced json block whose object has
`"kind": "return"`. It checks the return with `ao.py check`, checks that each path in `files`
exists, and names a failure class when no valid return came back: `rate_limit`, `auth`, `exit`,
`no_return`, or `lost` when the process is gone without an exit record.

### The model proof

The key of `.modelUsage` names the model that ran. The billed id may carry a `-build` suffix: a run
that asked for `MODEL` was billed as `MODEL-build` (live), an id the listing lacked.

- **Record the route as `grok:<listed id>`,** the model you requested, as `xrun.py` records it in
  `launch.json`. A route built from the billed key would read as stale against the next listing.
- **Write the `.modelUsage` key beside it as the model proof,** such as
  `grok:MODEL (billed as MODEL-build)`.

### Answering a parked process agent

Append the answer to the agent's `spawn_file`, write the `answer` JSON to a file, and run
`python3 <skill folder>/scripts/xrun.py resume RUN_DIR --answer-file FILE`. It sends
`Answer to <ask id>: <decision>` plus the answer as one fenced json block as
`grok --prompt-file ANSWER --verbatim -r ID --cwd ROOT` with the launch's other flags, never with
`--session-id`, which names a new session only (help). The agent wakes in its own session with its
context (live: the resume answered from the first turn's context under the same session id). The
resume is a new run with its own `route_id` and `run_dir`; record both on the agent's row, and
monitor and read the new `run_dir`.

### Stopping

`python3 <skill folder>/scripts/xrun.py cancel RUN_DIR` stops the run's process. A process agent
runs in a session of its own, not as your subagent, so the roster is its list.

### Quota and usage

- **The account the CLI is signed in to pays.** `grok models` names the sign-in on its first line
  (live). Name that account in the roster's `quota`.
- **Usage is tokens and cost.** `.usage` carries input, cached, output, reasoning and total tokens,
  and `.modelUsage` and `.total_cost_usd` carry the cost (live). When the cost is partial or the
  usage incomplete the CLI leaves the cost fields out: "Absence means unreported or incomplete,
  never free" (guide 14). Show a dash, never zero.
- **One session's spend, at no cost:** `grok usage SESSION_ID` prints JSON with the session's
  tokens, cost per turn and the model that ran (live). It reads one session, never the account's
  remaining quota.

### Failover

Only a mechanical failure is eligible: a rate limit or exhausted quota, an expired sign-in, an exit
or error with no return, a clean exit with no output, a lost process, or a return whose `files` are
missing or empty. Propose one relaunch on the next route and launch it on the user's go; nothing
retries on its own. On this host the next route is another listed model. Containment never loosens
on the hop, and the new row records `failover_of`. A `blocked`, `partial` or valid `done` return is
never failed over. A subagent retries a rate-limited call on its own first, up to
`subagent_rate_limit_max_attempts` times, 8 by default and 32 at most (guide 26).

## Your own agent types

The spawn takes an agent type, so `agents.own_agents` and `role_agents` apply here
([config.md](config.md)). With `own_agents` off, leave `subagent_type` out and every agent runs as
`general-purpose`.

**Where definitions come from** (guide 16): `.grok/agents/` and `~/.grok/agents/`, the
Claude-compatible folders `.claude/agents/` and `~/.claude/agents/`, and each installed plugin's
`agents/` folder. `grok inspect` lists the session's agent types at no cost (live). With `own_agents`
`project`, offer the types defined in the project's own `.grok/agents/` and `.claude/agents/`; with
`machine`, every type the `subagent_type` enum shows.

**Format.** Markdown with YAML frontmatter; the body is the prompt. Keys include `name`,
`description`, `prompt_mode`, `capability_mode`, `permission_mode`, `tools`, `disallowed_tools`,
`effort`, `model`, `max_turns`, `isolation`, `background`, `agents_md`, `mcp_servers` and
`mcp_inheritance` (source; the bundled files spell them in snake case). A type's
`capability_mode` is `read-only` (no edits, no shell), `read-write` (no shell), `execute` (no edits)
or `all` (guide 16); a `read-only` or `read-write` type cannot run `ao.py status append`.

**Files written for another harness load in part.** An observed type read from a Claude-format agent
file kept `write` and `search_replace` although its `tools` and `disallowedTools` left them out, ran
on the parent's model although it named another, and applied its `effort` (observed). Its tool list
narrows nothing, so `held_by` says its tools hold by instruction.

**Inline types for a headless orchestrator.** `--agents <JSON>` defines types for one headless
session without writing files, keyed by name, each value an agent definition (help, guide 14); it
has not run live.

**The fit check.** A type fits an agent only when all of these hold:

- its `capability_mode` is `all` or unset, so it keeps `run_terminal_command` for the status file
  and `ao.py`, and a file-writing tool when the slice writes;
- its `isolation` default is `none` or unset, and its `background` default is true or unset;
- its body leaves room for the standing text: pass over a type that fixes its own output format or
  forbids asking. When you cannot tell, leave `subagent_type` out.

**Read the type back.** An observed parent passed a different `subagent_type` from the one it was
told to use (observed). Read the type from the spawn result or the child's `meta.json`, and record
the type that ran as `agent_type`.

## Isolation

- **Subagents get tier `none` by default.** `isolation` defaults to `none` (schema), so children
  share your folder, or the `cwd` you pass, and edits one makes are visible to the others at once.
- **`isolation: "worktree"` stays unused until checked.** Its base commit, branch name and the way
  its work comes back are unverified.
- **Ephemeral and session tiers, self-made.** Create the worktree yourself with `git worktree add`,
  naming its base as [isolation.md](isolation.md) says, point the task's `workdir`, `scope` and
  checks into it, and spawn the agent with `cwd` set to it.
- **Make the worktree where your sandbox profile writes.** A profile covers the whole `grok`
  process and every child, and a session cannot relax it once started (guide 18). Under
  `workspace`, a worktree outside your working folder and the temporary folders is read-only to
  your children, and so is a repository's `.git` folder outside them, which a commit writes. With
  no profile, the default (guide 18), any folder works.
- **The profiles** (guide 18): `workspace` writes the working folder, `~/.grok/`, `/tmp`, `/var/tmp`
  and the per-user temporary folder; `read-only` writes `~/.grok/`, `/tmp` and `/var/tmp`; `strict`
  writes the working folder, `~/.grok/sessions`, `/tmp` and `/var/tmp`. Custom profiles live in
  `~/.grok/sandbox.toml` or `.grok/sandbox.toml`.
- **Every containment check here ran on macOS,** under `workspace` and `read-only`. On Linux, and
  for `strict`, treat a profile as unconfirmed until a run shows it.
- **A whole session in a worktree.** `grok -w` starts a session in a worktree of its own (help),
  and `grok worktree create` starts one from `HEAD` with uncommitted changes copied over
  (guide 17). That separates the run from your checkout, not the agents from each other.
- **The base of a new worktree.** The preflight of [git_lanes.py](../scripts/git_lanes.py) reads git
  alone; when you create a worktree yourself, name its base.

## Watching and completion

- **Let completion notify.** End the turn after spawning; each completion arrives as a system
  reminder or opens a new turn.
- **Keep the multi-id wait for a whole stage.** `get_command_or_subagent_output` returns when every
  listed id finishes, never the first (guide 20). Block on it only when the next step needs the
  whole stage; otherwise let completion push.
- **A deadline without polling:** one `scheduler_create` with `recurring: false`. Its prompt runs in
  a detached background subagent, and the result arrives in a new turn after yours ends (schema,
  guide 20).
- **Process agents:** one `monitor` on `xrun.py wait RUN_DIR... --any`; see "Agents run as grok
  processes", "Watching".
- **Read thresholds from status files** with `ao.py status read FILE --threshold TEXT`.
- **Approvals a child needs.** A child cannot ask the user and runs on the session's permissions
  (schema). Whether its permission request reaches the user under a prompting mode is unverified,
  so slice the work so children need no new approval, and run approval-gated steps yourself.
- **Cancelling your own turn.** `ui.cancel_subagents_on_turn_cancel` (`ask`, `always_stop` or
  `always_continue`) decides whether your children stop with it (guide 26).
- **A headless orchestrator.** `grok -p` waits after its first turn for background subagents, up to
  the hidden `--background-wait-timeout`, 600 seconds by default, unless `--no-wait-for-background`
  is passed (source). Run work longer than that from the terminal app, or set a longer timeout.

## Resuming and correcting an agent

- **Answer a parked agent:** a new `spawn_subagent` with `resume_from` its last id, as "Resume a
  finished or parked agent by message" says. Write the first line as
  `Answer to <ask id>: <decision>`, then any packet the answer carries, then the `answer` as one
  fenced json block, last. Append every answer to the agent's `spawn_file` first.
- **A request** arrives in a parked return, since no child can message you mid-run. Answer it the
  same way, with the first line `Answer to request <request id>: <decision>` and the `answer` with
  `request_id` set.
- **Correct a running agent:** with `send_subagent_message` off, let it finish or stop it, then
  resume it from its last id with the correction.
- **Stop:** `kill_command_or_subagent` with its id; for the user, the tasks pane.
- **Transcripts:** each child's session folder under `~/.grok/sessions/` holds `updates.jsonl`,
  `chat_history.jsonl`, `system_prompt.txt` and `tool_definitions.json`, and `grok export` writes a
  session as Markdown (help). Leave them unread except to diagnose a failure, as the skill's
  standing rules say.
- **A process agent:** answer it with `xrun.py resume RUN_DIR --answer-file FILE` and stop it with
  `xrun.py cancel RUN_DIR`; see "Agents run as grok processes".

## Showing the run

- **Every surface:** render every view as structured text, as [widgets.md](widgets.md) describes.
  Mermaid renders in the terminal app when `render_mermaid` is on. The tasks pane (`Ctrl+G`) shows
  the user each subagent's state, elapsed time and id beside your text (guide 16).
- **The `config` view on this host.** `agents.max_layers` takes at most 1 here, since a subagent
  holds no spawn tool. Keep the `agents.own_agents` row: the setting applies (see "Your own agent
  types").
- **The `roles` view on this host.** The `grok` tab's model control offers `host default`, which
  stores `null` and keeps the tier's agents as subagents on the session's model; then each model
  `xrun.py models --harness grok` lists today, which runs that tier's agents as processes. The
  effort control follows the model: for `host default` it holds `host default` alone, tagged
  `session only`; for a listed model it offers the efforts that model's entry lists, its default
  marked, or a free-text field for a model the cache does not describe. A save stores the model id in
  `model` and the effort in `effort`. A saved model today's listing lacks shows
  `stale: not listed by grok today`. [models.md](models.md) says how the listing is read and offered.

## Running the skill's scripts and where a standalone skill is discovered

**Discovery** (guide 08): `./.grok/skills/`, `<repository root>/.grok/skills/`, `~/.grok/skills/`,
the Claude-compatible `./.claude/skills/` and `~/.claude/skills/`, `./.cursor/skills/` and
`~/.cursor/skills/`, `.agents/skills/` at each level, and the folders `[skills] paths` names in
`config.toml`. Plugins come from `.grok/plugins/`, `~/.grok/plugins/` and `--plugin-dir`, and plugins
installed for Claude-compatible tools load too. `grok inspect` lists every skill, plugin, agent type,
hook and MCP server the session sees, at no cost (live).

Install this skill by placing its folder at `~/.grok/skills/<name>`, where `<name>` is the `name` in
this skill's [SKILL.md](../SKILL.md) frontmatter, or at `.grok/skills/<name>` for one repository.

**The skill's folder.** When Grok loads a skill it wraps it in a `<skill>` element whose `path`
names the file, expands `${SKILL_DIR}` in its body, and rewrites its relative Markdown links to
absolute paths (source). The folder holding that `SKILL.md` is the skill's folder.

**Running scripts.** Run every script by absolute path, such as
`python3 <skill folder>/scripts/ao.py config` or
`python3 <skill folder>/scripts/xrun.py models --harness grok`, pass output paths as absolute
arguments, and set each task's `ao_script` to `<skill folder>/scripts/ao.py`. On Windows, run
`ao.py`, `git_lanes.py` and `xrun.py models` with `py -3` in place of `python3`; the other `xrun.py`
verbs need macOS or Linux, or WSL on Windows.

**The run's files.** Make one folder for the run under `/tmp`, such as with
`mktemp -d /tmp/ao-XXXXXX`: every sandbox profile writes `/tmp` (guide 18), and a `grok` writer
launched as a process needs its status file there (see "The run folder: under /tmp for a writer").
On Windows, where only native subagents run, use the system temporary folder.

**Commands that spend nothing:** `grok models`, `grok inspect`, `grok usage SESSION_ID`,
`grok mcp list` and `grok worktree list` (live).

## Instruction files this host loads

- **Names, in each directory** (guide 12): `AGENTS.md`, `AGENT.md`, `Agents.md`, `CLAUDE.md`,
  `Claude.md` and `CLAUDE.local.md`; every matching file loads. With Claude compatibility on, the
  default (live, `grok inspect`), `.claude/CLAUDE.md` and `.claude/CLAUDE.local.md` at each level and
  the files in `~/.claude/` load too.
- **Rule folders** (guide 12): `.grok/rules/`, `.claude/rules/` and `.cursor/rules/` in each
  directory, the same three under your home folder, and the folders `[paths] extra_rule_dirs` names.
- **The walk:** home rules first, then every directory from the repository root down to the working
  folder; outside a git repository, the working folder only (guide 12).
- **Trust:** loading them at startup requires folder trust, given interactively or with the hidden
  `--trust` flag (guide 12, source).
- **Name no run file after one of them, in any case,** and keep run files outside every rules
  folder. `ao.py package --out` and the packet-name rule refuse the names hosts load as project
  instructions; a notes file or any other file the run writes gets no such check.

## Traps

Each fails silently or looks like success.

1. **Instructions are advice.** A child told "Reply with exactly one word. Call no tools." ran a
   shell command that listed environment variable names before answering (observed). Run every
   agent inside a sandbox profile where its writes matter, and give it the narrowest task.
2. **The parent may pass another type.** An observed parent told to use one agent type passed
   another (observed). Read `subagent_type` back from the result or `meta.json`.
3. **Built-in types are not in the enum.** `explore` and `plan` cannot be requested; leave the field
   out for `general-purpose`.
4. **Depth one.** Children hold no `spawn_subagent`; every native task's `layers_below` is 0.
5. **No message channel either way by default.** `send_subagent_message` is off, and a child of the
   root can never message it. Answers travel through `resume_from`.
6. **A resume makes a new id,** and needs a completed source of the same type in this session.
7. **The multi-id wait waits for all.** There is no wait for the first of several.
8. **No per-spawn model or effort** in today's schema, though the source and guide describe a
   hidden `model` parameter. Check the live schema before relying on either.
9. **Agent files written for another harness load in part.** Their tool lists do not narrow, their
   `model` falls back to the parent's, and every file in `~/.claude/agents/` and every installed
   plugin's agents appear in the `subagent_type` enum.
10. **Hooks and permissions from Claude-compatible settings run here.** An observed headless run ran
    the user's prompt-submit hook and installed plugins' session hooks, and `grok inspect` lists
    permissions from `~/.claude/settings.local.json` and MCP servers from `~/.claude.json` (live).
11. **The bundled README lags.** `~/.grok/README.md` names the older tools `task`, `kill_task` and
    `get_task_output`, a `--subagents` flag, and says `-s` creates or resumes a session. The live
    schema, the guide and `grok --help` give `spawn_subagent`, `kill_command_or_subagent`,
    `get_command_or_subagent_output`, `--no-subagents`, and `-s` for a new session only. Cite the
    guide and the schema.
12. **The docs disagree on `explore`.** The docs page says it has no shell; guide 16 and the bundled
    `explore` type say it runs shell commands.
13. **A headless `.text` can hold a child's output.** An observed parent's `.text` held its child's
    reply although its own message stream did not. Take the return as the last fenced json block,
    never the whole text.
14. **A config can approve every tool.** A `~/.grok/config.toml` with
    `[ui] permission_mode = "always-approve"` runs a detached `grok` with approvals on, with or
    without `--always-approve`. Containment comes from `--sandbox`, never from the instructions.
15. **The listed default can differ from the configured one.** Pass `--model` on every process
    launch.
16. **`--json-schema` reports work that never ran.** With it, a run can skip the tool it was asked
    to run and report success (live). A launch never passes it.
17. **A reader under `read-only` still writes the temporary folders.** The profile grants
    `~/.grok/`, `/tmp` and `/var/tmp` and refused a write elsewhere (live), so a read-only process
    agent can still change files under `/tmp`. Keep anything a reader must not change out of those
    folders, and give it no threshold.
18. **A writer's status folder outside the profile.** The `workspace` profile grants no write
    outside the working folder, `~/.grok/` and the temporary folders (guide 18), so an append there
    would fail inside the agent's run. `xrun.py launch` refuses such a launch up front. Keep the
    run's folder under `/tmp`.
19. **Every agent spends the account.** Each subagent and each process bills the account the CLI is
    signed in to, and the cost fields drop when usage is incomplete (guide 14).

## Related

- [SKILL.md](../SKILL.md): the run checklist and the capability table these operations fill.
- [standing.md](../assets/standing.md): the standing text every agent receives in `prompt`.
- [protocol.md](protocol.md): the spawn, the mid-run messages and the return this host carries.
- [isolation.md](isolation.md): the tiers, how a branch closes, and making a worktree yourself.
- [widgets.md](widgets.md): the views, rendered here as structured text.
- [config.md](config.md): the settings and the models file's layering.
- [models.md](models.md): reading the model listings, offering them, and marking a stale pick.
- [models.json](../config/models.json): the tier for each role and the model for each tier.
- [ao.py](../scripts/ao.py): `package`, `packets`, `status`, `roster`, `check` and `config`.
- [xrun.py](../scripts/xrun.py): `models`, `launch`, `wait`, `result`, `resume` and `cancel` for
  agents run as `grok` processes.
- [git_lanes.py](../scripts/git_lanes.py): the preflight, whose `commits_not_on_remote_default`
  counts what a worktree based on the remote's default branch would miss.
