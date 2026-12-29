# Codex host SOP

How an orchestrator running in Codex maps each host-neutral step of the skill to this host's tools.
It covers the Codex CLI and the Codex bundled inside the ChatGPT desktop app. Recheck these facts
after a Codex upgrade.

## Contents

- How to tell you are on this host
- Operations
- Delivering the standing text and the task
- Models and effort
- Agents run as processes
- Isolation
- Watching and completion
- Resuming and correcting an agent
- Showing the run
- Running the skill's scripts and where a standalone skill is discovered
- Traps
- Related

## How to tell you are on this host

- **The provider.** Your tools include `spawn_agent`, either as a direct tool in the `collaboration`
  namespace or, on some models, only inside `functions.exec` as `tools.multi_agent_v1__spawn_agent`.
  That is Codex.
- **The surface.** The ChatGPT desktop app (bundle id `com.openai.codex`) bundles its own Codex binary
  at `Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex`, separate from the `codex` CLI
  on PATH, and the two versions can differ. Their multi-agent tool definitions were identical in the
  versions checked, so the operations below hold on both unless an entry says otherwise.
- **The multi-agent tool surface, v1 or v2.** Codex ships two sets of multi-agent tools. Detect which
  one this session has before writing any task; the first entry under "Operations" says how.
- **No multi-agent tools.** A Codex session whose model has neither form of `spawn_agent` has
  sub-agents off (inferred, not observed). The skill still runs there: every agent runs as one `codex exec` process, as
  "Agents run as processes" says.

## Operations

Each entry below is one operation of a run, as [SKILL.md](../SKILL.md) uses it, with the fallback
for where this host lacks it. Every entry depends on the tool surface, so detect it first.

**Detect the tool surface from the tool names present.**

| Surface | Tools present |
|---|---|
| v2 | `spawn_agent` (input `task_name`, `message`, `fork_turns`), `send_message`, `followup_task`, `wait_agent`, `list_agents`, `interrupt_agent`, as direct tools in the `collaboration` namespace |
| v1 | `spawn_agent` (input `message` or `items`, `fork_context`), `send_input`, `resume_agent`, `wait_agent`, `close_agent`; on models whose `tool_mode` is `code_mode_only`, these exist only inside `functions.exec`, as `tools.multi_agent_v1__<name>(...)` |

- `send_message`, `followup_task` or `list_agents` present: v2.
- `send_input`, `resume_agent` or `close_agent` present, directly or as `tools.multi_agent_v1__*`
  inside `functions.exec`: v1.

The session model decides the surface: its catalog entry's `multi_agent_version` (`codex debug models`
prints it, with `tool_mode`, for each model). A model whose catalog entry has no
`multi_agent_version` is expected to follow the `features.multi_agent_v2` flag (inferred, not
observed); the flag is stable and off by default. The catalog
wins over the flag: `--disable multi_agent_v2` leaves a v2 model on v2.

### Spawn with standing text, task, model and effort

- **v2:** `spawn_agent` with `{task_name, message, fork_turns, model?, reasoning_effort?}`.
  - `task_name`: lowercase letters, digits and underscores only; anything else fails with
    `agent_name must use only lowercase letters, digits, and underscores`. Derive it from the task's
    `agent`: lowercase it, replace every character outside a-z, 0-9 and _ with an underscore, and
    rename an agent whose result would be `root`, which is reserved (`export-api` becomes
    `export_api`).
  - `message`: the whole text `ao.py package` prints (see the next section).
  - `fork_turns`: `"none"` when the task's `fork` is false, and `"all"` when it is true, which
    spawns a chat fork: a copy of the whole parent conversation, then the message. After a
    compaction, plan for a fork that sees the summary and the turns since; exactly what a fork
    inherits then is unverified on this host, so put any earlier detail the agent needs in its task
    or a packet. It takes `"none"`, `"all"` or a positive integer string, and defaults to `"all"`.
    Pass no number: which end of the conversation a number counts from is unverified.
  - The call returns `{"task_name": "/root/<name>"}`; record that value as `agent_id` in the roster.
  - The call works as a direct tool only; it cannot be made from inside `functions.exec`.
- **v1:** `spawn_agent` with `{message, fork_context, model?, reasoning_effort?}`, where
  `fork_context` matches the task's `fork`: false for a fresh agent, true for a chat fork. Pass
  `message` and leave `items` out, since the call takes one or the other. The call returns
  `{agent_id, nickname}`; record `agent_id`. On a `code_mode_only` model, make the call inside
  `functions.exec` as `tools.multi_agent_v1__spawn_agent({...})`.
- **Agent types:** neither schema exposed `agent_type` in testing, and the spawn descriptions listed
  no roles, so spawn every agent as the default type. The task's `scope` is what keeps a reviewer
  read-only. Codex's spawn takes no agent type, so `agents.own_agents` and `role_agents` have no
  effect on this host, and the settings views hide them.
- **Access:** every child inherits the parent's sandbox (see "Isolation (a worktree per agent)"),
  and the spawn takes no agent type, so nothing narrows one agent's tools. A task's `access` holds
  by instruction on this host, and its `held_by` says so, such as "Every agent shares this
  session's sandbox, so its tools, read paths and network use hold by instruction."
- **Permission to spawn:** the host forbids spawning unless the user, or applicable AGENTS.md or
  skill instructions, explicitly ask for sub-agents, delegation or parallel agent work. This skill's
  own instructions are such a request. On v1 the spawn description adds that a request for depth,
  research or analysis does not count. Word the plan's go question as "Spawn these N sub-agents?",
  so the user's yes names sub-agents too.
- **Limits:** on v2 the cap is `features.multi_agent_v2.max_concurrent_threads_per_session`, and the
  host's hint counts the root among the active agents. The documented
  `[agents] max_concurrent_threads_per_session` (alias `agents.max_threads`) excludes the primary
  thread, and Codex chooses a value when it is unset. Spawn in waves under the cap. Nesting has a
  cap on v1 only (see "Traps"); on v2, `agents.max_layers` holds by instruction alone.
- **Fallback:** standing text and task both in the spawn message, which is how this host carries
  them anyway. Where `spawn_agent` is absent altogether, run each agent as one `codex exec` process
  through `python3 <skill folder>/scripts/xrun.py launch --harness codex ...`, as "Agents run as
  processes" says. The launcher sends the message on stdin, sets the approval policy and the
  sandbox, and records the run, so build no `codex exec` command by hand.

### Parent to child message

- **v2:** `send_message` with `{target, message}`. It starts no turn; the child sees the message at
  its next model step (observed). `target` takes the
  relative name (`<name>`) or the canonical one the spawn returned (`/root/<name>`) interchangeably.
- **v2, at once:** `interrupt_agent` with `{target}` stops the child's current turn and returns
  `{"previous_status": "running"}`; `list_agents` then shows it `interrupted`. Follow with
  `followup_task` to give it the new direction.
- **v1:** `send_input` with `{target, message, interrupt?}`, where `target` is the `agent_id`. It
  returns `{"submission_id": "..."}`. `interrupt: true` interrupts the current task and handles the
  message immediately.
- **Fallback:** answer at resume, or respawn with the prior return as context.

### Child to parent message mid-run

- **v2:** the child calls `send_message` with `target` `/root` (or the parent's canonical name). The
  root receives it as its own block, `Message Type: MESSAGE` with `Task name`, `Sender` and
  `Payload`, ahead of the child's final answer. Every v2 child holds the full collaboration tool set.
- **v1:** no tool that addresses the parent appeared in a v1 child's tool list, so treat the child's
  final answer as its only channel.
- **A process agent** has no channel back while it runs.
- **`report_to`:** `"/root"` on v2, when you are the root session; `null` on v1 and for every
  process agent.
- **Fallback:** notices fold into the return.

### Resume a finished or parked agent by message

- **v2:** `followup_task` with `{target, message}`, the message carrying the answer. It starts a new
  turn with the agent's history, for a completed agent and for an interrupted one alike. It takes
  non-root targets only. v2 has no close or resume tool.
- **v1:** three calls in order, the sequence verified: `close_agent` with `{target}` (returns
  `{"previous_status": {"completed": "..."}}`), then `resume_agent` with `{id}` (returns
  `{"status": "pending_init"}`), then `send_input` with the answer. The agent continues with its
  history.
- **A process agent:** `xrun.py resume RUN_DIR --answer-file FILE` continues its thread with the
  answer, as "Agents run as processes" says.
- **Fallback:** respawn with the prior return as context.

### Completion notice

- **v2:** a child's final message arrives as its own block: `Message Type: FINAL_ANSWER`, with
  `Task name`, `Sender` (`/root/<name>`) and `Payload` (the return). `wait_agent` with
  `{timeout_ms?}` blocks until a child finishes, any message arrives, new input arrives or the
  timeout passes. It returns no content: only a short summary such as `Wait completed.`,
  `Wait interrupted by new input.` or `Wait timed out.` (possibly with a timeout-adjustment note),
  plus `timed_out`, as in `{"message": "Wait completed.", "timed_out": false}`. Read the return
  from the `FINAL_ANSWER` block. The timeout's default and bounds come from
  `features.multi_agent_v2.{default,min,max}_wait_timeout_ms`.
- **v1:** `wait_agent` with `{targets, timeout_ms?}` (default 30000, minimum 10000, maximum
  3600000) returns each target's status, such as
  `{"status": {"<agent_id>": {"completed": "<final message>"}}, "timed_out": false}`, followed by an
  automatic `subagent_notification`. The statuses are `pending_init`, `running`, `interrupted`,
  `shutdown`, `not_found`, `{"completed": string or null}` and `{"errored": string}`.
- **Process agents:** `xrun.py wait RUN_DIR... --any --timeout S` returns when any listed run
  ends and prints its `run_dir`; `xrun.py result RUN_DIR` then prints its return.
- **Fallback:** read status files at known moments.

### List live agents

- **v2:** `list_agents` with `{path_prefix?}` returns
  `{"agents": [{"agent_name": "/root", "agent_status": "running"}, {"agent_name": "/root/<name>", "agent_status": {"completed": "..."}}]}`.
  It lists the root too and keeps completed agents, so read `agent_status` for liveness.
- **v1 and process agents:** no list tool.
- **For the user:** `/agent` or `/subagents` in the CLI switches between agent threads, and
  `codex agents` browses all agent sessions on the shared local app-server daemon. The desktop docs
  show a Subagents panel in an illustration only. The read-only Active and Done lists are
  documented for ChatGPT Work on the web.
- **Fallback:** roster plus status files.

### Isolation (a worktree per agent)

- **Both surfaces:** no per-agent isolation. All agents share the parent's directory, and edits one
  makes are visible to the others at once. Children inherit the parent's sandbox.
- **A process agent** runs in its own `codex exec` sandbox, in the working root its task's
  `workdir` names; see "Agents run as processes".
- **Fallback:** tier none: path-disjoint slices, the orchestrator commits.

### Inline widget

- **Both surfaces:** no widget tool appeared in any tool list checked.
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

**On this host, put the whole printed text, unchanged, in `spawn_agent`'s `message`,** on v2 and v1
alike. A spawned sub-agent has no standing-text slot that a standalone skill can fill: a custom
agent's `developer_instructions` needs a file written in `~/.codex/agents/` or `.codex/agents/`, and
`-c developer_instructions=...` is a launch-time override of a whole `codex` or `codex exec`
process. A running session cannot set it per spawn, which leaves it no channel for in-session
sub-agents. The spawn message therefore carries every part. A process agent gets the same text:
`xrun.py launch` sends the packaged message on stdin, with the detached preamble after it.

**Packets.** A packet travels in `message` with the rest of the spawn text, so the same packet
serves a run on any provider. This host names no transcript reader, so write each packet from
your own context.

Every child also receives the AGENTS.md chain for its working directory, as a user-role message
headed `# AGENTS.md instructions for <cwd>`, even with `fork_turns: "none"` or
`fork_context: false`. That is why the standing text travels in the message and never in a file
named `AGENTS.md`.

## Models and effort

The models file, [config/models.json](../config/models.json), maps each role to a tier and each tier
to `providers.codex.<tier>.model` and `.effort`. Both ship as `null`. This host's harness key is
`codex`; `ao.py` also reads the key `openai` as `codex`. Choose each agent's model as
[models.md](models.md) says: discover what is offered today, propose a route per agent in the plan,
and mark a saved pick that today's lists lack.

**Two lists, both read at plan time, every time.**

- **The native list.** The `spawn_agent` description carries an "Available model overrides" list:
  each slug a sub-agent may take, with the efforts its line lists. Read it from your own context;
  it is what a native spawn accepts.
- **The CLI's catalog.** `python3 <skill folder>/scripts/xrun.py models --harness codex` reads
  `codex debug models`, which refreshes `${CODEX_HOME:-~/.codex}/models_cache.json` from the
  network and prints the catalog as JSON. Each model whose `visibility` is `list` is offered by its
  `slug`, with every effort in its `supported_reasoning_levels` and its `default_reasoning_level`
  as the default; a model marked `hide` is internal and stays out. Offer exactly the efforts the
  catalog gives each model, `ultra` included where it is listed: the vocabulary is the catalog's,
  not the skill's. The catalog shipped in the binary, `codex debug models --bundled`, is the last
  fallback, marked stale in the views: its slugs can differ from the live catalog's.
- **The surface a model gets.** Each catalog entry also names its `multi_agent_version` and
  `tool_mode`; the session model's entry decides the surface (see "Operations").

**Using a pick.**

- **Mapping.** For a native spawn, pass the tier's `model` as `spawn_agent`'s `model` and its
  `effort` as `reasoning_effort`, on v2 and v1 alike, with a slug from the "Available model
  overrides" list and an effort that line lists. For a process agent, pass them to `xrun.py launch`
  as `--model` and `--effort`.
- **Native or process.** A pick the native list holds spawns natively. A pick only the catalog
  holds runs as a process: whether `spawn_agent` accepts a catalog slug its list leaves out is
  unverified.
- **Bad values fail at the spawn**, with `Unknown model ... for spawn_agent. Available models: ...` or
  `Reasoning effort ... is not supported for model ...`.
- **With `null`, leave the parameter out of a native spawn.** The agent then takes `[agents]
  default_subagent_model` and `default_subagent_reasoning_effort`, then the parent's. A custom
  agent file's own `model` and `model_reasoning_effort` would win over both and could not be
  changed, but this skill writes none.
- **Name a model for every process agent.** Its launch skips the user's `config.toml`, the model
  set there included, so resolve a `null` pick to a listed slug in the plan, such as the one this
  session runs on, and let the user's go cover it.
- **Set an effort whenever you set a model.** The docs say a model chosen without an effort runs
  that model's default effort, the spawn schema says an omitted effort inherits the parent's, and
  which one applies is unverified.
- **On v2, overrides need `fork_turns` `"none"` or a number.** A full fork inherits the parent's model
  and effort; the host's own hint says it takes no overrides, yet a full fork given overrides returned
  no error. So spawn a chat fork without `model` and `reasoning_effort`, and record the parent's
  model and effort in its roster row.
- **A stale pick.** A saved pick that neither list names today shows in the plan as `stale: not
  listed by codex today`. Propose the nearest listed model beside it and let the user's go decide.
- **`ultra`.** The catalog describes it as maximum reasoning with automatic task delegation, so an
  agent at `ultra` may hand parts of its slice to sub-agents of its own, and its `layers_below`
  holds by instruction alone. Through `codex exec` it is unverified.
- **Record what you requested** as the roster's `model` and `effort`, and `agent_type` as `null`;
  for a process agent, also `route`, as `codex:<slug>`.
- **Session level:** in the desktop app, `/model` and `/reasoning` set the session's model and
  effort; in the CLI, `/model` sets both.

## Agents run as processes

[xrun.py](../scripts/xrun.py) runs one agent as one detached `codex exec` process, with the same
standing text, task, status file and return as a sub-agent. Use it:

- for every agent, when the session has no `spawn_agent`;
- for an agent whose model or effort only the CLI's catalog lists;
- for an agent whose slice needs a sandbox of its own: a reviewer the operating system holds
  read-only, or a writer whose working root differs from this session's.

**What the route needs.**

- **macOS or Linux.** `xrun.py launch`, `wait`, `result`, `resume` and `cancel` run each agent in a
  process group of its own, which Python offers on POSIX systems only, and refuse on Windows. There,
  run the route inside WSL, with `codex` installed and signed in there; `ao.py`, `git_lanes.py` and
  `xrun.py models` run on Windows with `py -3`, and native sub-agents work there as anywhere.
- **`codex` on PATH.** `xrun.py` runs the `codex` it finds on PATH, never the binary the desktop app
  bundles, which can be another version (see "How to tell you are on this host"). When PATH has no
  `codex` and the session has no `spawn_agent`, tell the user this route needs the Codex CLI
  installed, and stop.
- **A login the CLI stores itself.** The launcher passes the process only its environment allowlist
  (the `env` row below) and no credential variable, so an API key held only in an environment
  variable never reaches it, and the run fails to authenticate. Sign the CLI in once with
  `codex login`; its stored login reaches the process through `HOME` and `CODEX_HOME`.

Each process spends the account the `codex` on PATH is signed in to.

**The task.** Set `transport` to `cli`, `harness` to `codex` and `report_to` to `null`, then package
it as for any agent with `ao.py package TASK_FILE --out SPAWN_FILE`. Keep the run's folder in the
system temporary directory, as "The run's files" says: outside its working root, a resumed writer
can write there and nowhere else.

**Launch.**

```text
python3 <skill folder>/scripts/xrun.py launch --harness codex --task-file TASK_FILE \
  --model SLUG --effort EFFORT --fs read-only|workspace-write [--connectors-live] [--dry-run]
```

It makes the launch folder `xrun/<agent>-<n>/` in the run's folder, writes the spawn message there
with a short detached preamble that tells the agent it has no channel back, starts the process in a
session of its own, prints `route_id` and `run_dir`, and returns at once. `--dry-run` prints the
command and starts nothing. Record `route`, `route_id` and `run_dir` on the agent's roster row.
`RUN_DIR` here and below is that absolute `run_dir`, the launch folder; `wait`, `result`, `resume`
and `cancel` take it. A bare `route_id` works only with `--run-folder RUN_FOLDER`, the run's folder
that holds `xrun/`.

**The command it runs**, with the spawn message on stdin, closed after writing:

```text
codex exec --json --ignore-user-config -m SLUG -c model_reasoning_effort="EFFORT" \
  -c approval_policy="never" -s read-only|workspace-write -C WORKDIR --skip-git-repo-check \
  [--add-dir STATUS_DIR] -o RUN_DIR/final.md -
```

`WORKDIR` is the task's `workdir`, and `--add-dir` names the folder of the task's `status_file` for
a writer. `--connectors-live` leaves out `--ignore-user-config`.

**What a run achieves.** The roster's `containment` records what the run achieved, never what was
asked for:

| Dimension | `--fs read-only` | `--fs workspace-write` |
|---|---|---|
| `filesystem` | `-s read-only`, held by the operating system: every write fails, the status append included (`Operation not permitted`), so give the agent no threshold; its progress is its return, and the agent notes the denied append there and carries on, never parking on it | `-s workspace-write`: writes inside `WORKDIR`, the status folder and the system temporary directory; the status append works |
| `tools` | `--ignore-user-config` drops every MCP server the user's `config.toml` declares; two built-in namespaces remain, so record "user connectors off, built-ins remain" | the same |
| `env` | the launcher passes an allowlist of variable names (`PATH`, `HOME`, `SHELL`, `LANG`, `LC_ALL`, `TMPDIR`, `TERM`, `USER`, and, when set, the variables that point a CLI at its own config folder, `CODEX_HOME` among them), never this session's whole environment | the same |

- **Approvals.** `approval_policy="never"`: nobody answers a prompt, so an action that needs one
  does not run. Slice the work so the agent needs no new approval.
- **Nesting.** A `codex exec` process may always spawn sub-agents of its own, so its `layers_below`
  holds by instruction.
- **Connectors.** `--connectors-live` keeps the user's `config.toml`, its servers included. Pass it
  only when the task's `access` needs a connector, the plan shows `connectors live` on that agent,
  and the user's go covers it.
- **Never in the command:** a bypass flag such as `--dangerously-bypass-approvals-and-sandbox`;
  `--ephemeral`, since a resume needs the stored thread; `--output-schema`, which returns the final
  message as bare JSON and drops the fenced return block.

**Waiting.** One shell call, `xrun.py wait RUN_DIR... --any --timeout S`, blocks until any listed
run ends and prints its `route_id`, `run_dir` and `state`. Choose a long timeout; when the call
returns with runs still outstanding, wait again only for those.

**Reading the result.** `xrun.py result RUN_DIR` reads the last `agent_message` item of the JSON
Lines stream, or `final.md`, extracts the return and checks it with `ao.py check`. It prints the
return, the process status, the usage from `turn.completed` (tokens; codex reports no cost; on a
resume, `turn.completed` carries the thread's running total, so `usage` is that total minus the
resumed launch's, with the reported figure in `usage_reported`), the
thread id from `thread.started` as `provider_session_id`, the return's `files` checked for existence
and size, and, when no valid return came back, a `failure` class: `rate_limit`, `auth`, `exit`,
`no_return` or `lost`. A `turn.failed` event is a provider error. The output never names the model
that ran, so the roster's `route` records the one requested.

**Answering.** Write the `answer` JSON to a file, append the message to the agent's `spawn_file`,
then run `xrun.py resume RUN_DIR --answer-file FILE`. It sends `Answer to <ask id>: <decision>` and
the answer as one fenced json block through `codex exec resume THREAD`, as a new route with
`resume_of` set, and prints its new `run_dir`, which the wait and result take from then on.
`codex exec resume` takes no `-s`, `-C` or `--add-dir`: the sandbox mode carries
over as `-c sandbox_mode=...`, and the resumed agent writes outside its working root only in the
system temporary directory. `codex exec resume` takes `--ignore-user-config` as well, so a resume
keeps the user's connectors off as its launch did; record `containment.tools` from what the resume
ran. The resumed thread keeps its history.

**After a failure.** A `failure` class marks a mechanical failure. Propose one relaunch on the next
route in the plan, never automatically: the user's go spends it, the containment stays as tight, and
the new row records `failover_of`. A `blocked`, `partial` or refused return is no failure: answer it
or re-plan it.

**Stopping.** `xrun.py cancel RUN_DIR` stops the run's process group. The launch folders go with
the run's folder.

## Isolation

- **Sub-agents get tier none.** Codex has no per-agent worktree, so plan each sub-agent at tier
  `none`, with path-disjoint slices and the orchestrator committing (`may_commit` false).
- **A worktree per session.** `codex --worktree` and `codex exec --worktree` run a whole session in a
  new managed git worktree. They need the `worktrees` feature (stable, on), local execution, and a
  source that is not explicitly untrusted. In the desktop app, each chat runs Local or in a Worktree:
  worktrees live under `$CODEX_HOME/worktrees` with a detached HEAD, a worktree can be made
  permanent, `/worktree` and `/local` switch modes, and the 15 most recent worktrees are kept. The
  host's v2 hint says all agents share one directory, so a session worktree separates the run from
  your checkout, not the agents from each other.
- **Ephemeral and session tiers per agent** have no route for sub-agents on this host. Keep
  sub-agents at tier `none`.
- **A process agent in a worktree you made.** A process agent works in the root its task's
  `workdir` names, so a writer can run in a worktree you made yourself, based on the branch in
  front of you, as [isolation.md](isolation.md) says. Leave its `may_commit` false and commit for
  it: whether its sandbox lets it write the repository's git folder from a worktree is unverified.
- **The base of a new worktree.** How `codex --worktree` and the desktop app pick the base is
  unverified. The preflight of
  [git_lanes.py](../scripts/git_lanes.py) reads git alone: its `commits_not_on_remote_default`
  counts the commits on HEAD that the remote's default branch lacks, which is what a worktree based
  on that branch would miss. When you create a worktree yourself, name its base, as
  [isolation.md](isolation.md) says.
- **`.worktreeinclude`.** The desktop app's managed worktrees read a `.worktreeinclude` file
  (documented, not observed). The desktop app also copies an ignored `AGENTS.override.md` into its
  managed worktrees.

## Watching and completion

- **Wait once per expected event.** On v2, `wait_agent` ends when a child finishes, when any message
  or new input arrives, or at the timeout; read the block that ended it, then wait again only for
  what is still outstanding. A loop of short waits is polling.
- **On v1,** pass the stage's `agent_id` values as `targets`.
- **Process agents:** one shell call, `xrun.py wait RUN_DIR... --any --timeout S`, per expected
  completion, then `xrun.py result` for the run it names. Keep each stage on one transport, so one
  kind of wait covers it.
- **Read thresholds from status files** with `ao.py status read FILE --threshold TEXT`. A read-only
  process agent writes none.
- **Close each v1 agent** with `close_agent` once its return is accepted and no resume is expected:
  a completed v1 agent stays open and holds a concurrency slot until closed. v2 has no close tool and
  `list_agents` keeps completed agents.
- **A scripted orchestrator.** `codex exec --json` shows v2 collaboration calls only for `wait`;
  spawns, messages, follow-ups, lists and interrupts leave no item. v1 runs emit `spawn_agent`,
  `wait`, `close_agent` and `send_input` items with `agents_states`.
- **Approvals a child needs** (documented, not observed). In the interactive CLI, an approval request
  can surface from an inactive agent thread; the overlay names the source thread and `o` opens it.
  Under `codex exec`, an action that needs new approval fails, and the error comes back to the
  parent. Children reapply the parent turn's live overrides (`/permissions`, `--yolo`). In the
  desktop app, sub-agents inherit the permission mode chosen beneath the composer. Slice the work so
  children need no new approval, and run approval-gated steps yourself.

## Resuming and correcting an agent

- **Answer a parked agent:** on v2, `followup_task` to its name; on v1, `close_agent`, `resume_agent`,
  then `send_input`. Write the first line as `Answer to <ask id>: <decision>`, then any packet the
  answer carries, then the `answer` as one fenced json block, last. The agent keeps its history, so
  the answer need not restate the task.
- **Correct a running agent:** on v2, `send_message`, which it reads at its next model step, or
  `interrupt_agent` then `followup_task` to redirect it at once; on v1, `send_input`, with
  `interrupt: true` to redirect it at once.
- **Answer a request** while the agent keeps working: on v2, `send_message`; on v1, `send_input`
  without `interrupt`. Write the first line as `Answer to request <request id>: <decision>`, then
  the `answer` with `request_id` set, and append the message to the agent's `spawn_file`. Once the
  agent has parked on the request, answer it as a parked agent, with `followup_task` on v2,
  since `send_message` to an idle agent starts no turn. On v1 a child has no tool that reaches you,
  so its need for more access arrives as an ask in a parked return instead.
- **Steer, stop or close by asking.** On both surfaces you can ask Codex directly to steer a running
  sub-agent, stop it, or close finished sub-agent threads.
- **A process agent:** answer a parked one with `xrun.py resume RUN_DIR --answer-file FILE`, the
  file holding the same first line, packets and `answer` block. A running process takes no message:
  to correct it, `xrun.py cancel RUN_DIR`, then relaunch with a revised task.
- **Process level by hand:** `codex resume`, `codex fork` and
  `codex queue --thread <uuid or name> --message <text>` exist in the CLI's help; their behaviour is
  unverified. Resume a process agent through `xrun.py` only.

## Showing the run

- **Both surfaces:** render every view as structured text, as [widgets.md](widgets.md) describes.
- **CLI:** the terminal UI renders Markdown and shows an inline visualization as a link that opens in
  the browser (read from the binary, not observed). `codex exec` prints text or JSONL only.
- **Desktop app:** how it renders Mermaid or an inline visualization is not verified.
- **The `config` view on this host.** Hide the `agents.own_agents` row: the spawn takes no agent
  type, so the setting has no effect here. `agents.max_layers` takes a maximum on v1 only, where
  `agents.max_depth` is the host's cap. Show the `default_tier.in_git_repo` row with the note that
  it applies here only to agents run as processes; every sub-agent runs at tier `none`.
- **The `roles` view on this host.** The `codex` tab offers `host default`, which stores `null`,
  then every slug the two lists of "Models and effort" name today: the "Available model overrides"
  list in the `spawn_agent` description and the catalog `xrun.py models --harness codex` prints.
  Each slug offers exactly the efforts it takes, `ultra` included where listed, with its default
  effort marked; a slug only the catalog lists is tagged `process only`, and a catalog read from
  `--bundled` is tagged `stale`. Where neither list can be read, the tab shows the reason and a
  text field for each.
- **A saved pick missing today.** The plan and the `roles` view mark it `stale: not listed by codex
  today`, as [models.md](models.md) says.

## Running the skill's scripts and where a standalone skill is discovered

**Discovery.** At session start Codex scans the skill roots its
[skills page](https://learn.chatgpt.com/docs/build-skills) documents:

- `.agents/skills` in the working directory, in each parent folder inside the repository, and at
  the repository root;
- `~/.agents/skills`, for every project of the user;
- `/etc/codex/skills`, for every user of the machine;
- the system skills that ship with Codex.

The binary also reads roots the page does not list: `.codex/skills` in the project,
`~/.codex/skills`, `~/.codex/skills/.system` and the plugin caches under `~/.codex/plugins/cache/`.

Install this skill by placing its folder at `~/.agents/skills/<name>` or at
`.agents/skills/<name>` in the repository, where `<name>` is the `name` in its SKILL.md. The
desktop app lists skills in its Skills sidebar and at `codex://skills`; the CLI has `/skills` and
`$name`.

**The skill's folder.** The model-visible skill list shows each skill as
`- <name>: <description> (file: rN/<dir>/SKILL.md)`, with a "Skill roots" table that maps each `rN`
to an absolute path. Join the two to get the skill folder's absolute path.

**`agents/openai.yaml`** sits beside SKILL.md. Its `interface` keys are `display_name`,
`short_description`, `icon_small`, `icon_large`, `brand_color` and `default_prompt`, and
`policy.allow_implicit_invocation` decides whether the skill appears in the model-visible list. This
skill ships `true`. With `false`, the skill drops out of that list and only an explicit
`$<name>` loads it. To turn a skill off, add a `[[skills.config]]` entry with the skill's `path`
and `enabled = false`, as the skills page documents, then restart Codex.

**Running scripts.** Codex sets no skill-folder environment variable, and the working directory is
the model's choice. Run every script by absolute path, such as
`python3 <skill folder>/scripts/ao.py config`, pass output paths as absolute arguments, and set each
task's `ao_script` to `<skill folder>/scripts/ao.py`. The scripts find their own folder through
`__file__` and run inside the session's sandbox. The collaboration tools are out of reach from a
script, so every spawn, message and wait is a tool call you make.

**The run's files.** Codex names no scratch directory for a session. Make one folder for the run in
the system temporary directory, such as with `mktemp -d`. Under `workspace-write`, `/tmp` and
`$TMPDIR` are writable roots unless `exclude_slash_tmp` or `exclude_tmpdir_env_var` removes them
(documented), and children inherit the parent's sandbox. A `codex exec` writer launched with
`--add-dir` for its status folder appends there, and a resumed process agent gets no
`--add-dir`, so the system temporary directory is the one place outside its working root it can
still write.

## Traps

Each fails silently or looks like success.

1. **Hard-coded tool names fail on one surface.** v1 names fail on a v2 session and the reverse, and
   `--disable multi_agent_v2` does not bring v1 back on a v2 model. Detect the surface first.
2. **`--ephemeral` breaks the default spawn and every chat fork.** `fork_turns: "all"` needs the
   parent's persisted history; in an ephemeral `codex exec` the spawn fails with
   `collab spawn failed: no thread with id: <the parent's id>`. `fork_turns: "none"` spawns fine, so
   there a chat fork is planned fresh: put the context in its task, or in a packet when the packet
   conditions apply.
3. **A full fork is the v2 default.** A spawn without `fork_turns` copies your whole conversation,
   private context included, into the child, along with your model and effort.
4. **AGENTS.md reaches every child,** even one spawned without context. A per-run file named
   `AGENTS.md` or `AGENTS.override.md` in the working tree leaks into every agent and every later
   session there.
5. **AGENTS.md arrives as a user-role message,** so it ranks below developer instructions.
6. **`agents.max_depth` binds v1 only.** v2 ignores it, and every v2 child holds `spawn_agent`, so a
   child can spawn its own children. On v2 the skill's `agents.max_layers` holds by instruction
   alone: each task's `layers_below` and the standing text keep an agent from spawning past it.
   With no host cap there, set `layers_below` for a task you spawn directly to
   `agents.max_layers` minus 1. On v1, the depth `agents.max_depth` allows is the host's nesting
   cap: set `layers_below` to the smaller of `agents.max_layers` and that cap, minus 1. On both, a
   chat fork gets 0, and an agent's child gets one less than its parent.
7. **Two keys name the concurrency cap.** v2 reads
   `features.multi_agent_v2.max_concurrent_threads_per_session` and counts the root; the documented
   `[agents]` key excludes the primary thread.
8. **Finished agents linger.** v1 completed agents hold a slot until `close_agent`; v2 keeps them in
   `list_agents`.
9. **`codex exec --json` hides v2 collaboration calls** other than `wait`.
10. **v2 `wait_agent` returns no content.** A loop that parses the wait result for the answer gets
    nothing; the answer is in the `FINAL_ANSWER` or `MESSAGE` block.
11. **`send_message` to an idle agent does nothing until a turn starts.** Use `followup_task` for an
    agent that has finished or been interrupted; it cannot target the root.
12. **Spawning needs an explicit request.** The host spawns only when the user, or applicable
    AGENTS.md or skill instructions, explicitly ask for sub-agents, delegation or parallel agent
    work; on v1 a request for depth, research or analysis does not count. Word the go question so
    that the user's yes names sub-agents.
13. **`task_name` rejects hyphens and capitals, and `root` is reserved.** Map `export-api` to
    `export_api`.
14. **The collaboration tools are out of reach from scripts.** v2 tools cannot be called from inside
    `functions.exec`, and v1 tools on `code_mode_only` models exist only there; neither is reachable
    from a skill's shell scripts.
15. **A skill with implicit invocation off is invisible** in the model-visible list, so a sub-agent
    cannot find it by its description. It needs an explicit `$name`.
16. **`codex debug prompt-input` leaves `$skill` mentions unexpanded,** while `codex exec` expands
    them. Test explicit invocation with `codex exec`.
17. **The script working directory is the model's choice.** Pass absolute paths.
18. **The docs recommend a model an account may lack.** A spawn naming a slug missing from the
    catalog fails with `Unknown model`. Fill the models file from the "Available model overrides"
    list and the catalog `xrun.py models --harness codex` prints, and mark a saved pick they lack as
    stale.
19. **Untrusted folders start read-only,** and a project's `.codex/` layers (config, custom agents)
    load only for trusted projects. `xrun.py launch` passes the sandbox with `-s` explicitly.
20. **`--ignore-user-config` drops the configured model too.** It turns off the user's MCP servers
    and also the `model` and effort `config.toml` sets, so a process launched without `-m` runs a
    model nobody chose. `xrun.py launch` takes `--model` on every codex launch.
21. **`--output-schema` drops the fenced return block.** The final message comes back as bare JSON
    in the schema's shape. The fenced return checked by `ao.py check` is the contract, so the
    launcher never passes it.
22. **`codex exec resume` takes no `-s`, `-C` or `--add-dir`.** A resumed writer keeps its sandbox
    mode through `-c sandbox_mode=...` but loses the extra folder, so a status file outside the
    system temporary directory stops taking its lines after the first answer.
23. **A read-only process agent writes no status line.** `-s read-only` refuses the append with
    `Operation not permitted`, so a threshold planned on it never arrives. The agent notes the
    denial in its return and carries on; it is never a blocker.
24. **`ultra` delegates on its own.** The catalog describes it as maximum reasoning with automatic
    task delegation, so an agent at `ultra` may spawn sub-agents whatever its `layers_below` says.
25. **The bundled catalog differs from the live one.** `codex debug models --bundled` can list
    slugs the live catalog lacks, and lack ones it lists. Use it only when the live read fails,
    marked stale.

## Related

- [SKILL.md](../SKILL.md): the run checklist, and the fallbacks these operations take where the
  host lacks one.
- [standing.md](../assets/standing.md): the standing text every agent receives in `message`.
- [protocol.md](protocol.md): the spawn, the mid-run messages and the return this host carries.
- [isolation.md](isolation.md): the tiers, how a branch closes, and making a worktree yourself.
- [widgets.md](widgets.md): the views, rendered as structured text on this host.
- [config.md](config.md): the settings and the models file's layering.
- [models.md](models.md): discovering models and efforts, proposing a route, marking a stale pick.
- [models.json](../config/models.json): the tier for each role and the model for each tier.
- [ao.py](../scripts/ao.py): `package`, `packets`, `status`, `roster`, `check` and `config`.
- [xrun.py](../scripts/xrun.py): `models`, `launch`, `wait`, `result`, `resume` and `cancel` for
  agents run as `codex exec` processes.
- [git_lanes.py](../scripts/git_lanes.py): the preflight, whose `commits_not_on_remote_default`
  counts what a worktree based on the remote's default branch would miss.
