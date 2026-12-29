# Claude host SOP

How an orchestrator running in Claude Code maps each host-neutral step of the skill to this host's
tools. It covers the terminal CLI and the desktop app's Code tab. The facts here hold for Claude
Code 2.1.292 or later, where the `Agent` tool takes `effort`; recheck one before relying on it after
an upgrade.

## Contents

- How to tell you are on this host
- Operations
- Delivering the standing text and the task
- Models and effort
- Your own agent types
- Chat forks
- Agents run as `claude -p` processes
- Packets from earlier turns
- Access
- Isolation
- Watching and completion
- Resuming and correcting an agent
- Showing the run
- Running the skill's scripts and where a standalone skill is discovered
- Traps
- Old patterns
- Related

## How to tell you are on this host

- **The provider.** Your tools include `Agent`, whose input carries `description`, `prompt` and
  `subagent_type`. That is Claude Code. The CLI's startup event lists the same tool under its older
  name `Task`; the model sees `Agent` on both surfaces.
- **The surface.** The desktop Code tab carries `mcp__visualize__read_me` and
  `mcp__visualize__show_widget`. The CLI carries no widget tool. Decide the surface by those names.
- **The engine.** The desktop app runs its own bundled Claude Code, separate from the `claude`
  binary on PATH, and the two can be several releases apart. `CLAUDE_CODE_EXECPATH` in Bash names
  the binary that is running.
- **Fork mode: background or foreground.** Fork mode is a session setting, separate from the
  skill's chat fork (see "Chat forks"). Where it is on, every subagent runs in the background, the
  `Agent` tool has no `run_in_background`, and Claude may request the `fork` subagent type. Claude
  Code turns it on by default in the interactive CLI from v2.1.232 and leaves it off with
  `claude -p` and in the Agent SDK; `CLAUDE_CODE_FORK_SUBAGENT` set to `1` turns it on there, and
  `0` turns it off everywhere ([sub-agents](https://code.claude.com/docs/en/sub-agents);
  background behaviour observed with `claude -p`, not in the interactive terminal). The desktop
  engine runs as an Agent SDK session with fork mode off, so `run_in_background` exists there and
  `false` gives a foreground subagent. An `Agent` tool that has `run_in_background` is in a
  session with fork mode off.

## Operations

Each entry below is one row of the capability table in [SKILL.md](../SKILL.md).

### Spawn with standing text, task, model and effort

- **Tool:** `Agent`.
- **Parameters:**
  - `description`, required: a 3 to 5 word label that starts with the task's `agent` name, such as
    `export-api: CSV endpoint`. It shows in the completion notice and the tasks list.
  - `prompt`, required: the whole text `ao.py package` prints (see the next section).
  - `subagent_type`, optional: `general-purpose` (or `claude`) for every agent that may write, park
    or send a notice. `Explore` and `Plan` are one-shot: they return no ID and cannot be resumed, so
    give them only a lookup that will never park. With `agents.own_agents` on, one of the user's own
    types may take its place; see "Your own agent types". `fork` spawns a chat fork, for a task
    whose `fork` is true; see "Chat forks".
  - `model`, optional: an enum, one of the family aliases the live schema lists. See "Models and
    effort".
  - `effort`, optional, from Claude Code v2.1.292: `low`, `medium`, `high`, `xhigh` or `max`. See
    "Models and effort".
  - `run_in_background`, optional and absent in the interactive CLI: leave it out, since background
    is the default.
  - `isolation`, optional: `"worktree"` for a worktree the host makes, or `"remote"`, which this
    skill leaves unused. See "Isolation".
- **What the default schema lacks:** `name` and `cwd`. Address each agent by the `agentId` the
  spawn returns, and record it as `agent_id` in the roster.
- **Result:** a background spawn returns at once. The model sees `agentId` and `output_file`.
  `status`, `description`, `prompt` and `resolvedModel` are only in the structured result that hooks
  and SDK hosts read.
- **Limits:** 20 running subagents per session by default (`CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`);
  the 21st spawn fails with `Concurrent subagent limit reached`. Subagents nest at most 3 layers
  below the main conversation by default (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`; `1` turns
  nesting off), and at that depth the host withholds the `Agent` tool. That depth is the host's
  nesting cap: for a task you spawn directly, set `layers_below` to the smaller of
  `agents.max_layers` and that cap, minus 1, which is at most 2 by default. A chat fork gets 0, and
  an agent's child gets one less than its parent. The skill ships no cap on running agents, so keep
  each stage at 20 running agents or fewer.
- **Fallback:** standing text and task both in the spawn message. On this host they already travel
  together in `prompt`. Where the live schema has no `effort`, effort falls back to the session's
  (see "Models and effort").

### Parent to child message

- **Tool:** `SendMessage`.
- **Parameters:** `to`, the child's `agentId` (one line, at most 300 characters); `message`, whose
  first line is the preview and must stand alone, followed by the answer or correction as one fenced
  json block; `summary`, optional (at most 200 characters), which labels your own transcript row and
  is not transmitted.
- **Delivery:** the message is queued and the child reads it at its next tool round. The child
  takes it as direction from its launcher; it never counts as approval and changes no permission.
- **Fallback:** answer at resume, or respawn with the prior return as context.

### Child to parent message mid-run

- **Tool:** `SendMessage` with `to: "main"`, from a background subagent only.
- **Parameters:** `{"to": "main", "message": "<a first line that stands alone>\n<one fenced json block>"}`.
  For a `general-purpose` child `SendMessage` is deferred, so it loads it with `ToolSearch`
  (`select:SendMessage`) when `SendMessage` is not already in its tool list. An agent whose
  definition lists its tools may hold it directly and have no `ToolSearch`. The call returns
  `Message queued for the main conversation's next turn.` and the main conversation reads the
  message as harness input, never as user approval. A child's plain text reaches nobody; only the
  tool call does.
- **`report_to`:** set `"main"` for a background agent, and add to its `notes` that, when
  `SendMessage` is not in its tool list, it loads it with `ToolSearch` (`select:SendMessage`)
  before its first send. Set `null` for a foreground agent, which cannot reach `"main"`, and for an
  agent run as a `claude -p` process, which has no channel back while it runs (see "Agents run as
  `claude -p` processes").
- **In the desktop Code tab,** plan for a child's message to `"main"` arriving late or not at all:
  nothing in the run waits on a notice, and a request left unanswered comes back as an ask in the
  agent's parked return.
- **Fallback:** notices fold into the return.

### Resume a finished or parked agent by message

- **Tool:** `SendMessage` with `to` set to the agent's `agentId` and the `answer` as the message.
- **Behaviour:** a completed subagent resumes in the background with its full transcript; no new
  `Agent` call is needed. The same holds for one stopped with `TaskStop` once its run has exited, and
  for one stopped at its turn limit, whose output came back marked partial. A resumed agent keeps its
  original tools and its per-call `model`, and shows as running again.
- **Cannot be resumed:** `Explore` and `Plan` agents, and an agent the user stopped, whose message
  is refused as cancelled.
- **Fallback:** respawn with the prior return as context.

### Completion notice

- **Mechanism:** automatic. A background agent's report arrives in a later turn, with a completion
  notification marked as an automated event and a header saying the report carries no authority.
  Outside auto mode the report arrives inside that notification. A failure arrives marked failed,
  with the API error and the last output. A foreground agent's final message is the `Agent` tool
  result.
- **Auto permission mode:** the subagent hands its report back through `SubagentHandback`
  (`message`). The report arrives as a separate message from that call, the notification's result
  only points to it, and the `Agent` result's `content` holds only a stub note.
- **Scanning:** Claude Code scans every report and may prepend a line starting `[harness: subagent
  output matched instruction-shaped pattern(s):`. Readers take the last json fence in a message, so
  the prefix does no harm.
- **Fallback:** read status files at known moments.

### List live agents

- **Tool:** `ListAgents`, in the main conversation. It exists where cross-session messaging is on,
  which is the default on macOS from 2.1.224. It lists the subagents running in this session, plus
  other local Claude Code sessions. Background subagents do not have it.
- **For the user:** `/tasks` in the CLI shows running subagents with their model (a finished one
  stays 30 seconds); the desktop shows a tasks pane.
- **Fallback:** roster plus status files.

### Isolation (a worktree per agent)

- **Tool:** `isolation: "worktree"` on the `Agent` call, for an agent that writes nothing; a
  writing agent works in a worktree you create before packaging its task. The section "Isolation"
  says where each worktree goes, which branch it takes and how its base is chosen.
- **Fallback:** tier none: path-disjoint slices, the orchestrator commits.

### Inline widget

- **Tools:** the desktop Code tab only: `mcp__visualize__read_me`, then
  `mcp__visualize__show_widget`. The CLI has none.
- **Parameters:** `read_me` takes `modules`, any of `diagram`, `mockup`, `interactive`, `data_viz`,
  `art`, `chart` and `elicitation`, plus `platform`; call it before the first widget.
  `show_widget` takes `title` (a snake_case id), `loading_messages` (1 to 4 strings) and
  `widget_code` (an SVG or HTML fragment).
- **Same-named tools:** another server, such as an account connector, may also offer tools named
  `show_widget` or `read_me`. Use the `mcp__visualize__` pair.
- **Fallback:** structured text, which is what the CLI gets.

## Delivering the standing text and the task

`python3 <base directory>/scripts/ao.py package TASK_FILE` checks the task and its packets and prints
the spawn message as plain text, in up to four parts:

1. **The standing text**: [assets/standing.md](../assets/standing.md) without its `## Related`
   section.
2. **The context packets** the task lists, each in a `<packet>` element, when it lists any.
3. **The roles block**: `## Your role` (or `## Your roles`), then one list line per role on the task,
   each with that role's description from the protocol schema.
4. **The task**: a `<task>` element holding the task object as one fenced json block.

The same task sits at the absolute path in `task_file`; `package` refuses a task whose `task_file`
names a different file.

**On this host, put the whole printed text, unchanged, in the `Agent` call's `prompt`.** A generic
agent (`general-purpose`, `claude`) runs on a built-in system prompt, so `prompt` is the one channel
a standalone skill has. Every other channel for standing text needs something installed. An agent
definition file (`.claude/agents/`, `~/.claude/agents/` or a plugin) or
`--append-subagent-system-prompt`, which works only with `claude -p`, sets a system prompt. A
`SubagentStart` hook's `additionalContext` in settings adds a system reminder at the start of the
agent's conversation, re-injected after compaction. The skill installs none of them, so the spawn
message carries every part.

`prompt` becomes the agent's first user message, which auto-compaction can summarise away. The
standing text tells the agent to re-read `spawn_file` after compaction, so package with `--out` set
to it before the spawn, and append each answer you send the agent to it.

Keep the run's files in the session's scratchpad directory, a per-session folder Claude Code
provides for temporary files, and otherwise in a folder made for the run in the system temporary
directory.

Besides the prompt, the agent loads the CLAUDE.md hierarchy and any AGENTS.md loaded as project
instructions, plus a git status snapshot when it starts inside a repository. A fresh agent does not
receive the main conversation's history; a chat fork does.

## Models and effort

The models file, [config/models.json](../config/models.json), maps each role to a tier and each
tier to `providers.claude.<tier>.model` and `.effort`. Both ship as `null`. This host's harness key
is `claude`; `ao.py` also reads the key `anthropic` as `claude`.

- **Where the list comes from.** The `claude` CLI has no model listing command, so
  `python3 <base directory>/scripts/xrun.py models --harness claude` reports `claude` with no list
  and the reason. The list is the `Agent` tool's own schema, already in your context: its `model`
  enum and its `effort` enum. Read both at plan time and store neither; [models.md](models.md) says
  how the plan offers them per role and proposes a route per agent.
- **A saved pick the enum lacks.** Mark it on the agent's plan line as
  `stale: not listed by claude today`, propose the nearest value the enum lists, and let the user's
  go decide.
- **A saved full model name is a process pick, never stale.** The enum lists aliases only, so a full
  model name (one that starts with `claude-`) is never in it and runs only as a `claude -p` process.
  The `claude` CLI has no listing to check it against, so leave it unmarked: its launch is its check,
  and an unknown name fails there at zero tokens.
- **On the process route.** `--model` takes an alias or a model's full name, and `--effort` takes
  `low`, `medium`, `high`, `xhigh` or `max` (`claude --help`, 2.1.299). Nothing refuses a pick before
  the launch, since no offline listing exists; an unknown model fails at the first request with no
  tokens spent (see "Agents run as `claude -p` processes").

- **Model.** Pass the tier's `model` as the `Agent` call's `model`. The parameter is an enum, one of
  the family aliases the live schema lists, so the models file holds one of those values; check the
  schema before filling it in. With `null`, leave `model` out:
  the agent then takes its definition's model, then `CLAUDE_CODE_SUBAGENT_MODEL`, then the main
  conversation's model.
- **A family alias is not a version.** An alias in the main model's family resolves to the main
  model's exact ID.
- **Record the model.** Write the model you requested into the roster's `model`, or the session's
  model when you left `model` out. `/tasks` in the CLI, or the desktop tasks pane, shows the model
  actually running. Once the agent's first turn is in, read the model that ran from the first
  assistant line of its `output_file`, its `message.model`, and correct the row when it differs;
  read no further into that file:

  ```text
  python3 -I -c "import json,sys
  for l in open(sys.argv[1]):
    d=json.loads(l)
    if d.get('type')=='assistant': print(d['message']['model']); break" OUTPUT_FILE
  ```
- **Effort.** Pass the tier's `effort` as the `Agent` call's `effort` (`low`, `medium`, `high`,
  `xhigh` or `max`); with `null`, leave it out and the agent takes its definition's effort, then the
  session's. `CLAUDE_CODE_EFFORT_LEVEL` overrides both. Record the effort you requested in the
  roster's `effort`. The parameter needs Claude Code v2.1.292 or later, and a resumed agent keeps
  it ([sub-agents](https://code.claude.com/docs/en/sub-agents)). The CLI and the desktop engine can
  be on different releases, so read `effort` from the live schema of the surface you run on.
- **Which wins.** A tier's model and effort, passed per spawn, win over the agent type's own; with
  `null`, the type's own apply. Two settings win over the spawn: `CLAUDE_CODE_EFFORT_LEVEL` for
  effort, and `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1`, which ignores a per-spawn model.
- **Where the live schema has no `effort`,** every agent runs at the session's effort, set by
  `CLAUDE_CODE_EFFORT_LEVEL`, `--effort`, `/effort`, or settings (the per-model level under
  `modelSettings`, or `effortLevel`, which in user settings does not apply to Opus 5.5 and later);
  in the desktop app, by its effort control. An installed agent definition's frontmatter `effort`
  still sets effort per agent there. `printenv CLAUDE_EFFORT` in Bash shows the level in effect;
  write it into the roster's `effort`. The word `ultrathink` in a prompt nudges one turn and leaves
  the API effort unchanged.

## Your own agent types

With `agents.own_agents` `off`, the default, every agent spawns as a built-in type. With it on, an
agent may spawn as one of the user's own agent definitions, and `role_agents` maps a role to one
([config.md](config.md)).

**Where definitions come from**, highest priority first; when two share a name, the higher wins
([sub-agents](https://code.claude.com/docs/en/sub-agents)):

1. managed settings, organization-wide;
2. the `--agents` flag, for the current session;
3. the project's `.claude/agents/`, found by walking up from the working directory, the closest
   winning;
4. `~/.claude/agents/`, for all of the user's projects;
5. an installed plugin's `agents/` folder.

`project` admits only the types defined in the project's `.claude/agents/`; `machine` admits every
type the session has.

**The session's list.** Claude Code lists the session's agent types for the orchestrator, in the
`Agent` tool's description or in a system reminder, one line each as
`- NAME: DESCRIPTION (Tools: ...)`, with later reminders for types added or removed. Pass a name as
`subagent_type` exactly as listed. The list gives no source, model or effort: find each type's
definition file in the locations above and read its frontmatter `model`, `effort`, `tools` and
`disallowedTools`. A listed type with no file found, such as one from managed settings or the
`--agents` flag, shows its source as the session and its model and effort as its own.

**Changes without a restart.** Claude Code watches `~/.claude/agents/` and `.claude/agents/`, and
the next spawn uses a new or edited definition within a few seconds. A restart is still needed for
the first definition in a newly created `agents` folder and for definitions in a folder added with
`--add-dir`; a session started with `--disable-slash-commands` watches neither folder.

**The fit check.** A type fits an agent only when all of these hold:

- it has write tools (`Edit`, `Write`) when the slice writes, and its definition sets no
  `isolation: worktree`, since the host route cannot reach a writing slice;
- it has `Bash`, for the status file;
- it can be resumed when the agent may park; `Explore` and `Plan` are one-shot;
- it does the work itself rather than handing it to another tool, such as a type that forwards the
  task to another agent CLI, since a forwarded task runs on a route the plan does not show;
- its instructions leave room for the standing text: read the whole definition, and pass over a
  type whose body fixes its own output format, forbids parking or asking, or tells it to work
  beyond a given scope. When you cannot tell, fall back to `general-purpose`.

`(Tools: All tools)` passes the tool checks; a list, or `All tools except ...`, passes only with
the tools named. A type whose tools leave out `SendMessage` takes `report_to` `null`.

**Proposing a type.** With `own_agents` on, propose a fitting type per agent in the plan, where it
shows beside the agent's model and effort; the user's go covers it.

**A role mapped in `role_agents`** spawns with that `subagent_type` and with no `model` or `effort`,
so the definition's own apply, then the session's. Record the type as the roster's `agent_type`,
and the definition's model and effort, or the session's where it names none or `inherit`, as
`model` and `effort`; the plan shows all three. An agent whose roles map to different types spawns
as `general-purpose` at the deepest of their tiers.

**The fallback.** A mapped type that is missing from the session, outside what `own_agents` admits,
or unfit for the agent's slice spawns as `general-purpose` at the role's tier, and the plan notes
it on the agent's row.

## Chat forks

A chat fork is one agent that starts with a copy of this chat: the `Agent` tool's `fork` subagent
type, used for a task whose `fork` is true. It is not fork mode, the session setting under "How to
tell you are on this host", although fork mode on is what lets Claude request it. Facts below are
from the [sub-agents](https://code.claude.com/docs/en/sub-agents) page unless marked.

- **When you can request one.** Only where fork mode is on: the `Agent` tool has no
  `run_in_background`. The desktop engine runs with fork mode off and refuses one:
  `subagent_type: "fork"` returns `Agent type 'fork' not found. Available agents: ...`. A deny rule
  `Agent(fork)` blocks forks even where fork mode is on. Where you cannot fork, or the spawn returns
  that error, plan the agent fresh: put the context in its task, or in a packet when the packet
  conditions apply, and the plan says `fork not available here`.
- **The call.** `subagent_type: "fork"`, a `description` as for any agent, and as `prompt` the whole
  text `ao.py package` prints: a fork still receives the standing text, its packets, its roles and
  its task. Leave out `model`: this host's `Agent` schema describes it as "Ignored for
  subagent_type: "fork" -- forks always inherit the parent model", and the page says a fork runs on
  the main session's model. Leave out `effort`, which the page documents for non-fork subagents
  only. `isolation: "worktree"` is accepted for a fork, as for any agent.
- **What it inherits.** The main session's system prompt, its exact tool pool and its whole
  message history, so its first request reads the main chat's prompt cache. A fresh agent starts a
  cache of its own.
- **As it stands.** The copy is the conversation at the moment of the spawn. After a compaction,
  plan for a fork that sees only the summary and the turns since, and put any earlier detail the
  agent needs in its task or a packet, which can be built from the transcript (next section).
- **No fork from a fork.** A fork cannot fork again. At the nesting limit it keeps the `Agent` tool,
  which then returns an error. Give every fork `layers_below` 0.
- **Record it.** In the roster row: `agent_type` `fork`, `fork` true, `model` the main session's
  model, and `effort` the session's level (`printenv CLAUDE_EFFORT` in Bash). The role's tier, the
  models file and `role_agents` do not apply to a fork.
- **The user's own commands are separate.** `/subtask` forks from the prompt line, and `/fork`,
  `/branch` and `/rewind` copy or roll back a whole session. The skill forks only through the
  `Agent` tool.

## Agents run as `claude -p` processes

An agent can also run as one detached `claude -p` process, launched by
[xrun.py](../scripts/xrun.py) in place of the `Agent` tool. It spends the Claude account the
`claude` on PATH is signed in to, receives the same spawn message as a native agent and returns the
same JSON; only the transport differs, and the plan line, the task and the roster row each name it.

**When to choose it.** Spawn with `Agent` by default. Launch a process when an agent needs what the
`Agent` call cannot carry:

- containment set per agent: a read-only plan mode, connectors off, or no nested spawn, which the
  `Agent` route gives only through an installed agent type ("Access");
- a model's full name, which the `Agent` schema's `model` enum never lists, or a per-agent effort
  where the live schema has no `effort`;
- long detached work: the process runs in its own session and process group, apart from this chat.

**What the route needs.**

- **macOS or Linux.** `xrun.py launch`, `wait`, `result`, `resume` and `cancel` run each agent in a
  process group of its own, which Python offers on POSIX systems only, and refuse on Windows. There,
  run the route inside WSL, with `claude` installed and signed in there, or spawn every agent with
  `Agent`; `ao.py`, `git_lanes.py`, `claude_transcript.py` and `xrun.py models` run on Windows with
  `py -3`.
- **`claude` on PATH, signed in with a login it stores itself.** The launcher passes the process
  only the environment allowlist below, and no credential variable. A credential or provider
  setting held only in an environment variable, such as an API key, a token or a cloud-provider
  switch, never reaches the process, and its run fails to authenticate. Sign the CLI in once with
  `/login` in an interactive `claude` session before the first launch.
- **The binary's release.** In the desktop app the `claude` on PATH is separate from the engine you
  run in and can be several releases apart ("How to tell you are on this host"), so read
  `claude --version` before the first launch of a run, and recheck the flags below when it differs
  from 2.1.299.

**Launch.**

1. Write the task as for any agent, with `transport` `cli`, `harness` `claude` and `report_to`
   `null`, and package it with `ao.py package TASK_FILE --out SPAWN_FILE` as usual.
2. Run `python3 <base directory>/scripts/xrun.py launch --harness claude --task-file TASK_FILE
   --model MODEL [--effort EFFORT] --fs read-only|workspace-write`, adding `--connectors-live` only
   when the plan shows `connectors live` on that agent and the user's go covers it. It makes the
   launch folder `<run folder>/xrun/<agent>-<n>/`, writes `prompt.md` as the spawn message plus a
   detached preamble, starts the process, prints `route_id` and `run_dir`, and returns at once.
   `--dry-run` prints the command line and starts nothing.
3. Add to the agent's roster row `transport` `cli`, `harness` `claude`, `route` `claude:MODEL`,
   `route_id`, `run_dir`, `quota` naming the Claude account, and `containment` as `xrun.py`
   records it.

The detached preamble tells the agent it runs with no message channel: it sends no notices, puts
every question in a `blocked` return, and ends with its return as the last fenced json block of its
final message.

**What `xrun.py` passes to `claude`.** Every part below is in the command line `--dry-run` prints:

| Part | Flags |
|---|---|
| One JSON object at exit | `-p --output-format json` |
| Session and label | `--session-id UUID`, minted per launch; `--name AGENT` |
| Model and effort | `--model MODEL`, `--effort EFFORT` |
| A reader (`--fs read-only`) | `--permission-mode plan` |
| A writer (`--fs workspace-write`) | `--permission-mode acceptEdits --allowedTools "Bash(python3 AO_SCRIPT status append *)" --add-dir STATUS_DIR`, where AO_SCRIPT is the task's `ao_script` and STATUS_DIR the folder holding its `status_file` |
| Prompts | `--permission-prompts none`: nobody answers a detached prompt, so anything that would prompt is denied |
| Connectors off | `--strict-mcp-config --mcp-config '{"mcpServers":{}}'`, left out under `--connectors-live` |
| No nested spawn | `--disallowedTools Agent`, left out when the task's `layers_below` is above 0 |
| Spawn message | `prompt.md` on stdin, closed once written |
| Environment | the names `PATH HOME SHELL LANG LC_ALL TMPDIR TERM USER`, plus, when set, the variables that point a CLI at its own config folder, `CLAUDE_CONFIG_DIR` among them; nothing else from this session |

**The status file.**

- **A writer appends through the allow rule.** Under `acceptEdits` with `--permission-prompts
  none`, the Bash call to `ao.py status append` is denied without `--allowedTools`; the agent then
  appends nothing and returns `partial`. With the rule, the line lands.
- **A reader appends nothing.** In plan mode the model declines the append as a write, and no
  denial is recorded. Give a process reader no threshold; its progress is its return.

**Containment as achieved.** A reader's `filesystem` is plan mode: the model declines writes itself,
with no lock from the operating system. `tools` reads connectors off unless the launch passed
`--connectors-live`, and `env` is the allowlist above. For `held_by`: `Agent` is withheld when
`layers_below` is 0 and connectors are off, both by the command line; read-only work holds by plan
mode; read paths, the web and the network hold by instruction.

**Watching.** Run one Bash call with `run_in_background` for every process agent in flight:
`python3 <base directory>/scripts/xrun.py wait RUN_DIR... --any`. `RUN_DIR` here and below is the
absolute `run_dir` that `launch` printed and the agent's roster row records, its launch folder; a
bare `route_id` works only with `--run-folder RUN_FOLDER`, the run's folder that holds `xrun/`.
The wait exits when any listed run ends and prints that run's `route_id`, `run_dir` and `state`, and
its exit arrives as a completion notice while you stay idle. Read that run, then start the wait
again on the rest. Native agents still notify on their own.

**Reading the result.** `python3 <base directory>/scripts/xrun.py result RUN_DIR` reads the
process's JSON object, whose fields are `.result` (the final text), `.session_id`, `.is_error`,
`.usage`, `.total_cost_usd` (notional on a subscription) and `.permission_denials`. It extracts the
return, the last fenced json block whose object has `"kind": "return"`, checks it with `ao.py
check`, and names a `failure` class when no valid return came back. Review the return as any
other, then record `usage` and `provider_session_id` on the row. The model that ran is the key of
`.modelUsage` in `run_dir`'s `stdout.log`; correct the row's `model` when it differs from the one
you asked for.

**An unknown model fails free.** `claude -p --model` with a name the account cannot use exits 1 at
the first request: `.is_error` true, `api_error_status` 404, zero tokens and zero cost, while
`subtype` still reads `success`. Correct the pick and launch again.

**Answering a parked agent.** Write the `answer` JSON to a file, append the message to the agent's
`spawn_file`, then run `python3 <base directory>/scripts/xrun.py resume RUN_DIR --answer-file
FILE`. It resumes the same session with `claude -p --resume SESSION_ID` and the launch's other
flags, leaving out `--session-id` and `--name`, sends `Answer to <ask id>: <decision>` and the
answer as one fenced json block on stdin, and prints a new `route_id` and `run_dir`, whose launch
records the one it resumes; record both on the row. The resumed session keeps its context and the
launch's containment, a writer's status allow rule included. Watch and read it by its new
`run_dir` as before.

**Stopping.** `python3 <base directory>/scripts/xrun.py cancel RUN_DIR` stops a run by killing its
process group.

**A failed run.** When `result` names a failure class, propose one relaunch in the plan, on another
model where the failure calls for it, and launch it on the user's go; its row records `failover_of`.
Containment stays as it was. A `blocked`, `partial` or valid `done` return is an outcome to act on,
never a failure.

**Keep these as they are.**

- **The fenced return block is the contract.** `--json-schema` turns `.result` into bare JSON with
  no fenced block, so `xrun.py` leaves it out.
- **Plan mode is the read-only mode.** `--restricted` removes the shell and keeps Write and Edit,
  which still land inside an added folder.
- **The standing text travels in the message.** `--append-system-prompt` reaches the model and
  carries over a resume, but the spawn message is the channel every agent shares, and the
  `spawn_file` is the way back after compaction.
- **Permissions stay inside the hard ceiling.** `xrun.py` builds no `--dangerously-skip-permissions`
  and no `bypassPermissions` mode, and refuses either one.
- **A process agent that may spawn** gives its own children `run_in_background: false`, as
  "Watching and completion" says for `claude -p` sessions, so their reports come back to it.

## Packets from earlier turns

- **The transcript.** Claude Code saves each session's main conversation as JSON Lines at
  `~/.claude/projects/<project folder>/<session id>.jsonl`. The project folder is the session's
  start directory with every `/` replaced by `-`, such as `-home-dev-projects-ledger` for
  `/home/dev/projects/ledger`, and the session id is the UUID in the session's scratchpad path.
  For a start directory holding characters other than letters, digits, `-` and `/`, find the
  folder under `~/.claude/projects/` by the file named after the session id.
- **Compaction keeps the file.** An in-session compaction adds a `compact_boundary` line and a
  summary line, and the turns before it stay in the file, so a packet can still be built from turns
  the live chat has lost. A session continued after the context limit starts a new file. The
  script reads any session file, so take a range from the file that holds it.
- **Messages typed while you work.** A message the user sends while you are mid-turn is saved as a
  `queued_command` attachment with `origin.kind` `human`, not as a user line; the script reads it
  as a turn of the user's.
- **An agent's transcript.** Each subagent's own transcript is
  `~/.claude/projects/<project folder>/<session id>/subagents/agent-<agentId>.jsonl`, the file its
  spawn result's `output_file` links to. Its first user message is the spawn message. A message
  you send with `SendMessage` appears in it as a user line marked `isMeta` with `origin.kind`
  `coordinator` when it resumes the agent, and as a `queued_command` attachment with that origin
  when the agent is running. The script labels the spawn message and each such message
  `orchestrator` and the agent's own text `agent`, and shows the spawn message as one line. Build
  a handoff packet from it ([protocol.md](protocol.md)) only when the successor needs more than
  the earlier agent's return.
- **List, then write.** `python3 <base directory>/scripts/claude_transcript.py TRANSCRIPT --list`
  prints each turn with its number, time, speaker and a short preview, and marks each compaction
  point. Agree the range with the user, then write the packet with `--turns A-B --out
  RUN/packets/NAME.md --name NAME --about TEXT`. Its `Source` names the transcript by its file
  name without `.jsonl`: the session id, or `agent-<agentId>`. Tool output stays out unless you add
  `--with-tool-output`; ask the user first, since it carries file contents and secrets.
- **One format.** The script reads these transcripts and no other format. It tells a session's
  file from a subagent's by structure, and its header says how and which lines open a turn.

## Access

A task's `access` names capabilities; on this host they map to these tools: `read` to `Read`,
`Grep` and `Glob`; `edit` to `Edit`, `Write` and `NotebookEdit`; `shell` to `Bash` (or
`PowerShell`); `web` to `WebFetch` and `WebSearch`; `spawn` to `Agent`.

- **Only an agent type narrows tools.** The `Agent` call has no parameter that narrows an agent's
  tools; a definition's `tools`, `disallowedTools` and `permissionMode` do. Choose the narrowest
  fitting type, by the fit check under "Your own agent types". Restrictions on capabilities the type
  exposes beyond `access.tools` hold by instruction; name those restrictions in `held_by`.
- **What a built-in type enforces.** Every built-in type that passes the fit check has `Bash`, and
  `general-purpose` has every tool, so on it read-only work, the read paths, no web and no network
  all hold by instruction.
- **What one of the user's own types can enforce.** With `agents.own_agents` on, a type whose
  definition lists `disallowedTools: WebFetch, WebSearch`, or a `tools` list without them, withholds
  the web tools, so `web` left out of `access.tools` is enforced. The shell can still reach the
  network, so `network` with `allowed` false holds by instruction, and so do read paths.
- **A chat fork** has the main session's exact tool pool, so its `access` holds by instruction
  alone.
- **A `claude -p` process** takes its limits from the command line `xrun.py` builds: plan mode for
  a reader, `Agent` withheld and connectors off. "Agents run as `claude -p` processes" says what
  each one enforces.
- **Write `held_by` from this,** naming the type, such as "The web tools are withheld by the agent
  type reference-reader; the read paths and the network hold by instruction."

## Isolation

The tiers map to this host as follows.

- **none**: leave `isolation` out. The agent starts in the main conversation's current directory and
  works in place, and the orchestrator commits (`may_commit` false). It is the only tier outside a
  git repository.
- **ephemeral, self-made route**: the route for every writing agent on a worktree tier. Create the
  worktree before you package the task, with `git -C REPO worktree add -b BRANCH PATH BASE`, where
  REPO is the repository the agent's slice is in, as
  [isolation.md](isolation.md) describes, set the task's `workdir` and `branch`, point its `scope` and `done_when` checks at
  absolute paths inside the worktree, and leave `isolation` out. There is no `cwd` parameter, so the
  agent starts in the main conversation's directory and enters `workdir` itself, using absolute
  paths as the standing text requires. As at tier none, the scope is the boundary on this route.
- **ephemeral, host route, for an agent that writes nothing**: `isolation: "worktree"`. Claude Code
  creates `<repo>/.claude/worktrees/agent-<agentId>` on branch `worktree-agent-<agentId>`. `<repo>`
  is the git root of the main conversation's current directory, not the slice's folder, so make sure
  that directory is inside the target repository before the spawn. Outside a git repository, with no
  `WorktreeCreate` hook, the spawn fails with `Cannot create agent worktree: not in a git repository
  and no WorktreeCreate hooks are configured.` The agent's edits and commands aimed at the main
  checkout are refused, and the worktree's path exists only once the spawn returns, so a task
  written before the spawn cannot name it. A writing agent on this route could not reach its
  `scope`; use the route only for a task with an empty `scope`. Leave the task's `branch` and
  `workdir` null, then write `worktree-agent-<agentId>` and the worktree path into the roster row.
- **session**: use the self-made route, so you choose the path and the branch name, and keep the
  worktree when the agent finishes.
- `isolation: "remote"` is out of scope for this skill; pass `"worktree"` only.

**Clean-up on the host route.** When the agent finishes having changed nothing, the host removes the
worktree and its branch. A worktree with changes stays, locked while the agent runs, until a periodic
sweep after `cleanupPeriodDays`, and that sweep never removes work. The finished result carries
`worktreePath` and `worktreeBranch` only when the worktree was kept. Close each kept worktree
yourself, in the order [isolation.md](isolation.md) gives.

**How the host picks a new worktree's base.** This applies to the host route only; on the self-made
route, BASE is whatever you name. Before each spawn with `isolation: "worktree"`, work the base out
yourself:

1. **Read the setting.** Take `worktree.baseRef` from the first of these files that sets it:
   `<repo>/.claude/settings.local.json`, `<repo>/.claude/settings.json`, then the user settings file
   (`~/.claude/settings.json`, or `settings.json` in `$CLAUDE_CONFIG_DIR` when that is set). With
   none set, the value is `"fresh"`. The accepted values are `"fresh"` and `"head"`; a branch name
   is not one. The desktop engine loads the same user, project and local sources.
2. **`"head"`** resolves to the current local `HEAD` of the main conversation's directory; inside a
   worktree, to that worktree's `HEAD`.
3. **`"fresh"`** resolves to the default branch of the remote named `origin`; Claude Code reads no
   other remote. It takes the branch `origin/HEAD` points to, else `main` when `origin/main` exists
   locally, else `master` when `origin/master` does, else the name `main`. When that branch's
   remote-tracking ref exists locally, the worktree starts from it, fetched first when the
   repository's last fetch is more than 24 hours old (that fetch gives up after 5 seconds). When it
   does not, Claude Code fetches the branch at the spawn and falls back to local `HEAD` only when
   that fetch fails: no remote named `origin`, no such branch there, or no network.
4. **Count what the agent would miss** with `git rev-list --count <base>..HEAD` in the main
   conversation's directory, using the base from step 2 or 3. When the preflight of
   [git_lanes.py](../scripts/git_lanes.py) reports `remote_name` `origin` and a `remote_head`
   equal to that base, its `commits_not_on_remote_default` is the same count. When the base is not
   recorded locally, the count cannot run, so treat the miss as unknown. Above zero or unknown, take
   the self-made route with the current branch as BASE, or ask the user whether to set
   `worktree.baseRef` to `"head"` (`/config` offers it as "Worktree base ref" and writes it to the
   user settings file); a durable setting is theirs to choose.

So in a repository with an `origin`, a fresh worktree starts from the default branch rather than the
branch in front of you, and lacks unmerged and unpushed work.

**Files a worktree lacks.** A `.worktreeinclude` file at the project root, in gitignore syntax, makes
Claude Code copy the files that match it and are gitignored into each worktree it creates for a
subagent. A `WorktreeCreate` hook bypasses it. On the self-made route, give the agent a setup step
for the files it needs. On the host route, repository filter drivers are skipped, so Git LFS files
arrive as pointers.

## Watching and completion

- **Let completion notify.** Background is the default, and each report arrives in a later turn on
  its own. Between notices the orchestrator stays idle.
- **Process agents notify through one wait.** A single background Bash call on `xrun.py wait
  RUN_DIR... --any` covers every `claude -p` process in flight; see "Agents run as `claude -p`
  processes".
- **Read thresholds from status files** with `ao.py status read FILE --threshold TEXT`.
- **Leave `output_file` unread**, apart from the one model line "Models and effort" reads. It is a
  symlink to the agent's full JSONL transcript under `~/.claude/projects/`, and it grows with
  everything the agent reads. For a handoff packet, `claude_transcript.py` reads it, and you read
  only its list and the packet.
- **Nested agents.** In the interactive CLI a subagent waits for its own background children. In
  `claude -p` and Agent SDK sessions it does not, and a child that finishes after its launcher
  reports to the main conversation. So an agent whose task's `layers_below` lets it spawn gives its
  children `run_in_background: false` where its schema has that parameter, and their reports come
  back to it as tool results.
- **A scripted orchestrator.** `claude -p` stays open while background agents run, for at most 10
  minutes of idle waiting (`CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS`), then stops them and drops their
  partial results. It emits one `result` per turn, so each report arrives in a later `result`.
- **Hand-back ends the run.** From 2.1.285, a subagent in auto mode ends its run as soon as it hands
  its report back; see "Old patterns".

## Resuming and correcting an agent

- **Answer a parked agent** with `SendMessage` to its `agentId`. Write the first line as
  `Answer to <ask id>: <decision>`, then any packet the answer carries, then the `answer` as one
  fenced json block, last. The agent resumes in the background with its transcript, so the answer
  need not restate the task.
- **Correct a running agent** the same way; it reads the message at its next tool round.
- **Answer a request** while the agent works, the same way: `SendMessage` to its `agentId`, the
  first line `Answer to request <request id>: <decision>`, then the `answer` with `request_id` set.
  The agent reads it at its next tool round, and nothing parks. Append the message to its
  `spawn_file`. The sub-agents page says a running agent is reached by the agent ID its spawn
  returned.
- **Stop a running agent** with `TaskStop` and its ID. An unknown ID returns an error that lists the
  running background agents by ID and description.
- **Answer in batches under the cap.** A resume takes a running slot without checking the limit of
  20, so answering many parked agents at once can exceed it.
- **Respawn** an `Explore` or `Plan` agent, or one the user stopped, with the prior return as
  context.
- **After a restart,** resume the same session; its subagent transcripts last `cleanupPeriodDays`
  (default 30).
- **A session run with `--no-session-persistence`** keeps no transcript, so respawn its agents with
  the prior return as context rather than resume them.

## Showing the run

- **Desktop Code tab:** call `mcp__visualize__read_me` once with the modules the view needs and the
  `platform`, then render each view with `mcp__visualize__show_widget`. The desktop-only tool
  `mcp__ccd_session__read_widget_context` reads a rendered widget's state. The host draws its own
  controls in the widget's top-right corner: keep about 44 px clear there.
- **CLI:** structured text, as [widgets.md](widgets.md) describes.
- **The `config` view on this host.** `agents.max_layers` takes at most the nesting cap above, 3 by
  default. The `agents.own_agents` row shows, since this host spawns by agent type; its agent list
  shows each type's source as this project, `~/.claude/agents`, a plugin's name, or the session,
  and the `machine` filter narrows by the same sources.
- **The `roles` view on this host.** The `claude` tab's model control offers `host default`, which
  stores `null`, and the values the live `Agent` schema's `model` enum lists, such as the family
  names. Beside each family, show the version it runs today, filled at render time and never
  stored: the session's own model for its family, the host's current-model list where the host's
  context gives one, else the family name alone. A save stores the family name. The effort control
  offers `host default`, then the values the live `Agent` schema's `effort` enum lists, which on
  2.1.292 and later are `low`, `medium`, `high`, `xhigh` and `max`. The `claude` CLI has no listing,
  so the `Agent` enums are the whole list; a model's full name, for the process route only, goes in
  as text and is checked at launch.

## Running the skill's scripts and where a standalone skill is discovered

**Discovery.** Claude Code finds a skill at:

- `~/.claude/skills/<name>/SKILL.md`, for every project on this machine, in the CLI and in desktop
  local sessions;
- `.claude/skills/<name>/SKILL.md` in the start directory and in each parent up to the repository
  root;
- `<subdir>/.claude/skills/` nested in the project, once Claude touches a file there or after
  `/add-dir`;
- `.claude/skills/` inside a directory added with `--add-dir`;
- enterprise managed skills.

A symlinked skill folder is followed. A skill folder anywhere else is found only when a plugin serves
it, so place or symlink this folder into one of the locations above.

**Running scripts.** When the skill is invoked, Claude Code prepends
`Base directory for this skill: <absolute path>` to it, and substitutes `${CLAUDE_SKILL_DIR}` with
the same folder inside SKILL.md and `allowed-tools`. Run every script by absolute path from that
directory, such as `python3 <base directory>/scripts/ao.py config`, and set each task's `ao_script` to
`<base directory>/scripts/ao.py`. The scripts find their own folder through `__file__`.
`${CLAUDE_SKILL_DIR}` is unset in Bash and never expanded in reference files, so the reference files
write `<base directory>`.

## Traps

Each fails silently or looks like success.

1. **No `name` without agent teams.** The default `Agent` schema has no `name`, although a docs page
   describes one. Address agents by `agentId`.
2. **Agent teams change what spawns.** With `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` on, a named spawn
   from the main conversation of an interactive CLI session becomes a full teammate session unless
   the call itself passes `isolation`. Agent teams are a CLI feature, absent from the desktop app.
   Run the skill with the variable unset or `0`.
3. **`run_in_background` vanishes** where fork mode is on (the interactive CLI default) or background
   tasks are disabled. Plan on background agents on both surfaces.
4. **`model` vanishes** when `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` is set, and every agent runs the
   forced model.
5. **Per-spawn effort needs v2.1.292 or later.** On an older engine the `Agent` schema has no
   `effort`, and a tier's effort in the models file is recorded, not applied.
6. **Worktree isolation follows the main conversation's directory,** which moves when the main
   conversation runs `cd`.
7. **A fresh worktree starts from `origin`'s default branch,** not the branch in front of you,
   unless `worktree.baseRef` is `"head"`. It starts from local `HEAD` only when the fetch of that
   branch fails, as in a repository with no remote named `origin`.
8. **Worktrees with changes stay** until the retention sweep. Close each one yourself.
9. **Claude Code tells every subagent not to write report or summary .md files** in a note it appends
   to the system prompt. Name every file you want written in the task: the `status_file` always, and
   a `report` path when you want a longer report.
10. **Standing text in `prompt` can be compacted away.** The `spawn_file` is the agent's way back.
11. **`output_file` is the full transcript.** Reading it floods your context.
12. **Background subagents cannot list agents.** Without names, a child knows only `main`.
13. **`"main"` works only from a background subagent.** Sent from the main conversation it fails with
    a note that "main" addresses you; address a child by its `agentId`.
14. **Resumes bypass the concurrency cap.**
15. **An agent the user stopped refuses a resume.** One stopped with `TaskStop` accepts it.
16. **In auto mode the `Agent` result is a stub.** A hook or script that reads its `content` finds no
    report; the report is the `SubagentHandback` message.
17. **A background agent's permission grant is session-wide.** Answering its prompt with "don't ask
    again" applies to the main conversation too.
18. **Nested reports can land in the main conversation** in `claude -p` and Agent SDK sessions.
19. **`claude -p` drops slow background agents** after 10 minutes of idle waiting.
20. **Two engines on one machine.** A fix in the changelog may exist in the CLI and not in the
    desktop's bundled engine, or the reverse.
21. **The environment block can disagree with the working directory.** An agent's "Is a git
    repository" line has been observed wrong; run `git rev-parse` to decide.
22. **`SendMessage` costs a `general-purpose` child one extra call,** since it is deferred there and
    loads through `ToolSearch`.
23. **A `claude -p` run emits one `result` per turn.** A script that stops at the first one loses
    every report.
24. **Startup is not free.** Startup context varies with the agent type and the tools and MCP
    servers loaded. Count that overhead before choosing the fan-out.
25. **A file named `claude.md` loads as project instructions.** On a case-insensitive disk (the
    macOS default) Claude Code reads it as a nested `CLAUDE.md` once a session touches its folder.
    Name every file the run writes, task files and notes included, so that it matches none of the
    instruction-file names [protocol.md](protocol.md) lists, in any case; `ao.py package` refuses them.
26. **Fork mode is not a chat fork.** Fork mode is a session setting that runs every subagent in
    the background; a chat fork is one agent spawned with the `fork` type. Fork mode on is what
    makes the `fork` type available, so a desktop session, with fork mode off, has none.
27. **A chat fork carries the whole chat.** Everything said in this conversation reaches it,
    private context included, and only its final report comes back.
28. **A `claude -p` writer without the allow rule appends nothing.** `acceptEdits` with
    `--permission-prompts none` denies the Bash call to `ao.py`, and the agent returns `partial`.
    Launch writers through `xrun.py`, which adds the rule.
29. **A plan-mode reader records no denial.** The model declines the status append on its own, so
    `.permission_denials` stays empty and the status file stays empty.
30. **An unknown model reads `subtype` `success`.** Judge a `claude -p` result by `.is_error`.
31. **The PATH `claude` is not the desktop engine.** A process route runs whatever release is on
    PATH, which may differ from the engine this chat runs in.

## Old patterns

Behaviour of earlier releases, for a machine that has not upgraded.

- Before 2.1.285, a subagent in auto mode did not end its run when it handed its report back.
- `TaskOutput` was removed in 2.1.277. Read a background agent's report from its completion
  notice, and its progress from its status file.

## Related

- [SKILL.md](../SKILL.md): the run checklist and the capability table these operations fill.
- [standing.md](../assets/standing.md): the standing text every agent receives in `prompt`.
- [protocol.md](protocol.md): the spawn, the mid-run messages and the return this host carries.
- [isolation.md](isolation.md): the tiers, how a branch closes, and the self-made worktree route.
- [widgets.md](widgets.md): the views, as a widget in the desktop and as structured text in the CLI.
- [config.md](config.md): the settings and the models file's layering, including
  `agents.own_agents` and `role_agents`.
- [models.json](../config/models.json): the tier for each role and the model for each tier.
- [models.md](models.md): how the plan offers the models and efforts the host lists, proposes a
  route per agent and marks a stale pick.
- [ao.py](../scripts/ao.py): `package`, `packets`, `status`, `roster`, `check` and `config`.
- [xrun.py](../scripts/xrun.py): `launch`, `wait`, `result`, `resume`, `cancel` and `models` for
  agents run as `claude -p` processes.
- [git_lanes.py](../scripts/git_lanes.py): the preflight, whose `commits_not_on_remote_default`
  counts what a worktree based on the remote's default branch would miss.
- [claude_transcript.py](../scripts/claude_transcript.py): packets built from earlier turns of this
  host's saved transcripts, a session's or an agent's.
