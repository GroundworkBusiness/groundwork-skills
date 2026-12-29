# Cross-model delegation

This skill runs each agent either as this host's own subagent or as one detached process of
another agent CLI, so a run can put a reviewer on a different vendor's model from the builder,
spend another provider's quota, or set a model or effort the native spawn cannot carry. Read this
file before planning any agent that runs as a CLI process, and again when one parks, fails or
finishes. The protocol stays as it is for every agent: the same standing text, task, ask, answer,
return, status lines and roster ([protocol.md](protocol.md)).

## Contents

- The rule
- Terms
- Native or CLI, per agent
- Choosing the route
- Before the first launch
- The run, step by step
- What a CLI agent is told
- Per harness
- Status files as the shared channel
- Containment
- Failover
- Cost and quota
- Watching, per host
- Routing
- Antigravity as a route to other vendors' models

## The rule

Standing rule 7 in [SKILL.md](../SKILL.md) reads: one host per agent, named in the plan. Each agent
runs either as this host's native subagent or as one process of an enabled harness through
`scripts/xrun.py`. Every agent receives the same standing text and returns the same JSON, whatever
runs it. Rules 1 to 6 and 8 hold for CLI agents exactly as for native ones.

Any enabled harness may take any role. A writer on another harness works at tier `none`, on a slice
no other agent in its stage can reach, or in a worktree you make for it and name as its `workdir`,
as for a native agent ([isolation.md](isolation.md)).

## Terms

| Term | Meaning here |
|---|---|
| harness | The CLI that runs an agent: `claude`, `codex`, `grok` or `agy`. The same keys name the blocks under `providers` in the models file |
| native | The host's own spawn tool; the host SOP, [host.md](host.md), names it |
| CLI agent | One agent run as one detached process of a harness's CLI, launched by `xrun.py` |
| route | The harness, model and effort an agent runs on, written `harness:model@effort` in a plan line. For `agy` the effort is part of the model slug, so its route is `agy:SLUG` |
| quota account | The account whose usage pays for a run: always the harness's own, so a model from another vendor run through `agy` spends Antigravity's quota |
| run folder | The folder that holds the run's `tasks/` and `status/` folders, the parent of each task's `task_file` and `status_file` folders |
| launch folder | `RUN_FOLDER/xrun/AGENT-N/`, one per launch or resume, readable by the owner only |
| `RUN_DIR` | A launch folder's absolute path: the `run_dir` that `launch` or `resume` printed and the roster row records. `wait`, `result`, `resume` and `cancel` take it; a bare `route_id` works only with `--run-folder RUN_FOLDER` |

## Native or CLI, per agent

Choose per agent, from the route:

- **Native** when the host's own spawn tool carries the route. Claude Code's `Agent` tool takes any
  Claude model and effort, and Codex's `spawn_agent` takes any listed model and reasoning effort.
- **CLI** when the route names another harness, or a model or effort the native spawn cannot take.
  Antigravity's `invoke_subagent` takes a tier only (`inherit`, `flash_lite`, `flash` or `pro`) and
  no effort, so a slug or a per-agent effort on `agy` runs as a CLI agent. Grok Build's
  `spawn_subagent` takes no model and no effort, so a per-agent Grok model or effort runs as a CLI
  agent too.

Plan a CLI route only on a harness `routing.enabled` turns on ([config.md](config.md)).
`xrun.py launch` refuses a harness the `providers` block of this skill's models file lacks.

## Choosing the route

For each agent, take the first of these that gives a route:

1. The user's pick.
2. The role's saved pick for that harness: the role's tier in the models file, and that harness's
   model and effort for the tier.
3. The host default.

Offer what the host's spawn schema and `python3 scripts/xrun.py models` list today, as
[models.md](models.md) describes. When a saved pick is missing from today's listing, mark it
`stale: not listed by HARNESS today` in the plan, propose the nearest listed model beside it, and
let the user's go decide. Substitute nothing silently.

A bad pick costs nothing on two harnesses: `claude` answers an unknown model with an error result
at zero tokens, and `agy` refuses a conflicting slug and effort before any turn. `claude` has no
listing command, so a `claude` pick is checked at its launch and never before.

Each plan line shows the agent's route, its transport (`native` or `cli`), where the route came from
(`saved`, `proposed` or `host default`), the quota account it spends, and `connectors live` where it
applies. The user's go covers all of it.

## Before the first launch

- **Run the launcher on macOS or Linux.** `xrun.py launch`, `wait`, `result`, `resume` and `cancel`
  start each agent in a process group of its own and end a run through that group, so they need a
  POSIX system and refuse on Windows. There, run them inside WSL, with each CLI installed and signed
  in there. `ao.py`, `xrun.py models` and native subagents work on Windows too, with `py -3` in
  place of `python3` ([scripts.md](scripts.md)).
- **Sign each CLI in with a login it stores itself.** The launcher hands a CLI only the environment
  allowlist in "Containment", never the parent's environment and never a credential variable, so a
  CLI whose credential lives only in an environment variable, such as an API key exported in the
  shell, starts signed out. Sign each harness in once through its own sign-in command, outside the
  run, and the CLI finds that stored login at launch. `xrun.py result` names a sign-in failure it
  recognizes `auth`.
- **Keep credentials out of the run's files.** A task, a packet, an answer and the prompt are all
  written to the run folder, so none of them carries a key or a token.

## The run, step by step

1. **Route** each agent, as above.
2. **Package** with `ao.py package TASK_FILE --out SPAWN_FILE`, as for a native
   agent. A CLI agent's task sets `transport` to `cli`, `harness` to its harness key, and
   `report_to` to `null`: a detached process has no channel back while it runs. Give a read-only
   CLI agent no `threshold`.
3. **Launch** each CLI agent of the stage in the same turn as the native spawns:

   ```text
   python3 scripts/xrun.py launch --harness HARNESS --task-file TASK_FILE --model MODEL [--effort EFFORT] --fs read-only|workspace-write [--sacrificial] [--connectors-live] [--dry-run]
   ```

   It makes the launch folder, writes `prompt.md` there as the packaged message plus the detached
   section below, builds the command line from its table for the harness, and starts a small
   wrapper in a new session and process group. The wrapper hands the prompt to the CLI the way that
   harness takes it, sends stdout and stderr to files, and writes the exit code to `exit.json`.
   `launch` records the route, the command line, the wrapper's process id and any session id it
   minted in `launch.json`, prints `route_id` and `run_dir`, and returns at once. The wrapper
   outlives the chat's compaction. `--dry-run` prints the command line and starts nothing. Record
   `route_id` and `run_dir` on the agent's roster row.

   With `--sacrificial`, `launch` copies the task's `workdir` to `RUN/root`, runs the agent there
   writable, and moves the task's path fields into that copy: `workdir`, each `scope` and `ground`
   entry, each `access.read` path, each packet and `ao_script`, when the value is the workdir or
   lies inside it by path components. The `status_file` and every other path stay as written, and
   free text, such as a `done_when` check, the notes or the objective, goes out unchanged: the
   detached section gains one line telling the agent that paths under the original folder mean the
   same paths under its copy. `launch` writes the moved task and the full message to
   `RUN/task.json` and `RUN/spawn.md` and points the task's `task_file` and `spawn_file` at them,
   so an agent that re-reads its spawn file after compaction reads the copy's paths; `resume`
   appends each answer there too, moving only its `scope_add`. The launch command and
   `launch.json` come from that same moved task. A `--sacrificial` task needs a `workdir` that is
   the absolute path of an existing folder, and a spawn file whose task block matches its task
   file; `launch` refuses any other. Every launch also refuses a workdir or run folder whose path
   holds a quote, backtick, dollar sign, backslash or newline.
4. **Run.** The agent reads its message, appends status lines through `ao_script` where its
   containment lets it write its status folder, and ends with its return.
5. **Learn** with one wait per stage, run as the host's background command (Watching, per host):

   ```text
   python3 scripts/xrun.py wait RUN_DIR... --any [--timeout S]
   ```

   It exits the moment any listed run writes `exit.json` or loses its wrapper, and prints that
   run's `route_id`, `run_dir` and `state`. Read that run, then start the wait again with the
   `RUN_DIR`s still running.
6. **Read** with `python3 scripts/xrun.py result RUN_DIR`. It reads the harness's final text,
   extracts the return (the last fenced json block whose object has `"kind": "return"`, else the
   whole text when it is one bare return object), and checks it with `ao.py check`. It prints the
   return, the process status, the usage, the harness's session id, each path in the return's
   `files` with whether it exists and its size, and, when no valid return came back, a `failure`
   class: `rate_limit`, `auth`, `exit`, `no_return`, or `lost` when `exit.json` is missing and the
   wrapper is gone. Review the return as checklist step 11 says, and update the roster row with the
   result's session id, usage and containment. A resume is a new route: in the same patch that
   records its `route_id`, move the earlier launch's usage under `usage_by_route` keyed by the old
   route id, as [protocol.md](protocol.md) shows, so the summary counts every launch.
7. **Answer** a `blocked` return. Write the `answer` JSON to a file, append the message to the
   agent's `spawn_file`, and run:

   ```text
   python3 scripts/xrun.py resume RUN_DIR --answer-file ANSWER_FILE
   ```

   It sends `Answer to ASK_ID: DECISION` plus the answer as one fenced json block through the
   harness's resume form, into the agent's own session, so its context is intact. The resume is a
   new launch with its own `route_id` and `resume_of` set to the parked one; it keeps the launch's
   containment except where the CLI cannot take it. Go back to step 5 with the new `run_dir` it
   prints.
8. **Close.** Review and integrate as for any agent. `python3 scripts/xrun.py cancel RUN_DIR` stops
   a run by ending its recorded process group. The launch folders sit inside the run folder and go
   with it.

## What a CLI agent is told

`xrun.py launch` appends one of two sections after the packaged message, with `PROGRAM` the
harness's command and `ROOT` the task's `workdir`, or its copy under `--sacrificial`. They differ
in one line: what to do when a status append is refused. The exact prompt of each launch stays in
its `prompt.md`.

A launch whose task `scope` is empty gets this one, with or without `--sacrificial`: it is
read-only, so it has no threshold and its sandbox may refuse the append:

~~~text
## Running detached

- You run detached under `PROGRAM` in `ROOT`: a process the orchestrating chat does not own, so nobody reads your turn while it runs.
- You have no message channel. Treat `report_to` as null whatever the task says: send no notices, and put every question in a return whose `status` is `blocked`, with its `asks`. The orchestrator answers by resuming your session.
- Your return is the last fenced json block of your final message. Write nothing after it.
- Append status lines through the task's `ao_script`. When `python3` is missing from your PATH or your sandbox denies the append, note that in one line of your return's `did`, append nothing further, and carry on: a refused append is never a blocker, and your return carries your progress.
- Read no other agent's status file.
~~~

A launch with a non-empty `scope` writes, so a refused append is a blocker it reports:

~~~text
## Running detached

- You run detached under `PROGRAM` in `ROOT`: a process the orchestrating chat does not own, so nobody reads your turn while it runs.
- You have no message channel. Treat `report_to` as null whatever the task says: send no notices, and put every question in a return whose `status` is `blocked`, with its `asks`. The orchestrator answers by resuming your session.
- Your return is the last fenced json block of your final message. Write nothing after it.
- Append status lines through the task's `ao_script`: the orchestrator reads them to know when your work is ready. When an append is refused, by your sandbox, a permission rule or a missing `python3`, return `blocked` with an ask whose `trigger` is `permission`, naming the refused command and its error.
- Read no other agent's status file.
~~~

Under `--sacrificial`, both gain this line after the first, with `ORIGINAL` the task's `workdir`:

~~~text
- Your task names `ORIGINAL`, and you work in `ROOT`, its copy: read every path under `ORIGINAL` in the task's text as the same path under `ROOT`, and keep its `status_file` as written.
~~~

So a CLI agent sends no notices. A `request` for more access, a collision or a failure arrives in
its return, as an ask or in `did` and `next`, and every ask arrives as a parked return.

## Per harness

`xrun.py` builds every command line below; this section says what each one does, so you can read a
`--dry-run`, a `launch.json` or a failure. `ROOT` is the task's `workdir`, or its copy under
`--sacrificial`, `RUN` the launch folder,
`STATUS_DIR` the folder holding the task's `status_file`, `AO_SCRIPT` the task's `ao_script`,
`AGENT` the task's `agent`, and `UUID` a session id the launcher mints. Square brackets mark what
containment adds (next sections). No launch carries `--json-schema` or `--output-schema`: each
shapes the output but drops the fenced return block, and the fenced block checked by `ao.py check`
is the contract.

### claude

- **Launch:** `claude -p --output-format json --model MODEL --effort EFFORT --session-id UUID
  --permission-mode plan|acceptEdits --permission-prompts none --name AGENT`, with
  `[--allowedTools "Bash(python3 AO_SCRIPT status append *)" --add-dir STATUS_DIR]` for a writer,
  `[--disallowedTools Agent]` unless the task's `layers_below` is above 0, and
  `[--strict-mcp-config --mcp-config '{"mcpServers":{}}']` unless connectors are live.
- **Prompt:** on stdin, which is then closed.
- **Return:** one JSON object at exit. `.result` holds the final text; `.session_id`, `.is_error`,
  `.usage`, `.total_cost_usd` and `.permission_denials` sit beside it. An unknown model returns
  `is_error` true with `api_error_status` 404: read `is_error`, since `subtype` still reads
  `success`.
- **Resume:** `claude -p --resume ID` plus the launch's flags without `--session-id` and `--name`,
  with the answer on stdin.
- **Model and effort:** `--model` takes an alias or a full model name; `--effort` takes the levels
  `claude --help` lists. There is no listing command.
- **Model proof:** the keys of `.modelUsage`.

### codex

- **Launch:** `codex exec --json -m MODEL -c model_reasoning_effort="EFFORT" -c
  approval_policy="never" -s read-only|workspace-write -C ROOT --skip-git-repo-check -o RUN/final.md
  -`, with `[--add-dir STATUS_DIR]` for a writer and `[--ignore-user-config]` unless connectors are
  live. `-m` is always passed, because `--ignore-user-config` drops the configured model too.
- **Prompt:** on stdin (`-`), which is then closed.
- **Return:** JSON Lines on stdout. The final text is the last `item.completed` event whose
  `item.type` is `agent_message`, also written to `RUN/final.md`; `thread.started` gives the thread
  id; `turn.failed` marks a failure.
- **Resume:** `codex exec resume THREAD --json [--ignore-user-config] -m MODEL -c
  model_reasoning_effort="EFFORT" -c approval_policy="never" -c sandbox_mode="MODE"
  --skip-git-repo-check -o RUN/final.md -`, with `--ignore-user-config` unless connectors are live,
  as at launch. A resume takes no `-s`, `-C` or `--add-dir`, so keep the run folder under the system
  temporary directory, which `workspace-write` lets a run write by default; elsewhere a resumed
  writer cannot append its status.
- **Model and effort:** any model `codex debug models` lists, at any effort the listing gives that
  model, `ultra` included where listed.
- **Model proof:** none in the output; the route records the model passed.
- **Never** `--ephemeral`: a resume needs the thread.

### agy

- **Launch:** `agy --print=PROMPT --output-format json --model SLUG --mode accept-edits --add-dir
  ROOT --add-dir STATUS_DIR --log-file RUN/agy.log --print-timeout 0`. Every launch, reader or
  writer, names both folders; without `--add-dir ROOT` the agent writes into its own scratch folder.
- **Prompt:** `--print=PROMPT` up to 30,000 bytes. Above that, `--print= --input-format stream-json
  --output-format stream-json`, with the prompt as one stdin line,
  `{"event":"user","message":{"role":"user","content":"..."}}`.
- **Return:** one JSON object. `.response` holds the final text; `.conversation_id`, `.status`,
  `.usage` and `.duration_seconds` sit beside it. A `.status` other than `SUCCESS` is an error, with
  `.error` saying why. Under stream-json the return is the `result` event's `.result.response`.
- **Resume:** `agy --print=ANSWER --conversation ID` plus the launch's flags. `--continue` resumes
  the latest conversation instead, so a named agent always resumes by its id.
- **Model and effort:** the slug alone, as `agy models` lists it; its suffix is the effort. Never
  pass `--effort` beside a slug: a differing pair is a hard error.
- **Model proof:** in `RUN/agy.log`, the label that follows the line `Resolving model SLUG`; record
  it in the roster row's `route`. A label line alone proves nothing, since the log also prints the
  session default when a model fails to resolve. It names the model agy asked for; the backend's
  confirmation of the model that answered is not available.
- **Never** `--sandbox` or `--mode plan`.

### grok

- **Launch:** `grok --prompt-file RUN/prompt.md --verbatim --session-id UUID --cwd ROOT --model
  MODEL --reasoning-effort EFFORT --output-format json --sandbox read-only|workspace
  --no-subagents`, with `--allow "Bash(python3 AO_SCRIPT *)"` for a reader or `--always-approve` for
  a writer.
- **Prompt:** the prompt file.
- **Return:** one JSON object. `.text` holds the final text; `.sessionId`, `.usage`, `.modelUsage`,
  `.total_cost_usd` and `.stopReason` sit beside it. A successful run carries no `error` key, so a
  missing key means no error. `.text` can hold a child's output too, so the return is the last
  fenced block in it.
- **Resume:** `grok --prompt-file ANSWER_FILE --verbatim -r ID --cwd ROOT` plus the launch's
  flags, never `--session-id`.
- **Model and effort:** `--model`, and `--reasoning-effort` from that model's own list in the
  listing. A custom model may list with no efforts; its effort is free text.
- **Model proof:** the key of `.modelUsage`. The billed id may carry a `-build` suffix the listing
  lacks, so the roster row's `route` keeps the listed id requested and the key sits beside it as the
  proof.
- **Never** `--json-schema`: it can skip the tool call and report a write that never happened.

## Status files as the shared channel

Status files stay the one channel every agent shares with you, whatever runs it. Each agent
appends to its own `status_file` through the absolute `ao_script`, and you read them with
`ao.py status read FILE --threshold TEXT` at known moments. The wrapper never writes an agent's
status file, so the agent stays its only writer.

- **A CLI agent needs its status folder, not the launch folder.** A writable `claude` or `codex`
  launch, and every `agy` launch, names `STATUS_DIR` with `--add-dir`. A `grok` launch names no
  extra folder, so its writer's status folder lies under a folder its profile writes (next bullet).
  Only the wrapper writes the launch folder.
- **A `grok` writer's run folder goes under `/tmp`.** Its `workspace` profile writes the launch
  root, `~/.grok/`, `/tmp`, `/var/tmp` and the per-user temporary folder, and nothing else, so make
  the run folder under `/tmp`, such as with `mktemp -d /tmp/ao-XXXXXX`. `launch` resolves the status
  folder with `realpath` and refuses a `grok` writer whose status folder lies under none of the
  launch root, `/tmp`, `/var/tmp` and `$TMPDIR`.
- **A `claude` writer needs the allow rule.** `acceptEdits` with `--permission-prompts none` denies
  the shell call to `ao.py` until `--allowedTools "Bash(python3 AO_SCRIPT status append *)"` is
  passed.
- **An `agy` writer depends on an account setting.** Its shell call runs without a prompt only
  where the account's Antigravity settings carry `toolPermission=always-proceed`; launch flags
  cannot grant it, so confirm the setting before planning an `agy` writer.
- **A read-only CLI agent writes no status line you count on.** `claude` in plan mode declines the
  append, and `codex -s read-only` refuses it; a `grok` reader may append but is not counted on. An
  agent whose task `scope` is empty is read-only: when its sandbox denies its append, it notes that
  in its return and carries on with its slice, and a denied append is never a blocker. So a read-only CLI agent gets no `threshold`,
  and its progress is its return.

## Containment

`launch` asks each CLI for the narrowest mode it has, and the run records what each launch
achieved, per dimension, never what it asked for: the roster row's `containment` carries
`filesystem`, `tools` (connectors) and `env`. Defaults fail closed: `filesystem` read-only, `tools`
off, `env` minimal. The task's `access.held_by` says the same in words: what the harness enforces,
and what holds only by instruction.

| | `claude` | `codex` | `agy` | `grok` |
|---|---|---|---|---|
| Read-only | `--permission-mode plan`: the model declines writes, with no lock below it; record `plan-mode` | `-s read-only`: enforced by the operating system; record `read-only` | None. Run writable in a throwaway copy of the root with `--sacrificial`, which points the message's workdir paths at the copy; record `sacrificial-copy` | `--sandbox read-only`, which still writes under the system temporary folder; record `read-only` |
| Writable | `--permission-mode acceptEdits`, the allow rule and `--add-dir STATUS_DIR` | `-s workspace-write -C ROOT --add-dir STATUS_DIR` | `--mode accept-edits --add-dir ROOT --add-dir STATUS_DIR` | `--sandbox workspace --always-approve` |
| Approval | `--permission-prompts none`: nobody answers a detached prompt | `-c approval_policy="never"` | `accept-edits` plus the account's `toolPermission=always-proceed` | A reader: `--allow "Bash(python3 AO_SCRIPT *)"`, enough without `--always-approve`; a writer: `--always-approve`, only beside a `--sandbox` profile |
| Connectors off | `--strict-mcp-config --mcp-config '{"mcpServers":{}}'`; record `off` | `--ignore-user-config` removes every server the user configured; two built-in namespaces remain, so record `user connectors off, built-ins remain` | No per-run switch: `launch` requires `--connectors-live` and records `connectors live` | No proven per-run switch: `launch` requires `--connectors-live` and records `connectors live` |
| Environment | An allowlist of names, never the parent's environment and never a credential variable: `PATH HOME SHELL LANG LC_ALL TMPDIR TERM USER`, plus `CODEX_HOME` or `CLAUDE_CONFIG_DIR` when set, so a CLI whose settings folder was moved still finds it | same | same | same |
| Nested spawns | `--disallowedTools Agent` unless the task's `layers_below` is above 0 | Not blockable: say so in `held_by` | Not blockable: a `self` child holds `invoke_subagent`; say so in `held_by` | `--no-subagents` |
| Never | `--restricted` as a read-only mode: it removes the shell, and writes still work | `--ephemeral` | `--sandbox`, `--mode plan`, `--effort` beside a slug | `--json-schema` |

- **Connectors follow the plan.** `launch` turns connectors off unless it gets `--connectors-live`.
  Pass that flag only when the task's `access` needs a connector or the harness cannot turn them
  off, the plan shows `connectors live` on that agent, and the user's go covers it.
- **Six refusals are built into `launch`,** each an exit 2 with one line on stderr:
  - a bypass or structured-output flag in the command line;
  - a harness the `providers` block of this skill's models file lacks;
  - an `agy` launch with `--fs read-only` and no `--sacrificial`;
  - an `agy` launch without `--connectors-live`, since `agy` cannot turn connectors off;
  - a `grok` launch without `--connectors-live`, since no per-run switch for `grok` is proven;
  - a `grok` writer whose status folder lies outside its sandbox's write roots, the launch root,
    `/tmp`, `/var/tmp` and `$TMPDIR`.
- **Bypass flags stay out.** `xrun.py` never builds `--dangerously-skip-permissions`,
  `--dangerously-bypass-approvals-and-sandbox` or `bypassPermissions`. Grok's `--always-approve`
  beside a sandbox profile is containment: the profile holds the line.
- **A Grok agent's instructions are advice.** A Grok child told to call no tools may still run a
  shell command, and a user's Grok configuration can approve every tool. Every `grok` launch carries
  a sandbox profile, and a `grok` read-only agent goes only where a stray write is harmless.
- **A throwaway copy duplicates the whole root.** Point an `agy` reader's `workdir` at the smallest
  folder its slice needs, as the absolute path of an existing folder. Its status file and ground
  files stay where the task put them, and only paths inside the workdir move to the copy.

## Failover

- **Only a mechanical failure qualifies:** a rate limit or exhausted quota, expired sign-in, a
  non-zero exit or provider error with no return, a clean exit with no output, a lost wrapper, or a
  return whose `files` are missing or empty. `xrun.py result` names the class in `failure` only
  when no valid return came back.
- **These never qualify:** a `blocked` return (answer it), a `partial` one (the task was too big), a
  refusal (a judgement to take to the user), or a valid `done`.
- **You propose; the user's go spends.** On a qualifying failure, propose one relaunch on the next
  route, chosen as in "Choosing the route" with the failed route left out. Nothing retries on its
  own, and `xrun.py` holds no failover chain.
- **One relaunch per agent.** Its containment is never looser than the original's. Its roster row
  sets `failover_of` to the agent it replaces. A relaunch is the same prompt retried, never a second
  opinion, so agreement between the two proves nothing.
- **A native agent that fails on quota** may be relaunched as a CLI agent under the same rules.

## Cost and quota

- **Usage comes from the result object,** as each harness reports it: `claude` gives `usage` and
  `total_cost_usd` (notional on a subscription); `codex` gives token usage and no cost; `agy` gives
  `usage` with no model, effort or cost; `grok` gives `usage`, `modelUsage` and `total_cost_usd`.
- **A resumed `codex` run reports its thread's total,** so `xrun.py result` records `usage` as
  that total minus the launch it resumed, keeps the harness's figure in `usage_reported`, and says
  which in `usage_basis`. A resumed `agy` run's usage may include its earlier turns too; that is
  unverified, so `usage_basis` flags it and the figure stays as reported. `claude` and `grok`
  report each run on its own. Sum a row's `usage` and `usage_by_route` only on that basis.
- **A dash means not reported, never zero.** Every total says how many runs reported it, as
  "reported by N of M runs".
- **Quota is named, not measured.** Each roster row's `quota` names the account its run spends: the
  Claude plan, the ChatGPT plan, the Grok subscription or Antigravity. Nothing in the skill measures
  a quota; the user gives a percent when routing should offload.
- **Antigravity's quota is a free reading on request.** `agy --print="/quota" --output-format json`
  spends nothing and gives `remaining_fraction` and `reset_time` per bucket under `.command.data`,
  for its own models and for other vendors' models, weekly and five-hourly. `grok usage ID` reads
  one session's spend and the model that ran, never the account's quota.
- **State cost per quota account.** Before launching more than about four agents, the plan states
  the expected cost in agents and rough tokens for each account the run spends.

## Watching, per host

Every host waits on CLI agents with the one command from step 5. How it runs differs:

| Host | The wait |
|---|---|
| Claude Code | One `Bash` call with `run_in_background`, started again after each completion; its exit arrives as a completion notice and nothing polls in the chat |
| Codex | The same command in the foreground with a long `--timeout S`; wait again only for the runs still outstanding |
| Antigravity | A background `run_command`, or a `schedule` for a deadline; at each known moment, also run `xrun.py wait` with a short `--timeout` |
| Grok Build | One `monitor` on the command |

The Claude Code form wakes an orchestrator that has ended its turn. On the other hosts, read the
results at each known moment as well.

## Routing

The skill launches every CLI agent through its own `xrun.py` and needs nothing else installed. Its
own config decides each route ([config.md](config.md)):

- **`routing.enabled.HARNESS`** turns a harness on or off for CLI agents and for a failover's next
  route.
- **`routing.provider_order`** orders the harnesses the plan tries when a slice calls for another
  route or a failover needs the next one.
- **The role's saved pick per harness and today's listing** fill in the model and effort.
- **An Antigravity offload is the user's to add:** a saved `agy` pick for the role in the models
  file. The skill ships none, since it ships no model name.

## Antigravity as a route to other vendors' models

Antigravity's listing can include models from other vendors, such as Claude models;
`python3 scripts/xrun.py models --harness agy` shows which today. A run through `agy` spends
Antigravity's quota, whatever the model's vendor, so `agy:SLUG` is a full route of its own.

- **One agent, one slug:** only a CLI agent can name a slug, with `xrun.py launch --harness agy
  --model SLUG`. The native spawn takes a tier and refuses a slug.
- **A whole session:** an Antigravity session started on a slug runs its own turns on that model.
  No artifact records a `self` child's model, so give an agent that needs a given slug its own CLI
  launch with that slug.

| | Through `agy` | Through the vendor's own CLI |
|---|---|---|
| Tools | Antigravity's harness tools, such as `write_to_file`, `run_command` and `invoke_subagent` | That CLI's own tools |
| Skills | The skills Antigravity's own skill folders hold | That CLI's skills and plugins |
| Connectors | Antigravity's configured servers, live on every run | Per-run off on `claude`; user servers off on `codex` |
| Instruction files | `AGENTS.md` and `GEMINI.md` chains and rules; a project with only `CLAUDE.md` gives the agent none | `CLAUDE.md` on `claude`, `AGENTS.md` on `codex` |
| Output | `.response`, whatever the model; the log names the model asked for; no effort or cost in the result | The vendor's result object, with the model resolved |
| Efforts | Only the suffixes the listing shows, which can stop below the vendor's top effort | Every effort the vendor's CLI takes |
| Models | Only the slugs Antigravity lists | The vendor's whole range |
| Read-only | A throwaway copy only | Plan mode on `claude`, an enforced sandbox on `codex` |
| Quota | Antigravity's usage limits or credits | The vendor's plan |

**When to prefer it.** Propose an `agy` route for another vendor's model when the user names that
vendor's quota as the constraint, or names the route, and the agent needs the model rather than the
vendor's harness: a researcher or builder whose slice needs no vendor-only skill, no connectors off,
no effort above what the slug carries, and no instructions that live only in `CLAUDE.md`. A planner
on `agy` gets a warning in the plan.

## Related

- [SKILL.md](../SKILL.md): standing rule 7, the run checklist, and where CLI agents fit in spawning,
  watching and the roster.
- [protocol.md](protocol.md): the task's `transport` and `harness`, "An agent run as a CLI
  process", and the roster row's `route`, `quota`, `usage`, `failover_of` and `containment`.
- [models.md](models.md): discovery through `xrun.py models`, offering, and stale picks.
- [config.md](config.md): the `routing` keys and where saved picks persist.
- [host.md](host.md): this host's native spawn, its harness key and its traps.
- [scripts.md](scripts.md): every `xrun.py` command and the platforms each script runs on.
- [xrun.py](../scripts/xrun.py): the launcher; read its header when it refuses or fails.
- [standing.md](../assets/standing.md): what every agent receives before its task.
