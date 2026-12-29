# Scripts and cost

The scripts, [ao.py](../scripts/ao.py), [xrun.py](../scripts/xrun.py),
[git_lanes.py](../scripts/git_lanes.py) and [claude_transcript.py](../scripts/claude_transcript.py),
sit in `scripts/` beside [SKILL.md](../SKILL.md) and find their own folder. The commands below
write the folder as `<skill folder>`, the absolute path of this skill's folder as the host SOP names
it: run each by that path from any directory. The skill's other files write the same commands
relative to the folder, as `python3 scripts/...`, which runs as written from the folder itself.
Each needs Python 3.9 or later and the standard library only; `git_lanes.py` also needs `git`. On
failure each exits non-zero and names the fix on stderr; read the script's header when one fails.

## Where each runs

- **`ao.py`, `git_lanes.py`, `claude_transcript.py` and `xrun.py models`** run on macOS, Linux and
  Windows. On Windows, use `py -3` in place of `python3` in every command below that names them.
- **`xrun.py launch`, `wait`, `result`, `resume` and `cancel`**, the launcher's verbs for CLI
  agents, need macOS or Linux: they start each agent in a process group of its own and end a run
  through that group, and refuse on Windows. There, run them inside WSL, with the CLIs they launch
  installed and signed in there.
- **Native subagents** need no launcher, so a run whose agents all spawn natively works on every
  platform the host runs on.

## Commands

`RUN_DIR` below is the absolute `run_dir` that `launch` printed and the agent's roster row records,
the run's launch folder; `wait` prints it again when a run ends. A bare `route_id` works only with
`--run-folder RUN_FOLDER`, where `RUN_FOLDER` is the run folder that holds `xrun/`.

| Command | Does |
|---|---|
| `python3 <skill folder>/scripts/ao.py config [--project DIR] [--explain]` | prints the effective config, with the layer of each value |
| `python3 <skill folder>/scripts/ao.py config set --layer LAYER --project DIR PATCH` | checks, then writes a user or project setting |
| `python3 <skill folder>/scripts/ao.py check FILE` | validates a task, message, return or roster file |
| `python3 <skill folder>/scripts/ao.py status append FILE --agent NAME --event EVENT --summary TEXT` | appends one status line |
| `python3 <skill folder>/scripts/ao.py status read FILE [--threshold TEXT]` | reads a status file and flags the threshold |
| `python3 <skill folder>/scripts/ao.py roster set FILE --row JSON`, `roster show FILE` | adds or replaces one agent's row; prints the roster |
| `python3 <skill folder>/scripts/ao.py package TASK_FILE [--out FILE] [--packets DIR]` | prints the spawn message; `--out` also saves it |
| `python3 <skill folder>/scripts/ao.py packets DIR` | lists the packets in a folder |
| `python3 <skill folder>/scripts/xrun.py models [--harness H]` | lists each reachable CLI's models and efforts, read live |
| `python3 <skill folder>/scripts/xrun.py launch --harness H --task-file FILE --model M [--effort E] --fs MODE [--sacrificial] [--connectors-live] [--dry-run]` | starts one agent as a detached CLI process; prints its `route_id` and `run_dir` |
| `python3 <skill folder>/scripts/xrun.py wait RUN_DIR... --any [--timeout S]` | exits when any listed run ends, and prints its `route_id`, `run_dir` and state |
| `python3 <skill folder>/scripts/xrun.py result RUN_DIR` | prints the checked return, usage, session id and any failure class |
| `python3 <skill folder>/scripts/xrun.py resume RUN_DIR --answer-file FILE` | answers a parked CLI agent in its own session, and prints the new `route_id` and `run_dir` |
| `python3 <skill folder>/scripts/xrun.py cancel RUN_DIR` | stops a run |
| `python3 <skill folder>/scripts/claude_transcript.py TRANSCRIPT --list` | Claude Code only: lists a transcript's turns; `--turns A-B` writes some as a packet |
| `python3 <skill folder>/scripts/git_lanes.py REPO [--full]` | reads branches, worktrees and the isolation preflight; never writes |

## Cost

Every agent pays a startup cost in its own context before it does anything, and a fan-out
multiplies it. Before launching more than about four agents, state the expected cost in agents and
rough tokens for each quota account the run spends; whether it is worth it is the user's call. A
CLI agent's usage is what its harness reports: a dash means not reported, never zero. A question
and its answer are two short messages, while an agent that guesses wrong costs its whole slice.
Renders spend the orchestrator's own context too.

## Related

- [SKILL.md](../SKILL.md): the run checklist, which calls each command at its step.
- [cross-model.md](cross-model.md): the `xrun.py` verbs in a run, what each CLI needs before its
  first launch, and how each harness reports usage.
- [config.md](config.md): every key `ao.py config` prints and `config set` writes.
- [protocol.md](protocol.md): the task, status line and roster row the `ao.py` commands check.
- [isolation.md](isolation.md): the tiers the `git_lanes.py` preflight reports.
