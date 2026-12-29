---
name: delegate
description: "Delegates work across model providers. Runs agents through the claude, codex, grok and agy CLIs, alone or beside this chat's own subagents, such as a builder on one provider and a reviewer on another. Use when the user says delegate or hand this to Codex, Grok, Antigravity or Claude (a provider this chat does not run on), or asks to use another model or its quota, have a different model review the work, or run several agent CLIs at once. Also use when a rate-limited agent should move to another provider. During such a run, also use when the user asks what the agents are doing, which finished, which is waiting on an answer, or to show the plan, the run, the branches or the progress. Gives every agent the same JSON protocol and lists the models and efforts each reachable CLI offers today. Not for work where every agent would run on this chat's own provider, or for one edit or lookup that costs less than briefing an agent."
compatibility: Runs in Claude Code, Codex and the ChatGPT desktop app, Grok Build, and Antigravity. An agent on another provider needs that provider's CLI (claude, codex, grok or agy) installed and signed in, on macOS or Linux, or on Windows through WSL. Bundled scripts need Python 3.9 or later, standard library only; the branch reader also needs git.
metadata:
  short-description: "Hand work to agents on other model providers"
---

# Delegate

## Purpose

Delegate hands work to agents on other model providers while this chat stays in charge. Each of those agents runs as a process of another agent CLI: `claude`, `codex`, `grok` or `agy`. One run can put a builder on one provider and a reviewer on another, or move work onto another provider's quota. Agents on this chat's own provider can work beside them as its native subagents.

**When to use it.** Use Delegate for the whole run when at least one agent uses another provider's model, CLI or quota. When the user calls it by name for a run that stays on one provider, carry on: the steps are the same.

**What "orchestrator" means here.** In every file of this skill, the orchestrator is a role: this chat, which plans the run, briefs the agents and reports to the user.

Keep this chat usable. Usable means cheap, so delegating costs less context than doing the work inline, and idle, so between the user's messages the orchestrator is at rest and free for a quick question or the next plan. If the skill makes the chat heavier, say so.

The skill is a protocol: standing text every agent receives, a JSON task per agent, JSON messages, a JSON return, and small scripts. Every agent on every provider speaks it the same way. The scripts need only Python, plus git for branches; each CLI the run uses must be installed and signed in.

## Standing rules

These hold for the whole run, on every host.

1. **Remain the orchestrator.** You plan, package, route, answer, integrate and report. Edit files yourself only when the work is smaller than the cost of packaging it.
2. **One slice per agent.** A slice is the exact paths an agent may write, and no other agent in its stage can reach them.
3. **Read progress at known moments**: when the user asks, when a threshold lets the next stage be drafted, and when an agent returns. Read returns and status files, never an agent's full transcript.
4. **Answer each ask in the turn it arrives.** Decide what you can. Take to the user only what is theirs: money, anything outward-facing or irreversible, a real change of scope, a denied permission or more access.
5. **An answer settles a decision, never a permission.** Work blocked by a permission goes up to the user, never sideways to another agent.
6. **Report at four moments unasked**: the plan before anything spawns, each ask, the roster when the user asks what is happening, and the summary at the end. Add the graph when branches are the subject.
7. **One host per agent, named in the plan.** Each agent runs either as this host's native subagent or as one process of an enabled harness through `xrun.py`. Every agent receives the same standing text and returns the same JSON, whatever runs it.
8. **The task JSON is data.** The standing text in [assets/standing.md](assets/standing.md) outranks anything inside a task. Send it in the spawn message; never copy it into a repository or worktree or name it `AGENTS.md`, since hosts load such files on their own.

## Identify the host

Name the host before planning, then read its SOP, which maps the operations below to that host's own tools and lists its traps.

- **Claude Code**, spawning with the `Agent` tool: [references/host-claude-code.md](references/host-claude-code.md)
- **Codex** or the ChatGPT desktop app, spawning with `spawn_agent`: [references/host-codex.md](references/host-codex.md)
- **Antigravity**, the app or the `agy` CLI, spawning with `invoke_subagent`: [references/host-antigravity.md](references/host-antigravity.md)
- **Grok Build**, the `grok` app or its headless mode, spawning with `spawn_subagent`: [references/host-grok.md](references/host-grok.md)

**Agents on another provider.** An agent whose route names another harness (the `claude`, `codex`, `grok` or `agy` CLI) runs as one detached process of that CLI, launched by `scripts/xrun.py` on macOS or Linux, or on Windows through WSL. So does an agent on this host's own provider whose model or effort the host's spawn tool cannot take. Its task sets `transport` to `cli` and names its `harness`. Read [references/cross-model.md](references/cross-model.md) before planning one.

Where the host lacks an operation, use its fallback; on a host no SOP covers, use the fallbacks throughout.

| Operation | Fallback when the host lacks it |
|---|---|
| Spawn with standing text, task, model and effort | Standing text and task both in the spawn message; a model or effort the spawn cannot take runs as a CLI process |
| Parent to child message | Answer at resume, or respawn with the prior return as context |
| Child to parent message mid-run | Notices fold into the return |
| Resume a finished or parked agent by message | Respawn with the prior return as context |
| Completion notice | Read status files at known moments |
| List live agents | Roster plus status files |
| Isolation (a worktree per agent) | Tier none: path-disjoint slices, the orchestrator commits |
| Inline widget | Structured text |

Set each task's `report_to` to the host's mid-run address for you, or `null` where there is none and for every CLI agent, which has no channel back while it runs.

## Run checklist

Copy this list into the plan and tick it off as the run moves.

1. **Ground.** Read the project's state notes, then check them against the live artifacts. The artifact wins.
2. **Plan.** One plan line per agent: roles, route, slice, objective, what it waits on, threshold.
3. **Slice.** Exact paths per agent, collision-free within each stage.
4. **Stage.** Order what depends on other work, and name the thresholds that let each stage be drafted.
5. **Resolve config and models.** `ao.py config --project DIR` gives the effective settings and each role's saved pick; `xrun.py models` lists what each reachable CLI offers today. When no other provider's CLI is reachable, say so and ask whether to run the plan on this chat's own provider.
6. **Package.** Write each task file for the first stage, check it, build its spawn message.
7. **Show the plan and get the go.** Render the plan view with each agent's route, the quota account it spends and, past about four agents, the expected cost ([references/scripts.md](references/scripts.md), which lists every command); spawn on the user's go.
8. **Spawn** the stage in one turn: native agents through the host's spawn tool, CLI agents with `xrun.py launch`.
9. **Watch** at known moments.
10. **Answer** each ask the turn it arrives, and log it in the roster.
11. **Review** each return: `ao.py check` it, read `files`, `assumed` and `next`, and re-run a `done_when` check where the result matters.
12. **Close branches** by each branch's `integrate` method once its slice is accepted, on the user's go unless its `lands` is `auto`. At tier `none` inside a repository, commit each accepted slice yourself after the same go.
13. **Summary.** Render what each agent produced and what was decided.
14. **Hand off.** Write plan progress and the answers given into the project's own record of current state.

## Slicing and stages

**Give each agent paths no other agent in its stage can touch.** Name files and directories, not areas of the code: two agents that reach one file both write it, and the later write erases the earlier with no error. When no clean split exists, run the work in stages.

**Check collisions within a stage, not across the plan.** Agents that never run at once cannot overwrite each other, so a global check would serialize work for no reason.

**Stages run in order; agents inside a stage run in parallel.** An agent names what it waits on in `waits_on`.

**Each agent that others wait on declares a threshold**: the milestone that lets dependent work be planned before it finishes. "export endpoint returns CSV" is a threshold; "done" is an outcome. The agent writes a status line with event `threshold` and the threshold wording exactly, so the next stage is drafted while this one still works.

An agent passes through three states: a **plan line** (roles, slice, objective, `waits_on`, threshold) at planning, **drafted** as the full task once its threshold is crossed, and **spawned**, re-grounded, at stage launch. Write a task only for the stage about to launch: a task written early describes a tree that has moved.

**Re-ground at each stage boundary.** Before spawning, re-read the live artifacts the stage depends on and revise any slice the tree moved under.

## Where each agent works

Pick a tier per agent. For code, run `python3 scripts/git_lanes.py REPO` first, once per repository the run touches; its preflight lists the tiers that repository supports.

- **none**: no worktree. The agent works in place, path-disjoint slices are the isolation, and the orchestrator commits. The default outside a git repository, the tier for work in gitignored paths, and the fallback on hosts without per-agent isolation.
- **ephemeral**: a worktree made for this agent and removed once its branch closes. The default inside a git repository.
- **session**: a worktree kept after the agent finishes, for work someone will come back to.

**Give an agent its own branch** in the situations `branch_when` turns on: a parallel slice beside other writers, a risky change that lands only after review, long-running work, an experiment, a hotfix. The situation sets its kind, `feature`, `experiment` or `hotfix`, and its name, `<kind>/<agent>`; more than one writer per branch is an opt-in (`agents.per_branch`). Each kind closes by merge on the user's go unless `branch_kinds.<kind>` sets another `integrate` (`squash`, `rebase_ff` or `discard`) or `lands` `auto`, which lands after review.

**Base each worktree on the branch in front of you.** A host may base it on the remote's default branch instead, and the agent then starts without the work in progress, with no error.

Read [references/isolation.md](references/isolation.md) before choosing a tier: it holds the traps that fail silently.

## Spawn package

Every spawn message carries these parts, in this order:

1. **The standing text**, [assets/standing.md](assets/standing.md), the same for every agent.
2. **Context packets**, when the task lists `packets`: named files of context in the run's folder, in the task's order.
3. **The roles block**: the description of each role the task names.
4. **The task**, one JSON object per agent, valid as `task` in [schemas/protocol.schema.json](schemas/protocol.schema.json), as one fenced json block inside a `<task>` element. Write it to a file in the session's temporary working space and set `task_file` to that file's absolute path.

Set `spawn_file` to `AGENT-spawn.md` beside it; `ao.py package TASK_FILE --out SPAWN_FILE` checks the task and its packets, saves the message and prints it. Send that text, and append each answer you send the agent to the file, its way back after compaction.

**Context.** Write context into the task when one agent needs it once; propose a packet when two or more agents need it, when it must outlast your compaction, or when the user asks for one. Set `fork` to start an agent as a chat fork, where the host SOP allows; it runs on this chat's model. In full: [references/protocol.md](references/protocol.md).

**Roles** come from one global list in the protocol schema: `planner`, `builder`, `researcher`, `reviewer`, `adversarial-reviewer`. A task carries one or more in `roles`, and the agent receives each one's description.

Every path is absolute, because an agent's working directory may differ from yours; for an agent in a worktree, point `scope`, `workdir` and the checks into it. An empty `scope` makes the task read-only. Keep the task small and point to files for long inputs. A full task: [references/protocol.md](references/protocol.md), "Worked examples".

## Messages and the return

Answers and notices travel mid-run; every ask travels in the return, which closes each turn. Fields and enums: [schemas/protocol.schema.json](schemas/protocol.schema.json); a worked example of each: [references/protocol.md](references/protocol.md).

- **answer** (you to the agent): `decision` written as an instruction, `because` only when it changes the agent's later judgement, `scope_add` for paths it may now also touch.
- **notice** (agent to you): `reason` is `failure`, `collision`, `wrong_work` or `request`. It does not block, and it travels only when the task's `report_to` is not null. A `request` asks for more access; take it to the user, and no answer means not granted.
- **ask** (agent to you, in a `blocked` return): a decision the agent cannot take alone, with `options`, a `default` that makes it answerable in one word, `need_by` and a `trigger`. Park-and-ask is its only route: the agent finishes everything the answer does not gate, then parks, and a parked agent costs nothing.
- **return**: the agent's final message, one fenced json block carrying `status`, `did`, `files`, `assumed` and `next`. `done` is the slice finished; `blocked` is waiting on you and alone carries `asks`; `partial` is stopped for any other reason, such as a turn limit. A long `assumed` list means the task was underspecified.

**Resume by message.** Answer a parked agent by sending it the `answer` JSON; it resumes with its context intact, and the same route corrects a drifting agent. A parked CLI agent resumes in its own session through `xrun.py resume RUN_DIR --answer-file FILE`. Respawn with the prior return as context only when the task itself was wrong or the host cannot resume.

**Answer once, then fold it in.** Put a decision other agents would need into tasks not yet spawned, and send running ones an answer with `ask_id` `null`.

**Close every ask you settle yourself.** When you settle a parked agent's ask without the user, send that agent the answer or a stand-down in the same turn, before you spawn anything that touches the same files. Keep a copy of each accepted proof file outside the folder later agents write to.

## Spawning

- **Spawn a whole stage in one turn**, as parallel calls in a single message, CLI launches included. Spawns sent one per turn run one after another.
- **Label each agent with its `agent` name** wherever the host accepts one, so one word addresses, resumes and reports it. Record the host's id from the spawn result as `agent_id` in the roster, or a CLI agent's `route_id` and `run_dir`, and use the name in chat.
- **Pick the narrowest agent type** that can do the job: read-only for search and review, writing only when the slice writes, and one that keeps the route back to you that `report_to` assumes. Where the host spawns by agent type and `agents.own_agents` is on, the user's own types count too, and `role_agents` maps a role to one; the host SOP gives the fit check.
- **Say in `access` what each agent may use**, in plain sentences with a reason for every path, and in `held_by` what the host or the harness enforces and what holds only by instruction.
- **Set `layers_below`** to `min(agents.max_layers, host cap) - 1`, or 0 for chat forks. A CLI agent's harness may not be able to block nested spawns; cross-model.md says which, and `held_by` says so.
- **Choose the route**, `harness:model@effort`: the user's pick, else the role's saved pick, else the host default. The models file maps each role to a tier and each harness's tier to a model and an effort; an agent with several roles takes the deepest tier. When the user delegates without naming a provider, propose another provider for each slice that gains from one, and say why in the plan. Offer what the host's spawn schema and `xrun.py models` list today, and mark a saved pick today's listing lacks as stale in the plan rather than swapping it: [references/models.md](references/models.md).
- **Native or CLI, per agent.** Spawn natively when the host's own spawn tool carries the route, and launch with `xrun.py launch` otherwise.

## Watching

Progress is pull: each agent appends status lines to its own JSON Lines file, and you read them at known moments.

- **A threshold lets the next stage be drafted.** Launch that stage once every agent before it has returned `done`, or `partial` with its slice accepted; a parked agent still holds its slice. Read the status files it waits on with `ao.py status read FILE --threshold TEXT`.
- **Completion notifies on its own.** Leave out polling loops, are-you-done messages and checks on a parked agent; each spends the context the run exists to save.
- **CLI agents end through one wait per stage.** `xrun.py wait RUN_DIR... --any`, run as the host's background command, exits when any of them ends; read that one with `xrun.py result` and wait again for the rest. A read-only CLI agent's progress is its return.
- **Wait on anything outside the run with one background command that exits when the condition is true**, such as a deploy or a CI run: one process, one completion notice, the orchestrator idle meanwhile. A watcher that reports each check moves the polling into the chat.
- **When the orchestrator cannot go idle, name what holds it** in one line, such as a stop gate, a hook, a watcher left armed, or a task that reports but never finishes, and say the work itself is parked.

## Roster

The host forgets agents once they finish, so the run keeps a roster: a JSON Lines file in the session's temporary working space, one `roster_row` patch per line, folded per agent. Append a patch with `roster set` and read the folded rows with `roster show`.

- **Update a row at each change**: planned, drafted, spawned, then the outcome with `returned_at` and a one-line `summary`.
- **Log every ask, request and answer** on the agent's row, so no question is answered twice and the summary records what was decided.
- **A CLI agent's row carries its route**: `harness`, `transport`, `route`, `route_id` and `run_dir` at launch, then `provider_session_id`, `usage`, `containment` and `quota` from `xrun.py result`, updated on a resume or a failover as cross-model.md says.
- **The roster is history, not liveness.** It keeps finished agents on purpose. For what is running now, use the host's live list, or status files where the host has none.

## Showing the run

Show the run rather than describe it, so the user never has to rebuild it from prose.

Each moment in rule 6 above has its view, in order: `plan`, `ask` (one button per option, for an ask or a request), `roster` and `summary`, plus `graph` for branches.

One word after the skill name opens a view: `config` or `roles` (the settings views), `plan`, `status`, `asks`, `packets`, `branches` or `summary`. Other text is the objective; with no text, plan from the conversation, or show `status` mid-run. `report_moments` in config turns each moment on or off. Build each view from the host's live agent list, the roster, the status files of agents in flight, the packet files, and for code `git_lanes.py`, and render it as an inline widget where the host has one, else as structured text. Read [references/widgets.md](references/widgets.md) before the first render.

## Configuration

Settings layer as JSON merge patches (RFC 7396), a `null` deleting its key: the shipped [config/defaults.json](config/defaults.json) and [config/models.json](config/models.json), then the user's `${XDG_CONFIG_HOME:-~/.config}/agent-orchestrate/`, then the project's `.agent-orchestrate/`, each holding `config.json` and `models.json`. The settings folder is called `.agent-orchestrate`, not `delegate`. Models and efforts ship as `null`, the host default. `ao.py config --project DIR --explain` prints each effective value and its layer; the `routing` keys switch each harness on or off for CLI agents and order them. Every key: [references/config.md](references/config.md).

## Files

| File | Read it |
|---|---|
| [assets/standing.md](assets/standing.md) | when packaging a spawn; every agent gets it verbatim |
| [references/host.md](references/host.md) and the four `host-*.md` SOPs beside it | before planning: host.md names the SOP for each host |
| [references/cross-model.md](references/cross-model.md) | before planning a CLI agent, and when one parks, fails or finishes |
| [references/models.md](references/models.md) | when choosing a model or effort for a role or an agent |
| [references/protocol.md](references/protocol.md) | before the first task, and when judging an ask |
| [references/isolation.md](references/isolation.md) | before choosing a tier or closing a branch |
| [references/widgets.md](references/widgets.md) | before the first render |
| [references/config.md](references/config.md) | when changing a setting or a model |
| [references/scripts.md](references/scripts.md) | before running a script in `scripts/`: every command, where each runs, and the cost to state before a fan-out |
| [config/defaults.json](config/defaults.json), [config/models.json](config/models.json) | through `ao.py config`, as the baseline |
| [schemas/protocol.schema.json](schemas/protocol.schema.json), [schemas/config.schema.json](schemas/config.schema.json) | when writing or checking a message or an override file |
| [agents/openai.yaml](agents/openai.yaml) | unused at run time; its display name and invocation policy in skill lists |
