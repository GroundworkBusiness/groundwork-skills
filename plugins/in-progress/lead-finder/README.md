# Lead Finder

Finds business leads that fit your own criteria. You describe your business and a good lead; the main chat runs a swarm of fast background agents over slices of the search by place and angle, each agent records a sourced yes-or-no decision on every business it checks, with its email, contact page, contact form and request form, and the run ends with one merged list and an Excel workbook. An optional dashboard, a Claude artifact in your own account, shows the leads on a map and in a table while the run goes, and the status and notes you set there carry into the workbook. You then rate a sample, and your ratings become proposed edits to the search's config, shown as a diff for you to approve. Every config is saved under its name, with an ID that ties each lead to the exact config that found it, so a search can be run again: for new leads, fresh, as a check of the leads it found, with a list of what changed, or to fill in the contacts its yes leads are missing. With one row per location (the default), it can follow each yes business's other locations too. A search's later runs join its first one, so it keeps one lead list and one dashboard, with when each lead was first found; runs of different searches can join one list as well, each keeping its own decision.

It gathers only what businesses publish for business contact. It never sends, submits or contacts anyone.

## What's inside

| Part | Name | What it does |
|---|---|---|
| Skill | `lead-finder` | The whole workflow: setup, the run, cleanup, rating. Works on its own too. |
| Agent | `lead-searcher` | Web agent: searches and reads pages for one slice, re-reads earlier businesses in a check or contacts rerun, or follows a yes business's other locations. Tools: Bash, Read, WebSearch, WebFetch, ToolSearch. |
| Agent | `lead-reader` | Browser agent: re-reads, in the in-app browser, pages the web tools could not read. |
| Agent | `dashboard-keeper` | Keeps a run's dashboard current in the background while the run goes, and copies the status and notes you set there into the run. |
| Agent | `lead-manager` | Opt-in (`run.manager = "agent"`): launches the run's agents in waves so the main chat stays free; it reports back at each pause and at the end. |
| Command | `/lead-finder:find` | Start a new search. |
| Command | `/lead-finder:more` | Run a lead search again for new leads, skipping every business, yes or no, that its earlier runs checked, and add them to the search's one list. |
| Command | `/lead-finder:rerun` | Run a search again fresh (skipping nothing but current customers), check its earlier leads again and list what changed, or fill in its yes leads' missing contacts. |
| Command | `/lead-finder:runs` | List kept runs and saved configs. |
| Command | `/lead-finder:status` | A run's running tally. |
| Command | `/lead-finder:rate` | Rate a sample of a run's decisions in chat, five at a time. |
| Command | `/lead-finder:learn` | Turn your ratings into config edits, shown as a diff for your approval. |
| Command | `/lead-finder:refresh` | Bring a run's dashboard up to date now (or make it, when the run has none), and copy its status and notes into the workbook. |
| Hook | `guard.py` (PreToolUse) | For lead-finder agents only: Bash runs only the plugin's own `leadbook.py`, one command per call and only the subcommands the agent's role uses (a search agent can't discard a run or settle a conflict), and WebFetch skips the run's blocked domains. |
| Hook | `stopped.py` (SubagentStop) | Records a finished agent's tokens (in total and by kind: input, cache write, cache read, output), tool uses and time, so the main chat need not and the dashboard can price the run. |
| Hook | `read.py` (PostToolUse, PostToolUseFailure) | For lead-finder agents only: records what a page read really returned, so a refused page an agent logged as read still reaches a browser agent. |
| Hook | `prompt.py` (UserPromptSubmit) | While a run has work out, adds one line to each of your messages naming the run and what the main chat should do after answering, so a question never stops the loop. |

Without the plugin, the skill launches its agents as general-purpose and the main chat records their usage from each completion notice. The hooks recognise those agents too, from their launch message.

## Needs

- Claude Code with background subagents, WebSearch and WebFetch.
- Python 3.11 or later (the scripts use only the standard library). `openpyxl` for the Excel workbook.
- Optional: the in-app browser, for pages the web tools cannot read; the claude-artifacts connector, for the dashboard.

## Try it

It is in progress: it works, and it may still change. Clone the repository, then start Claude Code with the plugin. It loads for that session only.

```bash
git clone https://github.com/GroundworkBusiness/groundwork-skills.git
```

```bash
claude --plugin-dir /absolute/path/to/groundwork-skills/plugins/in-progress/lead-finder
```

If you also have the skill installed on its own (in `~/.claude/skills/lead-finder`), remove that copy so only one `lead-finder` skill loads.

Update the plugin between runs, not during one. Its hooks work only with its own copy of `leadbook.py`, so an agent launched by the old version, or by another copy of the skill, has its commands refused until it uses the path the refusal names. Its usage then shows under `Usage not recorded yet` in `next`, and a refused page it logs as read is not corrected.

Runs and saved configs live in `~/.claude/lead-finder/` (or `$LEAD_FINDER_HOME`), outside the plugin, so an update keeps them. Each run folder's `README.md` lists the four files to keep from it: the config, the dashboard's link, the workbook (`leads.xlsx`) and the lead list (`leads-final.csv`). Each run saves its config there under the config's name; a changed config replaces the saved one only when you say so, and the old version goes to `configs/history/`.

## License

MIT. See `LICENSE`.
