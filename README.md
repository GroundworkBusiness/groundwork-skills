# Groundwork Skills

Groundwork's library of AI skills, reusable workflows, and supporting resources, built by [Groundwork Business Consulting](https://groundworkbusiness.com).

A skill is a saved set of instructions for a task you do more than once. Give your AI a way to ask better questions, run several agents at once, carry work between sessions, finish a session cleanly, or get a skill ready to share. Pick the skills that fit your work, read them, and make them your own.

The library grows as Groundwork develops and shares skills. Each skill has its own folder, with the files it needs. `skills/live/` holds the released skills, `skills/in-progress/` holds skills that are still being finished, and `skills/deprecated/` holds retired ones. The downloads and the library plugin come from `skills/live/`. `plugins/` has the same three folders, for plugins of their own. Installation guides and examples live in `docs/`.

## Choose a skill

| Skill | What it does | Download |
| --- | --- | --- |
| [Ask First](skills/live/ask-first/SKILL.md) | Asks useful questions and lays out a plan before acting. | [ZIP](https://github.com/GroundworkBusiness/groundwork-skills/releases/latest/download/ask-first.zip) |
| [Handoff](skills/live/handoff/SKILL.md) | Writes a summary another chat, tool, or person can pick up. | [ZIP](https://github.com/GroundworkBusiness/groundwork-skills/releases/latest/download/handoff.zip) |
| [Close-Out](skills/live/close-out/SKILL.md) | Closes a work session: saves what is worth keeping, clears out disposable files, corrects stale notes, runs the checks, and reports what is done. It can delete files and make Git commits. | [ZIP](https://github.com/GroundworkBusiness/groundwork-skills/releases/latest/download/close-out.zip) |
| [Orchestrator](skills/live/orchestrator/SKILL.md) | Makes the main chat a control plane for agents: it keeps task lists, delegates in parallel or in sequence, checks what comes back, and brings you the approvals and finished work. Needs a tool that can start subagents. | [ZIP](https://github.com/GroundworkBusiness/groundwork-skills/releases/latest/download/orchestrator.zip) |
| [Skill Prep](skills/live/skill-prep/SKILL.md) | Audits one skill folder for readiness to share publicly and writes a spec of what to change: private references, house style, history, undeclared dependencies, packaging problems, and gaps against the authoring guidance. It changes nothing itself. | [ZIP](https://github.com/GroundworkBusiness/groundwork-skills/releases/latest/download/skill-prep.zip) |

Each ZIP contains one complete skill folder and its license. Downloads live in [GitHub Releases](https://github.com/GroundworkBusiness/groundwork-skills/releases). The editable originals live in [skills/live/](skills/live/).

## In progress

These skills work but are still being finished, so their instructions may change. They have no ZIP download, and the plugins do not load them. To try one, give your AI the link to its folder, or copy the whole folder as described in [How to add one](#how-to-add-one).

| Skill | What it does |
| --- | --- |
| [Delegate](skills/in-progress/delegate/SKILL.md) | Runs one plan across several AI providers at once: Claude Code, Codex, Grok Build and Antigravity agents, launched through their command-line tools. Use it to have a different model review the work, or to use another provider's quota. |
| [End to End](skills/in-progress/end-to-end/SKILL.md) | Runs a build or other multi-step task from start to finish on one approval. It reports likely blocks up front, keeps agents working on every step that is ready, checks the result, and ends with a review page of what was created and what to know. |
| [Inline Widgets](skills/in-progress/inline-widgets/SKILL.md) | Draws answers as interactive visuals inside the chat: trees, lists, explainers, timelines, boards, comparisons, and charts. Needs a chat with the show_widget tool. |
| [Meeting Recap](skills/in-progress/meeting-recap/SKILL.md) | Turns meeting notes, a transcript, or a recording into a recap of what was decided, who owes what by when, and what is still open, as Markdown and a PDF in your own brand. |
| [Video Prototyper](skills/in-progress/video-prototyper/SKILL.md) | Plans, prototypes and builds explainer, tutorial, course and product videos as web pages, with optional narration, music and generated pictures or clips, and exports them to MP4. Works with any speech, music, image or video tool, and stops for your pick at four points: the look, the voice, the music and the timing. Needs Python, Node and ffmpeg. |

## Plugins

A plugin adds more than a skill can, such as agents, commands, hooks, or a mod that changes how Claude Code looks or behaves. These three are still being finished. They are for Claude Code, and installing the library does not install them.

| Plugin | What it does |
| --- | --- |
| [Lead Finder](plugins/in-progress/lead-finder/README.md) | Finds business leads that fit your own criteria with a group of search agents, records a sourced yes-or-no decision on every business, and builds a workbook and an optional live dashboard. It gathers only what businesses publish, and never contacts anyone. |
| [Subagent View](plugins/in-progress/subagent-view/README.md) | A mod that shows the agents that are running in a band above the prompt, with each one's model, time, steps, tools and context. |
| [Subagent Sandbox](plugins/in-progress/subagent-sandbox/README.md) | A mod for Linux that runs an agent's shell commands offline, with your home folder hidden and changes kept to the agent's own worktree. Its other tools, such as Read and WebFetch, are not sandboxed. Read its limits first. |

To try one, clone this repository and start Claude Code with the plugin's full path:

```sh
git clone https://github.com/GroundworkBusiness/groundwork-skills
claude --plugin-dir "$PWD/groundwork-skills/plugins/in-progress/subagent-view"
```

## Deprecated

Brain Dump, Connector Check, Knowledge Base Builder, Routine Builder and Skill Check are retired. They are no longer updated, and new releases and the plugins leave them out. Their folders and last ZIPs are in [skills/deprecated/](skills/deprecated/README.md).

## How to add one

**Using Claude Code, Codex or the ChatGPT desktop app?** Give it the link to the skill you want, or attach its ZIP, and ask:

> Download and install this skill for me. Keep its folder together, and show me how to use it.

These tools can write to their own skills folder, so they install the whole package. In the ChatGPT desktop app, switch the chat to **Work** first.

**Using Claude or ChatGPT on the web, or Cowork?** Upload the ZIP through the Skills area. Asking the chat to install an attached ZIP does not install the whole skill there. Follow the guide for your tool:

- [Claude Chat and Cowork](docs/install/claude.md)
- [Claude Code](docs/install/claude-code.md)
- [ChatGPT Work](docs/install/chatgpt-work.md)
- [Codex](docs/install/codex.md)

There are several ways to add a skill. The [installation overview](docs/install/README.md) explains ZIP uploads, local folders, and using a single-file skill as a prompt.

**Keep the whole folder.** Some skills need references or companion files beside `SKILL.md`. Copying only the instruction text leaves those files behind.

**Want the whole library at once?** Claude Code and Codex can install it as one plugin and update it from this repository:

```sh
claude plugin marketplace add GroundworkBusiness/groundwork-skills
claude plugin install groundwork-skills@groundwork-skills
```

```sh
codex plugin marketplace add GroundworkBusiness/groundwork-skills
codex plugin add groundwork-skills@groundwork-skills
```

The plugin brings every skill in `skills/live/`. To skip one, turn it off in your tool, or add skills one at a time as described above.

## Read it before you run it

Skills give an AI instructions on your behalf, and plugins can also run code on your computer. Read the files before adding one, including those from this library.

## Environment

No local Python setup is needed to use these skills. The following environment is for maintainers who validate the library and build download packages: Python 3.11 or later, managed with [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
uv run python scripts/build_packages.py --check
uv run python scripts/build_packages.py
```

The build discovers the skill folders in `skills/live/` automatically and writes one ZIP per skill and a checksum file into `dist/`. See [adding skills and releasing the library](docs/releasing.md).

## License

[MIT](LICENSE). You can use, change, and redistribute the skills. Keep the copyright and license notice with copies or substantial portions of the work.

Built by [Groundwork Business Consulting](https://groundworkbusiness.com). AI built on solid ground.

## Related

- [Installation overview](docs/install/README.md)
- [Skill source folders](skills/)
- [Plugin source folders](plugins/)
- [Releasing the library](docs/releasing.md)
