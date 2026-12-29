# The host SOP

The reference files link here wherever a step depends on the host: its spawn tool, its messages,
its nesting cap, its worktrees, its widget surface and the model and effort values it takes. This
skill runs on several hosts, so this file names the SOP for each. Identify the host the
orchestrator runs in, then read that SOP and follow it wherever a reference file says "the host
SOP".

| Host | How to tell | Read |
|---|---|---|
| Claude Code, in a terminal or the desktop Code tab | Subagents come from the `Agent` tool | [host-claude-code.md](host-claude-code.md) |
| Codex, in a terminal or the app, or the ChatGPT desktop interface | Subagents come from the `spawn_agent` tool | [host-codex.md](host-codex.md) |
| Antigravity, the desktop app or the `agy` CLI | Subagents come from the `invoke_subagent` tool | [host-antigravity.md](host-antigravity.md) |
| Grok Build, the `grok` terminal app or its headless mode | Subagents come from the `spawn_subagent` tool | [host-grok.md](host-grok.md) |

Each SOP maps the operations in [SKILL.md](../SKILL.md) to that host's tools, names its harness
key under `providers` in the models file, and lists its traps. On a host none of them covers, use
the fallbacks in SKILL.md throughout.

## Related

- [SKILL.md](../SKILL.md): the run checklist and the capability fallbacks.
- [cross-model.md](cross-model.md): agents that run as processes of another harness's CLI, beside
  this host's own subagents.
- [protocol.md](protocol.md), [isolation.md](isolation.md), [widgets.md](widgets.md) and
  [config.md](config.md): the reference files that link here.
