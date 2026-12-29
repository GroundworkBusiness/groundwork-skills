"""Shared by the lead-finder plugin's hooks: which agent a hook fired in, and the run it works on.

An agent is a lead-finder agent when its type is lead-searcher, lead-reader or
lead-manager (under any plugin's name), or when its launch message is the one `leadbook.py
next` prints (for a manager, `leadbook.py manager`). The second test also covers agents
launched as general-purpose.

Checked in a real session on Claude Code 2.1.337: a plugin agent's agent_type
reads "lead-finder:lead-searcher"; a PreToolUse call from an agent carries the
session's transcript_path, and the agent's own transcript sits beside it at
<session>/subagents/agent-<agent_id>.jsonl, the path SubagentStop names.
"""
import json
import os
import re
import sys

AGENTS = ("lead-searcher", "lead-reader", "lead-manager")
LAUNCH = re.compile(r'python3 "([^"]*leadbook\.py)" brief "([^"]+)" --agent ([A-Za-z0-9-]+)')
MANAGER_LAUNCH = re.compile(r'python3 "[^"]*leadbook\.py" next "[^"]+" --wave')  # what `leadbook.py manager` prints


def shipped_leadbook() -> str:
    """The real path of the leadbook.py this plugin ships, as leadbook.py prints it: in the built plugin's skills
    folder or, in the source layout, the repository's. '' when neither is there: no command is then this plugin's."""
    plugin = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for root in (plugin, os.path.join(plugin, "..", "..", "..")):
        path = os.path.realpath(os.path.join(root, "skills", "lead-finder", "scripts", "leadbook.py"))
        if os.path.isfile(path):
            return path
    return ""


def is_shipped(path: str) -> bool:
    """Whether an absolute path, however it is written, is that file."""
    try:
        return os.path.isabs(path) and os.path.realpath(path) == shipped_leadbook()
    except ValueError:  # a path no file can have
        return False


def read_input() -> dict:
    try:
        data = json.load(sys.stdin)
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def named_role(data: dict) -> str:
    """The lead-finder role an agent's type names, or '' for any other type."""
    name = (data.get("agent_type") or "").split(":")[-1]
    return name if name in AGENTS else ""


def subagent_transcript(data: dict) -> str:
    """The agent's own transcript. SubagentStop names it; other events give the session's, beside which it sits."""
    if data.get("agent_transcript_path"):
        return data["agent_transcript_path"]
    path, agent = data.get("transcript_path") or "", data.get("agent_id") or ""
    if not path or not agent:
        return ""
    if os.path.basename(path).startswith("agent-"):
        return path
    session = data.get("session_id") or os.path.basename(path).rsplit(".", 1)[0]
    return os.path.join(os.path.dirname(path), session, "subagents", f"agent-{agent}.jsonl")


def entries(path: str):
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                yield entry


def text_of(message: dict) -> str:
    content = (message or {}).get("content")
    if isinstance(content, str):
        return content
    return " ".join(b.get("text", "") for b in content or [] if isinstance(b, dict))


def launch_message(path: str):
    """The message an agent was launched with, or None when its transcript can't be read."""
    if not path:
        return None
    try:
        return next((text_of(e.get("message")) for e in entries(path) if e.get("type") == "user"), None)
    except OSError:
        return None


def launch_of(path: str):
    """(this plugin's leadbook.py, run folder, agent ID) for an agent whose launch message names that script, or None.
    A message can quote text from a web page, so the script it names is compared and never run itself."""
    found = LAUNCH.search(launch_message(path) or "")
    return (shipped_leadbook(), *found.groups()[1:]) if found and is_shipped(found.group(1)) else None
