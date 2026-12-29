# Subagent View

A Claude Code mod that shows your running agents in a band above the prompt, one row each. It is in progress: it works, and it may still change.

## What it shows

| Part of the row | What it means |
| --- | --- |
| ● | The agent's color, from the `color:` line of its file in the project's `.claude/agents/` folder. Claude Code's own agents have a fixed color. A dim dot means no color was found. |
| Task | The agent's launch description. Press it to open the agent's transcript. |
| Name | The agent's type, such as `Explore` or `reviewer`. |
| Model | The model, and the effort when one is set. |
| Time | How long the agent has run. |
| `12 steps · 10 tools` | Model requests and tool calls so far. |
| `ctx 61k/200k` | How much of its context window is in use. |
| ▸ | Press for more: calls by tool, how many were refused, tokens processed in total, and the latest step. |

A finished agent leaves the band. With no agent running, the band is not there. Where the app asks for it, the dot also shows on the agent's row in Background tasks.

It only shows things. It does not change what an agent does, and it sends nothing anywhere.

## Requirements

- Claude Code with mods (hooks modules) turned on. Tested with version 2.1.358.

## Try it

1. Clone the repository:

   ```bash
   git clone https://github.com/GroundworkBusiness/groundwork-skills.git
   ```

2. In your own project, start Claude Code with the mod. It loads for that session only.

   ```bash
   claude --plugin-dir /absolute/path/to/groundwork-skills/plugins/in-progress/subagent-view
   ```

To give an agent a color, add a line such as `color: green` between the `---` lines at the top of its file. The colors are red, orange, yellow, green, blue, purple, pink and cyan.

## Check that it works

Ask Claude to launch an agent that takes a minute, such as "launch an Explore agent to describe how this project is laid out". A row with a cyan dot shows above the prompt within a few seconds, and goes when the agent finishes.

## Limits

- Colors come from the project's `.claude/agents/` folder only, from the file named after the agent. Agents from your home folder or from a plugin get a dim dot.
- The band refreshes every two seconds.
- Steps and tool calls count from when the mod loaded. An agent that was already running starts at zero.
- The code can also mark a row with 🚫, for an agent that a separate sandbox mod runs. That mod is not in this repository, so the mark does not show.

## Run the tests

From the top folder of the clone:

```bash
claude plugin validate plugins/in-progress/subagent-view
claude plugin test plugins/in-progress/subagent-view
```
